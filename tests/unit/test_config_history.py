from concurrent.futures import ThreadPoolExecutor

import pytest

from carveracontroller.addons.config_history import (
    DEFAULT_CONFIG_HISTORY_LIMIT,
    ConfigHistory,
    normalize_history_limit,
)


def _contents(history, key):
    return [snapshot.path.read_bytes() for snapshot in history.snapshots(key)]


def test_history_persists_and_compares_to_latest_not_all_versions(tmp_path):
    cache = tmp_path / "config.txt"
    original = b"# comment\r\nstep 100\r\n"
    cache.write_bytes(original)
    history = ConfigHistory(tmp_path)
    history.record("one", cache)

    history = ConfigHistory(tmp_path)
    history.record("one", cache)
    assert _contents(history, "one") == [original]

    cache.write_bytes(b"step 200\n")
    history.record("one", cache)
    cache.write_bytes(original)
    history.record("one", cache)
    assert _contents(history, "one") == [original, b"step 200\n", original]


def test_retention_is_per_machine_and_lower_limit_prunes_all(tmp_path):
    history = ConfigHistory(tmp_path, limit=3)
    cache = tmp_path / "config.txt"
    # These endpoints would alias if non-alphanumeric characters were sanitized.
    for key in ("usb:/dev/tty0", "usb:_dev_tty0"):
        for value in range(4):
            cache.write_bytes(f"{key} {value}".encode())
            history.record(key, cache)

    assert _contents(history, "usb:/dev/tty0") == [
        b"usb:/dev/tty0 3",
        b"usb:/dev/tty0 2",
        b"usb:/dev/tty0 1",
    ]
    assert len(history.snapshots("usb:_dev_tty0")) == 3
    assert history.snapshots("wifi:one:2222") == []

    history = ConfigHistory(tmp_path)
    history.set_limit(1)
    assert _contents(history, "usb:/dev/tty0") == [b"usb:/dev/tty0 3"]
    assert _contents(history, "usb:_dev_tty0") == [b"usb:_dev_tty0 3"]

    cache.write_bytes(b"new")
    history.record("usb:_dev_tty0", cache)
    assert _contents(history, "usb:_dev_tty0") == [b"new"]
    assert _contents(history, "usb:/dev/tty0") == [b"usb:/dev/tty0 3"]


def test_concurrent_recording_of_same_config_does_not_duplicate(tmp_path):
    history = ConfigHistory(tmp_path)
    cache = tmp_path / "config.txt"
    cache.write_bytes(b"unchanged")
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda _: history.record("machine", cache), range(12)))
    assert _contents(history, "machine") == [b"unchanged"]


def test_failed_atomic_write_does_not_prune_last_snapshot(tmp_path, monkeypatch):
    history = ConfigHistory(tmp_path, limit=1)
    cache = tmp_path / "config.txt"
    cache.write_bytes(b"good")
    history.record("machine", cache)
    cache.write_bytes(b"new")

    def fail(_source, _destination):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("carveracontroller.addons.config_history.config_history.os.replace", fail)
        with pytest.raises(OSError, match="disk full"):
            history.record("machine", cache)
    (snapshot,) = history.snapshots("machine")
    assert snapshot.path.read_bytes() == b"good"
    assert list(snapshot.path.parent.iterdir()) == [snapshot.path]

    history.record("machine", cache)
    assert _contents(history, "machine") == [b"new"]


def test_export_writes_exact_bytes_without_changing_history(tmp_path):
    history = ConfigHistory(tmp_path)
    cache = tmp_path / "config.txt"
    raw = b"# preserved\r\ncalibration 0.001\r\n"
    cache.write_bytes(raw)
    history.record("machine", cache)
    (snapshot,) = history.snapshots("machine")
    cache.write_bytes(b"replace me")
    history.export(snapshot, cache)
    assert cache.read_bytes() == raw
    assert _contents(history, "machine") == [raw]


@pytest.mark.parametrize("value", [None, "", "-1", "0", "1.5", "nan", "inf", "1e9999"])
def test_invalid_limit_uses_default(value):
    assert normalize_history_limit(value) == DEFAULT_CONFIG_HISTORY_LIMIT


@pytest.mark.parametrize(("value", "count"), [(1, 1), ("3.0", 3), (" 20 ", 20)])
def test_positive_whole_limit(value, count):
    assert normalize_history_limit(value) == count
