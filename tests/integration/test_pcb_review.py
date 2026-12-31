"""Drive Config and Run with synthetic serial replies and no hardware."""

import copy
import os
import queue
import subprocess
from types import SimpleNamespace

import pytest
from kivy.app import App

from carveracontroller.CNC import CNC
from carveracontroller.serial_listeners import dispatch_serial_line
from tests.integration.conftest import pump_frames


@pytest.fixture
def job(kivy_app, connected_idle_state, monkeypatch):
    root = kivy_app.session
    sent = []
    monkeypatch.setattr(root.controller, "stream", object())
    monkeypatch.setattr(root.controller, "thread", object())
    monkeypatch.setattr(root.controller, "connection_address", "offline", raising=False)
    monkeypatch.setattr(root.controller, "executeCommand", sent.append)
    # Keep background metadata polls out of the recorded machine commands.
    monkeypatch.setattr(root.controller, "queryModel", lambda *_: None)
    monkeypatch.setattr(root.controller, "queryVersion", lambda *_: None)
    monkeypatch.setattr(root, "model", "C1")
    monkeypatch.setattr(root, "selected_remote_filename", "/sd/copper.nc")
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
    assert all("Q" not in line and "M377" not in line for line in sent)


def test_missing_firmware_response(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    run = root._pcb_run
    root._pcb_line(0, "PCB READY 0")
    root._pcb_line(0, f"PCB READY {run.job} R2")  # Older queue guards reject WCS selection.
    assert not run.ready
    root._pcb_timeout(run, 5)
    root._pcb_line(0, f"PCB READY {run.job} R2 W1")
    assert sent == [f"M377 Q{run.job} R2 W1"]
    assert root._pcb_run is None


@pytest.mark.parametrize("decision", ["approve", "cancel", "incomplete", "halt"])
def test_review(job, decision, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    assert sent == [f"M377 Q{token} R2 W1"]
    dispatch_serial_line(0, f"PCB READY {token} R2 W1", session=root)
    pump_frames(2)
    assert any(f"Q{token}" in line and "M495" in line for line in sent)
    assert sent[-1].endswith(f" -Q{token}\n")
    for i in range(53 if decision == "incomplete" else 54):
        dispatch_serial_line(0, f"PCB POINT {token} {i} {i * 0.001:.4f}", session=root)
    dispatch_serial_line(0, f"PCB REVIEW {token} 9 6 0.001 0.003 2 1", session=root)
    pump_frames(3)
    assert not any("M377.1" in line for line in sent)
    if decision == "incomplete":
        assert root._pcb_popup is None
        assert sent[-1] == "abort\n"
        return
    popup = root._pcb_popup
    assert popup.grid.values[-1] == 530
    assert popup.ids.set_point.disabled and popup.ids.cap.disabled
    assert not popup.ids.start_mill.disabled
    if decision == "approve":
        popup.confirm()
        assert sent[-1] == f"M377.1 Q{token}"
    elif decision == "cancel":
        popup.cancel()
        assert sent[-1] == "abort\n"
    else:
        dispatch_serial_line(1, "Halt Happened at Line: 0", session=root)
        pump_frames(2)
        popup.confirm()
        assert not any("M377.1" in line for line in sent)
    assert root._pcb_run is None


def test_abort_during_synchronous_probe(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root.controller, "executeRealtime", sent.append)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    root._pcb_line(0, f"PCB READY {token} R2 W1")
    root.abort_file()
    assert sent[-1] == 0x18
    assert root._pcb_run is None


def test_stale_or_duplicate_points(job, monkeypatch):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    root.play("/sd/copper.nc", None, True)
    run = root._pcb_run
    root._pcb_line(0, f"PCB READY {run.job} R2 W1")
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
    root._pcb_line(0, f"PCB READY {token} R2 W1")
    assert any(f"Q{token}U3" in line and "M495" in line for line in sent)
    dispatch_serial_line(0, f"PCB REPAIR {token} 42 1 66.184 40.355 0.0120 -0.7050 {estimate}", session=root)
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
    assert sent[-1] == f"M377.{action} Q{token} I42 R1"
    assert not popup.choosing
    if action == 2:
        root._pcb_line(0, f"PCB ESTIMATED {token} 42 0.1925")
    elif action == 4:
        popup.choose(5)
        assert sent[-1].startswith("M377.4")
        root._pcb_line(0, f"PCB DOCKED {token} 41 1")
        assert not popup.docked
        root._pcb_line(0, f"PCB DOCKED {token} 42 1")
        assert popup.docked
        assert not popup.ids.pickup.disabled
        popup.choose(5)
        assert sent[-1] == f"M377.5 Q{token} I42 R1"
    for i in range(54):
        root._pcb_line(0, f"PCB POINT {token} {i} 0.1925")
    root._pcb_line(0, f"PCB REVIEW {token} 9 6 0.012 0.013 1 2")
    assert not any("M377.1" in line for line in sent)
    root._pcb_popup.select(42)
    assert ("Estimated" in root._pcb_popup.reading) == (action == 2)
    root._pcb_popup.confirm()
    assert sent[-1] == f"M377.1 Q{token}"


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
    root._pcb_line(0, f"PCB READY {token} R2 W1")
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
    assert sent[-1] == f"M377.4 Q{token} I20 R1 D{seconds}"
    root._pcb_line(0, f"PCB DOCKED {token} 20 1")
    assert popup.docked and popup.ids.pickup.disabled
    root._pcb_line(0, f"PCB POWER {token} 20 1 {seconds} 3.75 0")
    assert f"{seconds // 60}:00" in popup.status
    now[0] += seconds
    popup.update_voltage()
    popup.choose(5)
    root._pcb_line(0, f"PCB POWER {token} 20 0 0 3.95 1")
    root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.60 0")
    assert sent[-1].startswith("M377.4")
    for _ in range(2):
        root._pcb_line(0, f"PCB POWER {token} 20 1 0 3.80 1")
    assert sent.count(f"M377.5 Q{token} I20 R1") == 1
    for i in range(25):
        root._pcb_line(0, f"PCB POINT {token} {i} 0.012")
    root._pcb_line(0, f"PCB REVIEW {token} 5 5 0.015 0.016 1 0")
    assert root._pcb_run.reviewing
    assert not any("M377.1" in cmd for cmd in sent)
    root._pcb_popup.confirm()
    assert sent[-1] == f"M377.1 Q{token}"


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
    assert root._pcb_run is None and sent[-1].startswith("M377.4")


def test_repeat_miss_manual_retry(job):
    root, sent = job
    token, popup = start_miss(job)
    popup.choose(3)
    assert sent[-1] == f"M377.3 Q{token} I20 R1"
    root._pcb_line(0, f"PCB MISS {token} 20 2 -346.767 -173.818 20")
    assert popup.choosing
    popup.cancel()
    assert sent[-1] == "abort\n"


def receive_wire(root, text):
    """Parse wire lines, drain the reader queue in monitorSerial order and tick Kivy."""
    reader = copy.copy(root.controller)
    reader.log = queue.Queue()
    for line in text.splitlines():
        if line:
            reader.parseLine(line)
    while not reader.log.empty():
        dispatch_serial_line(*reader.log.get_nowait(), session=root)
    pump_frames(4)


@pytest.mark.parametrize(
    "reason,seconds",
    [
        ("0.1100 0.1100 nan median nan spread nan retry 0 missed trigger", 364),
        ("0.1200 nan nan median nan spread nan retry 0 unsafe return or probe not released", 322),
    ],
)
def test_rejected_transcript_is_a_real_halt(job, monkeypatch, reason, seconds):
    root, sent = job
    root.coord_config["leveling"].update(x_points=5, y_points=5)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    receive_wire(root, f"PCB READY {token} R2 W1\nok\nG32Q{token}R1X0Y0A79.214B49.214I5J5H5.000")
    receive_wire(root, f"PCB grid X-346.767 Y-173.818 raw {reason}")
    assert root._pcb_popup is None and root._pcb_run is not None
    receive_wire(
        root,
        f"""PCB rejected: grid touch failed
ERROR: PCB scan rejected. Inspect probe and surface.
Halt Happened at Line: 0,percent: 0, time: {seconds}
Aborted by halt
ok""",
    )
    assert root._pcb_popup is root._pcb_run is None
    assert CNC.vars["alarm_message"] == "PCB scan rejected. Inspect probe and surface."
    monkeypatch.setattr(root, "_request_halt_estop_note", lambda: None)
    CNC.vars.update(state="Alarm", halt_reason=3)
    root.alarm_triggered = False
    root.updateStatus()
    pump_frames(8, sleep=0.03)
    try:
        assert "Probe Fail" in root.unlock_popup.lb_title.text
        assert "scan rejected" in root.unlock_popup.lb_content.text
        assert not any("M377." in command for command in sent)
    finally:
        CNC.vars["state"] = "Idle"
        root.updateStatus()
        pump_frames(8, sleep=0.03)
        assert not root.unlock_popup.showing


@pytest.mark.parametrize("mode", ["abort", "disconnect", "same_usb", "alarm", "docked"])
def test_invalidated_miss_cannot_send(job, monkeypatch, mode):
    root, sent = job
    token, popup = start_miss(job)
    if mode == "abort":
        popup.ids.abort_job.dispatch("on_release")
        assert sent[-1] == "abort\n"
    elif mode == "same_usb":
        monkeypatch.setattr(root.controller, "thread", object())
    elif mode == "alarm":
        CNC.vars["state"] = "Alarm"
    else:
        if mode == "docked":
            popup.choose(4)
            receive_wire(root, f"PCB DOCKED {token} 20 1")
        receive_wire(root, "Disconnected via USB serial: COM3")
    before = sent[:]
    popup.choose(3)
    popup.choose(4, 60)
    popup.choose(5)
    popup.cancel()
    receive_wire(root, f"PCB MISS {token} 20 2 -346.767 -173.818 20\nPCB POWER {token} 20 1 0 3.8 1")
    assert root._pcb_run is root._pcb_popup is None
    assert sent == before
    CNC.vars["state"] = "Idle"
    monkeypatch.setattr("carveracontroller.pcb_review.secrets.randbelow", lambda n: (token - 99999) % n)
    root.play("/sd/copper.nc", None, True)
    assert root._pcb_run.job != token
    receive_wire(root, f"PCB READY {token} R2 W1\nPCB MISS {token} 20 3 -346.767 -173.818 20")
    popup.cancel()
    assert not root._pcb_run.ready and root._pcb_popup is None
    assert len(sent) == len(before) + 1


@pytest.mark.skipif(not os.getenv("PCB_REPLAY"), reason="Set PCB_REPLAY to the firmware host replay executable")
@pytest.mark.parametrize(
    "case",
    ["retry", "charge", "abort", "miss-z", "pin", "drift", "valid", "repeat", "reconnect", "rack-z", "edit", "pads"],
)
def test_c1_firmware_to_popup(job, monkeypatch, tmp_path, case):
    """Run the firmware scan with fake steps and feed UI actions back into M377."""
    root, sent = job
    now = [100.0]
    monkeypatch.setattr("carveracontroller.pcb_review.monotonic", lambda: now[0])
    monkeypatch.setattr("carveracontroller.pcb_review.secrets.randbelow", lambda n: 553951)
    root.coord_config["leveling"].update(x_points=5, y_points=5)
    root.play("/sd/copper.nc", None, True)
    assert sent == ["M377 Q653951 R2 W1"]
    commands = []

    def exchange(command=None):
        # Replay a deterministic prefix, then dispatch only newly emitted events.
        if command:
            assert sent[-1].strip() == command
            commands.append(command)
        scenario = "miss" if case in ("retry", "charge", "abort", "reconnect") else case
        result = subprocess.run(
            [os.environ["PCB_REPLAY"], "valid" if case == "edit" else scenario],
            input="\n".join(commands),
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
        batches = result.stdout.split("@command\n")
        assert len(batches) == len(commands) + 1
        wire = batches[-1]
        if not commands:
            handshake, wire = wire.split("M495 ", 1)
            receive_wire(root, handshake)
            assert any("I5J5" in cmd and "Q653951U3" in cmd for cmd in sent)
            assert sent[-1].endswith("-Q653951\n")
            wire = "M495 " + wire
        if "PCB POWER" in wire:
            first, last = wire.rsplit("PCB POWER", 1)
            receive_wire(root, first)
            assert root._pcb_popup.docked and not root._pcb_popup.can_pick_up
            now[0] += 60
            wire = "PCB POWER" + last
        receive_wire(root, wire)
        return wire

    wire = exchange()
    if case in ("miss-z", "pin"):
        assert "PCB guard" in wire and "PCB MISS" not in wire
        assert wire.index("PCB rejected:") < wire.index("ERROR:") < wire.index("Halt Happened") < wire.index("Aborted")
        assert root._pcb_run is root._pcb_popup is None
        assert sent[-1].startswith("play ")
        return
    if case == "pads":
        popup = root._pcb_popup
        monkeypatch.setattr(type(App.get_running_app()), "user_data_dir", str(tmp_path))
        assert popup.grid.values[12] == 1900
        popup.ids.cap.dispatch("on_release")
        popup.ids.send.dispatch("on_release")
        for seq, index in enumerate((6, 7, 11, 12, 13, 16, 17, 19), 1):
            assert popup.ids.start_mill.disabled
            wire = exchange(f"M377.6 Q653951 R{seq} L8 I{index} V1000")
            assert f"PCB EDIT 653951 {seq} 8 {index} 0.1000" in wire
        assert popup.grid.can_approve and not any(cmd.startswith("M377.1") for cmd in sent)
        popup.ids.start_mill.dispatch("on_release")
        assert "PCB APPROVED" in exchange("M377.1 Q653951 R8")
        return
    if case not in ("valid", "edit"):
        assert wire.index("0.1100 0.1100 nan") < wire.index("PCB MISS 653951 20 1") < wire.index("M400")
        popup = root._pcb_popup
        assert popup.choosing and "21/25" in popup.details and popup.ids.estimate.disabled
        assert popup.ids.retry_point.text == "Retry Point" and not root.unlock_popup.showing
        if case == "abort":
            popup.ids.abort_job.dispatch("on_release")
            exchange("abort")
            popup.choose(3)
            assert root._pcb_run is None and sent[-1] == "abort\n"
            return
        if case in ("charge", "rack-z"):
            popup.ids.charge_minute.dispatch("on_release")
            dock = exchange("M377.4 Q653951 I20 R1 D60")
            if case == "rack-z":
                assert "Aborted by halt" in dock and "PCB DOCKED" not in dock
                assert root._pcb_run is None and not any("M377.5" in cmd for cmd in sent)
                return
            wire = exchange("M377.5 Q653951 I20 R1")
        else:
            popup.ids.retry_point.dispatch("on_release")
            wire = exchange("M377.3 Q653951 I20 R1")
        if case == "drift":
            assert "PCB verify" in wire and "PCB grid" not in wire
            assert root._pcb_run is None and "PCB REVIEW" not in wire
            return
        assert wire.index("PCB verify") < wire.index("PCB grid X-346.767 Y-173.818")
        if case == "repeat":
            assert root._pcb_popup is popup and popup.choosing and popup.run.revision == 2
            return
        assert wire.count("PCB grid") == 5
    else:
        assert "0.1200 0.1200 0.1200" in wire and "PCB MISS" not in wire
    assert wire.index("PCB end") < wire.index("PCB POINT") < wire.index("PCB REVIEW")
    assert root._pcb_run.reviewing and len(root._pcb_run.points) == 25
    assert not any("M377.1" in command for command in sent)
    assert root._pcb_run.points[1] == 0.055 and root._pcb_run.points[15] == 0.100
    if case == "edit":
        popup = root._pcb_popup
        monkeypatch.setattr(type(App.get_running_app()), "user_data_dir", str(tmp_path))
        popup.select(15)
        popup.ids.offset.text = "0.0900"
        popup.adjust("set")
        popup.select(1)
        popup.ids.offset.text = "0.0450"
        popup.ids.set_point.dispatch("on_release")
        popup.confirm()
        assert sent[-1].startswith("play ")
        popup.ids.send.dispatch("on_release")
        assert "PCB EDIT 653951 1 2 1 0.0450" in exchange("M377.6 Q653951 R1 L2 I1 V450")
        popup.confirm()
        assert "PCB EDIT 653951 2 2 15 0.0900" in exchange("M377.6 Q653951 R2 L2 I15 V900")
        assert popup.ids.cap.disabled and popup.ids.send.disabled
        assert not any(cmd.startswith("M377.1") for cmd in sent)
        popup.ids.start_mill.dispatch("on_release")
        assert "PCB APPROVED" in exchange("M377.1 Q653951 R2")
        return
    if case == "reconnect":
        # A reader replacement can precede the UI status update on the same USB transport.
        monkeypatch.setattr(root.controller, "thread", object())
        root._pcb_popup.confirm()
        assert root._pcb_run is None and not any("M377.1" in command for command in sent)
        return
    root._pcb_popup.confirm()
    assert "PCB APPROVED" in exchange("M377.1 Q653951")


def pad_review(root):
    points = [
        0,
        70,
        100,
        95,
        5,
        55,
        145,
        135,
        95,
        50,
        70,
        160,
        190,
        155,
        70,
        75,
        130,
        110,
        75,
        120,
        75,
        80,
        90,
        65,
        75,
    ]
    root.coord_config["leveling"].update(x_points=5, y_points=5)
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    root._pcb_line(0, f"PCB READY {token} R2 W1")
    for i, z in enumerate(points):
        root._pcb_line(0, f"PCB POINT {token} {i} {z / 1000:.4f}")
    root._pcb_line(0, f"PCB EDITABLE {token} 1 -342.21 -218.475 17.525 10.025")
    root._pcb_line(0, f"PCB REVIEW {token} 5 5 0.0200 0.0250 0 0")
    return root._pcb_popup


def test_pad_map(job, tmp_path, monkeypatch):
    root, sent = job
    monkeypatch.setattr(type(App.get_running_app()), "user_data_dir", str(tmp_path))
    popup = pad_review(root)
    g = popup.grid
    assert popup.ids.heatmap.cell(0, 4) == 20
    pump_frames(4)
    heat = popup.ids.heatmap
    touch = SimpleNamespace(x=heat.left + heat.cw / 2, y=heat.bottom + heat.ch / 2, is_mouse_scrolling=False)
    touch.pos = (touch.x, touch.y)
    assert heat.on_touch_down(touch) and popup.selected == 0
    assert popup.ids.offset.disabled and popup.ids.restore.disabled
    popup.select(4)
    popup.ids.offset.text = "-0.0050"
    popup.adjust("set")
    assert g.changes == ((4, -50),) and popup.delta == "0.0100 mm deeper"
    popup.adjust("undo")
    popup.select(12)
    assert "0.1900" in popup.reading and "-307.160" in popup.location
    for value in ("nan", "inf", "0.00001", "0.0899", ""):
        popup.ids.offset.text = value
        popup.adjust("set")
        popup.confirm()
        assert not g.changes and sent[-1].startswith("play ")
    popup.ids.limit.text = "0.0500"
    popup.adjust("cap")
    assert not g.changes and popup.ids.start_mill.disabled
    popup.ids.limit.text = "0.1000"
    popup.ids.cap.dispatch("on_release")
    assert g.changes == tuple((i, 1000) for i in (6, 7, 11, 12, 13, 16, 17, 19))
    assert "0.0900 mm deeper" in popup.delta
    popup.compare()
    assert popup.ids.offset.text == "+0.1900" and popup.ids.send.disabled
    popup.compare()
    popup.adjust("undo")
    assert g.values == g.original
    popup.adjust("cap")
    popup.adjust("restore")
    assert len(g.changes) == 7
    popup.adjust("reset")
    assert not g.changes
    popup.adjust("cap")
    popup.send()
    assert "R1 L8 I6 V1000" in sent[-1]
    assert "+0.1900,+0.1000" in next(tmp_path.glob("pcb-maps/*.csv")).read_text()
    popup.cancel()
    assert sent[-1] == "abort\n"


@pytest.mark.parametrize("reason", ["timeout", "wrong", "reconnect", "abort", "backup"])
def test_edit_interrupted(job, tmp_path, monkeypatch, reason):
    root, sent = job
    monkeypatch.setattr(root, "show_message_popup", lambda *_: None)
    monkeypatch.setattr(type(App.get_running_app()), "user_data_dir", str(tmp_path))
    popup = pad_review(root)
    run = popup.run
    popup.adjust("cap")
    if reason == "backup":
        (tmp_path / "pcb-maps").touch()
        popup.send()
        assert not popup.grid.batch and sent[-1].startswith("play ")
        return
    popup.send()
    root._finish_pcb_review(run, approve=True)
    assert root._pcb_run is run and "R1 L8 I6 V1000" in sent[-1]
    ack = f"PCB EDIT {run.job} 1 8 6 0.1000"
    if reason == "timeout":
        root._pcb_edit_timeout(run, 0, 10)
    elif reason == "wrong":
        root._pcb_line(0, ack.replace("0.1000", "0.0999"))
    elif reason == "reconnect":
        monkeypatch.setattr(root.controller, "thread", object())
    else:
        popup.cancel()
    root._pcb_line(0, ack)
    popup.confirm()
    assert root._pcb_run is None and not any(cmd.startswith("M377.1") for cmd in sent)
    assert (sent[-1] == "abort\n") == (reason != "reconnect")


def test_review_bound_to_machine_session(job, monkeypatch):
    root, sent = job
    root.play("/sd/copper.nc", None, True)
    token = root._pcb_run.job
    dispatch_serial_line(0, f"PCB READY {token} R2 W1", session=object())
    dispatch_serial_line(1, "ERROR: another machine", session=object())
    pump_frames(2)
    assert root._pcb_run and not root._pcb_run.ready and len(sent) == 1
    root._pcb_line(0, f"PCB READY {token} R2 W1")
    monkeypatch.setattr(root, "_foreground", False)
    root._pcb_line(0, f"PCB REPAIR {token} 42 1 66.184 40.355 0.0120 -0.7050 0.1925")
    assert root._pcb_popup and root._pcb_popup.parent is None
    root._foreground = True
    root._show_pcb_popup()
    pump_frames(2)
    assert root._pcb_popup.parent is not None
    root._pcb_popup.cancel()
    assert sent[-1] == "abort\n"


@pytest.mark.parametrize("adaptive,mode", [(False, 2), (True, 3)])
def test_pcb_setup_uses_program_probe_wcs(job, monkeypatch, adaptive, mode):
    root, sent = job
    monkeypatch.setattr(root.cnc, "wcs_extents", {"G58": None, "G55": [2.0, 20.0, 1.0, 10.0]})
    monkeypatch.setattr(root.cnc, "wcs_writes", [])
    monkeypatch.setattr(root.cnc, "has_4axis", False)
    monkeypatch.setattr(root.controller, "wcs_table", {"G58": [10, 10, 0, 0, 0, 0], "G55": [200, 50, 0, 0, 0, 90]})
    monkeypatch.setitem(root.coord_config["margin"], "active", True)
    monkeypatch.setitem(root.coord_config["leveling"], "height", 5)
    root.play("/sd/copper.nc", None, True, adaptive)
    token = root._pcb_run.job
    assert sent == [f"M377 Q{token} R2 W1"]
    root._pcb_line(0, f"PCB READY {token} R2 W1")
    assert sent[1].startswith("buffer G90 G53 G0 Z")
    assert sent[2:7] == [
        "buffer G55",
        "buffer M495 X2Y1C20D10",
        "buffer G55",
        f"buffer M495 X2Y10A9B18I9J6H5Q{token}U{mode}\n",
        "buffer G58",
    ]
    assert sent[-1].endswith(f" -Q{token}\n")
