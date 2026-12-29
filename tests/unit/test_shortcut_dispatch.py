import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from kivy.uix.modalview import ModalView

from carveracontroller.addons.cmm_workbench.ui.CMMWorkbenchPopup import JogCMMWorkbenchPopup
from carveracontroller.addons.keyboard_shortcuts.bindings import KeyChord, ShortcutBindings
from carveracontroller.addons.keyboard_shortcuts.manager import ShortcutManager
from carveracontroller.Controller import Controller
from carveracontroller.main import JogSpeedDropDown, MachineSession, batch_percents, format_byte_count
from carveracontroller.Utils import digitize_v


def _root():
    root = SimpleNamespace()
    root.controller = SimpleNamespace(stopContinuousJog=Mock())
    root.keyboard_jog_control = True
    root.is_jogging_enabled = Mock(return_value=True)
    root.perform_keyboard_jog = Mock()
    root.adjust_jog_setting = Mock()
    root.open_online_docs = Mock()
    root.open_start_job_popup = Mock()
    root.open_file_browser = Mock(return_value=True)
    root.open_mdi = Mock()
    root.open_gcode = Mock()
    root.open_control = Mock()
    root.toggle_keyboard_jog_control = Mock(return_value=True)
    root.toggle_jog_mode = Mock(return_value=True)
    root._is_popup_open = Mock(return_value=False)
    root.manual_cmd = SimpleNamespace(focus=False, hint_text="")
    root.config_popup = SimpleNamespace(open=Mock())
    root.can_send_mdi_command = Mock(return_value=True)
    return root


def _manager(root=None):
    manager = ShortcutManager(root or _root())
    manager.bindings = ShortcutBindings()
    manager._text_input_has_focus = Mock(return_value=False)
    return manager


def _primary_modifiers():
    return list(KeyChord(",", ("primary",)).resolved_modifiers())


def test_global_documentation_shortcut_is_dispatched_and_consumed():
    manager = _manager()
    assert manager.on_key_down(None, 282, 0, "", []) is True
    manager.root.open_online_docs.assert_called_once_with()


def test_held_global_shortcut_only_dispatches_once_until_key_up():
    manager = _manager()

    assert manager.on_key_down(None, 282, 0, "", []) is True
    assert manager.on_key_down(None, 282, 0, "", []) is True
    manager.root.open_online_docs.assert_called_once_with()

    assert manager.on_key_up(None, 282) is True
    assert manager.on_key_down(None, 282, 0, "", []) is True
    assert manager.root.open_online_docs.call_count == 2


def test_global_action_stops_active_keyboard_jog():
    manager = _manager()
    manager.on_key_down(None, 275, 0, "", [])

    assert manager.on_key_down(None, 282, 0, "", []) is True

    manager.root.controller.stopContinuousJog.assert_called_once_with()
    manager.root.open_online_docs.assert_called_once_with()


def test_global_settings_and_mdi_shortcuts_dispatch_when_available():
    manager = _manager()

    assert manager.on_key_down(None, 44, 54, ",", _primary_modifiers()) is True
    manager.root.config_popup.open.assert_called_once_with()
    assert manager.on_key_up(None, 44) is True

    assert manager.on_key_down(None, ord("m"), 16, "m", ["ctrl"]) is True
    manager.root.open_mdi.assert_called_once_with()
    assert manager.on_key_up(None, ord("m")) is True

    assert manager.on_key_down(None, ord("g"), 10, "g", ["ctrl"]) is True
    manager.root.open_gcode.assert_called_once_with()


def test_file_browser_and_keyboard_jog_toggle_shortcuts_dispatch():
    manager = _manager()

    assert manager.on_key_down(None, ord("o"), 18, "o", ["ctrl"]) is True
    manager.root.open_file_browser.assert_called_once_with()
    assert manager.on_key_up(None, ord("o")) is True

    assert manager.on_key_down(None, ord("j"), 13, "j", ["ctrl"]) is True
    manager.root.toggle_keyboard_jog_control.assert_called_once_with()
    assert manager.on_key_up(None, ord("j")) is True

    manager.root.keyboard_jog_control = False
    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    manager.root.toggle_jog_mode.assert_called_once_with()


def test_file_browser_shortcut_propagates_when_browser_is_unavailable():
    manager = _manager()
    manager.root.open_file_browser.return_value = False

    assert manager.on_key_down(None, ord("o"), 18, "o", ["ctrl"]) is False


def test_keyboard_jog_toggle_shortcut_propagates_when_control_is_unavailable():
    manager = _manager()
    manager.root.toggle_keyboard_jog_control.return_value = False

    assert manager.on_key_down(None, ord("j"), 13, "j", ["ctrl"]) is False


def test_switch_jog_mode_shortcut_dispatches_without_starting_a_jog():
    manager = _manager()

    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    manager.root.toggle_jog_mode.assert_called_once_with()
    manager.root.perform_keyboard_jog.assert_not_called()
    manager.root.controller.stopContinuousJog.assert_not_called()


def test_held_switch_jog_mode_shortcut_only_dispatches_once_until_key_up():
    manager = _manager()

    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    manager.root.toggle_jog_mode.assert_called_once_with()

    assert manager.on_key_up(None, ord("k")) is True
    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    assert manager.root.toggle_jog_mode.call_count == 2


def test_switch_jog_mode_shortcut_stops_an_active_keyboard_jog():
    manager = _manager()
    manager.on_key_down(None, 275, 0, "", [])

    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True

    manager.root.controller.stopContinuousJog.assert_called_once_with()
    manager.root.toggle_jog_mode.assert_called_once_with()
    manager.root.perform_keyboard_jog.assert_called_once_with("jog_x_positive")


def test_switch_jog_mode_shortcut_propagates_when_mode_is_unavailable():
    manager = _manager()
    manager.root.toggle_jog_mode.return_value = False

    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is False


