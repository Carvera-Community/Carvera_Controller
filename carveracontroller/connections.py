"""Several machine connections, each shown as its own Controller tab."""

from __future__ import annotations

import logging

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label

from carveracontroller.cnc_session import bind_cnc_vars
from carveracontroller.Controller import CONN_USB
from carveracontroller.translation import tr

logger = logging.getLogger(__name__)

_HOST_FIELDS = frozenset(
    {
        "sessions",
        "active",
        "tab_bar",
        "body",
        "shell",
        "session_factory",
    }
)

# Building a Controller holds the UI thread for a moment. Wait one beat so the
# announcement popup is on screen before the freeze starts.
ADDITIONAL_BUILD_DELAY = 0.1


def allow_multiple_connections() -> bool:
    """True when Settings lets the user open another machine while one is connected."""
    from kivy.config import Config

    return Config.getboolean("carvera", "allow_multiple_connections", fallback=False)


def should_open_additional_session(already_connected: bool, allow_multiple: bool) -> bool:
    """A new connection joins the current tab unless this session is already connected."""
    return bool(already_connected and allow_multiple)


def tab_bar_visible(session_count: int) -> bool:
    """The tab bar is hidden until a second connection exists."""
    return session_count > 1


def session_is_connected(session) -> bool:
    """True while this session has a live link or a connect attempt in progress."""
    controller = getattr(session, "controller", None)
    if controller is None:
        return False
    if getattr(controller, "stream", None) is not None:
        return True
    if getattr(session, "_usb_connect_in_progress", False):
        return True
    if getattr(session, "_wifi_connect_in_progress", False):
        return True
    return bool(getattr(controller, "_connecting", False))


def connection_tab_title(*, connected: bool, kind: str, address: str, index: int) -> str:
    """Short label for one connection tab."""
    if kind != "usb":
        # Keep a typed host:port exactly, including a non-default port.
        if address:
            return address
        if not connected:
            return tr._("Connection {}").format(index)
        return "WiFi"
    if not connected:
        return tr._("Connection {}").format(index)
    if not address:
        return "USB"
    tail = address.rstrip("/\\").split("/")[-1].split("\\")[-1]
    return f"USB {tail}" if tail else "USB"


def visible_machine(app):
    """The connection on screen, or ``app`` when a test stand-in still holds the fields."""
    if app is None:
        return None
    session = getattr(app, "session", None)
    return session if session is not None else app


def session_machine_model(session) -> str:
    """Model name for this connection, such as C1, CA1, or Z1.

    Detection stores the name on the connection. ``model`` is the copy the
    visible tab publishes. The app itself does not have a model.
    """
    if session is None:
        return ""
    return (getattr(session, "machine_model", "") or getattr(session, "model", "") or "").strip()


def widget_session(widget):
    """The connection that owns ``widget``.

    A widget that is not inside a connection uses the window root, which is the
    visible connection once the tab host is in place.
    """
    current = widget
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(getattr(current, "_cnc_vars", None), dict) and hasattr(current, "controller"):
            return current
        current = getattr(current, "parent", None)
    app = App.get_running_app()
    if app is None:
        return None
    root = getattr(app, "root", None)
    if root is not None:
        return root
    return visible_machine(app)


