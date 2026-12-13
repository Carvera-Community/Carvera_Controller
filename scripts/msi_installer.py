"""Build the Windows MSI installer with the WiX Toolset.

Kept apart from build.py so the helpers can be imported (and unit tested)
without PyInstaller installed. See docs/windows-installer.md.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

PACKAGE_NAME = "carveracontroller"
ROOT_PATH = Path(__file__).resolve().parent.parent
ROOT_ASSETS_PATH = ROOT_PATH / "assets" / "packaging"

# ------ Windows MSI installer (WiX Toolset) ------
# WiX v7 requires accepting its Open Source Maintenance Fee EULA on every run.
# The fee applies only to revenue-generating use over US$10k/year.
# See docs/windows-installer.md.
WIX_VERSION = "7.0.1"
WIX_EULA_ID = "wix7"
WIX_UI_EXTENSION = "WixToolset.UI.wixext"
WXS_PATH = ROOT_ASSETS_PATH / "windows" / "carveracontroller.wxs"


def msi_version(package_version: str) -> str:
    """Version string Windows Installer accepts for ``package_version``.

    MSI ProductVersion is ``major.minor.build`` with major and minor at most 255 and build
    at most 65535. Any fourth field is ignored when comparing versions, so a pre-release
    suffix cannot be represented: ``2.3.0-RC2`` and ``2.3.0`` both become ``2.3.0``.

    Dev builds are dated (``2026.11.28``), and 2026 is over the major limit, so the year
    is shortened to two digits (``26.11.28``).

    Examples:
    - "2.3.0" -> "2.3.0"
    - "2.3.0-RC2" -> "2.3.0"
    - "2026.11.28" -> "26.11.28"
    """
    major, minor, build = (int(part) for part in package_version.split("-", 1)[0].split("."))
    if major > 255:
        major %= 100
    if major > 255 or minor > 255 or build > 65535:
        raise ValueError(f"Version {package_version} cannot be expressed as an MSI version (max 255.255.65535)")
    return f"{major}.{minor}.{build}"


def msi_channel(package_version: str) -> str:
    """Which MSI product ``package_version`` builds as: ``"stable"`` or ``"rc"``.

    Pre-releases (``2.3.0-RC2``) and dated dev builds (``2026.11.28``) build as the
    separate RC product, so they install alongside a stable release instead of
    replacing it. See the channel notes in carveracontroller.wxs.
    """
    base, _, suffix = package_version.partition("-")
    if suffix or int(base.split(".")[0]) >= 2000:
        return "rc"
    return "stable"


def write_license_rtf(license_path: Path, rtf_path: Path) -> Path:
    """Convert the plain-text ``LICENSE`` into the RTF the MSI licence dialog requires.

    The WiX licence dialog only displays RTF. Generating it from ``LICENSE`` at build time
    keeps a single source of truth. A monospaced font keeps the GPL's text layout intact.
    """
    text = license_path.read_text(encoding="utf-8")
    escaped = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    body = "\\par\n".join(escaped.splitlines())
    rtf_path.parent.mkdir(parents=True, exist_ok=True)
    rtf_path.write_text(
        "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fmodern Consolas;}}\\f0\\fs16\n" + body + "\n}\n",
        encoding="ascii",
    )
    return rtf_path


def find_wix() -> str:
    """Path of the pinned ``wix`` CLI, or exit with install instructions."""
    install_hint = f"Install it with: dotnet tool install --global wix --version {WIX_VERSION}"
    wix = shutil.which("wix") or shutil.which(str(Path.home() / ".dotnet" / "tools" / "wix"))
    if not wix:
        logger.error(f"WiX Toolset not found. {install_hint}")
        sys.exit(1)

    result = subprocess.run([wix, "--version", "-acceptEula", WIX_EULA_ID], capture_output=True, text=True)
    found = result.stdout.strip().split("+", 1)[0]
    if found != WIX_VERSION:
        logger.error(
            f"WiX {WIX_VERSION} is required, found '{found}' at {wix}. "
            f"Run: dotnet tool update --global wix --version {WIX_VERSION}"
        )
        sys.exit(1)
    return wix


def ensure_wix_ui_extension(wix: str) -> None:
    """Install the WiX UI extension (the installer dialogs) into the global cache if missing."""
    wanted = f"{WIX_UI_EXTENSION} {WIX_VERSION}"
    # No check=True: `wix extension list` exits with code 2 when no extensions are
    # installed yet (as on a fresh CI runner). Treat that the same as "not listed".
    listed = subprocess.run(
        [wix, "extension", "list", "-g", "-acceptEula", WIX_EULA_ID], capture_output=True, text=True
    )
    if listed.returncode == 0 and wanted in listed.stdout:
        return
    logger.info(f"Adding WiX extension {wanted}")
    subprocess.run(
        [wix, "extension", "add", "-g", f"{WIX_UI_EXTENSION}/{WIX_VERSION}", "-acceptEula", WIX_EULA_ID],
        check=True,
    )


def build_msi(package_version: str) -> Path:
    """Package the PyInstaller onedir output in ``dist/carveracontroller/`` as an MSI.

    Returns the path of ``dist/carveracontroller-community-<version>-windows-x64.msi``.
    """
    payload_dir = ROOT_PATH / "dist" / PACKAGE_NAME
    if not (payload_dir / f"{PACKAGE_NAME}.exe").is_file():
        logger.error(f"MSI payload not found at {payload_dir}. The onedir PyInstaller build must run first.")
        sys.exit(1)

    wix = find_wix()
    ensure_wix_ui_extension(wix)

    license_rtf = write_license_rtf(ROOT_PATH / "LICENSE", ROOT_PATH / "build" / "License.rtf")
    output = ROOT_PATH / "dist" / f"carveracontroller-community-{package_version}-windows-x64.msi"
    product_version = msi_version(package_version)
    channel = msi_channel(package_version)
    logger.info(f"Building MSI {output.name} (MSI ProductVersion {product_version}, {channel} product)")

    # Paths are absolute because <Files Include> resolves relative paths against the .wxs
    # file's folder. -wx turns warnings into errors, so a harvest that finds no files
    # (WIX8600) fails the build instead of producing an empty installer.
    subprocess.run(
        [
            wix,
            "build",
            str(WXS_PATH),
            "-arch",
            "x64",
            "-acceptEula",
            WIX_EULA_ID,
            "-ext",
            WIX_UI_EXTENSION,
            "-wx",
            "-pdbtype",
            "none",
            "-d",
            f"Version={product_version}",
            "-d",
            f"Channel={channel}",
            "-d",
            f"PayloadDir={payload_dir}",
            "-d",
            f"IconFile={ROOT_ASSETS_PATH / 'icon-src.ico'}",
            "-d",
            f"LicenseRtf={license_rtf}",
            "-o",
            str(output),
        ],
        check=True,
    )
    return output