def test_switch_jog_mode_shortcut_dispatches_when_keyboard_jogging_is_off():
    manager = _manager()
    manager.root.keyboard_jog_control = False

    assert manager.on_key_down(None, ord("k"), 0, "k", ["ctrl"]) is True
    manager.root.toggle_jog_mode.assert_called_once_with()


def test_unmodified_printable_global_shortcut_is_suppressed_while_typing():
    manager = _manager()
    manager.bindings.assign("open_start_job", KeyChord("s"))
    manager._text_input_has_focus.return_value = True

    assert manager.on_key_down(None, ord("s"), 0, "s", []) is False
    manager.root.open_start_job_popup.assert_not_called()


@pytest.mark.parametrize(
    ("chord", "key", "codepoint", "modifiers"),
    [
        (KeyChord("s", ("shift",)), ord("s"), "S", ["shift"]),
        (KeyChord("spacebar"), 32, " ", []),
    ],
)
def test_text_producing_global_shortcut_is_suppressed_while_typing(chord, key, codepoint, modifiers):
    manager = _manager()
    manager.bindings.assign("open_start_job", chord)
    manager._text_input_has_focus.return_value = True

    assert manager.on_key_down(None, key, 0, codepoint, modifiers) is False
    manager.root.open_start_job_popup.assert_not_called()


def test_mdi_send_and_newline_are_exact_and_context_scoped():
    manager = _manager()
    widget = SimpleNamespace(focus=True, send_mdi_command=Mock(), insert_text=Mock())

    assert manager.handle_mdi_keydown(widget, 13, ["ctrl"], "\r") is True
    widget.send_mdi_command.assert_called_once_with()
    assert manager.handle_mdi_keydown(widget, 13, [], "\r") is True
    widget.insert_text.assert_called_once_with("\n")
    assert manager.handle_mdi_keydown(widget, 13, ["ctrl", "shift"], "\r") is True
    widget.insert_text.assert_called_once_with("\n")


def test_remapped_mdi_newline_suppresses_text_inputs_builtin_enter_behavior():
    manager = _manager()
    manager.bindings.assign("mdi_newline", KeyChord("enter", ("shift",)))
    widget = SimpleNamespace(focus=True, send_mdi_command=Mock(), insert_text=Mock())

    assert manager.handle_mdi_keydown(widget, 13, [], "\r") is True
    widget.insert_text.assert_not_called()
    assert manager.handle_mdi_keydown(widget, 13, ["shift"], "\r") is True
    widget.insert_text.assert_called_once_with("\n")


def test_unbound_mdi_newline_restores_text_inputs_builtin_enter_behavior():
    manager = _manager()
    manager.bindings.assign("mdi_newline", None)
    widget = SimpleNamespace(focus=True, send_mdi_command=Mock(), insert_text=Mock())

    assert manager.handle_mdi_keydown(widget, 13, [], "\r") is False
    widget.insert_text.assert_not_called()


def test_mdi_send_is_consumed_but_not_sent_when_machine_state_blocks_it():
    manager = _manager()
    manager.root.can_send_mdi_command.return_value = False
    widget = SimpleNamespace(focus=True, send_mdi_command=Mock(), insert_text=Mock())

    assert manager.handle_mdi_keydown(widget, 13, ["ctrl"], "\r") is True
    widget.send_mdi_command.assert_not_called()


def test_reloading_bindings_updates_the_mdi_hint():
    manager = _manager()
    raw = '{"version":1,"bindings":{"mdi_send":{"key":"f2","modifiers":[]}}}'

    def _config_get(_section, key, fallback=""):
        if key == "keyboard_shortcuts":
            return raw
        return fallback

    with patch("carveracontroller.addons.keyboard_shortcuts.manager.Config.get", side_effect=_config_get):
        manager.reload_from_config()

    assert manager.root.manual_cmd.hint_text == "Enter command... <F2 to send>"


def test_jog_press_repeat_release_and_disable_are_safe():
    manager = _manager()

    assert manager.on_key_down(None, 275, 0, "", []) is True
    assert manager.on_key_down(None, 275, 0, "", []) is True
    manager.root.perform_keyboard_jog.assert_called_once_with("jog_x_positive")

    assert manager.on_key_up(None, 275) is True
    manager.root.controller.stopContinuousJog.assert_called_once_with()

    manager.on_key_down(None, 275, 0, "", [])
    manager.release_all_jogs()
    assert manager.root.controller.stopContinuousJog.call_count == 2


def test_jog_propagates_without_motion_when_context_blocks_it():
    manager = _manager()
    manager.root.is_jogging_enabled.return_value = False
    assert manager.on_key_down(None, 275, 0, "", []) is False
    manager.root.perform_keyboard_jog.assert_not_called()

    manager._text_input_has_focus.return_value = True
    assert manager.on_key_down(None, 275, 0, "", []) is False
    manager._text_input_has_focus.return_value = False
    manager.root.keyboard_jog_control = False
    assert manager.on_key_down(None, 275, 0, "", []) is False


def test_jog_release_does_not_depend_on_current_modifiers():
    manager = _manager()
    manager.bindings.assign("jog_x_positive", KeyChord("right", ("ctrl",)))
    manager.on_key_down(None, 275, 0, "", ["ctrl"])
    assert manager.on_key_up(None, 275, 0, "", []) is True
    manager.root.controller.stopContinuousJog.assert_called_once_with()


def test_blocking_modal_stops_jog_and_held_repeat_cannot_restart_it():
    manager = _manager()
    modal = ModalView()
    modal._is_open = True

    assert manager.on_key_down(None, 275, 0, "", []) is True
    manager.on_window_children(None, [modal])
    manager.root.controller.stopContinuousJog.assert_called_once_with()

    # Repeats from the physical key that was held while the modal opened must
    # remain suppressed until its matching key-up arrives.
    assert manager.on_key_down(None, 275, 0, "", []) is True
    manager.root.perform_keyboard_jog.assert_called_once_with("jog_x_positive")
    assert manager.on_key_up(None, 275) is True

    assert manager.on_key_down(None, 275, 0, "", []) is True
    assert manager.root.perform_keyboard_jog.call_count == 2


