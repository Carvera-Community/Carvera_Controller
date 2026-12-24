"""Local, byte-for-byte history of the config.txt loaded on connection."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import Lock

CONFIG_HISTORY_LIMIT_KEY = "config_history_limit"
DEFAULT_CONFIG_HISTORY_LIMIT = 10
REMOTE_CONFIG_PATH = "/sd/config.txt"

_STAMP_FORMAT = "%Y%m%dT%H%M%S%fZ"
_SNAPSHOT_NAME = re.compile(r"([0-9]+)-([0-9]{8}T[0-9]{12}Z)\.txt")
_MACHINE_DIR = re.compile(r"[0-9a-f]{64}")


def normalize_history_limit(value: object, *, fallback: int = DEFAULT_CONFIG_HISTORY_LIMIT) -> int:
    """Accept positive whole numbers, including Kivy's numeric strings such as '10.0'."""
    match = re.fullmatch(r"\+?([0-9]+)(?:\.0+)?", str(value).strip())
    if match is not None:
        try:
            return int(match[1]) or fallback
        except ValueError:
            pass
    return fallback


@dataclass(frozen=True)
class ConfigSnapshot:
    path: Path
    captured_at: datetime


def _write_atomic(path: Path, contents: bytes) -> None:
    fd, temp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


class ConfigHistory:
    """A single app-owned store shared by all sessions and download workers."""

    def __init__(self, user_data_dir: str | os.PathLike[str], limit: int = DEFAULT_CONFIG_HISTORY_LIMIT):
        self._root = Path(user_data_dir) / "config_history"
        self._lock = Lock()
        self._limit = limit

    def _machine_dir(self, machine_key: str) -> Path:
        # A digest avoids leaking connection details in filenames or aliasing
        # distinct endpoints whose names sanitize to the same filesystem path.
        return self._root / sha256(machine_key.encode("utf-8")).hexdigest()

    @staticmethod
    def _entries(directory: Path) -> list[tuple[int, ConfigSnapshot]]:
        entries = []
        try:
            paths = list(directory.iterdir())
        except FileNotFoundError:
            return []
        for path in paths:
            match = _SNAPSHOT_NAME.fullmatch(path.name)
            if match is None or path.is_symlink() or not path.is_file():
                continue
            try:
                sequence = int(match[1])
                captured_at = datetime.strptime(match[2], _STAMP_FORMAT).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            entries.append((sequence, ConfigSnapshot(path, captured_at)))
        return sorted(entries, key=lambda entry: entry[0], reverse=True)

    @staticmethod
    def _prune(entries: list[tuple[int, ConfigSnapshot]], limit: int) -> None:
        for _, snapshot in reversed(entries[limit:]):
            snapshot.path.unlink(missing_ok=True)

    def snapshots(self, machine_key: str) -> list[ConfigSnapshot]:
        with self._lock:
            return [snapshot for _, snapshot in self._entries(self._machine_dir(machine_key))]

    def record(self, machine_key: str, config_path: str | os.PathLike[str]) -> ConfigSnapshot:
        """Return the snapshot matching the confirmed config, reusing it if unchanged."""
        with self._lock:
            contents = Path(config_path).read_bytes()
            directory = self._machine_dir(machine_key)
            entries = self._entries(directory)
            if not entries or entries[0][1].path.read_bytes() != contents:
                sequence = entries[0][0] + 1 if entries else 1
                captured_at = datetime.now(timezone.utc)
                path = directory / f"{sequence}-{captured_at.strftime(_STAMP_FORMAT)}.txt"
                directory.mkdir(parents=True, exist_ok=True)
                _write_atomic(path, contents)
                entries.insert(0, (sequence, ConfigSnapshot(path, captured_at)))
            self._prune(entries, self._limit)
            return entries[0][1]

    def set_limit(self, limit: int) -> None:
        """Apply the limit to every saved history, including offline machines."""
        with self._lock:
            self._limit = limit
            try:
                directories = list(self._root.iterdir())
            except FileNotFoundError:
                return
            error = None
            for directory in directories:
                if _MACHINE_DIR.fullmatch(directory.name) and not directory.is_symlink() and directory.is_dir():
                    try:
                        self._prune(self._entries(directory), limit)
                    except OSError as exc:
                        error = exc
            if error is not None:
                raise error

    def export(self, snapshot: ConfigSnapshot, destination: str | os.PathLike[str]) -> None:
        """Write a copy without modifying any stored snapshot."""
        path = Path(destination)
        with self._lock:
            if path.resolve().is_relative_to(self._root.resolve()):
                raise OSError("The destination is inside the config history store")
            _write_atomic(path, snapshot.path.read_bytes())
