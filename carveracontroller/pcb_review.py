"""Collect one C1 grid for review. Only the operator can release the firmware hold."""

import math
import secrets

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

    def receive(self, line):
        """Return a review message only for a complete, matching map."""
        fields = line.split()
        if len(fields) < 3 or fields[0] != "PCB" or fields[2] != str(self.job) or self.reviewing:
            return None
        if fields[1] == "READY" and len(fields) == 3:
            self.ready = True
            return None
        if not self.ready:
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
            self.reviewing = True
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
                    "",
                    tr._("Check for dips, holes and clamp movement. Confirm starts milling. Cancel aborts the job."),
                ]
            )