def test_modal_that_explicitly_allows_external_jog_does_not_stop_it():
    class JogModal(ModalView):
        def allows_external_jog(self):
            return True

    manager = _manager()
    modal = JogModal()
    modal._is_open = True

    manager.on_key_down(None, 275, 0, "", [])
    manager.on_window_children(None, [modal])

    manager.root.controller.stopContinuousJog.assert_not_called()


def test_cmm_jog_overlay_remains_an_external_jog_context():
    overlay = SimpleNamespace(_is_open=True)
    overlay.allows_external_jog = lambda: JogCMMWorkbenchPopup.allows_external_jog(overlay)
    parent = SimpleNamespace(allows_external_jog=lambda: True)
    root = SimpleNamespace(_open_popups=lambda: [parent, overlay])

    assert MachineSession._popup_prevents_jogging(root) is False


def test_blocking_modal_wins_when_another_modal_allows_external_jog():
    allowed = SimpleNamespace(allows_external_jog=lambda: True)
    blocked = SimpleNamespace()
    root = SimpleNamespace(_open_popups=lambda: [allowed, blocked])

    assert MachineSession._popup_prevents_jogging(root) is True


def test_second_jog_key_does_not_interrupt_the_active_direction():
    manager = _manager()

    manager.on_key_down(None, 275, 0, "", [])
    manager.on_key_down(None, 273, 0, "", [])
    manager.root.perform_keyboard_jog.assert_called_once_with("jog_x_positive")

    assert manager.on_key_up(None, 273) is True
    manager.root.controller.stopContinuousJog.assert_not_called()
    assert manager.on_key_up(None, 275) is True
    manager.root.controller.stopContinuousJog.assert_called_once_with()


def test_window_focus_loss_stops_jog_and_clears_stale_key_state():
    manager = _manager()

    manager.on_key_down(None, 275, 0, "", [])
    manager.on_window_focus(None, False)

    manager.root.controller.stopContinuousJog.assert_called_once_with()
    assert manager._held_jog_keys == set()
    assert manager.on_key_down(None, 275, 0, "", []) is True
    assert manager.root.perform_keyboard_jog.call_count == 2


def test_blocked_global_shortcut_is_not_consumed():
    manager = _manager()
    manager.root._is_popup_open.return_value = True

    assert manager.on_key_down(None, 44, 0, ",", _primary_modifiers()) is False
    manager.root.config_popup.open.assert_not_called()
    assert manager.on_key_down(None, ord("g"), 0, "g", ["ctrl"]) is False
    manager.root.open_gcode.assert_not_called()
    assert manager.on_key_down(None, ord("m"), 0, "m", ["ctrl"]) is False
    manager.root.open_mdi.assert_not_called()


def test_open_file_browser_matches_the_existing_file_button_behavior():
    popup = SimpleNamespace(open_for_jobs=Mock())
    root = SimpleNamespace(file_popup=popup, _is_popup_open=Mock(return_value=False), state="Idle", playing=False)

    assert MachineSession.open_file_browser(root) is True

    popup.open_for_jobs.assert_called_once_with()


def test_open_file_browser_is_blocked_when_the_file_button_would_be_unavailable():
    popup = SimpleNamespace(open_for_jobs=Mock())
    root = SimpleNamespace(file_popup=popup, _is_popup_open=Mock(return_value=False), state="Pause", playing=False)

    assert MachineSession.open_file_browser(root) is False

    popup.open_for_jobs.assert_not_called()


def test_stale_progress_finish_does_not_close_the_next_file():
    popup = SimpleNamespace(
        progress_text="",
        progress_value=0,
        btn_cancel=SimpleNamespace(disabled=False),
        cancel=None,
        open=Mock(),
        dismiss=Mock(),
    )
    root = SimpleNamespace(progress_popup=popup, _progress_epoch=0)

    MachineSession.progressStart(root, "Uploading\nfirst.nc", None)
    first_epoch = root._progress_epoch
    MachineSession.progressStart(root, "Uploading\nsecond.nc", None)
    MachineSession._finish_progress(root, first_epoch)

    popup.dismiss.assert_not_called()
    assert popup.progress_text == "Uploading\nsecond.nc"
    MachineSession._finish_progress(root, root._progress_epoch)
    popup.dismiss.assert_called_once()


def test_batch_progress_uses_byte_sizes():
    file_pct, batch_pct = batch_percents(1000, 1000, 50, 4000)
    assert file_pct == 50
    assert batch_pct == 37.5
    assert batch_percents(0, 0, 40, 0) == (40, 0.0)
    assert format_byte_count(1536) == "1.5 KB"
    assert format_byte_count(2 * 1024 * 1024) == "2.0 MB"


def test_unknown_file_sizes_still_move_the_batch_bar():
    root, popup = _batch_download_root()
    root._batch_files = [("a.nc", 0), ("b.nc", 0)]
    root._batch_total_bytes = 0
    MachineSession._apply_batch_file_percent(root, 50)
    assert popup.file_value == 50
    assert popup.batch_value == 25
    assert popup.batch_text == "All files"

    MachineSession._complete_current_batch_file(root)
    assert root._batch_index == 1
    assert popup.batch_value == 50

    MachineSession._complete_current_batch_file(root)
    assert popup.batch_value == 100


