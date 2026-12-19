"""Multiple machine connections stay isolated and only show a tab bar past the first."""

import json
from pathlib import Path
from types import SimpleNamespace

from kivy.clock import Clock
from kivy.config import Config
from kivy.core.window import Window
from kivy.uix.widget import Widget

from carveracontroller import connections
from carveracontroller.addons.pendant.pendant import Pendant
from carveracontroller.CNC import CNC
from carveracontroller.cnc_session import bind_cnc_vars, new_session_vars, reset_cnc_vars
from carveracontroller.connections import (
    ConnectionHost,
    allow_multiple_connections,
    connection_tab_title,
    session_is_connected,
    session_machine_model,
    should_open_additional_session,
    tab_bar_visible,
    widget_session,
)
from carveracontroller.Controller import NOT_CONNECTED, Controller
from carveracontroller.main import LightProperty, MachineSession, settings_bool_keys
from carveracontroller.ui.theme import machine_state_color

_ROOT_CONFIG = Path(__file__).resolve().parents[2] / "carveracontroller" / "controller_config.json"


def test_session_machine_model_comes_from_the_connection():
    detected = SimpleNamespace(machine_model="Z1", model="C1")
    published = SimpleNamespace(machine_model="", model="CA1")
    assert session_machine_model(detected) == "Z1"
    assert session_machine_model(published) == "CA1"
    assert session_machine_model(SimpleNamespace()) == ""
    assert session_machine_model(None) == ""


def test_allow_multiple_connections_defaults_off():
    definition = json.loads(_ROOT_CONFIG.read_text(encoding="utf-8"))
    option = next(item for item in definition if item.get("key") == "allow_multiple_connections")
    assert option["type"] == "bool"
    assert option["section"] == "carvera"
    assert option["title"] == "Allow multiple machine connections"
    assert option["default"] == "0"
    assert ("carvera", "allow_multiple_connections") in set(settings_bool_keys())


def test_allow_multiple_connections_reads_config():
    had_section = Config.has_section("carvera")
    if not had_section:
        Config.add_section("carvera")
    had_option = Config.has_option("carvera", "allow_multiple_connections")
    previous = Config.get("carvera", "allow_multiple_connections") if had_option else None
    try:
        if had_option:
            Config.remove_option("carvera", "allow_multiple_connections")
        assert allow_multiple_connections() is False
        Config.set("carvera", "allow_multiple_connections", "1")
        assert allow_multiple_connections() is True
        Config.set("carvera", "allow_multiple_connections", "0")
        assert allow_multiple_connections() is False
    finally:
        if had_option:
            Config.set("carvera", "allow_multiple_connections", previous)
        elif Config.has_option("carvera", "allow_multiple_connections"):
            Config.remove_option("carvera", "allow_multiple_connections")
        if not had_section and Config.has_section("carvera"):
            Config.remove_section("carvera")


def test_second_connection_opens_only_when_allowed_and_already_connected():
    assert should_open_additional_session(False, False) is False
    assert should_open_additional_session(True, False) is False
    assert should_open_additional_session(False, True) is False
    assert should_open_additional_session(True, True) is True


def test_tab_bar_is_hidden_until_a_second_connection_exists():
    assert tab_bar_visible(0) is False
    assert tab_bar_visible(1) is False
    assert tab_bar_visible(2) is True


def test_connection_tab_title_uses_the_machine_when_connected():
    assert connection_tab_title(connected=False, kind="wifi", address="", index=2) == "Connection 2"
    assert (
        connection_tab_title(connected=True, kind="wifi", address="192.168.1.20:2222", index=1) == "192.168.1.20:2222"
    )
    assert (
        connection_tab_title(connected=False, kind="wifi", address="192.168.1.31:2223", index=2) == "192.168.1.31:2223"
    )
    assert (
        connection_tab_title(connected=True, kind="usb", address="/dev/cu.usbserial-1", index=1) == "USB cu.usbserial-1"
    )
    assert connection_tab_title(connected=True, kind="usb", address="", index=1) == "USB"


