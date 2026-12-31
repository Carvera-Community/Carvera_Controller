"""Inspect and adjust the paused C1 grid before a separate milling approval."""

from kivy.app import App
from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.modalview import ModalView
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex

from carveracontroller.pcb_height import mm, units
from carveracontroller.translation import tr
from carveracontroller.ui.theme import get_theme

INK = get_color_from_hex("0D1B29")
RAMP = [get_color_from_hex(c) for c in ("88A5FF", "67C7ED", "67DEC2", "C5E58A", "FFBE62")]


def shade(t):
    p = t * (len(RAMP) - 1)
    i = min(int(p), len(RAMP) - 2)
    return [a + (b - a) * (p - i) for a, b in zip(RAMP[i], RAMP[i + 1])]


class PcbHeatmap(Widget):
    popup = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(pos=self.draw, size=self.draw)

    def cell(self, col, row):
        grid = self.popup.grid
        if grid.geometry:
            if grid.geometry[2] < 0:
                col = grid.nx - 1 - col
            if grid.geometry[3] < 0:
                row = grid.ny - 1 - row
        return row * grid.nx + col

    def on_touch_down(self, touch):
        if (
            self.popup
            and self.width >= dp(100)
            and self.height >= dp(120)
            and self.collide_point(*touch.pos)
            and not touch.is_mouse_scrolling
        ):
            col = int((touch.x - self.left) // self.cw)
            row = int((touch.y - self.bottom) // self.ch)
            if 0 <= col < self.popup.grid.nx and 0 <= row < self.popup.grid.ny:
                self.popup.select(self.cell(col, row))
                return True
        return super().on_touch_down(touch)

    def caption(self, text, x, y, size, color=None, bold=False):
        label = CoreLabel(text=text, font_size=size, bold=bold)
        label.refresh()
        w, h = label.texture.size
        Color(*(color or get_theme().text_secondary))
        Rectangle(texture=label.texture, pos=(round(x - w / 2), round(y - h / 2)), size=(w, h))

    def draw(self, *_):
        self.canvas.clear()
        if not self.popup or self.width < dp(100) or self.height < dp(120):
            return
        grid = self.popup.grid
        values = grid.original if self.popup.comparing else grid.values
        low, high = min(grid.original + grid.values), max(grid.original + grid.values)
        self.left, self.bottom = self.x + dp(37), self.y + dp(67)
        self.cw = (self.width - dp(40)) / grid.nx
        self.ch = (self.height - dp(70)) / grid.ny
        w, h = self.cw - dp(4), self.ch - dp(4)
        font = min(sp(21), w / 4.4, h * 0.5)
        with self.canvas:
            for row in range(grid.ny):
                y = self.bottom + self.ch * row + dp(2)
                self.caption(f"Y{self.cell(0, row) // grid.nx + 1}", self.x + dp(15), y + h / 2, sp(13))
                for col in range(grid.nx):
                    x = self.left + self.cw * col + dp(2)
                    i = self.cell(col, row)
                    if not row:
                        self.caption(f"X{i % grid.nx + 1}", x + w / 2, self.bottom - dp(13), sp(13))
                    t = (values[i] - low) / (high - low) if high != low else 0.5
                    Color(*shade(t))
                    RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(5)])
                    if i == self.popup.selected:
                        Color(*get_theme().text_on_fill)
                        Line(rounded_rectangle=(x, y, w, h, dp(5)), width=dp(1.6))
                        Color(*INK)
                        Line(rounded_rectangle=(x + dp(2), y + dp(2), w - dp(4), h - dp(4), dp(4)), width=dp(1.4))
                    if font >= sp(9):
                        self.caption(f"{values[i] / 10000:+.3f}", x + w / 2, y + h / 2, font, INK, True)
                    if i in grid.estimates or not i:
                        self.caption("E" if i else "R", x + dp(10), y + h - dp(10), sp(11), INK, True)
                    if values[i] != grid.original[i]:
                        Color(*INK)
                        Ellipse(pos=(x + w - dp(14), y + h - dp(14)), size=(dp(8), dp(8)))
            mid = self.center_x + dp(16)
            length = min(dp(235), self.width * 0.36)
            for j in range(80):
                Color(*shade(j / 79 if high != low else 0.5))
                Rectangle(pos=(mid - length / 2 + j * length / 80, self.y + dp(8)), size=(length / 80 + 1, dp(9)))
            self.caption(mm(low), mid - length / 2 - dp(40), self.y + dp(13), sp(13))
            self.caption(mm(high), mid + length / 2 + dp(40), self.y + dp(13), sp(13))


