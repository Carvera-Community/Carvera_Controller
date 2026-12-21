"""UI density detection before Kivy loads."""

import json

import pytest

from carveracontroller.dpi_detection import (
    apply_density,
    detect_density,
    fit_density,
    is_android,
    is_ios,
    xft_scale,
)

HYPR = {"HYPRLAND_INSTANCE_SIGNATURE": "abc", "WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}
X11 = {"DISPLAY": ":0"}


def fake_run(outputs):
    def run(args):
        return outputs.get(" ".join(args[:2]))

    return run


def resources(text):
    return lambda environ: text


def no_resources(environ):
    return None


def hypr_outputs(zero_scaling, monitors):
    return {
        "hyprctl getoption": json.dumps({"option": "xwayland:force_zero_scaling", "bool": zero_scaling}),
        "hyprctl monitors": json.dumps(monitors),
    }


def linux(environ, run=None, read_resources=no_resources):
    return detect_density(environ, "linux", run or fake_run({}), read_resources)


# --- Routing ---------------------------------------------------------------


def test_platform_checks():
    assert is_android({"ANDROID_ARGUMENT": "x"})
    assert is_android({"ANDROID_APP_PATH": "x"})
    assert not is_android({})
    assert is_ios({"KIVY_BUILD": "ios"})
    assert not is_ios({})


def test_explicit_density_always_wins():
    env = {"KIVY_METRICS_DENSITY": "1", **X11}
    assert linux(env, read_resources=resources("Xft.dpi:\t144\n")) is None
    android = {"KIVY_METRICS_DENSITY": "1", "ANDROID_ARGUMENT": "x"}
    assert detect_density(android, "linux", android_screen_px=lambda: (2000, 1100)) is None


def test_windows_and_macos_are_left_to_kivy():
    read = resources("Xft.dpi:\t144\n")
    assert detect_density(X11, "win32", fake_run({}), read) is None
    assert detect_density(X11, "darwin", fake_run({}), read) is None


def test_apply_density_sets_environment(monkeypatch):
    monkeypatch.setattr("carveracontroller.dpi_detection.detect_density", lambda environ: 1.5)
    env = {}
    apply_density(env)
    assert env["KIVY_METRICS_DENSITY"] == "1.5"


def test_apply_density_leaves_environment_alone_when_unknown(monkeypatch):
    monkeypatch.setattr("carveracontroller.dpi_detection.detect_density", lambda environ: None)
    env = {}
    apply_density(env)
    assert "KIVY_METRICS_DENSITY" not in env


# --- Android and iOS: fit the UI to the screen ------------------------------


def test_fit_density_uses_the_tighter_axis_rounded_down():
    assert fit_density(2400, 1080) == 1.9  # height: 1080 / 550 = 1.96
    assert fit_density(1000, 2000) == 1.0  # width limits
    assert fit_density(2532, 1170) == 2.1


def test_android_fits_the_screen():
    env = {"ANDROID_ARGUMENT": "x"}
    assert detect_density(env, "linux", android_screen_px=lambda: (2400, 1080)) == 1.9


def test_android_without_pyjnius_keeps_default():
    env = {"ANDROID_ARGUMENT": "x"}
    assert detect_density(env, "linux", android_screen_px=lambda: None) is None


def test_iphone_fits_the_exported_screen_size():
    env = {
        "KIVY_BUILD": "ios",
        "CARVERA_UI_IDIOM": "phone",
        "CARVERA_SCREEN_PX_W": "2532",
        "CARVERA_SCREEN_PX_H": "1170",
    }
    assert detect_density(env, "ios") == 2.1


def test_ipad_and_missing_screen_size_keep_default():
    assert detect_density({"KIVY_BUILD": "ios", "CARVERA_UI_IDIOM": "pad"}, "ios") is None
    assert detect_density({"KIVY_BUILD": "ios", "CARVERA_UI_IDIOM": "phone"}, "ios") is None


# --- Linux: X11 and XWayland ------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Xcursor.size:\t24\nXft.dpi:\t144\n", 1.5),
        ("Xft.dpi: 192", 2.0),
        ("Xft.antialias:\t1\n", None),
        ("Xft.dpi:\tbogus\n", None),
        ("Xft.dpi:\t0\n", None),
        (None, None),
    ],
)
def test_xft_scale(text, expected):
    assert xft_scale(text) == expected


def test_xft_dpi_sets_the_scale_on_x11_and_xwayland():
    # GNOME, KDE and Xfce publish their scale as Xft.dpi, on X11 and Wayland.
    read = resources("Xft.dpi:\t144\n")
    assert linux(X11, read_resources=read) == 1.5
    assert linux({"WAYLAND_DISPLAY": "wayland-0", **X11}, read_resources=read) == 1.5


def test_no_xft_dpi_keeps_default():
    assert linux(X11) is None


def test_out_of_range_scale_is_ignored():
    assert linux(X11, read_resources=resources("Xft.dpi:\t960\n")) is None


def test_native_wayland_sdl_window_is_left_to_the_compositor():
    env = {"SDL_VIDEODRIVER": "wayland", **X11}
    assert linux(env, read_resources=resources("Xft.dpi:\t144\n")) is None


def test_hyprland_zero_scaling_uses_focused_monitor_scale():
    run = fake_run(hypr_outputs(True, [{"scale": 1.0, "focused": False}, {"scale": 1.5, "focused": True}]))
    assert linux(HYPR, run) == 1.5


def test_hyprland_old_int_option_format():
    outputs = hypr_outputs(True, [{"scale": 2.0, "focused": True}])
    outputs["hyprctl getoption"] = json.dumps({"option": "xwayland:force_zero_scaling", "int": 1})
    assert linux(HYPR, fake_run(outputs)) == 2.0


def test_hyprland_scaling_xwayland_itself_keeps_density_one_despite_xft():
    run = fake_run(hypr_outputs(False, [{"scale": 1.5, "focused": True}]))
    assert linux(HYPR, run, resources("Xft.dpi:\t144\n")) == 1.0


def test_falls_back_to_xft_when_hyprctl_fails():
    assert linux(HYPR, read_resources=resources("Xft.dpi:\t192\n")) == 2.0
