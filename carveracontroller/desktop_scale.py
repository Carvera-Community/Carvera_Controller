"""Detect the desktop's display scale on Linux, so the UI is sized to match it.

Kivy draws at a density of 1 on Linux unless told otherwise. On a HiDPI screen
that leaves text tiny while layouts that fill the window by proportion grow,
which looks stretched. This module works out the scale the desktop uses before
Kivy creates its window. It must not import Kivy: KIVY_METRICS_DENSITY is only
read when Kivy is first imported.

The scale comes from, in order:

1. Hyprland, when it hands XWayland apps unscaled pixels
   (``xwayland:force_zero_scaling``): the focused monitor's scale. When
   Hyprland scales XWayland itself, the app must stay at 1.
2. ``Xft.dpi`` from the X resources: GNOME, KDE, Xfce and most X11 setups set
   it to 96 times their scale, for X11 and XWayland apps alike.

Anything else leaves Kivy's default alone.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys

logger = logging.getLogger(__name__)

_BASE_DPI = 96.0
_TIMEOUT = 1.0


def _run(args: list[str]) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def hyprland_scale(run=_run) -> float | None:
    """The scale Hyprland expects XWayland apps to draw at, or None if unknown."""
    option = run(["hyprctl", "getoption", "xwayland:force_zero_scaling", "-j"])
    if option is None:
        return None
    try:
        data = json.loads(option)
    except ValueError:
        return None
    # Newer Hyprland reports {"bool": true}, older {"int": 1}.
    zero_scaling = data.get("bool", data.get("int"))
    if not zero_scaling:
        # Hyprland scales XWayland windows itself.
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


def xft_scale(run=_run) -> float | None:
    """Xft.dpi as a multiple of 96, or None if it isn't set."""
    resources = run(["xrdb", "-query"])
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


def detect_scale(environ=os.environ, platform: str = sys.platform, run=_run) -> float | None:
    """The desktop's display scale, or None to keep Kivy's default."""
    if not platform.startswith("linux"):
        return None
    if "ANDROID_ARGUMENT" in environ or "ANDROID_PRIVATE" in environ:
        return None
    if environ.get("KIVY_METRICS_DENSITY"):
        return None
    # A native Wayland SDL window is scaled by the compositor.
    if environ.get("SDL_VIDEODRIVER") == "wayland":
        return None

    scale = None
    if environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        scale = hyprland_scale(run)
    if scale is None:
        scale = xft_scale(run)
    if scale is None or not 0.5 <= scale <= 4.0:
        return None
    return round(scale, 2)


def apply_desktop_scale(environ=os.environ) -> None:
    """Set KIVY_METRICS_DENSITY from the desktop's scale. Call before importing Kivy."""
    scale = detect_scale(environ)
    if scale is not None and scale != 1.0:
        environ["KIVY_METRICS_DENSITY"] = str(scale)
        logger.info("Desktop display scale %s detected, using it as the UI density", scale)
