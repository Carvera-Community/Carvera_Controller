"""MSI helpers in scripts/build.py: version mapping and licence RTF."""

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
# build.py imports update_translations as a sibling module.
sys.path.insert(0, str(_SCRIPTS))
_spec = importlib.util.spec_from_file_location("build", _SCRIPTS / "build.py")
assert _spec is not None and _spec.loader is not None
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


@pytest.mark.parametrize(
    ("package_version", "expected"),
    [
        ("2.3.0", "2.3.0"),
        # MSI ignores a fourth field, so pre-release suffixes cannot be represented.
        ("2.3.0-RC2", "2.3.0"),
        ("1.0.0-BETA2", "1.0.0"),
        # Dev builds are dated; the year exceeds the MSI major limit of 255.
        ("2026.11.28", "26.11.28"),
        ("2026.1.5", "26.1.5"),
    ],
)
def test_msi_version(package_version, expected):
    assert build.msi_version(package_version) == expected


@pytest.mark.parametrize("package_version", ["1.256.0", "1.2.65536"])
def test_msi_version_rejects_out_of_range(package_version):
    with pytest.raises(ValueError, match="MSI version"):
        build.msi_version(package_version)


def test_write_license_rtf_escapes_rtf_control_characters(tmp_path):
    license_path = tmp_path / "LICENSE"
    license_path.write_text("Line {one}\nback\\slash\n\nend\n", encoding="utf-8")

    rtf = build.write_license_rtf(license_path, tmp_path / "out" / "License.rtf").read_text(encoding="ascii")

    assert rtf.startswith("{\\rtf1")
    assert rtf.rstrip().endswith("}")
    assert "Line \\{one\\}\\par\nback\\\\slash\\par\n\\par\nend\n}" in rtf


def test_repo_license_is_ascii():
    """The real LICENSE must stay ASCII, because the RTF is written with no codepage escapes."""
    repo_license = Path(__file__).resolve().parents[2] / "LICENSE"
    repo_license.read_text(encoding="utf-8").encode("ascii")