def test_batch_decompress_does_not_rewind_the_overall_bar():
    root, popup = _batch_download_root()
    root._batch_kind = "upload"
    MachineSession._apply_batch_file_percent(root, 100)
    assert popup.batch_value == 50

    MachineSession._apply_batch_decompress_percent(root, 0, 5)
    assert popup.file_value == 5
    assert popup.batch_value == 50
    assert popup.file_text.startswith("Decompressing")

    MachineSession.progressUpdate(root, 20, "", False)
    assert popup.file_value == 5
    assert popup.batch_value == 50

    MachineSession._complete_current_batch_file(root)
    MachineSession._apply_batch_decompress_percent(root, 0, 80)
    assert root._batch_index == 1
    assert popup.file_value == 0
    assert popup.batch_value == 50


def test_batch_upload_missing_file_closes_the_popup(monkeypatch):
    scheduled = []

    def schedule_once(callback, _timeout=0):
        scheduled.append(callback)

    monkeypatch.setattr("carveracontroller.main.Clock.schedule_once", schedule_once)
    popup = SimpleNamespace(
        file_text="",
        file_value=0,
        batch_text="",
        batch_value=0,
        _is_open=True,
        open=Mock(),
        dismiss=Mock(),
        ids={},
    )
    messages = []
    root = SimpleNamespace(
        uploading_file="/tmp/does-not-exist-batch.nc",
        _uploading_firmware=False,
        _batch_kind="upload",
        _batch_upload=True,
        _batch_file_active=True,
        _batch_files=[("/tmp/does-not-exist-batch.nc", 10), ("/tmp/b.nc", 10)],
        _batch_index=0,
        _batch_stop=False,
        _pending_uploads=["/tmp/b.nc"],
        uploading=False,
        batch_progress_popup=popup,
        file_popup=SimpleNamespace(refresh_machine=Mock()),
        controller=SimpleNamespace(log=SimpleNamespace(put=Mock())),
        show_message_popup=lambda text, *_args, **_kwargs: messages.append(text),
    )
    root._cleanup_firmware_temp = lambda **_kwargs: None
    _bind_makera(root, "doUpload", "_fail_batch_transfer", "_end_batch_progress", "_batch_unstarted_note")
    MachineSession.doUpload(root, None)

    assert root._batch_file_active is False
    assert root._pending_uploads == []
    assert root._batch_stop is True
    for callback in scheduled:
        callback(0)
    assert messages == ["Upload file error!\n\nThe remaining file was not uploaded."]
    popup.dismiss.assert_called_once()
    root.file_popup.refresh_machine.assert_called_once()


def _bind_makera(root, *names):
    for name in names:
        setattr(root, name, getattr(MachineSession, name).__get__(root))


def _batch_download_root():
    popup = SimpleNamespace(
        file_text="",
        file_value=0,
        batch_text="",
        batch_value=0,
        _is_open=True,
        open=Mock(),
        dismiss=Mock(),
        ids={},
    )
    root = SimpleNamespace(
        batch_progress_popup=popup,
        _batch_kind="download",
        _batch_files=[("a.nc", 1000), ("b.nc", 1000)],
        _batch_index=0,
        _batch_completed_bytes=0,
        _batch_total_bytes=2000,
        _batch_stop=False,
        _batch_file_active=False,
        downloading_file="",
        downloading_size=1000,
        downloading_config=False,
        file_popup=SimpleNamespace(_size_for_path=lambda _path: 1000),
    )
    _bind_makera(
        root,
        "_post_download_progress",
        "_apply_download_batch_progress",
        "_apply_batch_file_percent",
        "_complete_current_batch_file",
        "_finish_batch_file_on_ui",
        "_end_batch_progress",
        "_download_files_worker",
        "_batch_bar_state",
        "_batch_bytes_caption",
        "_apply_batch_decompress_percent",
    )
    return root, popup


def test_stale_download_progress_does_not_fill_the_next_file():
    root, popup = _batch_download_root()

    MachineSession._apply_batch_file_percent(root, 100)
    assert popup.file_value == 100
    assert popup.batch_value == 50

    MachineSession._complete_current_batch_file(root)
    assert root._batch_index == 1
    assert root._batch_completed_bytes == 1000
    assert popup.file_value == 0
    assert popup.batch_value == 50

    MachineSession._apply_download_batch_progress(root, 0, 100)
    assert popup.file_value == 0
    assert popup.batch_value == 50

    MachineSession._apply_download_batch_progress(root, 1, 25)
    assert popup.file_value == 25
    assert popup.batch_value == 62.5


def test_batch_download_worker_counts_a_file_only_after_its_progress_is_applied(monkeypatch):
    root, popup = _batch_download_root()
    pending = []
    pending_lock = threading.Lock()

    def schedule_once(callback, _timeout=0):
        with pending_lock:
            pending.append(callback)

    monkeypatch.setattr("carveracontroller.main.Clock.schedule_once", schedule_once)

    entered = threading.Event()
    release = threading.Event()
    calls = {"n": 0}

    def fake_download(remote_path, _dest, show_progress=True, open_after=True):
        MachineSession.downloadCallback(root, remote_path, 1000, 1, 0)
        calls["n"] += 1
        if calls["n"] == 1:
            entered.set()
            release.wait(2)
        return 1

    root.doDownload = fake_download
    worker = threading.Thread(target=lambda: root._download_files_worker([("a.nc", "a"), ("b.nc", "b")]))
    worker.start()
    try:
        assert entered.wait(2)
        assert root._batch_index == 0
        assert root._batch_completed_bytes == 0
        release.set()

        end = time.monotonic() + 2
        while time.monotonic() < end:
            with pending_lock:
                if len(pending) >= 2:
                    break
            time.sleep(0.005)
        else:
            raise AssertionError("file completion was not queued")
        assert root._batch_completed_bytes == 0
        assert root._batch_index == 0

        with pending_lock:
            progress_cb, finish_cb = pending[0], pending[1]
            del pending[:2]
        progress_cb(0)
        assert popup.file_value == 100
        assert popup.batch_value == 50
        finish_cb(0)
        assert root._batch_index == 1
        assert root._batch_completed_bytes == 1000
        assert popup.file_value == 0
        assert popup.batch_value == 50

        end = time.monotonic() + 2
        while worker.is_alive() and time.monotonic() < end:
            with pending_lock:
                queued = pending[:]
                pending.clear()
            for callback in queued:
                callback(0)
            time.sleep(0.005)
    finally:
        release.set()
        end = time.monotonic() + 2
        while worker.is_alive() and time.monotonic() < end:
            with pending_lock:
                queued = pending[:]
                pending.clear()
            for callback in queued:
                callback(0)
            time.sleep(0.005)
        worker.join(0.2)
    assert not worker.is_alive()
    assert popup.batch_value == 100


