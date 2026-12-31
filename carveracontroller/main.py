import struct

import quicklz

# import os
# os.environ["KIVY_METRICS_DENSITY"] = '1'

MACHINE_CONFIG_FILES = {
    "C1": "config_c1.json",
    "CA1": "config_ca1.json",
    "Z1": "config_z1.json",
}

MAX_CONFIG_DOWNLOAD_ATTEMPTS = 3


# Pick the UI density for this platform. Must run before Kivy is imported;
# the UI density override in Settings still wins.
from .dpi_detection import apply_density, is_android, is_ios

apply_density()

import csv
import datetime
import logging
import sys
import threading
import time

# os.environ['KIVY_GL_DEBUG'] = '1'
from kivy.core.clipboard import Clipboard
from kivy.utils import platform as kivy_platform

from . import translation
from .config_store import config_remove_one, config_write_many, config_write_one
from .translation import tr

logger = logging.getLogger(__name__)

import json
import os
import platform
import re
import subprocess
import tempfile
from collections import deque

import kivy.lang.builder as _kivy_builder
import kivy.uix.widget as _kivy_widget
from kivy.app import App
from kivy.clock import Clock, mainthread
from kivy.config import Config
from kivy.core.text import Label as CoreLabel
from kivy.factory import Factory
from kivy.graphics import (
    Color,
    Ellipse,
    InstructionGroup,
    Line,
    PopMatrix,
    PushMatrix,
    Rectangle,
    Rotate,
    StencilPop,
    StencilPush,
    StencilUnUse,
    StencilUse,
    Translate,
)
from kivy.metrics import Metrics, dp, sp
from kivy.properties import (
    BooleanProperty,
    DictProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    StringProperty,
)
from kivy.uix.behaviors import ButtonBehavior, FocusBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.dropdown import DropDown
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.popup import Popup
from kivy.uix.recycleboxlayout import RecycleBoxLayout
from kivy.uix.recycleview import RecycleView
from kivy.uix.recycleview.layout import LayoutSelectionBehavior
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.relativelayout import RelativeLayout
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.settings import SettingItem, SettingsPanel, SettingsWithSidebar
from kivy.uix.slider import Slider
from kivy.uix.stencilview import StencilView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import carveracontroller.ui.JogAxisButton  # noqa: F401  (registers jog axis buttons)
import carveracontroller.ui.JogStepSpinner  # noqa: F401  (registers the jog step spinner)
import carveracontroller.ui.SquareGrid  # noqa: F401  (registers the jog pad layout)
from carveracontroller.ui.fonts import register_arialuni
from carveracontroller.ui.theme import SettingTheme, Theme
from carveracontroller.ui.themes import DEFAULT_THEME, set_user_themes_dir, theme_names
from carveracontroller.ui.themes.editor import SettingThemeEditor


def _safe_widget_destructor(uid, _ref):
    # Kivy 2.3.1 does `del _widget_destructors[uid]` in a weakref callback.
    # Python 3.12+ GC can invoke that after the uid is already gone, which
    # prints KeyError on quit. USB/libusb teardown makes that extra collection
    # more likely than serial or WiFi.
    # https://github.com/kivy/kivy/issues/5005
    _kivy_widget._widget_destructors.pop(uid, None)
    _kivy_builder.Builder.unbind_widget(uid)


_kivy_widget._widget_destructor = _safe_widget_destructor

from carveracontroller.addons.beds.catalog import is_known_machine
from carveracontroller.addons.beds.store import (
    get_bed,
    load_store,
    resolve_mesh_path,
    selected_id,
)
from carveracontroller.addons.beds.ui.BedSettingsPopup import BedSettingsPopup
from carveracontroller.addons.cam import CamMetadata, extract_cam_metadata
from carveracontroller.addons.config_history import (
    CONFIG_HISTORY_LIMIT_KEY,
    REMOTE_CONFIG_PATH,
    ConfigHistory,
    normalize_history_limit,
)
from carveracontroller.addons.facing.FacingWizardPopup import FacingWizardPopup
from carveracontroller.addons.keyboard_shortcuts import SettingKeyboardShortcuts, ShortcutManager
from carveracontroller.addons.pendant import (
    SUPPORTED_PENDANTS,
    OverrideController,
    SettingGamepadBindings,
    SettingPendantSelector,
)
from carveracontroller.addons.probing.ProbingPopup import ProbingPopup
from carveracontroller.addons.stock.stock_defaults import (
    bounds_from_settings,
    carver_mode_from_settings,
    carver_resolution_from_settings,
    checkpoint_level_from_settings,
    default_settings,
    material_from_settings,
    mesh_while_playing_from_settings,
    shape_from_settings,
    should_auto_simulate_cut,
)
from carveracontroller.addons.stock.stock_estimate import auto_stock_for_loaded_file, header_stock_usable
from carveracontroller.addons.stock.ui.StockSettingsPopup import StockSettingsPopup
from carveracontroller.documentation import resolve_documentation_url
from carveracontroller.pcb_map_popup import PcbMapPopup
from carveracontroller.pcb_review import PcbRepairPopup, PcbRun
from carveracontroller.serial_listeners import (
    dispatch_serial_line,
    register_serial_listener,
    unregister_serial_listener,
)
from carveracontroller.timelapse import format_timelapse_status, timelapse_is_recording
from carveracontroller.ui.config_run import CoordPopup
from carveracontroller.ui.config_run.CoordPopup import load_zprobe_settings, save_zprobe_settings
from carveracontroller.ui.file_browser import FileBrowserPopup
from carveracontroller.ui.file_browser.FileBrowserEditorPopup import FileBrowserEditorPopup
from carveracontroller.ui.file_browser.sources import (
    LOCATION_DEVICE,
    editor_display_name,
    is_editable_gcode_name,
    is_job_file,
    is_local_preview,
    is_machine_video_path,
    is_plain_gcode_name,
    listing_has_directory,
    local_child_path,
    local_sibling_path,
    machine_child_entry_path,
    machine_listing_callback_matches,
    machine_location_places,
    machine_ls_is_superseded,
    machine_path_key,
    mkdir_local,
    remove_local_path,
    rename_local_path,
    same_local_path,
)
from carveracontroller.ui.file_browser.thumbnail import (
    clamp_thumbnail_cache_size,
    is_gcode_path,
    machine_cache_key,
    thumbnail_cache_for_app,
    thumbnails_enabled,
)
from carveracontroller.ui.file_sim_info.FileSimInfoPopup import FileSimInfoPopup
from carveracontroller.ui.LocalFilePicker import open_local_file_picker
from carveracontroller.ui.tutorial.session import demo_is_active, tutorial_blocks_motion
from carveracontroller.ui.tutorial.tour import Tutorial, apply_demo_readout
from carveracontroller.ui.updates import UpgradePopup
from carveracontroller.updater import (
    EspOtaCancelled,
    EspOtaError,
    check_updates,
    fetch_firmware_bin,
    firmware_install_plan,
    firmware_one_click_supported,
    snapshot_with_prereleases,
    upload_esp_ota,
)
from carveracontroller.updater.backup import matching_backup_paths
from carveracontroller.updater.config import CACHE_SUBDIR, CONFIG_INCLUDE_PRERELEASES
from carveracontroller.updater.download import DownloadCancelled, DownloadError
from carveracontroller.updater.platform import detect_platform


# Custom Property to monitor CNC.vars["sw_light"] changes
class LightProperty(BooleanProperty):
    """Custom property that monitors one connection's ``sw_light`` and converts it to a boolean."""

    def __init__(self, defaultvalue=False, **kwargs):
        super().__init__(defaultvalue=defaultvalue, **kwargs)
        # One cache for every session that shares this property object.
        self._light_by_obj = {}
        # Don't call update_from_state in __init__ since we don't have an obj yet

    def update_from_state(self, obj):
        """Update the property value from this connection's ``sw_light``."""
        try:
            vars_dict = getattr(obj, "_cnc_vars", None)
            if isinstance(vars_dict, dict):
                current_value = vars_dict.get("sw_light", 0)
            else:
                current_value = CNC.vars.get("sw_light", 0)
            if current_value == self._light_by_obj.get(id(obj)):
                return
            self._light_by_obj[id(obj)] = current_value
            # Convert to boolean: 1 = True (down), 0 = False (normal)
            BooleanProperty.set(self, obj, current_value == 1)

        except Exception:
            # If CNC.vars is not available yet, default to False
            BooleanProperty.set(self, obj, False)


import webbrowser
from functools import partial

from kivy.core.window import Window
from kivy.resources import resource_add_path

from .WIFIStream import MachineDetector, split_host_port

if sys.platform == "ios":
    from pyobjus import autoclass
    from pyobjus.dylib_manager import load_framework

    try:
        load_framework("/System/Library/Frameworks/UIKit.framework")

        NSURL = autoclass("NSURL")
        UIApplication = autoclass("UIApplication")

        def ios_webbrowser_open(url, new=None):
            nsurl = NSURL.URLWithString_(url)
            app = UIApplication.sharedApplication()

            options = {}
            app.openURL_options_completionHandler_(nsurl, options, None)

        webbrowser.open = ios_webbrowser_open
    except:
        # Doesn't work for iOS simulator
        pass

# import os
import shutil
import string
from pathlib import Path

from kivy.config import ConfigParser
from kivy.lang import Builder

from carveracontroller.ui.theme import get_theme, machine_state_color, watch_theme
from carveracontroller.ui.themes import gcode_syntax_colors

from . import Utils, custom_widgets
from .__version__ import __version__
from .addons.camera.CameraView import ADJUST_DEFAULT
from .addons.camera.Z1Camera import (
    DEFAULT_RESOLUTION,
    RESOLUTION_BY_SIZE,
    RESOLUTION_VALUES,
    Z1Camera,
    has_camera,
    set_resolution,
)
from .addons.intellisense.engine import correct_command_case, highlight_mdi_line
from .addons.intellisense.ui import (
    IntellisenseExplainRowMixin,
    handle_mdi_intellisense_key,
    hide_gcode_explain,
    hide_mdi_intellisense,
    update_mdi_intellisense,
)
from .addons.probing.ProbingControls import ProbeButton
from .addons.tool_visualization import (
    format_tool_tooltip,
)
from .addons.tooltips.Tooltips import Tooltip, ToolTipButton, ToolTipDropDown
from .CNC import (
    CNC,
    LASER_TOOL_NUMBER,
    OCODE_PATTERN,
    PROBE_3D_TOOL_NUMBER,
    ZPROBE_TOOL_NUMBER,
    detect_document_unit,
    escape_gcode_markup,
    highlight_gcode_line,
    is_probe_tools_range,
    unit_scale_to_mm,
)
from .cnc_session import bind_cnc_vars, new_session_vars, reset_cnc_vars, use_session_vars
from .connections import (
    ConnectionHost,
    allow_multiple_connections,
    session_is_connected,
    session_machine_model,
    should_open_additional_session,
    visible_machine,
    widget_session,
)
from .Controller import (
    CONN_USB,
    CONN_WIFI,
    CONNECTED,
    LOAD_CONN_WIFI,
    LOAD_DIR,
    LOAD_MKDIR,
    LOAD_MV,
    LOAD_RM,
    LOAD_WIFI,
    NOT_CONNECTED,
    SEND_FILE,
    Controller,
)
from .GcodeViewer import (
    COLOR_SCHEME_BY_SPEED,
    COLOR_SCHEME_BY_TOOL,
    COLOR_SCHEME_BY_TYPE,
    COLOR_SCHEME_BY_Z,
    SIM_VIEW_SIMULATION,
    VISIBILITY_ALL_BUCKET_BITS,
    VISIBILITY_MAX_TOOLS,
    GCodeViewer,
)
from .ui import widget_helpers
from .ui.PlayProgressBar import (
    next_tool_change_after_line,
    play_percent_from_line,
    seconds_from_start,
    seconds_until_target,
    tool_change_markers_to_percents,
)
from .ui.popups.adv_calibrate import AdvCalibratePopup
from .ui.popups.set_position import (
    ChangeToolPopup,
    MoveAPopup,
    SetAPopup,
    SetToolPopup,
    SetXPopup,
    SetYPopup,
    SetZPopup,
)
from .ui.popups.tool_comp import ToolCompPopup, cutter_comp_mode_label

HALT_REASON_ESTOP = 13

os.environ.setdefault("MPLBACKEND", "Agg")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from kivy_matplotlib_widget.uix.hover_widget import add_hover

from .ui.graph_controls import (  # noqa: F401  – GraphControls registers with Kivy Factory
    GRAPH_DEFAULT_GRANULARITY,
    GRAPH_DEFAULT_TIME_RANGE,
    GRAPH_GRANULARITIES,
    GRAPH_METRIC_DEFAULT_LINE1,
    GRAPH_METRIC_DEFAULT_LINE2,
    GRAPH_METRIC_NONE,
    GRAPH_METRICS_BY_KEY,
    GRAPH_TIME_RANGES,
    GraphControls,
    graph_metric_key_from_label,
    graph_metric_label,
    graph_metric_ylim,
    graph_number_from_label,
)
from .ui.graph_series import format_graph_value, mrr_graph_sample, rpm_deviation_percent
from .ui.graph_widget_twinx import StaticMatplotFigureTwinx  # noqa: F401  – registers widget with Kivy Factory

matplotlib.rcParams["path.simplify"] = True
matplotlib.rcParams["path.simplify_threshold"] = 1.0
matplotlib.rcParams["agg.path.chunksize"] = 1000


def load_halt_translations(tr: translation.Lang):
    """Loads the appropriate language translation"""
    HALT_REASON = {
        # Just need to unlock the mahchine
        1: tr._("Halt Manually"),
        2: tr._("Home Fail"),
        3: tr._("Probe Fail"),
        4: tr._("Calibrate Fail"),
        5: tr._("ATC Home Fail"),
        6: tr._("ATC Invalid Tool Number"),
        7: tr._("ATC Drop Tool Fail"),
        8: tr._("ATC Position Occupied"),
        9: tr._("Spindle Temp Error"),
        10: tr._("Soft Limit Triggered"),
        11: tr._("Cover opened when playing"),
        12: tr._("Wireless probe dead or not set"),
        13: tr._("Emergency stop button pressed"),
        14: tr._("Electronics Temp Error"),
        16: tr._("3D probe crash detected"),
        # Need to reset the machine
        21: tr._("Hard Limit Triggered, reset needed"),
        22: tr._("X Axis Motor Error, reset needed"),
        23: tr._("Y Axis Motor Error, reset needed"),
        24: tr._("Z Axis Motor Error, reset needed"),
        25: tr._("Spindle Stall, reset needed"),
        26: tr._("SD card read fail, reset needed"),
        # Need to power off/on the machine
        41: tr._("Spindle Alarm, power off/on needed"),
    }
    return HALT_REASON


def app_base_path():
    """
    The base path should be used for reference for any bundled assets.
    This should be done via __file__ since this will work in situations
    where the application is both frozen in pyinstaller, and when run normally
    """
    return os.path.abspath(os.path.dirname(__file__))


def register_fonts():
    """Register the bundled font so labels can use it."""
    register_arialuni()


def register_images(base_path):
    """
    To support both frozen and normal execution of the application image locations
    should be registered
    """
    icons_path = os.path.join(base_path)
    resource_add_path(icons_path)


class MDITextInput(TextInput):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.past_mdi_commands = []
        self.active_past_mdi_index = 0
        self.bind(focus=self.on_focus)
        self.bind(text=self._on_mdi_text)

    def on_focus(self, instance, have_focus):
        if have_focus:
            Clock.schedule_once(lambda _dt: update_mdi_intellisense(self), 0)
        else:
            hide_mdi_intellisense()

    def _on_mdi_text(self, _instance, _value):
        if self.focus:
            update_mdi_intellisense(self)

    def keyboard_on_key_down(self, window, keycode, text, modifiers):
        key = keycode[0] if isinstance(keycode, (tuple, list)) else keycode
        app = App.get_running_app()
        manager = getattr(getattr(app, "root", None), "shortcut_manager", None)
        if manager is not None and manager.handle_mdi_keydown(self, key, modifiers, text):
            return True
        if handle_mdi_intellisense_key(self, key, modifiers):
            return True
        if self._handle_navigation_key(key, modifiers):
            return True
        return super().keyboard_on_key_down(window, keycode, text, modifiers)

    def _handle_navigation_key(self, key, modifiers):
        UP_ARROW_KEY = 273
        DOWN_ARROW_KEY = 274
        if self.focus and key == UP_ARROW_KEY:
            cursor_is_at_top_left = self.cursor_index() == 0
            can_move_backward_in_history = len(self.past_mdi_commands) > 0 and self.active_past_mdi_index > 0
            if cursor_is_at_top_left and can_move_backward_in_history:
                self.active_past_mdi_index = max(0, self.active_past_mdi_index - 1)
                self.text = self.past_mdi_commands[self.active_past_mdi_index]
                self.cursor = (0, 0)
                return True
            col, row = self.cursor
            if row == 0:
                self.cursor = (0, 0)
                return True
            # Let the TextInput handle moving up a line
            return False

        if self.focus and key == DOWN_ARROW_KEY:
            cursor_is_at_bottom_right = self.cursor_index() == len(self.text)
            can_move_forward_in_history = (
                len(self.past_mdi_commands) > 0 and self.active_past_mdi_index < len(self.past_mdi_commands) - 1
            )
            if cursor_is_at_bottom_right and can_move_forward_in_history:
                self.active_past_mdi_index = min(len(self.past_mdi_commands) - 1, self.active_past_mdi_index + 1)
                self.text = self.past_mdi_commands[self.active_past_mdi_index]
                return True
            col, row = self.cursor
            lines_in_command = self.text.count("\n")
            if row == lines_in_command:
                self.cursor = (len(self.text), row)
                return True
            # Let the TextInput handle moving down a line
            return False

        return False

    def record_sent_command(self, command):
        command = (command or "").strip()
        if not command:
            return
        self.past_mdi_commands.append(command)
        self.active_past_mdi_index = len(self.past_mdi_commands)

    def send_mdi_command(self):
        cmd_to_send = self.text.strip()
        if not cmd_to_send:
            return
        hide_mdi_intellisense()
        widget_session(self).send_cmd()


class GcodePlaySlider(Slider):
    """Preview timeline scrubber with a thin green cut-simulation progress strip
    and blue checkpoint markers."""

    sim_progress = NumericProperty(0.0)  # 0–100, path-distance percent carved by the voxel sim
    sim_checkpoints = ListProperty([])  # path-distance percents (0–100) of stored checkpoints
    _SIM_BAR_HEIGHT = dp(3)
    _SIM_MARKER_WIDTH = dp(2)
    _SIM_MARKER_HEIGHT = dp(7)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._pending_line_update = None  # Track pending scheduled line update
        with self.canvas.after:
            theme = get_theme()
            self._sim_color = Color(*theme.viewer_sim_bar)
            self._sim_rect = Rectangle(pos=(0, 0), size=(0, 0))
            self._sim_marker_group = InstructionGroup()
        self._sim_marker_rgba = list(theme.viewer_sim_marker)
        self._stop_theme_watch = watch_theme(self._apply_sim_theme)
        self.bind(
            pos=self._update_sim_bar,
            size=self._update_sim_bar,
            padding=self._update_sim_bar,
            min=self._update_sim_bar,
            max=self._update_sim_bar,
            sim_progress=self._update_sim_bar,
            sim_checkpoints=self._update_sim_bar,
        )

    def _apply_sim_theme(self, theme) -> None:
        self._sim_color.rgba = list(theme.viewer_sim_bar)
        self._sim_marker_rgba = list(theme.viewer_sim_marker)
        self._update_sim_bar()

    def _update_sim_bar(self, *_args):
        if not hasattr(self, "_sim_rect"):
            return
        progress = float(self.sim_progress or 0.0)
        pad = float(self.padding)
        track_w = max(0.0, self.width - 2.0 * pad) if self.width > 0 else 0.0
        bar_h = float(self._SIM_BAR_HEIGHT)
        bar_y = self.y + dp(1)

        if progress <= 0 or track_w <= 0 or self.height <= 0:
            self._sim_rect.size = (0, 0)
        else:
            fill_w = track_w * min(100.0, progress) / 100.0
            self._sim_rect.pos = (self.x + pad, bar_y)
            self._sim_rect.size = (fill_w, bar_h)

        # Checkpoint ticks on the sim strip (full track so future restore points stay visible).
        group = getattr(self, "_sim_marker_group", None)
        if group is None:
            return
        group.clear()
        if track_w <= 0 or self.height <= 0:
            return
        marker_w = float(self._SIM_MARKER_WIDTH)
        marker_h = float(self._SIM_MARKER_HEIGHT)
        marker_y = bar_y + (bar_h - marker_h) / 2.0
        for pct in self.sim_checkpoints or []:
            try:
                p = float(pct)
            except (TypeError, ValueError):
                continue
            if p < 0.0 or p > 100.0:
                continue
            x = self.x + pad + track_w * (p / 100.0) - marker_w / 2.0
            group.add(Color(*self._sim_marker_rgba))
            group.add(Rectangle(pos=(x, marker_y), size=(marker_w, marker_h)))

    def on_touch_down(self, touch):
        if self.disabled:
            return None
        released = super().on_touch_down(touch)
        if released and self.collide_point(*touch.pos):
            app = App.get_running_app()
            widget_session(self).gcode_viewer.set_pos_by_distance(
                self.value * widget_session(self).gcode_viewer_distance / 1000
            )

            self._update_line_highlighting()  # Add line highlighting when slider is moved
            return True
        return released

    def on_touch_move(self, touch):
        if self.disabled:
            return None
        released = super().on_touch_move(touch)
        if self.collide_point(*touch.pos):
            app = App.get_running_app()
            widget_session(self).gcode_viewer.set_pos_by_distance(
                self.value * widget_session(self).gcode_viewer_distance / 1000
            )

            self._update_line_highlighting()  # Add line highlighting when slider is moved
            return True
        return released

    def _update_line_highlighting(self):
        """Update line highlighting in the file viewer based on current slider position"""
        # Cancel any pending update
        if self._pending_line_update is not None:
            Clock.unschedule(self._pending_line_update)
            self._pending_line_update = None

        # Schedule update for next frame
        self._pending_line_update = Clock.schedule_once(self._do_update_line_highlighting, 0)

    def _do_update_line_highlighting(self, dt):
        """Actually perform the line highlighting update on the next frame"""
        self._pending_line_update = None
        app = App.get_running_app()
        if hasattr(widget_session(self), "gcode_viewer") and widget_session(self).gcode_viewer:
            # Get current position and line number from gcode viewer
            current_pos = widget_session(self).gcode_viewer.get_cur_pos_index()
            if current_pos and len(current_pos) > 1:
                line_number = current_pos[1]
                if line_number > 0 and hasattr(widget_session(self), "gcode_rv"):
                    widget_session(self).gcode_rv.set_selected_line(line_number)

    def on_value(self, instance, value):
        """Called when the slider value changes (both programmatically and manually)"""
        # Disable this callback to prevent conflicts with programmatic updates
        # Line highlighting will only be updated through touch methods
        pass


class FloatBox(FloatLayout):
    touch_interval = 0
    color_scheme_panel = ObjectProperty(None)
    camera_controls = ObjectProperty(None)
    camera_view = ObjectProperty(None)
    tool_bar = ObjectProperty(None)
    bottom_dock = ObjectProperty(None)
    camera_toggle_btn = ObjectProperty(None)
    graph_toggle_btn = ObjectProperty(None)
    collapsed_peer_strip = ObjectProperty(None)

    def _viewer_chrome_hit(self, touch):
        if self.gcode_ctl_bar.collide_point(*touch.pos):
            return True
        if self.tool_bar is not None and self.tool_bar.collide_point(*touch.pos):
            return True
        if self.camera_toggle_btn is not None and self.camera_toggle_btn.collide_point(*touch.pos):
            return True
        if self.graph_toggle_btn is not None and self.graph_toggle_btn.collide_point(*touch.pos):
            return True
        if (
            self.collapsed_peer_strip is not None
            and self.collapsed_peer_strip.height
            and self.collapsed_peer_strip.collide_point(*touch.pos)
        ):
            return True
        if self.bottom_dock is not None and self.bottom_dock.collide_point(*touch.pos):
            return True
        if self.camera_view is not None and self.camera_view.collide_point(*touch.pos):
            return True
        return any(
            panel is not None and panel.collide_point(*touch.pos)
            for panel in (self.color_scheme_panel, self.camera_controls)
        )

    def on_touch_down(self, touch):
        if super().on_touch_down(touch):
            return True

        if self.collide_point(*touch.pos) and not self._viewer_chrome_hit(touch):
            if ("button" in touch.profile and touch.button == "left") or not "button" in touch.profile:
                self.touch_interval = time.time()

    def on_touch_up(self, touch):
        if super().on_touch_up(touch):
            return True

        app = App.get_running_app()
        if self.collide_point(*touch.pos) and not self._viewer_chrome_hit(touch):
            if ("button" in touch.profile and touch.button == "left") or not "button" in touch.profile:
                if time.time() - self.touch_interval < MAX_TOUCH_INTERVAL:
                    app.session.show_gcode_ctl_bar = not app.session.show_gcode_ctl_bar


class BoxStencil(BoxLayout, StencilView):
    pass


class ConfirmPopup(ModalView):
    showing = False
    content_scroll = ObjectProperty(None)
    lb_title = ObjectProperty(None)
    lb_content = ObjectProperty(None)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Capture KV (or constructor) defaults so expanded workflows can restore them.
        self._default_size_hint = tuple(self.size_hint)
        self._default_pos_hint = dict(self.pos_hint)
        self._default_title_size_hint_y = self.lb_title.size_hint_y
        self._default_content_halign = self.lb_content.halign

    def dismiss(self, *largs, **kwargs):
        # Instant dismiss so layout defaults restore before the next open.
        kwargs.setdefault("animation", False)
        return super().dismiss(*largs, **kwargs)

    def reset_layout_defaults(self):
        self.size_hint = self._default_size_hint
        self.pos_hint = dict(self._default_pos_hint)
        self.lb_title.size_hint_y = self._default_title_size_hint_y
        self.lb_content.halign = self._default_content_halign
        if self.content_scroll is not None:
            self.content_scroll.scroll_y = 1

    def on_open(self):
        self.showing = True
        if self.content_scroll is not None:
            self.content_scroll.scroll_y = 1

    def on_dismiss(self):
        self.showing = False
        self.reset_layout_defaults()


class UnlockPopup(ModalView):
    showing = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def on_open(self):
        self.showing = True

    def on_dismiss(self):
        self.showing = False


class SelectAndCalibrateProbePopup(ModalView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class MessagePopup(ModalView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class ReconnectionPopup(ModalView):
    auto_reconnect_mode = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.countdown = 0
        self.max_attempts = 0
        self.current_attempt = 0
        self.wait_time = 10
        self.cancel_callback = None
        self.reconnect_callback = None
        # Button press. Auto-retry uses reconnect_callback and stays quiet.
        self.manual_reconnect_callback = None
        # Returns True while a connect attempt is still opening.
        self.in_progress = None

    def start_countdown(
        self, max_attempts, wait_time, reconnect_callback, cancel_callback, in_progress=None, manual_callback=None
    ):
        """Start auto-reconnect countdown mode.

        ``reconnect_callback`` is the quiet auto-retry. ``manual_callback`` is
        the Reconnect now button and reports why a try failed.
        """
        self.auto_reconnect_mode = True
        self.max_attempts = max_attempts
        self.current_attempt = 0
        self.wait_time = wait_time
        self.reconnect_callback = reconnect_callback
        self.manual_reconnect_callback = manual_callback or reconnect_callback
        self.cancel_callback = cancel_callback
        self.in_progress = in_progress
        self.countdown = wait_time
        self.update_display()

    def show_manual_reconnect(self, reconnect_callback):
        """Show manual reconnect mode (no countdown)"""
        self.auto_reconnect_mode = False
        self.reconnect_callback = reconnect_callback
        self.manual_reconnect_callback = reconnect_callback
        self.in_progress = None
        self.update_display()

    def update_display(self):
        if hasattr(self, "lb_content"):
            if self.auto_reconnect_mode:
                remaining_attempts = self.max_attempts - self.current_attempt
                self.lb_content.text = tr._(
                    f"Connection lost. Attempting to reconnect...\n\nAttempt {self.current_attempt + 1} of {self.max_attempts}\nReconnecting in {self.countdown} seconds"
                )
            else:
                self.lb_content.text = tr._("Connection to machine lost.")

    def countdown_tick(self, dt=None):
        if not self.auto_reconnect_mode:
            return

        if self.countdown > 0:
            self.countdown -= 1
            self.update_display()
            return

        if self.in_progress is not None and self.in_progress():
            # USB open runs on a worker. Counting this tick would burn an
            # attempt that returned immediately, and the last tick would
            # declare failure while that open is still in flight.
            self.countdown = self.wait_time
            self.update_display()
            return

        self.countdown = self.wait_time
        self.current_attempt += 1
        if self.current_attempt <= self.max_attempts:
            if self.reconnect_callback:
                self.reconnect_callback()
            # Only call cancel_callback after the last attempt has been made
            if self.current_attempt >= self.max_attempts:
                self.dismiss()
                if self.cancel_callback:
                    self.cancel_callback()

    def cancel_reconnect(self):
        self.dismiss()
        if self.cancel_callback:
            self.cancel_callback()

    def reconnect(self):
        """Handle reconnect button press. Surfaces connection errors."""
        callback = self.manual_reconnect_callback or self.reconnect_callback
        if callback:
            callback()
        self.dismiss()

    def on_dismiss(self):
        """Called when popup is dismissed"""
        super().on_dismiss()
        # Stop the countdown timer
        Clock.unschedule(self.countdown_tick)


class InputPopup(ModalView):
    cache_var1 = StringProperty("")
    cache_var2 = StringProperty("")
    cache_var3 = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class ManualWifiPopup(ModalView):
    cache_var1 = StringProperty("")
    cache_var2 = StringProperty("")
    cache_var3 = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class ProgressPopup(ModalView):
    progress_text = StringProperty("")
    progress_value = NumericProperty("0")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class BatchProgressPopup(ModalView):
    """Two-bar progress for a multi-file upload or download."""

    file_text = StringProperty("")
    file_value = NumericProperty(0)
    batch_text = StringProperty("")
    batch_value = NumericProperty(0)

    def __init__(self, **kwargs):
        self.cancel = lambda *_args: None
        super().__init__(**kwargs)


def batch_percents(completed_bytes, file_size, file_percent, total_bytes):
    """Return (current file percent, batch percent) using byte sizes."""
    file_percent = min(100.0, max(0.0, float(file_percent)))
    done = completed_bytes + max(0, file_size) * file_percent / 100.0
    if total_bytes <= 0:
        return file_percent, 0.0
    batch = min(100.0, max(0.0, 100.0 * done / total_bytes))
    return file_percent, batch


def format_byte_count(num_bytes):
    n = max(0, int(num_bytes))
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def transfer_confirm_message(paths, existing, folders, kind):
    """Return (title, body) when a multi-file transfer needs confirmation.

    ``paths`` are the files that will transfer. ``existing`` and ``folders``
    are display names. ``kind`` is ``"upload"`` or ``"download"``. Returns
    None when the transfer can start immediately.
    """
    if not existing and not folders:
        return None
    paragraphs = []
    if existing:
        if len(paths) == 1:
            paragraphs.append(tr._("Confirm to overwrite file:") + " \n '%s'?" % existing[0])
        else:
            preview = "\n".join(existing[:5])
            if len(existing) > 5:
                preview += "\n..."
            if kind == "upload":
                header = tr._("Confirm to overwrite %d files that already exist on the machine?") % len(existing)
                others_text = tr._("%d other selected files will also be uploaded.")
            else:
                header = tr._("Confirm to overwrite %d files that already exist on this device?") % len(existing)
                others_text = tr._("%d other selected files will also be downloaded.")
            block = header + "\n\n" + preview
            others = len(paths) - len(existing)
            if others:
                block += "\n\n" + others_text % others
            paragraphs.append(block)
    if folders:
        preview = "\n".join(folders[:5])
        if len(folders) > 5:
            preview += "\n..."
        if kind == "upload":
            header = (
                tr._("1 selected folder will not be uploaded.")
                if len(folders) == 1
                else tr._("%d selected folders will not be uploaded.") % len(folders)
            )
            continue_text = (
                tr._("Continue uploading 1 file?")
                if len(paths) == 1
                else tr._("Continue uploading %d files?") % len(paths)
            )
        else:
            header = (
                tr._("1 selected folder will not be downloaded.")
                if len(folders) == 1
                else tr._("%d selected folders will not be downloaded.") % len(folders)
            )
            continue_text = (
                tr._("Continue downloading 1 file?")
                if len(paths) == 1
                else tr._("Continue downloading %d files?") % len(paths)
            )
        block = header + "\n\n" + preview
        if not existing:
            block += "\n\n" + continue_text
        paragraphs.append(block)
    title = tr._("File Already Exists") if existing else tr._("Folders are not transferred")
    return title, "\n\n".join(paragraphs)


class GCodeLineContextMenu(FloatLayout):
    """Context menu for GCode file viewer lines"""

    line_number = NumericProperty(0)

    def __init__(self, line_number, **kwargs):
        super().__init__(**kwargs)
        self.line_number = line_number

    def on_touch_down(self, touch):
        """Handle touch events - dismiss menu if touch is outside"""
        if not self.collide_point(*touch.pos):
            # Touch outside the menu - dismiss it
            self.dismiss()
            return False

        # Prevent right-click from opening another context menu
        if hasattr(touch, "button") and touch.button == "right":
            return True

        return super().on_touch_down(touch)

    def resume_at_line(self):
        """Enable resume at line checkbox and set the line number"""
        app = App.get_running_app()

        widget_session(self).coord_popup.cbx_startline.active = True
        widget_session(self).coord_popup.txt_startline.text = str(self.line_number)
        self.parent.remove_widget(self)

    def clear_resume_at_line(self):
        """Clear the resume at line setting"""
        app = App.get_running_app()

        widget_session(self).coord_popup.cbx_startline.active = False
        widget_session(self).coord_popup.txt_startline.text = ""
        self.parent.remove_widget(self)

    def dismiss(self):
        """Close the context menu"""
        if self.parent:
            self.parent.remove_widget(self)


class OriginPopup(ModalView):
    def __init__(self, coord_popup, **kwargs):
        self.coord_popup = coord_popup
        super().__init__(**kwargs)

    def on_open(self):
        super().on_open()
        # Use the same logic as CoordPopup.load_origin_label to set offsets
        app = App.get_running_app()
        _name, wcox, wcoy, _rotation = app.session.controller.startWCSOrigin()
        if app.session.has_4axis:
            x = round(wcox - CNC.vars["anchor1_x"] - CNC.vars["rotation_offset_x"], 4)
            y = round(wcoy - CNC.vars["anchor1_y"] - CNC.vars["rotation_offset_y"], 4)
        else:
            laser_x = CNC.vars["laser_module_offset_x"] if CNC.vars["lasermode"] else 0.0
            laser_y = CNC.vars["laser_module_offset_y"] if CNC.vars["lasermode"] else 0.0
            if self.coord_popup.config["origin"]["anchor"] == 2 and app.session.has_anchor2:
                x = round(wcox + laser_x - CNC.vars["anchor1_x"] - CNC.vars["anchor2_offset_x"], 4)
                y = round(wcoy + laser_y - CNC.vars["anchor1_y"] - CNC.vars["anchor2_offset_y"], 4)
            elif self.coord_popup.config["origin"]["anchor"] == 1:
                x = round(wcox + laser_x - CNC.vars["anchor1_x"], 4)
                y = round(wcoy + laser_y - CNC.vars["anchor1_y"], 4)
            else:
                x = 0
                y = 0
        self.txt_x_offset.text = str(x)
        widget_helpers.bind_auto_select_to_text_input(self.txt_x_offset)
        self.txt_y_offset.text = str(y)
        widget_helpers.bind_auto_select_to_text_input(self.txt_y_offset)

    def selected_anchor(self):
        app = App.get_running_app()
        if self.cbx_anchor2.active and app.session.has_anchor2:
            return 2
        if self.cbx_4axis_origin.active:
            return 3
        if self.cbx_current_position.active:
            return 4
        return 1

    def update_offsets(self):
        # Use the same logic as CoordPopup.load_origin_label to set offsets
        app = App.get_running_app()
        _name, wcox, wcoy, _rotation = app.session.controller.startWCSOrigin()
        x = 0
        y = 0
        if app.session.has_4axis:
            x = round(wcox - CNC.vars["anchor1_x"] - CNC.vars["rotation_offset_x"], 4)
            y = round(wcoy - CNC.vars["anchor1_y"] - CNC.vars["rotation_offset_y"], 4)
        else:
            laser_x = CNC.vars["laser_module_offset_x"] if CNC.vars["lasermode"] else 0.0
            laser_y = CNC.vars["laser_module_offset_y"] if CNC.vars["lasermode"] else 0.0
            if self.cbx_anchor1.active:
                x = round(wcox + laser_x - CNC.vars["anchor1_x"], 4)
                y = round(wcoy + laser_y - CNC.vars["anchor1_y"], 4)
            elif self.cbx_anchor2.active and app.session.has_anchor2:
                x = round(wcox + laser_x - CNC.vars["anchor1_x"] - CNC.vars["anchor2_offset_x"], 4)
                y = round(wcoy + laser_y - CNC.vars["anchor1_y"] - CNC.vars["anchor2_offset_y"], 4)
            elif self.cbx_current_position.active:
                x = 0
                y = 0
        self.txt_x_offset.text = str(x)
        self.txt_y_offset.text = str(y)

    def validate_inputs(self):
        """Validate inputs based on the active tab."""
        # Check which tab is active using the ID
        tabbed_panel = self.ids.tabbed_panel

        if tabbed_panel and tabbed_panel.current_tab:
            current_tab = tabbed_panel.current_tab
            if hasattr(current_tab, "text") and "XYZ Probe" in current_tab.text:
                # Validate XYZ Probe tab inputs
                probe_height_text = self.ids.txt_probe_height.text.strip()
                tool_diameter_text = self.ids.txt_tool_diameter.text.strip()

                if not probe_height_text or not tool_diameter_text:
                    return False, tr._("Please enter values for both block thickness and tool diameter.")

                try:
                    float(probe_height_text)
                    float(tool_diameter_text)
                    return True, ""
                except ValueError:
                    return False, tr._("Please enter valid numbers for block thickness and tool diameter.")

        # Default to validating X/Y offsets (Auto-Set By Offset tab)
        x_offset_text = self.ids.txt_x_offset.text.strip()
        y_offset_text = self.ids.txt_y_offset.text.strip()

        if not x_offset_text or not y_offset_text:
            return False, tr._("Please enter values for both X and Y offsets.")

        try:
            float(x_offset_text)
            float(y_offset_text)
            return True, ""
        except ValueError:
            return False, tr._("Please enter valid numbers for X and Y offsets.")

    def on_ok_pressed(self):
        """Handle OK button press with validation."""
        app = App.get_running_app()
        is_valid, error_message = self.validate_inputs()
        if is_valid:
            # Check which tab is active using the ID
            tabbed_panel = self.ids.tabbed_panel

            if tabbed_panel and tabbed_panel.current_tab:
                current_tab = tabbed_panel.current_tab

                if hasattr(current_tab, "text") and "XYZ Probe" in current_tab.text:
                    # Handle XYZ Probe tab
                    widget_session(self).controller.xyzProbe(
                        float(self.ids.txt_probe_height.text), float(self.ids.txt_tool_diameter.text)
                    )
                    self.dismiss()
                    return

            # Handle Auto-Set By Offset tab (default)
            self.coord_popup.set_config("origin", "anchor", self.selected_anchor())
            self.coord_popup.set_config("origin", "x_offset", float(self.ids.txt_x_offset.text))
            self.coord_popup.set_config("origin", "y_offset", float(self.ids.txt_y_offset.text))
            widget_session(self).set_work_origin()
            self.dismiss()
        else:
            Clock.schedule_once(partial(widget_session(self).show_message_popup, error_message, False), 0)


class ZProbePopup(ModalView):
    def __init__(self, coord_popup, **kwargs):
        self.coord_popup = coord_popup
        super().__init__(**kwargs)

    def validate_inputs(self):
        """Validate that X and Y offset inputs are not empty and are valid numbers."""
        x_offset_text = self.ids.txt_x_offset.text.strip()
        y_offset_text = self.ids.txt_y_offset.text.strip()

        if not x_offset_text or not y_offset_text:
            return False, tr._("Please enter values for both X and Y offsets.")

        try:
            float(x_offset_text)
            float(y_offset_text)
            return True, ""
        except ValueError:
            return False, tr._("Please enter valid numbers for X and Y offsets.")

    def on_ok_pressed(self):
        """Handle OK button press with validation."""
        is_valid, error_message = self.validate_inputs()
        if is_valid:
            origin = 1 if self.ids.cbx_origin1.active else 2
            x_offset = float(self.ids.txt_x_offset.text)
            y_offset = float(self.ids.txt_y_offset.text)
            if not save_zprobe_settings(origin, x_offset, y_offset):
                app = App.get_running_app()
                widget_session(self).show_message_popup(
                    tr._("Unable to save Auto Z Probe settings. Check configuration file permissions and try again."),
                    False,
                )
                return
            self.coord_popup.set_config("zprobe", "origin", origin)
            self.coord_popup.set_config("zprobe", "x_offset", x_offset)
            self.coord_popup.set_config("zprobe", "y_offset", y_offset)
            self.coord_popup.load_zprobe_label()
            self.dismiss()
        else:
            app = App.get_running_app()
            Clock.schedule_once(partial(widget_session(self).show_message_popup, error_message, False), 0)


class XYZProbePopup(ModalView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def validate_inputs(self):
        """Validate that probe height and tool diameter inputs are not empty and are valid numbers."""
        probe_height_text = self.ids.txt_probe_height.text.strip()
        tool_diameter_text = self.ids.txt_tool_diameter.text.strip()

        if not probe_height_text or not tool_diameter_text:
            return False, tr._("Please enter values for both probe height and tool diameter.")

        try:
            float(probe_height_text)
            float(tool_diameter_text)
            return True, ""
        except ValueError:
            return False, tr._("Please enter valid numbers for probe height and tool diameter.")

    def on_ok_pressed(self):
        """Handle OK button press with validation."""
        is_valid, error_message = self.validate_inputs()
        if is_valid:
            app = App.get_running_app()
            logger.debug(
                f"XYZProbePopup.on_ok_pressed: probe height={self.ids.txt_probe_height.text}, tool diameter={self.ids.txt_tool_diameter.text}"
            )
            widget_session(self).controller.xyzProbe(
                float(self.ids.txt_probe_height.text), float(self.ids.txt_tool_diameter.text)
            )
            self.dismiss()
        else:
            app = App.get_running_app()
            Clock.schedule_once(partial(widget_session(self).show_message_popup, error_message, False), 0)


class LanguagePopup(ModalView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class PairingPopup(ModalView):
    pairing = BooleanProperty(0)
    countdown = NumericProperty(0)
    pairing_note = StringProperty("")
    pairing_success = False

    def __init__(self, **kwargs):
        self.pairing_string = {
            "start": tr._("Press the Wireless Probe until the green LED blinks quickly."),
            "success": tr._("Pairing Success!"),
            "timeout": tr._("Pairing Timeout!"),
        }
        super().__init__(**kwargs)

    def start_pairing(self):
        self.pairing = True
        self.pairing_success = False
        self.countdown = 30
        self.pairing_note = self.pairing_string["start"]
        self.countdown_event = Clock.schedule_interval(self.pairing_countdown, 1)

    def pairing_countdown(self, *args):
        self.countdown = self.countdown - 1
        if self.pairing_success:
            self.pairing = False
            self.pairing_note = self.pairing_string["success"]
            self.countdown_event.cancel()
        elif self.countdown < 1:
            self.pairing = False
            self.pairing_note = self.pairing_string["timeout"]
            self.countdown_event.cancel()


class AutoLevelPopup(ModalView):
    execute = False

    def __init__(self, coord_popup, **kwargs):
        self.coord_popup = coord_popup
        super().__init__(**kwargs)

    def init(self):
        x_steps = int(self.sp_x_points.text)
        y_steps = int(self.sp_y_points.text)
        self.lb_min_x.text = "{:.2f}".format(CNC.vars["xmin"])
        self.lb_max_x.text = "{:.2f}".format(CNC.vars["xmax"])
        self.lb_step_x.text = "{:.2f}".format((CNC.vars["xmax"] - CNC.vars["xmin"]) / max(1, x_steps - 1))
        self.lb_min_y.text = "{:.2f}".format(CNC.vars["ymin"])
        self.lb_max_y.text = "{:.2f}".format(CNC.vars["ymax"])
        self.lb_step_y.text = "{:.2f}".format((CNC.vars["ymax"] - CNC.vars["ymin"]) / max(1, y_steps - 1))

    def init_and_open(self, execute=False):
        self.execute = execute
        self.init()
        self.open()

    def validate_inputs(self):
        """Validate that height, x_points, and y_points inputs are not empty and are valid numbers."""
        height_text = self.ids.sp_height.text.strip()
        x_points_text = self.ids.sp_x_points.text.strip()
        y_points_text = self.ids.sp_y_points.text.strip()

        if not height_text or not x_points_text or not y_points_text:
            return False, tr._("Please enter values for height, X points, and Y points.")

        try:
            int(height_text)
            int(x_points_text)
            int(y_points_text)
            return True, ""
        except ValueError:
            return False, tr._("Please enter valid numbers for height, X points, and Y points.")

    def on_ok_pressed(self):
        """Handle OK button press with validation."""
        is_valid, error_message = self.validate_inputs()
        if is_valid:
            self.coord_popup.set_config("leveling", "height", int(self.ids.sp_height.text))
            self.coord_popup.set_config("leveling", "x_points", int(self.ids.sp_x_points.text))
            self.coord_popup.set_config("leveling", "y_points", int(self.ids.sp_y_points.text))
            self.coord_popup.set_config(
                "leveling",
                "xn_offset",
                float(self.ids.txt_auto_xn_offset.text)
                if self.ids.cbx_autolevelOffsets.active
                and self.ids.txt_auto_xn_offset.text.strip()
                and self.ids.txt_auto_xn_offset.text != "."
                else 0.0,
            )
            self.coord_popup.set_config(
                "leveling",
                "xp_offset",
                float(self.ids.txt_auto_xp_offset.text)
                if self.ids.cbx_autolevelOffsets.active
                and self.ids.txt_auto_xp_offset.text.strip()
                and self.ids.txt_auto_xp_offset.text != "."
                else 0.0,
            )
            self.coord_popup.set_config(
                "leveling",
                "yn_offset",
                float(self.ids.txt_auto_yn_offset.text)
                if self.ids.cbx_autolevelOffsets.active
                and self.ids.txt_auto_yn_offset.text.strip()
                and self.ids.txt_auto_yn_offset.text != "."
                else 0.0,
            )
            self.coord_popup.set_config(
                "leveling",
                "yp_offset",
                float(self.ids.txt_auto_yp_offset.text)
                if self.ids.cbx_autolevelOffsets.active
                and self.ids.txt_auto_yp_offset.text.strip()
                and self.ids.txt_auto_yp_offset.text != "."
                else 0.0,
            )
            self.coord_popup.load_leveling_label()
            if self.execute:
                app = App.get_running_app()
                widget_session(self).execute_autolevel(
                    int(self.ids.sp_x_points.text), int(self.ids.sp_y_points.text), False
                )
            self.dismiss()
        else:
            app = App.get_running_app()
            Clock.schedule_once(partial(widget_session(self).show_message_popup, error_message, False), 0)


class DiagnosePopup(ModalView):
    showing = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def on_open(self):
        self.showing = True

    def on_dismiss(self):
        self.showing = False


# Kivy's SettingsPanel writes every change to Config and disk immediately
# with no undo. This subclass overrides set_value to skip the Config write
# while still notifying on_config_change, so changes only persist when the
# user clicks Apply.
#
# ConfigPopup._apply_changes detects pending changes by comparing each
# SettingItem's `value` ObjectProperty against a snapshot taken on open. That
# only works if `widget.value` reflects user input. Standard Kivy widgets
# assign `self.value` directly on input, but custom widgets that call
# `panel.set_value(...)` without first updating `self.value` (e.g.
# SettingPendantSelector) would otherwise be invisible to the Apply loop and
# silently lose data. We sync `widget.value` here so the contract holds for
# any caller of set_value.
class DeferredSettingsPanel(SettingsPanel):
    _skip_sections = ("Backup", "Restore")
    _setting_widget_value = False

    def set_value(self, section, key, value):
        if section in self._skip_sections:
            # Action triggers — write through immediately
            current = self.get_value(section, key)
            if current == value:
                return
            config = self.config
            if config is Config:
                config_write_one(section, key, value)
            elif config:
                config.set(section, key, value)
                config.write()
            if self.settings:
                self.settings.dispatch("on_config_change", config, section, key, value)
            return
        # Re-entry guard: assigning child.value below fires SettingItem.on_value,
        # which calls back into panel.set_value. Skip the inner call.
        if self._setting_widget_value:
            return
        current = self.get_value(section, key)
        if str(current) == str(value):
            return
        for child in self.walk():
            if isinstance(child, SettingItem) and child.section == section and child.key == key:
                if str(child.value) != str(value):
                    self._setting_widget_value = True
                    try:
                        child.value = value
                    finally:
                        self._setting_widget_value = False
                break
        if self.settings:
            self.settings.dispatch("on_config_change", self.config, section, key, value)


class ConfigPopup(ModalView):
    def __init__(self, **kwargs):
        self._widget_snapshot = {}
        super().__init__(**kwargs)

    def _all_setting_items(self):
        panels = self.settings_panel.interface.content.panels
        for panel in panels.values():
            for widget in panel.walk():
                if isinstance(widget, SettingItem):
                    yield widget

    def on_open(self):
        self._widget_snapshot = {}
        for widget in self._all_setting_items():
            self._widget_snapshot[(widget.section, widget.key)] = widget.value

    def get_original(self, section, key):
        return self._widget_snapshot.get((section, key))

    def on_dismiss(self):
        app = App.get_running_app()
        makera = widget_session(self)
        has_pending = bool(makera.controller_setting_change_list or makera.setting_change_list)
        if has_pending:
            makera.confirm_popup.lb_title.text = tr._("Unapplied Changes")
            makera.confirm_popup.lb_content.text = tr._("You have unapplied changes. Do you wish to apply them?")
            makera.confirm_popup.confirm = self._apply_and_close
            makera.confirm_popup.cancel = self._discard_and_close
            makera.confirm_popup.open()
            return True  # cancel the dismiss

    def _apply_changes(self):
        app = App.get_running_app()
        # Custom theme files must exist before the theme name is stored and applied.
        for widget in self._all_setting_items():
            commit = getattr(widget, "commit_for_apply", None)
            if commit is not None:
                commit()
        # Write pending widget values to their Config instances. Only the changed
        # keys are saved, so untouched settings keep following their defaults.
        changed = {}
        for widget in self._all_setting_items():
            original = self._widget_snapshot.get((widget.section, widget.key))
            if original is not None and str(widget.value) != str(original):
                config = widget.panel.config
                if config is Config:
                    changed.setdefault(widget.section, {})[widget.key] = widget.value
                else:
                    config.set(widget.section, widget.key, widget.value)
        if changed:
            config_write_many(changed)
        widget_session(self).apply_setting_changes()
        for widget in self._all_setting_items():
            finish = getattr(widget, "finish_apply", None)
            if finish is not None:
                finish()
        self._widget_snapshot = {}
        for widget in self._all_setting_items():
            self._widget_snapshot[(widget.section, widget.key)] = widget.value

    def _apply_and_close(self):
        self._apply_changes()
        self.dismiss(force=True)

    def _discard_and_close(self):
        app = App.get_running_app()
        makera = widget_session(self)
        makera.config_loading = True
        for widget in self._all_setting_items():
            original = self._widget_snapshot.get((widget.section, widget.key))
            if original is not None and str(widget.value) != str(original):
                widget.value = original
        for widget in self._all_setting_items():
            revert = getattr(widget, "revert_pending", None)
            if revert is not None:
                revert()
        makera.config_loading = False
        makera.controller_setting_change_list.clear()
        makera.setting_change_list.clear()
        self.btn_apply.disabled = True
        self.dismiss(force=True)


class WCSSettingsPopup(ModalView):
    def __init__(self, controller, wcs_names, **kwargs):
        super().__init__(**kwargs)
        self.controller = controller
        self.original_values = {}  # Store original values for comparison
        self.wcs_names = wcs_names
        self.current_active_wcs = None  # Track current active WCS
        self.has_changes = False  # Track if any values have changed

    def load_wcs_descriptions(self):
        """Update the WCS descriptions when popup opens"""
        self.ids.g54_description.text = Config.get("carvera", "g54_description")
        self.ids.g55_description.text = Config.get("carvera", "g55_description")
        self.ids.g56_description.text = Config.get("carvera", "g56_description")
        self.ids.g57_description.text = Config.get("carvera", "g57_description")
        self.ids.g58_description.text = Config.get("carvera", "g58_description")
        self.ids.g59_description.text = Config.get("carvera", "g59_description")

    def change_wcs_description(self, wcs):
        """Change the WCS description when the WCS is changed"""
        if wcs in ("G54", "G55", "G56", "G57", "G58", "G59"):
            key = f"{wcs.lower()}_description"
            config_write_one("carvera", key, self.ids[key].text)

    def on_open(self):
        """Parse WCS values from machine and populate fields when popup opens"""
        if self.controller:
            # Register callback for WCS data
            self.controller.wcs_popup_callback = self.populate_wcs_values
            # Request parameters from machine
            self.controller.viewWCS()
            # Update WCS descriptions
            self.load_wcs_descriptions()
            # Update UI based on firmware type
            Clock.schedule_once(lambda dt: self.update_ui_for_firmware_type(), 0.2)

    def on_dismiss(self):
        """Clean up callback when popup is dismissed"""
        if self.controller and hasattr(self.controller, "wcs_popup_callback"):
            self.controller.wcs_popup_callback = None

    def populate_wcs_values(self, wcs_data):
        """Populate the WCS fields with parsed data from machine"""

        def update_ui(dt):
            # wcs_data format: {'G54': [x, y, z, a, rotation], 'G55': [...], ...}

            for wcs, values in wcs_data.items():
                if len(values) >= 5:  # Ensure we have X, Y, Z, A, rotation
                    x, y, z, a, b, rotation = values

                    # Store original values for comparison
                    self.original_values[wcs] = {"X": x, "Y": y, "Z": z, "A": a, "B": b, "R": rotation}
                    wcs = wcs.replace(".", "_")
                    # Update the corresponding text input fields
                    if hasattr(self.ids, f"{wcs.lower()}_x"):
                        self.ids[f"{wcs.lower()}_x"].text = f"{x:.3f}"
                    if hasattr(self.ids, f"{wcs.lower()}_y"):
                        self.ids[f"{wcs.lower()}_y"].text = f"{y:.3f}"
                    if hasattr(self.ids, f"{wcs.lower()}_z"):
                        self.ids[f"{wcs.lower()}_z"].text = f"{z:.3f}"
                    if hasattr(self.ids, f"{wcs.lower()}_a"):
                        self.ids[f"{wcs.lower()}_a"].text = f"{a:.3f}"
                    if hasattr(self.ids, f"{wcs.lower()}_r"):
                        self.ids[f"{wcs.lower()}_r"].text = f"{rotation:.3f}"

        Clock.schedule_once(update_ui, 0)

        # Update active WCS button after populating values
        active_coord_system = self.controller.cnc.vars.get("active_coord_system", 0)
        if active_coord_system < len(self.wcs_names):
            active_wcs = self.wcs_names[active_coord_system]
            self.update_active_wcs_button(active_wcs)

    def apply_changes(self):
        """Apply all changed values when OK is pressed"""
        if not self.controller:
            return

        # Get coordinate system index mapping
        for wcs in self.wcs_names:
            if wcs not in self.original_values:
                continue

            original = self.original_values[wcs]
            changed_values = {}

            wcs_txt = wcs.replace(".", "_")
            # Check each axis for changes
            for axis in ["X", "Y", "Z", "A"]:
                try:
                    current_value = float(getattr(self.ids, f"{wcs_txt.lower()}_{axis.lower()}").text)
                    if abs(current_value - original[axis]) > 0.001:  # Allow small floating point differences
                        changed_values[axis] = current_value
                except (ValueError, AttributeError):
                    continue

            # Check rotation for changes
            try:
                current_rotation = float(getattr(self.ids, f"{wcs_txt.lower()}_r").text)
                if abs(current_rotation - original["R"]) > 0.001:
                    changed_values["R"] = current_rotation
            except (ValueError, AttributeError):
                pass

            # Send commands for changed values
            if changed_values:
                coord_index = self.wcs_names.index(wcs) + 1  # G54=1, G55=2, etc.
                cmd = f"G10L2P{coord_index}"
                # Build offset command if any offsets changed
                offset_changes = {k: v for k, v in changed_values.items() if k in ["X", "Y", "Z", "A"]}
                if offset_changes:
                    for axis, value in offset_changes.items():
                        cmd += f"{axis}{value:.3f}"
                # Send rotation command if rotation changed
                if "R" in changed_values:
                    cmd += f"R{changed_values['R']:.3f}"
                self.controller.executeCommand(cmd)

    def clear_wcs_offsets(self, wcs):
        """Clear all offsets (X, Y, Z, A) for the specified WCS"""
        # Set all offset fields to 0.000
        wcs = wcs.replace(".", "_")
        if hasattr(self.ids, f"{wcs.lower()}_x"):
            self.ids[f"{wcs.lower()}_x"].text = "0.000"
        if hasattr(self.ids, f"{wcs.lower()}_y"):
            self.ids[f"{wcs.lower()}_y"].text = "0.000"
        if hasattr(self.ids, f"{wcs.lower()}_z"):
            self.ids[f"{wcs.lower()}_z"].text = "0.000"
        if hasattr(self.ids, f"{wcs.lower()}_a"):
            self.ids[f"{wcs.lower()}_a"].text = "0.000"
        self.clear_wcs_rotation(wcs)
        self.check_for_changes()

    def clear_wcs_rotation(self, wcs):
        """Clear rotation for the specified WCS"""
        # Set rotation field to 0.000
        wcs = wcs.replace(".", "_")
        if hasattr(self.ids, f"{wcs.lower()}_r"):
            self.ids[f"{wcs.lower()}_r"].text = "0.000"
        self.check_for_changes()

    def clear_all_wcs(self):
        """Clear all offsets and rotations for all WCS systems"""
        for wcs in self.wcs_names:
            self.clear_wcs_offsets(wcs)
            self.clear_wcs_rotation(wcs)
        self.check_for_changes()

    def update_active_wcs_button(self, active_wcs):
        """Update the active WCS button to show 'ACTIVE' and blue color"""
        self.current_active_wcs = active_wcs

        # Update all activate buttons
        for wcs in self.wcs_names:
            wcs_txt = wcs.replace(".", "_")
            button_id = wcs_txt
            if hasattr(self.ids, button_id):
                button = getattr(self.ids, button_id)
                if wcs == active_wcs:
                    button.color = get_theme().active_color
                else:
                    button.color = get_theme().text

    def activate_wcs(self, wcs):
        """Activate the specified WCS and update the active coordinate system index"""
        try:
            if not self.controller:
                return

            # Execute the G-code command to activate the WCS
            self.controller.executeCommand(wcs)

            # done if community firmware
            if self.controller.is_community_firmware and CNC.vars.get("can_rotate_wcs", False):
                return

            # Update the active coordinate system index
            if wcs in self.wcs_names:
                coord_index = self.wcs_names.index(wcs)
                self.controller.cnc.vars["active_coord_system"] = coord_index

            # Update the button display
            self.update_active_wcs_button(wcs)
        except Exception as e:
            logger.error(f"Error activating WCS {wcs}: {e}")

    def update_ui_for_firmware_type(self):
        """Update UI elements based on firmware type"""
        try:
            app = App.get_running_app()
            is_community = app.session.is_community_firmware

            # Update all text inputs
            for wcs in self.wcs_names:
                wcs_txt = wcs.replace(".", "_")
                for axis in ["x", "y", "z", "a", "r"]:
                    input_id = f"{wcs_txt.lower()}_{axis}"
                    if hasattr(self.ids, input_id):
                        text_input = getattr(self.ids, input_id)
                        if axis == "r":
                            text_input.disabled = not is_community or not CNC.vars.get("can_rotate_wcs", False)
                        else:
                            text_input.disabled = not is_community

            # Update clear all button
            if hasattr(self.ids, "btn_clear_all"):
                self.ids.btn_clear_all.disabled = not is_community
            self.check_for_changes()
        except Exception as e:
            logger.error(f"Error updating UI for firmware type: {e}")

    def check_for_changes(self):
        """Check if any values have changed and update the OK button text"""
        if not self.original_values:
            return

        has_changes = False
        for wcs in self.wcs_names:
            if wcs not in self.original_values:
                continue

            original = self.original_values[wcs]
            wcs_txt = wcs.replace(".", "_")

            # Check each axis for changes
            for axis in ["X", "Y", "Z", "A"]:
                try:
                    current_value = float(getattr(self.ids, f"{wcs_txt.lower()}_{axis.lower()}").text)
                    if abs(current_value - original[axis]) > 0.001:
                        has_changes = True
                        break
                except (ValueError, AttributeError):
                    continue

            if has_changes:
                break

            # Check rotation for changes
            try:
                current_rotation = float(getattr(self.ids, f"{wcs_txt.lower()}_r").text)
                if abs(current_rotation - original["R"]) > 0.001:
                    has_changes = True
            except (ValueError, AttributeError):
                pass

        self.has_changes = has_changes
        if hasattr(self.ids, "btn_ok"):
            self.ids.btn_ok.text = tr._("Save Changes") if has_changes else tr._("Ok")
        if hasattr(self.ids, "btn_close"):
            self.ids.btn_close.text = tr._("Close without saving") if has_changes else tr._("Close")


class SetRotationPopup(ModalView):
    def __init__(self, controller, cnc, **kwargs):
        self.controller = controller
        self.cnc = cnc
        super().__init__(**kwargs)

    def validate_inputs(self):
        """Validate that rotation input is not empty and is a valid number."""
        rotation_text = self.ids.txt_rotation.text.strip()

        if not rotation_text:
            return False, tr._("Please enter a value for rotation angle.")

        try:
            float(rotation_text)
            return True, ""
        except ValueError:
            return False, tr._("Please enter a valid number for rotation angle.")

    def on_ok_pressed(self):
        """Handle OK button press with validation."""
        is_valid, error_message = self.validate_inputs()
        if is_valid:
            app = App.get_running_app()
            widget_session(self).controller.setRotation(float(self.ids.txt_rotation.text))
            self.dismiss()
        else:
            app = App.get_running_app()
            Clock.schedule_once(partial(widget_session(self).show_message_popup, error_message, False), 0)

    def on_open(self):
        """Set the default rotation value when popup opens"""
        rotation_angle = self.cnc.vars.get("rotation_angle", 0.0)
        self.ids.txt_rotation.text = f"{rotation_angle:.3f}"


class MakeraConfigPanel(SettingsWithSidebar):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.register_type("pendant", SettingPendantSelector)
        self.register_type("gcodesnippet", custom_widgets.SettingGCodeSnippet)
        self.register_type("gamepad_bindings", SettingGamepadBindings)
        self.register_type("keyboard_shortcuts", SettingKeyboardShortcuts)
        self.register_type("theme", SettingTheme)
        self.register_type("theme_editor", SettingThemeEditor)
        self.interface.content.bind(current_uid=self._reset_panel_scroll)

    @staticmethod
    def _reset_panel_scroll(content, _uid):
        # ContentPanel reuses one ScrollView for every settings page. Without
        # resetting it, a tall page opens at the previous page's scroll offset.
        Clock.schedule_once(lambda _dt: setattr(content, "scroll_y", 1), 0)

    def create_json_panel(self, title, config, filename=None, data=None):
        panel = super().create_json_panel(title, config, filename, data)
        panel.__class__ = DeferredSettingsPanel
        return panel

    def on_config_change(self, config, section, key, value):
        app = App.get_running_app()
        root = getattr(app, "root", None) if app is not None else None
        # The theme page is built inside App.build(), before Kivy assigns the root.
        if root is None or root.config_loading:
            return
        config_popup = root.config_popup
        original = config_popup.get_original(section, key)
        if section in ["carvera", "graphics", "kivy"]:
            if str(value) == str(original):
                root.controller_setting_change_list.pop(key, None)
            else:
                root.controller_setting_change_list[key] = value
            has_changes = bool(root.controller_setting_change_list or root.setting_change_list)
            config_popup.btn_apply.disabled = not has_changes
        elif section == "Backup":
            root.start_back_up_config()
            root.config_popup.btn_apply.disabled = True
        elif section != "Restore":
            if str(value) == str(original):
                root.setting_change_list.pop(key, None)
            else:
                new_value = Utils.to_config(root.setting_type_list[key], value).strip()
                root.setting_change_list[key] = new_value
            has_changes = bool(root.controller_setting_change_list or root.setting_change_list)
            config_popup.btn_apply.disabled = not has_changes
        elif key == "restore" and value == "RESTORE":
            root.open_setting_restore_confirm_popup()
        elif key == "default" and value == "DEFAULT":
            root.open_setting_default_confirm_popup()


def item_at_offset(items, index, offset):
    """Return the item `offset` places from `index`, or None past either end."""
    target = index + offset
    return items[target] if 0 <= target < len(items) else None


class JogSpeedOption(Button):
    """One jog speed in mm/min. 0 matches the last used feed."""

    speed = NumericProperty(0)


class JogSpeedDropDown(ToolTipDropDown):
    def __init__(self, controller, **kwargs):
        super().__init__(**kwargs)
        self.controller = controller

    def choose(self, option):
        self.controller.jog_speed = option.speed
        self.select(option.text)

    def step(self, offset):
        """Choose the option `offset` places down the list, stopping at both ends."""
        options = self.container.children[::-1]
        speeds = [option.speed for option in options]
        option = item_at_offset(options, speeds.index(self.controller.jog_speed), offset)
        if option is not None:
            self.choose(option)


class XDropDown(ToolTipDropDown):
    pass


class YDropDown(ToolTipDropDown):
    pass


class ZDropDown(ToolTipDropDown):
    pass


class ADropDown(ToolTipDropDown):
    pass


class FeedDropDown(ToolTipDropDown):
    opened = False

    def on_dismiss(self):
        self.opened = False


class SpindleDropDown(ToolTipDropDown):
    opened = False

    def on_dismiss(self):
        self.opened = False


class ToolDropDown(ToolTipDropDown):
    opened = False

    def on_dismiss(self):
        self.opened = False


class LaserDropDown(ToolTipDropDown):
    opened = False

    def on_dismiss(self):
        self.opened = False


class CoordinateSystemDropDown(ToolTipDropDown):
    opened = False

    def on_dismiss(self):
        self.opened = False

    def update_ui(self):
        if not CNC.vars.get("can_rotate_wcs", False):
            self.ids.set_rotation_popup_button.disabled = True


class FuncDropDown(ToolTipDropDown):
    def on_kv_post(self, _base_widget):
        machine = visible_machine(App.get_running_app())
        if machine is not None and hasattr(machine, "model"):
            machine.bind(model=self._sync_pair_probe)
        self._pair_probe = hold_menu_button(self.container, self.ids.get("pair_probe"))
        self._stop_menu_group = watch_theme(self._apply_menu_grouping)
        self._sync_pair_probe()

    def _sync_pair_probe(self, *_args):
        app = App.get_running_app()
        show = app is not None and app.session.model == "C1"
        sync_optional_menu_item(self.container, self._pair_probe, show)
        self._apply_menu_grouping()

    def _apply_menu_grouping(self, *_args):
        theme = get_theme()
        apply_main_menu_grouping(self.container, bool(theme.group_main_menu), dp(theme.top_bar_radius))


def apply_main_menu_grouping(container, grouped, radius):
    """Stack the main menu items, or restore the spaced rounded buttons.

    The button that opens this menu is not in the container, so it keeps its
    own corners. ``radius`` is in pixels. A hidden row is already removed, so
    the first and last visible items are the ones that stay rounded.
    """
    if container is None:
        return
    buttons = [child for child in reversed(container.children) if hasattr(child, "corner_radii")]
    if not grouped:
        container.spacing = (dp(4), dp(4))
        for button in buttons:
            button.corner_radii = []
        return
    container.spacing = (0, 0)
    last = len(buttons) - 1
    for index, button in enumerate(buttons):
        top = radius if index == 0 else 0
        bottom = radius if index == last else 0
        button.corner_radii = [top, top, bottom, bottom]


def hold_menu_button(container, proxy):
    """Return the real widget for a kv id.

    ``ids`` stores a weak proxy. Removing the row drops the last strong
    reference, and the next model change then crashes on that proxy.
    """
    if container is None or proxy is None:
        return None
    try:
        target_uid = proxy.uid
    except ReferenceError:
        return None
    for child in container.children:
        if child.uid == target_uid:
            return child
    return None


def sync_optional_menu_item(container, button, show):
    """Include a menu row only while it is meant to be seen.

    A row with height 0 still takes a grid gap, so the next button looks
    farther away than the others.
    """
    if container is None or button is None:
        return
    try:
        parent = button.parent
    except ReferenceError:
        return
    if show:
        if parent is None:
            container.add_widget(button, index=getattr(button, "_menu_index", 0))
    elif parent is container:
        button._menu_index = container.children.index(button)
        container.remove_widget(button)


class StatusDropDown(ToolTipDropDown):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class ComPortsDropDown(ToolTipDropDown):
    def __init__(self, **kwargs):
        super(DropDown, self).__init__(**kwargs)


class OperationDropDown(ToolTipDropDown):
    pass


class GcodeViewerDisplayMenuButton(ButtonBehavior, BoxLayout):
    icon = StringProperty("")
    active = BooleanProperty(False)
    text = StringProperty("")


class GcodeViewerDisplayDropDown(ToolTipDropDown):
    show_grid = BooleanProperty(True)
    ortho_projection = BooleanProperty(False)
    show_ghost = BooleanProperty(False)
    show_stock = BooleanProperty(False)
    show_bed = BooleanProperty(False)

    def open(self, widget):
        self._anchor = widget
        if hasattr(widget, "active"):
            widget.active = True
        super().open(widget)

    def on_dismiss(self):
        anchor = getattr(self, "_anchor", None)
        if anchor is not None and hasattr(anchor, "active"):
            anchor.active = False
        self._anchor = None


class MachineButton(ToolTipButton):
    ip = StringProperty("")
    port = NumericProperty(2222)
    busy = BooleanProperty(False)


class IconButton(BoxLayout, ToolTipButton):
    icon = StringProperty("fresk.png")
    # Monochrome artwork is multiplied by the theme icon color. Colored artwork
    # (the e-stop) keeps its own pixels.
    colored = BooleanProperty(False)


class TransparentButton(BoxLayout, ToolTipButton):
    icon = StringProperty("fresk.png")
    active = BooleanProperty(False)
    recording = BooleanProperty(False)


class TransparentGrayButton(BoxLayout, ToolTipButton):
    icon = StringProperty("fresk.png")
    active = BooleanProperty(True)


class WiFiButton(BoxLayout, ToolTipButton):
    ssid = StringProperty("")
    encrypted = BooleanProperty(False)
    strength = NumericProperty(1000)
    connected = BooleanProperty(False)


ORIGIN_DOT_CYCLE_SECONDS = 1.0


def origin_dots_overlap(first, second):
    """True when two origin markers share any area."""
    dx = first["x"] - second["x"]
    dy = first["y"] - second["y"]
    reach = first["radius"] + second["radius"]
    return dx * dx + dy * dy <= reach * reach


def overlapping_origin_groups(dots):
    """Index groups of origin markers that overlap, including through a neighbour."""
    parent = list(range(len(dots)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left in range(len(dots)):
        for right in range(left + 1, len(dots)):
            if origin_dots_overlap(dots[left], dots[right]):
                root_left, root_right = find(left), find(right)
                if root_left != root_right:
                    parent[root_right] = root_left
    groups = {}
    for index in range(len(dots)):
        groups.setdefault(find(index), []).append(index)
    return [group for group in groups.values() if len(group) > 1]


def origin_dot_draw_order(dots, cycle):
    """Paint order for origin markers. Overlapping groups cycle which one is on top."""
    groups = overlapping_origin_groups(dots)
    overlapping = {index for group in groups for index in group}
    order = [index for index in range(len(dots)) if index not in overlapping]
    for group in groups:
        top = group[cycle % len(group)]
        order.extend(index for index in group if index != top)
        order.append(top)
    return [dots[index] for index in order]


class CNCWorkspace(Widget):
    config = {}
    bg_rect = ObjectProperty(None)
    bg_image = ""
    # Height/width of the preview. C1 is ~0.7 (240/340); Z1 is square (200/200).
    workspace_aspect = NumericProperty(0.7)
    # show only the start WCS of the program, set by the Config and Run popup
    hide_other_wcs = False
    # the scan margin goes only around the area of the probe WCS, set by the Config and Run popup
    scan_probe_area_only = False

    # -----------------------------------------------------------------------
    def __init__(self, **kwargs):
        self.bind(size=self.on_resize, pos=self.on_resize)
        super().__init__(**kwargs)
        self.bg_rect = None
        self._overlap_cycle = 0
        self._overlap_clock = None
        self._stop_theme_watch = watch_theme(lambda _theme: self.draw())

    def on_resize(self, *args):
        self.draw()

    def _sync_workspace_aspect(self):
        wx = float(CNC.vars.get("worksize_x") or 0)
        wy = float(CNC.vars.get("worksize_y") or 0)
        aspect = (wy / wx) if wx > 0 else 0.7
        if abs(self.workspace_aspect - aspect) > 1e-4:
            self.workspace_aspect = aspect

    def load_config(self, config):
        self.config = config
        self._sync_workspace_aspect()

    def update_background_image(self, new_source):
        if new_source != "None":
            self.bg_image = new_source
            if self.bg_rect:
                self.bg_rect.source = new_source
        else:
            self.bg_image = ""
        self.draw()

    def draw(self, *args):
        old_aspect = self.workspace_aspect
        self._sync_workspace_aspect()
        if abs(old_aspect - self.workspace_aspect) > 1e-4:
            return
        # Skip until the preview has a real size and load_config has run.
        # Screen x is not a signal: a centered dialog can sit near the left edge.
        if self.width < 2 or self.height < 2 or "origin" not in self.config:
            self.stop_overlap_animation()
            return
        # the WCS come from the controller, which the session only has once the app is built
        session = getattr(App.get_running_app(), "session", None)
        controller = getattr(session, "controller", None)
        if controller is None:
            self.stop_overlap_animation()
            return
        self.canvas.clear()
        zoom = self.width / CNC.vars["worksize_x"]
        _name, wcox, wcoy, rotation = controller.startWCSOrigin()
        theme = get_theme()
        map_bg = theme.map_bg
        map_anchor = theme.map_anchor
        map_anchor_active = theme.map_anchor_active
        map_rotation_base = theme.map_rotation_base
        with self.canvas:
            # The bed drawing uses absolute coordinates and can extend past the
            # preview. Keep the origin, work area, probe, and leveling marks inside it.
            StencilPush()
            Color(1, 1, 1, 1)
            Rectangle(pos=self.pos, size=self.size)
            StencilUse()
            # background
            Color(*map_bg)
            if self.bg_image == "" or self.bg_image == "None":
                Color(*map_bg)
            else:
                Color(1, 1, 1, 1)
            self.bg_rect = Rectangle(pos=self.pos, size=self.size, source=self.bg_image)

            app = App.get_running_app()
            if self.bg_image == "" or self.bg_image == "None":
                Color(*map_bg)
                if not app.session.has_4axis:
                    # anchor1
                    if self.config["origin"]["anchor"] == 1:
                        Color(*map_anchor_active)
                    else:
                        Color(*map_anchor)
                    Rectangle(
                        pos=(self.x, self.y), size=(CNC.vars["anchor_length"] * zoom, CNC.vars["anchor_width"] * zoom)
                    )
                    Rectangle(
                        pos=(self.x, self.y), size=(CNC.vars["anchor_width"] * zoom, CNC.vars["anchor_length"] * zoom)
                    )

                    if app.session.has_anchor2:
                        if self.config["origin"]["anchor"] == 2:
                            Color(*map_anchor_active)
                        else:
                            Color(*map_anchor)
                        Rectangle(
                            pos=(
                                self.x + CNC.vars["anchor2_offset_x"] * zoom,
                                self.y + CNC.vars["anchor2_offset_y"] * zoom,
                            ),
                            size=(CNC.vars["anchor_length"] * zoom, CNC.vars["anchor_width"] * zoom),
                        )
                        Rectangle(
                            pos=(
                                self.x + CNC.vars["anchor2_offset_x"] * zoom,
                                self.y + CNC.vars["anchor2_offset_y"] * zoom,
                            ),
                            size=(CNC.vars["anchor_width"] * zoom, CNC.vars["anchor_length"] * zoom),
                        )

                else:
                    rotation_base_y_center = (CNC.vars["anchor_width"] + CNC.vars["rotation_offset_y"]) * zoom
                    # draw rotation base
                    Color(*map_rotation_base)
                    Rectangle(
                        pos=(self.x, self.y + rotation_base_y_center - CNC.vars["rotation_base_height"] * zoom / 2),
                        size=(CNC.vars["rotation_base_width"] * zoom, CNC.vars["rotation_base_height"] * zoom),
                    )
                    # draw rotation head
                    Color(*map_anchor_active)
                    Rectangle(
                        pos=(self.x, self.y + rotation_base_y_center - CNC.vars["rotation_head_height"] * zoom / 2),
                        size=(CNC.vars["rotation_head_width"] * zoom, CNC.vars["rotation_head_height"] * zoom),
                    )

                    # draw rotation chuck
                    Color(*map_anchor_active)
                    Rectangle(
                        pos=(
                            self.x + (CNC.vars["rotation_head_width"] + CNC.vars["rotation_chuck_interval"]) * zoom,
                            self.y + rotation_base_y_center - CNC.vars["rotation_chuck_dia"] * zoom / 2,
                        ),
                        size=(CNC.vars["rotation_chuck_width"] * zoom, CNC.vars["rotation_chuck_dia"] * zoom),
                    )

                    # draw rotation tail
                    Color(*map_anchor_active)
                    Rectangle(
                        pos=(
                            self.x + (CNC.vars["rotation_base_width"] - CNC.vars["rotation_tail_width"]) * zoom,
                            self.y + rotation_base_y_center - CNC.vars["rotation_tail_height"] * zoom / 2,
                        ),
                        size=(CNC.vars["rotation_tail_width"] * zoom, CNC.vars["rotation_tail_height"] * zoom),
                    )

                    # draw rotation probe position
                    # Color(200 / 255, 200 / 255, 200 / 255, 1)
                    # Line(points=[self.x + (CNC.vars['rotation_offset_x'] + CNC.vars['anchor_width'] - 5) * zoom, self.y + (CNC.vars['rotation_offset_y'] + CNC.vars['anchor_width']) * zoom,
                    #              self.x + (CNC.vars['rotation_offset_x'] + CNC.vars['anchor_width'] + 5) * zoom, self.y + (CNC.vars['rotation_offset_y'] + CNC.vars['anchor_width']) * zoom], width=1)
                    # Line(points=[self.x + (CNC.vars['rotation_offset_x'] + CNC.vars['anchor_width']) * zoom, self.y + (CNC.vars['rotation_offset_y'] + CNC.vars['anchor_width'] - 5) * zoom,
                    #              self.x + (CNC.vars['rotation_offset_x'] + CNC.vars['anchor_width']) * zoom, self.y + (CNC.vars['rotation_offset_y'] + CNC.vars['anchor_width'] + 5) * zoom], width=1)

            laser_x = CNC.vars["laser_module_offset_x"] if CNC.vars["lasermode"] else 0.0
            laser_y = CNC.vars["laser_module_offset_y"] if CNC.vars["lasermode"] else 0.0

            # origin
            origin_x = wcox - CNC.vars["anchor1_x"] + CNC.vars["anchor_width"] + laser_x
            origin_y = wcoy - CNC.vars["anchor1_y"] + CNC.vars["anchor_width"] + laser_y
            program_wcs = [] if app.session.has_4axis else controller.programWCS()
            # what M495 does per WCS, None when it works from the program extents in the start WCS
            plan = controller.autoProbePlan(self.config)

            # work area, with a plan each WCS shows its own
            if plan is None:
                Color(*theme.map_work_area)
                PushMatrix()
                Translate(self.x + origin_x * zoom, self.y + origin_y * zoom)
                if not app.session.has_4axis:
                    Rotate(angle=rotation)  # Use degrees directly
                Line(
                    width=(2 if self.config["margin"]["active"] else 1),
                    rectangle=(
                        CNC.vars["xmin"] * zoom,
                        CNC.vars["ymin"] * zoom,
                        (CNC.vars["xmax"] - CNC.vars["xmin"]) * zoom,
                        (CNC.vars["ymax"] - CNC.vars["ymin"]) * zoom,
                    ),
                )
                PopMatrix()

            def wcs_color(name, alpha=1):
                color = theme.wcs_color(name)
                return (*color[:3], color[3] * alpha)

            # the WCS that shows the area of the probe WCS: the start WCS for the WCS it probes for
            probe_area_wcs = None
            if plan is not None:
                probe_area_wcs = _name if plan["follower"] is not None else plan["probe_wcs"]

            origin_dots = []

            # every WCS the program moves in: its origin and the area of its feed moves
            def draw_wcs(name, extents, area_name=None, faint=False):
                # area_name colors the area of another WCS, faint for an origin the program still sets
                origin = controller.wcsOrigin(name)
                if origin is None:
                    return
                is_start = name == _name
                alpha = 0.35 if faint else 1
                ox = (origin[0] - CNC.vars["anchor1_x"] + CNC.vars["anchor_width"] + laser_x) * zoom
                oy = (origin[1] - CNC.vars["anchor1_y"] + CNC.vars["anchor_width"] + laser_y) * zoom
                if extents is not None:
                    Color(*wcs_color(area_name or name))
                    PushMatrix()
                    Translate(self.x + ox, self.y + oy)
                    Rotate(angle=origin[2])
                    # the scan margin goes around each area shown, from the Margin button only around
                    # the one of the probe WCS
                    scanned = (
                        plan is not None
                        and self.config["margin"]["active"]
                        and (not self.scan_probe_area_only or name == probe_area_wcs)
                    )
                    Line(
                        width=(2 if scanned else 1.5 if is_start else 1),
                        rectangle=(
                            extents[0] * zoom,
                            extents[2] * zoom,
                            (extents[1] - extents[0]) * zoom,
                            (extents[3] - extents[2]) * zoom,
                        ),
                    )
                    PopMatrix()
                origin_dots.append(
                    {
                        "name": name,
                        "x": self.x + ox,
                        "y": self.y + oy,
                        "radius": dp(6),
                        "color": wcs_color(name, alpha),
                    }
                )

            # a WCS that gets its origin in the job is shown faint, without its area
            set_in_job = plan["set_in_job"] if plan is not None else set()
            # hiding the others keeps the WCS Z probe and leveling run in
            probe_wcs = plan["probe_wcs"] if plan is not None else _name
            for name, extents in program_wcs:
                if name != _name and (not self.hide_other_wcs or name == probe_wcs):
                    draw_wcs(name, None if name in set_in_job else extents, faint=name in set_in_job)

            # z probe
            if self.config["zprobe"]["active"]:
                Color(*theme.map_zprobe)
                PushMatrix()
                if app.session.has_4axis:
                    Translate(self.x, self.y)
                    # a axis home enabled
                    if CNC.vars["FuncSetting"] & 1:
                        zprobe_x = CNC.vars["rotation_offset_x"] + CNC.vars["anchor_width"] - 7.0
                        zprobe_y = CNC.vars["rotation_offset_y"] + CNC.vars["anchor_width"]
                    else:
                        zprobe_x = CNC.vars["rotation_offset_x"] + CNC.vars["anchor_width"] - 3.0
                        zprobe_y = CNC.vars["rotation_offset_y"] + CNC.vars["anchor_width"]
                elif plan is not None:
                    # the Z probe runs in the probe WCS of the plan
                    probe_x, probe_y, probe_rotation = plan["probe_origin"]
                    Translate(
                        self.x + (probe_x - CNC.vars["anchor1_x"] + CNC.vars["anchor_width"] + laser_x) * zoom,
                        self.y + (probe_y - CNC.vars["anchor1_y"] + CNC.vars["anchor_width"] + laser_y) * zoom,
                    )
                    Rotate(angle=probe_rotation)
                else:
                    Translate(self.x + origin_x * zoom, self.y + origin_y * zoom)
                    Rotate(angle=rotation)
                if plan is not None:
                    zprobe_x, zprobe_y = plan["zprobe"]
                elif not app.session.has_4axis:
                    zprobe_x = self.config["zprobe"]["x_offset"] + (
                        0 if self.config["zprobe"]["origin"] == 1 else CNC.vars["xmin"]
                    )
                    zprobe_y = self.config["zprobe"]["y_offset"] + (
                        0 if self.config["zprobe"]["origin"] == 1 else CNC.vars["ymin"]
                    )
                Ellipse(pos=(zprobe_x * zoom - 7.5, zprobe_y * zoom - 7.5), size=(15, 15))
                PopMatrix()

            # auto leveling
            if self.config["leveling"]["active"] and plan is not None:
                # G32 probes along the machine axes, whatever the rotation of the WCS
                Color(*theme.map_leveling)
                level_x, level_y, level_size_x, level_size_y = plan["leveling"]
                for x in Utils.xfrange(level_x, level_x + level_size_x, self.config["leveling"]["x_points"]):
                    for y in Utils.xfrange(level_y, level_y + level_size_y, self.config["leveling"]["y_points"]):
                        sx = (x - CNC.vars["anchor1_x"] + CNC.vars["anchor_width"] + laser_x) * zoom
                        sy = (y - CNC.vars["anchor1_y"] + CNC.vars["anchor_width"] + laser_y) * zoom
                        Ellipse(pos=(self.x + sx - 5, self.y + sy - 5), size=(10, 10))
            elif self.config["leveling"]["active"]:
                Color(*theme.map_leveling)
                PushMatrix()
                Translate(self.x + origin_x * zoom, self.y + origin_y * zoom)
                if not app.session.has_4axis:
                    Rotate(angle=rotation)
                for x in Utils.xfrange(
                    self.config["leveling"]["xn_offset"],
                    CNC.vars["xmax"] - CNC.vars["xmin"] - self.config["leveling"]["xp_offset"],
                    self.config["leveling"]["x_points"],
                ):
                    for y in Utils.xfrange(
                        self.config["leveling"]["yn_offset"],
                        CNC.vars["ymax"] - CNC.vars["ymin"] - self.config["leveling"]["yp_offset"],
                        self.config["leveling"]["y_points"],
                    ):
                        Ellipse(
                            pos=((CNC.vars["xmin"] + x) * zoom - 5, (CNC.vars["ymin"] + y) * zoom - 5), size=(10, 10)
                        )
                PopMatrix()

            # the start WCS last, so nothing covers it; it may show the area of the WCS it probes for
            if plan is not None:
                draw_wcs(_name, plan["start_extents"], area_name=plan["follower"])
            else:
                # also for rotary jobs and without a program: the origin marker
                draw_wcs(_name, dict(program_wcs).get(_name))

            # overlapping origins hide each other, so cycle which of those dots is on top
            overlap_groups = overlapping_origin_groups(origin_dots)
            for dot in origin_dot_draw_order(origin_dots, self._overlap_cycle):
                Color(*dot["color"])
                radius = dot["radius"]
                Ellipse(pos=(dot["x"] - radius, dot["y"] - radius), size=(2 * radius, 2 * radius))

            StencilUnUse()
            StencilPop()
        self._sync_overlap_animation(bool(overlap_groups))

    def _sync_overlap_animation(self, overlapping):
        if overlapping:
            if self.get_root_window() is None:
                Clock.schedule_once(lambda *_: self.draw(), 0)
                return
            if self._overlap_clock is None:
                self._overlap_clock = Clock.schedule_interval(self._advance_overlap_cycle, ORIGIN_DOT_CYCLE_SECONDS)
            return
        self.stop_overlap_animation()

    def _advance_overlap_cycle(self, _dt):
        if self.get_root_window() is None:
            self.stop_overlap_animation()
            return False
        self._overlap_cycle += 1
        self.draw()

    def stop_overlap_animation(self):
        if self._overlap_clock is not None:
            self._overlap_clock.cancel()
            self._overlap_clock = None
        self._overlap_cycle = 0

    def on_draw(self, obj, value):
        self.draw()


class SelectableRecycleBoxLayout(FocusBehavior, LayoutSelectionBehavior, RecycleBoxLayout):
    """Adds selection and focus behaviour to the view."""


class TopDataView(BoxLayout, ToolTipButton):
    pass


class DropDownHint(Label):
    pass


class SelectableLabel(RecycleDataViewBehavior, Label):
    """Add selection support to the Label"""

    index = None
    selected = BooleanProperty(False)
    selectable = BooleanProperty(True)
    touch_start_time = 0
    touch_start_pos = None

    def on_keyboard_down(self, instance, keyboard, keycode, text, modifiers):
        mod = "ctrl" if sys.platform == "win32" else "meta"
        if text == "c" and self.selected and mod in modifiers:
            line = getattr(self, "plain_text", None) or getattr(self, "text", "")
            if line:
                Clipboard.copy(line.strip())
            return True
        return False

    def refresh_view_attrs(self, rv, index, data):
        """Catch and handle the view changes"""
        self.index = index
        return super().refresh_view_attrs(rv, index, data)

    def on_touch_down(self, touch):
        """Add selection on touch down"""
        if super().on_touch_down(touch):
            return True
        if self.collide_point(*touch.pos) and self.selectable:
            # Store touch start time and position for long press detection
            self.touch_start_time = time.time()
            self.touch_start_pos = touch.pos

            # Check for right click (button == 'right') or long press
            if hasattr(touch, "button") and touch.button == "right":
                self._show_context_menu(touch.pos)
                return True
            if touch.is_double_tap:
                app = App.get_running_app()
                line = getattr(self, "plain_text", None) or self.text
                widget_session(self).manual_cmd.text = line.strip()
                Clock.schedule_once(widget_session(self).refocus_cmd)
            return self.parent.select_with_touch(self.index, touch)

    def on_touch_up(self, touch):
        """Handle touch up for long press detection"""
        if self.collide_point(*touch.pos) and self.selectable:
            # Check if this was a long press
            if (
                self.touch_start_pos
                and time.time() - self.touch_start_time >= 0.5  # 0.5 seconds for long press
                and self._is_same_position(touch.pos, self.touch_start_pos)
            ):
                self._show_context_menu(touch.pos)
                return True
        return super().on_touch_up(touch)

    def _is_same_position(self, pos1, pos2, tolerance=10):
        """Check if two positions are within tolerance of each other"""
        return abs(pos1[0] - pos2[0]) <= tolerance and abs(pos1[1] - pos2[1]) <= tolerance

    def _show_context_menu(self, pos):
        """Show the context menu for this line"""
        app = App.get_running_app()

        # Check if a context menu is already open and dismiss it
        for child in widget_session(self).children:
            if isinstance(child, GCodeLineContextMenu):
                child.dismiss()

        current_page = app.session.curr_page
        actual_line_number = (current_page - 1) * MAX_LOAD_LINES + self.index + 1

        # Create and show the context menu
        context_menu = GCodeLineContextMenu(actual_line_number)

        # Add to the main window first so it gets properly sized
        widget_session(self).add_widget(context_menu)

        self._position_context_menu(context_menu, pos)

    def _position_context_menu(self, context_menu, pos):
        """Position the context menu after layout is complete"""
        app = App.get_running_app()

        window_width = Window.width
        window_height = Window.height

        # Get the actual size of the context menu after layout
        menu_width = context_menu.width
        menu_height = context_menu.height

        # For right-click (desktop): position at mouse pointer
        # Convert touch position to window coordinates
        window_pos = self.to_window(pos[0], pos[1])

        # Position the menu slightly offset from the mouse pointer (typical context menu behavior)
        # Try to position below and to the right of the cursor, but keep it on screen
        x = min(max(window_pos[0] + 5, 10), window_width - menu_width - 10)
        y = min(max(window_pos[1] - menu_height - 5, 10), window_height - menu_height - 10)

        context_menu.pos = (x, y)

    def apply_selection(self, rv, index, is_selected):
        """Respond to the selection of items in the view."""
        self.selected = is_selected
        if not is_selected:
            Window.unbind(on_key_down=self.on_keyboard_down)
        else:
            Window.bind(on_key_down=self.on_keyboard_down)
            # Commit selection immediately so it isn't overwritten by layout/other updates.
            # Use same iteration as GCodeRV.set_selected_line (views is a dict keyed by index).
            for key in rv.view_adapter.views:
                view = rv.view_adapter.views[key]
                if view and hasattr(view, "selected") and view.selected is not None:
                    view.selected = key == index


CODE_LIST_LINE_WRAP = "wrap"
CODE_LIST_LINE_SHORTEN = "shorten"
CODE_LIST_LINE_MODE_KEY = "code_list_line_mode"


def normalize_code_list_line_mode(value):
    """Return wrap unless the stored value is shorten."""
    if value == CODE_LIST_LINE_SHORTEN:
        return CODE_LIST_LINE_SHORTEN
    return CODE_LIST_LINE_WRAP


def configured_code_list_line_mode():
    """G-code and MDI line display from G-Code Viewer settings, defaulting to wrap."""
    if Config.has_section("carvera") and Config.has_option("carvera", CODE_LIST_LINE_MODE_KEY):
        return normalize_code_list_line_mode(Config.get("carvera", CODE_LIST_LINE_MODE_KEY))
    return CODE_LIST_LINE_WRAP


def code_list_line_shortens():
    """True when G-code and MDI rows should shorten instead of wrapping."""
    return configured_code_list_line_mode() == CODE_LIST_LINE_SHORTEN


class Row(IntellisenseExplainRowMixin, SelectableLabel):
    """MDI history row with command-explanation hover and selection popups."""

    highlighted_text = StringProperty("")
    plain_text = StringProperty("")
    highlight = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind_intellisense_hover()
        self.size_hint_y = None
        self.bind(width=self._sync_wrap_width, height=self._sync_wrap_width)
        self.apply_code_list_line_mode()

    def apply_code_list_line_mode(self, *_args):
        self._sync_wrap_width()
        self._sync_wrapped_height()

    def _sync_wrap_width(self, *_args):
        if code_list_line_shortens():
            self.shorten = True
            self.shorten_from = "right"
            self.valign = "middle"
            self.text_size = self.size
            return
        self.shorten = False
        self.valign = "top"
        self.text_size = (self.width, None)

    def _sync_wrapped_height(self, *_args):
        height = cached_code_list_row_height(self)
        if height is None:
            if code_list_line_shortens() or self.width < 1:
                height = code_list_row_min_height()
            else:
                self.texture_update()
                height = max(code_list_row_min_height(), self.texture_size[1])
        if self.height != height:
            self.height = height

    def refresh_view_attrs(self, rv, index, data):
        self._recycle_view = rv
        self.intellisense_on_recycle()
        result = super().refresh_view_attrs(rv, index, data)
        plain = data.get("text") or ""
        highlighted = data.get("highlighted_text") or ""
        color = data.get("color")
        self.plain_text = plain
        self.highlighted_text = highlighted
        self.highlight = bool(data.get("highlight", False))
        if color is not None:
            self.color = list(color)
        display = highlighted or plain
        if self.text != display:
            self.text = display
        self.apply_code_list_line_mode()
        return result

    def apply_selection(self, rv, index, is_selected):
        super().apply_selection(rv, index, is_selected)
        self.intellisense_on_selection(is_selected)

    def _show_context_menu(self, pos):
        hide_gcode_explain()
        super()._show_context_menu(pos)


Factory.register("Row", cls=Row)


def code_list_row_min_height():
    """Minimum height for a G-code or MDI history row."""
    return dp(20)


def gcode_code_label_width(list_width):
    """Width available for G-code text inside a list of ``list_width``."""
    return max(0.0, list_width - (dp(2) * 2 + dp(72) + dp(4)))


def cached_code_list_row_height(row):
    """Return the cached wrap height for a recycle-view row, if present."""
    rv = getattr(row, "_recycle_view", None)
    index = getattr(row, "index", None)
    rows = getattr(rv, "data", None) if rv is not None else None
    if not rows or index is None or index < 0 or index >= len(rows):
        return None
    return rows[index].get("height")


_code_list_measure_label = None


def measure_code_list_text_height(text, wrap_width):
    """Return the row height needed for ``text`` at ``wrap_width``."""
    min_height = code_list_row_min_height()
    if code_list_line_shortens() or wrap_width < 1 or not text:
        return min_height
    global _code_list_measure_label
    font_name = get_theme().font_code_list
    if _code_list_measure_label is None:
        _code_list_measure_label = CoreLabel(font_name=font_name, font_size=sp(15))
    label = _code_list_measure_label
    label.font_name = font_name
    label.text = text
    label.text_size = (None, None)
    label.refresh()
    texture = label.texture
    if texture is None:
        return min_height
    if texture.size[0] <= wrap_width:
        return max(min_height, texture.size[1])
    label.text_size = (wrap_width, None)
    label.refresh()
    texture = label.texture
    if texture is None:
        return min_height
    return max(min_height, texture.size[1])


def stamp_code_list_row_heights(rv, rows, *, gcode):
    """Write cached wrap heights onto recycle-view rows when the list width is known."""
    width = getattr(rv, "width", 0) or 0
    wrap_width = gcode_code_label_width(width) if gcode else width
    if wrap_width < 1:
        return rows
    for row in rows:
        row["height"] = measure_code_list_text_height(row.get("text") or "", wrap_width)
    return rows


CODE_LIST_REFLOW_DELAY = 0.2


class CodeListRV(RecycleView):
    """Recycle view that restamps wrap heights after a resize settles."""

    _code_list_is_gcode = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._code_list_reflow_pending = False
        self.bind(scroll_y=self._on_intel_scroll)
        self.bind(width=self._schedule_code_list_reflow)
        Window.bind(on_touch_up=self._flush_code_list_reflow)

    def _schedule_code_list_reflow(self, *_args):
        if not self.data:
            return
        self._code_list_reflow_pending = True
        Clock.unschedule(self._apply_code_list_reflow)
        Clock.schedule_once(self._apply_code_list_reflow, CODE_LIST_REFLOW_DELAY)

    def _flush_code_list_reflow(self, *_args):
        if not self._code_list_reflow_pending:
            return
        Clock.unschedule(self._apply_code_list_reflow)
        self._apply_code_list_reflow(0)

    def _apply_code_list_reflow(self, _dt):
        self._code_list_reflow_pending = False
        if not self.data:
            return
        rows = [dict(item) for item in self.data]
        stamp_code_list_row_heights(self, rows, gcode=self._code_list_is_gcode)
        self.data = rows

    def _on_intel_scroll(self, *_args):
        hide_gcode_explain()


class GCodeRow(IntellisenseExplainRowMixin, RecycleDataViewBehavior, BoxLayout):
    """Single row in GCodeRV: line number, optional resume-flag icon, gcode text."""

    index = None
    selected = BooleanProperty(False)
    selectable = BooleanProperty(True)
    line_no = NumericProperty(0)
    text = StringProperty("")
    highlighted_text = StringProperty("")
    color = ListProperty([1, 1, 1, 1])
    is_resume_line = BooleanProperty(False)
    touch_start_time = 0
    touch_start_pos = None
    _resume_bind_uids = None  # [txt_uid, cbx_uid] for unbind on recycle

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind_intellisense_hover()
        self.size_hint_y = None

    def on_kv_post(self, _base_widget):
        label = self._code_label()
        if label is not None:
            label.bind(width=self._sync_code_label_wrap, height=self._sync_code_label_wrap)
            self.apply_code_list_line_mode()

    def apply_code_list_line_mode(self, *_args):
        self._sync_code_label_wrap()
        self._sync_wrapped_height()

    def _sync_code_label_wrap(self, *_args):
        label = self._code_label()
        if label is None:
            return
        if code_list_line_shortens():
            label.shorten = True
            label.shorten_from = "right"
            label.valign = "middle"
            label.text_size = label.size
            return
        label.shorten = False
        label.valign = "top"
        label.text_size = (label.width, None)

    def _code_label(self):
        return self.ids.get("code_label") if getattr(self, "ids", None) else None

    def _sync_wrapped_height(self, *_args):
        height = cached_code_list_row_height(self)
        if height is None:
            label = self._code_label()
            if code_list_line_shortens() or label is None or label.width < 1:
                height = code_list_row_min_height()
            else:
                label.texture_update()
                height = max(code_list_row_min_height(), label.texture_size[1])
        if self.height != height:
            self.height = height

    def refresh_view_attrs(self, rv, index, data):
        self._recycle_view = rv
        self.index = index
        self.intellisense_on_recycle()
        # Unbind previous resume-line updates when recycled
        if self._resume_bind_uids:
            app = App.get_running_app()
            if hasattr(widget_session(self), "coord_popup") and widget_session(self).coord_popup:
                cp = widget_session(self).coord_popup
                if hasattr(cp, "txt_startline") and cp.txt_startline and self._resume_bind_uids[0]:
                    cp.txt_startline.unbind_uid("text", self._resume_bind_uids[0])
                if hasattr(cp, "cbx_startline") and cp.cbx_startline and self._resume_bind_uids[1]:
                    cp.cbx_startline.unbind_uid("active", self._resume_bind_uids[1])
            self._resume_bind_uids = None
        super().refresh_view_attrs(rv, index, data)
        # Markup is only needed for rows the recycle view actually shows.
        self.highlighted_text = self._markup_for_visible_line(data.get("text") or "")
        self.apply_code_list_line_mode()
        self._update_is_resume_line()
        # Bind so flag updates when user changes resume line in popup
        app = App.get_running_app()
        txt_uid = cbx_uid = None
        if hasattr(widget_session(self), "coord_popup") and widget_session(self).coord_popup:
            cp = widget_session(self).coord_popup
            if hasattr(cp, "txt_startline") and cp.txt_startline:
                txt_uid = cp.txt_startline.fbind("text", self._update_is_resume_line)
            if hasattr(cp, "cbx_startline") and cp.cbx_startline:
                cbx_uid = cp.cbx_startline.fbind("active", self._update_is_resume_line)
        self._resume_bind_uids = [txt_uid, cbx_uid]

    def _markup_for_visible_line(self, plain):
        """Highlight or escape one visible G-code row."""
        session = widget_session(self)
        if getattr(session, "gcode_highlight_enabled", False):
            return highlight_gcode_line(plain, gcode_syntax_colors(get_theme()))
        return escape_gcode_markup(plain)

    def _update_is_resume_line(self, *args):
        app = App.get_running_app()
        if not hasattr(widget_session(self), "coord_popup") or not widget_session(self).coord_popup:
            self.is_resume_line = False
            return
        cp = widget_session(self).coord_popup
        if (
            not hasattr(cp, "cbx_startline")
            or not cp.cbx_startline
            or not hasattr(cp, "txt_startline")
            or not cp.txt_startline
        ):
            self.is_resume_line = False
            return
        try:
            self.is_resume_line = bool(
                cp.cbx_startline.active and str(int(self.line_no)) == cp.txt_startline.text.strip()
            )
        except (ValueError, TypeError):
            self.is_resume_line = False

    def on_touch_down(self, touch):
        if super().on_touch_down(touch):
            return True
        if self.collide_point(*touch.pos) and self.selectable:
            self.touch_start_time = time.time()
            self.touch_start_pos = touch.pos
            if hasattr(touch, "button") and touch.button == "right":
                self._show_context_menu(touch.pos)
                return True
            if touch.is_double_tap:
                app = App.get_running_app()
                widget_session(self).manual_cmd.text = self.text.strip()
                Clock.schedule_once(widget_session(self).refocus_cmd)
            return self.parent.select_with_touch(self.index, touch)

    def on_touch_up(self, touch):
        if self.collide_point(*touch.pos) and self.selectable:
            if (
                self.touch_start_pos
                and time.time() - self.touch_start_time >= 0.5
                and abs(touch.pos[0] - self.touch_start_pos[0]) <= 10
                and abs(touch.pos[1] - self.touch_start_pos[1]) <= 10
            ):
                self._show_context_menu(touch.pos)
                return True
        return super().on_touch_up(touch)

    def _show_context_menu(self, pos):
        hide_gcode_explain()
        app = App.get_running_app()
        for child in widget_session(self).children:
            if isinstance(child, GCodeLineContextMenu):
                child.dismiss()
        current_page = app.session.curr_page
        actual_line_number = (current_page - 1) * MAX_LOAD_LINES + self.index + 1
        context_menu = GCodeLineContextMenu(actual_line_number)
        widget_session(self).add_widget(context_menu)
        self._position_context_menu(context_menu, pos)

    def _position_context_menu(self, context_menu, pos):
        app = App.get_running_app()
        window_pos = self.to_window(pos[0], pos[1])
        x = min(max(window_pos[0] + 5, 10), Window.width - context_menu.width - 10)
        y = min(max(window_pos[1] - context_menu.height - 5, 10), Window.height - context_menu.height - 10)
        context_menu.pos = (x, y)

    def apply_selection(self, rv, index, is_selected):
        self.selected = is_selected
        if not is_selected:
            Window.unbind(on_key_down=self.on_keyboard_down)
            self.intellisense_on_selection(False)
        else:
            Window.bind(on_key_down=self.on_keyboard_down)
            for key in rv.view_adapter.views:
                view = rv.view_adapter.views[key]
                if view and hasattr(view, "selected") and view.selected is not None:
                    view.selected = key == index
            self.intellisense_on_selection(True)
            Clock.schedule_once(lambda dt: self._update_3d_viewer_and_slider(selected_index=index), 0)

    def _update_3d_viewer_and_slider(self, selected_index=None):
        app = App.get_running_app()
        if hasattr(widget_session(self), "gcode_viewer") and widget_session(self).gcode_viewer:
            gcode_viewer = widget_session(self).gcode_viewer
            if not hasattr(gcode_viewer, "raw_linenumbers") or not gcode_viewer.raw_linenumbers:
                return
            if not hasattr(gcode_viewer, "lengths") or not gcode_viewer.lengths:
                return
            index = selected_index if selected_index is not None else self.index
            current_page = app.session.curr_page
            actual_line_number = (current_page - 1) * MAX_LOAD_LINES + index + 1
            widget_session(self)._skip_next_set_selected_line_from_callback = True
            try:
                widget_session(self).gcode_viewer.set_distance_by_lineidx(actual_line_number, 0.5)
            except (IndexError, AttributeError):
                pass
            if hasattr(widget_session(self), "gcode_play_slider") and widget_session(self).gcode_play_slider:
                distance = widget_session(self).gcode_viewer.get_distance_by_lineidx(actual_line_number, 0.5)
                total = widget_session(self).gcode_viewer_distance
                slider_value = (distance * 1000.0 / total) if total else 0.0
                Clock.schedule_once(
                    lambda dt: setattr(widget_session(self).gcode_play_slider, "value", slider_value), 0
                )

    def on_keyboard_down(self, instance, keyboard, keycode, text, modifiers):
        mod = "ctrl" if sys.platform == "win32" else "meta"
        if text == "c" and self.selected and mod in modifiers:
            Clipboard.copy(self.text.strip())
            return True
        return False


Factory.register("GCodeRow", cls=GCodeRow)


# -----------------------------------------------------------------------
# GCode Recycle View
# -----------------------------------------------------------------------
class GCodeRV(CodeListRV):
    data_length = 0
    scroll_time = 0
    old_selected_line = 0
    new_selected_line = 0
    _code_list_is_gcode = True

    def on_scroll_stop(self, touch):
        super().on_scroll_stop(touch)
        self.scroll_time = time.time()

    def set_selected_line(self, line):
        app = App.get_running_app()
        aiming_page = int(line / MAX_LOAD_LINES) + (0 if line % MAX_LOAD_LINES == 0 else 1)
        if aiming_page != app.session.curr_page:
            widget_session(self).load_page(aiming_page)
        line = line % MAX_LOAD_LINES
        if self.data_length > 0 and line < self.data_length:
            page_lines = len(self.view_adapter.views)
            self.new_selected_line = line - 1

            # Schedule all UI attribute updates for the next frame to avoid re-entry loops
            def update_selection_ui(dt):
                for key in self.view_adapter.views:
                    view = self.view_adapter.views[key]
                    if view and hasattr(view, "selected") and view.selected is not None:
                        view.selected = False
                new_line = self.view_adapter.get_visible_view(self.new_selected_line)
                if new_line:
                    new_line.selected = True
                    self.old_selected_line = self.new_selected_line
                if time.time() - self.scroll_time > 3:
                    scroll_value = Utils.translate(
                        line + 1, page_lines / 2 - 1, self.data_length - page_lines / 2 + 1, 1.0, 0.0
                    )
                    if scroll_value < 0:
                        scroll_value = 0
                    if scroll_value > 1:
                        scroll_value = 1
                    self.scroll_y = scroll_value

            Clock.schedule_once(update_selection_ui, 0)


# -----------------------------------------------------------------------
# Manual Recycle View
# -----------------------------------------------------------------------
class ManualRV(CodeListRV):
    pass


class TopBar(BoxLayout):
    pass


class BottomBar(BoxLayout):
    pass


# -----------------------------------------------------------------------
class Content(ScreenManager):
    pass


# Declare both screens
class FilePage(Screen):
    pass


class ControlPage(Screen):
    pass


class SettingPage(Screen):
    pass


# -----------------------------------------------------------------------
class CMDManager(ScreenManager):
    pass


class GCodeCMDPage(Screen):
    pass


class ManualCMDPage(Screen):
    pass


def remap_mdi_entry(entry, theme):
    """Copy an MDI row, moving any stored theme color onto ``theme``'s current palette."""
    updated = dict(entry)
    for key in ("color", "original_color"):
        value = updated.get(key)
        if not value:
            continue
        mapped = theme.remap_color(value)
        if mapped is not None:
            updated[key] = list(mapped)
    return updated


class MachineSession(RelativeLayout):
    holding = 0
    pausing = 0
    waiting = 0
    tooling = 0
    comms_waiting = 0

    stop = threading.Event()
    load_event = threading.Event()
    machine_detector = MachineDetector()
    file_popup = ObjectProperty()
    coord_popup = ObjectProperty()
    diagnose_popup = ObjectProperty()
    config_popup = ObjectProperty()
    x_drop_down = ObjectProperty()
    y_drop_down = ObjectProperty()
    z_drop_down = ObjectProperty()
    a_drop_down = ObjectProperty()
    coordinate_system_drop_down = ObjectProperty()

    feed_drop_down = ObjectProperty()
    spindle_drop_down = ObjectProperty()
    tool_drop_down = ObjectProperty()
    laser_drop_down = ObjectProperty()
    func_drop_down = ObjectProperty()
    status_drop_down = ObjectProperty()

    operation_drop_down = ObjectProperty()
    gcode_viewer_display_drop_down = ObjectProperty()

    confirm_popup = ObjectProperty()
    unlock_popup = ObjectProperty()
    message_popup = ObjectProperty()
    reconnection_popup = ObjectProperty()
    progress_popup = ObjectProperty()
    input_popup = ObjectProperty()
    manual_wifi_popup = ObjectProperty()
    show_advanced_jog_controls = BooleanProperty(False)
    keyboard_jog_control = BooleanProperty(False)
    pendant_jog_control = BooleanProperty(False)

    gcode_viewer = ObjectProperty()
    gcode_playing = BooleanProperty(False)
    gcode_cannot_visualise = BooleanProperty(False)

    graph_chart = ObjectProperty()
    camera_pane_open = BooleanProperty(False)
    graph_pane_open = BooleanProperty(False)
    graph_updates_paused = BooleanProperty(False)
    graph_line1_metric = StringProperty(GRAPH_METRIC_DEFAULT_LINE1)
    graph_line2_metric = StringProperty(GRAPH_METRIC_DEFAULT_LINE2)
    graph_time_range = NumericProperty(GRAPH_DEFAULT_TIME_RANGE)
    graph_granularity = NumericProperty(GRAPH_DEFAULT_GRANULARITY)

    probing_popup = ObjectProperty()
    coord_config = {}

    progress_info = StringProperty()
    selected_file_line_count = NumericProperty(0)

    test_line = NumericProperty(1)

    config_loaded = False
    config_loading = False

    uploading = False
    uploading_size = 0
    uploading_file = ""

    downloading = False
    downloading_size = 0
    downloading_file = ""
    downloading_config = False

    setting_list = {}
    setting_type_list = {}
    setting_default_list = {}
    setting_change_list = {}

    gcode_viewer_distance = 0

    alarm_triggered = False
    tool_triggered = False
    _playback_event_active = False
    _playback_link_lost = False

    used_tools = ListProperty()
    upcoming_tool = 0
    file_has_ocodes = False
    tool_change_markers = []
    tool_table = {}
    cam_metadata = None
    document_unit = "mm"

    # Path visibility filters for the G-code viewer color-scheme panel.
    path_show_rapid = True
    path_show_feed = True
    path_speed_bits = VISIBILITY_ALL_BUCKET_BITS
    path_z_bits = VISIBILITY_ALL_BUCKET_BITS

    # Custom property to monitor CNC light state
    light_state = LightProperty(False)

    played_lines = 0
    _remaining_anchor_sec = 0.0
    _remaining_anchor_time = 0.0
    _progress_smooth_clock = None

    show_update = True
    instantFSoverride = True
    fw_version = ""
    fw_version_checking = False
    backing_up_config = False

    filetype_support = "nc"
    filetype = ""

    fileCompressionBlocks = 0  # 文件压缩后的块数
    decompercent = 0  # carvera解压压缩文件的块数
    decompercentlast = 0  # carvera解压压缩文件的块数
    decompstatus = False
    decomptime = 0

    ctl_version = ""

    common_local_dir_list = []
    recent_local_dir_list = []
    recent_remote_dir_list = []
    sd_videos_available = False
    _sd_videos_probe_inflight = False
    # Folder the UI was waiting on when a background /sd probe started.
    # None means the probe is the listing itself, so finish treats it normally.
    _sd_videos_probe_keep = None

    lines = []

    load_canceled = False

    control_list = {
        # 'control_name: [update_time, value]'
        "feedrate_scale": [0.0, 100],
        "spindle_scale": [0.0, 100],
        "vacuum_mode": [0.0, 0],
        "extout_mode": [0.0, 0],
        "autoblow_mode": [0.0, 0],
        "autobedclean_mode": [0.0, 0],
        "ionizer_mode": [0.0, 0],
        "timelapse_record": [0.0, 0],
        "laser_mode": [0.0, 0],
        "laser_scale": [0.0, 100],
        "laser_test": [0.0, 0],
        "spindle_switch": [0.0, 0],
        "spindle_slider": [0.0, 0],
        "spindlefan_slider": [0.0, 0],
        "vacuum_slider": [0.0, 0],
        "laser_switch": [0.0, 0],
        "laser_slider": [0.0, 0],
        "light_switch": [0.0, 0],
        "ext_control": [0.0, 0],
        "tool_sensor_switch": [0.0, 0],
        "air_switch": [0.0, 0],
        "wp_charge_switch": [0.0, 0],
    }

    status_index = 0
    past_machine_addr = None
    mdi_auto_correct_case = True
    allow_mdi_while_machine_running = "0"
    allow_jogging_while_machine_running = "1"
    allow_jogging_while_spindle_on = "0"
    _selected_file_machine_key = None
    _last_loaded_file_key = None  # used to track if a different file is selected

    # Machine state lives here. Kv follows app.session, which points at the visible one.
    state = StringProperty(NOT_CONNECTED)
    playing = BooleanProperty(False)
    spindle_or_laser_is_on = BooleanProperty(False)
    jog_controls_enabled = BooleanProperty(False)
    has_4axis = BooleanProperty(False)
    has_off_axis_y = BooleanProperty(False)
    has_atc = BooleanProperty(False)
    has_anchor2 = BooleanProperty(True)
    lasering = BooleanProperty(False)
    show_gcode_ctl_bar = BooleanProperty(False)
    fw_has_update = BooleanProperty(False)
    selected_local_filename = StringProperty("")
    selected_remote_filename = StringProperty("")
    tool = NumericProperty(-1)
    curr_page = NumericProperty(1)
    total_pages = NumericProperty(1)
    loading_page = BooleanProperty(False)
    model = StringProperty("")
    is_community_firmware = BooleanProperty(False)
    supports_camera = BooleanProperty(False)
    camera_streaming = BooleanProperty(False)
    camera_reconnecting = BooleanProperty(False)
    sd_videos_available = BooleanProperty(False)
    timelapse_recording = BooleanProperty(False)
    timelapse_status = BooleanProperty(False)
    timelapse_status_text = StringProperty("")
    camera_brightness = NumericProperty(ADJUST_DEFAULT)
    camera_contrast = NumericProperty(ADJUST_DEFAULT)
    camera_gamma = NumericProperty(ADJUST_DEFAULT)
    camera_resolution = NumericProperty(DEFAULT_RESOLUTION)
    supports_auto_ext_out = BooleanProperty(False)
    fw_version_digitized = NumericProperty(0)
    mdi_data = ListProperty([])
    code_list_line_mode = StringProperty("wrap")
    jog_mode_text = StringProperty(tr._("Jog Mode:Step"))
    jog_speed_text = StringProperty(tr._("Jog Speed:Max"))
    jog_keyboard_enable = StringProperty("normal")
    jog_pendant_enable = StringProperty("normal")
    jog_pendant_text = StringProperty(tr._("No Pendant"))

    def _isolate_shared_state(self):
        """Give this connection its own copies of the mutable class attributes.

        A second ``MachineSession`` would otherwise share feed overrides, the
        discovery socket, and the remote-folder list with the first.
        """
        template = type(self).control_list
        self.control_list = {key: list(value) for key, value in template.items()}
        self.machine_detector = MachineDetector()
        self.recent_remote_dir_list = []
        self.recent_local_dir_list = []
        self.common_local_dir_list = []
        self.setting_change_list = {}
        self.lines = []
        self.tool_table = {}
        self.tool_change_markers = []

    def __init__(self, ctl_version, connection_host=None, primary=True):
        self.connection_host = connection_host
        self.primary_session = primary
        # Status popups belong to the tab on screen. State itself stays on this object.
        self._foreground = primary or connection_host is None
        self._cnc_vars = new_session_vars()
        self._isolate_shared_state()
        self.machine_model = ""
        self._community_firmware = False
        self._firmware_published = False
        # Per connection. The class-level events would stop every session at once.
        self.stop = threading.Event()
        self.load_event = threading.Event()
        bind_cnc_vars(self._cnc_vars)
        app = App.get_running_app()
        if app is not None and (primary or getattr(app, "session", None) is None):
            app.session = self
        super().__init__()
        Window.bind(size=self._sync_control_layout)
        self._sync_control_layout()

        if connection_host is None:
            Window.bind(on_request_close=self.on_request_close)

        self.temp_dir = tempfile.mkdtemp()
        self.ctl_version = ctl_version
        self.file_popup = FileBrowserPopup()
        self._pending_machine_thumb = None
        self._update_snapshot = None
        self._update_check_running = False
        self._uploading_firmware = False
        self._firmware_delete_after = None
        self._firmware_download_cancel = None
        self._esp_ota_cancel = None
        self._esp_ota_conn = None

        self.cnc = CNC()
        self.wcs_names = self.cnc.getWCSNames()
        self.controller = Controller(
            self.cnc, self.execCallback, Config.getboolean("carvera", "log_sent_receive", fallback=False)
        )
        self.controller._cnc_vars = self._cnc_vars
        self.controller.session = self
        # Set up reconnection callbacks
        self.controller.set_reconnection_callbacks(
            self.attempt_reconnect, self.on_reconnect_failed, self.on_reconnect_success
        )
        self.controller.wcs_table_callback = self.on_wcs_table
        # Fill basic global variables
        CNC.vars["state"] = NOT_CONNECTED
        CNC.vars["color"] = machine_state_color(NOT_CONNECTED)

        self.coord_config = {
            "origin": {"anchor": 1, "x_offset": 0.0, "y_offset": 0.0},
            "margin": {"active": False},
            "zprobe": {"active": False, **load_zprobe_settings()},
            "leveling": {
                "active": False,
                "x_points": 5,
                "y_points": 5,
                "height": 5,
                "xn_offset": 0.0,
                "xp_offset": 0.0,
                "yn_offset": 0.0,
                "yp_offset": 0.0,
            },
        }
        self.update_coord_config()
        self.coord_popup = CoordPopup(self.coord_config)
        self.bind(gcode_cannot_visualise=self._update_startline_checkbox_disabled)
        self._update_startline_checkbox_disabled()
        self.xyz_probe_popup = XYZProbePopup()
        self.pairing_popup = PairingPopup()
        self.upgrade_popup = UpgradePopup()
        self.pick_file_popup = None
        self.language_popup = LanguagePopup()
        self.language_popup.sp_language.values = translation.LANGS.values()
        self.language_popup.sp_language.text = "English"
        for lang_key in translation.LANGS:
            if lang_key == translation.tr.lang:
                self.language_popup.sp_language.text = translation.LANGS[lang_key]
                break

        self.diagnose_popup = DiagnosePopup()

        self.x_drop_down = XDropDown()
        self.y_drop_down = YDropDown()
        self.z_drop_down = ZDropDown()
        self.a_drop_down = ADropDown()
        self.coordinate_system_drop_down = CoordinateSystemDropDown()
        self.feed_drop_down = FeedDropDown()
        self.spindle_drop_down = SpindleDropDown()
        self.tool_drop_down = ToolDropDown()
        self.laser_drop_down = LaserDropDown()
        self.func_drop_down = FuncDropDown()
        self.help_drop_down = DropDown(auto_width=False, width=dp(200))
        self.status_drop_down = StatusDropDown()
        self.operation_drop_down = OperationDropDown()
        self.gcode_viewer_display_drop_down = GcodeViewerDisplayDropDown()
        self.jog_speed_drop_down = JogSpeedDropDown(self.controller)

        self.confirm_popup = ConfirmPopup()
        self.unlock_popup = UnlockPopup()
        self.message_popup = MessagePopup()
        self.select_probe_popup = SelectAndCalibrateProbePopup()
        self.reconnection_popup = ReconnectionPopup()
        self.progress_popup = ProgressPopup()
        self.batch_progress_popup = BatchProgressPopup()
        self._batch_kind = None
        self._batch_upload = False
        self._batch_files = []
        self._batch_index = 0
        self._batch_completed_bytes = 0
        self._batch_total_bytes = 0
        self._batch_stop = False
        self._batch_file_active = False
        self._batch_upload_settled = False
        self._batch_settled_index = None
        self._pending_uploads = []
        self._remote_deleted_paths = []
        self.input_popup = InputPopup()
        self.manual_wifi_popup = ManualWifiPopup()
        self.file_browser_editor_popup = FileBrowserEditorPopup()
        self._machine_editor_original_remote = ""
        self._machine_editor_was_loaded = False
        self._local_editor_original_path = ""
        self._upload_remote_path_override = None

        self.probing_popup = ProbingPopup(self.controller)
        self.cmm_workbench_popup = None
        self.facing_popup = FacingWizardPopup()
        self.stock_settings_popup = StockSettingsPopup()
        self.file_sim_info_popup = FileSimInfoPopup()
        self.bed_settings_popup = BedSettingsPopup()
        self.adv_calibrate_popup = AdvCalibratePopup()
        self.tool_comp_popup = ToolCompPopup()
        self.wcs_settings_popup = WCSSettingsPopup(self.controller, self.wcs_names)
        self.set_rotation_popup = SetRotationPopup(self.controller, self.cnc)
        self.comports_drop_down = DropDown(auto_width=False, width="250dp")
        self.wifi_conn_drop_down = DropDown(auto_width=False, width="250dp")

        self.wifi_ap_drop_down = DropDown(auto_width=False, width="300dp")
        self.wifi_ap_drop_down.bind(on_select=lambda instance, x: self.connWIFI(x))
        self.wifi_ap_status_bar = None

        self.local_dir_drop_down = DropDown(auto_width=False, width="190dp")
        self.local_dir_drop_down.bind(on_select=lambda instance, x: self.file_popup.list_device_dir(x))

        self.remote_dir_drop_down = DropDown(auto_width=False, width="190dp")
        self.remote_dir_drop_down.bind(on_select=lambda instance, x: self.file_popup.list_machine_dir(x))

        # init gcode viewer
        self.gcode_viewer = GCodeViewer()
        self.gcode_viewer.high_precision_time_estimate = Config.getboolean(
            "carvera", "high_precision_remaining_time_estimate", fallback=True
        )
        self.gcode_viewer_container.add_widget(self.gcode_viewer)
        self.gcode_viewer.set_frame_callback(self.gcode_play_call_back)
        self.gcode_viewer.set_play_over_callback(self.gcode_play_over_call_back)
        self.gcode_viewer.set_error_popup_callback(self._on_gcode_cannot_visualise)
        self.gcode_viewer.time_estimate_progress_callback = self._on_time_estimate_progress
        self.gcode_viewer.bind(sim_progress=self._on_viewer_sim_progress)
        self.gcode_viewer.bind(sim_checkpoints=self._on_viewer_sim_checkpoints)
        self.gcode_viewer.bind(sim_hud_text=self._on_viewer_sim_hud_text)
        self.gcode_viewer.bind(sim_hud_visible=self._on_viewer_sim_hud_visible)
        self.gcode_viewer.bind(sim_carving=self._on_viewer_sim_carving)
        self.gcode_viewer.bind(sim_view=self._on_viewer_sim_view)
        self._on_viewer_sim_hud_text(self.gcode_viewer, self.gcode_viewer.sim_hud_text)
        self._on_viewer_sim_hud_visible(self.gcode_viewer, self.gcode_viewer.sim_hud_visible)
        self._on_viewer_sim_carving(self.gcode_viewer, self.gcode_viewer.sim_carving)
        self._on_viewer_sim_view(self.gcode_viewer, self.gcode_viewer.sim_view)
        self.gcode_viewer_display_drop_down.show_grid = self.gcode_viewer.is_grid_visible()
        self.gcode_viewer_display_drop_down.show_ghost = self.gcode_viewer.is_path_ghosted()
        self.gcode_viewer.bind(stock_visible=self._on_viewer_stock_visible)
        self._on_viewer_stock_visible(self.gcode_viewer, self.gcode_viewer.stock_visible)
        self.gcode_viewer.bind(bed_visible=self._on_viewer_bed_visible)
        self._on_viewer_bed_visible(self.gcode_viewer, self.gcode_viewer.bed_visible)
        self.path_hidden_tools = set()

        # init camera live view
        self.camera_checked = False
        self.camera_probe = 0
        self.camera_stream = Z1Camera(
            on_frame=self._show_camera_frame,
            on_streaming=self._set_camera_streaming,
            on_reconnecting=self._set_camera_reconnecting,
        )
        self._dock_restore_camera = False
        self._dock_restore_graph = False
        self._dock_layout_updating = False
        self.ids.bottom_dock.bind(collapsed=self._on_bottom_dock_collapsed)
        self.ids.bottom_dock.bind(pos=self._update_dock_toggle_buttons, size=self._update_dock_toggle_buttons)
        self.ids.float_layout.bind(pos=self._update_dock_toggle_buttons, size=self._update_dock_toggle_buttons)
        self.ids.bottom_dock_body.bind(width=self._update_graph_pane_max_size)
        self.bind(camera_pane_open=self._update_dock_toggle_buttons, graph_pane_open=self._update_dock_toggle_buttons)
        self.bind(supports_camera=self._update_dock_toggle_buttons)
        self.ids.bottom_dock.collapse()
        Clock.schedule_once(lambda dt: self._update_dock_toggle_buttons(), 0)

        # init graph chart
        self._restore_graph_options()
        self._graph_samples = self._make_graph_samples()
        self._init_graph_chart()
        self._stop_graph_theme = watch_theme(self._apply_graph_theme)
        self._graph_clock = Clock.schedule_interval(self._update_graph_chart, self.graph_granularity)
        Clock.schedule_once(lambda dt: self._render_graph_chart(), 0)

        # init settings
        self.config = ConfigParser()
        self.config_popup = ConfigPopup()
        self.config_loaded = False
        self.config_loading = False
        self._config_apply_failed = False
        self._config_download_failures = 0
        self.setting_list = {}
        self.setting_type_list = {}
        self.setting_default_list = {}
        self.machine_config_data = None
        self.machine_config_data_model = None
        self.machine_settings_model = None
        self.controller_setting_change_list = {}
        self._app_settings_loaded = False
        # Settings panels are shared configuration. Building them again for every
        # extra connection freezes the window, so only the first one does it now.
        if primary:
            self._load_app_settings_panels()
        else:
            self._update_macro_button_text()
        _open_config = self.config_popup.open

        def open_config(*args, **kwargs):
            self._load_app_settings_panels()
            return _open_config(*args, **kwargs)

        self.config_popup.open = open_config
        self.shortcut_manager = ShortcutManager(self)
        if primary:
            self.shortcut_manager.install()

        self.usb_event = lambda instance, device_path: self.openUSB(device_path)
        self.wifi_event = lambda instance, x: self.openWIFI(x)

        self.heartbeat_time = 0
        self.machine_metadata_query_time = 0
        self.file_just_loaded = False
        self.last_connection_method = Config.get("carvera", "last_connection_method", fallback="") or ""

        self.fill_remote_dir_callback = None
        self.fill_remote_dir_callback_path = None
        self._machine_ls_lock = threading.Lock()
        self._machine_ls_wanted_path = None
        self._machine_ls_sent_path = None

        self.instantFSoverride = Config.get("carvera", "instantFSoverride") == "1"

        self.show_update = Config.get("carvera", "show_update") == "1"
        if self.show_update:
            self.check_for_updates()

        if Config.has_option("carvera", "address"):
            self.past_machine_addr = Config.get("carvera", "address")

        if Config.has_option("carvera", "mdi_auto_correct_case"):
            self.mdi_auto_correct_case = Config.get("carvera", "mdi_auto_correct_case") == "1"

        if Config.has_option("carvera", "allow_mdi_while_machine_running"):
            self.allow_mdi_while_machine_running = Config.get("carvera", "allow_mdi_while_machine_running")

        if Config.has_option("carvera", "allow_jogging_while_machine_running"):
            self.allow_jogging_while_machine_running = Config.get("carvera", "allow_jogging_while_machine_running")

        if Config.has_option("carvera", "allow_jogging_while_spindle_on"):
            self.allow_jogging_while_spindle_on = Config.get("carvera", "allow_jogging_while_spindle_on")

        self._bind_jog_control_deps()

        # Setup pendant. A background connection takes the pendant when its tab is shown.
        self.refresh_pendant_settings()
        if primary:
            self.setup_pendant()

        if Config.has_option("carvera", "tooltip_delay"):
            delay_value = Config.getfloat("carvera", "tooltip_delay")
            App.get_running_app().tooltip_delay = delay_value if delay_value >= 0 else 0.5

        if Config.has_option("carvera", "show_tooltips"):
            default_show_tooltips = Config.get("carvera", "show_tooltips") != "0"
            App.get_running_app().show_tooltips = default_show_tooltips

        if Config.has_option("carvera", "invert_y_axis_jogging"):
            App.get_running_app().invert_y_axis_jogging = Config.get("carvera", "invert_y_axis_jogging") == "1"

        self._load_code_list_line_mode()
        self._load_gcode_highlight_settings()
        self._stop_syntax_theme = watch_theme(self._refresh_syntax_highlighting)
        self._load_playbar_tool_change_marker_settings()
        if self.wpb_play:
            self.wpb_play.marker_tooltip_provider = self._playbar_tool_change_tooltip

        # blink timer
        Clock.schedule_interval(self.blink_state, 0.5)
        # status switch timer
        Clock.schedule_interval(self.switch_status, 8)
        # model metadata check timer
        Clock.schedule_interval(self.check_model_metadata, 10)

        self.has_onscreen_keyboard = False
        if sys.platform == "ios":
            self.has_onscreen_keyboard = True

        #
        threading.Thread(target=self.monitorSerial, daemon=True).start()

        # Auto-connect on startup only when auto-reconnect is enabled.
        # Extra connections are opened by the user, not by another startup reconnect.
        if primary and Config.getboolean("carvera", "auto_reconnect_enabled", fallback=True):
            Clock.schedule_once(lambda dt: self.reconnect_last_connection(quiet=True, for_app_launch=True))

        self._suppress_reconnect_popup = False
        self.tutorial = Tutorial(self)
        if primary:
            self.tutorial.schedule_if_needed()

    def _sync_control_layout(self, *_args):
        """Stack the jog pads above the actions when the window is narrow.

        The control page scrolls when it is shorter than the buttons, so a
        short window cannot push them outside the screen.
        """
        from carveracontroller.ui.common.compact import is_compact_width

        if "jog_pad" not in self.ids:
            return
        compact = is_compact_width(Window.width)
        app = App.get_running_app()
        if app is not None:
            app.control_compact = compact
        self._place_control_widgets(compact)

    def _place_control_widgets(self, compact):
        jog = self.ids.jog_pad
        actions = self.ids.action_column
        az = self.ids.az_jog_pad
        wide = self.ids.wide_row
        pads = self.ids.pad_row
        stack = self.ids.compact_stack
        if compact:
            self._move_widget(jog, pads)
            self._move_widget(az, pads)
            self._move_widget(actions, stack)
            return
        self._move_widget(jog, wide)
        self._move_widget(actions, wide)
        self._move_widget(az, wide)

    @staticmethod
    def _move_widget(widget, parent):
        if widget.parent is parent:
            return
        if widget.parent is not None:
            widget.parent.remove_widget(widget)
        parent.add_widget(widget)

    def _load_playbar_tool_change_marker_settings(self):
        """Read playback bar tool-change marker visibility from config."""
        raw_enabled = (
            Config.get("carvera", "show_playbar_tool_change_markers")
            if Config.has_option("carvera", "show_playbar_tool_change_markers")
            else "1"
        )
        self.show_playbar_tool_change_markers = raw_enabled not in ("0", "false", "False")

    def _load_code_list_line_mode(self):
        """Read G-code and MDI line display mode into a cached attribute."""
        self.code_list_line_mode = configured_code_list_line_mode()

    def _refresh_code_list_line_mode(self):
        """Apply the current wrap or shorten mode to the G-code and MDI lists."""
        for rv in (getattr(self, "gcode_rv", None), getattr(self, "manual_rv", None)):
            if rv is None:
                continue
            apply = getattr(rv, "_apply_code_list_reflow", None)
            if apply is not None:
                apply(0)
            views = getattr(getattr(rv, "view_adapter", None), "views", None) or {}
            for view in views.values():
                apply_mode = getattr(view, "apply_code_list_line_mode", None)
                if apply_mode is not None:
                    apply_mode()

    def _load_gcode_highlight_settings(self):
        """Read gcode highlighting config into cached attributes."""
        raw_enabled = (
            Config.get("carvera", "gcode_highlight_enabled")
            if Config.has_option("carvera", "gcode_highlight_enabled")
            else "1"
        )
        self.gcode_highlight_enabled = raw_enabled not in ("0", "false", "False")

    def _refresh_syntax_highlighting(self, _theme=None):
        """Reload g-code and MDI markup when theme syntax colors change."""
        app = App.get_running_app()
        if app is None:
            return
        if getattr(self, "lines", None) and hasattr(self, "gcode_rv") and self.gcode_rv.data:
            self.load_page(self.curr_page)
        manual = getattr(self, "manual_rv", None)
        if manual is not None and manual.data:
            rows = [self._format_mdi_entry(entry) for entry in manual.data]
            stamp_code_list_row_heights(manual, rows, gcode=False)
            manual.data = rows
        editor_popup = getattr(self, "file_browser_editor_popup", None)
        if editor_popup is not None:
            editor_popup.refresh_highlighting()

    def on_request_close(self, *args):
        self.shutdown_session(save_window=True)
        return False  # Allow the window to close

    def shutdown_session(self, save_window=True):
        """Close this connection and release the resources it owns."""
        if getattr(self, "_pcb_run", None):
            self._finish_pcb_review(self._pcb_run)
        stop_syntax = getattr(self, "_stop_syntax_theme", None)
        if stop_syntax is not None:
            stop_syntax()
            self._stop_syntax_theme = None
        stop_graph = getattr(self, "_stop_graph_theme", None)
        if stop_graph is not None:
            stop_graph()
            self._stop_graph_theme = None
        for clock_name in ("_graph_clock", "_progress_smooth_clock"):
            clock = getattr(self, clock_name, None)
            if clock is not None:
                clock.cancel()
                setattr(self, clock_name, None)
        shortcut_manager = getattr(self, "shortcut_manager", None)
        if shortcut_manager is not None:
            shortcut_manager.uninstall()

        temp_dir = getattr(self, "temp_dir", None)
        if temp_dir:
            try:
                shutil.rmtree(temp_dir)
            except Exception as e:
                logger.error(f"Error cleaning up temporary directory: {e}")
            self.temp_dir = None

        pendant = getattr(self, "pendant", None)
        if pendant is not None:
            try:
                pendant.close()
            except Exception as e:
                logger.error(f"Error closing pendant: {e}")
            self.pendant = None

        try:
            if getattr(self, "controller", None) is not None:
                self.controller.close_manual()
        except Exception as e:
            logger.error(f"Error closing machine connection: {e}")

        self.stop_run()
        for callback_name in ("blink_state", "switch_status", "check_model_metadata"):
            callback = getattr(self, callback_name, None)
            if callback is not None:
                Clock.unschedule(callback)

        if not save_window:
            return
        # Save the last window size.
        # Seems that kivvy uses the window size before dpi scaling in the config,
        # but after dp scaling in Window.size
        config_write_many(
            {
                "graphics": {
                    "width": str(int(Window.size[0] / Metrics.dp)),
                    "height": str(int(Window.size[1] / Metrics.dp)),
                }
            }
        )

    def _load_app_settings_panels(self):
        if self._app_settings_loaded:
            return
        self._app_settings_loaded = True
        self.load_controller_config()
        self.load_theme_config()
        self.load_keyboard_shortcuts_config()
        self.load_gcode_viewer_config()
        self.load_file_browser_config()
        self.load_pendant_config()

    def load_controller_config(self):
        config_def_file = os.path.join(os.path.dirname(__file__), "controller_config.json")
        with open(config_def_file) as file:
            controller_config_definition = json.load(file)
        controller_config = []

        # Set default controller config values
        for setting in controller_config_definition:
            # Some settings (e.g. shell-based playback event commands) only make sense on
            # certain platforms - the OS sandbox on iOS/Android blocks spawning
            # processes, so hide those entries there rather than offer a control
            # that silently does nothing.
            platforms = setting.pop("platforms", None)
            if platforms is not None and kivy_platform not in platforms:
                continue
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            controller_config.append(setting)

        raw_limit = Config.get("carvera", CONFIG_HISTORY_LIMIT_KEY)
        limit = normalize_history_limit(raw_limit)
        if raw_limit != str(limit):
            Config.set("carvera", CONFIG_HISTORY_LIMIT_KEY, str(limit))
        app = App.get_running_app()
        if app is not None and getattr(app, "config_history", None) is None:
            history = ConfigHistory(os.environ.get("APP_USER_DATA_DIR") or app.user_data_dir)
            app.config_history = history
            try:
                history.set_limit(limit)
            except OSError:
                logger.exception("Could not prune machine config history on startup")

        self.config_popup.settings_panel.add_json_panel(tr._("Controller"), Config, data=json.dumps(controller_config))

        self._update_macro_button_text()

    def load_theme_config(self):
        config_def_file = os.path.join(os.path.dirname(__file__), "ui", "themes", "config.json")
        with open(config_def_file) as file:
            theme_config_definition = json.load(file)
        theme_config = []
        for setting in theme_config_definition:
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            theme_config.append(setting)
        self.config_popup.settings_panel.add_json_panel(tr._("Theme"), Config, data=json.dumps(theme_config))

    def load_keyboard_shortcuts_config(self):
        config_def_file = os.path.join(
            os.path.dirname(__file__), "addons", "keyboard_shortcuts", "keyboard_shortcuts_config.json"
        )
        with open(config_def_file) as file:
            shortcut_config_definition = json.load(file)
        shortcut_config = []
        for setting in shortcut_config_definition:
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            shortcut_config.append(setting)
        ShortcutManager.seed_config_if_uninitialized()
        self.config_popup.settings_panel.add_json_panel(
            tr._("Keyboard Shortcuts"), Config, data=json.dumps(shortcut_config)
        )

    def load_gcode_viewer_config(self):
        config_def_file = os.path.join(os.path.dirname(__file__), "gcode_viewer_config.json")
        try:
            with open(config_def_file) as file:
                gcode_viewer_config_definition = json.load(file)
        except Exception as e:
            logger.error(f"Failed to load gcode_viewer_config.json: {e}")
            return
        gcode_viewer_config = []

        for setting in gcode_viewer_config_definition:
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            gcode_viewer_config.append(setting)

        self.config_popup.settings_panel.add_json_panel(
            tr._("G-Code Viewer"), Config, data=json.dumps(gcode_viewer_config)
        )

    def load_file_browser_config(self):
        config_def_file = os.path.join(os.path.dirname(__file__), "ui", "file_browser", "config.json")
        try:
            with open(config_def_file) as file:
                file_browser_config_definition = json.load(file)
        except Exception as e:
            logger.error(f"Failed to load file browser config.json: {e}")
            return
        file_browser_config = []
        for setting in file_browser_config_definition:
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            file_browser_config.append(setting)
        if Config.has_option("carvera", "file_browser_thumbnail_cache_size"):
            raw_size = Config.get("carvera", "file_browser_thumbnail_cache_size")
            clamped_size = str(clamp_thumbnail_cache_size(raw_size))
            if raw_size != clamped_size:
                Config.set("carvera", "file_browser_thumbnail_cache_size", clamped_size)
        self.config_popup.settings_panel.add_json_panel(
            tr._("File browser"), Config, data=json.dumps(file_browser_config)
        )

    def load_pendant_config(self):
        config_def_file = os.path.join(os.path.dirname(__file__), "pendant_config.json")
        with open(config_def_file) as file:
            pendant_config_definition = json.load(file)
        pendant_config = []
        pendant_types_map = {}

        for setting in pendant_config_definition:
            if "default" in setting:
                Config.setdefault(setting["section"], setting["key"], setting["default"])
                setting.pop("default", None)
            if "pendant_types" in setting:
                pendant_types_map[setting["key"]] = setting.pop("pendant_types")
            pendant_config.append(setting)

        SettingPendantSelector.pendant_types_map = pendant_types_map
        self.config_popup.settings_panel.add_json_panel(tr._("Pendant"), Config, data=json.dumps(pendant_config))

    def _update_macro_button_text(self):
        for macro_config_key in ["touch_macro_1", "touch_macro_2", "touch_macro_3"]:
            macro_value = Config.get("carvera", macro_config_key)
            if macro_value:
                logger.debug(f"{macro_config_key} set to: {macro_value=}")
                macro_name = json.loads(macro_value).get("name", False)
                if macro_name:
                    self.ids[
                        macro_config_key + "_btn"
                    ].text = macro_name  # the button ids for the macro UI buttons are suffixed with _btn

    def run_macro(self, macro_id: int) -> None:
        macro_key = f"touch_macro_{macro_id}"
        macro_value = Config.get("carvera", macro_key)

        if not macro_value:
            logger.warning(f"No macro defined for ID {macro_id}")
            return

        macro_value = json.loads(macro_value)

        if not macro_value.get("gcode"):
            Clock.schedule_once(
                partial(self.loadError, tr._("No Macro defined. Configure one in Settings-> Controller")), 0
            )

        try:
            lines = macro_value.get("gcode", "").splitlines()
            for l in lines:
                l = l.strip()
                if l == "":
                    continue
                self.controller.sendGCode(l)
        except Exception as e:
            logger.error(f"Failed to run macro {macro_id}: {e}")

    def open_url(self, url):
        if url:
            webbrowser.open(url, new=2)

    def open_fw_upload(self):
        self.file_popup.open_for_firmware()

    def open_online_docs(self):
        webbrowser.open(resolve_documentation_url("https://carvera-community.gitbook.io/docs/controller/"))

    def open_help_menu(self, button):
        menu = self.help_drop_down
        menu.clear_widgets()
        documentation = Button(text=tr._("Documentation"), size_hint_y=None, height=dp(40))
        documentation.bind(on_release=self._open_docs_from_help_menu)
        getting_started = Button(text=tr._("Guided tour"), size_hint_y=None, height=dp(40))
        getting_started.bind(on_release=self._open_tour_from_help_menu)
        # The first widget added is placed at the top.
        menu.add_widget(documentation)
        menu.add_widget(getting_started)
        menu.open(button)

    def _open_docs_from_help_menu(self, *_args):
        self.help_drop_down.dismiss()
        self.func_drop_down.dismiss()
        self.open_online_docs()

    def _open_tour_from_help_menu(self, *_args):
        self.help_drop_down.dismiss()
        self.func_drop_down.dismiss()
        self.tutorial.open_from_menu()

    def open_file_browser(self):
        unavailable = self.state not in ("Idle", NOT_CONNECTED) and not self.playing
        if unavailable or self._is_popup_open():
            return False
        self.file_popup.open_for_jobs()
        return True

    def open_videos_browser(self):
        """Open the file browser on the machine Videos folder."""
        unavailable = self.state not in ("Idle", NOT_CONNECTED) and not self.playing
        if unavailable or self._is_popup_open() or not self.sd_videos_available:
            return False
        self.file_popup.open_for_videos()
        return True

    def open_mdi(self):
        self.content.transition.direction = "right"
        self.content.current = "File"
        self.cmd_manager.transition.direction = "left"
        self.cmd_manager.current = "manual_cmd_page"
        self.manual_cmd.focus = True

    def open_gcode(self):
        self.content.transition.direction = "right"
        self.content.current = "File"
        self.cmd_manager.transition.direction = "left"
        self.cmd_manager.current = "gcode_cmd_page"
        self.manual_cmd.focus = False

    def open_control(self):
        self.content.transition.direction = "left"
        self.content.current = "Control"
        # Jogging shortcuts are ignored while a text input has focus.
        self.manual_cmd.focus = False

    def can_send_mdi_command(self):
        return self.state in ("Idle", "Pause") or str(self.allow_mdi_while_machine_running).lower() in ("1", "true")

    def can_open_start_job_popup(self):
        return (
            self.state == "Idle"
            and bool(self.selected_remote_filename)
            and not self.playing
            and not self._is_popup_open()
        )

    def on_wcs_table(self):
        # "get wcs" values arrive on the controller thread; the start job popup may show another WCS
        Clock.schedule_once(self.refresh_start_wcs, 0)

    def refresh_start_wcs(self, *args):
        if self.coord_popup:
            self.coord_popup.load_origin_label()
            self.coord_popup.cnc_workspace.draw()

    def open_start_job_popup(self):
        if not self.can_open_start_job_popup():
            return False
        self.coord_popup.mode = "Run"
        self.coord_popup.load_config()
        self.coord_popup.open()
        return True

    def handle_start_file_action(self):
        app = App.get_running_app()
        if self.state == "Pause":
            self.controller.resumeCommand()
        else:
            self.open_start_job_popup()

    def toggle_job_pause(self):
        """Pause the running job, or resume a paused one. Return whether either applied."""
        if self.state == "Pause":
            # Resuming starts motion, so not from behind a popup.
            if self._is_popup_open():
                return False
            self.controller.resumeCommand()
            return True
        if self.state == "Run" and self.playing:
            self.controller.suspendCommand()
            return True
        return False

    def toggle_feed_hold(self):
        """Hold the machine, or release the hold. Return whether either applied."""
        holding = self.state == "Hold"
        if not holding and self.state not in ("Run", "Idle"):
            return False
        # Releasing starts motion, so not from behind a popup. Holding always works.
        if holding and self._is_popup_open():
            return False
        self.controller.toggleFeedholdCommand(holding)
        return True

    def adjust_feed_override(self, offset):
        """Add `offset` percentage points to the feed override, or reset it when None."""
        if self.state not in ("Idle", "Run") or self._is_popup_open():
            return False
        # The slider only follows the machine while its drop-down is open. Start from the
        # value the machine reports, unless a recent request has yet to show up there.
        requested_at, requested = self.control_list["feedrate_scale"]
        current = requested if time.time() - requested_at <= 3 else self._cnc_source().get("OvFeed", 100)
        slider = self.feed_drop_down.scale_slider
        value = 100 if offset is None else max(slider.min, min(slider.max, current + offset))
        if value != current:
            self.update_control("feedrate_scale", value)
        if slider.value != value:
            slider.set_flag = True  # already requested above
            slider.value = value
        return True

    def send_bug_report(self):
        webbrowser.open("https://github.com/Carvera-Community/Carvera_Controller/issues/new")
        webbrowser.open("https://github.com/Carvera-Community/Carvera_Community_Firmware/issues/new")
        log_dir = Path.home() / ".kivy" / "logs"

        # Open the log directory with whatever native file browser is available
        if sys.platform == "win32":
            os.startfile(log_dir)
        else:
            # Linux and MacOS
            if sys.platform != "ios":
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, log_dir])

    def open_probing_popup(self):
        if CNC.vars["tool"] == ZPROBE_TOOL_NUMBER or is_probe_tools_range(CNC.vars["tool"]):
            # Disable keyboard control to prevent accidents when opening the popup
            # But save the state to restore after probing is closed
            self._pre_modal_keyboard_jog = self.keyboard_jog_control
            self.toggle_keyboard_jog_control(True)
            self.probing_popup.open()
        else:
            self.select_probe_popup = SelectAndCalibrateProbePopup()
            self.select_probe_popup.open()

    def _ensure_cmm_workbench_popup(self):
        if self.cmm_workbench_popup is None:
            from carveracontroller.addons.cmm_workbench.ui.CMMWorkbenchPopup import (
                CMMWorkbenchPopup,
            )

            self.cmm_workbench_popup = CMMWorkbenchPopup(self.controller)
        return self.cmm_workbench_popup

    def open_cmm_workbench_popup(self):
        app = App.get_running_app()
        if not self.is_community_firmware:
            self.show_message_popup(
                tr._("CMM Workbench requires the Community firmware."),
                False,
            )
            return
        if CNC.vars["tool"] == 0 or CNC.vars["tool"] >= 999990:
            self._pre_modal_keyboard_jog = self.keyboard_jog_control
            self.toggle_keyboard_jog_control(True)
            self._ensure_cmm_workbench_popup().open()
        else:
            self.select_probe_popup = SelectAndCalibrateProbePopup()
            self.select_probe_popup.open()

    def open_facing_popup(self):
        app = App.get_running_app()
        if not self.is_community_firmware:
            self.show_message_popup(tr._("Facing wizard requires the Community firmware."), False)
            return
        self._pre_modal_keyboard_jog = self.keyboard_jog_control
        self.toggle_keyboard_jog_control(True)
        self.facing_popup.open()

    def open_stock_settings_popup(self):
        self._pre_modal_keyboard_jog = self.keyboard_jog_control
        self.toggle_keyboard_jog_control(True)
        popup = self.stock_settings_popup
        popup.rotary_mode = bool(self.has_4axis)
        popup.has_off_axis_y = bool(self.has_off_axis_y)
        popup.open()

    def open_file_sim_info_popup(self):
        self._pre_modal_keyboard_jog = self.keyboard_jog_control
        self.toggle_keyboard_jog_control(True)
        self.file_sim_info_popup.open()

    def open_bed_settings_popup(self):
        self._pre_modal_keyboard_jog = self.keyboard_jog_control
        self.toggle_keyboard_jog_control(True)
        self.bed_settings_popup.open()

    def apply_bed_settings(self) -> bool:
        """Push the saved bed for the current machine into the 3D viewer."""
        if self.gcode_viewer is None:
            return False
        model = (getattr(self, "model", "") or "").strip()
        file_loaded = bool(
            getattr(self, "selected_remote_filename", "") or getattr(self, "selected_local_filename", "")
        )
        connected = getattr(self, "state", NOT_CONNECTED) != NOT_CONNECTED and is_known_machine(model)

        # Only show the bed if there is a file loaded for the current machine
        file_for_this_machine = (
            self._selected_file_machine_key is None
            or self._selected_file_machine_key == self._get_current_machine_connection_key()
        )
        if not file_loaded or not connected or not file_for_this_machine:
            return bool(self.gcode_viewer.set_bed(None, visible=False))

        store = load_store()
        bed = get_bed(store, model, selected_id(store, model))
        if bed is None:
            return bool(self.gcode_viewer.set_bed(None, visible=False))
        path = resolve_mesh_path(bed)
        if path is None:
            self.show_message_popup(tr._("Bed mesh is missing."), False)
            self.gcode_viewer.set_bed(None, visible=False)
            return False
        ok = bool(
            self.gcode_viewer.set_bed(
                path,
                mcs_xyz=(bed["mcs_x"], bed["mcs_y"], bed["mcs_z"]),
                material=bed["material"],
                visible=True,
            )
        )
        if not ok:
            self.show_message_popup(tr._("Could not load the bed mesh."), False)
        return ok

    def apply_stock_settings(self, settings: dict) -> bool:
        """Push stock settings from the popup into the 3D viewer.

        Must be called on the main thread (popup Apply is). Not ``@mainthread``:
        Kivy's decorator always schedules and returns ``None``, so the popup
        could not observe success/failure.
        """
        return self._apply_stock_settings_impl(settings)

    def _apply_stock_settings_impl(self, settings: dict) -> bool:
        """Apply stock settings on the calling thread (must already be main thread)."""
        if self.gcode_viewer is None:
            return False
        try:
            bounds = bounds_from_settings(settings)
            simulate = bool(settings.get("simulate_cut", False)) and self.gcode_viewer.simulation_available()
            self.gcode_viewer.set_stock(
                bounds,
                visible=bool(settings.get("show_stock", False)),
                simulate_cut=simulate,
                carver_resolution=carver_resolution_from_settings(settings),
                checkpoint_level=checkpoint_level_from_settings(settings),
                mesh_while_playing=mesh_while_playing_from_settings(settings),
                carver_mode=carver_mode_from_settings(settings),
                shape=shape_from_settings(settings),
                material=material_from_settings(settings),
            )
        except Exception:
            logger.exception("failed to apply stock settings")
            return False
        return True

    def _reset_stock_settings(self, shape=None, origin=None, show_stock=False, simulate_cut=False):
        """Push a stock reset into the popup and viewer. Must already be main thread."""
        popup = getattr(self, "stock_settings_popup", None)
        if popup is not None:
            settings = popup.reset_for_loaded_file(
                shape=shape,
                origin=origin,
                show_stock=show_stock,
                simulate_cut=simulate_cut,
            )
        else:
            settings = default_settings()
            if shape is not None:
                settings["shape"] = shape.to_dict()
            if origin is not None:
                settings["origin"] = origin.to_dict()
            settings["show_stock"] = bool(show_stock)
            settings["simulate_cut"] = bool(simulate_cut) and bool(show_stock)
        return self._apply_stock_settings_impl(settings)

    def _should_auto_show_header_stock(self, cam_stock) -> bool:
        """True when header stock exists and the viewer setting allows auto-display."""
        if not header_stock_usable(cam_stock):
            return False
        raw = (
            Config.get("carvera", "gcode_auto_show_stock")
            if Config.has_option("carvera", "gcode_auto_show_stock")
            else "1"
        )
        return raw not in ("0", "false", "False")

    def _auto_simulate_cut_preference(self) -> bool:
        """True when the viewer setting asks to simulate cuts on automatic stock."""
        raw = (
            Config.get("carvera", "gcode_auto_simulate_cut")
            if Config.has_option("carvera", "gcode_auto_simulate_cut")
            else "0"
        )
        return raw not in ("0", "false", "False")

    def _auto_stock_shape_origin(self):
        """CAM-header stock if present, otherwise toolpath AABB estimate."""
        metadata = getattr(self, "cam_metadata", None) or CamMetadata.empty()
        viewer = getattr(self, "gcode_viewer", None)
        rotary = bool(self.has_4axis)
        feed_z_max_mm = None
        if viewer is not None:
            if rotary:
                feed_z_max_mm = viewer.raw_feed_z_max_mm()
            elif getattr(viewer, "raw_feed_rates", None):
                feed_z_max_mm = float(getattr(viewer, "z_max_mm", 0.0))
        return auto_stock_for_loaded_file(
            metadata.stock,
            CNC.vars["xmin"],
            CNC.vars["ymin"],
            CNC.vars["zmin"],
            CNC.vars["xmax"],
            CNC.vars["ymax"],
            CNC.vars["zmax"],
            tool_table=self.tool_table,
            unit_scale=unit_scale_to_mm(self.document_unit),
            feed_z_max_mm=feed_z_max_mm,
            rotary=rotary,
        )

    @mainthread
    def reset_stock_for_loaded_file(self):
        """Hide stock for a new file load (shape/origin filled later in load_end).

        Must run on the main thread — touches popup widgets and rebuilds GL meshes.
        Starts from factory defaults so an open popup's dirty edits are discarded.
        """
        self._reset_stock_settings()

    def open_adv_calibrate_popup(self):
        app = App.get_running_app()
        if not self.is_community_firmware:
            self.show_message_popup(tr._("Adv Calibrate requires the Community firmware."), False)
            return
        self.adv_calibrate_popup.open()

    def open_tool_comp_popup(self):
        app = App.get_running_app()
        if not self.is_community_firmware:
            self.show_message_popup(tr._("Cutter compensation requires the Community firmware."), False)
            return
        self.tool_comp_popup.open()

    def open_update_popup(self):
        self.upgrade_popup.open()
        if self._update_snapshot is None and not getattr(self, "_update_check_running", False):
            self.check_for_updates()

    def close_update_popup(self):
        self.upgrade_popup.dismiss()

    def _update_cache_dir(self):
        app = App.get_running_app()
        if app is None:
            return None
        return os.path.join(app.user_data_dir, CACHE_SUBDIR)

    def _include_prereleases(self):
        if Config.has_option("carvera", CONFIG_INCLUDE_PRERELEASES):
            return Config.get("carvera", CONFIG_INCLUDE_PRERELEASES) in ("1", "true", "True")
        return False

    def check_for_updates(self, force=False):
        if getattr(self, "_update_check_running", False):
            return
        self._update_check_running = True
        self.upgrade_popup.set_checking(True)
        include_prereleases = self._include_prereleases()
        current_controller = self.ctl_version
        current_firmware = self.fw_version
        cache_dir = self._update_cache_dir()
        platform_key = detect_platform(kivy_platform=kivy_platform)
        logger.info("Checking for updates (platform %s)", platform_key)
        threading.Thread(
            target=self._check_for_updates_worker,
            args=(current_controller, current_firmware, include_prereleases, cache_dir, platform_key, force),
            daemon=True,
        ).start()

    def apply_include_prereleases(self):
        if self._update_snapshot is None:
            if not getattr(self, "_update_check_running", False):
                self.check_for_updates()
            return
        self._apply_update_snapshot(self._update_snapshot)

    def _check_for_updates_worker(
        self, current_controller, current_firmware, include_prereleases, cache_dir, platform_key, force=False
    ):
        try:
            snapshot = check_updates(
                current_controller=current_controller,
                current_firmware=current_firmware,
                include_prereleases=include_prereleases,
                cache_dir=cache_dir,
                platform_key=platform_key,
                force=force,
            )
        except Exception:
            logger.exception("Update check failed")
            Clock.schedule_once(lambda *_: self._apply_update_snapshot(None, error=True), 0)
            return
        Clock.schedule_once(lambda *_: self._apply_update_snapshot(snapshot), 0)

    def _apply_update_snapshot(self, snapshot, error=False):
        self._update_check_running = False
        if snapshot is not None:
            snapshot = snapshot_with_prereleases(
                snapshot,
                self._include_prereleases(),
                current_controller=self.ctl_version,
                current_firmware=self.fw_version,
            )
            self._update_snapshot = snapshot
        app = App.get_running_app()
        if app is not None:
            if self._update_snapshot is None:
                app.ctl_has_update = False
                self.fw_has_update = False
            else:
                app.ctl_has_update = self._update_snapshot.controller.update_available
                self.fw_has_update = self._update_snapshot.firmware.update_available
        self.upgrade_popup.apply_snapshot(self._update_snapshot, checking=False, error=error)

    def _refresh_firmware_update_state(self):
        if self._update_snapshot is None:
            return
        current_fw = self.fw_version or ""
        current_ctl = self.ctl_version or ""
        if (
            self._update_snapshot.firmware.current == current_fw
            and self._update_snapshot.controller.current == current_ctl
        ):
            return
        self._apply_update_snapshot(self._update_snapshot)

    def change_language(self, lang_desc):
        for lang_key in translation.LANGS:
            if translation.LANGS[lang_key] == lang_desc:
                if tr.lang != lang_key:
                    tr.switch_lang(lang_key)
                    config_write_one("carvera", "language", lang_key)
        self.language_popup.dismiss()
        self.config_popup.btn_apply.disabled = True
        self.message_popup.lb_content.text = tr._("Language setting applied, restart Controller app to take effect !")
        self.message_popup.open()

    # -----------------------------------------------------------------------
    def _update_playback_event(self, machine_not_playing):
        """Detect playback start/end transitions and fire the configured
        playback event commands.

        A lost link is not treated as the end of playback, since the machine
        may still be cutting. The decision is deferred until we reconnect and
        can see whether the machine is still playing, so auto-reconnect does
        not produce a spurious end followed by a second start.
        """
        state = CNC.vars["state"]
        if state == NOT_CONNECTED:
            if self._playback_event_active:
                self._playback_link_lost = True
            return
        if state == CONNECTED and self._playback_link_lost:
            # Just reconnected - wait for a real status report before deciding
            return

        if not machine_not_playing:
            if not self._playback_event_active:
                self._playback_event_active = True
                self._playback_link_lost = False
                CNC.vars["abort_requested"] = False
                self._run_playback_event_command("start")
            return

        if not self._playback_event_active:
            return

        if CNC.vars["abort_requested"] or state == "Alarm":
            outcome = "failed_or_cancelled"
        elif self._playback_link_lost and 0 < CNC.vars["playedlines"] < self.selected_file_line_count:
            # Playback ended while we were disconnected. Community firmware keeps
            # reporting the last played line until the next playback starts, so
            # stopping short of the end of the file means it did not complete.
            outcome = "failed_or_cancelled"
        else:
            outcome = "success"
        self._playback_event_active = False
        self._playback_link_lost = False
        CNC.vars["abort_requested"] = False
        self._run_playback_event_command("end", outcome)

    # -----------------------------------------------------------------------
    def _run_playback_event_command(self, event, outcome=None):
        """Run the user-configured shell command for a playback lifecycle event.

        event: "start" or "end"
        outcome: for "end" events, one of "success" or "failed_or_cancelled"

        The command is read from the "Controller" settings and only runs if
        playback event commands are enabled there. It is executed asynchronously
        in a background thread so it never blocks the UI or status polling.

        Desktop only: iOS/Android sandbox app processes and block spawning
        arbitrary subprocesses, so this is a no-op there even if a synced
        config file has it enabled.
        """
        if kivy_platform in ("ios", "android"):
            return

        try:
            if not Config.getboolean("carvera", "enable_playback_event_commands", fallback=False):
                return
            if event == "start":
                command = Config.get("carvera", "playback_start_command", fallback="").strip()
            elif outcome == "success":
                command = Config.get("carvera", "playback_success_command", fallback="").strip()
            else:
                command = Config.get("carvera", "playback_fail_or_cancel_command", fallback="").strip()
        except Exception:
            logger.exception("Failed to read playback event command configuration")
            return

        if not command:
            return

        app = App.get_running_app()
        filename = ""
        if app is not None:
            filename = self.selected_remote_filename or self.selected_local_filename or ""

        env = os.environ.copy()
        env["CARVERA_PLAYBACK_EVENT"] = event
        env["CARVERA_PLAYBACK_OUTCOME"] = outcome or ""
        env["CARVERA_PLAYBACK_FILE"] = filename

        def _run(command=command, env=env, event=event, outcome=outcome):
            try:
                result = subprocess.run(
                    command,
                    shell=True,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if result.returncode != 0:
                    logger.warning(
                        "Playback event command exited with code %s (event=%s, outcome=%s): %s",
                        result.returncode,
                        event,
                        outcome,
                        result.stderr.strip(),
                    )
            except Exception:
                logger.exception("Playback event command failed (event=%s, outcome=%s)", event, outcome)

        threading.Thread(target=_run, daemon=True, name=f"playback-event-{event}").start()

    # -----------------------------------------------------------------------
    _pcb_run = None
    _pcb_popup = None

    def abort_file(self):
        run = self._pcb_run
        if run and run.ready and not run.reviewing and run.state not in ("point", "docked"):
            # The synchronous G32 loop services realtime halt during motion.
            # A text abort waits for the main loop to return.
            self._finish_pcb_review(run)
            self.controller.estopCommand()
        else:
            self._finish_pcb_review(run)
            self.controller.abortCommand()

    def _finish_pcb_review(self, run, approve=False, abort=False):
        if run is None or run is not self._pcb_run:
            return
        active = run.active(self.controller)
        if approve and active and (not run.reviewing or not run.height_map.can_approve):
            return
        run.closed = True
        self._pcb_run = None
        unregister_serial_listener(self._pcb_listener)
        if self._pcb_popup:
            self._pcb_popup.dismiss()
            self._pcb_popup = None
        if not active:
            return
        if approve and run.reviewing:
            verified = run.height_map.verified
            suffix = f" R{verified}" if verified else ""
            self.controller.executeCommand(f"M377.1 Q{run.job}{suffix}")
        elif abort and run.ready:
            self.controller.abortCommand()

    def _send_pcb_edit(self, run):
        if run is not self._pcb_run or not run.active(self.controller):
            self._finish_pcb_review(run)
            return
        grid = run.height_map
        self._pcb_popup.progress()
        if not grid.can_approve:
            self.controller.executeCommand(grid.command())
            Clock.schedule_once(partial(self._pcb_edit_timeout, run, grid.verified), 10)

    def _pcb_edit_timeout(self, run, verified, _dt):
        if self._pcb_run is run and run.height_map.verified == verified and not run.height_map.can_approve:
            self._finish_pcb_review(run, abort=True)
            self.show_message_popup(tr._("PCB edit unverified. Start a fresh scan."), False)

    def _pcb_timeout(self, run, _dt):
        if self._pcb_run is run and not run.ready:
            self._finish_pcb_review(run)
            self.show_message_popup(
                tr._(
                    "PCB setup requires firmware with M377 R2 W1 support. Check the connection and firmware. Job not started."
                ),
                False,
            )

    def _pcb_line(self, kind, line):
        run = self._pcb_run
        if not run:
            return
        if not run.active(self.controller) or line.startswith(
            ("Halt Happened", "Aborted ", "Disconnected ", "File not found:", "ERROR:", "PCB rejected:")
        ):
            self._finish_pcb_review(run)
            return
        ready = run.ready
        try:
            message = run.receive(line)
        except ValueError:
            self._finish_pcb_review(run, abort=True)
            self.show_message_popup(tr._("Incomplete or invalid PCB map. Job aborted."), False)
            return
        if not ready and run.ready:
            if (
                not self._foreground
                or run.filename != self.selected_remote_filename
                or not self.coord_config["leveling"]["active"]
                or self.model != "C1"
                or self.has_4axis
                or self.lasering
                or tutorial_blocks_motion()
            ):
                self._finish_pcb_review(run)
                return
            self._queue_play(run.filename, None, run.job)
        elif message == "power":
            if self._pcb_popup and self._pcb_popup.run is run:
                self._pcb_popup.refresh()
                if self._foreground and run.auto_pickup() and run.filename == self.selected_remote_filename:
                    self._pcb_popup.choose(5)
        elif message == "repair":
            if self._pcb_popup:
                self._pcb_popup.refresh()
            else:
                self._pcb_popup = PcbRepairPopup(run, self.controller, self.abort_file)
                self._show_pcb_popup()
        elif message == "edit":
            self._send_pcb_edit(run)
        elif message == "review":
            if self._pcb_popup:
                self._pcb_popup.dismiss()
            self._pcb_popup = PcbMapPopup(
                run,
                partial(self._send_pcb_edit, run),
                partial(self._finish_pcb_review, run, approve=True),
                partial(self._finish_pcb_review, run, abort=True),
            )
            self._show_pcb_popup()

    def _show_pcb_popup(self):
        # A background machine can finish scanning while another tab is active.
        if self._foreground and self._pcb_popup and not self._pcb_popup.parent:
            self._pcb_popup.open()

    def play(self, file_name, start_line, pcb_review=False, adaptive=True):
        if tutorial_blocks_motion() or self._pcb_run:
            return
        if pcb_review:
            config = self.coord_config["leveling"]
            if start_line or not config["active"] or self.model != "C1" or self.has_4axis or self.lasering:
                self.show_message_popup(tr._("PCB review requires a C1 leveling run from the beginning."), False)
                return
            run = self._pcb_run = PcbRun(file_name, config["x_points"], config["y_points"], adaptive, self.controller)
            self._pcb_listener = register_serial_listener(self._pcb_line, session=self)
            Clock.schedule_once(partial(self._pcb_timeout, run), 5)
            self.controller.executeCommand(f"M377 Q{run.job} R2 W1")
            return
        self._queue_play(file_name, start_line)

    def _queue_play(self, file_name, start_line, pcb_job=None):
        if tutorial_blocks_motion():
            return
        # stop review play first
        self.gcode_playing = False
        self.gcode_viewer.dynamic_display = False
        # Always start from the clearance height: M495 is not sent for every program (e.g. none
        # without feed moves, or inside the path area without margin, Z probe or leveling)
        self.controller.liftToClearance(buffer=True)
        # apply and play
        self.apply(True, select_wcs=not start_line, pcb_job=pcb_job)
        # play file
        CNC.vars["playedseconds"] = 0
        if start_line:
            # Show confirmation dialog for beta resume playback feature
            self.open_resume_playback_confirm_popup(file_name, start_line)
        else:
            self.controller.playCommand(file_name, has_ocodes=self.file_has_ocodes, pcb_job=pcb_job)

    # -----------------------------------------------------------------------
    def apply(self, buffer=False, select_wcs=True, pcb_job=None):
        if tutorial_blocks_motion():
            return
        app = App.get_running_app()

        goto_origin = False
        apply_margin = self.coord_config["margin"]["active"]
        apply_zprobe = self.coord_config["zprobe"]["active"]
        apply_leveling = self.coord_config["leveling"]["active"]
        # resuming from a line runs in the active WCS, so only a full start works per WCS
        plan = self.controller.autoProbePlan(self.coord_config) if select_wcs else None
        # set goto path origin flag if no ATC and not in path area
        if self.has_4axis:
            goto_origin = True
        elif not apply_margin and not apply_zprobe and not apply_leveling:
            if plan is not None:
                goto_origin = plan["outside"]
            elif (
                CNC.vars["wx"] < CNC.vars["xmin"]
                or CNC.vars["wx"] > CNC.vars["xmax"]
                or CNC.vars["wy"] < CNC.vars["ymin"]
                or CNC.vars["wy"] > CNC.vars["ymax"]
            ):
                goto_origin = True

        # M495 runs in the active WCS, so select the one the program starts in first; autoCommand does
        # that with a plan
        start_wcs = self.controller.programStartWCS()
        if select_wcs and plan is None and start_wcs is not None:
            self.controller.executeCommand(("buffer " if buffer else "") + start_wcs)

        zprobe_abs = False
        # calculate zprobe offset
        zprobe_offset_x = self.coord_config["zprobe"]["x_offset"] - self.coord_config["leveling"]["xn_offset"]
        zprobe_offset_y = self.coord_config["zprobe"]["y_offset"] - self.coord_config["leveling"]["yn_offset"]
        if self.coord_config["zprobe"]["origin"] == 1:
            zprobe_offset_x = zprobe_offset_x - CNC.vars["xmin"]
            zprobe_offset_y = zprobe_offset_y - CNC.vars["ymin"]
        if self.has_4axis:
            zprobe_abs = True

        self.controller.autoCommand(
            apply_margin,
            apply_zprobe,
            zprobe_abs,
            apply_leveling,
            goto_origin,
            zprobe_offset_x,
            zprobe_offset_y,
            self.coord_config["leveling"]["x_points"],
            self.coord_config["leveling"]["y_points"],
            self.coord_config["leveling"]["height"],
            buffer,
            [
                self.coord_config["leveling"]["xn_offset"],
                self.coord_config["leveling"]["xp_offset"],
                self.coord_config["leveling"]["yn_offset"],
                self.coord_config["leveling"]["yp_offset"],
            ],
            self.upcoming_tool,
            plan=plan,
            pcb_job=pcb_job,
            pcb_adaptive=bool(pcb_job and self._pcb_run and self._pcb_run.adaptive),
        )

        # change back to last tool if needed
        if buffer and self.upcoming_tool == 0 and (apply_margin or apply_zprobe or apply_leveling):
            self.controller.bufferChangeToolCommand(CNC.vars["tool"])

    # -----------------------------------------------------------------------
    def set_work_origin(self):
        origin_x = self.coord_config["origin"]["x_offset"]
        origin_y = self.coord_config["origin"]["y_offset"]
        app = App.get_running_app()
        if not self.has_4axis:
            if self.coord_config["origin"]["anchor"] == 2 and self.has_anchor2:
                origin_x += CNC.vars["anchor1_x"] + CNC.vars["anchor2_offset_x"]
                origin_y += CNC.vars["anchor1_y"] + CNC.vars["anchor2_offset_y"]
            elif self.coord_config["origin"]["anchor"] == 4:
                origin_x += CNC.vars["mx"]
                origin_y += CNC.vars["my"]
            else:
                origin_x += CNC.vars["anchor1_x"]
                origin_y += CNC.vars["anchor1_y"]
        else:
            origin_x += CNC.vars["anchor1_x"] + CNC.vars["rotation_offset_x"]
            origin_y += CNC.vars["anchor1_y"] + CNC.vars["rotation_offset_y"]

        # the WCS the job starts in, as shown in the start job popup; another one shows "get wcs" values
        self.controller.wcsSetM(origin_x, origin_y, None, None, self.controller.startWCSOrigin()[0])
        self.controller.viewWCS()

        # refresh after 1 seconds
        Clock.schedule_once(self.refresh_work_origin, 1)

    # -----------------------------------------------------------------------
    def refresh_work_origin(self, *args):
        self.coord_popup.load_config()

    # -----------------------------------------------------------------------
    def blink_state(self, *args):
        app = App.get_running_app()
        if self.uploading or self.downloading:
            return
        if self.holding == 1:
            self.status_data_view.color = machine_state_color("Hold")
            self.holding = 2
        elif self.holding == 2:
            self.status_data_view.color = machine_state_color("Disable")
            self.holding = 1

        if self.pausing == 1:
            self.status_data_view.color = machine_state_color("Pause")
            self.pausing = 2
        elif self.pausing == 2:
            self.status_data_view.color = machine_state_color("Disable")
            self.pausing = 1

        if self.waiting == 1:
            self.status_data_view.color = machine_state_color("Wait")
            self.waiting = 2
        elif self.waiting == 2:
            self.status_data_view.color = machine_state_color("Disable")
            self.waiting = 1

        if self.tooling == 1:
            self.status_data_view.color = machine_state_color("Tool")
            self.tooling = 2
        elif self.tooling == 2:
            self.status_data_view.color = machine_state_color("Disable")
            self.tooling = 1

        if self.comms_waiting == 1:
            self.status_data_view.color = machine_state_color("Wait")
            self.comms_waiting = 2
        elif self.comms_waiting == 2:
            self.status_data_view.color = machine_state_color("Disable")
            self.comms_waiting = 1

        # check heartbeat
        if self.controller.sendNUM != 0 or self.controller.loadNUM != 0:
            self.heartbeat_time = time.time()
        if getattr(self.controller, "_refresh_heartbeat", False):
            self.heartbeat_time = time.time()
            self.controller._refresh_heartbeat = False
        if getattr(self.controller, "_baud_switch_in_progress", False):
            # Don't treat a temporary baud-switch pause as a dead connection.
            self.heartbeat_time = time.time()
            return
        if (
            getattr(self.controller, "_connecting", False)
            or getattr(self, "_usb_connect_in_progress", False)
            or getattr(self, "_wifi_connect_in_progress", False)
        ):
            # Open + protocol probe run off the UI thread; stream is unset until ready.
            self.heartbeat_time = time.time()
            return
        grace_until = getattr(self.controller, "_heartbeat_grace_until", 0) or 0
        if grace_until and time.time() < grace_until:
            # USB DTR reset leaves the machine booting; wait for first status.
            self.heartbeat_time = time.time()
            return

        if self.file_just_loaded:
            self.file_just_loaded = False
            return

        if time.time() - self.heartbeat_time > HEARTBEAT_TIMEOUT and self.controller.stream:
            if not self.comms_waiting:
                logger.warning("Machine status response delayed — waiting on comms")
                self.comms_waiting = 1
                self.status_data_view.main_text = tr._("Waiting on Comms")
                if app is not None and self.playing and getattr(self, "_foreground", True):
                    # Park remaining so the stall is not subtracted when replies resume.
                    # self.playing belongs to the visible tab, so a hidden connection ignores it.
                    self._remaining_anchor_sec = self._current_remaining_sec()
                    self._remaining_anchor_time = time.time()

    # -----------------------------------------------------------------------
    def switch_status(self, *args):
        self.status_index = self.status_index + 1
        if self.status_index >= 6:
            self.status_index = 0
        if self._progress_smooth_clock is not None:
            self._update_progress_smooth(0)

    # -----------------------------------------------------------------------
    def check_model_metadata(self, *args):
        app = App.get_running_app()

        # The App.get_running_app() can return None in certain situations, especially during initialization or shutdown.
        if app is None:
            return

        if self.controller.stream is None:
            return

        # Each connection remembers its own model. self.model follows the visible tab.
        if not getattr(self, "machine_model", ""):
            self.controller.queryModel()

        # Check if version has been set and if not, query for it
        if not self.fw_version or self.fw_version == "":
            self.controller.queryVersion()

        self.machine_metadata_query_time = time.time()

    # -----------------------------------------------------------------------
    def open_comports_drop_down(self, button):
        """Show USB serial and vendor-class bulk devices; labels are the USB serial number."""
        self.comports_drop_down.clear_widgets()
        devices = Utils.list_identifiable_usb_devices()
        if not devices:
            btn = Button(
                text=tr._("No USB devices found"),
                size_hint_y=None,
                height="35dp",
                color=get_theme().text_secondary,
            )
            self.comports_drop_down.add_widget(btn)
        else:
            for device in devices:
                btn = Button(text=device["label"], size_hint_y=None, height="35dp")
                btn.device_path = device["device_path"]
                btn.bind(on_release=lambda b: self.comports_drop_down.select(b.device_path))
                self.comports_drop_down.add_widget(btn)
        if Config.getboolean("carvera", "allow_manual_usb_device", fallback=False):
            btn = Button(
                text=tr._("Manually Enter"),
                size_hint_y=None,
                height="35dp",
                color=get_theme().text,
            )
            btn.bind(on_release=lambda btn: self.manually_input_usb_device())
            self.comports_drop_down.add_widget(btn)
        self.comports_drop_down.unbind(on_select=self.usb_event)
        self.comports_drop_down.bind(on_select=self.usb_event)
        self.comports_drop_down.open(button)

    def manually_input_usb_device(self):
        self.input_popup.lb_title.text = tr._("Input USB device path:")
        saved = Config.get("carvera", "manual_usb_device", fallback="") or ""
        self.input_popup.txt_content.text = saved
        self.input_popup.txt_content.password = False
        self.input_popup.confirm = self.manually_open_usb
        self.input_popup.open(self)
        self.comports_drop_down.dismiss()
        self.status_drop_down.dismiss()

    def manually_open_usb(self):
        device = self.input_popup.txt_content.text.strip()
        self.input_popup.dismiss()
        if not device:
            return False
        config_write_one("carvera", "manual_usb_device", device)
        self.openUSB(device)

    def open_spindle_or_laser_drop_down(self, button):
        if CNC.vars.get("lasermode", False):
            self.laser_drop_down.open(button)
            self.laser_drop_down.opened = True
        else:
            self.spindle_drop_down.open(button)
            self.spindle_drop_down.opened = True

    def fetch_common_local_dir_list(self):
        self.common_local_dir_list = Utils.common_local_directories()

    def fetch_recent_local_dir_list(self):
        self.recent_local_dir_list = Utils.load_recent_local_directories()

    def update_recent_local_dir_list(self, new_dir):
        self.recent_local_dir_list = Utils.update_recent_local_directory_list(
            self.recent_local_dir_list,
            new_dir,
        )
        Utils.persist_recent_local_directories(self.recent_local_dir_list)

    # -----------------------------------------------------------------------
    def open_local_dir_drop_down(self, button):
        if len(self.common_local_dir_list) == 0:
            self.fetch_common_local_dir_list()

        self.recent_local_dir_list = Utils.load_recent_local_directories(
            seed_if_empty=len(self.recent_local_dir_list) == 0,
        )

        Utils.fill_local_dir_dropdown(
            self.local_dir_drop_down,
            self.common_local_dir_list,
            self.recent_local_dir_list,
        )
        self.local_dir_drop_down.open(button)

    # -----------------------------------------------------------------------
    def fetch_recent_remote_dir_list(self):
        if Config.has_section("carvera"):
            for index in range(5):
                if Config.has_option("carvera", "remote_folder_" + str(index + 1)):
                    folder = Config.get("carvera", "remote_folder_" + str(index + 1))
                    if folder:
                        self.recent_remote_dir_list.append(folder)
            if len(self.recent_remote_dir_list) == 0:
                self.update_recent_remote_dir_list("/sd/gcodes")

    # -----------------------------------------------------------------------
    def update_recent_remote_dir_list(self, new_dir):
        if new_dir in self.recent_remote_dir_list:
            if self.recent_remote_dir_list[0] == new_dir:
                return
            self.recent_remote_dir_list.remove(new_dir)
        self.recent_remote_dir_list.insert(0, new_dir)
        del self.recent_remote_dir_list[5:]
        # save config
        remote_folders = {}
        for index in range(5):
            if index < len(self.recent_remote_dir_list):
                remote_folders["remote_folder_" + str(index + 1)] = self.recent_remote_dir_list[index]
            else:
                remote_folders["remote_folder_" + str(index + 1)] = ""
        config_write_many({"carvera": remote_folders})

    # -----------------------------------------------------------------------
    def open_remote_dir_drop_down(self, button):
        from carveracontroller.ui.DirectoryView import DirectoryView
        from carveracontroller.ui.DropDownSplitter import DropDownSplitter

        if len(self.recent_remote_dir_list) == 0:
            self.fetch_recent_remote_dir_list()

        self.remote_dir_drop_down.clear_widgets()

        places = machine_location_places(videos_available=self.sd_videos_available)
        if places:
            self.remote_dir_drop_down.add_widget(DropDownSplitter(text="       " + tr._("Locations")))
            for path, label in places:
                btn = DirectoryView(
                    full_path=path,
                    data_text=tr._(label),
                    size_hint_y=None,
                    height="30dp",
                )
                btn.bind(on_release=lambda _btn, place=path: self.remote_dir_drop_down.select(place))
                self.remote_dir_drop_down.add_widget(btn)

        splitter = DropDownSplitter(text="       " + tr._("Recent Places"))
        self.remote_dir_drop_down.add_widget(splitter)

        for recent_dir in self.recent_remote_dir_list:
            btn = DirectoryView(
                full_path=recent_dir,
                data_text=os.path.basename(recent_dir),
                data_icon="",
                size_hint_y=None,
                height="30dp",
            )
            btn.bind(on_release=lambda btn: self.remote_dir_drop_down.select(btn.full_path))
            self.remote_dir_drop_down.add_widget(btn)

        self.remote_dir_drop_down.open(button)
        self.probe_sd_videos_dir()

    def probe_sd_videos_dir(self):
        """List /sd once it is idle, so Videos can be offered if that folder exists."""
        app = App.get_running_app()
        if app is None or self.state != "Idle":
            return
        if self.sd_videos_available or self.backing_up_config or self.downloading_config:
            return
        if machine_path_key(getattr(self.file_popup, "machine_dir", "")) == "/sd":
            return
        threading.Thread(target=self._run_sd_videos_probe, daemon=True).start()

    def _run_sd_videos_probe(self):
        """List /sd without taking the folder the file browser is waiting on.

        ``_machine_ls_wanted_path`` stays whatever the UI asked for. Finish
        still chains a newer request, and a probe that nobody interrupted
        does not list that folder a second time.
        """
        with self._machine_ls_lock:
            if self.controller.loadNUM == LOAD_DIR or self._sd_videos_probe_inflight or self.sd_videos_available:
                return
            self._sd_videos_probe_inflight = True
            wanted = self._machine_ls_wanted_path
            if wanted and machine_path_key(wanted) != "/sd":
                self._sd_videos_probe_keep = wanted
            else:
                self._sd_videos_probe_keep = None
            self._start_machine_ls("/sd")

    def _note_sd_videos_listing(self, listed_path, file_list):
        if machine_path_key(listed_path or "") != "/sd":
            return
        self._sd_videos_probe_inflight = False
        if not file_list:
            return
        self.sd_videos_available = listing_has_directory(file_list, "videos")
        app = App.get_running_app()
        if app is not None:
            self.sd_videos_available = self.sd_videos_available

    # -----------------------------------------------------------------------
    def _remember_connection_method(self, method):
        """Persist the last successful connection method (wifi|usb)."""
        method = (method or "").lower()
        if method not in ("wifi", "usb"):
            return
        self.last_connection_method = method
        config_write_one("carvera", "last_connection_method", method)

    def _preferred_reconnect_method(self, for_app_launch=False):
        """
        App launch uses the configured preferred method.
        Otherwise prefer the last successful connection method.
        """
        if for_app_launch:
            return Config.get("carvera", "reconnect_method", fallback="wifi").lower()
        method = (
            self.last_connection_method or Config.get("carvera", "last_connection_method", fallback="") or ""
        ).lower()
        if method in ("wifi", "usb"):
            return method
        return Config.get("carvera", "reconnect_method", fallback="wifi").lower()

    def _store_usb_device_identity(self, device_id, serial=""):
        """Record VID:PID and preferred serial for reconnect."""
        if not device_id:
            return
        vid_pid, legacy_serial = Utils.parse_usb_device_id(device_id)
        if not vid_pid:
            return
        config_write_many(
            {"carvera": {"usb_device_id": vid_pid, "usb_serial": (serial or legacy_serial or "").strip()}}
        )

    def _store_usb_device_id_for_path(self, device_path, entries=None):
        """Record VID:PID + serial for ``device_path``. Reuse an already-built device
        list via ``entries`` to avoid re-scanning USB (the scan is the slow part)."""
        if entries is None:
            entries = Utils.list_identifiable_usb_devices()
        self._usb_history_identity = None
        for entry in entries:
            if Utils.same_usb_device_path(entry["device_path"], device_path):
                device_id, serial = entry["device_id"], entry["serial"]
                self._store_usb_device_identity(device_id, serial)
                if (
                    serial
                    and sum(
                        candidate["device_id"].upper() == device_id.upper()
                        and Utils.same_usb_serial(candidate["serial"], serial)
                        for candidate in entries
                    )
                    == 1
                ):
                    self._usb_history_identity = (device_path, f"usb:serial:{device_id.upper()}:{serial.casefold()}")
                return
        from carveracontroller.USBBulkStream import parse_usb_bulk_address

        parsed = parse_usb_bulk_address(device_path)
        if parsed:
            vid, pid, serial = parsed
            self._store_usb_device_identity(f"{vid:04X}:{pid:04X}", serial)

    def _resolve_usb_reconnect_path(self):
        """Resolve configured VID:PID (+ preferred serial) to a current OS path."""
        device_id = Config.get("carvera", "usb_device_id", fallback="") or ""
        serial = Config.get("carvera", "usb_serial", fallback="") or ""
        path = None
        if device_id or serial:
            path = Utils.find_usb_device_path_by_id(device_id or None, serial=serial)
        if path:
            return path
        # Fall back to last path only if that path still maps to an identifiable USB device.
        last_path = getattr(self.controller, "connection_address", None)
        if last_path:
            for entry in Utils.list_identifiable_usb_devices():
                if Utils.same_usb_device_path(entry["device_path"], last_path):
                    return entry["device_path"]
        return None

    def reconnect_last_connection(self, *args, quiet=False, for_app_launch=False):
        """Reconnect using preferred/last method (WiFi address or USB device id)."""
        if demo_is_active():
            return False
        method = self._preferred_reconnect_method(for_app_launch=for_app_launch)
        if method == "usb":
            path = self._resolve_usb_reconnect_path()
            if path:
                self.openUSB(path)
                return True
            if not quiet:
                Clock.schedule_once(
                    partial(
                        self.show_message_popup,
                        tr._("No matching USB device found. Connect once via USB... to record the serial number."),
                        False,
                    ),
                    0,
                )
            else:
                logger.info("Startup USB auto-connect skipped: no matching USB device for stored identity")
            return False

        # WiFi
        if self.past_machine_addr:
            if not self.machine_detector.is_machine_busy(self.past_machine_addr):
                self.openWIFI(self.past_machine_addr)
                return True
            if not quiet:
                Clock.schedule_once(
                    partial(self.show_message_popup, tr._("Cannot connect, machine is busy or not available."), False),
                    0,
                )
            return False
        if not quiet:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("No previous machine network address stored."), False), 0
            )
            self.manually_input_ip()
        return False

    # -----------------------------------------------------------------------
    def _reconnect_in_progress(self):
        return bool(getattr(self, "_usb_connect_in_progress", False) or getattr(self.controller, "_connecting", False))

    def _auto_attempt_reconnect(self):
        """Quiet retry used by the popup countdown."""
        self.attempt_reconnect(quiet=True)

    def attempt_reconnect(self, quiet=False):
        """Try the last connection once.

        Auto-retry passes quiet=True so a failed attempt does not stack error
        popups. Reconnect now uses the default and reports why it failed.
        The countdown stays armed for auto-retry; this method does not dismiss it.
        """
        if self._reconnect_in_progress():
            return False
        return self.reconnect_last_connection(quiet=quiet, for_app_launch=False)

    def on_reconnect_failed(self):
        """Called when all reconnection attempts have failed"""
        # Only show the message if we're actually disconnected and not in the process of connecting
        app = App.get_running_app()
        if app and self.state == NOT_CONNECTED and self.controller.stream is None:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Auto-reconnection failed. Please connect manually."), False), 0
            )

    def on_reconnect_success(self):
        """Called when reconnection succeeds"""
        # Stop any ongoing reconnection attempts
        self.controller.cancel_reconnection()

    def open_wifi_conn_drop_down(self, button):
        self.wifi_conn_drop_down.clear_widgets()
        btn = MachineButton(
            text=tr._("Searching for nearby machines..."),
            size_hint_y=None,
            height="35dp",
            color=get_theme().text_secondary,
        )
        self.wifi_conn_drop_down.add_widget(btn)
        self.wifi_conn_drop_down.open(button)
        self.machine_detector.query_for_machines()
        Clock.schedule_interval(self.load_machine_list, 0.1)

    def load_machine_list(self, *args):
        machines = self.machine_detector.check_for_responses()
        if machines is None:
            # the MachineDetector is still waiting for responses from machines
            return
        Clock.unschedule(self.load_machine_list)
        self.wifi_conn_drop_down.clear_widgets()
        if len(machines) == 0:
            btn = MachineButton(
                text=tr._("None found, enter address manually..."),
                size_hint_y=None,
                height="35dp",
                color=get_theme().text,
            )
            btn.bind(on_release=lambda btn: self.manually_input_ip())
            self.wifi_conn_drop_down.add_widget(btn)
        else:
            for machine in machines:
                btn = MachineButton(
                    text=machine["machine"] + ("(Busy)" if machine["busy"] else ""),
                    ip=machine["ip"],
                    port=machine["port"],
                    size_hint_y=None,
                    height="35dp",
                )
                btn.bind(on_release=lambda btn: self.wifi_conn_drop_down.select(btn.ip + ":" + str(btn.port)))
                self.wifi_conn_drop_down.add_widget(btn)
                self.wifi_conn_drop_down.unbind(on_select=self.wifi_event)
                self.wifi_conn_drop_down.bind(on_select=self.wifi_event)

    # -----------------------------------------------------------------------
    def manually_input_ip(self):
        self.input_popup.lb_title.text = tr._("Input machine network address:")
        # Prefer the in-memory value; fall back to the saved config address.
        saved = self.past_machine_addr
        if not saved and Config.has_option("carvera", "address"):
            saved = Config.get("carvera", "address")
            self.past_machine_addr = saved
        self.input_popup.txt_content.text = saved or ""
        self.input_popup.txt_content.password = False
        self.input_popup.confirm = self.manually_open_wifi
        self.input_popup.open(self)
        self.wifi_conn_drop_down.dismiss()
        self.status_drop_down.dismiss()

    def manually_open_wifi(self):
        ip = self.input_popup.txt_content.text.strip()
        self.input_popup.dismiss()
        if not ip:
            return False
        self.store_machine_address(ip)
        self.openWIFI(ip)

    def store_machine_address(self, address):
        config_write_one("carvera", "address", address)
        self.past_machine_addr = address

    def manually_input_ssid(self):
        self.manual_wifi_popup.lb_title1.text = tr._("Input Wi-Fi network name (SSID):")
        self.manual_wifi_popup.lb_title2.text = tr._("Input Wi-Fi password (leave blank if open network):")
        self.manual_wifi_popup.txt_content1.password = False
        self.manual_wifi_popup.txt_content2.password = True
        self.manual_wifi_popup.confirm = self.manually_open_ssid
        self.manual_wifi_popup.open(self)
        self.wifi_ap_drop_down.dismiss()
        self.status_drop_down.dismiss()

    def manually_open_ssid(self):
        ssid = self.manual_wifi_popup.txt_content1.text.strip()
        password = self.manual_wifi_popup.txt_content2.text.strip()
        self.manual_wifi_popup.dismiss()
        if not ssid:
            return False
        self.input_popup.cache_var1 = ssid
        self.input_popup.txt_content.text = password
        self.connectToWiFi()

    # -----------------------------------------------------------------------
    def update_coord_config(self):
        self.wpb_margin.width = 50 if self.coord_config["margin"]["active"] else 0
        self.wpb_zprobe.width = 50 if self.coord_config["zprobe"]["active"] else 0
        self.wpb_leveling.width = 50 if self.coord_config["leveling"]["active"] else 0

    # -----------------------------------------------------------------------
    # Inner loop to catch any generic exception
    # -----------------------------------------------------------------------
    def monitorSerial(self):
        bind_cnc_vars(self._cnc_vars)
        while not self.stop.is_set():
            t = time.time()

            while self.controller.log.qsize() > 0:
                try:
                    msg, line = self.controller.log.get_nowait()
                    line = line.rstrip("\n")
                    line = line.rstrip("\r")
                    dispatch_serial_line(msg, line, session=self)

                    remote_time = re.search("time = [0-9]+", line)
                    if remote_time != None:
                        if abs(Utils.local_unix_time() - int(remote_time[0].split("=")[1])) > 10:
                            self.controller.syncTime()

                    remote_version = re.search(r"version = [0-9]+\.[0-9]+\.[0-9]+[a-zA-Z0-9\-_]*", line)
                    if remote_version != None:
                        self.fw_version = remote_version[0].split("=")[1].strip()
                        community = bool(self.fw_version) and "c" in self.fw_version.lower()
                        self.controller.is_community_firmware = community
                        if not community or not CNC.vars.get("can_rotate_wcs", False):
                            self.controller.viewWCS()
                        logger.debug(f"Firmware Version detected as {self.fw_version}")
                        Clock.schedule_once(
                            partial(self._apply_detected_firmware, self.fw_version, community),
                            0,
                        )
                        # Baud upgrade is deferred until after config download / sync
                        # (see attempt_usb_baud_upgrade_if_eligible). Running it on the
                        # version line races framed config transfer and breaks the link.

                    remote_model = re.search(r"model = (\w+), (\d+), (\d+), (\d+)", line)
                    if remote_model != None:
                        detected_model = remote_model.group(1)
                        self.machine_model = detected_model.strip()
                        CNC.vars["MachineModel"] = int(remote_model.group(2))
                        CNC.vars["FuncSetting"] = int(remote_model.group(3))
                        logger.info(
                            f"Machine information: "
                            f"Model: {detected_model}, "
                            f"Model ID: {CNC.vars['MachineModel']}, "
                            f"FuncSetting: {CNC.vars['FuncSetting']}, "
                            f"Extra: {remote_model.group(4)}"
                        )
                        Clock.schedule_once(partial(self.setUIForModel, detected_model), 0)

                    remote_filetype = re.search("ftype = [a-zA-Z0-9]+", line)
                    if remote_filetype != None:
                        self.filetype = remote_filetype[0].split("=")[1]

                    remote_decompercent = re.search("decompart = [0-9.]+", line)
                    if remote_decompercent != None:
                        self.decompercent = int(remote_decompercent[0].split("=")[1])

                    # handle specific messages
                    if "WP PAIR SUCCESS" in line:
                        self.pairing_popup.pairing_success = True

                    # Framed MD5-match short-circuit uses FILE_CAN; firmware labels that as
                    # "canceled by Controller" even though the transfer succeeded via cache.
                    if "canceled by Controller" in line:
                        logger.debug("MDI Received (transfer short-circuit): %s", line)
                        continue

                    if msg == Controller.MSG_NORMAL:
                        logger.info(f"MDI Received: {line}")
                        entry = {
                            "text": line,
                            "color": list(get_theme().info_text),
                            "entry_type": "output",
                        }
                        self._append_to_mdi([entry], log_to_mdi_data=line not in [" ", "ok", "Done ATC"])
                    elif msg == Controller.MSG_ERROR:
                        logger.error(f"MDI Received: {line}")
                        entry = {
                            "text": line,
                            "color": list(get_theme().danger_text),
                            "entry_type": "output",
                        }
                        self._append_to_mdi([entry], log_to_mdi_data=line not in [" ", "ok", "Done ATC"])
                except:
                    logger.error(sys.exc_info()[1])
                    break
            # Update Decompress status bar
            if self.decompstatus == True:
                if self.decompercent != self.decompercentlast:
                    self.updateCompressProgress(self.decompercent)
                    self.decompercentlast = self.decompercent
                    self.decomptime = time.time()
                else:
                    t = time.time()
                    if t - self.decomptime > 8:
                        self.updateCompressProgress(self.fileCompressionBlocks)

            # Update position if needed
            if self.controller.posUpdate:
                # Heartbeat must move even while this connection's tab is hidden,
                # or the status blink treats a live link as stalled when it is shown again.
                self.heartbeat_time = time.time()
                host = getattr(self, "connection_host", None)
                if host is not None:
                    Clock.schedule_once(lambda dt, h=host, s=self: h.refresh_tab(s), 0)
                Clock.schedule_once(self.updateStatus, 0)
                self.controller.posUpdate = False

            # change diagnose status
            self.controller.diagnosing = self.diagnose_popup.showing
            # update diagnose if needed
            if self.controller.diagnoseUpdate:
                Clock.schedule_once(self.updateDiagnose, 0)
                Clock.schedule_once(self._apply_estop_note_to_halt_popup, 0)
                self.controller.diagnoseUpdate = False

            if self.controller.loadNUM == LOAD_DIR:
                if self.controller.loadEOF or self.controller.loadERR or t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                    self._finish_machine_ls(t)
            if self.controller.loadNUM == LOAD_RM:
                if self.controller.loadEOF or self.controller.loadERR or t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                    deleting_file = getattr(self, "deleting_remote_file", self.file_popup.selected_machine_file)
                    delete_failed = self.controller.loadERR or t - self.short_load_time > SHORT_LOAD_TIMEOUT
                    if self.controller.loadERR:
                        Clock.schedule_once(
                            partial(self.loadError, tr._("Error deleting") + " '%s'!" % (deleting_file)), 0
                        )
                    elif t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                        Clock.schedule_once(
                            partial(self.loadError, tr._("Timeout deleting") + "'%s'!" % (deleting_file)), 0
                        )
                    self.controller.loadNUM = 0
                    self.controller.loadEOF = False
                    self.controller.loadERR = False
                    if not delete_failed:
                        self._remote_deleted_paths.append(deleting_file)
                    if not delete_failed and getattr(self, "pending_remote_delete_files", []):
                        Clock.schedule_once(self.removeNextRemoteFile, 0)
                    else:
                        removed = list(getattr(self, "_remote_deleted_paths", []))
                        self._remote_deleted_paths = []
                        self.pending_remote_delete_files = []
                        self.deleting_remote_file = ""
                        Clock.schedule_once(lambda _dt, paths=removed: self._after_remote_delete(paths), 0)
            if self.controller.loadNUM == LOAD_MV:
                if self.controller.loadEOF or self.controller.loadERR or t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                    if self.controller.loadERR:
                        Clock.schedule_once(
                            partial(
                                self.loadError,
                                tr._("Error renaming") + " '%s'!" % (self.file_popup.selected_machine_file),
                            ),
                            0,
                        )
                    elif t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                        Clock.schedule_once(
                            partial(
                                self.loadError,
                                tr._("Timeout renaming") + " '%s'!" % (self.file_popup.selected_machine_file),
                            ),
                            0,
                        )
                    self.controller.loadNUM = 0
                    self.controller.loadEOF = False
                    self.controller.loadERR = False
                    Clock.schedule_once(self.file_popup.refresh_machine, 0)
            if self.controller.loadNUM == LOAD_MKDIR:
                if self.controller.loadEOF or self.controller.loadERR or t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                    if self.controller.loadERR:
                        Clock.schedule_once(
                            partial(
                                self.loadError,
                                tr._("Error making dir:") + " '%s'!" % (self.input_popup.txt_content.text.strip()),
                            ),
                            0,
                        )
                    elif t - self.short_load_time > SHORT_LOAD_TIMEOUT:
                        Clock.schedule_once(
                            partial(
                                self.loadError,
                                tr._("Timeout making dir:") + " '%s'!" % (self.input_popup.txt_content.text.strip()),
                            ),
                            0,
                        )
                    self.controller.loadNUM = 0
                    self.controller.loadEOF = False
                    self.controller.loadERR = False
                    Clock.schedule_once(self.file_popup.refresh_machine, 0)
            if self.controller.loadNUM == LOAD_WIFI:
                if self.controller.loadEOF or self.controller.loadERR or t - self.wifi_load_time > WIFI_LOAD_TIMEOUT:
                    if self.controller.loadERR:
                        Clock.schedule_once(partial(self.loadWiFiError, tr._("Error getting WiFi info!")), 0)
                    elif t - self.wifi_load_time > WIFI_LOAD_TIMEOUT:
                        Clock.schedule_once(partial(self.loadWiFiError, tr._("Timeout getting WiFi info!")), 0)
                    self.controller.loadNUM = 0
                    self.controller.loadEOF = False
                    self.controller.loadERR = False
                    Clock.schedule_once(self.finishLoadWiFi, 0)
            if self.controller.loadNUM == LOAD_CONN_WIFI:
                if self.controller.loadEOF or self.controller.loadERR or t - self.wifi_load_time > WIFI_LOAD_TIMEOUT:
                    if self.controller.loadERR:
                        Clock.schedule_once(partial(self.loadConnWiFiError, ""), 0)
                    elif t - self.wifi_load_time > WIFI_LOAD_TIMEOUT:
                        Clock.schedule_once(partial(self.loadConnWiFiError, tr._("Timeout connecting WiFi!")), 0)
                    self.controller.loadNUM = 0
                    self.controller.loadEOF = False
                    self.controller.loadERR = False
                    Clock.schedule_once(self.finishLoadConnWiFi, 0)

            time.sleep(0.1)

    # -----------------------------------------------------------------------
    def open_del_confirm_popup(self):
        if self.file_popup.location == LOCATION_DEVICE:
            selected_files = list(self.file_popup.selected_device_paths)
        else:
            selected_files = list(self.file_popup.selected_machine_paths)
        if not selected_files:
            return
        self.confirm_popup.lb_title.text = tr._("Delete File or Dir")
        if len(selected_files) == 1:
            self.confirm_popup.lb_content.text = tr._("Confirm to delete file or dir") + "'%s'?" % (selected_files[0])
            if self.file_popup.location == LOCATION_DEVICE:
                self.confirm_popup.confirm = partial(self.removeLocalFiles, selected_files)
            else:
                self.confirm_popup.confirm = partial(self.removeRemoteFile, selected_files[0])
        else:
            preview = "\n".join(selected_files[:5])
            if len(selected_files) > 5:
                preview += "\n..."
            self.confirm_popup.lb_content.text = tr._("Confirm to delete %d selected files or dirs?") % len(
                selected_files
            )
            self.confirm_popup.lb_content.text += "\n\n%s" % preview
            if self.file_popup.location == LOCATION_DEVICE:
                self.confirm_popup.confirm = partial(self.removeLocalFiles, selected_files)
            else:
                self.confirm_popup.confirm = partial(self.removeRemoteFiles, selected_files)
        self.confirm_popup.cancel = None
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def open_halt_confirm_popup(self):
        app = App.get_running_app()

        # If playback was interrupted by halt, update resume at line with last executed line
        # Use playedlines if available, otherwise use the last tracked played_lines
        last_line = CNC.vars["playedlines"] if CNC.vars["playedlines"] > 0 else self.played_lines
        if last_line > 0:
            self.update_resume_at_line_from_played_line(
                last_line, play_percent_from_line(last_line, self.selected_file_line_count)
            )

        alarm_msg = CNC.vars.get("alarm_message", "")

        # Use UnlockPopup for halt_reason < 20 (machine doesn't require reset, only unlock)
        if CNC.vars["halt_reason"] < 20:
            if self.unlock_popup.showing:
                return

            if CNC.vars["halt_reason"] in HALT_REASON:
                self.unlock_popup.lb_title.text = (
                    tr._("Machine Is Halted: ") + "%s" % (HALT_REASON[CNC.vars["halt_reason"]])
                )
            else:
                self.unlock_popup.lb_title.text = tr._("Machine Is Halted!")

            if alarm_msg:
                self.unlock_popup.lb_content.text = alarm_msg
            else:
                self.unlock_popup.lb_content.text = tr._("Choose unlock option:")

            self.unlock_popup.unlock_stay = partial(self.unlockMachine)
            self.unlock_popup.unlock_safe_z = partial(self.unlockMachineAndMoveToSafeZ)
            self.unlock_popup.open(self)
            self._request_halt_estop_note()
            return

        # Use ConfirmPopup for halt_reason >= 20 (machine requires reset)
        if self.confirm_popup.showing:
            return

        if CNC.vars["halt_reason"] in HALT_REASON:
            self.confirm_popup.lb_title.text = (
                tr._("Machine Is Halted: ") + "%s" % (HALT_REASON[CNC.vars["halt_reason"]])
            )
        else:
            self.confirm_popup.lb_title.text = tr._("Machine Is Halted!")

        self.confirm_popup.cancel = None
        if CNC.vars["halt_reason"] > 40:
            action_text = tr._("Please manually switch off/on the machine!")
            self.confirm_popup.confirm = partial(self.resetMachine)
        elif CNC.vars["halt_reason"] > 20:
            action_text = tr._("Confirm to reset machine?")
            self.confirm_popup.confirm = partial(self.resetMachine)
        else:
            action_text = tr._("Confirm to unlock machine?")
            self.confirm_popup.confirm = partial(self.unlockMachine)

        if alarm_msg:
            self.confirm_popup.lb_content.text = alarm_msg + "\n" + action_text
        else:
            self.confirm_popup.lb_content.text = action_text

        self.confirm_popup.open(self)
        self._request_halt_estop_note()

    # -----------------------------------------------------------------------
    def _request_halt_estop_note(self):
        # Wait for diagnoseUpdate to apply
        self.controller.viewDiagnoseReport(True)

    # -----------------------------------------------------------------------
    def _apply_estop_note_to_halt_popup(self, *args):
        if getattr(self, "state", None) != "Alarm":
            return

        # Check if one of the two popups is opened
        if getattr(self.unlock_popup, "_is_open", False) or getattr(self.unlock_popup, "showing", False):
            popup = self.unlock_popup
        elif getattr(self.confirm_popup, "_is_open", False) or getattr(self.confirm_popup, "showing", False):
            popup = self.confirm_popup
        else:
            return

        title = popup.lb_title.text
        if not title or not (
            title.startswith(tr._("Machine Is Halted: ")) or title.startswith(tr._("Machine Is Halted!"))
        ):
            return

        note = tr._(
            "The emergency stop is engaged and may be the cause of this alarm. "
            "Disengage it before clearing the alarm or resetting the machine."
        )
        body = popup.lb_content.text or ""
        if body == note:
            base = ""
        elif body.startswith(note + "\n\n"):
            base = body[len(note) + 2 :]
        else:
            base = body

        show_note = CNC.vars.get("st_e_stop", 0) and CNC.vars["halt_reason"] != HALT_REASON_ESTOP
        if show_note:
            popup.lb_content.text = note if not base else note + "\n\n" + base
        else:
            popup.lb_content.text = base

    # -----------------------------------------------------------------------
    def open_sleep_confirm_popup(self):
        if self.confirm_popup.showing:
            return
        self.confirm_popup.lb_title.text = tr._("Machine Is Sleeping")
        self.confirm_popup.lb_content.text = tr._("Confirm to reset machine?")
        self.confirm_popup.cancel = None
        self.confirm_popup.confirm = partial(self.resetMachine)
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def _format_target_tool_text(self):
        """Return display text for the tool being requested in a tool-change popup."""
        tool_number = CNC.vars["target_tool"]
        if tool_number == ZPROBE_TOOL_NUMBER:
            return "Probe"
        if tool_number == LASER_TOOL_NUMBER:
            return "Laser"
        if tool_number == PROBE_3D_TOOL_NUMBER:
            return "3D Probe"
        if is_probe_tools_range(tool_number):
            return "Custom Probe"

        tool_def = self.tool_table.get(tool_number)
        tooltip = format_tool_tooltip(tool_def, markup=False, unit=self.document_unit) if tool_def else ""
        return tooltip if tooltip else str(tool_number)

    # -----------------------------------------------------------------------
    def open_tool_confirm_popup(self):
        if self.confirm_popup.showing:
            return
        target_tool = self._format_target_tool_text()
        target_collet_size = CNC.vars["target_collet_size"]
        target_collet_size_text = ("%g mm" % target_collet_size) if target_collet_size else ""

        app = App.get_running_app()
        if self.has_atc:
            # target is valid tool
            if CNC.vars["target_tool"] != -1:
                if CNC.vars["tool"] == -1:
                    if target_collet_size == 0:
                        self.confirm_popup.lb_title.text = tr._("Manual toolchange")
                        self.confirm_popup.lb_content.text = (
                            tr._("Insert tool: ")
                            + "%s\n\n" % (target_tool)
                            + tr._("Then press ' Confirm' or main button to clamp.\n")
                        )
                    else:
                        self.confirm_popup.lb_title.text = tr._("Manual toolchange")
                        self.confirm_popup.lb_content.text = (
                            tr._("Change to collet: ")
                            + "%s\n" % (target_collet_size_text)
                            + tr._("Insert tool: ")
                            + "%s\n" % (target_tool)
                            + tr._("Then press ' Confirm' or main button to clamp.\n")
                        )
                else:
                    self.confirm_popup.lb_title.text = tr._("Manual toolchange")
                    self.confirm_popup.lb_content.text = tr._(
                        "When the tool is clamped press ' Confirm' or main button to proceed.\nKeep your hands off the spindle unless you are willing to lose a finger!"
                    )
            else:
                if CNC.vars["tool"] != -1:
                    self.confirm_popup.lb_title.text = tr._("Hold tool")
                    self.confirm_popup.lb_content.text = tr._(
                        "Please hold the current tool and press ' Confirm' or main button to proceed"
                    )
                else:
                    if target_collet_size == 0:
                        self.confirm_popup.lb_title.text = tr._("Confirm empty")
                        self.confirm_popup.lb_content.text = tr._(
                            "When the collet is empty press ' Confirm' or main button to proceed"
                        )
                    else:
                        self.confirm_popup.lb_title.text = tr._("Confirm empty")
                        self.confirm_popup.lb_content.text = (
                            tr._("Change to collet: ")
                            + "%s\n" % (target_collet_size_text)
                            + tr._("When the collet is changed and empty press ' Confirm' or main button to proceed")
                        )
        else:
            self.confirm_popup.lb_title.text = tr._("Changing Tool")
            self.confirm_popup.lb_content.text = (
                tr._("Please change to tool: ")
                + "%s\n" % (target_tool)
                + tr._("Then press ' Confirm' or main button to proceed")
            )

        self.confirm_popup.cancel = partial(self.controller.abortCommand)
        self.confirm_popup.confirm = partial(self.changeTool)
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def resetMachine(self):
        self.controller.reset()

    # -----------------------------------------------------------------------
    def changeTool(self):
        self.controller.change()

    # -----------------------------------------------------------------------
    def unlockMachine(self):
        self.controller.unlock()

    def unlockMachineAndMoveToSafeZ(self):
        self.controller.unlock()
        self.controller.gotoSafeZ()

    # -----------------------------------------------------------------------
    def open_rename_input_popup(self):
        if self.file_popup.location == LOCATION_DEVICE:
            src = self.file_popup.selected_device_file
            if not src:
                return
            self.input_popup.lb_title.text = tr._("Change name") + "'%s' to:" % src
            self.input_popup.txt_content.text = ""
            self.input_popup.txt_content.password = False
            self.input_popup.confirm = partial(self.renameLocalFile, src)
            self.input_popup.open(self)
            return
        self.input_popup.lb_title.text = tr._("Change name") + "'%s' to:" % (self.file_popup.selected_machine_file)
        self.input_popup.txt_content.text = ""
        self.input_popup.txt_content.password = False
        self.input_popup.confirm = partial(self.renameRemoteFile, self.file_popup.selected_machine_file)
        self.input_popup.open(self)

    # -----------------------------------------------------------------------
    def open_newfolder_input_popup(self):
        self.input_popup.lb_title.text = tr._("Input new folder name:")
        self.input_popup.txt_content.text = ""
        self.input_popup.txt_content.password = False
        if self.file_popup.location == LOCATION_DEVICE:
            self.input_popup.confirm = self.createLocalDir
        else:
            self.input_popup.confirm = self.createRemoteDir
        self.input_popup.open(self)

    # -----------------------------------------------------------------------
    def open_wifi_password_input_popup(self):
        self.input_popup.lb_title.text = tr._("Input WiFi password of") + " %s:" % self.input_popup.cache_var1
        self.input_popup.txt_content.text = ""
        self.input_popup.txt_content.password = True
        self.input_popup.confirm = self.connectToWiFi
        self.input_popup.open(self)

    # -----------------------------------------------------------------------
    def check_and_upload(self):
        paths = self.file_popup.selected_files()
        if not paths:
            return
        firmware = bool(self.file_popup.firmware_mode)
        if firmware:
            filepath = paths[0]
            plan = self._firmware_plan(filepath)
            self.confirm_popup.lb_title.text = tr._("Install firmware")
            if plan.use_ota:
                self.confirm_popup.lb_content.text = tr._(
                    "This will send the ESP (mainboard) firmware to the machine over WiFi. "
                    "The machine will reboot to apply it. A WiFi connection is required. "
                    "Back up the machine configuration first if you have not already."
                )
            else:
                self.confirm_popup.lb_content.text = (
                    tr._(
                        "This will upload the selected firmware file to the machine as %s. "
                        "A machine reset is required to apply it. Back up the machine configuration first if you have not already."
                    )
                    % plan.remote_path
                )
            self.confirm_popup.cancel = None
            self.confirm_popup.confirm = partial(self._confirmed_firmware_upload, filepath)
            self.confirm_popup.open(self)
            return
        existing = [
            os.path.basename(path) for path in paths if self.file_popup.machine_listing_has(os.path.basename(path))
        ]
        folders = self._selected_folder_names()
        if self._open_transfer_confirm(paths, existing, folders, "upload", partial(self._start_uploads, paths)):
            return
        self._start_uploads(paths)

    def _start_uploads(self, paths):
        paths = [path for path in paths if path]
        if not paths:
            return
        if len(paths) == 1:
            self._batch_kind = None
            self._batch_upload = False
            self._pending_uploads = []
            self.uploadLocalFile(paths[0])
            return
        files = []
        for path in paths:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            files.append((path, size))
        self._batch_upload = True
        self._pending_uploads = list(paths)
        self._begin_batch_progress("upload", files)
        self._upload_next()

    def _upload_next(self, *_args):
        if getattr(self, "_batch_file_active", False):
            self._complete_current_batch_file()
            self._batch_file_active = False
        pending = getattr(self, "_pending_uploads", None)
        if not pending or getattr(self, "_batch_stop", False):
            self._batch_upload = False
            self._pending_uploads = []
            self._end_batch_progress()
            Clock.schedule_once(self.file_popup.refresh_machine, 0)
            return
        path = self._pending_uploads.pop(0)
        self._show_batch_file(self._batch_index)
        self._batch_file_active = True
        self.uploadLocalFile(path, callback=self._upload_next)

    def _confirmed_firmware_upload(self, filepath):
        self.file_popup.dismiss()
        self.start_firmware_install(filepath)

    def select_file(self, remote_path, local_cached_file_path):
        """Select a file that is already present both locally and remotely"""
        app = App.get_running_app()
        self.selected_local_filename = local_cached_file_path
        self.selected_remote_filename = remote_path

        Clock.schedule_once(partial(self._select_file_ui_update, remote_path, local_cached_file_path), 0)

    def _select_file_ui_update(self, remote_path, local_cached_file_path, *args):
        """Update UI elements on main thread"""
        app = App.get_running_app()
        self.wpb_play.value = 0

        Clock.schedule_once(
            partial(self.progressUpdate, 0, tr._("Loading file") + " \n%s" % self.selected_local_filename, True), 0
        )

        # Run load_gcode_file in background thread to avoid blocking UI, especially during decompression
        # Add a small delay to ensure file is ready, especially when called during decompression
        def load_file_delayed(dt):
            if os.path.exists(local_cached_file_path) and os.access(local_cached_file_path, os.R_OK):
                threading.Thread(target=self.load_gcode_file, args=(local_cached_file_path,), daemon=True).start()
            else:
                # Retry after a short delay if file is not ready
                Clock.schedule_once(load_file_delayed, 0.2)

        Clock.schedule_once(load_file_delayed, 0.1)

    def check_upload_and_select(self):
        filepath = self.file_popup.selected_device_file
        if not filepath or os.path.isdir(filepath):
            return
        filename = os.path.basename(os.path.normpath(filepath))
        if not is_job_file(filename):
            return
        if self.file_popup.machine_listing_has(filename):
            # show message popup
            self.confirm_popup.lb_title.text = tr._("File Already Exists")
            self.confirm_popup.lb_content.text = tr._("Confirm to overwrite file:") + " \n '%s'?" % (filename)
            self.confirm_popup.cancel = None
            self.confirm_popup.confirm = partial(self.uploadLocalFile, filepath, self.select_file)
            self.confirm_popup.open(self)
        else:
            self.uploadLocalFile(filepath, self.select_file)

    # -----------------------------------------------------------------------
    def view_local_file(self):
        filepath = self.file_popup.selected_device_file
        if not filepath or os.path.isdir(filepath):
            return
        if not is_job_file(os.path.basename(filepath)):
            return
        app = App.get_running_app()
        self.selected_local_filename = filepath
        self.selected_remote_filename = ""

        self.file_popup.dismiss()

        self.progress_popup.progress_value = 0
        self.progress_popup.btn_cancel.disabled = True
        self.progress_popup.progress_text = tr._("Opening local file") + "\n%s" % filepath
        self.progress_popup.open()

        threading.Thread(target=self.load_gcode_file, args=(filepath,), daemon=True).start()
        # Clock.schedule_once(partial(self.load_gcode_file, filepath), 0)

    # -----------------------------------------------------------------------
    def check_and_download(self):
        remote_path = self.file_popup.selected_machine_file
        if not remote_path or not is_job_file(os.path.basename(remote_path)):
            return
        remote_size = self.file_popup.selected_machine_filesize
        remote_post_path = remote_path.replace("/sd/", "").replace("\\sd\\", "")
        local_path = os.path.join(self.temp_dir, remote_post_path)
        app = App.get_running_app()
        self.selected_local_filename = local_path
        self.selected_remote_filename = remote_path
        self.wpb_play.value = 0

        self.downloading_file = remote_path
        self.downloading_size = remote_size
        self.downloading_config = False
        threading.Thread(target=self.doDownload, args=(remote_path, local_path)).start()

    # -----------------------------------------------------------------------
    def open_machine_file_editor(self):
        app = App.get_running_app()
        if app is None or self.state != "Idle":
            return
        remote_path = self.file_popup.selected_machine_file
        if not remote_path:
            return
        filename = os.path.basename(os.path.normpath(remote_path))
        if not is_editable_gcode_name(filename):
            return
        remote_post_path = remote_path.replace("/sd/", "").replace("\\sd\\", "")
        local_path = os.path.join(self.temp_dir, remote_post_path)
        self._machine_editor_original_remote = remote_path
        self.downloading_file = remote_path
        self.downloading_size = self.file_popup.selected_machine_filesize
        self.downloading_config = False
        threading.Thread(
            target=self._download_for_machine_editor,
            args=(remote_path, local_path),
            daemon=True,
        ).start()

    def _download_for_machine_editor(self, remote_path, local_path):
        result = self.doDownload(remote_path, local_path, show_progress=True, open_after=False)
        if result is not None and result >= 0:
            Clock.schedule_once(partial(self._open_machine_editor_popup, remote_path, local_path), 0)

    def _open_machine_editor_popup(self, remote_path, local_path, *args):
        try:
            with open(local_path, encoding="utf-8") as handle:
                content = handle.read()
        except OSError:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Download file error!"), False), 0)
            return
        self.file_browser_editor_popup.open_editor(
            editor_display_name(remote_path),
            content,
            title=tr._("Edit file on machine"),
            on_save=self.save_machine_file_editor,
        )

    def save_machine_file_editor(self, filename, content):
        app = App.get_running_app()
        if app is None or self.state != "Idle":
            return
        new_name = (filename or "").strip()
        if not new_name:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Filename is required"), False), 0)
            return
        if os.path.basename(new_name) != new_name or ".." in new_name or new_name in (".", ".."):
            Clock.schedule_once(partial(self.show_message_popup, tr._("Invalid filename"), False), 0)
            return
        if not is_editable_gcode_name(new_name):
            Clock.schedule_once(partial(self.show_message_popup, tr._("Only G-code files can be edited"), False), 0)
            return

        original_remote = self._machine_editor_original_remote
        if not original_remote:
            return
        machine_dir = self.file_popup.machine_dir
        new_remote = os.path.join(machine_dir, new_name).replace("\\", "/")
        renamed = machine_path_key(original_remote) != machine_path_key(new_remote)
        if renamed and self.file_popup.machine_listing_has(new_name):
            self.confirm_popup.lb_title.text = tr._("File Already Exists")
            self.confirm_popup.lb_content.text = tr._("Confirm to overwrite file:") + " \n '%s'?" % (new_name)
            self.confirm_popup.cancel = None
            self.confirm_popup.confirm = partial(self._perform_machine_file_editor_save, new_remote, content)
            self.confirm_popup.open()
            return
        self._perform_machine_file_editor_save(new_remote, content)

    def _perform_machine_file_editor_save(self, new_remote, content):
        original_remote = self._machine_editor_original_remote
        renamed = machine_path_key(original_remote) != machine_path_key(new_remote)
        remote_post_path = new_remote.replace("/sd/", "").replace("\\sd\\", "")
        local_path = os.path.join(self.temp_dir, remote_post_path)
        try:
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            with open(local_path, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
        except OSError:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Upload file error!"), False), 0)
            return

        app = App.get_running_app()
        # Reload only for in-place edits; a new filename is saved as a copy.
        self._machine_editor_was_loaded = not renamed and machine_path_key(
            self.selected_remote_filename or ""
        ) == machine_path_key(original_remote)
        self.file_browser_editor_popup.dismiss()

        def after_upload(remote, local):
            if self._machine_editor_was_loaded:
                self.select_file(remote, local)

        self.uploadLocalFile(local_path, after_upload, remote_path=new_remote)

    def open_local_file_editor(self):
        path = self.file_popup.selected_device_file
        if not path or os.path.isdir(path):
            return
        filename = os.path.basename(os.path.normpath(path))
        if not is_plain_gcode_name(filename):
            return
        try:
            with open(path, encoding="utf-8") as handle:
                content = handle.read()
        except (OSError, UnicodeError):
            Clock.schedule_once(partial(self.show_message_popup, tr._("Could not read file"), False), 0)
            return
        self._local_editor_original_path = path
        self.file_browser_editor_popup.open_editor(
            filename,
            content,
            title=tr._("Edit file on this device"),
            on_save=self.save_local_file_editor,
        )

    def save_local_file_editor(self, filename, content):
        new_name = (filename or "").strip()
        if not new_name:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Filename is required"), False), 0)
            return
        if os.path.basename(new_name) != new_name or ".." in new_name or new_name in (".", ".."):
            Clock.schedule_once(partial(self.show_message_popup, tr._("Invalid filename"), False), 0)
            return
        if not is_plain_gcode_name(new_name):
            Clock.schedule_once(partial(self.show_message_popup, tr._("Only G-code files can be edited"), False), 0)
            return

        original = self._local_editor_original_path
        if not original:
            return
        dest = local_sibling_path(original, new_name)
        if not dest:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Invalid filename"), False), 0)
            return
        renamed = not same_local_path(original, dest)
        if renamed and os.path.exists(dest):
            self.confirm_popup.lb_title.text = tr._("File Already Exists")
            self.confirm_popup.lb_content.text = tr._("Confirm to overwrite file:") + " \n '%s'?" % (new_name)
            self.confirm_popup.cancel = None
            self.confirm_popup.confirm = partial(self._perform_local_file_editor_save, dest, content)
            self.confirm_popup.open()
            return
        self._perform_local_file_editor_save(dest, content)

    def _perform_local_file_editor_save(self, dest, content):
        original = self._local_editor_original_path
        renamed = not same_local_path(original, dest)
        try:
            with open(dest, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
        except OSError:
            Clock.schedule_once(partial(self.show_message_popup, tr._("Could not save file"), False), 0)
            return

        remote = getattr(self, "selected_remote_filename", "") or ""
        local = getattr(self, "selected_local_filename", "") or ""
        was_preview = not renamed and is_local_preview(remote, local) and same_local_path(local, original)
        self.file_browser_editor_popup.dismiss()
        if was_preview:
            self._reload_edited_local_preview(dest)
            return
        self.file_popup.list_device_dir(self.file_popup.device_dir)

    def _reload_edited_local_preview(self, path):
        app = App.get_running_app()
        self.selected_local_filename = path
        self.selected_remote_filename = ""
        self.file_popup.dismiss()
        self.progress_popup.progress_value = 0
        self.progress_popup.btn_cancel.disabled = True
        self.progress_popup.progress_text = tr._("Opening local file") + "\n%s" % path
        self.progress_popup.open()
        threading.Thread(target=self.load_gcode_file, args=(path,), daemon=True).start()

    # -----------------------------------------------------------------------
    def check_and_save_to_device(self):
        paths = self.file_popup.selected_files()
        if not paths:
            return
        dest_dir = self.file_popup.device_dir
        if not dest_dir:
            return
        jobs = []
        existing = []
        for remote_path in paths:
            filename = os.path.basename(os.path.normpath(remote_path))
            dest = os.path.join(dest_dir, filename)
            jobs.append((remote_path, dest))
            if self.file_popup.device_has_file(filename):
                existing.append(filename)
        folders = self._selected_folder_names()
        if self._open_transfer_confirm(paths, existing, folders, "download", partial(self._start_downloads, jobs)):
            return
        self._start_downloads(jobs)

    def _selected_folder_names(self):
        popup = self.file_popup
        names = []
        for path in popup.selected_folders():
            names.append(os.path.basename(os.path.normpath(path)))
        return names

    def _open_transfer_confirm(self, paths, existing, folders, kind, on_confirm):
        message = transfer_confirm_message(paths, existing, folders, kind)
        if message is None:
            return False
        title, body = message
        self.confirm_popup.lb_title.text = title
        self.confirm_popup.lb_content.text = body
        self.confirm_popup.cancel = None
        self.confirm_popup.confirm = on_confirm
        self.confirm_popup.open(self)
        return True

    def _start_downloads(self, jobs):
        jobs = [(remote, dest) for remote, dest in jobs if remote and dest]
        if not jobs:
            return
        if len(jobs) == 1:
            remote_path, dest = jobs[0]
            self.save_machine_file_to_device(remote_path, dest)
            return
        files = [(remote, self.file_popup._size_for_path(remote)) for remote, _dest in jobs]
        self._batch_download_jobs = list(jobs)
        self._begin_batch_progress("download", files)
        threading.Thread(target=self._download_files_worker, args=(jobs,), daemon=True).start()

    def _download_files_worker(self, jobs):
        for remote_path, dest in jobs:
            if getattr(self, "_batch_stop", False):
                break
            self.downloading_file = remote_path
            self.downloading_size = self.file_popup._size_for_path(remote_path)
            self.downloading_config = False
            result = self.doDownload(remote_path, dest, show_progress=True, open_after=False)
            if result is None or result < 0 or getattr(self, "_batch_stop", False):
                break
            # Progress events are already queued. Count the file on the UI thread
            # before the next download posts progress, or the finished file's final
            # percent is painted onto the next file.
            self._finish_batch_file_on_ui()
        Clock.schedule_once(self._end_batch_progress, 0)

    def _finish_batch_file_on_ui(self):
        done = threading.Event()

        def _finish(_dt):
            try:
                self._complete_current_batch_file()
            except Exception:
                logger.exception("Could not update batch download progress")
            finally:
                done.set()

        Clock.schedule_once(_finish, 0)
        done.wait()

    def save_machine_file_to_device(self, remote_path, dest):
        if not remote_path or not dest:
            return
        self.downloading_file = remote_path
        self.downloading_size = self.file_popup.selected_machine_filesize
        self.downloading_config = False
        threading.Thread(target=self.doDownload, args=(remote_path, dest), kwargs={"open_after": False}).start()

    # -----------------------------------------------------------------------
    def start_back_up_config(self):
        # Workaround for the fact that backup isn't a proper setting. If we don't clear it, the
        # settings panel will show a selected value like "Back up files now" and won't allow
        # another backup to run until the controller is restarted.
        for panel in self.config_popup.settings_panel.interface.content.panels.values():
            for item in panel.children:
                if (
                    hasattr(item, "section")
                    and item.section == "Backup"
                    and hasattr(item, "key")
                    and item.key == "backup"
                ):
                    item.value = ""

        self.backing_up_config = True
        self.downloading_config = False
        self._backup_md5_mismatches = []
        Clock.schedule_once(partial(self.progressStart, tr._("Downloading config files..."), None), 0)

        self.fill_remote_dir_callback = self.download_config_files
        self.fill_remote_dir_callback_path = "/sd"
        self.file_popup.list_machine_dir("/sd")

    # -----------------------------------------------------------------------
    def download_config_files(self, remote_paths):
        if not self.backing_up_config:
            return
        matching_paths = matching_backup_paths(remote_paths)
        if not matching_paths:
            Clock.schedule_once(self._abort_config_backup, 0)
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("No configuration files were found on the machine."), False),
                0.1,
            )
            return

        local_paths = []
        progress = 0.0
        step = 100.0 / len(matching_paths)
        for remote_path in matching_paths:
            local_path = os.path.join(self.temp_dir, os.path.basename(remote_path))
            local_paths.append(local_path)
            logger.debug(f"Downloading config file {remote_path} to {local_path}")
            Clock.schedule_once(
                partial(self.progressUpdate, progress, tr._("Downloading") + " \n%s" % remote_path, True), 0
            )
            download_result = self.doDownload(remote_path, local_path, show_progress=False, open_after=False)
            if download_result is None or download_result < 0:
                Clock.schedule_once(self._abort_config_backup, 0)
                return
            progress += step
            Clock.schedule_once(
                partial(self.progressUpdate, progress, tr._("Downloading") + " \n%s" % remote_path, True), 0
            )

            # Delay to avoid breaking communication with the machine
            time.sleep(1.5)

        Clock.schedule_once(partial(self.choose_back_up_config_destination, local_paths), 0)

    # -----------------------------------------------------------------------
    def choose_back_up_config_destination(self, local_paths, *args):
        self.progressFinish()
        self.pick_file_popup = None

        def on_confirm(popup, dest):
            popup.dismiss()
            folder = dest if os.path.isdir(dest) else os.path.dirname(dest)
            self.finish_backing_up_config(local_paths, folder, None)

        open_local_file_picker(
            title=tr._("Choose where to back up your machine configuration"),
            on_confirm=on_confirm,
            on_cancel=self._cancel_config_backup_picker,
            confirm_label=tr._("Select"),
            size_hint=(0.82, 0.85),
            folder_only=True,
        )

    def _cancel_config_backup_picker(self):
        if self.pick_file_popup is not None:
            self.pick_file_popup.dismiss()
            self.pick_file_popup = None
        self._abort_config_backup()

    def _abort_config_backup(self, *args):
        self.progressFinish()
        self.backing_up_config = False
        self.downloading_config = False
        self._backup_md5_mismatches = []
        self.fill_remote_dir_callback = None
        self.file_popup.restore_machine_root()

    def _warn_video_download_md5(self, remote_path):
        logger.warning(
            "Kept %s despite an MD5 mismatch. This is a known issue with video file downloads from the Makera ESP32.",
            remote_path,
        )

    def _note_config_backup_md5_mismatch(self, filename):
        name = str(filename or "").strip()
        if not name:
            return
        mismatches = getattr(self, "_backup_md5_mismatches", None)
        if mismatches is None:
            mismatches = []
            self._backup_md5_mismatches = mismatches
        if name not in mismatches:
            mismatches.append(name)
        logger.warning(
            "Config backup kept %s despite an MD5 mismatch. Some machines ship with factory checksum mismatches.",
            name,
        )

    def _config_backup_md5_warning_message(self, filenames):
        files = [str(name) for name in filenames if str(name).strip()]
        note = tr._(
            "It has been observed that some machines have been shipped with mismatching "
            "MD5 checksums from the factory, so this might be normal. It's recommended to manually verify the downloaded file."
        )
        if len(files) == 1:
            detail = tr._("The MD5 checksum for '%s' did not match the MD5 of the downloaded file.") % files[0]
        else:
            detail = tr._("The MD5 checksum failed for:\n%s") % "\n".join(files)
        return tr._("Configuration files backed up successfully.") + "\n\n" + detail + "\n\n" + note

    # -----------------------------------------------------------------------
    def finish_backing_up_config(self, downloaded_file_paths, selected_dir, _selected_file):
        if self.pick_file_popup is not None:
            self.pick_file_popup.dismiss()
            self.pick_file_popup = None
        if not selected_dir or not downloaded_file_paths:
            self._abort_config_backup()
            return

        failed = False
        for source_file_path in downloaded_file_paths:
            dest_file_path = os.path.join(selected_dir, os.path.basename(source_file_path))
            try:
                shutil.copyfile(source_file_path, dest_file_path)
            except Exception as e:
                failed = True
                Clock.schedule_once(
                    partial(
                        self.show_message_popup,
                        tr._("Couldn't back up '%s'. The error was:\n\n%s") % (source_file_path, e),
                        False,
                    ),
                    0,
                )
                logger.error("Error backing up config file: %s", e)

        self.backing_up_config = False
        self.downloading_config = False
        self.file_popup.restore_machine_root()
        md5_mismatches = list(getattr(self, "_backup_md5_mismatches", None) or [])
        self._backup_md5_mismatches = []
        if not failed and md5_mismatches:
            Clock.schedule_once(
                partial(
                    self.show_message_popup,
                    self._config_backup_md5_warning_message(md5_mismatches),
                    False,
                ),
                0,
            )
        elif not failed:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Configuration files backed up successfully."), False), 0
            )

    # -----------------------------------------------------------------------
    def download_config_file(self):
        self.downloading_size = 1024 * 5
        self.downloading_config = True
        self.downloading_file = REMOTE_CONFIG_PATH
        self._confirmed_config_snapshot = None
        local_path = self._machine_config_cache_path()
        app = App.get_running_app()
        history = getattr(app, "config_history", None)
        machine_key = self.machine_config_history_key() if history is not None else None
        # A transport object can be reused on reconnect; its receive thread
        # identifies the open link that owns these downloaded bytes.
        link = getattr(self.controller, "thread", None)

        def record_snapshot(path):
            if getattr(self.controller, "thread", None) is not link:
                return
            if self.machine_config_history_key() != machine_key:
                return
            try:
                snapshot = history.record(machine_key, path)
            except OSError:
                logger.exception("Could not save machine config history")
            else:
                self._confirmed_config_snapshot = (link, machine_key, snapshot)

        threading.Thread(
            target=self.doDownload,
            args=(REMOTE_CONFIG_PATH, local_path),
            kwargs={"on_config_downloaded": record_snapshot if machine_key is not None else None},
        ).start()

    # -----------------------------------------------------------------------
    def finishLoadConfig(self, success, *args):
        self.downloading_config = False
        if success:
            try:
                self.setting_list.clear()
                self.load_machine_config_defaults()
                # caching config file
                config_path = self._machine_config_cache_path()
                if not os.path.exists(config_path):
                    raise FileNotFoundError(f"Cached config not found: {config_path}")
                with open(config_path) as f:
                    config_string = "[dummy_section]\n" + f.read()
                # remove notes
                config_string = re.sub(r"#.*", "", config_string)
                # replace spaces to =
                config_string = re.sub(r"([a-zA-Z])( |\t)+([a-zA-Z0-9-])", r"\1=\3", config_string)

                setting_config = ConfigParser(allow_no_value=True)
                setting_config.read_string(config_string)
                for section_name in setting_config.sections():
                    for key, value in setting_config.items(section_name):
                        try:
                            self.setting_list[key.strip()] = value.strip()
                        except AttributeError:
                            Clock.schedule_once(
                                partial(
                                    self.load_error,
                                    tr._(
                                        "Error loading machine config setting. Possibly malformed value.\nSkipping setting key: "
                                    )
                                    + str(key),
                                ),
                                0,
                            )

                self.load_coordinates()
                self.load_laser_offsets()
                self.setting_change_list = {}

                self.config_loaded = self.load_machine_config()
                self._config_download_failures = 0
                if not self.config_loaded:
                    # Applying settings failed; retrying the download cannot fix panel/schema mismatches.
                    self._config_apply_failed = True
                self.config_popup.btn_apply.disabled = len(self.setting_change_list) == 0
                if getattr(self.gcode_viewer, "high_precision_time_estimate", False) and (
                    self.gcode_viewer.raw_linenumbers and self.gcode_viewer.raw_feed_rates
                ):
                    self.gcode_viewer._compute_line_times_async(show_progress=False)
            except Exception as e:
                logger.exception("Failed to load machine config")
                self.config_loaded = False
                self._config_apply_failed = True
                self.controller.log.put((Controller.MSG_ERROR, tr._("Failed to load config file: {}").format(e)))
            finally:
                self.config_loading = False
        else:
            self.config_loading = False
            self._config_download_failures += 1
            self.controller.log.put((Controller.MSG_ERROR, tr._("Download config file error")))
            if self._config_download_failures >= MAX_CONFIG_DOWNLOAD_ATTEMPTS:
                logger.error(
                    "Giving up config download after %s failed attempts",
                    self._config_download_failures,
                )
            # self.controller.close()

        # Preserve selected file only when reconnecting to the same machine.
        # finishLoadConfig() can be called on reconnect; resume-at-line depends on
        # loaded self.lines matching selection (_last_loaded_file_key). If the user
        # connects to a different machine (different IP/COM port), clear the job
        # including the file view, tool-change flags, and 3D simulation.
        app = App.get_running_app()
        current_key = self._get_current_machine_connection_key()
        if self._selected_file_machine_key is None:
            self._selected_file_machine_key = current_key
        elif current_key != self._selected_file_machine_key:
            self.selected_local_filename = ""
            self.selected_remote_filename = ""
            self._last_loaded_file_key = None
            self._selected_file_machine_key = current_key
            self.clear_selection()
            self.apply_bed_settings()
        self.updateStatus()
        Clock.schedule_once(lambda _dt: self.probe_sd_videos_dir(), 0.5)

    def _get_current_machine_connection_key(self):
        """Return a stable identifier for the current machine connection."""
        try:
            conn_type = self.controller.connection_type
        except Exception:
            return None

        addr = None
        try:
            addr = self.controller.connection_address
        except Exception:
            addr = None

        if conn_type == CONN_WIFI:
            return f"wifi:{addr}" if addr else "wifi"
        if conn_type == CONN_USB:
            return f"usb:{addr}" if addr else "usb"
        return str(conn_type)

    def _machine_config_cache_path(self):
        """Return a per-machine path for the cached /sd/config.txt copy."""
        key = self._get_current_machine_connection_key() or "unknown"
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(key))
        return os.path.join(self.temp_dir, f"config_{safe}.txt")

    def machine_config_history_key(self):
        """Identify the live connection without using the global reconnect settings."""
        controller = self.controller
        address = getattr(controller, "connection_address", None)
        stream = controller.stream
        if (
            not address
            or stream is None
            or getattr(self, "_wifi_connect_in_progress", False)
            or getattr(self, "_usb_connect_in_progress", False)
        ):
            return None
        if controller.connection_type == CONN_WIFI:
            host, port = split_host_port(address)
            return f"wifi:{host.casefold()}:{port}" if host else None
        if controller.connection_type != CONN_USB:
            return None
        identity = getattr(self, "_usb_history_identity", None)
        if identity is not None and Utils.same_usb_device_path(identity[0], address):
            return identity[1]

        from .USBBulkStream import is_usb_bulk_address

        if is_usb_bulk_address(address):
            # A serial-less or cloned bulk URL is not a device path. Use the
            # actual port topology if libusb can identify the connected port.
            device = getattr(stream, "dev", None)
            bus = getattr(device, "bus", None)
            ports = getattr(device, "port_numbers", None)
            if bus is None or not ports:
                return None
            return f"usb:bulk-port:{bus}:{'.'.join(map(str, ports))}"
        path = address.casefold() if sys.platform.startswith("win") else address
        return f"usb:path:{path}"

    def confirmed_config_snapshot(self, machine_key):
        """Return the snapshot verified on this link, if the config is still known."""
        confirmed = getattr(self, "_confirmed_config_snapshot", None)
        if confirmed is not None:
            link, key, snapshot = confirmed
            if key == machine_key and link is getattr(self.controller, "thread", None):
                return snapshot

    def _gcode_thumbnail_cache(self):
        cache = thumbnail_cache_for_app()
        if cache is not None:
            return cache
        app = App.get_running_app()
        if app is None:
            return None
        return thumbnail_cache_for_app(app.user_data_dir)

    def _machine_listing_identity(self, remote_path):
        """Return ``(size, date_raw)`` from the current machine listing."""
        norm = os.path.normpath(remote_path or "").replace("\\", "/")
        for entry in getattr(self.file_popup, "_machine_entries", None) or []:
            path = os.path.normpath(entry.get("path") or "").replace("\\", "/")
            if path == norm:
                return int(entry.get("size") or 0), str(entry.get("date_raw") or "")
        return None, None

    def _ingest_machine_gcode_thumbnail(self, remote_path, local_path):
        if not thumbnails_enabled():
            return
        if self.file_popup.firmware_mode or self.downloading_config or self.backing_up_config:
            return
        if not is_gcode_path(remote_path) and not is_gcode_path(local_path):
            return
        cache = self._gcode_thumbnail_cache()
        if cache is None:
            return
        conn = self._get_current_machine_connection_key() or "unknown"
        size, date_raw = self._machine_listing_identity(remote_path)
        if size is None:
            try:
                size = os.path.getsize(local_path)
            except OSError:
                return
            date_raw = ""
        cache.ingest_file(local_path, machine_cache_key(conn, remote_path), size, date_raw)

    def queue_machine_thumbnail(self, remote_path, source_file):
        self._pending_machine_thumb = (os.path.normpath(remote_path or ""), source_file)

    def flush_pending_machine_thumbnail(self):
        if not thumbnails_enabled():
            return
        pending = self._pending_machine_thumb
        if not pending:
            return
        remote_path, source_file = pending
        size, date_raw = self._machine_listing_identity(remote_path)
        if size is None:
            return
        self._pending_machine_thumb = None
        if self.file_popup.firmware_mode or self.backing_up_config:
            return
        source = source_file[:-3] if str(source_file).endswith(".lz") else source_file
        if not is_gcode_path(source) and not is_gcode_path(remote_path):
            return
        cache = self._gcode_thumbnail_cache()
        if cache is None:
            return
        conn = self._get_current_machine_connection_key() or "unknown"
        cache.ingest_file(source, machine_cache_key(conn, remote_path), size, date_raw)

    # -----------------------------------------------------------------------
    def doDownload(self, remote_path, local_path, show_progress=True, open_after=True, *, on_config_downloaded=None):
        app = App.get_running_app()
        was_config_download = self.downloading_config
        # Config backup reuses downloading_config so /sd is not added to recents, but those
        # files must not be applied as settings or opened in the viewer.
        apply_config = was_config_download and open_after
        was_backup = self.backing_up_config
        if not self.downloading_config and not os.path.exists(os.path.dirname(local_path)):
            # os.mkdir(os.path.dirname(local_path))
            os.makedirs(os.path.dirname(local_path))
        tmp_filename = local_path + ".tmp"
        # Only use a temp file for MD5 skip when it is a copy of the real local file.
        # Orphan .tmp leftovers must not suppress a real download.
        if os.path.exists(local_path):
            shutil.copyfile(local_path, tmp_filename)
        elif os.path.exists(tmp_filename):
            try:
                os.remove(tmp_filename)
            except OSError:
                pass

        if show_progress and getattr(self, "_batch_kind", None) != "download":
            Clock.schedule_once(
                partial(
                    self.progressStart,
                    tr._("Load config...") if self.downloading_config else (tr._("Checking") + " \n%s" % local_path),
                    None if self.downloading_config else self.cancelProcessingFile,
                ),
                0,
            )
        self.downloading = True
        # None = error/abort; never use False — `False >= 0` is True in Python.
        download_result = None
        md5_failed = False
        try:
            md5 = Utils.md5(tmp_filename) if os.path.exists(tmp_filename) else ""
            # Makera framed transfer: pause RX before the download command so
            # streamIO cannot steal the MD5 / file frames from XMODEM.
            # Smoothie/XMODEM legacy: send first, then pause (OEM timing).
            if self.controller.comms.uses_framed_transfer:
                self.controller.pauseStream(0.0)
                self.controller.downloadCommand(remote_path)
                progress_cb = self.downloadCallback_framed if show_progress else None
            else:
                self.controller.downloadCommand(remote_path)
                self.controller.pauseStream(0.2)
                progress_cb = partial(self.downloadCallback, remote_path) if show_progress else None
            download_result = self.controller.stream.download(tmp_filename, md5, progress_cb)
            md5_failed = bool(
                getattr(getattr(getattr(self.controller, "stream", None), "modem", None), "download_md5_failed", False)
            )
        except Exception:
            logger.error(sys.exc_info()[1])
            download_result = None
            md5_failed = False
            self.controller.resumeStream()
            self.downloading = False

        self.controller.resumeStream()
        self.downloading = False

        self.heartbeat_time = time.time()

        # The Makera ESP32 advertises a digest for /sd/video and /sd/videos files
        # that does not match the bytes. The file is fine; keep it and warn.
        if (
            download_result is None
            and md5_failed
            and is_machine_video_path(remote_path)
            and os.path.exists(tmp_filename)
        ):
            self._warn_video_download_md5(remote_path)
            try:
                kept_size = os.path.getsize(tmp_filename)
            except OSError:
                kept_size = 1
            download_result = kept_size if kept_size > 0 else 1
        # Factory images sometimes advertise an MD5 that does not match the file.
        # Keep the received bytes and let the backup finish; warn after it completes.
        elif download_result is None and was_backup and md5_failed and os.path.exists(tmp_filename):
            self._note_config_backup_md5_mismatch(remote_path)
            try:
                kept_size = os.path.getsize(tmp_filename)
            except OSError:
                kept_size = 1
            download_result = kept_size if kept_size > 0 else 1

        if download_result is None:
            if os.path.exists(tmp_filename):
                os.remove(tmp_filename)
            # show message popup
            if apply_config:
                Clock.schedule_once(partial(self.finishLoadConfig, False), 0.1)
                error_msg = (
                    tr._(
                        "Download config file error! The file MD5 hash doesn't match what is expected. "
                        "Possibly corruption occured during transfer or on SD card."
                    )
                    if md5_failed
                    else tr._("Download config file error!")
                )
                Clock.schedule_once(partial(self.show_message_popup, error_msg, False), 0.2)
            else:
                error_msg = (
                    tr._(
                        "Download file error! MD5 hash doesn't match what is expected. "
                        "Possible corruption during transfer or on SD card."
                    )
                    if md5_failed
                    else tr._("Download file error!")
                )
                error_msg += self._batch_unstarted_note()
                Clock.schedule_once(partial(self.show_message_popup, error_msg, False), 0)
        elif download_result >= 0:
            if download_result > 0:
                # download success
                if os.path.exists(local_path):
                    os.remove(local_path)
                os.rename(tmp_filename, local_path)
            else:
                # MD5 matched: firmware reports "Download canceled by Controller!" for this
                # intentional FILE_CAN; keep/promote the local cache instead of re-fetching.
                if not os.path.exists(local_path) and os.path.exists(tmp_filename):
                    os.rename(tmp_filename, local_path)
                elif os.path.exists(tmp_filename):
                    os.remove(tmp_filename)
                if apply_config:
                    logger.info("Config unchanged (MD5 match), using cached file")
                    self.controller.log.put(
                        (Controller.MSG_NORMAL, tr._("Config unchanged (MD5 match), using cached file"))
                    )
            if apply_config:
                if on_config_downloaded is not None and not was_backup and remote_path == REMOTE_CONFIG_PATH:
                    on_config_downloaded(local_path)
                if show_progress:
                    Clock.schedule_once(partial(self.progressUpdate, 100, "", True), 0)
                Clock.schedule_once(partial(self.finishLoadConfig, True), 0.1)

                if show_progress:
                    Clock.schedule_once(
                        partial(self.progressUpdate, 100, tr._("Synchronize version and time..."), True), 0
                    )
                Clock.schedule_once(self.controller.queryTime, 0.1)
                if app is None or not self.model:
                    Clock.schedule_once(self.controller.queryModel, 0.2)
                if not self.fw_version:
                    Clock.schedule_once(self.controller.queryVersion, 0.3)
                self.filetype = ""
                Clock.schedule_once(self.controller.queryFtype, 0.4)
                # Schedule a one off diagnostic command to get the machine's extended state
                Clock.schedule_once(self.controller.viewDiagnoseReport, 0.5)
                # Baud upgrade after config + sync commands have had time to finish.
                Clock.schedule_once(self.attempt_usb_baud_upgrade_if_eligible, 2.0)
            elif open_after:
                if show_progress:
                    Clock.schedule_once(
                        partial(self.progressUpdate, 0, tr._("Open cached file") + " \n%s" % local_path, True), 0
                    )
                # Decompress QuickLZ in place first; ingesting the compressed
                # payload would cache a false "no preview" hit.
                self.load_gcode_file(local_path)
                self._ingest_machine_gcode_thumbnail(remote_path, local_path)
            else:
                if self._decompress_downloaded_file_in_place(
                    local_path,
                    integrity_label=remote_path if was_backup or is_machine_video_path(remote_path) else None,
                ):
                    self._ingest_machine_gcode_thumbnail(remote_path, local_path)

            if not was_config_download and not was_backup:
                self.update_recent_remote_dir_list(os.path.dirname(remote_path))

        elif download_result < 0:
            if os.path.exists(tmp_filename):
                os.remove(tmp_filename)
            self.controller.log.put((Controller.MSG_NORMAL, tr._("Downloading is canceled manually.")))
            if apply_config:
                Clock.schedule_once(partial(self.finishLoadConfig, False), 0)

        if show_progress and getattr(self, "_batch_kind", None) != "download":
            self._schedule_progress_finish(0.1)
        return download_result

    def _apply_detected_firmware(self, version, community, *_args):
        """Publish a firmware version onto Kivy properties. Main thread only."""
        self._community_firmware = bool(community)
        # A hidden connection keeps the version until its tab is shown.
        if not getattr(self, "_foreground", True):
            self._firmware_published = False
            return
        app = App.get_running_app()
        if app is None:
            return
        self._firmware_published = True
        self.is_community_firmware = bool(community)
        self.fw_version_digitized = Utils.digitize_v(version) if version else 0

        # Stock values match makera.kv
        # Community firmware adds "3D Probe" and "Laser".
        change_values = [
            "Probe",
            *(["3D Probe"] if self.is_community_firmware else []),
            *(f"Tool: {i}" for i in range(1, 7)),
            *(["Laser"] if self.is_community_firmware else []),
            "Custom",
        ]
        self.tool_drop_down.change_dropdown.values = change_values
        self.tool_drop_down.set_dropdown.values = ["Empty", *change_values]

        self.onFirmwareDetected(version)
        self._refresh_firmware_update_state()

    def onFirmwareDetected(self, version, *args):
        app = App.get_running_app()
        if Config.get("carvera", "show_firmware_check") != "1":
            return
        if not self.is_community_firmware:
            content = BoxLayout(orientation="vertical", padding=dp(15))
            lbl = Label(
                text=tr._(
                    "This machine is not running the Community Firmware.\nComplete functionality is available when using both Community Firmware and Community Controller."
                ),
                halign="center",
                valign="middle",
            )
            lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            content.add_widget(lbl)
            btns = BoxLayout(size_hint_y=0.4)
            popup = Popup(
                title=tr._("Stock Firmware Detected"), content=content, size_hint=(0.5, 0.4), auto_dismiss=False
            )
            btn_information = Button(text=tr._("More Information"))
            btn_information.bind(
                on_release=lambda *a: (
                    webbrowser.open(
                        resolve_documentation_url("https://carvera-community.gitbook.io/docs/compatibility")
                    ),
                    popup.dismiss(),
                )
            )
            btn_dont_show = Button(text=tr._("Don't Show Again"))
            btn_dont_show.bind(
                on_release=lambda *a: (
                    config_write_one("carvera", "show_firmware_check", "0"),
                    popup.dismiss(),
                )
            )
            btn_continue = Button(text=tr._("Continue"))
            btn_continue.bind(on_release=lambda *a: popup.dismiss())
            btns.add_widget(btn_information)
            btns.add_widget(btn_dont_show)
            btns.add_widget(btn_continue)
            content.add_widget(btns)
            popup.open()

        # Warn when community firmware major.minor is ahead of the controller.
        # Skip for unversioned controllers (0.0.0) and date-based YYYY.dev builds.
        fw_v = Utils.digitize_v(version) if version else 0
        ctl_v = Utils.digitize_v(self.ctl_version) if self.ctl_version else 0
        fw_major, ctl_major = fw_v // 1_000_000, ctl_v // 1_000_000
        if (
            self.is_community_firmware
            and fw_v
            and ctl_v
            and not (fw_major >= 2026 and ctl_major >= 2026)
            and fw_v // 1000 > ctl_v // 1000
        ):
            content = BoxLayout(orientation="vertical", padding=dp(15))
            lbl = Label(
                text=tr._(
                    "This is an unsupported configuration.\n"
                    "The machine firmware is newer than this Controller.\n\n"
                    "Firmware: v%s\n"
                    "Controller: v%s\n\n"
                    "Please update the Controller to a matching version."
                )
                % (version, self.ctl_version),
                halign="center",
                valign="middle",
            )
            lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            content.add_widget(lbl)
            btns = BoxLayout(size_hint_y=0.4)
            popup = Popup(
                title=tr._("Unsupported Configuration"),
                content=content,
                size_hint=(0.5, 0.4),
                auto_dismiss=False,
            )
            btn_dont_show = Button(text=tr._("Don't Show Again"))
            btn_dont_show.bind(
                on_release=lambda *a: (
                    config_write_one("carvera", "show_firmware_check", "0"),
                    popup.dismiss(),
                )
            )
            btn_continue = Button(text=tr._("Continue"))
            btn_continue.bind(on_release=lambda *a: popup.dismiss())
            btns.add_widget(btn_dont_show)
            btns.add_widget(btn_continue)
            content.add_widget(btns)
            popup.open()

    # -----------------------------------------------------------------------
    def setUIForModel(self, model, *args):
        token = bind_cnc_vars(getattr(self, "_cnc_vars", None))
        try:
            app = App.get_running_app()
            model = (model or "").strip()
            self.machine_model = model
            publish = getattr(self, "_foreground", True) and app is not None
            model_changed = bool(publish and model != self.model)
            if model_changed:
                self.model = model
            has_anchor2 = model != "Z1"
            if not has_anchor2 and getattr(self, "coord_popup", None):
                if self.coord_popup.config.get("origin", {}).get("anchor") == 2:
                    self.coord_popup.set_config("origin", "anchor", 1)
                    self.coord_popup.load_config()
            if model == "CA1":
                CNC.vars["rotation_base_width"] = 300
                CNC.vars["rotation_head_width"] = 56.5
            elif model == "Z1":
                CNC.vars["rotation_base_width"] = 263
                CNC.vars["rotation_head_width"] = 50
            elif model == "C1":
                if CNC.vars["FuncSetting"] & 1:
                    CNC.vars["rotation_base_width"] = 330
                    CNC.vars["rotation_head_width"] = 18.5
                else:
                    CNC.vars["rotation_base_width"] = 330
                    CNC.vars["rotation_head_width"] = 7

            if not publish:
                return
            self.has_anchor2 = has_anchor2
            self.has_atc = bool(CNC.vars["FuncSetting"] & 4)
            # The first machine config load must happen after /sd/config.txt is parsed.
            if model_changed and self.config_loaded:

                def _reload_machine_config(_dt):
                    self.config_loading = True
                    try:
                        self.load_machine_config()
                    finally:
                        self.config_loading = False

                Clock.schedule_once(_reload_machine_config, 0.1)
            if model_changed:
                self.apply_bed_settings()
        finally:
            reset_cnc_vars(token)

    # -----------------------------------------------------------------------
    def downloadCallback(self, remote_path, packet_size, success_count, error_count):
        """Progress callback for legacy XMODEM downloads."""
        packets = self.downloading_size / packet_size + (1 if self.downloading_size % packet_size > 0 else 0)
        self._post_download_progress(success_count * 100.0 / packets, remote_path)

    def downloadCallback_framed(self, seq_rev, totalpackets):
        """Progress callback for Makera framed downloads (seq, total)."""
        if not totalpackets:
            return
        remote_path = getattr(self, "downloading_file", "") or ""
        self._post_download_progress(seq_rev * 100.0 / totalpackets, remote_path)

    def _post_download_progress(self, percent, remote_path):
        if getattr(self, "_batch_kind", None) == "download":
            # Bind the file this packet belongs to. The clock can run the update
            # after that file has been completed and the next one has started.
            index = getattr(self, "_batch_index", 0)
            Clock.schedule_once(
                lambda _dt, i=index, p=percent: self._apply_download_batch_progress(i, p),
                0,
            )
            return
        Clock.schedule_once(
            partial(self.progressUpdate, percent, tr._("Downloading") + " \n%s" % remote_path, False),
            0,
        )

    def _apply_download_batch_progress(self, index, percent):
        if getattr(self, "_batch_kind", None) != "download":
            return
        if index != getattr(self, "_batch_index", None):
            return
        self._apply_batch_file_percent(percent)

    # -----------------------------------------------------------------------
    def cancelSelectFile(self):
        self.progress_popup.dismiss()
        app = App.get_running_app()
        self.selected_local_filename = ""
        self.selected_remote_filename = ""
        self.apply_bed_settings()

    # -----------------------------------------------------------------------
    def startLoadWiFi(self, button):
        self.wifi_ap_drop_down.open(button)
        # start loading
        if self.wifi_ap_status_bar != None:
            self.wifi_ap_status_bar.ssid = tr._("WiFi: Searching for network...")
        else:
            self.wifi_ap_status_bar = WiFiButton(
                ssid=tr._("WiFi: Searching for network..."), color=get_theme().text_secondary
            )
            self.wifi_ap_drop_down.add_widget(self.wifi_ap_status_bar)

        # load wifi AP
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_WIFI
        self.controller.readEOF = False
        self.controller.readERR = False
        self.wifi_load_time = time.time()
        self.controller.loadWiFiCommand()

    # -----------------------------------------------------------------------
    def finishLoadWiFi(self, *args):
        ap_list = []
        has_connected = False
        while self.controller.load_buffer.qsize() > 0:
            ap_info = self.controller.load_buffer.get_nowait().split(",")
            if len(ap_info) > 3:
                if ap_info[3] == "1":
                    has_connected = True
                ap_list.append(
                    {
                        "ssid": ap_info[0].replace("\x01", " "),
                        "connected": ap_info[3] == "1",
                        "encrypted": ap_info[1] == "1",
                        "strength": (int)(ap_info[2]),
                    }
                )

        self.wifi_ap_drop_down.clear_widgets()
        self.wifi_ap_status_bar = None
        self.wifi_ap_status_bar = WiFiButton(
            ssid=tr._("WiFi: Connected") if has_connected else tr._("WiFi: Not Connected"),
            color=get_theme().text_secondary,
        )
        self.wifi_ap_drop_down.add_widget(self.wifi_ap_status_bar)
        if has_connected:
            btn = WiFiButton(ssid=tr._("Close Connection"))
            btn.bind(on_release=lambda btn: self.wifi_ap_drop_down.select(""))
            self.wifi_ap_drop_down.add_widget(btn)
        # interval
        btn = WiFiButton(height="10dp")
        self.wifi_ap_drop_down.add_widget(btn)
        for ap in ap_list:
            btn = WiFiButton(
                connected=ap["connected"], ssid=ap["ssid"], encrypted=ap["encrypted"], strength=ap["strength"]
            )
            btn.bind(on_release=lambda btn: self.wifi_ap_drop_down.select(btn.ssid))
            self.wifi_ap_drop_down.add_widget(btn)
        btn = WiFiButton(ssid=tr._("Other..."))
        btn.bind(on_release=lambda btn: self.manually_input_ssid())
        self.wifi_ap_drop_down.add_widget(btn)

    # -----------------------------------------------------------------------
    def loadWiFiError(self, error_msg, *args):
        # start loading
        if self.wifi_ap_status_bar != None:
            self.wifi_ap_status_bar.ssid = "WiFi: " + error_msg
        else:
            self.wifi_ap_status_bar = WiFiButton(ssid="WiFi: " + error_msg, color=get_theme().text_secondary)
            self.wifi_ap_drop_down.add_widget(self.wifi_ap_status_bar)

    # -----------------------------------------------------------------------
    def loadConnWiFiError(self, error_msg, *args):
        # start loading
        if error_msg == "":
            while self.controller.load_buffer.qsize() > 0:
                self.message_popup.lb_content.text = self.controller.load_buffer.get_nowait()
        else:
            self.message_popup.lb_content.text = error_msg
        self.message_popup.btn_ok.disabled = False

    def finishLoadConnWiFi(self, *args):
        while self.controller.load_buffer.qsize() > 0:
            self.message_popup.lb_content.text = self.controller.load_buffer.get_nowait()
        self.message_popup.btn_ok.disabled = False

    def load_machine_config_defaults(self):
        self.setting_default_list.clear()
        data = self.load_machine_config_data()
        if data is None:
            return

        for setting in data:
            if "key" in setting and "default" in setting:
                key = setting["key"]
                value = setting["default"]
                self.setting_default_list[key] = value
                self.setting_list[key] = value

    def load_machine_config_data(self):
        app = App.get_running_app()
        if not self.model or self.model == "":
            return None

        if self.machine_config_data_model == self.model:
            return self.machine_config_data

        config_file = MACHINE_CONFIG_FILES.get(self.model)
        if config_file is None:
            return None

        config_path = os.path.join(os.path.dirname(__file__), config_file)
        if not os.path.exists(config_path):
            return None

        with open(config_path) as fd:
            self.machine_config_data = json.loads(fd.read())
        self.machine_config_data_model = self.model
        return self.machine_config_data

    def load_coordinates(self):
        for coord_name in CNC.coord_names:
            new_name = "coordinate." + coord_name
            if new_name in self.setting_list:
                CNC.vars[coord_name] = float(self.setting_list[new_name])
            else:
                self.controller.log.put((Controller.MSG_ERROR, tr._("Can not load coordinate value:") + f" {new_name}"))

    def load_laser_offsets(self):
        for offset_name in CNC.laser_names:
            if offset_name in self.setting_list:
                CNC.vars[offset_name] = float(self.setting_list[offset_name])
            else:
                self.controller.log.put(
                    (Controller.MSG_ERROR, tr._("Can not load laser offset value:") + f" {offset_name}")
                )

    # -----------------------------------------------------------------------
    def request_machine_ls(self, ls_dir):
        """UI-thread: remember *ls_dir* as the folder to show, then list it if idle."""
        with self._machine_ls_lock:
            self._machine_ls_wanted_path = ls_dir
            if self.controller.loadNUM == LOAD_DIR:
                return
        threading.Thread(target=self._run_machine_ls, daemon=True).start()

    def _run_machine_ls(self):
        """Start `ls` for the UI-requested folder if none is in flight."""
        with self._machine_ls_lock:
            target = self._machine_ls_wanted_path
            if not target or self.controller.loadNUM == LOAD_DIR:
                return
            self._start_machine_ls(target)

    def _start_machine_ls(self, ls_dir):
        """Send `ls` for *ls_dir*. Caller must hold `_machine_ls_lock`."""
        self._machine_ls_sent_path = ls_dir
        while self.controller.load_buffer.qsize() > 0:
            self.controller.load_buffer.get_nowait()
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_DIR
        self.controller.loadEOF = False
        self.controller.loadERR = False
        self.short_load_time = time.time()
        self.controller.lsCommand(os.path.normpath(ls_dir))

    def _finish_machine_ls(self, now):
        with self._machine_ls_lock:
            timed_out = now - self.short_load_time > SHORT_LOAD_TIMEOUT
            sent_path = self._machine_ls_sent_path
            wanted_path = self._machine_ls_wanted_path
            keep = self._sd_videos_probe_keep
            self._sd_videos_probe_keep = None
            superseded = machine_ls_is_superseded(sent_path, wanted_path)
            # A background /sd probe is not the folder the UI asked for. Leave
            # that folder alone unless a newer request arrived while probing.
            background_probe = keep is not None and machine_path_key(sent_path or "") == "/sd"
            if background_probe and machine_path_key(wanted_path or "") == machine_path_key(keep):
                superseded = False
                report_failure = False
            else:
                report_failure = not superseded
            if report_failure:
                if self.controller.loadERR:
                    Clock.schedule_once(partial(self.loadError, tr._("Error loading dir") + " '%s'!" % (sent_path,)), 0)
                elif timed_out:
                    Clock.schedule_once(
                        partial(self.loadError, tr._("Timeout loading dir") + " '%s'!" % (sent_path,)), 0
                    )
            self.controller.loadEOF = False
            self.controller.loadERR = False
            self.process_loaded_dir(sent_path)
            if superseded and wanted_path:
                self._start_machine_ls(wanted_path)
            else:
                self.controller.loadNUM = 0
                self._machine_ls_sent_path = None

    # -----------------------------------------------------------------------
    def removeRemoteFile(self, filename):
        self.pending_remote_delete_files = []
        self._remote_deleted_paths = []
        self.startRemoteDelete(filename)

    # -----------------------------------------------------------------------
    def removeRemoteFiles(self, filenames):
        self.pending_remote_delete_files = list(filenames)
        self._remote_deleted_paths = []
        self.removeNextRemoteFile()

    def _after_remote_delete(self, paths, *_args):
        if paths:
            self.file_popup.forget_selected_paths(paths)
        self.file_popup.refresh_machine()

    # -----------------------------------------------------------------------
    def removeNextRemoteFile(self, *args):
        if not getattr(self, "pending_remote_delete_files", []):
            self.deleting_remote_file = ""
            Clock.schedule_once(self.file_popup.refresh_machine, 0)
            return
        filename = self.pending_remote_delete_files.pop(0)
        self.startRemoteDelete(filename)

    # -----------------------------------------------------------------------
    def startRemoteDelete(self, filename):
        if machine_path_key(filename) == REMOTE_CONFIG_PATH:
            self._confirmed_config_snapshot = None
        self.deleting_remote_file = filename
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_RM
        self.controller.readEOF = False
        self.controller.readERR = False
        self.short_load_time = time.time()
        self.controller.rmCommand(os.path.normpath(filename))

    # -----------------------------------------------------------------------
    def renameRemoteFile(self, filename):
        if not self.input_popup.txt_content.text.strip():
            return False
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_MV
        self.controller.readEOF = False
        self.controller.readERR = False
        self.short_load_time = time.time()
        new_name = os.path.join(self.file_popup.machine_dir, self.input_popup.txt_content.text)
        if filename == new_name:
            return False
        if REMOTE_CONFIG_PATH in (machine_path_key(filename), machine_path_key(new_name)):
            self._confirmed_config_snapshot = None
        self.controller.mvCommand(os.path.normpath(filename), os.path.normpath(new_name))
        return True

    # -----------------------------------------------------------------------
    def createRemoteDir(self):
        if not self.input_popup.txt_content.text.strip():
            return False
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_MKDIR
        self.controller.readEOF = False
        self.controller.readERR = False
        self.short_load_time = time.time()
        dirname = os.path.join(self.file_popup.machine_dir, self.input_popup.txt_content.text)
        self.controller.mkdirCommand(os.path.normpath(dirname))
        return True

    # -----------------------------------------------------------------------
    def removeLocalFiles(self, filenames):
        errors = []
        for path in list(filenames or []):
            try:
                remove_local_path(path)
            except OSError as exc:
                errors.append("%s: %s" % (path, exc))
                continue
            self._sync_local_job_path(path, "")
        self.file_popup.cancel_multi_select()
        self.file_popup.list_device_dir(self.file_popup.device_dir)
        if errors:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Error deleting") + "\n" + "\n".join(errors[:5]), False),
                0,
            )

    def renameLocalFile(self, filename):
        dest = local_sibling_path(filename, self.input_popup.txt_content.text)
        if not dest:
            return False
        if os.path.normpath(filename) == os.path.normpath(dest):
            return False
        if os.path.exists(dest):
            self.confirm_popup.lb_title.text = tr._("File Already Exists")
            self.confirm_popup.lb_content.text = tr._("Confirm to overwrite file:") + " \n '%s'?" % (
                os.path.basename(dest)
            )
            self.confirm_popup.cancel = None
            self.confirm_popup.confirm = partial(self._apply_local_rename, filename, dest)
            Clock.schedule_once(lambda *_: self.confirm_popup.open(self), 0)
            return True
        return self._apply_local_rename(filename, dest)

    def _apply_local_rename(self, src, dest):
        try:
            rename_local_path(src, dest)
        except OSError as exc:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Error renaming") + " '%s'!\n%s" % (src, exc), False),
                0,
            )
            return True
        self._sync_local_job_path(src, dest)
        self.file_popup.list_device_dir(self.file_popup.device_dir)
        return True

    def createLocalDir(self):
        name = self.input_popup.txt_content.text.strip()
        dest = local_child_path(self.file_popup.device_dir, name)
        if not dest:
            return False
        try:
            mkdir_local(self.file_popup.device_dir, name)
        except OSError:
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Error making dir:") + " '%s'!" % name, False),
                0,
            )
            return False
        self.file_popup.list_device_dir(self.file_popup.device_dir)
        return True

    def _sync_local_job_path(self, old_path, new_path=""):
        app = App.get_running_app()
        if app is None:
            return
        local = (self.selected_local_filename or "").strip()
        if not local:
            return
        old_norm = os.path.normpath(old_path)
        local_norm = os.path.normpath(local)
        replacement = os.path.normpath(new_path) if new_path else ""
        if local_norm == old_norm:
            self.selected_local_filename = replacement
            return
        prefix = old_norm + os.sep
        if local_norm.startswith(prefix):
            if not replacement:
                self.selected_local_filename = ""
            else:
                self.selected_local_filename = replacement + local_norm[len(old_norm) :]

    # -----------------------------------------------------------------------
    def connectToWiFi(self):
        password = self.input_popup.txt_content.text.strip()
        if not password:
            return False
        self.controller.sendNUM = 0
        self.controller.loadNUM = LOAD_CONN_WIFI
        self.controller.readEOF = False
        self.controller.readERR = False
        self.wifi_load_time = time.time()

        Clock.schedule_once(
            partial(self.show_message_popup, tr._("Connecting to") + " %s...\n" % self.input_popup.cache_var1, True), 0
        )

        self.controller.connectWiFiCommand(self.input_popup.cache_var1, password)
        return True

    # -----------------------------------------------------------------------
    def show_message_popup(self, message, btn_disabled, *args):
        self.message_popup.lb_content.text = message
        self.message_popup.btn_ok.disabled = btn_disabled
        self.message_popup.open()

    def show_usb_reset_blocked_popup(self, *args):
        content = BoxLayout(orientation="vertical", padding=dp(15))
        lbl = Label(
            text=tr._(
                "As you are connected over USB, please disconnect the USB cable, then use the power switch on the machine "
                "to perform a reset.\n\n"
                "The Makera control board design allows the machine to "
                "receive power over USB, which results in it being left in a "
                "zombie-like state if a reset command is sent using the Controller."
            ),
            halign="center",
            valign="middle",
        )
        lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        content.add_widget(lbl)
        btns = BoxLayout(size_hint_y=0.35)
        popup = Popup(
            title=tr._("Cannot Reset Over USB"),
            content=content,
            size_hint=(0.55, 0.45),
            auto_dismiss=False,
        )
        btn_ok = Button(text=tr._("Ok"))
        btn_ok.bind(on_release=lambda *a: popup.dismiss())
        btns.add_widget(btn_ok)
        content.add_widget(btns)
        popup.open()

    # -----------------------------------------------------------------------
    def compress_file(self, input_filename):
        try:
            # If the uploaded file is a firmware file, return the original filename without compression.
            if input_filename.find(".bin") != -1:
                return input_filename

            # Check if the filename.lz is writeable
            can_write_in_lz = os.access(input_filename + ".lz", os.W_OK)
            if not can_write_in_lz:
                logger.warning(f"Compression failed: Cannot write to '{input_filename}.lz', using temp dir")
                # First copy the file to the temp dir (skip if already there, e.g. facing wizard .nc).
                dest_path = os.path.join(self.temp_dir, os.path.basename(input_filename))
                try:
                    shutil.copy(input_filename, self.temp_dir)
                except shutil.SameFileError:
                    pass
                input_filename = dest_path
                # Then compress the file to the temp dir
                output_filename = os.path.join(self.temp_dir, os.path.basename(input_filename) + ".lz")
            else:
                output_filename = input_filename + ".lz"
            sum = 0
            self.fileCompressionBlocks = 0
            self.decompercent = 0
            self.decompercentlast = 0
            with open(input_filename, "rb") as f_in, open(output_filename, "wb") as f_out:
                while True:
                    # Read block data
                    block = f_in.read(BLOCK_SIZE)
                    if not block:
                        break
                    # Calculate the sum
                    for byte in block:
                        sum += byte
                    # Compress the block data
                    compressed_block = quicklz.compress(block)

                    # Calculate the size of the compressed data block
                    cmprs_size = len(compressed_block)
                    buffer_hdr = struct.pack(">I", cmprs_size)
                    # Write the length of the compressed data block to the output file
                    f_out.write(buffer_hdr)
                    # Write the compressed data block to the output file
                    f_out.write(compressed_block)
                    self.fileCompressionBlocks += 1
                # Write the checksum
                sumdata = struct.pack(">H", sum & 0xFFFF)
                f_out.write(sumdata)

            logger.info(f"Compression completed. Compressed file saved as '{output_filename}'.")
            return output_filename

        except Exception as e:
            logger.error(f"Compression failed: {e}")
            if os.path.exists(output_filename):
                os.remove(output_filename)
            return None

    # -----------------------------------------------------------------------
    def _decompress_downloaded_file_in_place(self, filepath, integrity_label=None):
        """Decompress a QuickLZ download in place without a `.lz/` sidecar folder."""
        try:
            with open(filepath, "rb") as f:
                magic = f.read(2)
        except OSError:
            return False
        if magic != b"\x00\x00":
            return True

        lz_tmp = filepath + ".lz"
        try:
            if os.path.exists(lz_tmp):
                os.remove(lz_tmp)
            os.rename(filepath, lz_tmp)
        except OSError:
            logger.error("Could not stage compressed download for decompress: %s", filepath)
            return False

        if not self.decompress_file(lz_tmp, filepath):
            try:
                if os.path.exists(filepath):
                    os.remove(filepath)
                os.rename(lz_tmp, filepath)
            except OSError:
                pass
            Clock.schedule_once(partial(self.show_message_popup, tr._("Download file error!"), False), 0)
            return False

        try:
            os.remove(lz_tmp)
        except OSError:
            pass
        return self._verify_deferred_download_md5(filepath, label=integrity_label)

    # -----------------------------------------------------------------------
    def _verify_deferred_download_md5(self, filepath, label=None):
        """Verify a machine-advertised MD5 after .lz decompress. Returns False on mismatch."""
        modem = getattr(getattr(self.controller, "stream", None), "modem", None)
        expected = getattr(modem, "deferred_download_md5", None) if modem is not None else None
        if modem is not None:
            modem.deferred_download_md5 = None
        if not expected:
            return True

        actual = Utils.md5(filepath)
        if actual.lower() == expected.lower():
            logger.info("Download MD5 matched after decompress: %s", actual)
            return True

        if is_machine_video_path(label or ""):
            self._warn_video_download_md5(label or filepath)
            return True

        logger.error(
            "Download error: MD5 mismatch after decompress (expected=%s, actual=%s)",
            expected,
            actual,
        )
        if self.backing_up_config:
            self._note_config_backup_md5_mismatch(label or filepath)
            return True
        try:
            if os.path.exists(filepath):
                os.remove(filepath)
        except OSError:
            pass
        Clock.schedule_once(
            partial(
                self.show_message_popup,
                tr._(
                    "Download file error! MD5 hash doesn't match what is expected. "
                    "Possible corruption during transfer or on SD card."
                ),
                False,
            ),
            0,
        )
        return False

    # -----------------------------------------------------------------------
    def decompress_file(self, input_filename, output_filename):
        try:
            # 打开输入文件和输出文件
            sum = 0
            read_size = 0
            with open(input_filename, "rb") as f_in, open(output_filename, "wb") as f_out:
                # 获取文件大小（以字节为单位）
                file_size = os.path.getsize(input_filename)
                while True:
                    if read_size == (file_size - 2):
                        break
                    # 读取块数据长度
                    block = f_in.read(BLOCK_HEADER_SIZE)
                    if not block:
                        break
                    blocksize = struct.unpack(">I", block)[0]
                    read_size += BLOCK_HEADER_SIZE + blocksize
                    # 读取块数据
                    block = f_in.read(blocksize)
                    # 解压缩数据
                    decompressed_block = quicklz.decompress(block)
                    # 计算sum和
                    for byte in decompressed_block:
                        sum += byte
                    # 写入解压缩后的块数据的长度到输出文件
                    f_out.write(decompressed_block)
            # 判断校验和
            with open(input_filename, "rb") as f_in:
                f_in.seek(-2, 2)  # 从文件末尾向前移动2个字节
                sumfile = f_in.read(2)
            sumfile = struct.unpack(">H", sumfile)[0]
            sumdata = sum & 0xFFFF

            if sumfile != sumdata:
                logger.error("deCompress failed: sum checksum mismatch")
                return False

            logger.info(f"deCompress completed. deCompressed file saved as '{output_filename}'.")
            return True

        except Exception as e:
            logger.error(f"deCompress failed: {e}")
            if os.path.exists(output_filename):
                os.remove(output_filename)
            return False

    # -----------------------------------------------------------------------
    def install_firmware_release(self, release):
        app = App.get_running_app()
        if app is None or self.state != "Idle" or self.uploading or self.downloading:
            self.show_message_popup(tr._("The machine must be idle to install firmware."), False)
            return
        machine_model = session_machine_model(self)
        if not firmware_one_click_supported(machine_model):
            self.show_message_popup(
                tr._("One-click firmware install is only supported on C1, CA1, and Z1."),
                False,
            )
            return
        version = release.display_name if release is not None else ""
        dest = self._firmware_plan().remote_path
        self.confirm_popup.lb_title.text = tr._("Install firmware")
        self.confirm_popup.lb_content.text = tr._(
            "This will download firmware %s, verify its checksum, upload it to the machine as %s, "
            "and then ask you to reset the machine. Back up the machine configuration first if you have not already."
        ) % (version, dest)
        self.confirm_popup.cancel = None
        self.confirm_popup.confirm = partial(self._download_and_install_firmware, release, machine_model)
        self.confirm_popup.open(self)

    def _download_and_install_firmware(self, release, machine_model=""):
        cancel_event = threading.Event()
        self._firmware_download_cancel = cancel_event
        Clock.schedule_once(
            partial(
                self.progressStart,
                tr._("Downloading firmware") + "\n%s" % release.display_name,
                self._cancel_firmware_download,
            ),
            0,
        )
        dest_dir = os.path.join(self.temp_dir, "firmware")
        self._log_firmware("downloading %s" % release.display_name)
        threading.Thread(
            target=self._download_firmware_worker,
            args=(release, dest_dir, cancel_event, machine_model),
            daemon=True,
        ).start()

    def _cancel_firmware_download(self):
        if self._firmware_download_cancel is not None:
            self._firmware_download_cancel.set()

    def _download_firmware_worker(self, release, dest_dir, cancel_event, machine_model=""):
        def progress(received, total):
            percent = (received * 100.0 / total) if total else 0
            Clock.schedule_once(partial(self.progressUpdate, percent, "", False), 0)

        try:
            path = fetch_firmware_bin(
                release,
                dest_dir,
                machine_model=machine_model,
                cancel_event=cancel_event,
                progress=progress,
            )
        except DownloadCancelled:
            Clock.schedule_once(self.progressFinish, 0)
            self._log_firmware("download cancelled")
            return
        except DownloadError as exc:
            Clock.schedule_once(self.progressFinish, 0)
            Clock.schedule_once(partial(self.show_message_popup, str(exc), False), 0.1)
            self._log_firmware("download failed: %s" % exc, error=True)
            return
        except Exception:
            logger.exception("Firmware download failed")
            Clock.schedule_once(self.progressFinish, 0)
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Couldn't download the firmware file."), False), 0.1
            )
            self._log_firmware("download failed", error=True)
            return
        self._log_firmware("downloaded %s" % path.name)
        Clock.schedule_once(self.progressFinish, 0)
        Clock.schedule_once(partial(self._start_firmware_install_from_download, str(path)), 0.1)

    def _start_firmware_install_from_download(self, filepath, *_args):
        app = App.get_running_app()
        if app is None or self.state != "Idle" or self.uploading or self.downloading:
            self.show_message_popup(tr._("The machine must be idle to install firmware."), False)
            try:
                if filepath and os.path.isfile(filepath):
                    os.remove(filepath)
            except OSError:
                pass
            return
        self.start_firmware_install(filepath, delete_after=True)

    def start_firmware_install(self, filepath, *, delete_after=False):
        app = App.get_running_app()
        if app is None or self.state != "Idle" or self.uploading or self.downloading:
            self.show_message_popup(tr._("The machine must be idle to install firmware."), False)
            if delete_after:
                self._remove_path_quietly(filepath)
            return
        if not filepath or not os.path.isfile(filepath):
            self.show_message_popup(tr._("Couldn't find the firmware file."), False)
            return
        plan = self._firmware_plan(filepath)
        try:
            size = os.path.getsize(filepath)
        except OSError:
            size = 0
        self._log_firmware("detected %s in %s (%s bytes)" % (plan.kind_label, os.path.basename(filepath), size))
        self._log_firmware("sending via %s" % plan.method_description)
        if plan.use_ota:
            self._start_esp_ota(filepath, host=plan.ota_host, delete_after=delete_after)
            return
        self._firmware_delete_after = filepath if delete_after else None
        self.uploadLocalFile(filepath, firmware=True)

    def _firmware_plan(self, filepath=None):
        return firmware_install_plan(
            session_machine_model(self),
            filepath,
            wifi_address=getattr(self.controller, "connection_address", ""),
        )

    def _log_firmware(self, message, *, error=False):
        text = "Firmware: %s" % message
        if error:
            logger.error("%s", text)
            self.controller.log.put((Controller.MSG_ERROR, text))
        else:
            logger.info("%s", text)
            self.controller.log.put((Controller.MSG_NORMAL, text))

    def _start_esp_ota(self, filepath, *, host="", delete_after=False):
        if self.controller.connection_type != CONN_WIFI or not host:
            self._log_firmware("ESP OTA requires WiFi; not sending", error=True)
            self.show_message_popup(tr._("ESP firmware updates must be sent over WiFi."), False)
            if delete_after:
                self._remove_path_quietly(filepath)
            return
        self._firmware_delete_after = filepath if delete_after else None
        cancel_event = threading.Event()
        self._esp_ota_cancel = cancel_event
        self._esp_ota_conn = None
        self.uploading = True
        Clock.schedule_once(
            partial(
                self.progressStart,
                tr._("Uploading ESP firmware") + "\n%s" % os.path.basename(filepath),
                self._cancel_esp_ota,
            ),
            0,
        )
        threading.Thread(
            target=self._esp_ota_worker,
            args=(filepath, host, cancel_event),
            daemon=True,
        ).start()

    def _cancel_esp_ota(self):
        if self._esp_ota_cancel is not None:
            self._esp_ota_cancel.set()
        conn = self._esp_ota_conn
        self._esp_ota_conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _esp_ota_worker(self, filepath, host, cancel_event):
        def progress(sent, total):
            percent = (sent * 100.0 / total) if total else 0
            Clock.schedule_once(partial(self.progressUpdate, percent, "", False), 0)

        def on_connection(conn):
            self._esp_ota_conn = conn

        try:
            self.controller.pauseStream(1)
            upload_esp_ota(
                host,
                filepath,
                progress=progress,
                cancel_event=cancel_event,
                on_connection=on_connection,
            )
        except EspOtaCancelled:
            Clock.schedule_once(self.progressFinish, 0)
            self._log_firmware("ESP OTA transfer cancelled")
            self._cleanup_firmware_temp(success=False)
            return
        except EspOtaError as exc:
            Clock.schedule_once(self.progressFinish, 0)
            Clock.schedule_once(partial(self.show_message_popup, str(exc), False), 0.1)
            self._log_firmware("ESP OTA transfer failed: %s" % exc, error=True)
            self._cleanup_firmware_temp(success=False)
            return
        except Exception:
            logger.exception("ESP firmware update failed")
            Clock.schedule_once(self.progressFinish, 0)
            Clock.schedule_once(partial(self.show_message_popup, tr._("Couldn't send the ESP firmware."), False), 0.1)
            self._log_firmware("ESP OTA transfer failed", error=True)
            self._cleanup_firmware_temp(success=False)
            return
        finally:
            self.uploading = False
            self._esp_ota_conn = None
            self._esp_ota_cancel = None
            try:
                self.controller.resumeStream()
            except Exception:
                logger.debug("Could not resume stream after ESP OTA", exc_info=True)

        Clock.schedule_once(self.progressFinish, 0)
        self._log_firmware("ESP OTA transfer succeeded")
        Clock.schedule_once(
            partial(
                self.show_message_popup,
                tr._("ESP firmware was sent. The machine is rebooting; reconnect when it comes back online."),
                False,
            ),
            0.1,
        )
        self._cleanup_firmware_temp(success=True)

    def _remove_path_quietly(self, filepath):
        try:
            if filepath and os.path.isfile(filepath):
                os.remove(filepath)
        except OSError:
            logger.warning("Could not remove temporary firmware file %s", filepath, exc_info=True)

    def _cleanup_firmware_temp(self, *, success=False):
        path = self._firmware_delete_after
        self._firmware_delete_after = None
        self._firmware_download_cancel = None
        if path:
            self._remove_path_quietly(path)

    # -----------------------------------------------------------------------
    def uploadLocalFile(self, filepath, callback=None, firmware=None, remote_path=None):
        if firmware is None:
            firmware = bool(self.file_popup.firmware_mode)
        self._uploading_firmware = bool(firmware)
        self._upload_remote_path_override = remote_path
        self.controller.sendNUM = SEND_FILE
        self.uploading_file = filepath
        self.original_upload_filepath = filepath  # Store original path for recent directory tracking
        if "lz" in self.filetype and not self._uploading_firmware:  # Compress file if supported
            qlzfilename = self.compress_file(filepath)
            if qlzfilename:
                self.uploading_file = qlzfilename
        threading.Thread(target=self.doUpload, args=(callback,)).start()

    # -----------------------------------------------------------------------
    def doUpload(self, callback):
        firmware = bool(self._uploading_firmware)
        upload_result = None
        local_path = self.uploading_file
        try:
            self.uploading_size = os.path.getsize(self.uploading_file)
        except OSError as exc:
            logger.exception("Upload failed")
            self.controller.log.put((Controller.MSG_ERROR, str(exc)))
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Upload file error!") + self._batch_unstarted_note(), False),
                0,
            )
            if firmware:
                self._log_firmware("SD transfer failed: %s" % exc, error=True)
            self._cleanup_firmware_temp(success=False)
            self._uploading_firmware = False
            self._upload_remote_path_override = None
            self._fail_batch_transfer()
            return
        if self._upload_remote_path_override:
            remotename = os.path.normpath(self._upload_remote_path_override)
            # A compressed upload keeps the .lz suffix, which tells the machine to decompress it
            if self.uploading_file.endswith(".lz") and not remotename.endswith(".lz"):
                remotename += ".lz"
        else:
            remotename = os.path.join(
                self.file_popup.machine_dir, os.path.basename(os.path.normpath(self.uploading_file))
            )
        if firmware:
            remotename = self._firmware_plan(self.uploading_file).remote_path
        if machine_path_key(remotename) in (REMOTE_CONFIG_PATH, REMOTE_CONFIG_PATH + ".lz"):
            self._confirmed_config_snapshot = None
        displayname = self.uploading_file
        if displayname.endswith(".lz"):
            # 删除 ".lz" 后缀
            displayname = displayname[:-3]
        if getattr(self, "_batch_kind", None) != "upload":
            Clock.schedule_once(
                partial(self.progressStart, tr._("Uploading") + "\n%s" % displayname, self.cancelProcessingFile), 0
            )
        self.uploading = True
        self.controller.pauseStream(1)
        upload_result = None
        last_file_error = None
        try:
            # md5 = Utils.md5(self.uploading_file)
            md5 = Utils.md5(displayname)
            self.controller.uploadCommand(os.path.normpath(remotename))
            upload_result = self.controller.stream.upload(self.uploading_file, md5, self.uploadCallback)
            modem = getattr(self.controller.stream, "modem", None)
            last_file_error = getattr(modem, "last_file_error", None) if modem else None
        except Exception as exc:
            logger.exception("Upload failed")
            self.controller.log.put((Controller.MSG_ERROR, str(exc)))
            self.controller.resumeStream()
            self.uploading = False
            upload_result = False

        self.controller.resumeStream()
        self.uploading = False

        if getattr(self, "_batch_kind", None) != "upload":
            self._schedule_progress_finish()

        self.heartbeat_time = time.time()

        # FILE_CAN with a payload is a failed open, not a user cancel.
        if upload_result is None and last_file_error:
            upload_result = False

        if upload_result is None:
            self.controller.log.put((Controller.MSG_NORMAL, tr._("Uploading is canceled manually.")))
            if firmware:
                self._log_firmware("SD transfer cancelled")
            # 如果为压缩后的'.lz'文件则删除该文件
            if self.uploading_file.endswith(".lz"):
                os.remove(self.uploading_file)
        elif not upload_result:
            if firmware:
                self._log_firmware("SD transfer failed", error=True)
            # 如果为压缩后的'.lz'文件则删除该文件
            if self.uploading_file.endswith(".lz"):
                os.remove(self.uploading_file)
            if last_file_error:
                self.controller.log.put((Controller.MSG_ERROR, last_file_error))
            Clock.schedule_once(
                partial(self.show_message_popup, tr._("Upload file error!") + self._batch_unstarted_note(), False),
                0,
            )
        else:
            # copy file to application directory if needed
            remote_path = remotename
            remote_post_path = remote_path.replace("/sd/", "").replace("\\sd\\", "")
            local_path = os.path.join(self.temp_dir, remote_post_path)
            # The machine file editor uploads the cached file itself, possibly spelled with other separators
            same_file = os.path.normcase(os.path.normpath(self.uploading_file)) == os.path.normcase(
                os.path.normpath(local_path)
            )
            origin_path = local_path[0:-3] if self.uploading_file.endswith(".lz") else local_path
            if not same_file and not firmware:
                if self.uploading_file.endswith(".lz"):
                    # copy lz file to .lz dir
                    lzpath, filename = os.path.split(local_path)
                    lzpath = os.path.join(lzpath, ".lz")
                    lzpath = os.path.join(lzpath, filename)
                    if not os.path.exists(os.path.dirname(lzpath)):
                        # os.mkdir(os.path.dirname(lzpath))
                        os.makedirs(os.path.dirname(lzpath))
                    shutil.copyfile(self.uploading_file, lzpath)

                    # copy the origin file
                    origin_file = self.uploading_file[0:-3]
                    if not os.path.exists(os.path.dirname(origin_path)):
                        # os.mkdir(os.path.dirname(origin_path))
                        os.makedirs(os.path.dirname(origin_path))
                    shutil.copyfile(origin_file, origin_path)
                else:
                    if not os.path.exists(os.path.dirname(local_path)):
                        # os.mkdir(os.path.dirname(origin_path))
                        os.makedirs(os.path.dirname(local_path))
                    shutil.copyfile(self.uploading_file, local_path)
            if firmware:
                self._log_firmware("SD transfer succeeded")
                Clock.schedule_once(self.confirm_reset, 0)
            # update recent folder; a file from the machine file editor comes from the download cache
            if not firmware:
                if not self._upload_remote_path_override:
                    self.update_recent_local_dir_list(os.path.dirname(self.original_upload_filepath))
                remote_thumb = remotename[:-3] if str(remotename).endswith(".lz") else remotename
                self.queue_machine_thumbnail(remote_thumb, self.original_upload_filepath)

            # If it is a compressed ''.lz' file, wait for the decompression to complete.
            if self.uploading_file.endswith(".lz") and getattr(self, "_batch_kind", None) != "upload":
                self.log = logging.getLogger("File.Decompress")
                os.remove(self.uploading_file)
                Clock.schedule_once(partial(self._start_decompress_wait, displayname), 0.2)
            elif self.uploading_file.endswith(".lz"):
                self.log = logging.getLogger("File.Decompress")
                self.decompstatus = True
                os.remove(self.uploading_file)
                self.decomptime = time.time()

        self.controller.sendNUM = 0
        if upload_result and callback:  # Only run callback if upload succeeded
            if self.uploading_file.endswith(".lz"):
                # Schedule callback to run after decompression completes
                # The callback will be triggered in updateCompressProgress when decompression finishes
                self.pending_decompress_callback = partial(callback, remotename[:-3], origin_path)
            else:
                Clock.schedule_once(lambda dt: callback(remotename, local_path), 0)
        # For iOS we display the file list remotely only so we need to refresh it but on main thread
        if (
            upload_result
            and not firmware
            and not self.uploading_file.endswith(".lz")
            and not getattr(self, "_batch_upload", False)
        ):
            Clock.schedule_once(self.file_popup.refresh_machine, 0)
        self._cleanup_firmware_temp(success=bool(upload_result))
        self._uploading_firmware = False
        self._upload_remote_path_override = None
        if getattr(self, "_batch_kind", None) == "upload" and not upload_result:
            # A failure or cancel leaves the operator to notice it, so do not start the rest.
            self._fail_batch_transfer()

    # -----------------------------------------------------------------------
    def confirm_reset(self, *args):
        self.confirm_popup.lb_title.text = tr._("Update Finished")
        self.confirm_popup.lb_content.text = tr._("Confirm to reset the machine?")
        self.confirm_popup.confirm = partial(self.resetMachine)
        self.confirm_popup.cancel = None
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def uploadCallback(self, packet_size, total_packets, success_count, error_count):
        packets = self.uploading_size / packet_size + (1 if self.uploading_size % packet_size > 0 else 0)
        Clock.schedule_once(partial(self.progressUpdate, total_packets * 100.0 / packets, "", False), 0)

    # -----------------------------------------------------------------------
    def cancelProcessingFile(self):
        self.controller.stream.cancel_process()

    # -----------------------------------------------------------------------
    def process_loaded_dir(self, listed_path=None):
        listed_path = listed_path or self._machine_ls_sent_path or self.file_popup.machine_dir
        is_dir = False
        file_list = []
        while self.controller.load_buffer.qsize() > 0:
            line = self.controller.load_buffer.get_nowait().strip("\r").strip("\n")
            if len(line) > 0 and line[0] != "<":
                file_infos = line.split()
                if (
                    len(file_infos) == 3
                    and not file_infos[0].startswith(".")
                    and file_infos[1].isdigit()
                    and file_infos[2].isdigit()
                ):
                    is_dir = False
                    file_infos[0] = file_infos[0].replace("\x01", " ")
                    if file_infos[0].endswith("/"):
                        is_dir = True
                        file_infos[0] = file_infos[0][:-1]
                    timestamp = 0
                    try:
                        timestamp = time.mktime(datetime.datetime.strptime(file_infos[2], "%Y%m%d%H%M%S").timetuple())
                    except:
                        pass
                    file_list.append(
                        {
                            "name": file_infos[0],
                            "path": machine_child_entry_path(listed_path, file_infos[0]),
                            "is_dir": is_dir,
                            "size": int(file_infos[1]),
                            "date": timestamp,
                            "date_raw": file_infos[2],
                        }
                    )

        self._note_sd_videos_listing(listed_path, file_list)
        Clock.schedule_once(partial(self.fill_remote_dir, file_list, listed_path), 0)

    # -----------------------------------------------------------------------
    def fill_remote_dir(self, file_list, listed_path=None, *args):
        listed_path = listed_path or None
        self.file_popup.apply_machine_listing(file_list, listed_path=listed_path)
        callback = self.fill_remote_dir_callback
        callback_path = self.fill_remote_dir_callback_path
        if callback and machine_listing_callback_matches(listed_path, callback_path):
            self.fill_remote_dir_callback = None
            self.fill_remote_dir_callback_path = None
            threading.Thread(target=callback, args=(file_list,)).start()

    # -----------------------------------------------------------------------
    def loadError(self, error_msg, *args):
        if self.backing_up_config:
            self._abort_config_backup()
        # close progress popups
        self.progress_popup.dismiss()
        # show message popup
        self.message_popup.lb_content.text = error_msg
        self.message_popup.open()

        # clear load buffer other will over load
        while self.controller.load_buffer.qsize() > 0:
            self.controller.load_buffer.get_nowait()

    # --------------------------------------------------------------`---------
    def progressStart(self, text, cancel_func, *args):
        self._progress_epoch = getattr(self, "_progress_epoch", 0) + 1
        self.progress_popup.progress_text = text
        self.progress_popup.progress_value = 0
        if cancel_func:
            self.progress_popup.cancel = cancel_func
            self.progress_popup.btn_cancel.disabled = False
        else:
            self.progress_popup.btn_cancel.disabled = True
        self.progress_popup.open()

    def _start_decompress_wait(self, displayname, *args):
        # The machine reports decompress progress before "upload success", so a small file can be
        # finished already. Watch for it only once the popup is open, so the finish closes this popup.
        self.progressStart(tr._("Decompressing") + "\n%s" % displayname, False)
        self.decomptime = time.time()
        self.decompstatus = True

    def _schedule_progress_finish(self, delay=0):
        """Close the progress popup later, unless a newer transfer has already taken it."""
        epoch = getattr(self, "_progress_epoch", 0)
        Clock.schedule_once(lambda _dt, epoch=epoch: self._finish_progress(epoch), delay)

    def _finish_progress(self, epoch, *args):
        if epoch != getattr(self, "_progress_epoch", None):
            return
        self.progress_popup.dismiss()

    # --------------------------------------------------------------`---------
    def progressUpdate(self, value, progress_text, button_disabled, *args):
        if getattr(self, "_batch_kind", None):
            # Decompression has already settled this file's transferred bytes.
            # A late upload percent must not paint over that or rewind the batch bar.
            if getattr(self, "_batch_upload_settled", False) and getattr(self, "_batch_index", None) == getattr(
                self, "_batch_settled_index", None
            ):
                return
            self._apply_batch_file_percent(value)
            return
        if progress_text != "":
            self.progress_popup.progress_text = progress_text
        self.progress_popup.btn_cancel.disabled = button_disabled
        self.progress_popup.progress_value = value

    def _begin_batch_progress(self, kind, files):
        """Open the batch popup. files is (path, size_in_bytes)."""
        self._batch_kind = kind
        self._batch_files = [(path, max(0, int(size))) for path, size in files]
        self._batch_index = 0
        self._batch_completed_bytes = 0
        self._batch_total_bytes = sum(size for _path, size in self._batch_files)
        self._batch_stop = False
        self._batch_file_active = False
        self._batch_upload_settled = False
        self._batch_settled_index = None
        self.batch_progress_popup.cancel = self.cancel_batch_transfer
        if "btn_batch_cancel" in self.batch_progress_popup.ids:
            self.batch_progress_popup.ids.btn_batch_cancel.disabled = False
        self._show_batch_file(0)

    def _show_batch_file(self, index):
        self._batch_index = index
        self._batch_upload_settled = False
        self._batch_settled_index = None
        self._apply_batch_file_percent(0)
        if not self.batch_progress_popup._is_open:
            self.batch_progress_popup.open()

    def _batch_bar_state(self, file_percent):
        """Return display values for the current file, or None when the index is stale."""
        files = getattr(self, "_batch_files", None) or []
        index = getattr(self, "_batch_index", 0)
        if not files or index < 0 or index >= len(files):
            return None
        path, size = files[index]
        completed = getattr(self, "_batch_completed_bytes", 0)
        total = getattr(self, "_batch_total_bytes", 0)
        file_pct, batch_pct = batch_percents(completed, size, file_percent, total)
        if total <= 0:
            batch_pct = min(100.0, 100.0 * (index + file_pct / 100.0) / len(files))
        done = completed + size * file_pct / 100.0
        return path, file_pct, batch_pct, done, total, index, files

    def _batch_bytes_caption(self, done, total):
        if total <= 0:
            return tr._("All files")
        return tr._("All files") + f"  {format_byte_count(done)} / {format_byte_count(total)}"

    def _apply_batch_file_percent(self, file_percent):
        state = self._batch_bar_state(file_percent)
        if state is None:
            return
        path, file_pct, batch_pct, done, total, index, files = state
        kind = tr._("Uploading") if self._batch_kind == "upload" else tr._("Downloading")
        popup = self.batch_progress_popup
        popup.file_text = f"{kind}\n{os.path.basename(path)}\n" + tr._("File %d of %d") % (index + 1, len(files))
        popup.file_value = file_pct
        popup.batch_text = self._batch_bytes_caption(done, total)
        popup.batch_value = batch_pct

    def _apply_batch_decompress_percent(self, index, percent):
        """Show machine decompression without treating it as untransferred bytes.

        The file has already been uploaded. A decompress percent near 0 must not
        pull the overall bar backward. ``index`` is the file the event belongs to.
        """
        if getattr(self, "_batch_kind", None) != "upload":
            return
        if index != getattr(self, "_batch_index", None):
            return
        state = self._batch_bar_state(100.0)
        if state is None:
            return
        self._batch_upload_settled = True
        self._batch_settled_index = index
        path, _file_pct, batch_pct, done, total, index, files = state
        percent = min(100.0, max(0.0, float(percent)))
        popup = self.batch_progress_popup
        popup.file_text = f"{tr._('Decompressing')}\n{os.path.basename(path)}\n" + tr._("File %d of %d") % (
            index + 1,
            len(files),
        )
        popup.file_value = percent
        popup.batch_text = self._batch_bytes_caption(done, total)
        popup.batch_value = batch_pct

    def _complete_current_batch_file(self):
        files = getattr(self, "_batch_files", None) or []
        index = getattr(self, "_batch_index", 0)
        if 0 <= index < len(files):
            self._batch_completed_bytes += files[index][1]
            self._batch_index = index + 1
            self._batch_upload_settled = False
            self._batch_settled_index = None
            if self._batch_index < len(files):
                self._apply_batch_file_percent(0)
            else:
                self.batch_progress_popup.file_value = 100
                self.batch_progress_popup.batch_value = 100
                total = getattr(self, "_batch_total_bytes", 0)
                self.batch_progress_popup.batch_text = self._batch_bytes_caption(total, total)

    def _end_batch_progress(self, *_args):
        self._batch_kind = None
        self._batch_file_active = False
        self._batch_stop = False
        self._batch_upload_settled = False
        self._batch_settled_index = None
        popup = getattr(self, "batch_progress_popup", None)
        if popup is not None and popup._is_open:
            popup.dismiss()

    def _fail_batch_transfer(self):
        """Stop a multi-file transfer and close its popup. A single file is unchanged."""
        if getattr(self, "_batch_kind", None) not in ("upload", "download"):
            return
        refresh = self._batch_kind == "upload"
        self._pending_uploads = []
        self._batch_upload = False
        self._batch_file_active = False
        self._batch_stop = True
        Clock.schedule_once(self._end_batch_progress, 0)
        if refresh and getattr(self, "file_popup", None) is not None:
            Clock.schedule_once(self.file_popup.refresh_machine, 0)

    def _batch_unstarted_note(self):
        """Tell the operator that files after the failed one were not started."""
        kind = getattr(self, "_batch_kind", None)
        if kind not in ("upload", "download"):
            return ""
        files = getattr(self, "_batch_files", None) or []
        index = getattr(self, "_batch_index", 0)
        remaining = max(0, len(files) - int(index) - 1)
        if remaining <= 0:
            return ""
        if remaining == 1:
            if kind == "upload":
                return "\n\n" + tr._("The remaining file was not uploaded.")
            return "\n\n" + tr._("The remaining file was not downloaded.")
        if kind == "upload":
            return "\n\n" + tr._("The remaining %d files were not uploaded.") % remaining
        return "\n\n" + tr._("The remaining %d files were not downloaded.") % remaining

    def cancel_batch_transfer(self):
        self._batch_stop = True
        self._pending_uploads = []
        self.cancelProcessingFile()
        # An upload that already returned has no thread left to close the popup.
        # An in-flight download must keep _batch_stop set until its worker notices.
        if (
            getattr(self, "_batch_kind", None) == "upload"
            and not getattr(self, "uploading", False)
            and not getattr(self, "_batch_file_active", False)
        ):
            self._fail_batch_transfer()

    # --------------------------------------------------------------`---------
    def progressFinish(self, *args):
        self.progress_popup.dismiss()

    # --------------------------------------------------------------`---------
    def _on_time_estimate_progress(self, state, percent):
        """Callback for GcodeViewer time estimate computation.

        'start'/'progress'/'done' drive the progress popup. 'updated' means a
        silent refresh applied new times (no popup).
        """
        if getattr(self, "_batch_kind", None):
            if state in ("updated", "done"):
                self.refresh_gcode_color_legend()
                self._refresh_idle_progress_info()
            return
        if state == "start":
            self.progressStart(tr._("Calculating run time estimate..."), None)
        elif state == "progress":
            self.progressUpdate(percent, "", True)
        elif state == "done":
            self.progressFinish()
            self.refresh_gcode_color_legend()
            self._refresh_idle_progress_info()
        elif state == "updated":
            self.refresh_gcode_color_legend()
            self._refresh_idle_progress_info()

    # --------------------------------------------------------------`---------
    _PROGRESS_TIMER_PAUSED_STATES = frozenset({"Hold", "Pause", "Wait", "Tool"})

    def _current_remaining_sec(self):
        return max(0.0, self._remaining_anchor_sec - (time.time() - self._remaining_anchor_time))

    def _seconds_until_line(self, line_no, live_remaining=None):
        """Seconds until a line: from start when idle, from the playhead when running."""
        if line_no is None or not self.selected_file_line_count:
            return None
        remaining_at = self.gcode_viewer.get_remaining_time_by_lineidx
        total_time = self.gcode_viewer.total_time or 0.0
        percent_target = play_percent_from_line(line_no, self.selected_file_line_count)
        if live_remaining is None:
            return seconds_from_start(
                gcode_remaining_target=remaining_at(line_no, 0.0),
                total_time=total_time,
                percent_target=percent_target,
            )
        current_line = self.played_lines or 1
        return seconds_until_target(
            gcode_remaining_now=remaining_at(current_line, 0.5),
            gcode_remaining_target=remaining_at(line_no, 0.0),
            live_remaining=live_remaining,
            percent_now=self.wpb_play.value,
            percent_target=percent_target,
        )

    def _tool_change_display_name(self, label):
        if label == "L":
            return tr._("Laser")
        if label == "P":
            return tr._("Probe")
        if label == "3DP":
            return tr._("3D Probe")
        return label

    def _playbar_tool_change_tooltip(self, label, line_no):
        app = App.get_running_app()
        playing = bool(app and self.playing)
        if playing and self.state in self._PROGRESS_TIMER_PAUSED_STATES:
            live_remaining = max(0.0, self._remaining_anchor_sec)
        elif playing:
            live_remaining = self._current_remaining_sec()
        else:
            live_remaining = None
        seconds = self._seconds_until_line(line_no, live_remaining)
        tool_name = self._tool_change_display_name(label)
        if seconds is None:
            return tr._("Tool change to {}").format(tool_name)
        if playing and seconds <= 0:
            return tr._("Tool change to {} passed").format(tool_name)
        return tr._("Tool change to {} in {}").format(tool_name, Utils.second2hour(int(seconds)))

    def _format_file_progress_info(self, *, playing, remaining_sec=None):
        """Progress-bar text while a file is selected, playing or idle."""
        app = App.get_running_app()
        path = (self.selected_remote_filename or self.selected_local_filename) if app else ""
        filename = os.path.basename(path) if path else ""
        if not playing:
            duration_sec = self.gcode_viewer.total_time or 0.0
            if duration_sec <= 0:
                return f" {filename}" if filename else ""
            return f" {filename} ({Utils.second2hour(int(duration_sec))} {tr._('estimated')})"
        remaining = remaining_sec if remaining_sec is not None else 0.0
        time_phrase = f"{Utils.second2hour(int(remaining))} to go"
        next_change = next_tool_change_after_line(self.tool_change_markers, self.played_lines)
        if next_change is not None and self.status_index % 2 == 1:
            next_line, next_label = next_change
            until_sec = self._seconds_until_line(next_line, remaining)
            if until_sec is not None:
                time_phrase = tr._("{} until {}").format(Utils.second2hour(int(until_sec)), next_label)
        return (
            f" {filename} ( {self.played_lines}/{self.selected_file_line_count} - {int(self.wpb_play.value)}%,"
            f" {Utils.second2hour(int(CNC.vars.get('playedseconds', 0) or 0))} {tr._('elapsed')}, {time_phrase} )"
        )

    def _refresh_idle_progress_info(self):
        app = App.get_running_app()
        if app is None or self.playing:
            return
        if self.selected_remote_filename or self.selected_local_filename:
            self.progress_info = self._format_file_progress_info(playing=False)

    def _update_progress_smooth(self, dt):
        """Refresh elapsed/remaining display every second while playing."""
        app = App.get_running_app()
        if (
            not self.playing
            or self.state == NOT_CONNECTED
            or (not self.selected_remote_filename and not self.selected_local_filename)
            or not self.selected_file_line_count
            or self.comms_waiting
            or self.state in self._PROGRESS_TIMER_PAUSED_STATES
        ):
            # While held/paused/disconnected, leave the last progress_info unchanged so both timers freeze.
            return
        self.progress_info = self._format_file_progress_info(playing=True, remaining_sec=self._current_remaining_sec())

    # --------------------------------------------------------------`---------
    def updateCompressProgress(self, value):
        percent = value * 100.0 / self.fileCompressionBlocks
        if getattr(self, "_batch_kind", None) == "upload":
            # Bind the file this sample belongs to. The clock can run it after
            # that file has finished and the next upload has started.
            index = getattr(self, "_batch_index", 0)
            Clock.schedule_once(
                lambda _dt, index=index, percent=percent: self._apply_batch_decompress_percent(index, percent),
                0,
            )
        else:
            Clock.schedule_once(partial(self.progressUpdate, percent, "", True), 0)
        if value == self.fileCompressionBlocks:
            if getattr(self, "_batch_kind", None) != "upload":
                self._schedule_progress_finish()
            if not getattr(self, "_batch_upload", False):
                Clock.schedule_once(self.file_popup.refresh_machine, 0)
            self.decompstatus = False
            # Call pending callback after decompression completes (for .lz files)
            if hasattr(self, "pending_decompress_callback") and self.pending_decompress_callback:
                # Capture callback before clearing it
                callback = self.pending_decompress_callback
                self.pending_decompress_callback = None
                # Schedule callback with a short delay to ensure decompression is fully complete
                Clock.schedule_once(lambda dt: callback(), 0.1)

    # -----------------------------------------------------------------------
    class _GraphValueFormatter(mticker.Formatter):
        """Tick and hover text without scientific notation."""

        def __call__(self, value, pos=None):
            return format_graph_value(value)

        def format_data(self, value):
            return format_graph_value(value)

        def format_data_short(self, value):
            return format_graph_value(value)

    def _init_graph_chart(self):
        fs = dp(8) * 1.2
        fig, ax1 = plt.subplots(1, 1)
        ax2 = ax1.twinx()

        (self._graph_line1,) = ax1.plot([], [], linewidth=1.5)
        (self._graph_line2,) = ax2.plot([], [], linewidth=1.5)

        ax1.set_xlabel("Time (s)", fontsize=fs)
        for ax in (ax1, ax2):
            ax.tick_params(labelsize=fs)
            ax.spines["top"].set_visible(False)
        self._sync_graph_hover_labels()
        # Plain decimals. The default short formatter writes low RPM as 5e+02.
        number_format = self._GraphValueFormatter()
        ax1.xaxis.set_major_formatter(number_format)
        ax1.yaxis.set_major_formatter(number_format)
        ax2.yaxis.set_major_formatter(number_format)
        self.graph_chart.cursor_xaxis_formatter = number_format
        self.graph_chart.cursor_yaxis_formatter = number_format
        self.graph_chart.cursor_yaxis2_formatter = number_format

        # Register the series before the figure is assigned so the hover can see
        # them. The hover chip is moved onto the overlay; leaving it in the plot's
        # BoxLayout would steal width from the chart.
        self.graph_chart.auto_cursor = True
        self.graph_chart._freeze_layout_after_draw = True
        self.graph_chart.figure = fig
        self.graph_chart.request_layout()
        self.graph_chart.xmin = -self.graph_time_range
        self.graph_chart.xmax = 0
        self._attach_graph_hover()
        self._apply_graph_theme(get_theme())

    def _attach_graph_hover(self):
        chart = self.graph_chart
        if chart is None or chart.hover_instance is not None:
            return
        add_hover(chart, mode="desktop", hover_type="compare", label_x="Time (s)", label_y="Value")
        hover = chart.hover_instance
        box = chart.parent
        overlay = None if box is None else box.parent
        if hover is None or box is None or overlay is None or hover.parent is not box:
            return
        box.remove_widget(hover)
        overlay.add_widget(hover)

    def _apply_graph_theme(self, theme):
        """Repaint the monitoring chart from the live theme."""
        fig = None if getattr(self, "graph_chart", None) is None else self.graph_chart.figure
        if fig is None or len(fig.axes) < 2 or getattr(self, "_graph_line1", None) is None:
            return
        background = tuple(theme.graph_bg)
        axis = tuple(theme.graph_axis)
        spine = tuple(theme.graph_spine)
        fig.patch.set_facecolor(background)
        for item in fig.axes:
            item.set_facecolor(background)
            item.tick_params(colors=axis)
            item.xaxis.label.set_color(axis)
            for name in ("bottom", "left", "right"):
                item.spines[name].set_color(spine)
        self._graph_line1.set_color(tuple(theme.graph_line_1))
        self._graph_line2.set_color(tuple(theme.graph_line_2))
        hover = getattr(self.graph_chart, "hover_instance", None)
        if hover is not None:
            text = tuple(theme.text)
            hover.text_color = text
            hover.background_color = tuple(theme.graph_panel)
            for child in getattr(hover, "children_list", []):
                child.text_color = text
            self._apply_graph_hover_line_color(hover, tuple(theme.graph_cursor))
        self._style_graph_axes()
        self.graph_chart.request_layout()
        self._render_graph_chart()

    def _style_graph_axes(self):
        fig = None if self.graph_chart is None else self.graph_chart.figure
        if fig is None or len(fig.axes) < 2:
            return
        theme = get_theme()
        fs = dp(8) * 1.2
        self._style_graph_axis(fig.axes[0], self.graph_line1_metric, tuple(theme.graph_line_1), "left", fs)
        self._style_graph_axis(fig.axes[1], self.graph_line2_metric, tuple(theme.graph_line_2), "right", fs)

    # -----------------------------------------------------------------------
    def _style_graph_axis(self, ax, metric_key, color, side, fs):
        metric = GRAPH_METRICS_BY_KEY.get(metric_key)
        visible = metric is not None and metric.visible
        ax.set_ylabel(tr._(metric.ylabel) if visible and metric.ylabel else "", fontsize=fs)
        ax.yaxis.label.set_color(color)
        hidden = tuple(get_theme().graph_spine)
        ax.tick_params(
            axis="y",
            colors=color if visible else hidden,
            labelsize=fs,
            labelleft=(side == "left" and visible),
            labelright=(side == "right" and visible),
        )

    def _graph_sample_count(self):
        gran = float(self.graph_granularity) or 1.0
        return max(1, round(float(self.graph_time_range) / gran))

    def _make_graph_samples(self, previous=None):
        maxlen = self._graph_sample_count()
        samples = {}
        for key, metric in GRAPH_METRICS_BY_KEY.items():
            if not metric.visible:
                continue
            old = list(previous[key]) if previous and key in previous else []
            samples[key] = deque(old[-maxlen:], maxlen=maxlen)
        return samples

    def _apply_graph_window(self, keep_samples=True):
        self._graph_samples = self._make_graph_samples(self._graph_samples if keep_samples else None)
        if self.graph_chart is not None:
            self.graph_chart.xmin = -self.graph_time_range
            self.graph_chart.request_layout()
        clock = getattr(self, "_graph_clock", None)
        if clock is not None:
            clock.cancel()
        self._graph_clock = Clock.schedule_interval(self._update_graph_chart, self.graph_granularity)
        self._render_graph_chart()

    # -----------------------------------------------------------------------
    def set_graph_line_metric(self, line, label):
        key = graph_metric_key_from_label(label)
        attr = "graph_line1_metric" if line == 1 else "graph_line2_metric"
        if getattr(self, attr) == key:
            return
        setattr(self, attr, key)
        self._persist_graph_options()
        self._sync_graph_hover_labels()
        self._style_graph_axes()
        self.graph_chart.request_layout()
        self._render_graph_chart()

    def _sync_graph_hover_labels(self):
        """Name each series on the compare hover so both values are labeled."""
        line1 = getattr(self, "_graph_line1", None)
        line2 = getattr(self, "_graph_line2", None)
        if line1 is None or line2 is None:
            return
        line1.set_label(graph_metric_label(self.graph_line1_metric))
        line2.set_label(graph_metric_label(self.graph_line2_metric))
        if line1.get_label() == line2.get_label():
            line2.set_label(f"{line2.get_label()} (2)")
        chart = getattr(self, "graph_chart", None)
        hover = None if chart is None else getattr(chart, "hover_instance", None)
        if hover is None or not hasattr(hover, "create_child") or not chart.lines:
            return
        hover.create_child(chart.lines)
        text = tuple(get_theme().text)
        hover.text_color = text
        for child in hover.children_list:
            child.text_color = text
        self._apply_graph_hover_line_color(hover, tuple(get_theme().graph_cursor))

    def _apply_graph_hover_line_color(self, hover, color):
        """The compare-hover guide is a fixed blue in the library rule."""
        for instruction in hover.canvas.after.children:
            if isinstance(instruction, Color):
                instruction.rgba = color
                return

    def set_graph_setting(self, setting, label):
        if setting in ("line1", "line2"):
            self.set_graph_line_metric(1 if setting == "line1" else 2, label)
            return
        if setting == "time_range":
            value = graph_number_from_label(label, GRAPH_TIME_RANGES)
            if value is None or abs(value - self.graph_time_range) < 1e-9:
                return
            self.graph_time_range = value
            self._persist_graph_options()
            self._apply_graph_window()
            return
        if setting == "granularity":
            value = graph_number_from_label(label, GRAPH_GRANULARITIES)
            if value is None or abs(value - self.graph_granularity) < 1e-9:
                return
            self.graph_granularity = value
            self._persist_graph_options()
            self._apply_graph_window(keep_samples=False)

    def _stored_graph_metric(self, option, default):
        if not Config.has_option("carvera", option):
            return default
        key = Config.get("carvera", option)
        if key in GRAPH_METRICS_BY_KEY:
            return key
        return default

    def _stored_graph_number(self, option, allowed, default):
        if not Config.has_option("carvera", option):
            return default
        try:
            parsed = float(Config.get("carvera", option))
        except (TypeError, ValueError):
            return default
        for value in allowed:
            if abs(float(value) - parsed) < 1e-9:
                return value
        return default

    def _restore_graph_options(self):
        self.graph_line1_metric = self._stored_graph_metric("graph_line1", GRAPH_METRIC_DEFAULT_LINE1)
        self.graph_line2_metric = self._stored_graph_metric("graph_line2", GRAPH_METRIC_DEFAULT_LINE2)
        self.graph_time_range = self._stored_graph_number(
            "graph_time_range", GRAPH_TIME_RANGES, GRAPH_DEFAULT_TIME_RANGE
        )
        self.graph_granularity = self._stored_graph_number(
            "graph_granularity", GRAPH_GRANULARITIES, GRAPH_DEFAULT_GRANULARITY
        )
        self._graph_options_ready = True

    def _persist_graph_options(self):
        if not getattr(self, "_graph_options_ready", False):
            return
        config_write_many(
            {
                "carvera": {
                    "graph_line1": self.graph_line1_metric,
                    "graph_line2": self.graph_line2_metric,
                    "graph_time_range": str(self.graph_time_range),
                    "graph_granularity": str(self.graph_granularity),
                }
            }
        )

    # -----------------------------------------------------------------------
    def _close_graph_controls(self):
        controls = self.ids.get("graph_controls")
        if controls is not None:
            controls.adjust_open = False

    # -----------------------------------------------------------------------
    def _cnc_source(self):
        """This connection's status dict, not whichever session the UI thread last bound."""
        data = getattr(self, "_cnc_vars", None)
        if isinstance(data, dict):
            return data
        return CNC.vars

    def _cnc_float(self, name):
        try:
            value = self._cnc_source().get(name, 0)
            if value is None:
                return 0.0
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _graph_metric_sample(self, metric):
        if metric.key == "rpm_deviation":
            return rpm_deviation_percent(self._cnc_float("curspindle"), self._cnc_float("tarspindle"))
        if metric.key == "mrr":
            return self._graph_mrr_sample()
        return self._cnc_float(metric.cnc_var)

    def _graph_mrr_sample(self):
        if not self.playing:
            return mrr_graph_sample(None, 100.0)
        viewer = getattr(self, "gcode_viewer", None)
        if viewer is None or not hasattr(viewer, "get_sim_mrr_at_playhead"):
            return mrr_graph_sample(None, 100.0)
        ov = self._cnc_source().get("OvFeed", 100) or 100
        try:
            ov = float(ov)
        except (TypeError, ValueError):
            ov = 100.0
        return mrr_graph_sample(viewer.get_sim_mrr_at_playhead(), ov)

    # -----------------------------------------------------------------------
    def _update_graph_chart(self, *_args):
        with use_session_vars(getattr(self, "_cnc_vars", None)):
            for key, metric in GRAPH_METRICS_BY_KEY.items():
                if not metric.visible or key not in self._graph_samples:
                    continue
                self._graph_samples[key].append(self._graph_metric_sample(metric))
            if self.graph_pane_open and not self.graph_updates_paused:
                self._render_graph_chart()

    # -----------------------------------------------------------------------
    def _render_graph_chart(self):
        if self.graph_updates_paused:
            return
        if self.graph_chart is None or getattr(self, "_graph_line1", None) is None:
            return
        n = max((len(samples) for samples in self._graph_samples.values()), default=0)
        gran = float(self.graph_granularity)
        times = [-(n - 1 - i) * gran for i in range(n)] if n else []
        self.graph_chart.xmin = -self.graph_time_range
        self._render_graph_line(self._graph_line1, self.graph_line1_metric, times, "ymin", "ymax")
        self._render_graph_line(self._graph_line2, self.graph_line2_metric, times, "ymin2", "ymax2")
        self.graph_chart.draw_series()

    def save_monitoring_graph(self):
        """Ask for a folder, then write the current chart image and a CSV of samples."""

        def on_confirm(popup, dest):
            popup.dismiss()
            folder = dest if os.path.isdir(dest) else os.path.dirname(dest)
            self._write_monitoring_graph(folder)

        open_local_file_picker(
            title=tr._("Choose where to save the monitoring graph"),
            on_confirm=on_confirm,
            confirm_label=tr._("Select"),
            size_hint=(0.82, 0.85),
            folder_only=True,
        )

    def _write_monitoring_graph(self, folder):
        """Write the graph as it is now, including a paused trace. Does not take a new sample."""
        fig = None if self.graph_chart is None else self.graph_chart.figure
        if fig is None:
            self.show_message_popup(tr._("The monitoring graph is not ready to save."), False)
            return
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        base = os.path.join(folder, f"monitoring-graph-{stamp}")
        image_path = base + ".png"
        csv_path = base + ".csv"
        try:
            fig.savefig(image_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
            self._write_monitoring_graph_csv(csv_path)
        except Exception as error:
            logger.exception("failed to save monitoring graph")
            self.show_message_popup(tr._("Could not save the monitoring graph.") + f"\n{error}", False)
            return
        self.show_message_popup(
            tr._("Saved the monitoring graph.") + f"\n{os.path.basename(image_path)}\n{os.path.basename(csv_path)}",
            False,
        )

    def _write_monitoring_graph_csv(self, path):
        samples = (
            self._graph_paused_samples
            if self.graph_updates_paused and getattr(self, "_graph_paused_samples", None) is not None
            else getattr(self, "_graph_samples", None) or {}
        )
        keys = [
            key
            for key, metric in GRAPH_METRICS_BY_KEY.items()
            if metric.visible and key in samples and len(samples[key])
        ]
        count = max((len(samples[key]) for key in keys), default=0)
        step = float(self.graph_granularity) or 1.0

        def csv_number(value):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return ""
            if number != number or number in (float("inf"), float("-inf")):
                return ""
            text = f"{number:.6f}".rstrip("0").rstrip(".")
            return "0" if text in ("", "-") else text

        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Time (s)", *[graph_metric_label(key) for key in keys]])
            for index in range(count):
                row = [f"{-(count - 1 - index) * step:.3f}"]
                for key in keys:
                    series = samples[key]
                    sample_index = index - (count - len(series))
                    if sample_index < 0:
                        row.append("")
                    else:
                        row.append(csv_number(series[sample_index]))
                writer.writerow(row)

    # -----------------------------------------------------------------------
    def _render_graph_line(self, line, metric_key, times, ymin_attr, ymax_attr):
        metric = GRAPH_METRICS_BY_KEY.get(metric_key)
        if metric is None or not metric.visible:
            line.set_visible(False)
            line.set_data([], [])
            return
        samples = list(self._graph_samples[metric.key])
        finite = [sample for sample in samples if sample == sample]
        ymin, ymax = graph_metric_ylim(metric.key, finite or None)
        setattr(self.graph_chart, ymin_attr, ymin)
        setattr(self.graph_chart, ymax_attr, ymax)
        if not finite:
            line.set_visible(False)
            line.set_data([], [])
            return
        line.set_visible(True)
        line.set_data(times, samples)

    # -----------------------------------------------------------------------
    def _sync_connection_buttons(self):
        """Keep Connect available while another machine may be opened in a new tab."""
        dropdown = getattr(self, "status_drop_down", None)
        if dropdown is None:
            return
        block_new = session_is_connected(self) and not allow_multiple_connections()
        dropdown.btn_connect_usb.disabled = block_new
        dropdown.btn_connect_wifi.disabled = block_new
        dropdown.btn_connect_network.disabled = block_new

    def _defer_to_new_session(self, start):
        """Open another Controller tab when this one is already connected."""
        host = getattr(self, "connection_host", None)
        if host is None:
            return False
        if getattr(self, "_opening_additional", False):
            return True
        if not should_open_additional_session(session_is_connected(self), allow_multiple_connections()):
            return False
        # Return to the event loop first so the address popup can close.
        self._opening_additional = True

        def begin(dt):
            self._opening_additional = False
            host.open_additional(start)

        Clock.schedule_once(begin, 0)
        return True

    def updateStatus(self, *args):
        """Refresh this connection, then restore the CNC vars the caller had bound."""
        with use_session_vars(getattr(self, "_cnc_vars", None)):
            self._update_status_body(*args)

    def _update_status_body(self, *args):
        try:
            now = time.time()
            self.heartbeat_time = now
            app = App.get_running_app()
            self._sync_connection_buttons()
            host = getattr(self, "connection_host", None)
            if host is not None:
                host.refresh_tab(self)

            # The App.get_running_app() can return None in certain situations, especially during initialization or shutdown.
            if app is None:
                return

            if demo_is_active():
                apply_demo_readout(self)
                return

            # Clear the comms-wait overlay. Machine state itself was never changed.
            if self.comms_waiting:
                self.comms_waiting = 0
                if self.playing:
                    # Remaining was parked when the overlay appeared.
                    self._remaining_anchor_time = now
                self.status_data_view.main_text = CNC.vars["state"]
                CNC.vars["color"] = machine_state_color(CNC.vars["state"])
                self.status_data_view.color = CNC.vars["color"]
                if CNC.vars["state"] != NOT_CONNECTED:
                    logger.info("Machine status response received — comms restored")

            # First real machine state ends the post-connect heartbeat grace window.
            if CNC.vars["state"] not in (NOT_CONNECTED, CONNECTED):
                self.controller._heartbeat_grace_until = 0

            if self.state != CNC.vars["state"]:
                prev_state = self.state
                self.state = CNC.vars["state"]
                CNC.vars["color"] = machine_state_color(self.state)
                self.status_data_view.color = CNC.vars["color"]
                self.holding = 1 if self.state == "Hold" else 0
                self.pausing = 1 if self.state == "Pause" else 0
                self.waiting = 1 if self.state == "Wait" else 0
                self.tooling = 1 if self.state == "Tool" else 0
                if self.playing:
                    was_paused = prev_state in self._PROGRESS_TIMER_PAUSED_STATES
                    now_paused = self.state in self._PROGRESS_TIMER_PAUSED_STATES
                    if now_paused and not was_paused:
                        # Park remaining so pause duration is not subtracted on resume.
                        self._remaining_anchor_sec = self._current_remaining_sec()
                        self._remaining_anchor_time = now
                    elif was_paused and not now_paused:
                        self._remaining_anchor_time = now
                # update status
                self.status_data_view.main_text = self.state
                if self.state == NOT_CONNECTED:
                    self._finish_pcb_review(self._pcb_run)
                    self.status_data_view.minr_text = tr._("disconnect")
                    self._sync_connection_buttons()
                    self.status_drop_down.btn_disconnect.disabled = True
                    self._confirmed_config_snapshot = None
                    self.config_loaded = False
                    self.config_loading = False
                    self._config_apply_failed = False
                    self._config_download_failures = 0
                    self.fw_version = ""
                    self.machine_model = ""
                    self._firmware_published = False
                    Clock.schedule_once(lambda *_: self._refresh_firmware_update_state(), 0)
                    self.model = ""
                    self.has_anchor2 = True
                    self.fw_version_digitized = 0
                    self.is_community_firmware = False
                    self.supports_auto_ext_out = False
                    self.supports_camera = False
                    self.sd_videos_available = False
                    self._sd_videos_probe_inflight = False
                    self._sd_videos_probe_keep = None
                    self.sd_videos_available = False
                    CNC.vars["tl_status"] = 0
                    CNC.vars["tl_transfer"] = 0
                    CNC.vars["tl_requested"] = 0
                    CNC.vars["tl_recording"] = 0
                    CNC.vars["tl_sd_used"] = 0
                    CNC.vars["tl_sd_total"] = 0
                    CNC.vars["ota_phase"] = 0
                    CNC.vars["ota_progress"] = 0
                    self.camera_checked = False
                    self.camera_probe += 1  # discard the result of a probe still in flight
                    self.camera_stream.stop()
                    if self.gcode_viewer is not None:
                        self.gcode_viewer.set_bed(None, visible=False)
                    self.controller.is_community_firmware = False
                    self.controller._session_lights_applied = False
                    self.machine_metadata_query_time = 0

                    # Clean up light toggle binding when disconnected
                    if hasattr(self, "_light_toggle_bound"):
                        self.unbind(light_state=self._on_light_state_changed)
                        delattr(self, "_light_toggle_bound")

                    # Check if we should show reconnection popup (only if not a manual disconnect and not already reconnecting).
                    # Leaving the practice view restores N/A without a link drop.
                    if (
                        not getattr(self, "_suppress_reconnect_popup", False)
                        and not self.controller._manual_disconnect
                        and not self.reconnection_popup._is_open
                    ):
                        auto_reconnect_enabled = Config.getboolean("carvera", "auto_reconnect_enabled", fallback=True)
                        reconnect_wait_time = Config.getint("carvera", "reconnect_wait_time", fallback=10)
                        reconnect_attempts = Config.getint("carvera", "reconnect_attempts", fallback=3)
                        self.controller.set_reconnection_config(
                            auto_reconnect_enabled, reconnect_wait_time, reconnect_attempts
                        )
                        if auto_reconnect_enabled:
                            self.reconnection_popup.start_countdown(
                                reconnect_attempts,
                                reconnect_wait_time,
                                self._auto_attempt_reconnect,
                                self.on_reconnect_failed,
                                in_progress=self._reconnect_in_progress,
                                manual_callback=self.attempt_reconnect,
                            )
                            Clock.schedule_interval(self.reconnection_popup.countdown_tick, 1.0)
                        else:
                            self.reconnection_popup.show_manual_reconnect(self.attempt_reconnect)
                        if getattr(self, "_foreground", True):
                            self.reconnection_popup.open()
                else:
                    self.status_data_view.minr_text = "WiFi" if self.controller.connection_type == CONN_WIFI else "USB"
                    self._sync_connection_buttons()
                    self.status_drop_down.btn_disconnect.disabled = False

                    # If we just reconnected, stop any reconnection popup and timer
                    if self.reconnection_popup._is_open:
                        Clock.unschedule(self.reconnection_popup.countdown_tick)
                        self.reconnection_popup.dismiss()

                    # Notify that reconnection succeeded
                    self.controller.notify_reconnection_success()

                    # Reset manual disconnect flag since we're now connected
                    self.controller._manual_disconnect = False

                    # Look for a camera, only one time per connection
                    if not self.camera_checked and self.controller.connection_type == CONN_WIFI:
                        self.camera_checked = True
                        self.camera_probe += 1
                        host = self.controller.connection_address.split(":")[0]
                        threading.Thread(
                            target=self._detect_camera, args=(host, self.camera_probe), daemon=True
                        ).start()

                self.status_drop_down.btn_unlock.disabled = self.state != "Alarm" and self.state != "Sleep"
                if (CNC.vars["halt_reason"] in HALT_REASON and CNC.vars["halt_reason"] > 20) or self.state == "Sleep":
                    self.status_drop_down.btn_unlock.text = "Reset"
                else:
                    self.status_drop_down.btn_unlock.text = "Unlock"

            # Turn session lights on once firmware is known
            if self.state != NOT_CONNECTED and self.fw_version and not self.controller._session_lights_applied:
                self.controller.apply_session_lights(True)

            # load config, only one time per connection
            if (
                not self.playing
                and not self.config_loaded
                and not self.config_loading
                and not self._config_apply_failed
                and not getattr(self, "_wifi_connect_in_progress", False)
                and not getattr(self, "_usb_connect_in_progress", False)
                and self._config_download_failures < MAX_CONFIG_DOWNLOAD_ATTEMPTS
                and self.state == "Idle"
            ):
                if not self.model or not self.fw_version:
                    if now - self.machine_metadata_query_time > 1:
                        self.check_model_metadata()
                else:
                    self.config_loading = True
                    self.download_config_file()

                    # Bind light toggle button to LightProperty (only once per connection)
                    if not hasattr(self, "_light_toggle_bound"):
                        self.bind_light_toggle_to_property()
                        self._light_toggle_bound = True

            # Recompute firmware update availability once the machine version is known.
            if self._update_snapshot is not None:
                self._refresh_firmware_update_state()

            if self._pcb_run and self._pcb_popup and self._pcb_run.active(self.controller):
                self._show_pcb_popup()

            # Alarm and tool dialogs follow the visible tab. The state text updates either way.
            if self.state == "Alarm" or self.state == "Sleep":
                self._finish_pcb_review(self._pcb_run)
                if getattr(self, "_foreground", True) and not self.alarm_triggered:
                    self.alarm_triggered = True
                    if self.state == "Alarm":
                        self.open_halt_confirm_popup()
                    else:
                        self.open_sleep_confirm_popup()
            elif self.state == "Tool":
                if getattr(self, "_foreground", True) and not self.tool_triggered:
                    self.tool_triggered = True
                    self.open_tool_confirm_popup()
            else:
                if (self.alarm_triggered or self.tool_triggered) and (
                    self.confirm_popup.showing or self.unlock_popup.showing
                ):
                    if self.confirm_popup.showing:
                        self.confirm_popup.dismiss()
                    if self.unlock_popup.showing:
                        self.unlock_popup.dismiss()
                self.tool_triggered = False
                self.alarm_triggered = False

            # update x data
            self.x_data_view.main_text = "{:.3f}".format(CNC.vars["wx"])
            self.x_data_view.minr_text = "{:.3f}".format(CNC.vars["mx"])
            self.x_data_view.scale = 80.0 if self.lasering else 100.0
            # update y data
            self.y_data_view.main_text = "{:.3f}".format(CNC.vars["wy"])
            self.y_data_view.minr_text = "{:.3f}".format(CNC.vars["my"])
            self.y_data_view.scale = 80.0 if self.lasering else 100.0
            # update z data
            self.z_data_view.main_text = "{:.3f}".format(CNC.vars["wz"])
            self.z_data_view.minr_text = "{:.3f}".format(CNC.vars["mz"])
            self.z_data_view.scale = 80.0 if self.lasering or CNC.vars["max_delta"] != 0.0 else 100.0
            self.z_drop_down.status_max.value = "{:.3f}".format(CNC.vars["max_delta"])

            # update a data
            digi_len = 7 - len(str(int(CNC.vars["ma"])))
            if digi_len < 0:
                digi_len = 0
            if digi_len > 3:
                digi_len = 3
            self.a_data_view.main_text = str("{:." + str(digi_len) + "f}").format(CNC.vars["wa"])
            self.a_data_view.minr_text = "{:.3f}".format(CNC.vars["ma"])

            # update feed data
            self.feed_data_view.main_text = "{:.0f}".format(CNC.vars["curfeed"])
            self.feed_data_view.scale = CNC.vars["OvFeed"]
            self.feed_data_view.active = CNC.vars["curfeed"] > 0.0
            if self.status_index % 2 == 0:
                self.feed_data_view.minr_text = "{:.0f}".format(CNC.vars["OvFeed"]) + " %"
            else:
                self.feed_data_view.minr_text = "{:.0f}".format(CNC.vars["tarfeed"])

            elapsed = now - self.control_list["feedrate_scale"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setFeedScale(self.control_list["feedrate_scale"][1])
                    self.control_list["feedrate_scale"][0] = now - 2
            elif elapsed > 3 and self.feed_drop_down.opened:
                self.feed_drop_down.status_scale.value = "{:.0f}".format(CNC.vars["OvFeed"]) + "%"
                self.feed_drop_down.status_target.value = "{:.0f}".format(CNC.vars["tarfeed"])
                if self.feed_drop_down.scale_slider.value != CNC.vars["OvFeed"]:
                    self.feed_drop_down.scale_slider.set_flag = True
                    self.feed_drop_down.scale_slider.value = CNC.vars["OvFeed"]

            # update spindle/laser data (single button: icon and content depend on laser mode)
            v = self.spindle_laser_data_view
            if CNC.vars["lasermode"]:
                v.data_icon = "data/laser.png"
                v.tooltip_txt = tr._("Laser Settings")
                v.main_text = "{:.1f}".format(CNC.vars["laserpower"])
                v.minr_text = "{:.0f}".format(CNC.vars["laserscale"]) + " %"
                v.scale = CNC.vars["laserscale"]
                v.active = CNC.vars["lasermode"]
            else:
                v.data_icon = "data/spindle.png"
                v.tooltip_txt = tr._("Spindle and Vacuum Overrides")
                v.main_text = "{:.0f}".format(CNC.vars["curspindle"])
                v.scale = CNC.vars["OvSpindle"]
                v.active = CNC.vars["curspindle"] > 0.0
                if self.status_index % 4 == 0:
                    v.minr_text = "{:.0f}".format(CNC.vars["tarspindle"])
                elif self.status_index % 4 == 1:
                    v.minr_text = "{:.0f}".format(CNC.vars["OvSpindle"]) + " %"
                elif self.status_index % 4 == 2:
                    v.minr_text = "{:.1f}".format(CNC.vars["spindletemp"]) + " °C"
                else:
                    v.minr_text = "Vac: {}".format("On" if CNC.vars["vacuummode"] else "Off")

            self.spindle_or_laser_is_on = self.state not in (NOT_CONNECTED, CONNECTED) and (
                (not CNC.vars["lasermode"] and CNC.vars["curspindle"] > 0.0)
                or (CNC.vars["lasermode"] and CNC.vars["laserpower"] > 0.0)
            )

            elapsed = now - self.control_list["vacuum_mode"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setVacuumMode(self.control_list["vacuum_mode"][1])
                    self.control_list["vacuum_mode"][0] = now - 2
            elif elapsed > 3:
                if self.spindle_drop_down.vacuum_switch.active != CNC.vars["vacuummode"]:
                    self.spindle_drop_down.vacuum_switch.set_flag = True
                    self.spindle_drop_down.vacuum_switch.active = CNC.vars["vacuummode"]

            elapsed = now - self.control_list["extout_mode"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setExtOutMode(self.control_list["extout_mode"][1])
                    self.control_list["extout_mode"][0] = now - 2
            elif elapsed > 3:
                if self.spindle_drop_down.extout_switch.active != CNC.vars["extoutmode"]:
                    self.spindle_drop_down.extout_switch.set_flag = True
                    self.spindle_drop_down.extout_switch.active = CNC.vars["extoutmode"]
                if self.coord_popup._is_open:
                    extout_switch_play = self.coord_popup.ids.extout_switch_play
                    if extout_switch_play.active != CNC.vars["extoutmode"]:
                        extout_switch_play.set_flag = True
                        extout_switch_play.active = CNC.vars["extoutmode"]

            for control_name, setter, var_name, switch_id in (
                ("autoblow_mode", self.controller.setAutoBlowMode, "autoblowmode", "autoblow_switch_play"),
                (
                    "autobedclean_mode",
                    self.controller.setAutoBedCleanMode,
                    "autobedcleanmode",
                    "autobedclean_switch_play",
                ),
                ("ionizer_mode", self.controller.setIonizerMode, "ionizermode", "ionizer_switch_play"),
                ("timelapse_record", self.controller.setTimelapseRecord, "tl_requested", "timelapse_switch_play"),
            ):
                elapsed = now - self.control_list[control_name][0]
                if elapsed < 2:
                    if elapsed > 0.5:
                        setter(self.control_list[control_name][1])
                        self.control_list[control_name][0] = now - 2
                elif elapsed > 3 and self.coord_popup._is_open:
                    switch = self.coord_popup.ids[switch_id]
                    if switch.active != CNC.vars[var_name]:
                        switch.set_flag = True
                        switch.active = CNC.vars[var_name]

            elapsed = now - self.control_list["spindle_scale"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setSpindleScale(self.control_list["spindle_scale"][1])
                    self.control_list["spindle_scale"][0] = now - 2
            elif elapsed > 3 and self.spindle_drop_down.opened:
                self.spindle_drop_down.status_scale.value = "{:.0f}".format(CNC.vars["OvSpindle"]) + "%"
                self.spindle_drop_down.status_target.value = "{:.0f}".format(CNC.vars["tarspindle"])
                self.spindle_drop_down.status_temp.value = "{:.1f}".format(CNC.vars["spindletemp"]) + "°C"
                if self.spindle_drop_down.scale_slider.value != CNC.vars["OvSpindle"]:
                    self.spindle_drop_down.scale_slider.set_flag = True
                    self.spindle_drop_down.scale_slider.value = CNC.vars["OvSpindle"]

            self.tool = CNC.vars["tool"]

            # update tool data
            if CNC.vars["tool"] < 0:
                if self.lasering or CNC.vars["tool"] == LASER_TOOL_NUMBER:
                    self.tool_data_view.main_text = tr._("Laser")
                    if self.status_index % 2 == 0:
                        self.tool_data_view.minr_text = "TLO: {:.3f}".format(CNC.vars["tlo"])
                    else:
                        self.tool_data_view.minr_text = "WP: {:.2f}v".format(CNC.vars["wpvoltage"])
                    self.tool_drop_down.status_tlo.value = "{:.3f}".format(CNC.vars["tlo"])
                else:
                    self.tool_data_view.main_text = tr._("None")
                    self.tool_data_view.minr_text = "WP: {:.2f}v".format(CNC.vars["wpvoltage"])
                    self.tool_drop_down.status_tlo.value = "N/A"
            else:
                if self.status_index % 2 == 0:
                    self.tool_data_view.minr_text = "TLO: {:.3f}".format(CNC.vars["tlo"])
                else:
                    self.tool_data_view.minr_text = "WP: {:.2f}v".format(CNC.vars["wpvoltage"])
                self.tool_drop_down.status_tlo.value = "{:.3f}".format(CNC.vars["tlo"])
                if CNC.vars["tool"] == 0:
                    self.tool_data_view.main_text = tr._("Probe")
                elif CNC.vars["tool"] == LASER_TOOL_NUMBER:
                    self.tool_data_view.main_text = tr._("Laser")
                elif CNC.vars["tool"] == PROBE_3D_TOOL_NUMBER:
                    self.tool_data_view.main_text = tr._("3DProb")
                else:
                    self.tool_data_view.main_text = "{:.0f}".format(CNC.vars["tool"])
            self.tool_drop_down.status_wpvoltage.value = "{:.2f}v".format(CNC.vars["wpvoltage"])
            self.tool_drop_down.status_comp_mode.value = cutter_comp_mode_label(int(CNC.vars["cutter_comp_mode"]))
            self.tool_drop_down.status_tool_dia.value = "{:.3f}".format(CNC.vars["tool_diameter"])
            self.tool_drop_down.status_tool_wear.value = "{:.3f}".format(CNC.vars["tool_diameter_wear"])
            self.tool_data_view.scale = 80.0 if int(CNC.vars["cutter_comp_mode"]) != 0 else 100.0

            self.tool_data_view.active = CNC.vars["atc_state"] in [1, 2, 3]

            # update laser status
            if CNC.vars["lasermode"]:
                if not self.lasering:
                    self.coord_popup.set_config("margin", "active", False)
                    self.coord_popup.set_config("zprobe", "active", False)
                    self.coord_popup.set_config("leveling", "active", False)
                    self.coord_popup.load_config()
                    self.lasering = True
            else:
                self.lasering = False

            # laser drop down UI (spindle/laser top bar content updated above)
            self.laser_drop_down.status_scale.value = "{:.0f}".format(CNC.vars["laserscale"]) + "%"

            # update coordinate system data
            coord_system_index = CNC.vars["active_coord_system"]
            coord_system_name = self.wcs_names[coord_system_index]
            rotation_angle = CNC.vars["rotation_angle"]
            has_rotation = abs(rotation_angle) > 0.01
            desc_key = coord_system_name.lower().replace(".", "_") + "_description"
            try:
                wcs_description = Config.get("carvera", desc_key).strip()
            except Exception:
                wcs_description = ""
            description_is_name = not wcs_description or wcs_description == coord_system_name
            self.coord_system_data_view.main_text = wcs_description if not description_is_name else coord_system_name
            rotation_text = f"{rotation_angle:.3f}°"
            if description_is_name or has_rotation and self.status_index % 2 == 1:
                self.coord_system_data_view.minr_text = rotation_text
            else:
                self.coord_system_data_view.minr_text = coord_system_name
            self.coord_system_data_view.scale = 80.0 if has_rotation else 100.0

            if self.gcode_viewer is not None and self.gcode_viewer.bed_visible:
                self.gcode_viewer.update_bed_wcs()

            # Update WCS Settings popup if it's open
            if hasattr(self, "wcs_settings_popup") and self.wcs_settings_popup.parent:
                self.wcs_settings_popup.update_active_wcs_button(coord_system_name)

            elapsed = now - self.control_list["laser_mode"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    if self.control_list["laser_mode"][1]:
                        self.enable_laser_mode_confirm_popup()
                    else:
                        self.controller.setLaserMode(False)
                    self.control_list["laser_mode"][0] = now - 2
            elif elapsed > 3:
                if self.laser_drop_down.switch.active != CNC.vars["lasermode"]:
                    self.laser_drop_down.switch.set_flag = True
                    self.laser_drop_down.switch.active = CNC.vars["lasermode"]

            elapsed = now - self.control_list["laser_test"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setLaserTest(self.control_list["laser_test"][1])
                    self.control_list["laser_test"][0] = now - 2
            elif elapsed > 3:
                if self.laser_drop_down.test_switch.active != CNC.vars["lasertesting"]:
                    self.laser_drop_down.test_switch.set_flag = True
                    self.laser_drop_down.test_switch.active = CNC.vars["lasertesting"]

            elapsed = now - self.control_list["laser_scale"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setLaserScale(self.control_list["laser_scale"][1])
                    self.control_list["laser_scale"][0] = now - 2
            elif elapsed > 3 and self.laser_drop_down.opened:
                if self.laser_drop_down.scale_slider.value != CNC.vars["laserscale"]:
                    self.laser_drop_down.scale_slider.set_flag = True
                    self.laser_drop_down.scale_slider.value = CNC.vars["laserscale"]

            use_cf_playing_flag = self.is_community_firmware and self.fw_version_digitized >= Utils.digitize_v(
                "2.1.0"
            )  # in community firmware > 2.1.0 the machine state has a is_playing attribute
            if CNC.vars["state"] == NOT_CONNECTED:
                machine_not_playing = True
            elif use_cf_playing_flag:
                machine_not_playing = CNC.vars["is_playing"] == 0
            else:
                machine_not_playing = CNC.vars["playedlines"] <= 0

            self._update_playback_event(machine_not_playing)

            # update progress bar and set selected
            if machine_not_playing:
                # not playing - check if we were playing before (interrupted playback)
                if self.played_lines > 0:
                    # Playback was interrupted, update resume at line with last executed line
                    self.update_resume_at_line_from_played_line(
                        self.played_lines, play_percent_from_line(self.played_lines, self.selected_file_line_count)
                    )
                    self.played_lines = 0  # Reset after updating

                self.playing = False
                self.wpb_margin.value = 0
                self.wpb_zprobe.value = 0
                self.wpb_leveling.value = 0
                self.wpb_play.value = 0
                # Stop smooth progress updates
                if self._progress_smooth_clock is not None:
                    self._progress_smooth_clock.cancel()
                    self._progress_smooth_clock = None

                last_job_elapsed = ""
                if CNC.vars["playedseconds"] > 0:
                    last_job_elapsed = " ( {} elapsed )".format(Utils.second2hour(CNC.vars["playedseconds"]))
                if self.selected_remote_filename or self.selected_local_filename:
                    self.progress_info = self._format_file_progress_info(playing=False)
                else:
                    self.progress_info = tr._(" No Remote File Selected") + last_job_elapsed
            else:
                self.playing = True
                if self.played_lines != CNC.vars["playedlines"]:
                    self.played_lines = CNC.vars["playedlines"]
                    self.wpb_play.value = play_percent_from_line(self.played_lines, self.selected_file_line_count)
                    if (
                        self.selected_remote_filename != "" or self.selected_local_filename != ""
                    ) and self.selected_file_line_count > 0:
                        self.gcode_rv.set_selected_line(self.played_lines)
                        self.gcode_viewer.set_distance_by_lineidx(self.played_lines, 0.5)
                        remaining_sec = self.gcode_viewer.get_remaining_time_by_lineidx(self.played_lines, 0.5)
                        if remaining_sec is not None and remaining_sec >= 0:
                            ov_feed = CNC.vars.get("OvFeed", 100) or 100
                            self._remaining_anchor_sec = remaining_sec / (ov_feed / 100.0)
                        elif self.wpb_play.value > 0:
                            self._remaining_anchor_sec = (
                                (100 - self.wpb_play.value) * CNC.vars["playedseconds"] / self.wpb_play.value
                            )
                        elif self.gcode_viewer.total_time > 0:
                            ov_feed = CNC.vars.get("OvFeed", 100) or 100
                            self._remaining_anchor_sec = self.gcode_viewer.total_time / (ov_feed / 100.0)
                        else:
                            self._remaining_anchor_sec = 0.0
                        self._remaining_anchor_time = now
                if (
                    (self.selected_remote_filename != "" or self.selected_local_filename != "")
                    and self.selected_file_line_count > 0
                    and self._progress_smooth_clock is None
                ):
                    self._progress_smooth_clock = Clock.schedule_interval(self._update_progress_smooth, 1.0)
                # playing margin
                if CNC.vars["atc_state"] == 4:
                    self.wpb_margin.value += 14
                    if self.wpb_margin.value >= 84:
                        self.wpb_margin.value = 14
                elif self.wpb_margin.value > 0:
                    self.wpb_margin.value = 84
                # playing zprobe
                if CNC.vars["atc_state"] == 5:
                    self.wpb_zprobe.value += 14
                    if self.wpb_zprobe.value >= 84:
                        self.wpb_zprobe.value = 14
                elif self.wpb_zprobe.value > 0:
                    self.wpb_zprobe.value = 84
                # playing leveling
                if CNC.vars["atc_state"] == 6:
                    self.wpb_leveling.value += 14
                    if self.wpb_leveling.value >= 84:
                        self.wpb_leveling.value = 14
                elif self.wpb_leveling.value > 0:
                    self.wpb_leveling.value = 84

            self._refresh_timelapse_indicator()

        except:
            logger.error(sys.exc_info()[1])

    def _refresh_timelapse_indicator(self):
        """Red recording mark while the firmware reports that it is recording."""
        has_status = bool(CNC.vars.get("tl_status")) and self.state not in (NOT_CONNECTED, "N/A")
        requested = int(CNC.vars.get("tl_requested") or 0)
        recording = int(CNC.vars.get("tl_recording") or 0)
        active = has_status and timelapse_is_recording(recording)
        if self.timelapse_recording != active:
            self.timelapse_recording = active
        if self.timelapse_status != has_status:
            self.timelapse_status = has_status
        if not has_status:
            if self.timelapse_status_text:
                self.timelapse_status_text = ""
            return
        text = format_timelapse_status(
            transfer=int(CNC.vars.get("tl_transfer") or 0),
            requested=requested,
            recording=recording,
            sd_used=int(CNC.vars.get("tl_sd_used") or 0),
            sd_total=int(CNC.vars.get("tl_sd_total") or 0),
            translate=tr._,
        )
        if self.timelapse_status_text != text:
            self.timelapse_status_text = text

    # -----------------------------------------------------------------------
    def updateDiagnose(self, *args):
        token = bind_cnc_vars(getattr(self, "_cnc_vars", None))
        try:
            self._update_diagnose_body()
        finally:
            reset_cnc_vars(token)

    def _update_diagnose_body(self):
        try:
            now = time.time()

            app = App.get_running_app()
            # control spindle
            self.diagnose_popup.sw_spindle.disabled = CNC.vars["lasermode"]
            self.diagnose_popup.sl_spindle.disabled = CNC.vars["lasermode"]
            elapsed = now - self.control_list["spindle_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setSpindleSwitch(
                        self.control_list["spindle_switch"][1], self.diagnose_popup.sl_spindle.slider.value
                    )
                    self.control_list["spindle_switch"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sw_spindle.switch.active != CNC.vars["sw_spindle"]:
                    self.diagnose_popup.sw_spindle.set_flag = True
                    self.diagnose_popup.sw_spindle.switch.active = CNC.vars["sw_spindle"]
            elapsed = now - self.control_list["spindle_slider"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setSpindleSwitch(
                        self.diagnose_popup.sw_spindle.switch.active, self.control_list["spindle_slider"][1]
                    )
                    self.control_list["spindle_slider"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sl_spindle.slider.value != CNC.vars["sl_spindle"]:
                    self.diagnose_popup.sl_spindle.set_flag = True
                    self.diagnose_popup.sl_spindle.slider.value = CNC.vars["sl_spindle"]

            # control spindle fan
            self.diagnose_popup.sl_spindlefan.disabled = CNC.vars["lasermode"]
            elapsed = now - self.control_list["spindlefan_slider"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setSpindlefanPower(self.control_list["spindlefan_slider"][1])
                    self.control_list["spindlefan_slider"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sl_spindlefan.slider.value != CNC.vars["sl_spindlefan"]:
                    self.diagnose_popup.sl_spindlefan.set_flag = True
                    self.diagnose_popup.sl_spindlefan.slider.value = CNC.vars["sl_spindlefan"]

            # control vacuum
            elapsed = now - self.control_list["vacuum_slider"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setVacuumPower(self.control_list["vacuum_slider"][1])
                    self.control_list["vacuum_slider"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sl_vacuum.slider.value != CNC.vars["sl_vacuum"]:
                    self.diagnose_popup.sl_vacuum.set_flag = True
                    self.diagnose_popup.sl_vacuum.slider.value = CNC.vars["sl_vacuum"]

            # control laser mode
            elapsed = now - self.control_list["laser_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    if self.diagnose_popup.sw_laser.switch.active:
                        self.enable_laser_mode_confirm_popup()
                    else:
                        self.controller.setLaserMode(False)
                    self.control_list["laser_switch"][0] = now - 2
            elif elapsed > 3:
                if self.laser_drop_down.switch.active != CNC.vars["lasermode"]:
                    self.laser_drop_down.switch.set_flag = True
                    self.laser_drop_down.switch.active = CNC.vars["lasermode"]

            # control laser slider
            self.diagnose_popup.sl_laser.disabled = not CNC.vars["lasermode"]
            elapsed = now - self.control_list["laser_slider"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setLaserPower(self.control_list["laser_slider"][1])
                    self.control_list["laser_slider"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sl_laser.slider.value != CNC.vars["sl_laser"]:
                    self.diagnose_popup.sl_laser.set_flag = True
                    self.diagnose_popup.sl_laser.slider.value = CNC.vars["sl_laser"]

            # control light
            elapsed = now - self.control_list["light_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setLightSwitch(self.control_list["light_switch"][1])
                    self.control_list["light_switch"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sw_light.switch.active != CNC.vars["sw_light"]:
                    self.diagnose_popup.sw_light.set_flag = True
                    self.diagnose_popup.sw_light.switch.active = CNC.vars["sw_light"]

            # Update the custom light property to trigger UI updates
            property_obj = self.__class__.__dict__["light_state"]
            property_obj.update_from_state(self)

            # control tool sensor power
            elapsed = now - self.control_list["tool_sensor_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setToolSensorSwitch(self.control_list["tool_sensor_switch"][1])
                    self.control_list["tool_sensor_switch"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sw_tool_sensor_pwr.switch.active != CNC.vars["sw_tool_sensor_pwr"]:
                    self.diagnose_popup.sw_tool_sensor_pwr.set_flag = True
                    self.diagnose_popup.sw_tool_sensor_pwr.switch.active = CNC.vars["sw_tool_sensor_pwr"]

            # control air
            elapsed = now - self.control_list["air_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setAirSwitch(self.control_list["air_switch"][1])
                    self.control_list["air_switch"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sw_air.switch.active != CNC.vars["sw_air"]:
                    self.diagnose_popup.sw_air.set_flag = True
                    self.diagnose_popup.sw_air.switch.active = CNC.vars["sw_air"]

            # control pw charge power
            elapsed = now - self.control_list["wp_charge_switch"][0]
            if elapsed < 2:
                if elapsed > 0.5:
                    self.controller.setPWChargeSwitch(self.control_list["wp_charge_switch"][1])
                    self.control_list["wp_charge_switch"][0] = now - 2
            elif elapsed > 3:
                if self.diagnose_popup.sw_wp_charge_pwr.switch.active != CNC.vars["sw_wp_charge_pwr"]:
                    self.diagnose_popup.sw_wp_charge_pwr.set_flag = True
                    self.diagnose_popup.sw_wp_charge_pwr.switch.active = CNC.vars["sw_wp_charge_pwr"]

            # update states
            self.diagnose_popup.st_x_min.state = CNC.vars["st_x_min"]
            self.diagnose_popup.st_x_max.state = CNC.vars["st_x_max"]
            self.diagnose_popup.st_y_min.state = CNC.vars["st_y_min"]
            self.diagnose_popup.st_y_max.state = CNC.vars["st_y_max"]
            self.diagnose_popup.st_z_max.state = CNC.vars["st_z_max"]
            self.diagnose_popup.st_cover.state = CNC.vars["st_cover"]
            self.diagnose_popup.st_probe.state = CNC.vars["st_probe"]
            self.diagnose_popup.st_calibrate.state = CNC.vars["st_calibrate"]
            self.diagnose_popup.st_atc_home.state = CNC.vars["st_atc_home"]
            self.diagnose_popup.st_tool_sensor.state = CNC.vars["st_tool_sensor"]
            self.diagnose_popup.st_e_stop.state = CNC.vars["st_e_stop"]

        except:
            logger.error(sys.exc_info()[1])

    def update_control(self, name, value):
        if name in self.control_list:
            self.control_list[name][0] = time.time()
            self.control_list[name][1] = value
        if name == "laser_mode" and not value:
            if self.laser_drop_down.opened:
                self.laser_drop_down.dismiss()
                self.laser_drop_down.opened = False
            # Keep the Tool dropdown switch off when laser mode is disabled from the Laser dropdown.
            self._set_switch_off_silently(self.tool_drop_down.ids.switch)

    def moveLineIndex(self, up=True):
        if up:
            self.test_line = self.test_line - 1
        else:
            self.test_line = self.test_line + 1
        if self.test_line == 0:
            self.test_line = 1
        self.gcode_rv.set_selected_line(self.test_line - 1)

    def execCallback(self, line):
        logger.info(f"MDI Sent: {line}")
        entries = [
            {
                "text": cmd,
                "color": list(get_theme().text_secondary),
                "entry_type": "command",
            }
            for cmd in line.strip().split("\n")
        ]
        self._append_to_mdi(entries, scroll_to_bottom=True)

    def _format_mdi_entry(self, entry):
        """Syntax-highlight sent MDI commands; keep machine output in status colors."""
        text = str(entry.get("text") or "")
        original_color = tuple(entry.get("original_color") or entry.get("color") or get_theme().text)
        plain = text.strip()
        color = original_color
        mdi_command_color = tuple(get_theme().text_secondary[:3])
        entry_type = entry.get("entry_type")
        if entry_type is not None:
            should_highlight = entry_type == "command"
        elif "highlight" in entry:
            should_highlight = bool(entry.get("highlight"))
        else:
            # Compatibility with MDI history entries saved before entry_type existed.
            should_highlight = tuple(original_color[:3]) == mdi_command_color
        entry_type = "command" if should_highlight else "output"
        hl_enabled = getattr(self, "gcode_highlight_enabled", False)
        hl_colors = gcode_syntax_colors(get_theme()) if hl_enabled else None
        if hl_enabled and should_highlight and plain:
            highlighted = highlight_mdi_line(plain, hl_colors)
            if "[color=" in highlighted:
                color = list(get_theme().text)
        else:
            highlighted = escape_gcode_markup(plain)
        formatted = dict(entry)
        formatted["text"] = text
        formatted["highlighted_text"] = highlighted
        formatted["color"] = color
        formatted["original_color"] = original_color
        formatted["entry_type"] = entry_type
        formatted["highlight"] = should_highlight
        return formatted

    def _recolor_mdi_history(self):
        """Status lines keep the color they were logged with. Repaint them after a palette switch."""
        theme = get_theme()
        rv = getattr(self, "manual_rv", None)
        if rv is not None and rv.data:
            scroll = rv.scroll_y
            rows = [self._format_mdi_entry(remap_mdi_entry(entry, theme)) for entry in rv.data]
            stamp_code_list_row_heights(rv, rows, gcode=False)
            rv.data = rows
            rv.scroll_y = scroll
        if self.mdi_data:
            self.mdi_data = [remap_mdi_entry(entry, theme) for entry in self.mdi_data]

    @mainthread
    def _append_to_mdi(self, entries, log_to_mdi_data=False, scroll_to_bottom=False):
        rows = [self._format_mdi_entry(entry) for entry in entries]
        stamp_code_list_row_heights(self.manual_rv, rows, gcode=False)
        self.manual_rv.data.extend(rows)
        if log_to_mdi_data:
            self.mdi_data.extend(entries)
        if scroll_to_bottom:
            Clock.schedule_once(lambda dt: setattr(self.manual_rv, "scroll_y", 0), 0)

    # -----------------------------------------------------------------------
    def openUSB(self, device):
        # Serial open + DTR reset sleeps (~1s) + protocol probe must not run on the UI thread.
        if demo_is_active():
            return
        if getattr(self, "_usb_connect_in_progress", False):
            return
        if self._defer_to_new_session(lambda session: session.openUSB(device)):
            return
        self._usb_connect_in_progress = True
        self.heartbeat_time = time.time()
        self.status_drop_down.select("")
        # Scan USB once: the identity store and the progress label both need the
        # matching entry, and the scan is the slow part of connecting.
        entries = Utils.list_identifiable_usb_devices()
        # Keep VID:PID + serial in sync even when reconnecting by resolved path.
        self._store_usb_device_id_for_path(device, entries)
        label = device
        for entry in entries:
            if Utils.same_usb_device_path(entry["device_path"], device):
                label = entry["label"]
                break
        Clock.schedule_once(
            partial(self.progressStart, tr._("Connecting via USB...\n%s") % label, None),
            0,
        )
        threading.Thread(target=self._open_usb_worker, args=(device,), daemon=True).start()

    def _open_usb_worker(self, device):
        success = False
        error_message = None
        try:
            success = bool(self.controller.open(CONN_USB, device))
            self.controller.connection_type = CONN_USB
        except Exception as exc:
            logger.exception("USB connection failed for %s", device)
            error_message = str(exc)
            success = False
        Clock.schedule_once(lambda dt, ok=success, err=error_message: self._finish_usb_open(ok, err), 0)

    def _finish_usb_open(self, success, error_message=None):
        self._usb_connect_in_progress = False
        if self.progress_popup._is_open:
            self.progress_popup.dismiss()
        if success:
            self.heartbeat_time = time.time()
            self._remember_connection_method("usb")
            # Fallback: attempt baud upgrade after 10s if version is > 2.1.0c and conditions met
            Clock.schedule_once(self.attempt_usb_baud_upgrade_if_eligible, 10)
        else:
            logger.error("USB connection attempt finished without an active link")
            if error_message:
                self.show_message_popup(error_message, False)
        self.updateStatus()

    def attempt_usb_baud_upgrade_if_eligible(self, dt):
        """If on USB, firmware >= 2.1.0, and use_higher_baud is on, request higher baud."""
        app = App.get_running_app()
        if self.controller.connection_type != CONN_USB or self.controller.stream != self.controller.usb_stream:
            return
        if self.controller._baud_upgrade_attempted:
            return
        # Never interrupt framed file transfer / config download with a baud switch.
        if self.downloading or self.downloading_config or self.uploading:
            Clock.schedule_once(self.attempt_usb_baud_upgrade_if_eligible, 1.0)
            return
        if self.controller.paused or self.controller.sendNUM != 0 or self.controller.loadNUM != 0:
            Clock.schedule_once(self.attempt_usb_baud_upgrade_if_eligible, 1.0)
            return
        if (
            not self.is_community_firmware
            or not self.fw_version
            or self.fw_version_digitized < Utils.digitize_v("2.1.0")
        ):
            return
        use_higher_val = Config.get("carvera", "use_higher_baud", fallback="0")
        use_higher = str(use_higher_val).lower() in ("1", "true", "yes", "on")
        baud_str = Config.get("carvera", "usb_baud_rate", fallback="115200")
        if use_higher and baud_str and int(baud_str) != 115200:
            baud = int(baud_str)
            self.controller._baud_upgrade_attempted = True
            threading.Thread(
                target=self.controller.request_baud_upgrade,
                args=(baud,),
                daemon=True,
            ).start()

    # -----------------------------------------------------------------------
    def openWIFI(self, address):
        if demo_is_active():
            return
        if getattr(self, "_wifi_connect_in_progress", False):
            return
        if self._defer_to_new_session(lambda session: session.openWIFI(address)):
            return
        # Socket connect and protocol detection must not run on the UI thread.
        self._wifi_connect_in_progress = True
        self.heartbeat_time = time.time()
        self.status_drop_down.select("")
        self.controller.connection_type = CONN_WIFI
        self.controller.connection_address = address
        host = getattr(self, "connection_host", None)
        if host is not None:
            host.refresh_tab(self)
        if getattr(self, "status_data_view", None) is not None:
            self.status_data_view.main_text = tr._("Connecting")
        threading.Thread(target=self._open_wifi_worker, args=(address,), daemon=True).start()

    def _open_wifi_worker(self, address):
        success = False
        error_message = None
        try:
            success = bool(self.controller.open(CONN_WIFI, address))
            self.controller.connection_type = CONN_WIFI
        except Exception as exc:
            logger.exception("Network connection failed for %s", address)
            error_message = str(exc)
            success = False
        Clock.schedule_once(lambda dt, ok=success, err=error_message: self._finish_wifi_open(ok, err, address), 0)

    def _finish_wifi_open(self, success, error_message, address):
        self._wifi_connect_in_progress = False
        if self.progress_popup._is_open:
            self.progress_popup.dismiss()
        if success:
            self.heartbeat_time = time.time()
            self.store_machine_address(address)
            self._remember_connection_method("wifi")
        else:
            logger.error("Network connection attempt finished without an active link")
            self.controller.connection_address = address
            if error_message:
                self.show_message_popup(error_message, False)
            self._clear_connecting_overlay()
        self.updateStatus()
        self.status_drop_down.select("")

    def _clear_connecting_overlay(self):
        """Restore the status readout after a connect attempt that brought no link up.

        The "Connecting" text is a temporary overlay outside the state machine. A
        failed attempt leaves CNC.vars["state"] at NOT_CONNECTED, so the state
        change guard in _update_status_body never rewrites the readout and the
        overlay would otherwise linger on the tab forever.
        """
        with use_session_vars(getattr(self, "_cnc_vars", None)):
            if getattr(self, "status_data_view", None) is not None:
                state = CNC.vars["state"]
                self.status_data_view.main_text = state
                CNC.vars["color"] = machine_state_color(state)
                self.status_data_view.color = CNC.vars["color"]

    # -----------------------------------------------------------------------
    def connWIFI(self, ssid):
        if ssid == "":
            self.controller.disconnectWiFiCommand()
        else:
            # open wifi conection popup window
            self.input_popup.cache_var1 = ssid
            self.open_wifi_password_input_popup()

    # -----------------------------------------------------------------------
    def close(self):
        try:
            self.controller.close_manual()
        except:
            logger.error(sys.exc_info()[1])
        self.updateStatus()

    # -----------------------------------------------------------------------
    def _clear_machine_settings_panels(self):
        """Remove Machine-* settings tabs from a previous model so they can be rebuilt."""
        settings = self.config_popup.settings_panel
        interface = getattr(settings, "interface", None)
        content = getattr(interface, "content", None) if interface is not None else None
        if content is None:
            self.machine_settings_model = None
            return

        menu = getattr(interface, "menu", None)
        machine_uids = [uid for uid, panel in list(content.panels.items()) if panel.config is self.config]
        if not machine_uids:
            self.machine_settings_model = None
            return

        remaining = next(
            (uid for uid, panel in content.panels.items() if panel.config is not self.config),
            None,
        )
        if getattr(content, "current_uid", None) in machine_uids:
            if remaining is not None:
                content.current_uid = remaining
                if menu is not None:
                    menu.selected_uid = remaining
            else:
                if content.current_panel is not None:
                    try:
                        content.remove_widget(content.current_panel)
                    except Exception:
                        pass
                content.current_panel = None
                content.current_uid = 0

        for uid in machine_uids:
            content.panels.pop(uid, None)
            buttons_layout = getattr(menu, "buttons_layout", None) if menu is not None else None
            if buttons_layout is not None:
                for child in list(buttons_layout.children):
                    if getattr(child, "uid", None) == uid:
                        buttons_layout.remove_widget(child)

        for section in list(self.config.sections()):
            self.config.remove_section(section)
        self.machine_settings_model = None
        self.setting_type_list.clear()

    # -----------------------------------------------------------------------
    def load_machine_config(self):
        panels = self.config_popup.settings_panel.interface.content.panels

        # Filter panels that are bound to the machine config
        machine_panels = [panel for panel in panels.values() if panel.config is self.config]
        model_name = session_machine_model(self)
        same_model = bool(machine_panels) and self.machine_settings_model == model_name

        if same_model:
            # already have panels, update data
            for panel in machine_panels:
                children = panel.children
                for child in children:
                    if isinstance(child, SettingItem):
                        if child.key in self.setting_list:
                            new_value = self.setting_list[child.key]
                            if child.key in self.setting_type_list:
                                if self.setting_type_list[child.key] == "bool":
                                    new_value = "1" if new_value == "true" else "0"
                                elif self.setting_type_list[child.key] == "numeric":
                                    new_value = new_value + ".0" if new_value.isdigit() else new_value
                            if new_value != child.value:
                                child.value = new_value
                        elif child.key in self.setting_default_list:
                            new_value = self.setting_default_list[child.key]
                            self.setting_change_list[child.key] = new_value
                            if new_value != child.value:
                                child.value = new_value
                            # This warning message doesn't make sense since settings values not in config.txt will just use the firmware default value.
                            #
                            # Until functionality is added to the firmware to output the complete settings values we should not display such messages
                            #
                            # self.controller.log.put(
                            #     (Controller.MSG_NORMAL, 'Can not load config, Key: {}'.format(child.key)))

                        # restore/default are used for default config management
                        # carvera/graphics options are managed via Controller settings (not here)
                        # backup is a one-shot operation and not a setting to be stored
                        elif child.section.lower() not in [
                            "restore",
                            "default",
                            "backup",
                            "carvera",
                            "graphics",
                            "kivy",
                        ]:
                            self.controller.log.put(
                                (Controller.MSG_ERROR, tr._("Load config error, Key:") + f" {child.key}")
                            )
                            logger.warning("Load config error, Key:" + f" {child.key}")
                            # self.controller.close()
                            self.updateStatus()
                            return False
        else:
            if machine_panels:
                self._clear_machine_settings_panels()

            data = self.load_machine_config_data()
            if data is None:
                return True

            basic_config = []
            advanced_config = []
            restore_config = []
            backup_config = []
            self.setting_type_list.clear()
            for setting in data:
                if "key" in setting and "default" in setting:
                    self.setting_default_list[setting["key"]] = setting["default"]
                if "type" in setting:
                    has_setting = False
                    if setting["type"] != "title":
                        if "key" in setting and "section" in setting and setting["key"] in self.setting_list:
                            has_setting = True
                            self.config.setdefaults(
                                setting["section"],
                                {setting["key"]: Utils.from_config(setting["type"], self.setting_list[setting["key"]])},
                            )
                            self.setting_type_list[setting["key"]] = setting["type"]
                        elif "default" in setting:
                            has_setting = True
                            self.config.setdefaults(
                                setting["section"],
                                {setting["key"]: Utils.from_config(setting["type"], setting["default"])},
                            )
                            self.setting_type_list[setting["key"]] = setting["type"]
                            self.setting_change_list[setting["key"]] = setting["default"]
                            # This warning message doesn't make sense since settings values not in config.txt will just use the firmware default value.
                            #
                            # Until functionality is added to the firmware to output the complete settings values we should not display such messages
                            #
                            # self.controller.log.put(
                            #     (Controller.MSG_NORMAL, 'Can not load config, Key: {}'.format(setting['key'])))
                        elif setting["key"].lower() not in ["restore", "default", "backup"]:
                            self.controller.log.put(
                                (Controller.MSG_ERROR, "Load config error, Key: {}".format(setting["key"]))
                            )
                            self.updateStatus()
                            logger.warning("Load config error, Key: {}".format(setting["key"]))
                            # self.controller.close()
                            return False
                    else:
                        has_setting = True
                    # construct json objects
                    if has_setting:
                        panel_setting = setting.copy()
                        if "section" in setting and setting["section"] == "Basic":
                            basic_config.append(panel_setting)
                        elif "section" in setting and setting["section"] == "Advanced":
                            advanced_config.append(panel_setting)
                    elif "section" in setting and setting["section"] == "Restore":
                        self.config.setdefaults(
                            setting["section"], {setting["key"]: Utils.from_config(setting["type"], "")}
                        )
                        restore_config.append(setting.copy())
                    elif "section" in setting and setting["section"] == "Backup":
                        self.config.setdefaults(
                            setting["section"], {setting["key"]: Utils.from_config(setting["type"], "")}
                        )
                        backup_config.append(setting.copy())
            # clear title section
            for basic in basic_config:
                if basic["type"] == "title" and "section" in basic:
                    basic.pop("section")
                elif "default" in basic:
                    basic.pop("default")
            for advanced in advanced_config:
                if advanced["type"] == "title" and "section" in advanced:
                    advanced.pop("section")
                elif "default" in advanced:
                    advanced.pop("default")
            self.config_popup.settings_panel.add_json_panel(
                "Machine - Basic", self.config, data=json.dumps(basic_config)
            )
            self.config_popup.settings_panel.add_json_panel(
                "Machine - Advanced", self.config, data=json.dumps(advanced_config)
            )
            self.config_popup.settings_panel.add_json_panel(
                "Machine - Restore", self.config, data=json.dumps(restore_config)
            )
            if backup_config and kivy_platform not in ["android", "ios"]:
                self.config_popup.settings_panel.add_json_panel(
                    "Machine - Backup", self.config, data=json.dumps(backup_config)
                )
            self.machine_settings_model = session_machine_model(self)
        return True

    # -----------------------------------------------------------------------
    def can_toggle_jog_mode(self):
        return bool(self.is_community_firmware and self.fw_version_digitized >= Utils.digitize_v("2.0.0"))

    def toggle_jog_mode(self):
        if not self.can_toggle_jog_mode():
            return False
        if self.controller.jog_mode == Controller.JOG_MODE_STEP:
            self.update_ui_for_jog_mode_cont()
        elif self.controller.jog_mode == Controller.JOG_MODE_CONTINUOUS:
            self.update_ui_for_jog_mode_step()
        return True

    def update_ui_for_jog_mode_step(self):
        self.controller.setJogMode(Controller.JOG_MODE_STEP)
        self.ids.jog_mode_btn.text = tr._("Jog Mode:Step")
        self.jog_mode_text = tr._("Jog Mode:Step")
        self._set_jog_step_inputs_disabled(False)
        self.update_pendant_jog_text()

    def update_ui_for_jog_mode_cont(self):
        self.controller.setJogMode(Controller.JOG_MODE_CONTINUOUS)
        self.ids.jog_mode_btn.text = tr._("Jog Mode:Continuous")
        self.jog_mode_text = tr._("Jog Mode:Continuous")
        self._set_jog_step_inputs_disabled(True)
        self.update_pendant_jog_text()

    def _set_jog_step_inputs_disabled(self, disabled: bool) -> None:
        # Main window and probing popup
        for ids_map in (self.ids, self.probing_popup.ids):
            for name in ("step_xy", "step_a", "step_z"):
                if name in ids_map:
                    ids_map[name].disabled = disabled
        # CMM workbench popup
        cmm = getattr(self, "cmm_workbench_popup", None)
        jog = getattr(cmm, "_jog_popup", None) if cmm is not None else None
        if jog is not None and hasattr(jog, "set_step_widgets_disabled"):
            jog.set_step_widgets_disabled(disabled)

    def _popup_prevents_jogging(self):
        for popup in self._open_popups():
            if hasattr(popup, "allows_external_jog") and popup.allows_external_jog():
                continue
            return True
        return False

    def _bind_jog_control_deps(self):
        self.bind(
            state=self.update_jog_controls_enabled,
            playing=self.update_jog_controls_enabled,
            spindle_or_laser_is_on=self.update_jog_controls_enabled,
        )
        self.update_jog_controls_enabled()

    def update_jog_controls_enabled(self, *args):
        jogging_allowed = self._machine_allows_jogging()
        self.jog_controls_enabled = jogging_allowed
        if not jogging_allowed:
            shortcut_manager = getattr(self, "shortcut_manager", None)
            if shortcut_manager is not None:
                shortcut_manager.release_all_jogs()

    def _machine_allows_jogging(self):
        return (
            (not self.playing or self.state == "Pause")
            and (
                self.state in ["Idle", "Pause"]
                or (self.state == "Run" and self.allow_jogging_while_machine_running == "1")
            )
            and (not self.spindle_or_laser_is_on or self.allow_jogging_while_spindle_on == "1")
        )

    def is_jogging_enabled(self):
        # Keyboard/pendant jogging is normally blocked whenever a modal popup is open,
        # except for probing and the probe-scan jog overlay (see allows_external_jog).
        return self._machine_allows_jogging() and not self._popup_prevents_jogging()

    def is_pendant_jogging_enabled(self):
        # If the user disabled pendant, respect it.
        if not self.pendant_jog_control:
            return False
        # ...otherwise behave as any other jogging except when probing screen is
        # open. We want to use the pendant as a convenient way to get to the
        # initial probing location
        return self.is_jogging_enabled()

    def restore_keyboard_jog_control(self):
        prev = getattr(self, "_pre_modal_keyboard_jog", None)
        if prev is None:
            return
        if self.keyboard_jog_control != prev:
            self.toggle_keyboard_jog_control()
        self._pre_modal_keyboard_jog = None

    def toggle_keyboard_jog_control(self, disable=False):
        if not disable and not self.jog_controls_enabled:
            return False
        self.keyboard_jog_control = not self.keyboard_jog_control  # toggle the boolean
        if disable:
            self.keyboard_jog_control = False

        if self.keyboard_jog_control:
            self.jog_keyboard_enable = "down"
        else:
            shortcut_manager = getattr(self, "shortcut_manager", None)
            if shortcut_manager is not None:
                shortcut_manager.release_all_jogs()
            self.jog_keyboard_enable = "normal"
        return True

    def toggle_pendant_jog_control(self):
        self.pendant_jog_control = not self.pendant_jog_control

        if self.pendant_jog_control:
            self.jog_pendant_enable = "down"
        else:
            self.jog_pendant_enable = "normal"
        # self.ids.pendant_jogging_en_btn.state = self.jog_pendant_enable

    def _pendant_targets(self):
        """Controller, overrides, and UI callbacks the open pendant should use for this tab."""

        def get_feed():
            return self.feed_drop_down.scale_slider.value

        def set_feed(val):
            self.feed_drop_down.scale_slider.value = val

        def get_spindle():
            return self.spindle_drop_down.scale_slider.value

        def set_spindle(val):
            self.spindle_drop_down.scale_slider.value = val

        return {
            "controller": self.controller,
            "cnc_vars": self._cnc_vars,
            "feed_override": OverrideController(get_feed, set_feed, min_limit=10, max_limit=300, step=10),
            "spindle_override": OverrideController(get_spindle, set_spindle, min_limit=10, max_limit=300, step=10),
            "is_jogging_enabled": self.is_pendant_jogging_enabled,
            "handle_run_pause_resume": self.handle_pendat_run_pause_resume,
            "handle_probe_z": self.handle_pendant_probe_z,
            "open_probing_popup": self.handle_pendant_open_probing_popup,
            "report_connection": self.handle_pendant_connected,
            "report_disconnection": self.handle_pendant_disconnected,
            "update_ui_on_button_press": self.handle_pendant_button_press,
        }

    def _apply_pendant_jog_mode(self):
        if self.controller.jog_mode == Controller.JOG_MODE_CONTINUOUS:
            self.update_ui_for_jog_mode_cont()
        else:
            self.update_ui_for_jog_mode_step()

    def setup_pendant(self):
        self.handle_pendant_disconnected()
        if self.controller.continuous_jog_active and self.controller.stream is not None:
            self.controller.executeRealtime(0x19)
        self.controller._clear_continuous_jog_state()

        type_name = Config.get("carvera", "pendant_type")
        pendant_type = SUPPORTED_PENDANTS.get(type_name, SUPPORTED_PENDANTS["None"])
        targets = self._pendant_targets()
        self.pendant = pendant_type(
            targets["controller"],
            self.cnc,
            targets["feed_override"],
            targets["spindle_override"],
            targets["is_jogging_enabled"],
            targets["handle_run_pause_resume"],
            targets["handle_probe_z"],
            targets["open_probing_popup"],
            targets["report_connection"],
            targets["report_disconnection"],
            targets["update_ui_on_button_press"],
        )
        self._apply_pendant_jog_mode()

    def bind_pendant(self, pendant):
        """Use an already-open pendant for this tab instead of opening the device again."""
        self.refresh_pendant_settings()
        if self.controller.continuous_jog_active and self.controller.stream is not None:
            self.controller.executeRealtime(0x19)
        self.controller._clear_continuous_jog_state()
        self.pendant = pendant
        pendant.retarget(**self._pendant_targets())
        self._apply_pendant_jog_mode()

    def refresh_pendant_settings(self):
        self.pendant_jogging_default = Config.getboolean("carvera", "pendant_jogging_default", fallback=True)
        self.pendant_probe_z_alt_cmd = Config.getboolean("carvera", "pendant_probe_z_alt_cmd", fallback=False)

    def handle_pendant_connected(self):
        self.ids.pendant_jogging_en_btn.disabled = False
        self.jog_pendant_text = tr._("Pendant Jogging")
        self.update_pendant_jog_text()
        self.jog_pendant_enable = "down" if self.pendant_jogging_default else "normal"
        self.pendant_jog_control = self.pendant_jogging_default

    def handle_pendant_disconnected(self):
        self.jog_pendant_text = tr._("No Pendant")
        self.jog_pendant_enable = "normal"
        self.pendant_jog_control = False

        self.ids.pendant_jogging_en_btn.disabled = True

    def handle_pendat_run_pause_resume(self):
        app = App.get_running_app()
        if self.state == "Pause":
            self.controller.resumeCommand()
        elif self.state == "Alarm":
            self.unlockMachine()
        else:
            self.controller.suspendCommand()

    def handle_pendant_open_probing_popup(self):
        self.open_probing_popup()
        # self.probing_popup.open()

    def handle_pendant_probe_z(self):
        if self.pendant_probe_z_alt_cmd:
            if self.controller.is_community_firmware:
                self.controller.executeCommand("M466 Z-200 S2")
            else:
                self.controller.executeCommand("G38.2 Z-200")
        else:
            # self.probing_popup.open()
            self.open_probing_popup()

    def update_pendant_jog_text(self):
        app = App.get_running_app()
        if not self.ids.pendant_jogging_en_btn.disabled:
            if hasattr(self, "pendant") and hasattr(self.pendant, "current_step_size"):
                if self.controller.jog_mode == self.controller.JOG_MODE_CONTINUOUS:
                    percent = int(self.pendant.STEP_SIZE_SPEED_FRACTION[self.pendant.current_step_size] * 100)
                    self.jog_pendant_text = tr._("Pendant Jogging") + f" ({percent}%)"
                else:
                    self.jog_pendant_text = tr._("Pendant Jogging") + f" ({self.pendant.current_step_size:g}mm)"
            else:
                self.jog_pendant_text = tr._("Pendant Jogging")

    def handle_pendant_button_press(self, button_action: str):
        """
        Handle UI updates when pendant buttons are pressed.
        This method can be customized to update specific UI elements
        based on the button action.
        """
        app = App.get_running_app()

        # Update jog mode button text if jog mode changed
        if button_action in ["mode_continuous", "mode_step"]:
            if button_action == "mode_continuous":
                self.update_ui_for_jog_mode_cont()
            elif button_action == "mode_step":
                self.update_ui_for_jog_mode_step()
        elif button_action == "step_size_changed":
            self.update_pendant_jog_text()

    def _open_popups(self):
        return [
            child for child in Window.children if isinstance(child, ModalView) and getattr(child, "_is_open", False)
        ]

    def _is_popup_open(self):
        """Return whether any application modal is currently open."""
        return bool(self._open_popups())

    def bind_light_toggle_to_property(self):
        """Bind the light toggle button state to the LightProperty"""
        self.bind(light_state=self._on_light_state_changed)

        # Trigger an initial update by accessing the property object directly
        property_obj = self.__class__.__dict__["light_state"]
        property_obj.update_from_state(self)

    def _on_light_state_changed(self, instance, value):
        """Handle changes in the LightProperty and update the light toggle button"""
        new_state = "down" if value else "normal"
        self.ids.light_toggle.state = new_state

    def refresh_light_state(self):
        """Manually refresh the light state from CNC.vars"""
        if hasattr(self, "light_state"):
            property_obj = self.__class__.__dict__["light_state"]
            property_obj.update_from_state(self)
            logger.debug("Light state manually refreshed from CNC.vars")

    def perform_keyboard_jog(self, action_id):
        commands = {
            "jog_x_positive": f"X{self.step_xy.text}",
            "jog_x_negative": f"X-{self.step_xy.text}",
            "jog_y_positive": f"Y{self.step_xy.text}",
            "jog_y_negative": f"Y-{self.step_xy.text}",
            "jog_z_positive": f"Z{self.step_z.text}",
            "jog_z_negative": f"Z-{self.step_z.text}",
            "jog_a_positive": f"A{self.step_a.text}",
            "jog_a_negative": f"A-{self.step_a.text}",
        }
        command = commands.get(action_id)
        if command is not None:
            self.controller.jog(command)

    def adjust_jog_setting(self, action_id):
        """Move the jog speed or a step size to the next larger or smaller choice."""
        setting, direction = action_id.rsplit("_", 1)
        # The choices are listed from the largest to the smallest.
        offset = -1 if direction == "increase" else 1
        if setting == "jog_speed":
            self.jog_speed_drop_down.step(offset)
            return
        if self.controller.jog_mode == Controller.JOG_MODE_CONTINUOUS:
            # Step sizes are unused, and their spinners disabled, in this mode.
            return
        spinner = getattr(self, setting)
        value = item_at_offset(spinner.values, spinner.values.index(spinner.text), offset)
        if value is not None:
            spinner.text = value

    def _theme_editor(self):
        """The theme editor, once the settings popup has built that page."""
        popup = getattr(self, "config_popup", None)
        if popup is None:
            return None
        for widget in popup._all_setting_items():
            if hasattr(widget, "consume_force_reload"):
                return widget
        return None

    def apply_setting_changes(self):
        if self.setting_change_list:
            self.apply_machine_setting_changes()
        if self.controller_setting_change_list:
            self.apply_controller_setting_changes()

    def apply_machine_setting_changes(self):
        self._confirmed_config_snapshot = None
        for key in self.setting_change_list:
            self.controller.setConfigValue(key, self.setting_change_list[key])
            time.sleep(0.1)
        self.setting_change_list.clear()
        self.config_popup.btn_apply.disabled = True
        self.message_popup.lb_content.text = tr._("Settings applied, need machine reset to take effect !")
        self.message_popup.open()

    def apply_controller_setting_changes(self):
        if self.controller_setting_change_list.get("ui_density_override") or self.controller_setting_change_list.get(
            "ui_density"
        ):
            self.message_popup.lb_content.text = tr._("UI Density changed, restart application to apply.")
            self.message_popup.open()

        if "mdi_auto_correct_case" in self.controller_setting_change_list:
            self.mdi_auto_correct_case = self.controller_setting_change_list["mdi_auto_correct_case"] == "1"

        if "allow_mdi_while_machine_running" in self.controller_setting_change_list:
            self.allow_mdi_while_machine_running = self.controller_setting_change_list[
                "allow_mdi_while_machine_running"
            ]

        if "allow_jogging_while_machine_running" in self.controller_setting_change_list:
            self.allow_jogging_while_machine_running = self.controller_setting_change_list[
                "allow_jogging_while_machine_running"
            ]

        if "allow_jogging_while_spindle_on" in self.controller_setting_change_list:
            self.allow_jogging_while_spindle_on = self.controller_setting_change_list["allow_jogging_while_spindle_on"]

        if (
            "allow_jogging_while_machine_running" in self.controller_setting_change_list
            or "allow_jogging_while_spindle_on" in self.controller_setting_change_list
        ):
            self.update_jog_controls_enabled()

        if "keyboard_shortcuts" in self.controller_setting_change_list:
            self.shortcut_manager.reload_from_config()

        if "invert_y_axis_jogging" in self.controller_setting_change_list:
            App.get_running_app().invert_y_axis_jogging = (
                self.controller_setting_change_list.get("invert_y_axis_jogging") == "1"
            )

        if self.controller_setting_change_list.get("show_tooltips"):
            App.get_running_app().show_tooltips = self.controller_setting_change_list.get("show_tooltips") != "0"

        if self.controller_setting_change_list.get("tooltip_delay"):
            delay_value = float(self.controller_setting_change_list.get("tooltip_delay"))
            App.get_running_app().tooltip_delay = delay_value if delay_value > 0 else 0.5

        if self.controller_setting_change_list.get("theme"):
            theme_name = self.controller_setting_change_list["theme"]
            editor = self._theme_editor()
            force = editor.consume_force_reload() if editor is not None else False
            App.get_running_app().set_theme(theme_name, force=force)
            self.refresh_gcode_color_legend()

        pendant_changed = any(
            k == "pendant_type" or k.startswith("gamepad_") for k in self.controller_setting_change_list
        )

        if any(
            k in self.controller_setting_change_list for k in ("pendant_jogging_default", "pendant_probe_z_alt_cmd")
        ):
            self.refresh_pendant_settings()

        if pendant_changed:
            self.pendant.close()
            self.setup_pendant()

        self._update_macro_button_text()

        self.config_popup.btn_apply.disabled = True

        # Configure logging level from config
        if "log_level" in self.controller_setting_change_list:
            log_level = Config.get("kivy", "log_level").upper()
            if log_level in ["DEBUG", "INFO", "WARNING", "ERROR"]:
                logging.getLogger().setLevel(getattr(logging, log_level))
                logger.info(f"Log level set to {log_level}")

        if "log_sent_receive" in self.controller_setting_change_list:
            self.controller.log_sent_receive = self.controller_setting_change_list.get("log_sent_receive")

        if "high_precision_remaining_time_estimate" in self.controller_setting_change_list:
            raw_enabled = self.controller_setting_change_list.get("high_precision_remaining_time_estimate")
            if isinstance(raw_enabled, str):
                enabled = raw_enabled not in ("0", "false", "False", "")
            else:
                enabled = bool(raw_enabled)
            self.gcode_viewer.high_precision_time_estimate = enabled
            if enabled:
                if self.gcode_viewer.raw_linenumbers and self.gcode_viewer.raw_feed_rates:
                    self.gcode_viewer._compute_line_times_async()
                else:
                    self.refresh_gcode_color_legend()
            else:
                self.gcode_viewer.line_times = []
                self.gcode_viewer.total_time = 0.0
                self.gcode_viewer._invalidate_legend_durations()
                self.gcode_viewer._begin_line_times_job(show_progress=False)
                self.refresh_gcode_color_legend()
                self._refresh_idle_progress_info()

        if CODE_LIST_LINE_MODE_KEY in self.controller_setting_change_list:
            mode = normalize_code_list_line_mode(self.controller_setting_change_list[CODE_LIST_LINE_MODE_KEY])
            app = App.get_running_app()
            sessions = [self]
            if app is not None:
                getter = getattr(app, "_controller_sessions", None)
                if getter is not None:
                    found = getter()
                    if found:
                        sessions = found
            for session in sessions:
                session.code_list_line_mode = mode
                refresh = getattr(session, "_refresh_code_list_line_mode", None)
                if refresh is not None:
                    refresh()

        if "gcode_highlight_enabled" in self.controller_setting_change_list:
            self.gcode_highlight_enabled = self.controller_setting_change_list["gcode_highlight_enabled"] not in (
                "0",
                "false",
                "False",
            )
            self._refresh_syntax_highlighting()

        if "show_playbar_tool_change_markers" in self.controller_setting_change_list:
            raw_enabled = self.controller_setting_change_list["show_playbar_tool_change_markers"]
            self.show_playbar_tool_change_markers = raw_enabled not in ("0", "false", "False")
            self._apply_tool_change_markers()

        self._apply_file_browser_setting_changes()
        if CONFIG_HISTORY_LIMIT_KEY in self.controller_setting_change_list:
            self._apply_config_history_setting_change()

        self.controller_setting_change_list.clear()

    def _apply_config_history_setting_change(self):
        raw_limit = self.controller_setting_change_list[CONFIG_HISTORY_LIMIT_KEY]
        original = self.config_popup.get_original("carvera", CONFIG_HISTORY_LIMIT_KEY)
        limit = normalize_history_limit(raw_limit, fallback=normalize_history_limit(original))
        if str(raw_limit) != str(limit):
            config_write_one("carvera", CONFIG_HISTORY_LIMIT_KEY, str(limit))
            for widget in self.config_popup._all_setting_items():
                if widget.section == "carvera" and widget.key == CONFIG_HISTORY_LIMIT_KEY:
                    widget.value = str(limit)
                    break
        try:
            App.get_running_app().config_history.set_limit(limit)
        except OSError:
            logger.exception("Could not prune machine config history")
            self.show_message_popup(tr._("Could not remove some older machine configs from history."), False)

    def _apply_file_browser_setting_changes(self):
        changes = self.controller_setting_change_list
        size_changed = "file_browser_thumbnail_cache_size" in changes
        thumbs_changed = "file_browser_thumbnails" in changes
        if not size_changed and not thumbs_changed:
            return
        if size_changed:
            raw_size = changes["file_browser_thumbnail_cache_size"]
            clamped = clamp_thumbnail_cache_size(raw_size)
            if str(raw_size) != str(clamped):
                clamped_text = str(clamped)
                config_write_one("carvera", "file_browser_thumbnail_cache_size", clamped_text)
                settings = getattr(self, "config_popup", None)
                if settings is not None:
                    for widget in settings._all_setting_items():
                        if widget.section == "carvera" and widget.key == "file_browser_thumbnail_cache_size":
                            widget.value = clamped_text
                            break
            cache = self._gcode_thumbnail_cache()
            if cache is not None:
                cache.set_max_images(clamped)
        popup = getattr(self, "file_popup", None)
        if popup is None:
            return
        enabled = thumbnails_enabled()
        if thumbs_changed and enabled:
            self.flush_pending_machine_thumbnail()
        popup.apply_thumbnail_preferences(
            previews_toggled_on=thumbs_changed and enabled,
            previews_enabled=enabled,
        )

    # -----------------------------------------------------------------------
    def open_setting_restore_confirm_popup(self):
        self.confirm_popup.lb_title.text = tr._("Restore Settings")
        self.confirm_popup.lb_content.text = tr._("Confirm to restore settings from default ?")
        self.confirm_popup.confirm = partial(self.restoreSettings)
        self.confirm_popup.cancel = None
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def restoreSettings(self):
        self._confirmed_config_snapshot = None
        self.controller.restoreConfigCommand()

    def enter_laser_mode(self):
        self.controller.setLaserMode(True)

    def cancel_laser_mode_entry(self):
        """Turn laser switches back off when the user declines the confirm dialog."""
        self._set_switch_off_silently(self.tool_drop_down.ids.switch)
        self._set_switch_off_silently(self.laser_drop_down.switch)
        sw_laser = self.diagnose_popup.sw_laser
        self._set_switch_off_silently(sw_laser.switch, sw_laser)

    def _set_switch_off_silently(self, switch, flag_holder=None):
        """Turn a switch off without sending its command.

        Skip the assignment when it is already off. Setting active to the same value does not
        run on_active, so set_flag would stay set and swallow the next On.
        """
        if not switch.active:
            return
        holder = switch if flag_holder is None else flag_holder
        holder.set_flag = True
        switch.active = False

    # -----------------------------------------------------------------------
    def open_setting_default_confirm_popup(self):
        self.confirm_popup.lb_title.text = tr._("Save As Default")
        self.confirm_popup.lb_content.text = tr._("Confirm to save current settings as default ?")
        self.confirm_popup.confirm = partial(self.defaultSettings)
        self.confirm_popup.cancel = None
        self.confirm_popup.open(self)

    def enable_laser_mode_confirm_popup(self):
        self.confirm_popup.size_hint = (0.6, 0.7)
        self.confirm_popup.pos_hint = {"center_x": 0.5, "center_y": 0.5}
        self.confirm_popup.lb_title.text = tr._("Entering Laser Mode")
        self.confirm_popup.lb_title.size_hint_y = None
        self.confirm_popup.lb_content.text = tr._(
            "You are about to enable laser mode. \n\nWhen enabled the current tool will be dropped, the spindle fan locked to 90%, \nand the empty spindle nose will be set as the tool and length probed.\n\n It's recommended to remove the laser dust cap, and put on safety glasses now.\n\nAre you ready to proceed ?"
        )
        self.confirm_popup.confirm = partial(self.enter_laser_mode)
        self.confirm_popup.cancel = self.cancel_laser_mode_entry
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def _resume_gcode_lines_available(self):
        app = App.get_running_app()
        key = self.selected_remote_filename or self.selected_local_filename
        return (
            bool(key)
            and bool(getattr(self, "lines", None))
            and key == self._last_loaded_file_key
            and not self.loading_file
            and self.selected_file_line_count > 0
        )

    def _show_resume_gcode_not_loaded_popup(self):
        self.show_message_popup(
            tr._(
                "The gcode for this job is not loaded in the controller, or a different file is loaded.\n"
                "Open the file again from the file browser (download or upload as needed), then retry resume-at-line."
            ),
            False,
        )

    def _resume_playback_warning_text(self, warning_keys):
        """Build translated warning text for missing resume recovery state."""
        messages = {
            "tool_change": tr._("- No tool change (M6)"),
            "feed": tr._("- No feed rate (F)"),
            "spindle_speed": tr._("- No spindle speed (M3 S...)"),
        }
        lines = [messages[key] for key in warning_keys if key in messages]
        if not lines:
            return ""
        return (
            tr._("WARNING: The resume recovery sequence was unable to find important state prior to the resume line:\n")
            + "\n".join(lines)
            + "\n"
        )

    def open_resume_playback_confirm_popup(self, file_name, start_line):
        if self.confirm_popup.showing:
            return

        if not self._resume_gcode_lines_available():
            self._show_resume_gcode_not_loaded_popup()
            return

        try:
            commands = self.controller.playStartLineCommand(
                file_name, start_line, preview=True, lines=self.lines, has_ocodes=self.file_has_ocodes
            )
        except Exception as e:
            self.show_message_popup(tr._(f"Resume-at-line cannot run:\n\n{e}"), False)
            return
        commands_preview = "\n".join(commands)
        warning_text = self._resume_playback_warning_text(self.controller.resume_playback_warnings(commands))

        self.confirm_popup.size_hint = (0.8, 0.8)
        self.confirm_popup.pos_hint = {"center_x": 0.5, "center_y": 0.5}
        self.confirm_popup.lb_title.text = tr._("Resume Playback")
        self.confirm_popup.lb_title.size_hint_y = None
        self.confirm_popup.lb_content.halign = "left"
        self.confirm_popup.lb_content.text = (
            warning_text
            + tr._(
                "The Controller will run the below commands to restart this file. Please be prepared to e-stop your machine if it doesn't move as expected.\n\n"
            )
            + commands_preview
        )
        self.confirm_popup.confirm = partial(self.execute_play_with_start_line, file_name, start_line)
        self.confirm_popup.cancel = None
        self.confirm_popup.open(self)

    # -----------------------------------------------------------------------
    def execute_play_with_start_line(self, file_name, start_line):
        """Execute play command with start_line after user confirmation"""
        if not self._resume_gcode_lines_available():
            self._show_resume_gcode_not_loaded_popup()
            return
        try:
            self.controller.playStartLineCommand(
                file_name, start_line, lines=self.lines, has_ocodes=self.file_has_ocodes
            )
        except Exception as e:
            self.show_message_popup(tr._(f"Resume-at-line failed:\n\n{e}"), False)

    # -----------------------------------------------------------------------
    def update_resume_at_line_from_played_line(self, line_number, percent_complete):
        """Update the resume at line input with the last executed line number -1 for the incompletely executed line"""

        if percent_complete >= 98:  # if close enough to end of file consider it as complete and clear resume
            self.coord_popup.cbx_startline.active = False
            self.coord_popup.txt_startline.text = ""

        if line_number > 0:
            resume_line = max(1, line_number - 1)
            self.coord_popup.txt_startline.text = str(resume_line)

    # -----------------------------------------------------------------------
    def defaultSettings(self):
        self._confirmed_config_snapshot = None
        self.controller.defaultConfigCommand()

    # -----------------------------------------------------------------------
    def _on_viewer_sim_progress(self, _instance, value):
        """Mirror voxel-sim catch-up onto the preview timeline scrubber."""
        slider = getattr(self, "gcode_play_slider", None)
        if slider is not None:
            slider.sim_progress = float(value or 0.0)

    def _on_viewer_sim_checkpoints(self, _instance, value):
        """Mirror sim checkpoint positions onto the preview timeline scrubber."""
        slider = getattr(self, "gcode_play_slider", None)
        if slider is not None:
            slider.sim_checkpoints = list(value or [])

    def _on_viewer_sim_hud_text(self, _instance, value):
        """Mirror cut-simulation stats onto the viewer overlay."""
        hud = getattr(self, "sim_stats_hud", None)
        if hud is not None:
            hud.stats_text = value or ""

    def _on_viewer_sim_hud_visible(self, _instance, visible):
        hud = getattr(self, "sim_stats_hud", None)
        if hud is not None:
            hud.hud_visible = bool(visible)

    def _on_viewer_sim_carving(self, _instance, carving):
        hud = getattr(self, "sim_stats_hud", None)
        if hud is not None:
            hud.carving = bool(carving)

    def _on_viewer_sim_view(self, _instance, mode):
        hud = getattr(self, "sim_stats_hud", None)
        if hud is not None:
            hud.view_mode = str(mode or SIM_VIEW_SIMULATION)

    def _on_viewer_stock_visible(self, _instance, visible):
        """Keep the Stock menu item highlight in sync with viewer visibility."""
        dropdown = getattr(self, "gcode_viewer_display_drop_down", None)
        if dropdown is not None:
            dropdown.show_stock = bool(visible)

    def _on_viewer_bed_visible(self, _instance, visible):
        """Keep the Bed menu item highlight in sync with viewer visibility."""
        dropdown = getattr(self, "gcode_viewer_display_drop_down", None)
        if dropdown is not None:
            dropdown.show_bed = bool(visible)

    # -----------------------------------------------------------------------
    def gcode_play_call_back(self, distance, line_number):
        if not self.loading_file:
            total = self.gcode_viewer_distance
            self.gcode_play_slider.value = (distance * 1000.0 / total) if total else 0.0
            # Update line highlighting in file viewer during playback.
            # Skip when callback was triggered by a user click (set_distance_by_lineidx from click
            # invokes this before GcodeViewer updates cur_line_index, so line_number would be stale).
            if getattr(self, "_skip_next_set_selected_line_from_callback", False):
                self._skip_next_set_selected_line_from_callback = False
            elif line_number > 0 and hasattr(self, "gcode_rv"):
                self.gcode_rv.set_selected_line(line_number)

    # -----------------------------------------------------------------------
    def gcode_play_over_call_back(self):
        self.gcode_playing = False

    # -----------------------------------------------------------------------
    def gcode_play_to_start(self):
        self.gcode_viewer.set_pos_by_distance(0)
        self.gcode_playing = False
        self.gcode_viewer.dynamic_display = False

    # -----------------------------------------------------------------------
    def _set_preview_slider_to_end(self) -> None:
        """Park the preview timeline knob at the end of the loaded path."""
        slider = getattr(self, "gcode_play_slider", None)
        if slider is not None:
            slider.value = slider.max

    def gcode_play_to_end(self):
        self.gcode_viewer.show_all()
        self._set_preview_slider_to_end()
        self.gcode_playing = False
        self.gcode_viewer.dynamic_display = False

    # -----------------------------------------------------------------------
    def gcode_play_speed_up(self):
        self.gcode_viewer.set_move_speed(self.gcode_viewer.move_speed * 2)

    # -----------------------------------------------------------------------
    def gcode_play_speed_down(self):
        self.gcode_viewer.set_move_speed(self.gcode_viewer.move_speed * 0.5)

    # -----------------------------------------------------------------------
    def gcode_play_toggle(self):
        if self.gcode_playing:
            self.gcode_playing = False
            self.gcode_viewer.dynamic_display = False
        else:
            if self.gcode_viewer.display_count >= self.gcode_viewer.get_total_distance():
                self.gcode_play_to_start()
            self.gcode_playing = True
            self.gcode_viewer.dynamic_display = True

    # -----------------------------------------------------------------------
    def toggle_camera_stream(self):
        self.toggle_camera_pane()

    # -----------------------------------------------------------------------
    def toggle_camera_pane(self):
        if not self.supports_camera:
            return
        self.camera_pane_open = not self.camera_pane_open
        self._dock_restore_camera = self.camera_pane_open
        if self.graph_pane_open:
            self._dock_restore_graph = True
        self._sync_camera_stream()
        self._apply_bottom_dock_layout()

    # -----------------------------------------------------------------------
    def toggle_graph_updates(self):
        """Freeze the display, or show the samples recorded while it was frozen."""
        self.graph_updates_paused = not self.graph_updates_paused
        if self.graph_updates_paused:
            self._graph_paused_samples = {key: list(series) for key, series in self._graph_samples.items()}
            return
        self._graph_paused_samples = None
        if self.graph_pane_open:
            self._render_graph_chart()

    def toggle_graph_pane(self):
        self.graph_pane_open = not self.graph_pane_open
        self._dock_restore_graph = self.graph_pane_open
        if self.camera_pane_open:
            self._dock_restore_camera = True
        self._apply_bottom_dock_layout()
        if self.graph_pane_open:
            Clock.schedule_once(lambda dt: self._render_graph_chart(), 0)
        else:
            self._close_graph_controls()

    # -----------------------------------------------------------------------
    def _sync_camera_stream(self):
        app = App.get_running_app()
        if self.camera_pane_open and self.supports_camera:
            if not self.camera_stream.is_streaming():
                self.camera_stream.start(self.controller.connection_address.split(":")[0])
            return
        if self.camera_stream.is_streaming():
            self.camera_stream.stop()
        controls = self.ids.get("camera_controls")
        if controls is not None:
            controls.adjust_open = False

    # -----------------------------------------------------------------------
    def _on_bottom_dock_collapsed(self, _dock, collapsed):
        if self._dock_layout_updating:
            return
        if collapsed:
            self._dock_restore_camera = self.camera_pane_open
            self._dock_restore_graph = self.graph_pane_open
            self.camera_pane_open = False
            self.graph_pane_open = False
            self._sync_camera_stream()
            self._close_graph_controls()
            self._apply_bottom_dock_layout()
            return
        if not self.camera_pane_open and not self.graph_pane_open:
            app = App.get_running_app()
            self.camera_pane_open = bool(self._dock_restore_camera and self.supports_camera)
            self.graph_pane_open = bool(self._dock_restore_graph)
            if not self.camera_pane_open and not self.graph_pane_open:
                self.graph_pane_open = True
        self._sync_camera_stream()
        self._apply_bottom_dock_layout()

    # -----------------------------------------------------------------------
    def _apply_bottom_dock_layout(self):
        if self._dock_layout_updating:
            return
        dock = self.ids.get("bottom_dock")
        camera_pane = self.ids.get("camera_pane")
        graph_pane = self.ids.get("graph_pane")
        if dock is None or camera_pane is None or graph_pane is None:
            return

        self._dock_layout_updating = True
        try:
            app = App.get_running_app()
            camera_open = bool(self.camera_pane_open and self.supports_camera)
            if self.camera_pane_open and not camera_open:
                self.camera_pane_open = False
            graph_open = bool(self.graph_pane_open)

            if camera_open:
                camera_pane.opacity = 1
                camera_pane.disabled = False
                camera_pane.size_hint_x = 1
            else:
                camera_pane.opacity = 0
                camera_pane.disabled = True
                camera_pane.size_hint_x = None
                camera_pane.width = 0

            if graph_open and camera_open:
                graph_pane.opacity = 1
                graph_pane.disabled = False
                graph_pane.size_hint_x = None
                graph_pane.strip_size = dp(5)
                Clock.schedule_once(lambda dt: self._size_both_dock_panes(), 0)
            elif graph_open:
                graph_pane.opacity = 1
                graph_pane.disabled = False
                graph_pane.size_hint_x = 1
                graph_pane.strip_size = 0
                graph_pane.min_size = 0
            else:
                graph_pane.opacity = 0
                graph_pane.disabled = True
                graph_pane.size_hint_x = None
                graph_pane.width = 0
                graph_pane.strip_size = 0
                graph_pane.min_size = 0

            if camera_open or graph_open:
                if dock.collapsed:
                    dock.expand()
            elif not dock.collapsed:
                dock.collapse()

            peer = self.ids.get("collapsed_peer_strip")
            if peer is not None:
                closed_needs_strip = (not camera_open and self.supports_camera) or (not graph_open and camera_open)
                peer.height = dp(5) if camera_open != graph_open and closed_needs_strip else 0
        finally:
            self._dock_layout_updating = False
        self._update_dock_toggle_buttons()

    # -----------------------------------------------------------------------
    def _size_both_dock_panes(self):
        if not (self.camera_pane_open and self.graph_pane_open):
            return
        graph_pane = self.ids.get("graph_pane")
        body = self.ids.get("bottom_dock_body")
        if graph_pane is None or body is None:
            return
        self._update_graph_pane_max_size()
        graph_pane.size_hint_x = None
        graph_pane.width = max(graph_pane.min_size, body.width / 2)

    def _update_graph_pane_max_size(self, *_args):
        graph_pane = self.ids.get("graph_pane")
        body = self.ids.get("bottom_dock_body")
        if graph_pane is None or body is None:
            return
        min_size = dp(80)
        if self.camera_pane_open and self.graph_pane_open:
            graph_pane.min_size = min_size
            graph_pane.max_size = max(min_size, body.width - min_size)

    # -----------------------------------------------------------------------
    def _update_dock_toggle_buttons(self, *_args):
        float_layout = self.ids.get("float_layout")
        dock = self.ids.get("bottom_dock")
        cam_btn = self.ids.get("camera_toggle_btn")
        graph_btn = self.ids.get("graph_toggle_btn")
        if float_layout is None or dock is None or cam_btn is None or graph_btn is None:
            return

        app = App.get_running_app()
        camera_open = bool(self.camera_pane_open and self.supports_camera)
        graph_open = bool(self.graph_pane_open)
        show_camera_btn = bool(self.supports_camera)
        btn_w = dp(70)
        btn_h = dp(28)

        cam_btn.size = (btn_w if show_camera_btn else 0, btn_h)
        graph_btn.size = (btn_w, btn_h)

        # Open-pane buttons sit on the dock strip; collapsed buttons sit with
        # their bottom edge on the parent bottom (original camera-button y).
        strip_y = dock.top - dock.strip_size / 2 - btn_h / 2
        bottom_y = float_layout.y

        def row_x(index, count):
            if count <= 1:
                return float_layout.center_x - btn_w / 2
            gap = (float_layout.width - 2 * btn_w) / 3
            if index == 0:
                return float_layout.x + gap
            return float_layout.x + 2 * gap + btn_w

        if not show_camera_btn:
            graph_btn.pos = (row_x(0, 1), strip_y if graph_open else bottom_y)
            cam_btn.pos = (float_layout.x, bottom_y)
            return

        cam_btn.pos = (row_x(0, 2), strip_y if camera_open else bottom_y)
        graph_btn.pos = (row_x(1, 2), strip_y if graph_open else bottom_y)

    # -----------------------------------------------------------------------
    def _detect_camera(self, host, probe):
        found = has_camera(host)
        Clock.schedule_once(partial(self._on_camera_detected, probe, found), 0)

    # -----------------------------------------------------------------------
    def _on_camera_detected(self, probe, found, *args):
        """Ignore a probe that a disconnect or a newer probe has superseded."""
        if probe != self.camera_probe:
            return
        self.supports_camera = found
        if not found and self.camera_pane_open:
            self.camera_pane_open = False
            self._sync_camera_stream()
            self._apply_bottom_dock_layout()

    # -----------------------------------------------------------------------
    def set_camera_resolution(self, label):
        """Apply a resolution the user picked from the camera panel.

        Also absorbs the echo from _show_camera_frame updating the picker to
        match what the stream is already sending.
        """
        app = App.get_running_app()
        value = RESOLUTION_VALUES.get(label)
        if value is None or value == self.camera_resolution:
            return
        self.camera_resolution = value
        host = self.controller.connection_address.split(":")[0]
        threading.Thread(target=set_resolution, args=(host, value), daemon=True).start()

    # -----------------------------------------------------------------------
    def _show_camera_frame(self, frame):
        camera_view = self.ids.camera_view
        camera_view.show_frame(frame)
        # The machine cannot be asked what resolution it is on, so the frames
        # themselves are what keeps the picker honest.
        texture = camera_view.texture
        if texture is not None:
            value = RESOLUTION_BY_SIZE.get(tuple(texture.size))
            if value is not None:
                self.camera_resolution = value

    # -----------------------------------------------------------------------
    def _set_camera_streaming(self, streaming):
        """Collapse the panel when the camera session actually ends.

        A dropped socket stays streaming and reports reconnecting instead, so a
        blip does not come through here.
        """
        self.camera_streaming = streaming
        if not streaming and self.camera_pane_open:
            self.camera_pane_open = False
            self._apply_bottom_dock_layout()

    # -----------------------------------------------------------------------
    def _set_camera_reconnecting(self, reconnecting):
        self.camera_reconnecting = reconnecting

    # -----------------------------------------------------------------------
    def clear_selection(self):
        self.gcode_rv.data = []
        self.gcode_rv.data_length = 0
        self.gcode_viewer.clearDisplay()
        self.gcode_viewer.begin_new_file_load()
        self.gcode_playing = False
        self.gcode_cannot_visualise = False
        self.wpb_play.value = 0
        self.used_tools = []
        self.upcoming_tool = 0
        self.tool_table = {}
        self.cam_metadata = CamMetadata.empty()
        self.document_unit = "mm"
        self.file_has_ocodes = False
        self.lines = []
        self.selected_file_line_count = 0
        self.gcode_viewer.tool_table = {}
        self.gcode_viewer.tool_unit_scale = 1.0
        self.init_path_visibility()
        self._clear_tool_change_markers()
        app = App.get_running_app()
        self.curr_page = 1
        self.total_pages = 1
        # Sync stock session toggles with cleared viewer (cancel load / clear file).
        popup = getattr(self, "stock_settings_popup", None)
        if popup is not None:
            settings = popup.reset_for_loaded_file()
            self._apply_stock_settings_impl(settings)
        self.updateStatus()

    # ------------------------------------------------------------------------
    def _clear_play_bar_tool_markers(self, *args):
        if hasattr(self, "wpb_play") and self.wpb_play:
            self.wpb_play.tool_markers = []

    def _clear_tool_change_markers(self):
        self.tool_change_markers = []
        self._clear_play_bar_tool_markers()

    def _apply_tool_change_markers(self):
        if not hasattr(self, "wpb_play") or not self.wpb_play:
            return
        if not getattr(self, "show_playbar_tool_change_markers", True):
            self.wpb_play.tool_markers = []
            return
        self.wpb_play.tool_markers = tool_change_markers_to_percents(
            self.tool_change_markers, self.selected_file_line_count
        )

    # ------------------------------------------------------------------------
    def load_start(self, *args):
        self.loading_file = True
        self._clear_play_bar_tool_markers()
        self.cmd_manager.current = "gcode_cmd_page"
        self.gcode_rv.data = []
        self.init_path_visibility()
        self.gcode_viewer.clearDisplay(close_progress=False)
        self.gcode_viewer.begin_new_file_load()
        self.gcode_viewer.set_display_offset(self.content.x, self.content.y)
        self.gcode_viewer.set_move_speed(GCODE_VIEW_SPEED)
        self.gcode_playing = False
        self.gcode_viewer.dynamic_display = False
        # Set up frame callback for line highlighting
        self.gcode_viewer.set_frame_callback(self.gcode_play_call_back)

    # ------------------------------------------------------------------------
    def load_page(self, page_no, *args):
        self.loading_page = True
        if page_no == -1:
            page_no = 1 if self.curr_page == 1 else self.curr_page - 1
        elif page_no == 0:
            page_no = self.curr_page + 1
        if page_no > self.total_pages:
            page_no = self.total_pages
        row_color = list(get_theme().text_secondary)
        start = (page_no - 1) * MAX_LOAD_LINES
        rows = []
        for offset, line in enumerate(self.lines[start : start + MAX_LOAD_LINES]):
            rows.append(
                {
                    "line_no": start + offset + 1,
                    "text": line.rstrip("\r\n").strip(),
                    "color": list(row_color),
                }
            )
        stamp_code_list_row_heights(self.gcode_rv, rows, gcode=True)
        # One assignment: RecycleView refreshes once instead of after every append.
        self.gcode_rv.data = rows
        self.gcode_rv.data_length = len(rows)
        self.curr_page = page_no
        self.loading_page = False

    # ------------------------------------------------------------------------
    def cancel_load_gcodes(self):
        self.load_canceled = True

    # ------------------------------------------------------------------------
    def load_gcodes(self, line_no, parsed_list, *args):
        is_end = line_no == self.selected_file_line_count
        if parsed_list or is_end:
            self.gcode_viewer.load_array(parsed_list, is_end)

        if is_end and getattr(self.gcode_viewer, "line_times_job_show_progress", False):
            # load_array started the estimate; keep this popup until that job sends 'done'.
            self.progress_popup.btn_cancel.disabled = True
            self.progress_popup.progress_text = tr._("Calculating run time estimate...")
            self.progress_popup.progress_value = 0
        else:
            self.progress_popup.cancel = self.cancel_load_gcodes
            self.progress_popup.btn_cancel.disabled = False
            self.progress_popup.progress_value = line_no * 100.0 / self.selected_file_line_count

        self.load_event.set()

    # ------------------------------------------------------------------------
    def _update_startline_checkbox_disabled(self, *args):
        """Keep Resume at line checkbox disabled when gcode cannot be visualised (KV can't bind: app.root is None during CoordPopup build)."""
        if self.coord_popup and hasattr(self.coord_popup, "cbx_startline") and self.coord_popup.cbx_startline:
            self.coord_popup.cbx_startline.disabled = self.gcode_cannot_visualise

    # ------------------------------------------------------------------------
    def _on_gcode_cannot_visualise(self, msg):
        """Called when GcodeViewer detects unvisualisable gcode (e.g. zero-length segments). Show popup on next frame."""
        self.gcode_cannot_visualise = True
        Clock.schedule_once(partial(self.load_error, msg), 0)

    # ------------------------------------------------------------------------
    def load_error(self, error_msg, *args):
        self._clear_tool_change_markers()
        self.progress_popup.dismiss()
        self.message_popup.lb_content.text = error_msg
        self.message_popup.open(self)

    # ------------------------------------------------------------------------
    def _tour_holds_file_browser(self) -> bool:
        tutorial = getattr(self, "tutorial", None)
        return bool(tutorial is not None and getattr(tutorial, "_files_open", False))

    def load_end(self, *args):
        if self.load_canceled:
            self.gcode_viewer.load_array([], True)
            self.gcode_cannot_visualise = False
            self.clear_selection()
            self.load_canceled = False
            if not self._tour_holds_file_browser():
                self.file_popup.dismiss()
            self.progress_popup.dismiss()
            self.updateStatus()
            self.loading_file = False
            return

        if len(self.gcode_viewer.lengths) > 0:
            self.gcode_cannot_visualise = False
            self.gcode_viewer_distance = self.gcode_viewer.get_total_distance()
            self.gcode_viewer.show_all()
            self._set_preview_slider_to_end()

        self._push_path_visibility()
        self.refresh_gcode_color_legend()

        app = App.get_running_app()

        # Only clear resume-at-line when a different file is loaded.
        current_file_key = self.selected_remote_filename or self.selected_local_filename
        if current_file_key != self._last_loaded_file_key:
            if self.coord_popup:
                self.coord_popup.cbx_startline.active = False
                self.coord_popup.txt_startline.text = ""
            self._last_loaded_file_key = current_file_key

        self.has_4axis = self.cnc.has_4axis
        self.has_off_axis_y = bool(self.cnc.has_off_axis_y)
        if self.has_4axis:
            self.coord_popup.set_config("leveling", "active", False)
            self.coord_popup.set_config("origin", "anchor", 3)
        else:
            _name, wcox, wcoy, _rotation = self.controller.startWCSOrigin()
            if (
                self.has_anchor2
                and (wcox - CNC.vars["anchor1_x"] - CNC.vars["anchor2_offset_x"]) >= 0
                and (wcoy - CNC.vars["anchor1_y"] - CNC.vars["anchor2_offset_y"]) >= 0
            ):
                self.coord_popup.set_config("origin", "anchor", 2)
            else:
                self.coord_popup.set_config("origin", "anchor", 1)
        shape, origin = self._auto_stock_shape_origin()
        popup = getattr(self, "stock_settings_popup", None)
        if popup is not None:
            popup.rotary_mode = bool(self.has_4axis)
            popup.has_off_axis_y = bool(self.has_off_axis_y)
        metadata = getattr(self, "cam_metadata", None) or CamMetadata.empty()
        show_stock = self._should_auto_show_header_stock(metadata.stock)
        simulation_available = bool(self.gcode_viewer is not None and self.gcode_viewer.simulation_available())
        self._reset_stock_settings(
            shape=shape,
            origin=origin,
            show_stock=show_stock,
            simulate_cut=should_auto_simulate_cut(
                show_stock,
                self._auto_simulate_cut_preference(),
                simulation_available,
            ),
        )
        self.apply_bed_settings()
        self.coord_popup.load_config()

        # A finished preview normally closes the browser. The tour keeps it open
        # so the file-browser steps can point at the tabs and actions.
        if not self._tour_holds_file_browser():
            self.file_popup.dismiss()
        if not getattr(self.gcode_viewer, "line_times_job_show_progress", False):
            self.progress_popup.dismiss()

        self.heartbeat_time = time.time()
        self.file_just_loaded = True

        self.updateStatus()
        self.loading_file = False
        self._apply_tool_change_markers()

        # Scroll to top of program that we just loaded
        self.gcode_rv.scroll_y = 1

    # -----------------------------------------------------------------------
    def first_page(self):
        self.load_page(1)

    # -----------------------------------------------------------------------
    def last_page(self):
        self.load_page(9999)

    # -----------------------------------------------------------------------
    def previous_page(self):
        self.load_page(-1)

    # -----------------------------------------------------------------------
    def next_page(self):
        self.load_page(0)

    # -----------------------------------------------------------------------
    def load_gcode_file(self, filepath):
        self.load_event.set()
        self.upcoming_tool = 0
        self.file_has_ocodes = False
        self.used_tools = []
        self.tool_change_markers = []
        self.tool_table = {}
        self.cam_metadata = CamMetadata.empty()
        self.document_unit = "mm"
        self.gcode_viewer.tool_table = {}
        self.gcode_viewer.tool_unit_scale = 1.0
        Clock.schedule_once(self.load_start)
        f = None
        try:
            with open(filepath, "rb") as f:
                # 读取文件开头的两个字节
                first_two_bytes = f.read(2)
            if first_two_bytes == b"\x00\x00":  # we just confirm this is a file compressed by quicklz
                # copy lz file to .lz dir
                lzpath, filename = os.path.split(filepath)
                lzpath = os.path.join(lzpath, ".lz")
                lzpath = os.path.join(lzpath, filename)
                if not os.path.exists(os.path.dirname(lzpath)):
                    # os.mkdir(os.path.dirname(lzpath))
                    os.makedirs(os.path.dirname(lzpath))
                lzpath = lzpath + ".lz"
                shutil.copyfile(filepath, lzpath)
                if not self.decompress_file(lzpath, filepath):
                    return
                if not self._verify_deferred_download_md5(filepath):
                    return

            # Load all lines from the file
            self.cnc.init()
            f = open(filepath, encoding="utf-8")
            self.lines = f.readlines()
            self.selected_file_line_count = len(self.lines)
            f.close()

            # Detect tools/stock metadata and set document unit if available
            self.document_unit = detect_document_unit(self.lines)
            self.cam_metadata = extract_cam_metadata(self.lines, unit_scale=unit_scale_to_mm(self.document_unit))
            self.tool_table = self.cam_metadata.tool_table
            self.gcode_viewer.tool_table = self.tool_table
            self.gcode_viewer.tool_unit_scale = unit_scale_to_mm(self.document_unit)

            # Hide previous stock immediately; dimensions are filled in load_end.
            self.reset_stock_for_loaded_file()

            # Load the first "page" of the file
            app = App.get_running_app()
            self.total_pages = int(self.selected_file_line_count / MAX_LOAD_LINES) + (
                0 if self.selected_file_line_count % MAX_LOAD_LINES == 0 else 1
            )
            Clock.schedule_once(partial(self.load_page, 1), 0)
            f = None
            line_no = 1
            # now = time.time()
            # temp_list = []
            for line in self.lines:
                if self.load_canceled:
                    break
                if not self.file_has_ocodes and OCODE_PATTERN.search(line):
                    self.file_has_ocodes = True
                prev_tool = self.cnc.tool
                self.cnc.parseLine(line, line_no)
                if self.upcoming_tool == 0:
                    self.upcoming_tool = self.cnc.tool
                if (self.cnc.tool_cmd or self.cnc.tool != prev_tool) and self.cnc.tool not in self.used_tools:
                    self.used_tools.append(self.cnc.tool)
                tool_change_label = None
                if self.cnc.mval == 321 or self.cnc.tool == LASER_TOOL_NUMBER:
                    tool_change_label = "L"
                elif self.cnc.tool == ZPROBE_TOOL_NUMBER and (self.cnc.tool != prev_tool or self.cnc.tool_cmd):
                    tool_change_label = "P"
                elif self.cnc.tool == PROBE_3D_TOOL_NUMBER and (self.cnc.tool != prev_tool or self.cnc.tool_cmd):
                    tool_change_label = "3DP"
                elif self.cnc.tool >= 1 and self.cnc.tool != prev_tool:
                    tool_change_label = "T%d" % self.cnc.tool
                if tool_change_label is not None:
                    if not (self.tool_change_markers and self.tool_change_markers[-1][1] == tool_change_label):
                        self.tool_change_markers.append((line_no, tool_change_label))

                if line_no % LOAD_INTERVAL == 0 or line_no == self.selected_file_line_count:
                    parsed_list = self.cnc.coordinates
                    self.load_event.wait()
                    self.load_event.clear()
                    # temp_list.extend(self.cnc.coordinates)
                    Clock.schedule_once(partial(self.load_gcodes, line_no, parsed_list), 0)
                    self.cnc.coordinates = []
                line_no += 1
            # print('Load time: ' + str(time.time() - now))
            # with open("laser.txt", "w") as output:
            #     output.write(str(temp_list))
        except Exception:
            logger.error(sys.exc_info()[1])
            self.heartbeat_time = time.time()
            self.loading_file = False
            if f:
                f.close()
            self.gcode_cannot_visualise = True
            self.controller.log.put(
                (
                    Controller.MSG_ERROR,
                    "Gcode cannot be visualised (parser error or complexity). Playback is unaffected.",
                )
            )
            Clock.schedule_once(
                partial(
                    self.load_error, "Gcode cannot be visualised (parser error or complexity). Playback is unaffected."
                ),
                0,
            )
            return

        Clock.schedule_once(self.load_end, 0)

    # -----------------------------------------------------------------------
    def init_path_visibility(self):
        """Reset all path visibility filters to show everything."""
        self.path_show_rapid = True
        self.path_show_feed = True
        self.path_speed_bits = VISIBILITY_ALL_BUCKET_BITS
        self.path_z_bits = VISIBILITY_ALL_BUCKET_BITS
        self.path_hidden_tools = set()
        if getattr(self, "gcode_viewer", None) is not None:
            self._push_path_visibility()

    def _tool_filter_ids(self):
        return sorted({int(t) for t in (self.used_tools or []) if int(t) >= 0})[:VISIBILITY_MAX_TOOLS]

    def _hidden_tools(self):
        hidden = getattr(self, "path_hidden_tools", None)
        if hidden is None:
            hidden = set()
            self.path_hidden_tools = hidden
        return hidden

    def _push_path_visibility(self):
        if getattr(self, "gcode_viewer", None) is None:
            return
        tools = self._tool_filter_ids()
        hidden = self._hidden_tools()
        # Drop stale hidden ids when the file's tool list changes.
        if tools:
            allowed = set(tools)
            self.path_hidden_tools = {t for t in hidden if t in allowed}
            hidden = self.path_hidden_tools
        bits = 0
        for index, tool in enumerate(tools):
            if tool not in hidden:
                bits |= 1 << index
        self.gcode_viewer.set_visibility_filters(
            show_rapid=self.path_show_rapid,
            show_feed=self.path_show_feed,
            speed_bucket_bits=self.path_speed_bits,
            z_bucket_bits=self.path_z_bits,
            tool_ids=tools,
            tool_bits=bits,
        )

    def is_legend_entry_visible(self, kind, key):
        if kind == "rapid":
            return bool(self.path_show_rapid)
        if kind == "feed":
            return bool(self.path_show_feed)
        if kind == "tool":
            return int(key) not in self._hidden_tools()
        if kind == "speed_bucket":
            return bool(self.path_speed_bits & (1 << int(key)))
        if kind == "z_bucket":
            return bool(self.path_z_bits & (1 << int(key)))
        return True

    def _current_scheme_any_visible(self):
        viewer = getattr(self, "gcode_viewer", None)
        scheme = getattr(viewer, "color_scheme", COLOR_SCHEME_BY_TYPE) if viewer else COLOR_SCHEME_BY_TYPE
        if scheme == COLOR_SCHEME_BY_TYPE:
            return self.path_show_rapid or self.path_show_feed
        if scheme == COLOR_SCHEME_BY_TOOL:
            tools = self._tool_filter_ids()
            if not tools:
                return True
            hidden = self._hidden_tools()
            return any(t not in hidden for t in tools)
        if scheme == COLOR_SCHEME_BY_SPEED:
            return self.path_show_rapid or bool(self.path_speed_bits)
        if scheme == COLOR_SCHEME_BY_Z:
            return bool(self.path_z_bits)
        return True

    def toggle_gcode_visibility_entry(self, kind, key):
        if kind == "rapid":
            self.path_show_rapid = not self.path_show_rapid
        elif kind == "feed":
            self.path_show_feed = not self.path_show_feed
        elif kind == "tool":
            tool = int(key)
            hidden = self._hidden_tools()
            if tool in hidden:
                hidden.discard(tool)
            else:
                hidden.add(tool)
        elif kind == "speed_bucket":
            bit = 1 << int(key)
            self.path_speed_bits ^= bit
            self.path_speed_bits &= VISIBILITY_ALL_BUCKET_BITS
        elif kind == "z_bucket":
            bit = 1 << int(key)
            self.path_z_bits ^= bit
            self.path_z_bits &= VISIBILITY_ALL_BUCKET_BITS
        else:
            return
        self._push_path_visibility()
        self.refresh_gcode_visibility_legend()

    def toggle_gcode_visibility_all(self):
        viewer = getattr(self, "gcode_viewer", None)
        if viewer is None:
            return
        show = not self._current_scheme_any_visible()
        scheme = getattr(viewer, "color_scheme", COLOR_SCHEME_BY_TYPE)
        if scheme == COLOR_SCHEME_BY_TYPE:
            self.path_show_rapid = show
            self.path_show_feed = show
        elif scheme == COLOR_SCHEME_BY_TOOL:
            if show:
                self.path_hidden_tools = set()
            else:
                self.path_hidden_tools = set(self._tool_filter_ids())
        elif scheme == COLOR_SCHEME_BY_SPEED:
            self.path_speed_bits = VISIBILITY_ALL_BUCKET_BITS if show else 0
            self.path_show_rapid = show
        elif scheme == COLOR_SCHEME_BY_Z:
            self.path_z_bits = VISIBILITY_ALL_BUCKET_BITS if show else 0
        self._push_path_visibility()
        self.refresh_gcode_visibility_legend()

    def refresh_gcode_visibility_legend(self):
        """Update legend eye states without rebuilding rows (preserves scroll)."""
        panel = self.ids.get("color_scheme_panel")
        if panel is not None:
            panel.apply_visibility(self)

    def refresh_gcode_color_legend(self, *_args):
        panel = self.ids.get("color_scheme_panel")
        if panel is not None:
            panel.refresh(self)

    def _scheme_visibility_modified(self, scheme):
        """True when that scheme's visibility filters differ from all-visible defaults."""
        if scheme == COLOR_SCHEME_BY_TYPE:
            return not (self.path_show_rapid and self.path_show_feed)
        if scheme == COLOR_SCHEME_BY_TOOL:
            hidden = self._hidden_tools()
            if not hidden:
                return False
            return any(t in hidden for t in self._tool_filter_ids())
        if scheme == COLOR_SCHEME_BY_SPEED:
            # Rapid is shared with Move type but also listed under Speed.
            return (self.path_speed_bits != VISIBILITY_ALL_BUCKET_BITS) or (not self.path_show_rapid)
        if scheme == COLOR_SCHEME_BY_Z:
            return self.path_z_bits != VISIBILITY_ALL_BUCKET_BITS
        return False

    def gcode_scheme_spinner_label(self, scheme):
        if scheme == COLOR_SCHEME_BY_TOOL:
            base = tr._("Tool")
        elif scheme == COLOR_SCHEME_BY_SPEED:
            base = tr._("Speed")
        elif scheme == COLOR_SCHEME_BY_Z:
            base = tr._("Height")
        else:
            base = tr._("Move type")
        if self._scheme_visibility_modified(scheme):
            return f"{base} *"
        return base

    def gcode_scheme_spinner_labels(self):
        return [
            self.gcode_scheme_spinner_label(COLOR_SCHEME_BY_TOOL),
            self.gcode_scheme_spinner_label(COLOR_SCHEME_BY_TYPE),
            self.gcode_scheme_spinner_label(COLOR_SCHEME_BY_SPEED),
            self.gcode_scheme_spinner_label(COLOR_SCHEME_BY_Z),
        ]

    def _scheme_from_spinner_text(self, text):
        base = text[:-2].rstrip() if text.endswith(" *") else text
        if base == tr._("Tool"):
            return COLOR_SCHEME_BY_TOOL
        if base == tr._("Speed"):
            return COLOR_SCHEME_BY_SPEED
        if base == tr._("Height"):
            return COLOR_SCHEME_BY_Z
        return COLOR_SCHEME_BY_TYPE

    def on_gcode_color_scheme_changed(self, text):
        scheme = self._scheme_from_spinner_text(text)
        if getattr(self.gcode_viewer, "color_scheme", None) == scheme:
            return
        if scheme == COLOR_SCHEME_BY_TOOL:
            self.gcode_viewer.set_color_scheme("by_tool")
        elif scheme == COLOR_SCHEME_BY_SPEED:
            self.gcode_viewer.set_color_scheme("by_speed")
        elif scheme == COLOR_SCHEME_BY_Z:
            self.gcode_viewer.set_color_scheme("by_z")
        else:
            self.gcode_viewer.set_color_scheme("by_type")
        self.refresh_gcode_color_legend()

    # -----------------------------------------------------------------------
    def send_cmd(self):
        to_send = self.manual_cmd.text.strip()
        if to_send:
            self.manual_cmd.last_mdi_command = to_send
            self.manual_cmd.record_sent_command(to_send)
            self.manual_rv.scroll_y = 0
            if to_send.lower() == "clear":
                self.manual_rv.data = []
            else:
                sanitized_to_send = "\n".join([line for line in to_send.split("\n") if line.strip().lower() != "clear"])
                if sanitized_to_send != to_send:
                    rows = [
                        self._format_mdi_entry(
                            {
                                "text": "clear command can't be used together with other commands",
                                "color": list(get_theme().danger_text),
                            }
                        )
                    ]
                    stamp_code_list_row_heights(self.manual_rv, rows, gcode=False)
                    self.manual_rv.data.extend(rows)
                if self.mdi_auto_correct_case:
                    sanitized_to_send = "\n".join(correct_command_case(line) for line in sanitized_to_send.split("\n"))
                self.controller.executeCommand(sanitized_to_send)
        self.manual_cmd.text = ""
        hide_mdi_intellisense()
        Clock.schedule_once(self.refocus_cmd)

    # -----------------------------------------------------------------------
    def refocus_cmd(self, dt):
        self.manual_cmd.focus = True

    def stop_run(self):
        self.stop.set()
        if hasattr(self, "controller") and self.controller:
            self.controller.stop.set()
            # Cancel any ongoing reconnection attempts
            self.controller.cancel_reconnection()
        # Dismiss reconnection popup if it's open
        if hasattr(self, "reconnection_popup") and self.reconnection_popup and self.reconnection_popup._is_open:
            self.reconnection_popup.dismiss()


class MakeraApp(App):
    # The visible connection. Kv `app.session.<field>` rebinds when this changes.
    session = ObjectProperty(None, rebind=True)
    ctl_has_update = BooleanProperty(False)
    show_tooltips = BooleanProperty(True)
    tooltip_delay = NumericProperty(0.5)
    invert_y_axis_jogging = BooleanProperty(False)
    jog_step_xy = StringProperty("10")
    jog_step_z = StringProperty("1")
    jog_step_a = StringProperty("90")
    # rebind so kv `app.theme.<token>` follows token edits and a replaced instance.
    theme = ObjectProperty(None, rebind=True)
    control_compact = BooleanProperty(False)
    # [left, top, right, bottom] in pixels — populated on iOS from
    # UIWindow.safeAreaInsets (see _update_safe_area_padding).
    safe_area_padding = ListProperty([0, 0, 0, 0])

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Custom themes live in the app data folder, and must be found before the first palette load.
        set_user_themes_dir(Path(self.user_data_dir) / "themes")
        self.theme = Theme(self._configured_theme_name())

    @staticmethod
    def _configured_theme_name():
        """Theme chosen in the settings, or the default when it is missing or unknown."""
        name = Config.get("carvera", "theme", fallback=DEFAULT_THEME) or DEFAULT_THEME
        if name not in theme_names():
            logger.warning("Unknown theme %r in config, using %r", name, DEFAULT_THEME)
            return DEFAULT_THEME
        return name

    def set_theme(self, name, *, force=False):
        """Switch the whole interface to the palette ``name``.

        ``force`` reloads the palette even when it is already selected, so a
        Custom theme overwritten on disk replaces the one on screen.
        """
        if name not in theme_names():
            logger.warning("Unknown theme %r, keeping %r", name, self.theme.name)
            return
        if force or name != self.theme.name:
            self.theme.apply_palette(name)
            # MDI rows store the info color from the palette that was active when
            # the line arrived. The list background follows the theme immediately,
            # so a dark-theme cyan would sit on the light list until this repaint.
            sessions = self._controller_sessions() if hasattr(self, "_controller_sessions") else []
            for session in sessions:
                recolor = getattr(session, "_recolor_mdi_history", None)
                if recolor is not None:
                    recolor()
            restyle_tabs = getattr(self.root, "_restyle_tabs", None)
            if restyle_tabs is not None:
                restyle_tabs()
            # The status icon's Kv rule binds color to text_muted, so the palette
            # update clears the Run/Idle/Alarm tint. Paint the current state again.
            self._reapply_status_color()

    def _reapply_status_color(self):
        """Put the machine-state tint back on the top-bar status icon."""
        root = self.root
        status = getattr(root, "status_data_view", None) if root is not None else None
        if status is None:
            return
        session = getattr(self, "session", None)
        state = session.state if session is not None else getattr(self, "state", NOT_CONNECTED)
        color = machine_state_color(state)
        vars_dict = getattr(session, "_cnc_vars", None)
        if isinstance(vars_dict, dict):
            vars_dict["color"] = color
        else:
            CNC.vars["color"] = color
        status.color = color

    def _controller_sessions(self):
        """Every open Controller, or the window root when it is the only one."""
        root = self.root
        if root is None:
            return []
        sessions = list(getattr(root, "sessions", []) or [])
        return sessions or [root]

    def on_stop(self):
        # A queued additional-connection build would construct a Controller
        # with a serial monitor thread after the window is gone.
        cancel_build = getattr(self.root, "cancel_additional_build", None)
        if cancel_build is not None:
            cancel_build()
        # Cancel any ongoing reconnection attempts to prevent hanging
        for session in self._controller_sessions():
            controller = getattr(session, "controller", None)
            if controller is not None:
                controller.cancel_reconnection()
            manager = getattr(session, "shortcut_manager", None)
            if manager is not None:
                manager.uninstall()
            for callback_name in ("blink_state", "switch_status", "check_model_metadata"):
                callback = getattr(session, callback_name, None)
                if callback is not None:
                    Clock.unschedule(callback)
            if hasattr(session, "stop_run"):
                session.stop_run()

    def build(self):
        self.settings_cls = SettingsWithSidebar
        self.use_kivy_settings = True
        self.title = tr._("Carvera Controller Community") + " v" + __version__
        self.icon = os.path.join(os.path.dirname(__file__), "icon.png")

        return ConnectionHost(lambda host, primary: MachineSession(__version__, connection_host=host, primary=primary))

    def on_start(self):
        # Workaround for Android blank screen issue
        # https://github.com/kivy/python-for-android/issues/2720
        viewport_update_count = 0

        def update_viewport_with_counter(dt):
            nonlocal viewport_update_count
            Window.update_viewport()
            viewport_update_count += 1
            if viewport_update_count >= 20:  # Stop after 5 seconds (5/0.25=20)
                return False  # This will unschedule the event

        Clock.schedule_interval(update_viewport_with_counter, 0.25)

        if kivy_platform == "ios":
            # UIKit may not have laid out the key window yet on the first tick,
            # so the early query returns zeros — re-query after a short delay
            # and on resize (rotation, split-view, etc.) to stay accurate.
            Clock.schedule_once(self._update_safe_area_padding, 0)
            Clock.schedule_once(self._update_safe_area_padding, 0.5)
            Window.bind(on_resize=lambda *a: self._update_safe_area_padding())

    def _update_safe_area_padding(self, *args):
        try:
            import ctypes

            lib = ctypes.CDLL(None)
            fn = lib.get_safe_area_insets_px
            fn.argtypes = [ctypes.POINTER(ctypes.c_double)] * 4
            fn.restype = None
            top, left, bottom, right = (ctypes.c_double(0) for _ in range(4))
            fn(ctypes.byref(top), ctypes.byref(left), ctypes.byref(bottom), ctypes.byref(right))
            self.safe_area_padding = [left.value, top.value, right.value, bottom.value]
        except (OSError, AttributeError) as e:
            print(f"safe area query skipped: {e}")

    def on_pause(self):
        if hasattr(self.root, "shortcut_manager"):
            self.root.shortcut_manager.on_window_inactive()
        return True


def load_app_configs():
    if Config.has_option("carvera", "ui_density_override") and Config.get("carvera", "ui_density_override") == "1":
        Metrics.set_density(float(Config.get("carvera", "ui_density")))

    # Configure logging level from config
    if Config.has_option("kivy", "log_level"):
        log_level = Config.get("kivy", "log_level").upper()
        if log_level in ["DEBUG", "INFO", "WARNING", "ERROR"]:
            logging.getLogger().setLevel(getattr(logging, log_level))
            logger.info(f"Log level set to {log_level}")


def apply_kivy_config():
    """Set the Kivy-owned options and save only those keys."""
    if not kivy_platform in ["android", "ios"]:
        # disable multitouch simulation on non-mobile platforms
        config_write_one("input", "mouse", "mouse,multitouch_on_demand")

    if kivy_platform == "linux":
        # Remove the default probesysfs entry that treats trackpads as touchscreens.
        # Kivy's default adds '%(name)s = probesysfs,provider=hidinput' which picks up
        # all HID devices including laptop trackpads.
        if Config.has_option("input", "%(name)s"):
            config_remove_one("input", "%(name)s")
        # Re-add probesysfs using mtdev, filtered to devices whose name contains
        # "touchscreen" (case-insensitive). This preserves real touchscreen support
        # while excluding trackpads, which never have "touchscreen" in their device name.
        config_write_one("input", "touchscreen_%(name)s", "probesysfs,provider=mtdev,match=(?i)touchscreen")

    # Only update config if running new version
    if not Config.has_option("carvera", "version") or Config.get("carvera", "version") != __version__:
        # Default params that are not configurable, set only once
        config_write_many(
            {
                "carvera": {"version": __version__},
                "kivy": {"window_icon": "data/icon.png", "exit_on_escape": "0", "pause_on_minimize": "0"},
            }
        )

    for key, value in (("allow_screensaver", "0"), ("height", "1440"), ("width", "900")):
        if not Config.has_option("graphics", key):
            config_write_one("graphics", key, value)


# Settings panel definitions, relative to this package.
SETTINGS_DEFINITION_FILES = (
    "controller_config.json",
    os.path.join("ui", "themes", "config.json"),
    os.path.join("addons", "keyboard_shortcuts", "keyboard_shortcuts_config.json"),
    "gcode_viewer_config.json",
    os.path.join("ui", "file_browser", "config.json"),
    "pendant_config.json",
)

# Bool settings whose code checks for "1", so a stored "true" has always behaved as off.
TRUE_MEANS_OFF_KEYS = {("carvera", "allow_jogging_while_machine_running")}


def settings_bool_keys():
    """Yield (section, key) for every bool setting in the settings panel definitions."""
    base = os.path.dirname(__file__)
    for name in SETTINGS_DEFINITION_FILES:
        try:
            with open(os.path.join(base, name)) as file:
                definition = json.load(file)
        except (OSError, ValueError) as e:
            logger.error(f"Failed to read {name}: {e}")
            continue
        for setting in definition:
            if setting.get("type") == "bool" and "section" in setting and "key" in setting:
                yield setting["section"], setting["key"]


def normalize_bool_settings():
    """Rewrite stored "true"/"false" bool settings as "1"/"0".

    Older settings JSON files used "true"/"false" defaults, which were saved to
    config.ini. The settings switch only understands "1"/"0", so a stored "true"
    is drawn as off. The switch itself only ever writes "1"/"0", so these values
    were never chosen by the user. Each key keeps the behaviour it had.
    """
    for section, key in settings_bool_keys():
        if not Config.has_option(section, key):
            continue
        value = Config.get(section, key).strip().lower()
        if value == "true":
            config_write_one(section, key, "0" if (section, key) in TRUE_MEANS_OFF_KEYS else "1")
        elif value == "false":
            config_write_one(section, key, "0")


# Config schema version, stored as "MAJOR.MINOR" in [carvera] config_schema_version.
#
# - Minor bump (1.0 -> 1.1): fields were only added. No migration is needed;
#   the stored version is simply raised. An older app with the same major
#   version can still use the config, since it ignores keys it doesn't know.
# - Major bump (1.x -> 2.0): a field was removed, renamed or changed meaning.
#   Add a _migrate_to_vN() step to CONFIG_MIGRATIONS for the new major version.
CONFIG_SCHEMA_VERSION = (1, 0)
CONFIG_SCHEMA_KEY = "config_schema_version"
# Configs written before the schema version existed are treated as 0.0.
LEGACY_SCHEMA_VERSION = (0, 0)


def parse_schema_version(text):
    """Return "MAJOR.MINOR" (or "MAJOR") as a (major, minor) tuple, or None if invalid."""
    try:
        parts = [int(part) for part in str(text).strip().split(".")]
    except ValueError:
        return None
    if len(parts) == 1:
        parts.append(0)
    if len(parts) != 2 or any(part < 0 for part in parts):
        return None
    return tuple(parts)


def format_schema_version(version):
    return ".".join(str(part) for part in version)


def migrate_config(new_install):
    """Bring the config up to CONFIG_SCHEMA_VERSION. Each step saves only the keys it changes."""
    current = format_schema_version(CONFIG_SCHEMA_VERSION)
    if new_install:
        config_write_one("carvera", "tutorial_completed", "0")
        config_write_one("carvera", CONFIG_SCHEMA_KEY, current)
        return

    stored_text = Config.get("carvera", CONFIG_SCHEMA_KEY, fallback="")
    stored = parse_schema_version(stored_text) or LEGACY_SCHEMA_VERSION
    if stored[0] > CONFIG_SCHEMA_VERSION[0]:
        logger.warning(
            f"Config schema version {stored_text} has a newer major version than this app "
            f"supports ({current}); skipping config migrations."
        )
        return

    # Run the step for every major version newer than the stored one, oldest
    # first, so an old config is upgraded one major version at a time. The
    # version is saved after each step, so an interrupted upgrade resumes from
    # the last step that finished.
    for major, step in CONFIG_MIGRATIONS:
        if stored[0] < major:
            step()
            stored = (major, 0)
            config_write_one("carvera", CONFIG_SCHEMA_KEY, format_schema_version(stored))

    # Minor versions only add fields, so they need no step. Never lower a newer
    # minor version written by a later release of the same major version.
    if stored < CONFIG_SCHEMA_VERSION:
        config_write_one("carvera", CONFIG_SCHEMA_KEY, current)


def _migrate_to_v1():
    """Migrate configs from before the schema version existed (0.0) to 1.0."""
    normalize_bool_settings()

    had_jogging_while_running = Config.has_option("carvera", "allow_jogging_while_machine_running")
    if not Config.has_option("carvera", "allow_jogging_while_spindle_on"):
        migrate_spindle_on = had_jogging_while_running and Config.getboolean(
            "carvera", "allow_jogging_while_machine_running", fallback=False
        )
        config_write_one("carvera", "allow_jogging_while_spindle_on", "1" if migrate_spindle_on else "0")

    # Migrate legacy VID:PID:SERIAL stored in usb_device_id.
    legacy_id = Config.get("carvera", "usb_device_id", fallback="") or ""
    vid_pid, legacy_serial = Utils.parse_usb_device_id(legacy_id)
    if vid_pid and legacy_serial and legacy_id.count(":") >= 2:
        config_write_one("carvera", "usb_device_id", vid_pid)
        if not Config.get("carvera", "usb_serial", fallback=""):
            config_write_one("carvera", "usb_serial", legacy_serial)

    # Rename misspelled high_precision_reamining_time_estimate key.
    old_key = "high_precision_reamining_time_estimate"
    new_key = "high_precision_remaining_time_estimate"
    if Config.has_option("carvera", old_key):
        if not Config.has_option("carvera", new_key):
            config_write_one("carvera", new_key, Config.get("carvera", old_key))
        config_remove_one("carvera", old_key)

    # Existing users already know the workflow, so they skip the tour.
    if not Config.has_option("carvera", "tutorial_completed"):
        config_write_one("carvera", "tutorial_completed", "1")


# One migration step per major schema version, oldest first. For a major bump,
# add a _migrate_to_vN() function, append (N, _migrate_to_vN) here and set
# CONFIG_SCHEMA_VERSION to (N, 0). Never edit an earlier step.
CONFIG_MIGRATIONS = ((1, _migrate_to_v1),)


def load_constants():
    Window.softinput_mode = "below_target"

    _device = None
    _baud = None

    global SHORT_LOAD_TIMEOUT
    global WIFI_LOAD_TIMEOUT
    global HEARTBEAT_TIMEOUT
    global MAX_TOUCH_INTERVAL
    global GCODE_VIEW_SPEED
    global LOAD_INTERVAL
    global MAX_LOAD_LINES
    global BLOCK_SIZE
    global BLOCK_HEADER_SIZE

    SHORT_LOAD_TIMEOUT = 3  # s
    WIFI_LOAD_TIMEOUT = 30  # s
    # Several status polls (STREAM_POLL is 0.2s). blink_state samples every
    # 0.5s, so one late reply must not flip the status label.
    HEARTBEAT_TIMEOUT = 1.5
    MAX_TOUCH_INTERVAL = 0.15
    GCODE_VIEW_SPEED = 1

    LOAD_INTERVAL = 10000  # must be divisible by MAX_LOAD_LINES
    MAX_LOAD_LINES = 10000

    # 定义块大小
    BLOCK_SIZE = 4096
    BLOCK_HEADER_SIZE = 4


def main():
    langname = Config.get("carvera", "language", fallback=None)
    translation.init(langname)

    # load the global constants
    load_constants()

    # Language translation needs to be globally accessible
    global HALT_REASON

    new_install = not Config.has_section("carvera")
    if new_install:
        Config.add_section("carvera")
    apply_kivy_config()
    migrate_config(new_install)
    load_app_configs()

    HALT_REASON = load_halt_translations(tr)

    base_path = app_base_path()
    register_fonts()
    register_images(base_path)

    # Make it global to be able to access it from native APIs
    global global_app
    global_app = MakeraApp()
    global_app.run()


if __name__ == "__main__":
    main()
