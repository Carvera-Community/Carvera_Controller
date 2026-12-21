"""Pick the UI density for the platform before Kivy is loaded.

Kivy reads ``KIVY_METRICS_DENSITY`` once, when it is first imported, so this
module must not import Kivy. ``apply_density()`` is called from the top of
``main.py`` and routes to one detection method per platform:

- Android: fit the UI to the screen's pixel size (``DisplayMetrics``).
- iOS, iPhone only: fit the UI to the screen size that ``main.m`` exports.
  iPad keeps Kivy's default.
- Linux: follow the desktop's display scale, see ``linux_density()``.
- Windows and macOS are left to Kivy, which reads the window's DPI itself and
  follows it when the window moves to another monitor.

Add a platform by adding a detector and a branch in ``detect_density()``.

A density already set in the environment always wins, and the UI density
override in Settings is applied after Kivy loads, so it wins over all of these.

Linux, X11 and Wayland
----------------------
Kivy draws at a density of 1 on Linux. Kivy's SDL2 has no Wayland video
driver, so on a Wayland desktop the app runs through XWayland, and the
compositor handles XWayland windows in one of two ways:

1. It scales them itself (sway, niri, and GNOME and KDE by default). The app
   must draw at 1; the compositor enlarges the result.
2. It hands them unscaled pixels and leaves the scaling to the app (KDE's
   "apply scaling themselves", GNOME's native XWayland scaling, Hyprland's
   ``xwayland:force_zero_scaling``).

In case 2 the desktop tells X apps its scale through ``Xft.dpi`` in the X
resources, the setting GTK and Qt read too. KDE, GNOME and Xfce set it, on
Wayland and X11 alike, so it is the general way to find the scale. Hyprland
does not set it, so on Hyprland the scale is asked from Hyprland itself.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, MutableMapping

logger = logging.getLogger(__name__)

# Logical size the UI is laid out for; the fitted density on phones keeps at
# least this many density-independent pixels on screen.
FIT_WIDTH_DP = 1000
FIT_HEIGHT_DP = 550

_BASE_DPI = 96.0
_TIMEOUT = 1.0
_LINUX_MIN_SCALE = 0.5
_LINUX_MAX_SCALE = 4.0

Runner = Callable[[list[str]], "str | None"]
ResourceReader = Callable[[Mapping[str, str]], "str | None"]


def is_android(environ: Mapping[str, str] = os.environ) -> bool:
    return "ANDROID_ARGUMENT" in environ or "ANDROID_PRIVATE" in environ or "ANDROID_APP_PATH" in environ


def is_ios(environ: Mapping[str, str] = os.environ) -> bool:
    return environ.get("KIVY_BUILD") == "ios"


def fit_density(width_px: int, height_px: int) -> float:
    """The density that fits the UI's logical size on a screen, rounded down to 0.1."""
    width_density = int(width_px * 10 / FIT_WIDTH_DP) / 10
    height_density = int(height_px * 10 / FIT_HEIGHT_DP) / 10
    return min(width_density, height_density)


# --- Android ---------------------------------------------------------------


def _android_screen_px() -> tuple[int, int] | None:
    try:
        from jnius import autoclass
    except ImportError:
        print("Pyjnius Import Fail.")
        return None
    DisplayMetrics = autoclass("android.util.DisplayMetrics")
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    metrics = DisplayMetrics()
    PythonActivity.mActivity.getWindowManager().getDefaultDisplay().getMetrics(metrics)
    return metrics.widthPixels, metrics.heightPixels


def android_density(screen_px: Callable[[], tuple[int, int] | None] = _android_screen_px) -> float | None:
    size = screen_px()
    return fit_density(*size) if size else None


# --- iOS -------------------------------------------------------------------


def ios_density(environ: Mapping[str, str]) -> float | None:
    if environ.get("CARVERA_UI_IDIOM") != "phone":
        return None
    # Screen dimensions are exported by main.m (UIScreen access from pyobjus
    # is unreliable).
    try:
        return fit_density(int(environ["CARVERA_SCREEN_PX_W"]), int(environ["CARVERA_SCREEN_PX_H"]))
    except (KeyError, ValueError) as e:
        print(f"iOS density setup skipped: {e}")
        return None