class ConnectionTab(ButtonBehavior, BoxLayout):
    """One connection tab. The face is drawn here so the title texture cannot cover it."""

    def __init__(self, title, on_select, on_close, **kwargs):
        super().__init__(
            orientation="horizontal",
            padding=[dp(10), 0, dp(2), 0],
            spacing=0,
            **kwargs,
        )
        self._fill = Color(rgba=(0, 0, 0, 0))
        self._face = RoundedRectangle(pos=self.pos, size=self.size)
        self.canvas.before.add(self._fill)
        self.canvas.before.add(self._face)
        self.bind(pos=self._sync_face, size=self._sync_face)
        self.title = Label(
            text=title,
            size_hint_x=1,
            halign="left",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        self.title.bind(size=self._fit_title)
        self.close = Button(text="×", size_hint=(None, 1), width=dp(32), chrome=False)
        self.close.bind(on_release=lambda *_args: on_close())
        self.bind(on_release=lambda *_args: on_select())
        self.add_widget(self.title)
        self.add_widget(self.close)
        self._sync_face()
        self._fit_title(self.title, self.title.size)

    def _sync_face(self, *_args):
        from carveracontroller.ui.theme import get_theme

        radius = dp(get_theme().radius_m)
        self._face.pos = self.pos
        self._face.size = self.size
        self._face.radius = [radius, radius, radius, radius]

    @staticmethod
    def _fit_title(label, _size):
        # Height stays unset so the text texture is one line, not a slab over the tab.
        label.text_size = (label.width, None)

    def apply_style(self, selected):
        from carveracontroller.ui.theme import get_theme

        theme = get_theme()
        fill = theme.primary if selected else theme.control
        text = theme.text_on_fill if selected else theme.text
        self._fill.rgba = list(fill)
        self.title.color = list(text)
        self.close.use_theme_text = False
        self.close.color = list(text)


class ConnectionHost(FloatLayout):
    """Window root. Forwards attribute access to the Controller tab on screen.

    One Controller is created at startup. Further connections are added only
    when "Allow multiple connections" is on, and the tab bar stays hidden
    until a second one exists.
    """

    def __init__(self, session_factory, **kwargs):
        # Widget init calls back into __setattr__/__getattribute__. Seed the
        # fields it must not forward before that runs.
        object.__setattr__(self, "session_factory", session_factory)
        object.__setattr__(self, "sessions", [])
        object.__setattr__(self, "active", None)
        object.__setattr__(self, "_tabs", {})
        object.__setattr__(self, "_additional_building", False)
        object.__setattr__(self, "_additional_build_event", None)
        super().__init__(**kwargs)
        self.tab_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=0, spacing=dp(4))
        self.body = FloatLayout()
        self.shell = BoxLayout(orientation="vertical", spacing=0)
        self.shell.add_widget(self.tab_bar)
        self.shell.add_widget(self.body)
        self.add_widget(self.shell)
        Window.bind(on_request_close=self.on_request_close)
        self.add_session(primary=True)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        active = self.__dict__.get("active")
        if active is None:
            raise AttributeError(name)
        return getattr(active, name)

    def __setattr__(self, name, value):
        if name.startswith("_") or name in _HOST_FIELDS:
            super().__setattr__(name, value)
            return
        try:
            props = self.properties()
        except Exception:
            super().__setattr__(name, value)
            return
        if name in props:
            super().__setattr__(name, value)
            return
        active = self.__dict__.get("active")
        if active is None:
            super().__setattr__(name, value)
            return
        setattr(active, name, value)

    def __getattribute__(self, name):
        if name == "ids":
            try:
                active = object.__getattribute__(self, "__dict__").get("active")
            except Exception:
                active = None
            if active is not None:
                return active.ids
        return object.__getattribute__(self, name)

    def on_request_close(self, *args):
        self.cancel_additional_build()
        sessions = list(self.sessions)
        last = len(sessions) - 1
        for index, session in enumerate(sessions):
            session.shutdown_session(save_window=index == last)
        return False

    def cancel_additional_build(self):
        """Drop a queued additional-connection build, e.g. while the window closes."""
        event = self._additional_build_event
        self._additional_build_event = None
        self._additional_building = False
        if event is not None:
            event.cancel()

    def add_session(self, primary=False):
        session = self.session_factory(self, primary)
        self.sessions.append(session)
        self.show_session(session)
        self._rebuild_tabs()
        return session

    def open_additional(self, start):
        """Show another Controller tab and run ``start(session)`` on it.

        The Controller is built on demand and announced first, because the
        build holds the UI thread. A request that arrives while one is already
        queued is dropped.
        """
        if self._additional_building:
            return
        self._additional_building = True
        active = self.active
        if active is not None:
            active.progressStart(tr._("Preparing a new connection..."), None)
        self._additional_build_event = Clock.schedule_once(
            lambda _dt: self._build_and_adopt(_dt, start, active),
            ADDITIONAL_BUILD_DELAY,
        )

    def _build_and_adopt(self, _dt, start, announced):
        active = self.active
        session = None
        try:
            session = self.session_factory(self, False)
            session._foreground = False
        except Exception:
            logger.exception("Could not build the additional connection")
        finally:
            self._additional_building = False
            if active is not None and self.active is active:
                # Construction binds the new Controller's state; give it back
                # to the tab on screen so nothing changes mid-build.
                active._foreground = True
                bind_cnc_vars(active._cnc_vars)
        if session is None:
            if announced is not None:
                announced._schedule_progress_finish(0)
            return None
        self._adopt_session(session, start)
        # _adopt_session scheduled start() at delay 0; queue the announcement
        # close behind it so the new tab's own popup takes over first. The WiFi
        # path opens no popup, so the announcement has to close either way.
        if announced is not None:
            announced._schedule_progress_finish(0)
        return session

    def _adopt_session(self, session, start):
        self.sessions.append(session)
        self.show_session(session)
        self._rebuild_tabs()
        Clock.schedule_once(lambda dt: start(session), 0)

    def show_session(self, session):
        if session not in self.sessions:
            return
        previous = self.active
        if previous is session:
            self.refresh_tab(session)
            return
        if previous is not None:
            previous._foreground = False
        self.active = session
        session._foreground = True
        bind_cnc_vars(session._cnc_vars)
        app = App.get_running_app()
        if app is not None and hasattr(session, "state"):
            app.session = session
        self._display(session)
        if previous is not None:
            self._detach_inputs(previous)
            self._attach_inputs(session)
            if session.machine_model:
                session.setUIForModel(session.machine_model)
            if session.fw_version and not getattr(session, "_firmware_published", False):
                session._apply_detected_firmware(session.fw_version, getattr(session, "_community_firmware", False))
            session.updateStatus()
            popup = getattr(session, "reconnection_popup", None)
            if (
                popup is not None
                and getattr(popup, "auto_reconnect_mode", False)
                and not getattr(popup, "_is_open", False)
            ):
                popup.open()
        self._restyle_tabs()

    def close_session(self, session):
        """Disconnect one machine and remove its tab. The last tab stays."""
        if session not in self.sessions or len(self.sessions) <= 1:
            return
        if self.active is session:
            other = next(item for item in self.sessions if item is not session)
            self.show_session(other)
        session.shutdown_session(save_window=False)
        if session in self.sessions:
            self.sessions.remove(session)
        if session.parent is self.body:
            self.body.remove_widget(session)
        self._tabs.pop(session, None)
        self._rebuild_tabs()

    def refresh_tab(self, session):
        tab = self._tabs.get(session)
        if tab is None:
            return
        title = self._title(session)
        if tab.title.text != title:
            tab.title.text = title
        self._restyle_tabs()

    def _title(self, session) -> str:
        controller = getattr(session, "controller", None)
        kind = "usb" if getattr(controller, "connection_type", None) == CONN_USB else "wifi"
        address = getattr(controller, "connection_address", "") or ""
        index = self.sessions.index(session) + 1 if session in self.sessions else 1
        return connection_tab_title(
            connected=session_is_connected(session),
            kind=kind,
            address=address,
            index=index,
        )

    def _display(self, session):
        self.body.clear_widgets()
        self.body.add_widget(session)

    def _detach_inputs(self, session):
        manager = getattr(session, "shortcut_manager", None)
        if manager is not None:
            manager.uninstall()
        pendant = getattr(session, "pendant", None)
        if pendant is None:
            return
        # The HID device stays open. Reopening it on the next tab is denied by the OS.
        self._pendant = pendant
        controller = getattr(session, "controller", None)
        if controller is not None:
            try:
                if controller.continuous_jog_active and controller.stream is not None:
                    controller.executeRealtime(0x19)
                controller._clear_continuous_jog_state()
            except Exception:
                logger.exception("Error pausing pendant jog")
        session.pendant = None

    def _attach_inputs(self, session):
        manager = getattr(session, "shortcut_manager", None)
        if manager is not None:
            manager.install()
        pendant = getattr(self, "_pendant", None)
        if pendant is not None and hasattr(session, "bind_pendant"):
            session.bind_pendant(pendant)
            return
        if getattr(session, "pendant", None) is None and hasattr(session, "setup_pendant"):
            session.setup_pendant()
        self._pendant = getattr(session, "pendant", None)

    def _rebuild_tabs(self):
        self.tab_bar.clear_widgets()
        self._tabs.clear()
        visible = tab_bar_visible(len(self.sessions))
        self.tab_bar.height = dp(40) if visible else 0
        self.tab_bar.opacity = 1 if visible else 0
        self.tab_bar.disabled = not visible
        self.tab_bar.padding = [dp(4), dp(4), dp(4), 0] if visible else [0, 0, 0, 0]
        self.shell.spacing = dp(4) if visible else 0
        self._paint_bar()
        if not visible:
            return
        for session in self.sessions:
            tab = ConnectionTab(
                self._title(session),
                on_select=lambda s=session: self.show_session(s),
                on_close=lambda s=session: self.close_session(s),
            )
            self.tab_bar.add_widget(tab)
            self._tabs[session] = tab
        self._restyle_tabs()

    def _paint_bar(self):
        from carveracontroller.ui.theme import get_theme

        theme = get_theme()
        if not hasattr(self, "_bar_fill"):
            self._bar_fill = Color(rgba=list(theme.bg))
            self._bar_rect = Rectangle(pos=self.tab_bar.pos, size=self.tab_bar.size)
            self.tab_bar.canvas.before.add(self._bar_fill)
            self.tab_bar.canvas.before.add(self._bar_rect)
            self.tab_bar.bind(pos=self._sync_bar, size=self._sync_bar)
        self._bar_fill.rgba = list(theme.bg)
        self._sync_bar()
        # The gap under the tabs is the shell showing through. Match the splitter strip.
        if not hasattr(self, "_shell_fill"):
            self._shell_fill = Color(rgba=list(theme.border))
            self._shell_rect = Rectangle(pos=self.shell.pos, size=self.shell.size)
            self.shell.canvas.before.add(self._shell_fill)
            self.shell.canvas.before.add(self._shell_rect)
            self.shell.bind(pos=self._sync_shell, size=self._sync_shell)
        self._shell_fill.rgba = list(theme.border)
        self._sync_shell()

    def _sync_bar(self, *_args):
        self._bar_rect.pos = self.tab_bar.pos
        self._bar_rect.size = self.tab_bar.size

    def _sync_shell(self, *_args):
        self._shell_rect.pos = self.shell.pos
        self._shell_rect.size = self.shell.size

    def _restyle_tabs(self):
        if hasattr(self, "_bar_fill"):
            self._paint_bar()
        for session, tab in self._tabs.items():
            tab.apply_style(session is self.active)
