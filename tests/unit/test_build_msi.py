"""MSI version and channel mapping in scripts/msi_installer.py."""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "msi_installer.py"
_spec = importlib.util.spec_from_file_location("msi_installer", _SCRIPT)
assert _spec is not None and _spec.loader is not None
msi_installer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(msi_installer)


@pytest.mark.parametrize(
    ("package_version", "expected"),
    [
        ("2.3.0-RC2", "2.3.0"),  # MSI has no field for a pre-release suffix
        ("2026.11.28", "26.11.28"),  # dated dev builds exceed the MSI major limit of 255
    ],
)
def test_msi_version(package_version, expected):
    assert msi_installer.msi_version(package_version) == expected


def test_msi_version_rejects_out_of_range():
    with pytest.raises(ValueError, match="MSI version"):
        msi_installer.msi_version("1.256.0")


@pytest.mark.parametrize(
    ("package_version", "expected"),
    [
        ("2.3.0", "stable"),
        ("2.3.0-RC2", "rc"),
        ("2026.11.28", "rc"),  # dated dev builds install as the RC product
    ],
)
def test_msi_channel(package_version, expected):
    assert msi_installer.msi_channel(package_version) == expected
