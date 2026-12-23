"""Collect one C1 grid for review. Only the operator can release the firmware hold."""

import math
import secrets

from kivy.clock import Clock
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.modalview import ModalView

from carveracontroller.CNC import CNC
from carveracontroller.translation import tr


class PcbRun:
    def __init__(self, filename, nx, ny):
        self.filename = filename
        self.nx = nx
        self.ny = ny
        self.job = secrets.randbelow(900000) + 100000
        self.points = {}
        self.ready = False
        self.reviewing = False
        self.index = 0
        self.revision = 0
        self.state = "scanning"
        self.estimates = {}
        self.estimate = None
        self.description = ""

    def repair_command(self, action):
        if self.state == "docked":
            if action != 5:
                return None
        elif self.state != "point" or action not in (2, 3, 4) or (action == 2 and self.estimate is None):
            return None
        self.state = {2: "estimating", 3: "retrying", 4: "parking", 5: "picking"}[action]
        return f"M376.{action} Q{self.job} I{self.index} R{self.revision}"

    def receive(self, line):
        """Handle replies for this job. The final review requires a complete grid."""
        fields = line.split()
        if len(fields) < 3 or fields[0] != "PCB" or fields[2] != str(self.job) or self.reviewing:
            return None
        if fields[1] == "READY" and fields[3:] == ["R1"]:
            self.ready = True
            return None
        if not self.ready:
            return None
        if fields[1] == "REPAIR":
            _, _, _, index, revision, x, y, reference, measured, estimate = fields
            if int(revision) <= self.revision:
                return None
            if not 0 < int(index) < self.nx * self.ny or self.points:
                raise ValueError("Invalid repair index")
            if not all(math.isfinite(float(v)) for v in (x, y, reference)):
                raise ValueError("Invalid repair coordinates")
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
                self.state = "docked"
                return "repair"
            return None
        if fields[1] == "ESTIMATED":
            _, _, _, index, value = fields
            if self.state != "estimating" or int(index) != self.index or not math.isfinite(float(value)):
                raise ValueError("Unexpected PCB estimate")
            self.estimates[self.index] = float(value)
            self.state = "scanning"
            return None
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
            if self.state not in ("scanning", "retrying", "picking"):
                raise ValueError("Unresolved PCB point")
            self.reviewing = True
            notes = [
                tr._("Estimated") + f"   X{idx % self.nx + 1} Y{idx // self.nx + 1}   {value:+.4f} mm"
                for idx, value in self.estimates.items()
                if self.points[idx] == value
            ]
            rows = [
                "   ".join(f"{self.points[y * self.nx + x]:+.3f}" for x in range(self.nx))
                for y in reversed(range(self.ny))
            ]
            return "\n".join(
                [
                    self.filename,
                    tr._("Reference at start and finish (mm)") + f"   {reference}   {end}",
                    tr._("Retries") + f"   {int(retries)}     " + tr._("Surface rechecks") + f"   {int(checks)}",
                    tr._("Offsets in mm, back row first, X increasing to the right"),
                    *rows,
                    *notes,
                    "",
                    tr._("Check for dips, holes and clamp movement. Confirm starts milling. Cancel aborts the job."),
                ]
            )


class PcbRepairPopup(ModalView):
    details = StringProperty("")
    status = StringProperty("")
    voltage = StringProperty("")
    choosing = BooleanProperty(False)
    docked = BooleanProperty(False)
    has_estimate = BooleanProperty(False)

    def __init__(self, run, controller, cancel, **kwargs):
        super().__init__(**kwargs)
        self.run = run
        self.controller = controller
        self.cancel = cancel
        self.refresh()

    def on_open(self):
        self._timer = Clock.schedule_interval(self.update_voltage, 1)

    def on_dismiss(self):
        if hasattr(self, "_timer"):
            self._timer.cancel()

    def update_voltage(self, *_):
        voltage = CNC.vars.get("wpvoltage", 0)
        self.voltage = tr._("Last reported probe voltage") + (f"   {voltage:.2f} V" if voltage else "   —")

    def refresh(self):
        self.update_voltage()
        self.details = self.run.description
        self.choosing = self.run.state == "point"
        self.docked = self.run.state == "docked"
        self.has_estimate = self.run.estimate is not None
        self.status = {
            "point": tr._("Inspect the board. Keep the clamps and origin unchanged."),
            "parking": tr._("Returning the probe to its charging holder…"),
            "docked": tr._("Check the charge indicator. When charged, pick up T0 to calibrate and retry."),
            "picking": tr._("Picking up T0, calibrating and checking the original reference…"),
            "retrying": tr._("Checking the reference and reprobing suspect points…"),
            "estimating": tr._("Checking the corrected map…"),
        }[self.run.state]

    def choose(self, action):
        command = self.run.repair_command(action)
        if command:
            self.refresh()
            self.controller.executeCommand(command)