def test_open_videos_browser_uses_the_machine_videos_folder():
    popup = SimpleNamespace(open_for_videos=Mock())
    root = SimpleNamespace(
        file_popup=popup, _is_popup_open=Mock(return_value=False), sd_videos_available=True, state="Idle", playing=False
    )

    assert MachineSession.open_videos_browser(root) is True

    popup.open_for_videos.assert_called_once_with()


def test_open_videos_browser_is_blocked_until_the_videos_folder_is_seen():
    popup = SimpleNamespace(open_for_videos=Mock())
    root = SimpleNamespace(
        file_popup=popup,
        _is_popup_open=Mock(return_value=False),
        sd_videos_available=False,
        state="Idle",
        playing=False,
    )

    assert MachineSession.open_videos_browser(root) is False

    popup.open_for_videos.assert_not_called()


def test_open_videos_browser_is_blocked_while_the_machine_is_busy():
    popup = SimpleNamespace(open_for_videos=Mock())
    root = SimpleNamespace(
        file_popup=popup,
        _is_popup_open=Mock(return_value=False),
        sd_videos_available=True,
        state="Pause",
        playing=False,
    )

    assert MachineSession.open_videos_browser(root) is False

    popup.open_for_videos.assert_not_called()


def test_start_job_applicability_and_opening():
    popup = SimpleNamespace(mode="", load_config=Mock(), open=Mock())
    root = SimpleNamespace(
        _is_popup_open=Mock(return_value=False),
        coord_popup=popup,
        state="Idle",
        selected_remote_filename="job.nc",
        playing=False,
    )
    root.can_open_start_job_popup = lambda: MachineSession.can_open_start_job_popup(root)

    assert MachineSession.can_open_start_job_popup(root) is True
    assert MachineSession.open_start_job_popup(root) is True

    assert popup.mode == "Run"
    popup.load_config.assert_called_once_with()
    popup.open.assert_called_once_with()


def test_start_job_is_blocked_without_idle_selected_file():
    popup = SimpleNamespace(mode="", load_config=Mock(), open=Mock())
    root = SimpleNamespace(_is_popup_open=Mock(return_value=False), coord_popup=popup)
    root.can_open_start_job_popup = lambda: MachineSession.can_open_start_job_popup(root)

    for state, filename, playing in (
        ("Run", "job.nc", True),
        ("Idle", "", False),
    ):
        root.state = state
        root.selected_remote_filename = filename
        root.playing = playing
        assert MachineSession.open_start_job_popup(root) is False
    popup.open.assert_not_called()


def test_mdi_machine_state_guard():
    root = SimpleNamespace(allow_mdi_while_machine_running="0", state="Run")
    assert MachineSession.can_send_mdi_command(root) is False
    root.allow_mdi_while_machine_running = None
    assert MachineSession.can_send_mdi_command(root) is False
    root.allow_mdi_while_machine_running = "1"
    assert MachineSession.can_send_mdi_command(root) is True


def test_applying_shortcuts_does_not_change_unrelated_mdi_permission():
    shortcut_manager = SimpleNamespace(reload_from_config=Mock())
    root = SimpleNamespace(
        controller_setting_change_list={"keyboard_shortcuts": "{}"},
        allow_mdi_while_machine_running="0",
        shortcut_manager=shortcut_manager,
        _update_macro_button_text=Mock(),
        _apply_file_browser_setting_changes=Mock(),
        config_popup=SimpleNamespace(btn_apply=SimpleNamespace(disabled=False)),
    )

    MachineSession.apply_controller_setting_changes(root)

    assert root.allow_mdi_while_machine_running == "0"
    shortcut_manager.reload_from_config.assert_called_once_with()
    assert root.controller_setting_change_list == {}


def test_applying_y_inversion_does_not_reload_current_shortcuts():
    shortcut_manager = SimpleNamespace(reload_from_config=Mock())
    root = SimpleNamespace(
        controller_setting_change_list={"invert_y_axis_jogging": "0"},
        shortcut_manager=shortcut_manager,
        _update_macro_button_text=Mock(),
        _apply_file_browser_setting_changes=Mock(),
        config_popup=SimpleNamespace(btn_apply=SimpleNamespace(disabled=False)),
    )
    app = SimpleNamespace(invert_y_axis_jogging=True)

    with patch("carveracontroller.main.App.get_running_app", return_value=app):
        MachineSession.apply_controller_setting_changes(root)

    assert app.invert_y_axis_jogging is False
    shortcut_manager.reload_from_config.assert_not_called()


def test_uninitialized_config_seeds_live_y_bindings_from_invert():
    values = {"keyboard_shortcuts": "", "invert_y_axis_jogging": "1"}

    def _config_get(_section, key, fallback=""):
        return values.get(key, fallback)

    with patch("carveracontroller.addons.keyboard_shortcuts.manager.Config.get", side_effect=_config_get):
        manager = ShortcutManager(_root())

    assert manager.bindings.binding_for("jog_y_positive") == KeyChord("up")
    assert manager.bindings.binding_for("jog_y_negative") == KeyChord("down")


