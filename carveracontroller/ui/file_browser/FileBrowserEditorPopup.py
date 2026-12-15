"""Editor popup for a G-code file on the machine or on this device."""

from __future__ import annotations

from kivy.app import App
from kivy.factory import Factory
from kivy.properties import StringProperty
from kivy.uix.modalview import ModalView

import carveracontroller.ui.code_editor  # noqa: F401  # registers GCodeCodeInput for the kv rule


class FileBrowserEditorPopup(ModalView):
    filename = StringProperty("")
    content_text = StringProperty("")
    title = StringProperty("")

    def __init__(self, **kwargs):
        self._on_save = None
        super().__init__(**kwargs)

    def open_editor(self, filename: str, content: str, title: str = "", on_save=None) -> None:
        self.filename = filename
        self.content_text = content
        self.title = title
        self._on_save = on_save
        self._apply_editor_content()
        self.open()

    def on_open(self) -> None:
        super().on_open()
        ti = self.ids.get("ti_content")
        if ti is not None and hasattr(ti, "refresh_highlighting"):
            ti.refresh_highlighting()

    def _apply_editor_content(self) -> None:
        if "ti_filename" in self.ids:
            self.ids.ti_filename.text = self.filename
        ti = self.ids.get("ti_content")
        if ti is not None:
            if hasattr(ti, "refresh_highlighting"):
                ti.refresh_highlighting()
            ti.text = self.content_text
            ti.reset_undo()
            if hasattr(ti, "scroll_to_top"):
                ti.scroll_to_top()
            else:
                ti.cursor = (0, 0)
                ti.scroll_x = 0
                ti.scroll_y = 0

    def refresh_highlighting(self) -> None:
        ti = self.ids.get("ti_content")
        if ti is not None and hasattr(ti, "refresh_highlighting"):
            ti.refresh_highlighting()

    def _current_content(self) -> str:
        if "ti_content" in self.ids:
            return self.ids.ti_content.text
        return self.content_text

    def cancel(self) -> None:
        self.dismiss()

    def save(self) -> None:
        filename = self.ids.ti_filename.text if "ti_filename" in self.ids else self.filename
        content = self._current_content()
        if self._on_save is not None:
            self._on_save(filename, content)
            return
        app = App.get_running_app()
        root = getattr(app, "root", None)
        if root is None:
            return
        root.save_machine_file_editor(filename, content)


if "FileBrowserEditorPopup" not in Factory.classes:
    Factory.register("FileBrowserEditorPopup", cls=FileBrowserEditorPopup)
