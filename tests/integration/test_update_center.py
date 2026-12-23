"""Smoke the Update Center tabs at normal and compact window sizes."""

import pytest
from kivy.config import Config
from kivy.core.window import Window
from kivy.graphics import Color
from kivy.metrics import dp
from kivy.uix.popup import Popup

from carveracontroller.addons.config_history import ConfigHistory
from carveracontroller.ui.config_history import ConfigHistoryPopup
from carveracontroller.ui.config_history.ConfigHistoryPopup import ConfigHistoryRow
from carveracontroller.ui.LocalFilePicker import LocalFilePickerProgress
from carveracontroller.ui.updates.UpgradePopup import UpdateNotesRow, _measure_note_height
from carveracontroller.updater.config import CONFIG_INCLUDE_PRERELEASES
from carveracontroller.updater.github import FetchResult, parse_release
from carveracontroller.updater.notes import format_release_notes
from carveracontroller.updater.service import snapshot_from_fetches
from tests.integration.conftest import pump_frames


def _snapshot():
    controller = parse_release(
        {
            "tag_name": "v2.2.0",
            "name": "v2.2.0",
            "html_url": "https://github.com/Carvera-Community/Carvera_Controller/releases/tag/v2.2.0",
            "body": (
                "## Added\n"
                "- Update Center\n"
                "- See https://github.com/Carvera-Community/Carvera_Controller/wiki/long-path-name-that-should-wrap"
            ),
            "published_at": "2024-05-01T00:00:00Z",
            "prerelease": False,
            "draft": False,
            "assets": [
                {
                    "name": "CarveraController-2.2.0-x86_64.AppImage",
                    "size": 10,
                    "browser_download_url": "https://example.test/controller.AppImage",
                    "digest": "",
                    "content_type": "application/octet-stream",
                }
            ],
        }
    )
    firmware = parse_release(
        {
            "tag_name": "2.1.0c",
            "name": "2.1.0c",
            "html_url": "https://github.com/Carvera-Community/Carvera_Community_Firmware/releases/tag/2.1.0c",
            "body": "## Fixed\n- Homing",
            "published_at": "2024-05-02T00:00:00Z",
            "prerelease": False,
            "draft": False,
            "assets": [
                {
                    "name": "firmware-2.1.0c.bin",
                    "size": 10,
                    "browser_download_url": "https://example.test/firmware.bin",
                    "digest": "sha256:" + "ab" * 32,
                    "content_type": "application/octet-stream",
                }
            ],
        }
    )
    fetch_c = FetchResult(releases=(controller,), from_cache=False, etag_hit=False, error=None, fetched_at=None)
    fetch_f = FetchResult(releases=(firmware,), from_cache=False, etag_hit=False, error=None, fetched_at=None)
    return snapshot_from_fetches(
        fetch_c,
        fetch_f,
        current_controller="2.1.0",
        current_firmware="2.0.0c",
        include_prereleases=False,
        platform_key="linux-x64",
    )


def test_update_center_tabs_normal_and_compact(kivy_app, connected_idle_state):
    root = kivy_app.root
    popup = root.upgrade_popup
    snapshot = _snapshot()
    root._update_snapshot = snapshot
    popup.apply_snapshot(snapshot)

    def _open_without_network():
        popup.open()

    root.open_update_popup = _open_without_network
    try:
        popup.open()
        pump_frames(10)
        # The session window stays ~1920px; the shell layout will not shrink to
        # 480px. Drive compact from an explicit width and ignore size events.
        Window.unbind(size=popup._on_window_size)
        popup.set_compact_from_window(width=1920)
        popup.set_tab("controller")
        pump_frames(5)
        assert popup._is_open
        assert popup.active_tab == "controller"
        assert popup.ids.footer_actions.children
        assert not popup.compact
        assert "Current version" in popup.controller_tab_path
        assert popup.notes_link_text == "View release on GitHub"
        notes = popup.ids.notes_list.data
        linked = next(item for item in notes if item.get("links"))
        # Wide session window keeps this URL on one line (~dp(28) on density-1 CI).
        assert linked["height"] >= dp(28)
        row = next(item for item in format_release_notes(snapshot.controller.latest.body) if item.links)
        assert _measure_note_height(row, dp(120)) > _measure_note_height(row, dp(2000))
        assert linked["links"][0].startswith("https://")
        assert "[ref=0]" in linked["markup_text"]
        opened = []
        root.open_url = opened.append
        note_row = UpdateNotesRow()
        note_row.links = list(linked["links"])
        note_row.open_note_link("0")
        assert opened == [linked["links"][0]]
        assert all(
            "Check for updates" not in getattr(child, "btn_text", "") for child in popup.ids.footer_actions.children
        )
        assert all(
            "View release on GitHub" not in getattr(child, "btn_text", "")
            for child in popup.ids.footer_actions.children
        )

        popup.set_tab("firmware")
        pump_frames(5)
        assert popup.active_tab == "firmware"
        assert popup.firmware_notify or popup.controller_notify

        popup.set_compact_from_window(width=480)
        popup._sync_chrome()
        pump_frames(5)
        assert popup.compact
        assert popup.size_hint[0] >= 0.9
        popup.set_tab("controller")
        pump_frames(5)
        assert popup.active_tab == "controller"
    finally:
        popup.dismiss()
        pump_frames(5)


