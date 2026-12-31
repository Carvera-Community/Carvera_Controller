"""Collect one C1 grid for review. Only the operator can release the firmware hold."""

import math
import secrets
from time import monotonic

from kivy.clock import Clock
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.modalview import ModalView

from carveracontroller.Controller import NOT_CONNECTED
from carveracontroller.pcb_height import HeightMap
from carveracontroller.translation import tr


class PcbRun:
    def __init__(self, filename, nx, ny, adaptive, controller):
        self.stream = controller.stream
        self.reader = controller.thread
        self.closed = False
        self.filename = filename
        self.nx = nx
        self.ny = ny
        self.job = secrets.randbelow(900000) + 100000
        self.points = {}
        self.geometry = self.height_map = None
        self.adaptive = adaptive
        self.missed = False
        self.charge_seconds = 0
        self.docked_at = self.report_at = None
        self.remaining = None
        self.pickup_ready = False
        self.ready = False
        self.reviewing = False
        self.index = 0
        self.revision = 0
        self.state = "scanning"
        self.estimates = {}
        self.estimate = None
        self.description = ""

    def active(self, controller):
        # Reconnecting can reuse a USB transport, but starts a new reader thread.
        return (
            not self.closed
            and self.stream is not None
            and controller.stream is self.stream
            and self.reader is not None
            and controller.thread is self.reader
            and controller._vars()["state"] not in ("Alarm", "Sleep", NOT_CONNECTED)
        )

    def repair_command(self, action, seconds=0):
        if self.closed or self.reviewing:
            return None
        if seconds and (action != 4 or seconds not in (60, 300)):
            return None
        if self.state == "docked":
            if action != 5 or (self.charge_seconds and not self.fresh_power()):
                return None
        elif self.state != "point" or action not in (2, 3, 4) or (action == 2 and self.estimate is None):
            return None
        if action == 4:
            self.charge_seconds = seconds
            self.docked_at = self.report_at = self.remaining = None
            self.pickup_ready = False
        self.state = {2: "estimating", 3: "retrying", 4: "parking", 5: "picking"}[action]
        duration = f" D{seconds}" if seconds else ""
        return f"M377.{action} Q{self.job} I{self.index} R{self.revision}{duration}"

    def fresh_power(self):
        return self.pickup_ready and self.report_at is not None and monotonic() - self.report_at < 5

    def auto_pickup(self):
        if self.state != "docked" or not self.charge_seconds or not self.fresh_power():
            return False
        elapsed = monotonic() - self.docked_at
        return self.charge_seconds <= elapsed <= self.charge_seconds + 30

    def receive(self, line):
        """Handle replies for this job. The final review requires a complete grid."""
        if self.closed:
            return None
        fields = line.split()
        if len(fields) < 3 or fields[0] != "PCB" or fields[2] != str(self.job):
            return None
        if self.reviewing:
            if fields[1] == "EDIT":
                self.height_map.acknowledge(fields[3:])
                return "edit"
            return None
        if fields[1] == "READY" and fields[3:] == ["R2", "W1"]:
            self.ready = True
            return None
        if not self.ready:
            return None
        if self.state not in ("scanning", "retrying", "picking"):
            if fields[1] in ("POINT", "REVIEW"):
                raise ValueError("Unresolved PCB point")
            if fields[1] in ("MISS", "REPAIR"):
                return None
        if fields[1] == "MISS":
            _, _, _, index, revision, x, y, cursor = fields
            index, revision, cursor = int(index), int(revision), int(cursor)
            if revision <= self.revision:
                return None
            total = self.nx * self.ny
            if (
                not 0 < index < total
                or not 0 < cursor <= total
                or self.points
                or not all(math.isfinite(float(v)) for v in (x, y))
            ):
                raise ValueError("Invalid missed PCB point")
            row, col = divmod(cursor, self.nx)
            if cursor < total and index != row * self.nx + (self.nx - 1 - col if row % 2 else col):
                raise ValueError("PCB scan position mismatch")
            self.index, self.revision = index, revision
            self.state, self.missed, self.estimate = "point", True, None
            progress = tr._("Grid point") + f" {cursor + 1}/{total}" if cursor < total else tr._("Surface recheck")
            self.description = "\n".join(
                [
                    progress + "  ·  " + tr._("Probe did not trigger"),
                    f"X {x}    Y {y} mm   " + tr._("(machine coordinates)"),
                    tr._("Scan held at clearance. Check the probe and workholding."),
                    tr._("Retry checks the original reference, then resumes at this point."),
                ]
            )
            return "repair"
        if fields[1] == "REPAIR":
            _, _, _, index, revision, x, y, reference, measured, estimate = fields
            if int(revision) <= self.revision:
                return None
            if not 0 < int(index) < self.nx * self.ny or self.points:
                raise ValueError("Invalid repair index")
            if not all(math.isfinite(float(v)) for v in (x, y, reference)):
                raise ValueError("Invalid repair coordinates")
            self.missed = False
            self.index = int(index)
            self.revision = int(revision)
            self.state = "point"
            self.estimate = float(estimate) if math.isfinite(float(estimate)) else None
            observed = f"{float(measured):+.4f} mm" if math.isfinite(float(measured)) else tr._("inconsistent touches")
            suggested = f"{self.estimate:+.4f} mm" if self.estimate is not None else tr._("unavailable")
            self.description = "\n".join(
                [
                    f"X {x}    Y {y} mm   " + tr._("(machine coordinates)"),
                    tr._("Observed offset") + f"   {observed}",
                    tr._("Estimated offset from first Z") + f"   {suggested}",
                    tr._("The first slow Z is zero. Nearby readings account for board slope."),
                ]
            )
            return "repair"
        if fields[1] == "DOCKED":
            if self.state == "parking" and fields[3:] == [str(self.index), str(self.revision)]:
                self.docked_at = monotonic()
                self.state = "docked"
                return "repair"
            return None
        if fields[1] in ("POWER", "WAIT"):
            if not self.charge_seconds or fields[3:5] != [str(self.index), str(self.revision)]:
                return None
            if fields[1] == "WAIT" and self.state == "picking":
                self.state, self.pickup_ready = "docked", False
                return "repair"
            if fields[1] != "POWER" or self.state != "docked":
                return None
            _, _, _, _, _, remaining, voltage, ready = fields
            seconds = int(remaining)
            if not 0 <= seconds <= self.charge_seconds or not 0 < float(voltage) <= 4.2:
                raise ValueError("Invalid dock report")
            self.remaining, self.report_at = seconds, monotonic()
            self.pickup_ready = seconds == 0 and ready == "1" and float(voltage) >= 3.7
            return "power"
        if fields[1] == "ESTIMATED":
            _, _, _, index, value = fields
            if self.state != "estimating" or int(index) != self.index or not math.isfinite(float(value)):
                raise ValueError("Unexpected PCB estimate")
            self.estimates[self.index] = float(value)
            self.state = "scanning"
            return None
        if fields[1] == "EDITABLE" and fields[3:4] == ["1"]:
            x, y, dx, dy = map(float, fields[4:])
            if self.geometry or not all(map(math.isfinite, (x, y, dx, dy))) or not dx or not dy:
                raise ValueError("Invalid grid geometry")
            self.geometry = x, y, dx, dy
        if fields[1] == "POINT":
            _, _, _, index, value = fields
            index, value = int(index), float(value)
            if not 0 <= index < self.nx * self.ny or index in self.points or not math.isfinite(value):
                raise ValueError("Invalid PCB point")
            self.points[index] = value
        elif fields[1] == "REVIEW":
            _, _, _, nx, ny, reference, end, retries, checks = fields
            if (int(nx), int(ny)) != (self.nx, self.ny) or len(self.points) != self.nx * self.ny:
                raise ValueError("Incomplete PCB grid")
            if not all(math.isfinite(float(v)) for v in (reference, end)):
                raise ValueError("Invalid PCB reference")
            self.reviewing = True
            self.height_map = HeightMap(self)
            self.reference, self.end = reference, end
            self.retries, self.rechecks = int(retries), int(checks)
            return "review"