def test_initialized_config_keeps_factory_y_bindings_when_invert_is_on():
    values = {"keyboard_shortcuts": '{"bindings":{},"version":1}', "invert_y_axis_jogging": "1"}

    def _config_get(_section, key, fallback=""):
        return values.get(key, fallback)

    with patch("carveracontroller.addons.keyboard_shortcuts.manager.Config.get", side_effect=_config_get):
        manager = ShortcutManager(_root())

    assert manager.bindings.binding_for("jog_y_positive") == KeyChord("down")
    assert manager.bindings.binding_for("jog_y_negative") == KeyChord("up")


def test_first_launch_persists_invert_aware_defaults_once():
    values = {"keyboard_shortcuts": "", "invert_y_axis_jogging": "1"}

    def _config_get(_section, key, fallback=""):
        return values.get(key, fallback)

    with (
        patch("carveracontroller.addons.keyboard_shortcuts.manager.Config.get", side_effect=_config_get),
        patch("carveracontroller.addons.keyboard_shortcuts.manager.config_write_one") as config_set,
    ):
        ShortcutManager.seed_config_if_uninitialized()
        persisted = config_set.call_args.args[2]
        values["keyboard_shortcuts"] = persisted
        config_set.reset_mock()
        ShortcutManager.seed_config_if_uninitialized()

    payload = json.loads(persisted)
    assert set(payload["bindings"]) == {"jog_y_positive", "jog_y_negative"}
    assert payload["bindings"]["jog_y_positive"] == {"key": "up", "modifiers": []}
    assert payload["bindings"]["jog_y_negative"] == {"key": "down", "modifiers": []}
    config_set.assert_not_called()


def test_first_launch_without_invert_persists_an_initialized_empty_map():
    values = {"keyboard_shortcuts": "", "invert_y_axis_jogging": "0"}

    def _config_get(_section, key, fallback=""):
        return values.get(key, fallback)

    with (
        patch("carveracontroller.addons.keyboard_shortcuts.manager.Config.get", side_effect=_config_get),
        patch("carveracontroller.addons.keyboard_shortcuts.manager.config_write_one") as config_set,
    ):
        ShortcutManager.seed_config_if_uninitialized()

    assert config_set.call_args.args == ("carvera", "keyboard_shortcuts", '{"bindings":{},"version":1}')


def test_keyboard_jog_commands_follow_action_sign_and_add_a_axis():
    controller = SimpleNamespace(jog=Mock())
    root = SimpleNamespace(
        controller=controller,
        step_xy=SimpleNamespace(text="10"),
        step_z=SimpleNamespace(text="1"),
        step_a=SimpleNamespace(text="90"),
    )

    MachineSession.perform_keyboard_jog(root, "jog_y_positive")
    MachineSession.perform_keyboard_jog(root, "jog_a_negative")
    assert controller.jog.call_args_list[0].args == ("Y10",)
    assert controller.jog.call_args_list[1].args == ("A-90",)

    controller.jog.reset_mock()
    MachineSession.perform_keyboard_jog(root, "jog_y_negative")
    MachineSession.perform_keyboard_jog(root, "jog_a_positive")

    assert [call.args for call in controller.jog.call_args_list] == [("Y-10",), ("A90",)]


def test_machine_state_change_stops_active_keyboard_jog():
    shortcut_manager = SimpleNamespace(release_all_jogs=Mock())
    root = SimpleNamespace(
        _machine_allows_jogging=Mock(return_value=False),
        shortcut_manager=shortcut_manager,
        jog_controls_enabled=True,
    )

    MachineSession.update_jog_controls_enabled(root)

    assert root.jog_controls_enabled is False
    shortcut_manager.release_all_jogs.assert_called_once_with()


def test_keyboard_jog_toggle_matches_button_availability_but_forced_disable_still_works():
    shortcut_manager = SimpleNamespace(release_all_jogs=Mock())
    root = SimpleNamespace(
        keyboard_jog_control=False,
        shortcut_manager=shortcut_manager,
        jog_controls_enabled=False,
        jog_keyboard_enable="normal",
    )

    assert MachineSession.toggle_keyboard_jog_control(root) is False
    assert root.keyboard_jog_control is False

    root.jog_controls_enabled = True
    assert MachineSession.toggle_keyboard_jog_control(root) is True
    assert root.keyboard_jog_control is True
    assert root.jog_keyboard_enable == "down"

    root.jog_controls_enabled = False
    assert MachineSession.toggle_keyboard_jog_control(root, True) is True

    assert root.keyboard_jog_control is False
    assert root.jog_keyboard_enable == "normal"
    shortcut_manager.release_all_jogs.assert_called_once_with()


def test_open_gcode_switches_to_the_file_tab_and_unfocuses_mdi():
    content = SimpleNamespace(transition=SimpleNamespace(direction=""), current="Control")
    cmd_manager = SimpleNamespace(transition=SimpleNamespace(direction=""), current="manual_cmd_page")
    root = SimpleNamespace(
        content=content,
        cmd_manager=cmd_manager,
        manual_cmd=SimpleNamespace(focus=True),
    )

    MachineSession.open_gcode(root)

    assert content.current == "File"
    assert cmd_manager.current == "gcode_cmd_page"
    assert root.manual_cmd.focus is False


def test_open_control_switches_to_the_control_page_and_unfocuses_mdi():
    root = SimpleNamespace(
        content=SimpleNamespace(transition=SimpleNamespace(direction=""), current="File"),
        manual_cmd=SimpleNamespace(focus=True),
    )

    MachineSession.open_control(root)

    assert root.content.current == "Control"
    assert root.manual_cmd.focus is False


def test_open_control_shortcut_is_blocked_by_popups():
    manager = _manager()
    assert manager.on_key_down(None, ord("h"), 0, "h", ["ctrl"]) is True
    manager.on_key_up(None, ord("h"))
    manager.root._is_popup_open.return_value = True
    assert manager.on_key_down(None, ord("h"), 0, "h", ["ctrl"]) is False
    manager.root.open_control.assert_called_once_with()