def test_firmware_config_history_lists_current_machine_and_exports(kivy_app, monkeypatch, tmp_path):
    machine = kivy_app.session
    popup = machine.upgrade_popup
    history = ConfigHistory(tmp_path / "app-data")
    cache = tmp_path / "downloaded.txt"
    previous = b"# recover this version\r\nsetting 100\r\n"
    for key, contents in (
        ("one", previous),
        ("one", b"setting 200\n"),
        ("two", b"other machine\n"),
    ):
        cache.write_bytes(contents)
        history.record(key, cache)

    active_key = ["one"]
    monkeypatch.setattr(kivy_app, "config_history", history)
    monkeypatch.setattr(machine, "machine_config_history_key", lambda: active_key[0])
    monkeypatch.setattr(
        machine,
        "_confirmed_config_snapshot",
        (getattr(machine.controller, "thread", None), "one", history.snapshots("one")[0]),
        raising=False,
    )
    monkeypatch.setattr(machine, "state", "Run")
    messages = []
    monkeypatch.setattr(machine, "show_message_popup", lambda message, _disabled: messages.append(message))

    def show_history():
        buttons = {child.btn_text: child for child in popup.ids.footer_actions.children}
        assert buttons["Back up machine configuration…"].disabled
        assert not buttons["Config history"].disabled
        buttons["Config history"].dispatch("on_release")
        pump_frames(8)
        return next(child for child in Window.children if isinstance(child, ConfigHistoryPopup))

    popup.open()
    try:
        popup.set_tab("firmware")
        dialog = show_history()
        snapshots = dialog.ids.snapshots
        assert dialog.collide_point(*snapshots.pos), "The history list starts outside the dialog"
        assert dialog.collide_point(snapshots.right, snapshots.top)
        assert [row["snapshot"].path.read_bytes() for row in snapshots.data] == [
            b"setting 200\n",
            previous,
        ]
        assert all(row["timestamp"] for row in snapshots.data)
        assert [row["badge"] for row in snapshots.data] == ["Current", ""]
        assert any(
            getattr(child, "text", "") == "Current"
            for item in snapshots.walk()
            if isinstance(item, ConfigHistoryRow)
            for child in item.children
        )
        row = next(
            item
            for item in snapshots.walk()
            if isinstance(item, ConfigHistoryRow) and item.snapshot.path.read_bytes() == previous
        )
        save = next(child for child in row.children if getattr(child, "btn_text", "") == "Save…")
        assert snapshots.collide_point(*save.to_window(*save.center))
        save.dispatch("on_release")
        pump_frames(8)
        picker = next(
            child for child in Window.children if isinstance(child, Popup) and child.title == "Save config snapshot"
        )
        chooser = picker.content.ids.fc
        chooser._show_progress()
        progress = next(child for child in chooser.children if isinstance(child, LocalFilePickerProgress))
        fill = next(instruction for instruction in progress.canvas.before.children if isinstance(instruction, Color))
        assert fill.rgba == pytest.approx(kivy_app.theme.panel_inset)
        chooser._hide_progress()
        chooser.path = str(tmp_path)
        assert picker.content.ids.ti_filename.text == "config.txt"
        destination = tmp_path / "config.txt"
        destination.write_bytes(b"existing")
        picker.content.ids.btn_confirm.dispatch("on_release")
        assert destination.read_bytes() == b"existing"
        machine.confirm_popup.confirm()
        assert destination.read_bytes() == previous
        assert messages == ["Config snapshot saved."]
        machine.confirm_popup.dismiss(animation=False)
        dialog.dismiss(animation=False)

        active_key[0] = "two"
        dialog = show_history()
        assert [row["snapshot"].path.read_bytes() for row in dialog.ids.snapshots.data] == [b"other machine\n"]
        assert [row["badge"] for row in dialog.ids.snapshots.data] == [""]
        dialog.dismiss(animation=False)

        active_key[0] = "unknown"
        dialog = show_history()
        assert dialog.ids.snapshots.data == []
        assert dialog.empty_text == "No config history for this machine yet."
        empty_label = dialog.ids.empty_history
        assert dialog.collide_point(*empty_label.pos)
        assert dialog.collide_point(empty_label.right, empty_label.top)
    finally:
        for child in list(Window.children):
            if (
                isinstance(child, ConfigHistoryPopup)
                or isinstance(child, Popup)
                and child.title == "Save config snapshot"
            ):
                child.dismiss(animation=False)
        machine.confirm_popup.dismiss(animation=False)
        popup.dismiss(animation=False)
        pump_frames(5)


