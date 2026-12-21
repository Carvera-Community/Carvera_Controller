"""Browse and export config.txt snapshots for one machine connection."""

from __future__ import annotations

import logging

from kivy.app import App
from kivy.properties import ObjectProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.modalview import ModalView
from kivy.uix.recycleview.views import RecycleDataViewBehavior

from carveracontroller.addons.config_history import ConfigHistory, ConfigSnapshot
from carveracontroller.translation import tr
from carveracontroller.ui.LocalFilePicker import confirm_overwrite_then, open_local_file_picker

logger = logging.getLogger(__name__)


class ConfigHistoryRow(RecycleDataViewBehavior, BoxLayout):
    timestamp = StringProperty("")
    badge = StringProperty("")
    snapshot = ObjectProperty(None)
    save = ObjectProperty(None)


class ConfigHistoryPopup(ModalView):
    empty_text = StringProperty("")

    def __init__(
        self, history: ConfigHistory, machine_key: str, *, current_snapshot: ConfigSnapshot | None = None, **kwargs
    ):
        super().__init__(**kwargs)
        self._history = history
        self._machine_key = machine_key
        self._current_snapshot = current_snapshot
        self._refresh_list()

    def _refresh_list(self):
        try:
            snapshots = self._history.snapshots(self._machine_key)
            self.empty_text = "" if snapshots else tr._("No config history for this machine yet.")
        except OSError:
            logger.exception("Could not read machine config history")
            snapshots = []
            self.empty_text = tr._("Could not read config history.")
        self.ids.snapshots.data = [
            {
                "timestamp": snapshot.captured_at.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                "badge": tr._("Current") if snapshot == self._current_snapshot else "",
                "snapshot": snapshot,
                "save": self.save_snapshot,
            }
            for snapshot in snapshots
        ]

    def save_snapshot(self, snapshot: ConfigSnapshot):
        root = App.get_running_app().root

        def write(destination):
            try:
                self._history.export(snapshot, destination)
            except OSError:
                logger.exception("Could not export machine config history entry")
                self._refresh_list()
                root.show_message_popup(tr._("Could not save this config snapshot."), False)
            else:
                root.show_message_popup(tr._("Config snapshot saved."), False)

        def on_confirm(picker, destination):
            picker.dismiss()
            confirm_overwrite_then(destination, write)

        open_local_file_picker(
            title=tr._("Save config snapshot"),
            default_name="config.txt",
            on_confirm=on_confirm,
            confirm_label=tr._("Save"),
        )