class PcbMapPopup(ModalView):
    heading = StringProperty()
    summary = StringProperty()
    point = StringProperty()
    location = StringProperty()
    reading = StringProperty()
    delta = StringProperty()
    notice = StringProperty()
    change_summary = StringProperty()
    comparing = BooleanProperty(False)

    def __init__(self, run, send, approve, cancel, **kwargs):
        self.run, self.grid = run, run.height_map
        self.last_limit = "0.1000"
        self._send, self._approve, self.cancel = send, approve, cancel
        self.selected = self.grid.ny // 2 * self.grid.nx + self.grid.nx // 2
        super().__init__(**kwargs)
        self.ids.heatmap.popup = self
        self.heading = run.filename.replace("\\", "/").split("/")[-1]
        self.summary = (
            f"{run.nx} × {run.ny}     "
            + tr._("Reference")
            + f"  {run.reference} → {run.end} mm     "
            + tr._("Retries")
            + f"  {run.retries}     "
            + tr._("Surface rechecks")
            + f"  {run.rechecks}"
        )
        self.refresh()

    def select(self, i):
        self.selected = i
        self.refresh()

    def compare(self):
        self.comparing = not self.comparing
        self.refresh()

    def adjust(self, operation):
        g, i = self.grid, self.selected
        if not g.editable or self.comparing:
            return
        try:
            if operation == "undo":
                g.undo()
            elif operation == "reset":
                g.update((j, g.original[j]) for j, _ in g.changes)
            elif operation == "cap":
                g.cap(units(self.ids.limit.text))
                self.last_limit = self.ids.limit.text
            else:
                value = g.original[i] if operation == "restore" else units(self.ids.offset.text)
                g.update([(i, value)])
        except ValueError:
            self.notice = tr._("Use up to 4 decimals. Each adjustment is limited to ±0.1000 mm.")
            return
        self.refresh()

    def refresh(self):
        g, i = self.grid, self.selected
        edits = g.changes
        current = g.original[i] if self.comparing else g.values[i]
        diff = current - g.original[i]
        self.point = f"X{i % g.nx + 1}   Y{i // g.nx + 1}"
        if not i:
            self.point += "   ·   " + tr._("Reference locked")
        if g.geometry:
            x, y = g.position(i)
            self.location = tr._("Machine") + f"   X{x:.3f}   Y{y:.3f}"
        else:
            self.location = tr._("Read only · Update firmware to edit")
        kind = tr._("Estimated") if i in g.estimates else tr._("Original")
        self.reading = kind + f"   {mm(g.original[i])} mm"
        self.delta = (
            f"{abs(diff) / 10000:.4f} mm " + (tr._("deeper") if diff < 0 else tr._("shallower"))
            if diff
            else tr._("Depth unchanged")
        )
        deeper = max([0] + [g.original[j] - v for j, v in edits])
        self.change_summary = f"{len(edits)} " + tr._("edited")
        if deeper:
            self.change_summary += "   ·   " + tr._("Up to") + f" {deeper / 10000:.4f} mm " + tr._("deeper")
        self.notice = tr._("Check for dips, holes and clamp movement before milling.")
        if self.comparing:
            self.notice = tr._("Showing the original readings. Return to the edited map to continue.")
        elif g.batch:
            self.notice = (
                tr._("Edits verified. Check the final map before starting the mill.")
                if g.can_approve
                else tr._("Verifying edits") + f"   {g.verified}/{len(g.batch)}"
            )
        elif edits:
            self.notice = tr._("Sending saves a CSV backup and locks the map for final review. Milling stays paused.")
        locked = self.comparing or not g.editable
        for control in (self.ids.offset, self.ids.set_point, self.ids.restore):
            control.disabled = locked or i == 0
        self.ids.limit.disabled = self.ids.cap.disabled = locked
        self.ids.undo.disabled = locked or not g.history
        self.ids.reset.disabled = locked or not edits
        self.ids.compare.disabled = not edits
        self.ids.limit.text = self.last_limit
        self.ids.offset.text = mm(current)
        self.check_input()
        self.ids.heatmap.draw()

    def progress(self):
        if self.grid.verified == 0 or self.grid.can_approve:
            self.refresh()
        elif not self.comparing:
            self.notice = tr._("Verifying edits") + f"   {self.grid.verified}/{len(self.grid.batch)}"

    def check_input(self):
        if "start_mill" not in self.ids:
            return
        draft = self.ids.offset.text != mm(self.grid.values[self.selected]) or self.ids.limit.text != self.last_limit
        self.ids.start_mill.disabled = self.comparing or draft or not self.grid.can_approve
        self.ids.send.disabled = self.comparing or draft or not self.grid.editable or not self.grid.changes

    def send(self):
        if self.ids.send.disabled or self.run.closed:
            return
        try:
            self.grid.begin(App.get_running_app().user_data_dir)
        except OSError:
            self.notice = tr._("Could not save the CSV backup. No edits sent.")
            return
        self._send()

    def confirm(self):
        if not self.ids.start_mill.disabled and self.grid.can_approve:
            self._approve()