def test_session_is_connected_for_a_live_link_or_an_attempt():
    idle = SimpleNamespace(controller=SimpleNamespace(stream=None, _connecting=False), _usb_connect_in_progress=False)
    assert session_is_connected(idle) is False
    live = SimpleNamespace(
        controller=SimpleNamespace(stream=object(), _connecting=False), _usb_connect_in_progress=False
    )
    assert session_is_connected(live) is True
    opening = SimpleNamespace(controller=SimpleNamespace(stream=None, _connecting=True), _usb_connect_in_progress=False)
    assert session_is_connected(opening) is True


def test_failed_wifi_connect_restores_the_status_readout():
    """A refused connection must not leave the tab stuck on the "Connecting" overlay.

    The overlay lives outside the state machine, so a failed attempt (which never
    changes CNC.vars["state"]) has to clear it explicitly or it lingers forever.
    """
    session = MachineSession.__new__(MachineSession)
    session._cnc_vars = {"state": NOT_CONNECTED}
    readout = SimpleNamespace(main_text="Connecting", color=[1.0, 1.0, 1.0, 1.0])
    session.status_data_view = readout
    session._wifi_connect_in_progress = True
    session.progress_popup = SimpleNamespace(_is_open=False, dismiss=lambda: None)
    session.controller = SimpleNamespace(connection_address="")
    session.show_message_popup = lambda *_args, **_kwargs: None
    session.updateStatus = lambda *_args, **_kwargs: None
    session.status_drop_down = SimpleNamespace(select=lambda _value: None)

    session._finish_wifi_open(False, "Connection refused", "192.168.1.31:2223")

    assert session._wifi_connect_in_progress is False
    assert session.controller.connection_address == "192.168.1.31:2223"
    assert readout.main_text == NOT_CONNECTED
    assert readout.color == machine_state_color(NOT_CONNECTED)
    assert session._cnc_vars["color"] == machine_state_color(NOT_CONNECTED)


def test_cnc_vars_are_private_to_each_connection():
    first = new_session_vars()
    second = new_session_vars()
    token = bind_cnc_vars(first)
    try:
        CNC.vars["wx"] = 1.5
        CNC.vars["state"] = "Idle"
        other = bind_cnc_vars(second)
        CNC.vars["wx"] = 9.0
        CNC.vars["state"] = "Run"
        reset_cnc_vars(other)
        assert CNC.vars["wx"] == 1.5
        assert CNC.vars["state"] == "Idle"
        assert second["wx"] == 9.0
        assert second["state"] == "Run"
    finally:
        reset_cnc_vars(token)


def test_widget_session_finds_the_connection_that_owns_the_widget():
    session = SimpleNamespace(_cnc_vars={}, controller=object())
    child = SimpleNamespace(parent=session)
    assert widget_session(child) is session
    assert widget_session(session) is session


def test_controllers_do_not_share_a_stop_event():
    first = Controller(object(), lambda *_args: None)
    second = Controller(object(), lambda *_args: None)
    first.stop.set()
    assert first.stop.is_set()
    assert not second.stop.is_set()