# --- Linux -----------------------------------------------------------------


def _run(args: list[str]) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _load_libx11():
    for name in ("libX11.so.6", ctypes.util.find_library("X11")):
        if not name:
            continue
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    return None


def _read_x_resources(environ: Mapping[str, str]) -> str | None:
    """The X server's resource database (what ``xrdb -query`` prints), or None."""
    if not environ.get("DISPLAY"):
        return None
    x11 = _load_libx11()
    if x11 is None:
        return None
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XResourceManagerString.argtypes = [ctypes.c_void_p]
    x11.XResourceManagerString.restype = ctypes.c_char_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    display = x11.XOpenDisplay(environ["DISPLAY"].encode())
    if not display:
        return None
    try:
        resources = x11.XResourceManagerString(display)
        return resources.decode(errors="replace") if resources else None
    finally:
        x11.XCloseDisplay(display)


def xft_scale(resources: str | None) -> float | None:
    """Xft.dpi from the X resources as a multiple of 96, or None if it isn't set."""
    if not resources:
        return None
    for line in resources.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Xft.dpi":
            try:
                dpi = float(value.strip())
            except ValueError:
                return None
            return dpi / _BASE_DPI if dpi > 0 else None
    return None


def hyprland_scale(run: Runner = _run) -> float | None:
    """The scale Hyprland expects XWayland apps to draw at, or None if unknown.

    With ``xwayland:force_zero_scaling`` Hyprland hands XWayland apps unscaled
    pixels and the app must scale itself; without it Hyprland scales the
    window, so the app must stay at 1.
    """
    option = run(["hyprctl", "getoption", "xwayland:force_zero_scaling", "-j"])
    if option is None:
        return None
    try:
        data = json.loads(option)
    except ValueError:
        return None
    # Newer Hyprland reports {"bool": true}, older {"int": 1}.
    if not data.get("bool", data.get("int")):
        return 1.0

    monitors = run(["hyprctl", "monitors", "-j"])
    if monitors is None:
        return None
    try:
        outputs = json.loads(monitors)
    except ValueError:
        return None
    if not outputs:
        return None
    focused = next((m for m in outputs if m.get("focused")), outputs[0])
    try:
        return float(focused["scale"])
    except (KeyError, TypeError, ValueError):
        return None


def linux_density(
    environ: Mapping[str, str],
    run: Runner = _run,
    read_resources: ResourceReader = _read_x_resources,
) -> float | None:
    """The desktop's display scale for an X11 or XWayland window, or None to keep 1."""
    # A native Wayland SDL window (only with an SDL built with Wayland
    # support) is scaled by the compositor.
    if environ.get("SDL_VIDEODRIVER") == "wayland":
        return None
    scale = None
    # Hyprland knows whether it scales XWayland itself; ask it first.
    if environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        scale = hyprland_scale(run)
    if scale is None:
        scale = xft_scale(read_resources(environ))
    if scale is None or not _LINUX_MIN_SCALE <= scale <= _LINUX_MAX_SCALE:
        return None
    return round(scale, 2)


# --- Routing ---------------------------------------------------------------


def detect_density(
    environ: Mapping[str, str] = os.environ,
    platform: str = sys.platform,
    run: Runner = _run,
    read_resources: ResourceReader = _read_x_resources,
    android_screen_px: Callable[[], tuple[int, int] | None] = _android_screen_px,
) -> float | None:
    """The UI density for this platform, or None to keep Kivy's default."""
    if environ.get("KIVY_METRICS_DENSITY"):
        return None
    if is_android(environ):
        return android_density(android_screen_px)
    if is_ios(environ):
        return ios_density(environ)
    if platform.startswith("linux"):
        return linux_density(environ, run, read_resources)
    return None


def apply_density(environ: MutableMapping[str, str] = os.environ) -> None:
    """Set KIVY_METRICS_DENSITY for this platform. Call before importing Kivy."""
    density = detect_density(environ)
    if density is not None:
        environ["KIVY_METRICS_DENSITY"] = str(density)
        logger.info("Using UI density %s for this display", density)