class PcbRepairPopup(ModalView):
    details = StringProperty("")
    status = StringProperty("")
    voltage = StringProperty("")
    choosing = BooleanProperty(False)
    docked = BooleanProperty(False)
    has_estimate = BooleanProperty(False)
    missed = BooleanProperty(False)
    can_pick_up = BooleanProperty(False)

    def __init__(self, run, controller, cancel, **kwargs):
        super().__init__(**kwargs)
        self.run = run
        self.controller = controller
        self._cancel = cancel
        self.refresh()

    def on_open(self):
        self._timer = Clock.schedule_interval(self.update_voltage, 1)

    def on_dismiss(self):
        if hasattr(self, "_timer"):
            self._timer.cancel()

    def update_voltage(self, *_):
        voltage = self.controller._vars().get("wpvoltage", 0)
        self.voltage = tr._("Last reported probe voltage") + (f"   {voltage:.2f} V" if voltage else "   —")

        run = self.run
        self.can_pick_up = self.docked and (not run.charge_seconds or run.fresh_power())
        if self.docked and run.charge_seconds:
            if run.remaining is None:
                self.status = tr._("Docked. Waiting for the first probe voltage report.")
            else:
                left = max(0, run.remaining - int(monotonic() - run.report_at))
                if monotonic() - run.docked_at > run.charge_seconds + 30:
                    self.status = tr._("Auto pickup expired. Confirm pickup after a fresh report of at least 3.70 V.")
                elif left:
                    self.status = tr._("Automatic pickup and retry in at least") + f" {left // 60}:{left % 60:02d}"
                else:
                    self.status = tr._("Awaiting a fresh reading of at least 3.70 V before automatic pickup.")

    def refresh(self):
        self.missed = self.run.missed
        self.details = self.run.description
        self.choosing = self.run.state == "point"
        self.docked = self.run.state == "docked"
        self.has_estimate = self.run.estimate is not None
        self.status = {
            "point": tr._("Timed charging authorizes automatic pickup and retry. Stay clear and supervise."),
            "parking": tr._("Returning the probe to its charging holder…"),
            "docked": tr._("Check the charge indicator. When charged, pick up T0 to calibrate and retry."),
            "picking": tr._("Picking up T0, calibrating and checking the original reference…"),
            "retrying": tr._("Checking the reference and reprobing suspect points…"),
            "estimating": tr._("Checking the corrected map…"),
        }[self.run.state]

        self.update_voltage()

    def cancel(self):
        if self.run.active(self.controller) and not self.run.reviewing:
            self._cancel()

    def choose(self, action, seconds=0):
        if not self.run.active(self.controller):
            return
        command = self.run.repair_command(action, seconds)
        if command:
            self.refresh()
            self.controller.executeCommand(command)