def test_jog_setting_shortcut_changes_one_step_per_press_without_moving():
    manager = _manager()

    assert manager.on_key_down(None, 273, 0, "", ["shift"]) is True
    assert manager.on_key_down(None, 273, 0, "", ["shift"]) is True
    assert manager.on_key_up(None, 273) is True

    manager.root.adjust_jog_setting.assert_called_once_with("step_xy_increase")
    manager.root.perform_keyboard_jog.assert_not_called()
    manager.root.controller.stopContinuousJog.assert_not_called()


def test_jog_setting_shortcut_needs_keyboard_jogging():
    manager = _manager()
    manager.root.keyboard_jog_control = False

    assert manager.on_key_down(None, 273, 0, "", ["shift"]) is False
    manager.root.adjust_jog_setting.assert_not_called()


@pytest.mark.parametrize("setting", ["step_xy", "step_z", "step_a"])
def test_step_size_shortcuts_stop_at_both_ends(setting):
    spinner = SimpleNamespace(text="1", values=["10", "1", "0.1"])
    root = SimpleNamespace(controller=SimpleNamespace(jog_mode=Controller.JOG_MODE_STEP), **{setting: spinner})

    seen = []
    for direction in ("increase", "increase", "decrease", "decrease", "decrease"):
        MachineSession.adjust_jog_setting(root, f"{setting}_{direction}")
        seen.append(spinner.text)
    assert seen == ["10", "10", "1", "0.1", "0.1"]

    root.controller.jog_mode = Controller.JOG_MODE_CONTINUOUS
    MachineSession.adjust_jog_setting(root, f"{setting}_increase")
    assert spinner.text == "0.1"


def test_jog_speed_shortcuts_follow_the_list_and_stop_at_both_ends():
    controller = SimpleNamespace(jog_speed=2000)
    options = [SimpleNamespace(speed=speed, text=str(speed)) for speed in (0, 10000, 2000, 1200)]
    # Kivy stores children in reverse order.
    drop_down = SimpleNamespace(controller=controller, container=SimpleNamespace(children=options[::-1]), select=Mock())
    drop_down.choose = lambda option: JogSpeedDropDown.choose(drop_down, option)
    drop_down.step = lambda offset: JogSpeedDropDown.step(drop_down, offset)
    root = SimpleNamespace(jog_speed_drop_down=drop_down)

    seen = []
    for direction in ("decrease", "decrease", "increase", "increase", "increase", "increase"):
        MachineSession.adjust_jog_setting(root, f"jog_speed_{direction}")
        seen.append(controller.jog_speed)
    assert seen == [1200, 1200, 2000, 10000, 0, 0]
    drop_down.select.assert_called_with("0")


@pytest.mark.parametrize(
    ("action_id", "method", "args"),
    [
        ("pause_resume_job", "toggle_job_pause", ()),
        ("toggle_feed_hold", "toggle_feed_hold", ()),
        ("feed_override_increase", "adjust_feed_override", (10,)),
        ("feed_override_decrease", "adjust_feed_override", (-10,)),
        ("feed_override_reset", "adjust_feed_override", (None,)),
    ],
)
def test_job_shortcuts_dispatch_once_bound(action_id, method, args):
    manager = _manager()
    handler = Mock(return_value=True)
    setattr(manager.root, method, handler)
    manager.bindings.assign(action_id, KeyChord("f5"))

    assert manager.on_key_down(None, 286, 0, "", []) is True
    handler.assert_called_once_with(*args)


@pytest.mark.parametrize(
    ("state", "playing", "popup", "sent"),
    [
        ("Run", True, False, "suspend"),
        ("Run", True, True, "suspend"),
        ("Run", False, False, None),
        ("Pause", True, False, "resume"),
        ("Pause", True, True, None),
        ("Idle", False, False, None),
        ("Alarm", False, False, None),
    ],
)
def test_job_pause_toggle(state, playing, popup, sent):
    controller = SimpleNamespace(suspendCommand=Mock(), resumeCommand=Mock())
    root = SimpleNamespace(state=state, playing=playing, controller=controller, _is_popup_open=lambda: popup)

    assert MachineSession.toggle_job_pause(root) is (sent is not None)
    assert controller.suspendCommand.call_count == (sent == "suspend")
    assert controller.resumeCommand.call_count == (sent == "resume")


@pytest.mark.parametrize(
    ("state", "popup", "holding"),
    [
        ("Run", False, False),
        ("Run", True, False),
        ("Idle", False, False),
        ("Hold", False, True),
        ("Hold", True, None),
        ("Pause", False, None),
        ("N/A", False, None),
    ],
)
def test_feed_hold_toggle(state, popup, holding):
    controller = SimpleNamespace(toggleFeedholdCommand=Mock())
    root = SimpleNamespace(state=state, controller=controller, _is_popup_open=lambda: popup)

    assert MachineSession.toggle_feed_hold(root) is (holding is not None)
    assert [call.args for call in controller.toggleFeedholdCommand.call_args_list] == (
        [] if holding is None else [(holding,)]
    )


def _feed_root(reported, state="Run", popup=False):
    root = SimpleNamespace(
        state=state,
        control_list={"feedrate_scale": [0.0, 100]},
        feed_drop_down=SimpleNamespace(scale_slider=SimpleNamespace(min=10, max=300, value=100, set_flag=False)),
        _cnc_source=lambda: {"OvFeed": reported},
        _is_popup_open=lambda: popup,
    )
    root.update_control = lambda name, value: MachineSession.update_control(root, name, value)
    return root


