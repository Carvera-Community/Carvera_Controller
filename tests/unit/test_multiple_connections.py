"""Multiple machine connections stay isolated and only show a tab bar past the first."""

import json
from pathlib import Path
from types import SimpleNamespace

from kivy.clock import Clock
from kivy.config import Config
from kivy.core.window import Window
from kivy.uix.widget import Widget

from carveracontroller.CNC import CNC
from carveracontroller.cnc_session import bind_cnc_vars, new_session_vars, reset_cnc_vars
from carveracontroller.connections import (
    ConnectionHost,
    allow_multiple_connections,
    connection_tab_title,
    session_is_connected,
    should_open_additional_session,
    tab_bar_visible,
    widget_session,
)
from carveracontroller.Controller import Controller
from carveracontroller.main import settings_bool_keys

_ROOT_CONFIG = Path(__file__).resolve().parents[2] / "carveracontroller" / "controller_config.json"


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

    def updateStatus(self):
        self.updates += 1

    def shutdown_session(self, save_window=True):
        self.closed = True

    def stop_run(self):
        return None


def test_closing_stops_a_prebuilt_connection_that_has_no_tab():
    host = None
    try:
        host = ConnectionHost(lambda _host, _primary: _FakeSession())
        spare = _FakeSession()
        spare.stopped = False

        def stop_run():
            spare.stopped = True

        spare.stop_run = stop_run
        spare.shutdown_session = lambda save_window=False: spare.stop_run()
        host._spare = spare

        host.stop_spare()

        assert spare.stopped is True
        assert host._spare is None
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