def _prerelease_snapshot(*, current_controller="2.1.0", current_firmware="2.0.0c"):
    """Build a snapshot with configurable current versions for prerelease tests."""
    controller = parse_release(
        {
            "tag_name": "v2.2.0",
            "name": "v2.2.0",
            "html_url": "https://github.com/Carvera-Community/Carvera_Controller/releases/tag/v2.2.0",
            "body": "## Added\n- Update Center",
            "published_at": "2024-05-01T00:00:00Z",
            "prerelease": False,
            "draft": False,
            "assets": [],
        }
    )
    firmware = parse_release(
        {
            "tag_name": "2.1.0c",
            "name": "2.1.0c",
            "html_url": "https://github.com/example/repo/releases/tag/2.1.0c",
            "body": "## Fixed\n- Homing",
            "published_at": "2024-05-02T00:00:00Z",
            "prerelease": False,
            "draft": False,
            "assets": [],
        }
    )
    fetch_c = FetchResult(releases=(controller,), from_cache=False, etag_hit=False, error=None, fetched_at=None)
    fetch_f = FetchResult(releases=(firmware,), from_cache=False, etag_hit=False, error=None, fetched_at=None)
    return snapshot_from_fetches(
        fetch_c,
        fetch_f,
        current_controller=current_controller,
        current_firmware=current_firmware,
        include_prereleases=False,
        platform_key="linux-x64",
    )


def _save_and_clear_prerelease_config(popup):
    """Save the current prerelease config and remove it to simulate a fresh install."""
    saved = (
        Config.get("carvera", CONFIG_INCLUDE_PRERELEASES)
        if Config.has_option("carvera", CONFIG_INCLUDE_PRERELEASES)
        else None
    )
    if Config.has_option("carvera", CONFIG_INCLUDE_PRERELEASES):
        Config.remove_option("carvera", CONFIG_INCLUDE_PRERELEASES)
    popup.include_prereleases = False
    return saved


def _restore_prerelease_config(popup, saved):
    """Restore prerelease config after a test."""
    if saved is not None:
        Config.set("carvera", CONFIG_INCLUDE_PRERELEASES, saved)
    elif Config.has_option("carvera", CONFIG_INCLUDE_PRERELEASES):
        Config.remove_option("carvera", CONFIG_INCLUDE_PRERELEASES)
    popup.include_prereleases = False
    popup.dismiss()


def test_rc_firmware_auto_enables_include_prereleases(kivy_app, connected_idle_state):
    """When the machine runs RC firmware and the user hasn't explicitly
    configured the prerelease setting, include_prereleases defaults to on."""
    popup = kivy_app.root.upgrade_popup
    saved = _save_and_clear_prerelease_config(popup)
    try:
        popup.apply_snapshot(_prerelease_snapshot(current_firmware="2.1.0c-RC1"))
        pump_frames(5)
        assert popup.include_prereleases is True
    finally:
        _restore_prerelease_config(popup, saved)
        pump_frames(5)


def test_rc_controller_auto_enables_include_prereleases(kivy_app, connected_idle_state):
    """When the controller app is an RC/dev build and the user hasn't explicitly
    configured the prerelease setting, include_prereleases defaults to on."""
    popup = kivy_app.root.upgrade_popup
    saved = _save_and_clear_prerelease_config(popup)
    try:
        popup.apply_snapshot(_prerelease_snapshot(current_controller="v2.2.0-RC1"))
        pump_frames(5)
        assert popup.include_prereleases is True
    finally:
        _restore_prerelease_config(popup, saved)
        pump_frames(5)


def test_dev_firmware_auto_enables_include_prereleases(kivy_app, connected_idle_state):
    """A DEV firmware build also triggers the prerelease default."""
    popup = kivy_app.root.upgrade_popup
    saved = _save_and_clear_prerelease_config(popup)
    try:
        popup.apply_snapshot(_prerelease_snapshot(current_firmware="2.1.0c-DEV1"))
        pump_frames(5)
        assert popup.include_prereleases is True
    finally:
        _restore_prerelease_config(popup, saved)
        pump_frames(5)


def test_stable_versions_do_not_auto_enable_prereleases(kivy_app, connected_idle_state):
    """When both versions are stable, include_prereleases stays off."""
    popup = kivy_app.root.upgrade_popup
    saved = _save_and_clear_prerelease_config(popup)
    try:
        popup.apply_snapshot(_prerelease_snapshot(current_controller="2.1.0", current_firmware="2.0.0c"))
        pump_frames(5)
        assert popup.include_prereleases is False
    finally:
        _restore_prerelease_config(popup, saved)
        pump_frames(5)


def test_prerelease_auto_enable_respects_explicit_user_setting(kivy_app, connected_idle_state):
    """When the user explicitly disabled prereleases, running RC/dev software
    should not override their choice."""
    popup = kivy_app.root.upgrade_popup
    saved = _save_and_clear_prerelease_config(popup)
    try:
        Config.set("carvera", CONFIG_INCLUDE_PRERELEASES, "0")
        popup.include_prereleases = False

        popup.apply_snapshot(_prerelease_snapshot(current_firmware="2.1.0c-RC1"))
        pump_frames(5)
        assert popup.include_prereleases is False
    finally:
        _restore_prerelease_config(popup, saved)
        pump_frames(5)