def test_feed_override_starts_from_the_machine_value_and_accumulates():
    root = _feed_root(150)

    seen = []
    for offset in (10, 10, -10, None):
        assert MachineSession.adjust_feed_override(root, offset) is True
        seen.append(root.control_list["feedrate_scale"][1])
    assert seen == [160, 170, 160, 100]
    assert root.feed_drop_down.scale_slider.value == 100


def test_feed_override_reset_works_when_the_slider_is_stale():
    root = _feed_root(150)

    assert MachineSession.adjust_feed_override(root, None) is True

    assert root.control_list["feedrate_scale"][0] > 0
    assert root.control_list["feedrate_scale"][1] == 100


@pytest.mark.parametrize(("reported", "offset"), [(300, 10), (10, -10), (100, None)])
def test_feed_override_sends_nothing_when_already_at_the_target(reported, offset):
    root = _feed_root(reported)

    assert MachineSession.adjust_feed_override(root, offset) is True
    assert root.control_list["feedrate_scale"][0] == 0.0


@pytest.mark.parametrize(("state", "popup"), [("N/A", False), ("Hold", False), ("Run", True)])
def test_feed_override_is_blocked_when_the_menu_would_be(state, popup):
    root = _feed_root(100, state, popup)

    assert MachineSession.adjust_feed_override(root, 10) is False
    assert root.control_list["feedrate_scale"][0] == 0.0


def test_toggle_jog_mode_matches_the_jog_mode_button_availability():
    root = SimpleNamespace(is_community_firmware=False, fw_version_digitized=0)

    assert MachineSession.can_toggle_jog_mode(root) is False
    root.is_community_firmware = True
    root.fw_version_digitized = digitize_v("1.9.0")
    assert MachineSession.can_toggle_jog_mode(root) is False
    root.fw_version_digitized = digitize_v("2.0.0")
    assert MachineSession.can_toggle_jog_mode(root) is True


def test_toggle_jog_mode_switches_step_and_continuous_when_available():
    controller = SimpleNamespace(jog_mode=Controller.JOG_MODE_STEP)
    root = SimpleNamespace(
        controller=controller,
        can_toggle_jog_mode=lambda: True,
        update_ui_for_jog_mode_cont=Mock(),
        update_ui_for_jog_mode_step=Mock(),
    )

    assert MachineSession.toggle_jog_mode(root) is True
    root.update_ui_for_jog_mode_cont.assert_called_once_with()
    root.update_ui_for_jog_mode_step.assert_not_called()

    controller.jog_mode = Controller.JOG_MODE_CONTINUOUS
    assert MachineSession.toggle_jog_mode(root) is True
    root.update_ui_for_jog_mode_step.assert_called_once_with()


def test_toggle_jog_mode_is_a_no_op_when_unavailable():
    controller = SimpleNamespace(jog_mode=Controller.JOG_MODE_STEP)
    root = SimpleNamespace(
        controller=controller,
        can_toggle_jog_mode=lambda: False,
        update_ui_for_jog_mode_cont=Mock(),
        update_ui_for_jog_mode_step=Mock(),
    )

    assert MachineSession.toggle_jog_mode(root) is False
    root.update_ui_for_jog_mode_cont.assert_not_called()
    root.update_ui_for_jog_mode_step.assert_not_called()


def test_jog_mode_disables_cmm_step_widgets_when_overlay_exists():
    step_xy = SimpleNamespace(disabled=False)
    step_a = SimpleNamespace(disabled=False)
    step_z = SimpleNamespace(disabled=False)
    probing_step_xy = SimpleNamespace(disabled=False)
    probing_step_a = SimpleNamespace(disabled=False)
    probing_step_z = SimpleNamespace(disabled=False)
    jog = SimpleNamespace(set_step_widgets_disabled=Mock())
    root = SimpleNamespace(
        ids={"step_xy": step_xy, "step_a": step_a, "step_z": step_z},
        probing_popup=SimpleNamespace(
            ids={"step_xy": probing_step_xy, "step_a": probing_step_a, "step_z": probing_step_z}
        ),
        cmm_workbench_popup=SimpleNamespace(_jog_popup=jog),
    )

    MachineSession._set_jog_step_inputs_disabled(root, True)

    assert step_xy.disabled is True
    assert step_a.disabled is True
    assert step_z.disabled is True
    assert probing_step_xy.disabled is True
    assert probing_step_a.disabled is True
    assert probing_step_z.disabled is True
    jog.set_step_widgets_disabled.assert_called_once_with(True)


def test_jog_mode_skips_cmm_step_widgets_when_overlay_is_absent():
    root = SimpleNamespace(
        ids={"step_xy": SimpleNamespace(disabled=False)},
        probing_popup=SimpleNamespace(ids={}),
        cmm_workbench_popup=None,
    )

    MachineSession._set_jog_step_inputs_disabled(root, True)


def test_cmm_jog_overlay_disables_step_widgets():
    overlay = SimpleNamespace(
        step_xy=SimpleNamespace(disabled=False),
        step_a=SimpleNamespace(disabled=False),
        step_z=SimpleNamespace(disabled=False),
    )

    JogCMMWorkbenchPopup.set_step_widgets_disabled(overlay, True)

    assert overlay.step_xy.disabled is True
    assert overlay.step_a.disabled is True
    assert overlay.step_z.disabled is True


def test_cmm_jog_overlay_syncs_step_widgets_from_controller_jog_mode():
    overlay = SimpleNamespace(set_step_widgets_disabled=Mock())
    app = SimpleNamespace(root=SimpleNamespace(controller=SimpleNamespace(jog_mode=Controller.JOG_MODE_CONTINUOUS)))

    with patch("carveracontroller.addons.cmm_workbench.ui.CMMWorkbenchPopup.App.get_running_app", return_value=app):
        JogCMMWorkbenchPopup._sync_step_widgets_disabled(overlay)

    overlay.set_step_widgets_disabled.assert_called_once_with(True)
