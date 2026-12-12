"""Linux desktop display scale detection."""

import json

from carveracontroller.desktop_scale import apply_desktop_scale, detect_scale

HYPR = {"HYPRLAND_INSTANCE_SIGNATURE": "abc", "WAYLAND_DISPLAY": "wayland-1"}


def fake_run(outputs):
    def run(args):
        return outputs.get(" ".join(args[:2]))

    return run


def hypr_outputs(zero_scaling, monitors):
    return {
        "hyprctl getoption": json.dumps({"option": "xwayland:force_zero_scaling", "bool": zero_scaling}),
        "hyprctl monitors": json.dumps(monitors),
    }


def test_hyprland_zero_scaling_uses_focused_monitor_scale():
    run = fake_run(hypr_outputs(True, [{"scale": 1.0, "focused": False}, {"scale": 1.5, "focused": True}]))
    assert detect_scale(HYPR, "linux", run) == 1.5


def test_hyprland_old_int_option_format():
    outputs = hypr_outputs(True, [{"scale": 2.0, "focused": True}])
    outputs["hyprctl getoption"] = json.dumps({"option": "xwayland:force_zero_scaling", "int": 1})
    assert detect_scale(HYPR, "linux", fake_run(outputs)) == 2.0


def test_hyprland_scaling_xwayland_itself_keeps_density_one():
    run = fake_run(hypr_outputs(False, [{"scale": 1.5, "focused": True}]))
    assert detect_scale(HYPR, "linux", run) == 1.0


def test_xft_dpi_on_x11():
    run = fake_run({"xrdb -query": "Xcursor.size:\t24\nXft.dpi:\t144\n"})
    assert detect_scale({"DISPLAY": ":0"}, "linux", run) == 1.5


def test_falls_back_to_xft_when_hyprctl_fails():
    run = fake_run({"xrdb -query": "Xft.dpi:\t192\n"})
    assert detect_scale(HYPR, "linux", run) == 2.0


def test_nothing_known_keeps_default():
    assert detect_scale({"DISPLAY": ":0"}, "linux", fake_run({})) is None


def test_respects_explicit_density_and_other_platforms():
    run = fake_run({"xrdb -query": "Xft.dpi:\t144\n"})
    assert detect_scale({"KIVY_METRICS_DENSITY": "1"}, "linux", run) is None
    assert detect_scale({"SDL_VIDEODRIVER": "wayland"}, "linux", run) is None
    assert detect_scale({}, "win32", run) is None
    assert detect_scale({}, "darwin", run) is None


def test_apply_sets_env_only_when_scaled(monkeypatch):
    monkeypatch.setattr("carveracontroller.desktop_scale.detect_scale", lambda environ: 1.5)
    env = {}
    apply_desktop_scale(env)
    assert env == {"KIVY_METRICS_DENSITY": "1.5"}

    monkeypatch.setattr("carveracontroller.desktop_scale.detect_scale", lambda environ: 1.0)
    env = {}
    apply_desktop_scale(env)
    assert env == {}
