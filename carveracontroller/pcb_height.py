"""PCB height map. Use the firmware's four-decimal wire precision throughout."""

import csv
import re
from datetime import datetime
from pathlib import Path


def units(text):
    if not re.fullmatch(r"[+-]?(?:[0-9]{1,4}(?:\.[0-9]{0,4})?|\.[0-9]{1,4})", text.strip()):
        raise ValueError("Invalid millimetres")
    return round(float(text) * 10000)


def mm(value):
    return f"{value / 10000:+.4f}"


class HeightMap:
    def __init__(self, run):
        self.nx, self.ny, self.job = run.nx, run.ny, run.job
        self.geometry = run.geometry
        self.original = tuple(round(run.points[i] * 10000) for i in range(self.nx * self.ny))
        self.values = self.original
        self.estimates = {i for i, z in run.estimates.items() if run.points[i] == z}
        self.history = []
        self.batch = ()
        self.verified = 0

    def position(self, i):
        x, y, dx, dy = self.geometry
        return x + dx * (i % self.nx), y + dy * (i // self.nx)

    @property
    def changes(self):
        return tuple((i, z) for i, z in enumerate(self.values) if z != self.original[i])

    @property
    def editable(self):
        return self.geometry is not None and not self.batch

    @property
    def can_approve(self):
        return self.verified == len(self.batch) and self.changes == self.batch

    def update(self, edits):
        if not self.editable:
            raise ValueError("Map locked")
        values = list(self.values)
        for i, value in edits:
            if not 0 < i < len(values) or type(value) is not int or abs(self.original[i] - value) > 1000:
                raise ValueError("Invalid point or adjustment")
            values[i] = value
        if tuple(values) != self.values:
            self.history.append(self.values)
            self.values = tuple(values)

    def cap(self, limit):
        self.update((i, limit) for i, z in enumerate(self.values) if i and z > limit)

    def undo(self):
        if self.editable and self.history:
            self.values = self.history.pop()

    def begin(self, directory):
        if not self.editable or not self.changes:
            raise ValueError("No editable points")
        directory = Path(directory) / "pcb-maps"
        directory.mkdir(parents=True, exist_ok=True)
        name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        with (directory / f"{name}-{self.job}.csv").open("x", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(
                ["column", "row", "machine_x_mm", "machine_y_mm", "original_mm", "proposed_mm", "estimated"]
            )
            for i, value in enumerate(self.values):
                x, y = self.position(i)
                writer.writerow(
                    [
                        i % self.nx + 1,
                        i // self.nx + 1,
                        f"{x:.4f}",
                        f"{y:.4f}",
                        mm(self.original[i]),
                        mm(value),
                        i in self.estimates,
                    ]
                )
        self.batch = self.changes

    def command(self):
        i, value = self.batch[self.verified]
        return f"M377.6 Q{self.job} R{self.verified + 1} L{len(self.batch)} I{i} V{value}"

    def acknowledge(self, fields):
        if self.verified >= len(self.batch):
            raise ValueError("Unexpected edit")
        i, value = self.batch[self.verified]
        if fields != [str(self.verified + 1), str(len(self.batch)), str(i), f"{value / 10000:.4f}"]:
            raise ValueError("PCB edit readback mismatch")
        self.verified += 1
