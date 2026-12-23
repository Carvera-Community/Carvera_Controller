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
    root._pcb_line(0, f"PCB READY {run.job} R2")
    assert sent == [f"M376 Q{run.job} R2"]
    assert root._pcb_run is None


@pytest.mark.parametrize("decision", ["approve", "cancel", "incomplete", "halt"])
def test_review(job, decision, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    assert sent == [f"M376 Q{token} R2"]
    dispatch_serial_line(0, f"PCB READY {token} R2")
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
    root._pcb_line(0, f"PCB READY {token} R2")
    root.abort_file()
    assert sent[-1] == 0x18
    assert root._pcb_run is None


def test_stale_or_duplicate_points(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    run = root._pcb_run
    root._pcb_line(0, f"PCB READY {run.job} R2")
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


def start_repair(job, estimate="0.1925"):
    root, sent = job
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    root._pcb_line(0, f"PCB READY {token}")  # older firmware cannot hold for recovery
    assert len(sent) == 1
    root._pcb_line(0, f"PCB READY {token} R2")
    assert any(f"Q{token}U3" in line and "M495" in line for line in sent)
    dispatch_serial_line(0, f"PCB REPAIR {token} 42 1 66.184 40.355 0.0120 -0.7050 {estimate}")
    pump_frames(3)
    popup = root._pcb_popup
    assert popup.choosing and "66.184" in popup.details
    assert not root._pcb_run.reviewing
    return token, popup


@pytest.mark.parametrize("action", [2, 3, 4])
def test_repair_before_review(job, action):
    root, sent = job
    token, popup = start_repair(job)
    assert "+0.1925" in popup.details
    popup.choose(action)
    assert sent[-1] == f"M376.{action} Q{token} I42 R1"
    assert not popup.choosing
    if action == 2:
        root._pcb_line(0, f"PCB ESTIMATED {token} 42 0.1925")
    elif action == 4:
        popup.choose(5)
        assert sent[-1].startswith("M376.4")
        root._pcb_line(0, f"PCB DOCKED {token} 41 1")
        assert not popup.docked
        root._pcb_line(0, f"PCB DOCKED {token} 42 1")
        assert popup.docked
        assert not popup.ids.pickup.disabled
        popup.choose(5)
        assert sent[-1] == f"M376.5 Q{token} I42 R1"
    for i in range(54):
        root._pcb_line(0, f"PCB POINT {token} {i} 0.1925")
    root._pcb_line(0, f"PCB REVIEW {token} 9 6 0.012 0.013 1 2")
    assert not any("M376.1" in line for line in sent)
    assert ("Estimated" in root._pcb_popup.lb_content.text) == (action == 2)
    root._pcb_popup.confirm()
    assert sent[-1] == f"M376.1 Q{token}"


def test_repeated_bad_point_keeps_job_held(job):
    root, sent = job
    token, popup = start_repair(job, "nan")
    assert popup.ids.estimate.disabled
    popup.choose(2)
    assert sent[-1].startswith("play ")
    popup.choose(3)
    root._pcb_line(0, f"PCB REPAIR {token} 42 2 66.184 40.355 0.0120 nan 0.1900")
    root._pcb_line(0, f"PCB REPAIR {token} 42 1 66.184 40.355 0.0120 nan 0.1910")
    assert popup.choosing and "0.1900" in popup.details
    assert not popup.ids.estimate.disabled
    popup.cancel()
    assert sent[-1] == "abort\n"
    assert root._pcb_run is None


def start_miss(job, adaptive=True):
    root, sent = job
    root.coord_config["leveling"].update(x_points=5, y_points=5)
    root.play("/sd/copper.nc", None, True, adaptive)
    token = root._pcb_run.job
    root._pcb_line(0, f"PCB READY {token} R1")
    assert len(sent) == 1
    root._pcb_line(0, f"PCB READY {token} R2")
    assert any(f"Q{token}U{3 if adaptive else 2}" in line for line in sent)
    root._pcb_line(0, f"PCB MISS {token} 20 1 -346.767 -173.818 20")
    popup = root._pcb_popup
    assert popup.missed and popup.choosing and "21/25" in popup.details
    assert popup.ids.estimate.disabled and not popup.ids.charge_minute.disabled
    popup.choose(2)
    assert sent[-1].startswith("play ")
    return token, popup


@pytest.mark.parametrize("seconds", [60, 300])
def test_miss_charge_resume(job, monkeypatch, seconds):
    root, sent = job
    now = [100.0]
    monkeypatch.setattr("carveracontroller.pcb_review.monotonic", lambda: now[0])
    token, popup = start_miss(job)
    popup.ids["charge_minute" if seconds == 60 else "charge_long"].dispatch("on_release")
    assert sent[-1] == f"M376.4 Q{token} I20 R1 D{seconds}"
    root._pcb_line(0, f"PCB DOCKED {token} 20 1")
    assert popup.docked and popup.ids.pickup.disabled
    root._pcb_line(0, f"PCB POWER {token} 20 1 {seconds} 3.75 0")
    assert f"{seconds // 60}:00" in popup.status
    now[0] += seconds
    popup.update_voltage()
    popup.choose(5)
    root._pcb_line(0, f"PCB POWER {token} 20 0 0 3.95 1")
    root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.60 0")
    assert sent[-1].startswith("M376.4")
    for _ in range(2):
        root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.80 1")
    assert sent.count(f"M376.5 Q{token} I20 R1") == 1
    for i in range(25):
        root._pcb_line(0, f"PCB POINT {token} {i} 0.012")
    root._pcb_line(0, f"PCB REVIEW {token} 5 5 0.015 0.016 1 0")
    assert root._pcb_run.reviewing
    assert not any("M376.1" in cmd for cmd in sent)
    root._pcb_popup.confirm()
    assert sent[-1] == f"M376.1 Q{token}"


def test_expired_or_disconnected_charge(job, monkeypatch):
    root, sent = job
    now = [100.0]
    monkeypatch.setattr("carveracontroller.pcb_review.monotonic", lambda: now[0])
    token, popup = start_miss(job, adaptive=False)
    popup.choose(4, 60)
    root._pcb_line(0, f"PCB DOCKED {token} 20 1")
    now[0] += 95
    root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.95 1")
    assert popup.can_pick_up and "expired" in popup.status
    now[0] += 6
    popup.choose(5)
    root._pcb_line(0, "Disconnected from machine")
    root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.95 1")
    assert root._pcb_run is None and sent[-1].startswith("M376.4")


def test_repeat_miss_manual_retry(job):
    root, sent = job
    token, popup = start_miss(job)
    popup.choose(3)
    assert sent[-1] == f"M376.3 Q{token} I20 R1"
    root._pcb_line(0, f"PCB MISS {token} 20 2 -346.767 -173.818 20")
    assert popup.choosing
    popup.cancel()
    assert sent[-1] == "abort\n"