class _FakeSession(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._cnc_vars = {}
        self._foreground = False
        self._pending_mdi = []
        self._app_state = None
        self.machine_model = ""
        self.fw_version = ""
        self.shortcut_manager = None
        self.controller = SimpleNamespace(stream=None, _connecting=False, connection_type=1, connection_address="")
        self.updates = 0
        self.closed = False
        self._progress_epoch = 0
        self.progress_open = False
        self.progress_text = ""

    def updateStatus(self):
        self.updates += 1

    def shutdown_session(self, save_window=True):
        self.closed = True

    def stop_run(self):
        return None

    def progressStart(self, text, cancel_func, *args):
        self._progress_epoch += 1
        self.progress_text = text
        self.progress_open = True

    def _schedule_progress_finish(self, delay=0):
        epoch = self._progress_epoch

        def finish(_dt):
            if epoch == self._progress_epoch:
                self.progress_open = False

        Clock.schedule_once(finish, delay)


def test_cancelling_drops_a_queued_additional_build(monkeypatch):
    monkeypatch.setattr(connections, "ADDITIONAL_BUILD_DELAY", 0)
    built = []

    def factory(_host, _primary):
        session = _FakeSession()
        built.append(session)
        return session

    host = None
    try:
        host = ConnectionHost(factory)
        host.open_additional(lambda _session: None)
        assert host._additional_building is True

        host.cancel_additional_build()

        Clock.tick()
        Clock.tick()
        assert len(built) == 1
        assert len(host.sessions) == 1
        assert host._additional_building is False
    finally:
        bind_cnc_vars(None)
        if host is not None:
            Window.unbind(on_request_close=host.on_request_close)


def test_open_additional_builds_on_demand_and_announces_the_wait(monkeypatch):
    monkeypatch.setattr(connections, "ADDITIONAL_BUILD_DELAY", 0)
    host = None
    try:
        host = ConnectionHost(lambda _host, _primary: _FakeSession())
        first = host.sessions[0]
        started = []

        def start(session):
            started.append(session)
            session.progressStart("Connecting", None)

        host.open_additional(start)
        # Nothing is built or shown until the queued build fires.
        assert len(host.sessions) == 1
        assert host._additional_building is True
        assert first.progress_open is True
        assert first.progress_text == "Preparing a new connection..."

        Clock.tick()  # build and adopt; queues start() and the popup close
        Clock.tick()  # start runs, then the announcement closes behind it
        assert len(host.sessions) == 2
        assert started == [host.sessions[1]]
        assert host.active is host.sessions[1]
        assert first.progress_open is False
        assert host.sessions[1].progress_open is True
    finally:
        bind_cnc_vars(None)
        if host is not None:
            Window.unbind(on_request_close=host.on_request_close)


def test_duplicate_open_additional_requests_are_dropped_while_building(monkeypatch):
    monkeypatch.setattr(connections, "ADDITIONAL_BUILD_DELAY", 0)
    started = []
    host = None
    try:
        host = ConnectionHost(lambda _host, _primary: _FakeSession())
        host.open_additional(lambda session: started.append(session))
        host.open_additional(lambda session: started.append(session))
        assert host._additional_building is True

        Clock.tick()
        Clock.tick()
        assert len(host.sessions) == 2
        assert started == [host.sessions[1]]
        assert host._additional_building is False
    finally:
        bind_cnc_vars(None)
        if host is not None:
            Window.unbind(on_request_close=host.on_request_close)


def test_switching_tabs_reuses_the_open_pendant():
    host = None
    try:
        host = ConnectionHost(lambda _host, _primary: _FakeSession())
        first = host.sessions[0]
        pendant = object()
        first.pendant = pendant
        first.controller.continuous_jog_active = False
        first.controller._clear_continuous_jog_state = lambda: None

        second = _FakeSession()
        second.controller.continuous_jog_active = False
        second.controller._clear_continuous_jog_state = lambda: None
        opened = []
        second.setup_pendant = lambda: opened.append("opened")
        second.bind_pendant = lambda device: setattr(second, "pendant", device)

        host._detach_inputs(first)
        host._attach_inputs(second)

        assert opened == []
        assert first.pendant is None
        assert second.pendant is pendant
        assert host._pendant is pendant
    finally:
        bind_cnc_vars(None)
        if host is not None:
            Window.unbind(on_request_close=host.on_request_close)


def test_tab_bar_appears_for_a_second_connection_and_hides_when_it_closes():
    created = []

    def factory(host, primary):
        session = _FakeSession()
        session._foreground = primary
        created.append(session)
        return session

    host = None
    try:
        host = ConnectionHost(factory)
        Clock.tick()
        assert len(host.sessions) == 1
        assert host.tab_bar.height == 0
        assert host.tab_bar.opacity == 0

        extra = host.add_session(primary=False)
        Clock.tick()
        assert extra is host.active
        assert len(host.sessions) == 2
        assert host.tab_bar.height > 0
        assert host.tab_bar.opacity == 1
        assert len(host.tab_bar.children) == 2
        assert all(len(tab.children) == 2 for tab in host.tab_bar.children)

        host.close_session(extra)
        Clock.tick()
        assert extra.closed is True
        assert host.sessions == [created[0]]
        assert host.active is created[0]
        assert host.tab_bar.height == 0
    finally:
        bind_cnc_vars(None)
        if host is not None:
            Window.unbind(on_request_close=host.on_request_close)


def test_update_status_restores_the_callers_cnc_vars():
    session = MachineSession.__new__(MachineSession)
    session._cnc_vars = {"wx": 4.0}
    visible = {"wx": 1.0}
    seen = {}

    def body(*_args):
        seen["during"] = CNC.vars["wx"]

    session._update_status_body = body
    token = bind_cnc_vars(visible)
    try:
        session.updateStatus()
        assert seen["during"] == 4.0
        assert CNC.vars["wx"] == 1.0
    finally:
        reset_cnc_vars(token)


def test_graph_sample_reads_this_connection_and_restores_the_caller():
    session = MachineSession.__new__(MachineSession)
    session._cnc_vars = {"curspindle": 12}
    session._graph_samples = {}
    session.graph_pane_open = False
    other = {"curspindle": 99}
    token = bind_cnc_vars(other)
    try:
        assert session._cnc_float("curspindle") == 12.0
        session._update_graph_chart(0)
        assert CNC.vars["curspindle"] == 99
    finally:
        reset_cnc_vars(token)


def test_sessions_do_not_share_override_or_discovery_state():
    first = MachineSession.__new__(MachineSession)
    second = MachineSession.__new__(MachineSession)
    first._isolate_shared_state()
    second._isolate_shared_state()

    first.control_list["feedrate_scale"][1] = 40
    first.recent_remote_dir_list.append("/sd/one")
    first.setting_change_list["laser"] = "1"

    assert second.control_list["feedrate_scale"][1] == 100
    assert second.recent_remote_dir_list == []
    assert second.setting_change_list == {}
    assert first.machine_detector is not second.machine_detector
    assert type(first).control_list["feedrate_scale"][1] == 100


def test_light_property_updates_each_connection_when_the_values_match():
    class _LightHost(Widget):
        light_state = LightProperty(False)

    first = _LightHost()
    second = _LightHost()
    first._cnc_vars = {"sw_light": 1}
    second._cnc_vars = {"sw_light": 1}
    prop = _LightHost.light_state

    prop.update_from_state(first)
    prop.update_from_state(second)
    assert first.light_state is True
    assert second.light_state is True

    first._cnc_vars["sw_light"] = 0
    second._cnc_vars["sw_light"] = 0
    prop.update_from_state(first)
    prop.update_from_state(second)
    assert first.light_state is False
    assert second.light_state is False


def test_motion_commands_use_this_controllers_coordinates():
    controller = Controller(object(), lambda *_args: None)
    controller._cnc_vars = {"wcox": 1.0, "wcoy": 2.0, "clearance_z": -3.0, "abort_requested": False}
    other = {"wcox": 9.0, "wcoy": 8.0, "clearance_z": -1.0, "abort_requested": False}
    sent = []
    controller.sendGCode = sent.append
    controller.executeCommand = sent.append
    token = bind_cnc_vars(other)
    try:
        controller.gotoWCSHome()
        controller.liftToClearance()
        controller.abortCommand()
    finally:
        reset_cnc_vars(token)

    assert "G53 G0 X1 Y2" in sent
    assert any(line.startswith("G90 G53 G0 Z-3") for line in sent)
    assert controller._cnc_vars["abort_requested"] is True
    assert other["abort_requested"] is False


def test_pendant_display_uses_the_controllers_vars():
    vars_dict = {"wx": 3.0}

    def noop(*_args):
        return None

    pendant = Pendant(
        SimpleNamespace(_cnc_vars=vars_dict),
        SimpleNamespace(vars={"wx": 9.0}),
        None,
        None,
        noop,
        noop,
        noop,
        noop,
        noop,
        noop,
    )
    assert pendant._cnc.vars is vars_dict
