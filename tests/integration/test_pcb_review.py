"""Drive Config and Run with synthetic serial replies and no hardware."""

import pytest

from carveracontroller.CNC import CNC
from carveracontroller.serial_listeners import dispatch_serial_line
from tests.integration.conftest import pump_frames


@pytest.fixture
def job(kivy_app, connected_idle_state, monkeypatch):
    root = kivy_app.root
    sent = []
    monkeypatch.setattr(root.controller, "executeCommand", sent.append)
    monkeypatch.setattr(kivy_app, "model", "C1")
    monkeypatch.setattr(kivy_app, "selected_remote_filename", "/sd/copper.nc")
    monkeypatch.setitem(root.coord_config["leveling"], "active", True)
    monkeypatch.setitem(root.coord_config["leveling"], "x_points", 9)
    monkeypatch.setitem(root.coord_config["leveling"], "y_points", 6)
    monkeypatch.setitem(root.coord_config["margin"], "active", False)
    monkeypatch.setitem(root.coord_config["zprobe"], "active", False)
    for key, value in {
        "xmin": 0,
        "ymin": 0,
        "xmax": 79.214,
        "ymax": 49.214,
        "worksize_x": 300,
        "worksize_y": 200,
    }.items():
        monkeypatch.setitem(CNC.vars, key, value)
    root.config_loaded = True
    yield root, sent
    root._finish_pcb_review(root._pcb_run)
    pump_frames(3)


def test_default_play(job):
    root, sent = job
    root.play("/sd/copper.nc", None)
    assert sent[-1].startswith("play /sd/copper.nc")
    assert any("M495" in line and "I9J6" in line for line in sent)
    assert all("Q" not in line and "M376" not in line for line in sent)


def test_missing_firmware_response(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    run = root._pcb_run
    root._pcb_line(0, "PCB READY 0")
    root._pcb_timeout(run, 5)
    root._pcb_line(0, f"PCB READY {run.job}")
    assert sent == [f"M376 Q{run.job}"]
    assert root._pcb_run is None


@pytest.mark.parametrize("decision", ["approve", "cancel", "incomplete", "halt"])
def test_review(job, decision, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    assert sent == [f"M376 Q{token}"]
    dispatch_serial_line(0, f"PCB READY {token}")
    pump_frames(2)
    assert any(f"Q{token}" in line and "M495" in line for line in sent)
    assert sent[-1].endswith(f" -Q{token}\n")
    for i in range(53 if decision == "incomplete" else 54):
        dispatch_serial_line(0, f"PCB POINT {token} {i} {i * 0.001:.4f}")
    dispatch_serial_line(0, f"PCB REVIEW {token} 9 6 0.001 0.003 2 1")
    pump_frames(3)
    assert not any("M376.1" in line for line in sent)
    if decision == "incomplete":
        assert root._pcb_popup is None
        assert sent[-1] == "abort\n"
        return
    popup = root._pcb_popup
    assert "+0.053" in popup.lb_content.text
    if decision == "approve":
        popup.confirm()
        assert sent[-1] == f"M376.1 Q{token}"
    elif decision == "cancel":
        popup.cancel()
        assert sent[-1] == "abort\n"
    else:
        dispatch_serial_line(1, "Halt Happened at Line: 0")
        pump_frames(2)
        popup.confirm()
        assert not any("M376.1" in line for line in sent)
    assert root._pcb_run is None


def test_abort_during_synchronous_probe(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root.controller, "executeRealtime", sent.append)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    root._pcb_line(0, f"PCB READY {token}")
    root.abort_file()
    assert sent[-1] == 0x18
    assert root._pcb_run is None


def test_stale_or_duplicate_points(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    run = root._pcb_run
    root._pcb_line(0, f"PCB READY {run.job}")
    root._pcb_line(0, "PCB POINT 0 0 0.5")
    assert not run.points
    root._pcb_line(0, f"PCB POINT {run.job} 0 0.0")
    root._pcb_line(0, f"PCB POINT {run.job} 0 0.1")
    assert root._pcb_run is None
    assert sent[-1] == "abort\n"


def test_config_run_pcb_opt_in(job):
    root, _ = job
    popup = root.coord_popup
    popup.load_config()
    checkbox = popup.ids.pcb_review
    assert not checkbox.active and not checkbox.disabled
    level = popup.auto_level_popup
    level.init()
    assert "6" in level.sp_y_points.values
    assert (level.lb_step_x.text, level.lb_step_y.text) == ("9.90", "9.84")
    checkbox.active = True
    popup.cbx_leveling.active = False
    assert checkbox.disabled and not checkbox.active
