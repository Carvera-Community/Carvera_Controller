#!/usr/bin/python


import logging
import math
import re
import sys
import threading
import time
import webbrowser
from decimal import Decimal

logger = logging.getLogger(__name__)

try:
    from Queue import *
except ImportError:
    from queue import *

from functools import partial

from . import Utils
from .CNC import CMDPAT, CNC, LASER_TOOL_NUMBER, PARENPAT, SEMIPAT, ZPROBE_TOOL_NUMBER
from .cnc_session import bind_cnc_vars
from .protocols import MessageKind, ProtocolSession
from .ui.tutorial.session import blocks_machine_io, demo_is_active
from .USBBulkStream import USBBulkStream, is_usb_bulk_address
from .USBStream import USBStream
from .WIFIStream import WIFIStream

try:
    from kivy.app import App
    from kivy.clock import Clock
except ImportError:
    # Fallback if kivy is not available (e.g., during testing)
    Clock = None
    App = None

STREAM_POLL = 0.2  # s
DIAGNOSE_POLL = 0.5  # s
# If firmware never acks a Ctrl+Y with ^Y, allow a new $J -c after this.
CONTINUOUS_JOG_STOP_TIMEOUT = 2.0  # s
# Probe an idle transport on this cadence. A tight send loop must not ioctl every spin.
LINK_CHECK_INTERVAL = 0.5  # s
RX_BUFFER_SIZE = 128

GPAT = re.compile(r"[A-Za-z]\s*[-+]?\d+.*")
FEEDPAT = re.compile(r"^(.*)[fF](\d+\.?\d+)(.*)$")

STATUSPAT = re.compile(
    r"^<(\w*?),MPos:([+\-]?\d*\.\d*),([+\-]?\d*\.\d*),([+\-]?\d*\.\d*),WPos:([+\-]?\d*\.\d*),([+\-]?\d*\.\d*),([+\-]?\d*\.\d*),?(.*)>$"
)
POSPAT = re.compile(r"^\[(...):([+\-]?\d*\.\d*),([+\-]?\d*\.\d*),([+\-]?\d*\.\d*):?(\d*)\]$")
TLOPAT = re.compile(r"^\[(...):([+\-]?\d*\.\d*)\]$")
DOLLARPAT = re.compile(r"^\[G\d* .*\]$")
SPLITPAT = re.compile(r"[:,]")
VARPAT = re.compile(r"^\$(\d+)=(\d*\.?\d*) *\(?.*")


WIKI = "https://github.com/vlachoudis/bCNC/wiki"

CONNECTED = "Wait"
NOT_CONNECTED = "N/A"

STATECOLORDEF = (155 / 255, 155 / 255, 155 / 255, 1)  # Default color for unknown types or not connected
STATECOLOR = {
    "Idle": (52 / 255, 152 / 255, 219 / 255, 1),
    "Run": (34 / 255, 153 / 255, 84 / 255, 1),
    "Tool": (34 / 255, 153 / 255, 84 / 255, 1),
    "Alarm": (231 / 255, 76 / 255, 60 / 255, 1),
    "Home": (247 / 255, 220 / 255, 111 / 255, 1),
    "Hold": (34 / 255, 153 / 255, 84 / 255, 1),
    "Wait": (247 / 255, 220 / 255, 111 / 255, 1),
    "Disable": (100 / 255, 100 / 255, 100 / 255, 1),
    "Sleep": (220 / 255, 220 / 255, 220 / 255, 1),
    "Pause": (52 / 255, 152 / 255, 219 / 255, 1),
    NOT_CONNECTED: (155 / 255, 155 / 255, 155 / 255, 1),
}

LOAD_DIR = 1
LOAD_RM = 2
LOAD_MV = 3
LOAD_MKDIR = 4
LOAD_WIFI = 7
LOAD_CONN_WIFI = 8

SEND_FILE = 1


CONN_USB = 0
CONN_WIFI = 1


# ==============================================================================
# Controller class
# ==============================================================================
class Controller:
    MSG_NORMAL = 0
    MSG_ERROR = 1
    MSG_INTERIOR = 2

    JOG_MODE_STEP = 0
    JOG_MODE_CONTINUOUS = 1

    stop = threading.Event()
    usb_stream = None
    usb_bulk_stream = None
    wifi_stream = None
    stream = None
    modem = None
    connection_type = CONN_WIFI

    def __init__(self, cnc, callback, log_sent_receive=False):
        self.usb_stream = USBStream(log_sent_receive)
        self.usb_bulk_stream = USBBulkStream(log_sent_receive)
        self.wifi_stream = WIFIStream(log_sent_receive)

        # Reconnection properties
        self.reconnect_enabled = True
        self.reconnect_wait_time = 10
        self.reconnect_attempts = 3
        self.reconnect_countdown = 0
        self.reconnect_timer = None
        self.reconnect_callback = None
        self.cancel_reconnect_callback = None
        self._manual_disconnect = False

        # Global variables
        self.history = []
        self._historyPos = None

        # CNC.loadConfig(Utils.config)
        self.cnc = cnc

        self.execCallback = callback

        self.log = Queue()  # Log queue returned from GRBL
        self.queue = Queue()  # Command queue to be send to GRBL
        self.load_buffer = Queue()
        self.load_buffer_size = 0
        self.total_buffer_size = 0

        self.loadNUM = 0
        self.loadEOF = False
        self.loadERR = False
        self.loadCANCEL = False
        self.loadCANCELSENT = False

        self.sendNUM = 0
        self.sendEOF = False
        self.sendCANCEL = False

        self.thread = None
        # One event per connection. The class-level Event would stop every session.
        self.stop = threading.Event()

        self.posUpdate = False  # Update position
        self.diagnoseUpdate = False
        self._probeUpdate = False  # Update probe
        self._gUpdate = False  # Update $G
        self._update = None  # Generic update

        self.cleanAfter = False
        self._runLines = 0
        self._quit = 0  # Quit counter to exit program
        self._stop = False  # Raise to stop current run
        self._pause = False  # machine is on Hold
        self._alarm = True  # Display alarm message if true

        self._baud_upgrade_attempted = False
        self._baud_switch_in_progress = False
        self._refresh_heartbeat = False
        # True from open() start until streamIO is running (hides half-open links from heartbeat).
        self._connecting = False
        # Epoch seconds; while time.time() < this, heartbeat will not drop the link.
        # Used after USB DTR reset while the machine is still booting.
        self._heartbeat_grace_until = 0.0
        # True while streamIO is idle (paused / no stream); used to sync baud switch.
        self._stream_io_parked = True

        self._msg = None
        self._sumcline = 0
        self._lastFeed = 0
        self._newFeed = 0

        self._onStart = ""
        self._onStop = ""

        self.paused = False
        self.pausing = False

        self.diagnosing = False

        self.is_community_firmware = False
        self.wcs_table = {}  # last "get wcs" values: {"G54": [x, y, z, a, b, rotation], ...}
        self.wcs_table_callback = None
        self._session_lights_applied = False

        # Connection-scoped comms protocol (detect on open; follows M485 switches)
        self.comms = ProtocolSession(on_change=self._on_comms_protocol_changed)

        # Jog related variables
        self.jog_mode = Controller.JOG_MODE_STEP
        self.jog_speed = 10000  # mm/min. A value of 0 here would suggest to use last used feed
        self.continuous_jog_active = False
        # Set on Ctrl+Y until firmware acks (^Y). Suppresses keepalives and
        # blocks a new $J -c until the previous jog has stopped, or the stop
        # request is older than CONTINUOUS_JOG_STOP_TIMEOUT.
        self._continuous_jog_stop_requested_at = 0.0

    @property
    def protocol_ready(self):
        return self.comms.ready

    def _on_comms_protocol_changed(self, name, uses_framed_transfer):
        """Keep transports' file-transfer mode aligned with the comms session."""
        if self.usb_stream is not None:
            self.usb_stream.uses_framed_transfer = uses_framed_transfer
        if self.usb_bulk_stream is not None:
            self.usb_bulk_stream.uses_framed_transfer = uses_framed_transfer
        if self.wifi_stream is not None:
            self.wifi_stream.uses_framed_transfer = uses_framed_transfer
        if self.comms.ready:
            self.log.put((self.MSG_NORMAL, f"Using {name} communication protocol"))

    # ----------------------------------------------------------------------
    def quit(self, event=None):
        pass

    # ----------------------------------------------------------------------
    def loadConfig(self):
        pass

    # ----------------------------------------------------------------------
    def saveConfig(self):
        pass

    # ----------------------------------------------------------------------
    # Execute a line as gcode if pattern matches
    # @return True on success
    # False otherwise
    # ----------------------------------------------------------------------
    def executeGcode(self, line):
        if isinstance(line, tuple) or line[0] in ("$", "!", "~", "?", "(", "@") or GPAT.match(line):
            self.sendGCode(line)
            return True
        return False

    # ----------------------------------------------------------------------
    # Execute a single command
    # ----------------------------------------------------------------------
    def executeCommand(self, line):
        # if self.sio_status != False or self.sio_diagnose != False:      #wait for the ? or * command
        #    time.sleep(0.5)
        if blocks_machine_io(self.stream):
            return
        if self.stream and line:
            try:
                if isinstance(line, str) and not line.endswith("\n"):
                    line += "\n"
                # Soft `reset` over USB leaves the board powered (zombie state).
                if isinstance(line, str) and self.connection_type == CONN_USB and line.lower().startswith("reset"):
                    self._notify_usb_reset_blocked()
                    return
                payload = line.encode() if isinstance(line, str) else line
                self.stream.send(self.comms.encode_command(payload))
                if self.execCallback:
                    display = line if isinstance(line, str) else line.decode(errors="ignore")
                    # Strip ".lz" suffix for display
                    if display.endswith(".lz\n"):
                        new_line = display[:-4] + "\n"
                    else:
                        new_line = display
                    self.execCallback(new_line)
            except Exception:
                self.log.put((Controller.MSG_ERROR, str(sys.exc_info()[1])))

    def _notify_usb_reset_blocked(self):
        if App is None or Clock is None:
            return
        app = App.get_running_app()
        if app is None or getattr(app, "root", None) is None:
            return
        root = app.root
        if hasattr(root, "show_usb_reset_blocked_popup"):
            Clock.schedule_once(lambda dt: root.show_usb_reset_blocked_popup(), 0)

    def executeRealtime(self, char):
        """Send a single-byte realtime control through the active protocol."""
        if blocks_machine_io(self.stream):
            return
        self.executeRealtimeSequence(char)

    def executeRealtimeSequence(self, *chars):
        """Send one or more realtime bytes in a single write.

        Smoothie continuous-jog keepalive is the digram ``?1``. Sending ``?`` and
        ``1`` as separate writes races with other commands and leaves orphaned
        ``1`` bytes in the firmware command buffer (seen as ``111…$J …``).
        """
        if blocks_machine_io(self.stream):
            return
        if not self.stream or not chars:
            return
        try:
            payload = bytearray()
            for char in chars:
                if isinstance(char, (bytes, bytearray)):
                    char = char[0]
                payload.extend(self.comms.encode_realtime(int(char)))
            self.stream.send(bytes(payload))
        except Exception:
            self.log.put((Controller.MSG_ERROR, str(sys.exc_info()[1])))

    def executeFileCommand(self, line):
        """Send an upload/download initiation command through the active protocol."""
        if self.stream and line:
            try:
                if isinstance(line, str) and not line.endswith("\n"):
                    line += "\n"
                payload = line.encode() if isinstance(line, str) else line
                self.stream.send(self.comms.encode_file_command(payload))
                if self.execCallback:
                    display = line if isinstance(line, str) else line.decode(errors="ignore")
                    if display.endswith(".lz\n"):
                        new_line = display[:-4] + "\n"
                    else:
                        new_line = display
                    self.execCallback(new_line)
            except Exception:
                self.log.put((Controller.MSG_ERROR, str(sys.exc_info()[1])))

    # ----------------------------------------------------------------------
    def wcsOrigin(self, name):
        """
        Origin (machine X, Y) and rotation of a WCS: the active one from the machine status, another
        one from the table read with "get wcs". None while the table does not have it yet.
        """
        if name == CNC.wcs_names[self._vars()["active_coord_system"]]:
            return self._vars()["wcox"], self._vars()["wcoy"], self._vars()["rotation_angle"]
        if name in self.wcs_table:
            x, y, _z, _a, _b, rotation = self.wcs_table[name]
            return x, y, rotation
        return None

    def programStartWCS(self):
        """The WCS the loaded program selects before its first move, None when it moves before."""
        return next(iter(self.cnc.wcs_extents), None)

    def startWCSOrigin(self):
        """
        Name, origin (machine X, Y) and rotation of the WCS a job starts in: the one the loaded
        program selects before its first move, else the active one. While "get wcs" has not read
        another one yet, the active WCS is returned.
        """
        active = CNC.wcs_names[self._vars()["active_coord_system"]]
        name = self.programStartWCS() or active
        origin = self.wcsOrigin(name)
        if origin is None:
            return active, *self.wcsOrigin(active)
        return name, *origin

    def programWCS(self):
        """The WCS of the loaded program with the extents of their feed moves, see CNC.programWCS."""
        return self.cnc.programWCS(self.startWCSOrigin()[0])

    def startArea(self):
        """
        The WCS the loaded program starts in and the area its job starts on:

        - "start": the start WCS, the first one of the program
        - "start_origin": (machine x, machine y, rotation) of the start WCS
        - "start_extents": [xmin, xmax, ymin, ymax] of the feed moves the start WCS stands for, None
          when there are none
        - "follower": the WCS the start WCS only probes the part for, see below, else None
        - "set_in_job": the WCS that get their origin from probing in the job, see below
        - "margins": [(name, [xmin, xmax, ymin, ymax])], the scan margin of each WCS with feed moves
          in its own coordinates, in program order
        - "area", "area_origin": [xmin, xmax, ymin, ymax] the job starts on and the origin it is
          placed with, (machine x, machine y, rotation)
        - "probe_wcs", "probe_origin": the WCS Z probe and leveling run in, the one that cuts the
          area, and its current origin
        - "path_origin": (machine x, machine y) of the path origin of that area

        A WCS that an M468 in another WCS writes before it has feed moves has no scan margin, its
        origin now is not the one it cuts with. A start WCS without feed moves that writes the first
        WCS with feed moves after it only probes the part for it: it stands for the feed moves of
        that follower, with its own current origin, and Z probe and leveling run in the follower,
        which uses them. For any other start WCS without feed moves, Z probe and leveling run in the
        first WCS with feed moves and a known origin, on its area.

        None for rotary jobs and programs without feed moves, which work from the program extents
        in the active WCS as before.
        """
        if self.cnc.has_4axis:
            return None
        start, start_x, start_y, start_rotation = self.startWCSOrigin()
        program_wcs = self.cnc.programWCS(start)
        if not any(extents for _name, extents in program_wcs):
            return None
        start_origin = (start_x, start_y, start_rotation)
        names = [name for name, _extents in program_wcs]
        extents_of = dict(program_wcs)
        writes = self.cnc.programWCSWrites(start)
        set_in_job = {name for _writer, name in writes}

        # the start WCS is the active one while "get wcs" has not read the one of the program yet
        start_extents = extents_of.get(start)
        # the first WCS after the start WCS that cuts
        later = names[names.index(start) + 1 :] if start in names else []
        following = next((name for name in later if extents_of[name]), None)
        follower = None
        if start_extents is None and (start, following) in writes:
            follower = following
            start_extents = extents_of[start] = extents_of[follower]

        # no scan margin where the origin comes from the job, the start WCS scans the area of the follower
        margins = [
            (name, extents_of[name])
            for name in names
            if extents_of[name] is not None and (name == start or name not in set_in_job)
        ]

        # the area Z probe and leveling cover and the origin it is placed with
        area, area_origin = start_extents, start_origin
        probe_wcs, probe_origin = start, start_origin
        if follower is not None and self.wcsOrigin(follower) is not None:
            # the Z probe is for the follower, which cuts the area the start WCS probes for it
            probe_wcs, probe_origin = follower, self.wcsOrigin(follower)
        if area is None:
            for name, extents in program_wcs:
                origin = self.wcsOrigin(name)
                if extents and name not in set_in_job and origin is not None:
                    area, area_origin = extents, origin
                    probe_wcs, probe_origin = name, origin
                    break
        if area is None:
            # nothing better known: the program extents as before
            area = [self._vars()["xmin"], self._vars()["xmax"], self._vars()["ymin"], self._vars()["ymax"]]

        return {
            "start": start,
            "start_origin": start_origin,
            "start_extents": start_extents,
            "follower": follower,
            "set_in_job": set_in_job,
            "margins": margins,
            "area": area,
            "area_origin": area_origin,
            "probe_wcs": probe_wcs,
            "probe_origin": probe_origin,
            "path_origin": CNC.wcsToMachine(area_origin, area[0], area[2]),
        }

    def autoProbePlan(self, config):
        """
        What M495 does before the loaded program: startArea() and

        - "path": (x, y), M495 X and Y in the probe WCS: the leveling start corner, else the path
          origin of the area
        - "zprobe": (x, y), the Z probe point in the probe WCS, the path origin of the area or the
          origin of the probe WCS plus the configured offset
        - "leveling": (machine x, machine y, size x, size y). G32 probes along the machine axes, so
          the grid covers the machine XY box around the area, less the leveling offsets.
        - "outside": the tool is not over the area, so M495 goes to its path origin first

        Z probe and leveling run in the probe WCS, the scan margin goes around the feed moves of each
        WCS. None for rotary jobs and programs without feed moves: M495 then works from the program
        extents in the active WCS as before.
        """
        plan = self.startArea()
        if plan is None:
            return None
        area, area_origin, probe_origin = plan["area"], plan["area_origin"], plan["probe_origin"]
        # the machine position, unlike the work position, does not depend on the active WCS
        tool_x, tool_y = CNC.machineToWCS(area_origin, self._vars()["mx"], self._vars()["my"])
        outside = not (area[0] <= tool_x <= area[1] and area[2] <= tool_y <= area[3])
        corners = [CNC.wcsToMachine(area_origin, x, y) for x in area[:2] for y in area[2:]]
        leveling = config["leveling"]
        level_x = min(x for x, _y in corners) + leveling["xn_offset"]
        level_y = min(y for _x, y in corners) + leveling["yn_offset"]
        level_size_x = max(x for x, _y in corners) - leveling["xp_offset"] - level_x
        level_size_y = max(y for _x, y in corners) - leveling["yp_offset"] - level_y

        def in_probe_wcs(x, y):
            # the area is placed with its origin, M495 runs in the probe WCS
            if probe_origin == area_origin:
                return x, y
            return CNC.machineToWCS(probe_origin, *CNC.wcsToMachine(area_origin, x, y))

        zprobe = config["zprobe"]
        if zprobe["origin"] == 1:
            zprobe_xy = in_probe_wcs(zprobe["x_offset"], zprobe["y_offset"])
        else:
            zprobe_xy = in_probe_wcs(area[0] + zprobe["x_offset"], area[2] + zprobe["y_offset"])

        if leveling["active"]:
            path = CNC.machineToWCS(probe_origin, level_x, level_y)
        else:
            path = in_probe_wcs(area[0], area[2])

        plan.update(
            path=path,
            zprobe=zprobe_xy,
            leveling=(level_x, level_y, level_size_x, level_size_y),
            outside=outside,
        )
        return plan

    def autoCommand(
        self,
        margin=False,
        zprobe=False,
        zprobe_abs=False,
        leveling=False,
        goto_origin=False,
        z_probe_offset_x=0,
        z_probe_offset_y=0,
        i=3,
        j=3,
        h=5,
        buffer=False,
        auto_level_offsets=None,
        upcoming_tool=0,
        plan=None,
        pcb_job=None,
        pcb_adaptive=False,
    ):
        """
        plan: the M495 moves per WCS from autoProbePlan(). Without it, M495 works from the
        program extents in the active WCS.
        """
        pcb_options = f"Q{pcb_job}U{3 if pcb_adaptive else 2}" if pcb_job and leveling else ""
        if plan is not None:
            # also without any of them, the plan selects its start WCS
            self._autoCommandPlan(
                margin, zprobe, leveling, goto_origin, i, j, h, buffer, upcoming_tool, plan, pcb_options
            )
            return
        if not (margin or zprobe or leveling or goto_origin):
            return
        if auto_level_offsets is None:
            auto_level_offsets = [0, 0, 0, 0]
        if (
            abs(self._vars()["xmin"]) > self._vars()["worksize_x"]
            or abs(self._vars()["ymin"]) > self._vars()["worksize_y"]
        ):
            return
        cmd = "M495 X%gY%g" % (self._vars()["xmin"], self._vars()["ymin"])
        if margin:
            cmd = cmd + "C%gD%g" % (self._vars()["xmax"], self._vars()["ymax"])
            if buffer:
                cmd = "buffer " + cmd
            self.executeCommand(
                cmd
            )  # run margin command. Has to be two seperate commands to offset the start of the autolevel process
        cmd = "M495 X%gY%g" % (
            self._vars()["xmin"] + auto_level_offsets[0],
            self._vars()["ymin"] + auto_level_offsets[2],
        )  # reinitialize command with any autolevel offsets
        if zprobe:
            if zprobe_abs:
                cmd = "M495 X%gY%g" % (self._vars()["xmin"], self._vars()["ymin"])  # reset command for 4th axis
                cmd = cmd + "O0"
            else:
                cmd = cmd + "O%gF%g" % (z_probe_offset_x, z_probe_offset_y)
        if leveling:
            cmd = cmd + "A%gB%gI%dJ%dH%d" % (
                self._vars()["xmax"] - (self._vars()["xmin"] + auto_level_offsets[1] + auto_level_offsets[0]),
                self._vars()["ymax"] - (self._vars()["ymin"] + auto_level_offsets[3] + auto_level_offsets[2]),
                i,
                j,
                h,
            )
            cmd += pcb_options
        if goto_origin:
            cmd = cmd + "P1"
            # Include the first tool number so firmware can do tool change/TLO before going to origin
            if upcoming_tool > 0:
                cmd = cmd + "T%d" % upcoming_tool
        cmd = cmd + "\n"
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def _autoCommandPlan(
        self, margin, zprobe, leveling, goto_origin, i, j, h, buffer, upcoming_tool, plan, pcb_options
    ):
        start, probe_wcs = plan["start"], plan["probe_wcs"]
        if not buffer:
            # Sent directly, M495 runs in the background while the firmware takes the next M495 or WCS
            # change at once, which would cut into it; only a played file waits for buffered ones. So
            # all in the probe WCS, which stays active: the scan margin of the area Z probe and
            # leveling cover.
            self.executeCommand(probe_wcs)
            if margin:
                # + 0.0 writes a rounded -0.0 as 0
                xmin, xmax, ymin, ymax = (round(value, 4) + 0.0 for value in self.marginBox(plan))
                self.executeCommand("M495 X%gY%gC%gD%g" % (xmin, ymin, xmax, ymax))
            if zprobe or leveling or goto_origin:
                self.executeCommand(
                    self._m495Command(zprobe, leveling, goto_origin, i, j, h, upcoming_tool, plan, pcb_options)
                )
            return
        prefix = "buffer "
        if margin:
            # one scan per WCS in its own coordinates, M495 runs in the active WCS
            for name, (xmin, xmax, ymin, ymax) in plan["margins"]:
                self.executeCommand(prefix + name)
                self.executeCommand(prefix + "M495 X%gY%gC%gD%g" % (xmin, ymin, xmax, ymax))
        # the plan is in its start WCS, which may differ from the one apply() selected while "get wcs"
        # had not read it yet
        if not (zprobe or leveling or goto_origin):
            self.executeCommand(prefix + start)
            return
        # M495 stores the Z probe in the active WCS
        self.executeCommand(prefix + probe_wcs)
        self.executeCommand(
            prefix + self._m495Command(zprobe, leveling, goto_origin, i, j, h, upcoming_tool, plan, pcb_options)
        )
        if probe_wcs != start:
            # the job starts in its start WCS
            self.executeCommand(prefix + start)

    @staticmethod
    def marginBox(plan):
        """
        The scan margin of the area Z probe and leveling cover, in the probe WCS of the plan:
        [xmin, xmax, ymin, ymax].
        """
        xmin, xmax, ymin, ymax = plan["area"]
        if plan["area_origin"] == plan["probe_origin"]:
            return [xmin, xmax, ymin, ymax]
        # the area is placed with its origin, the box around it in the probe WCS
        points = [
            CNC.machineToWCS(plan["probe_origin"], *CNC.wcsToMachine(plan["area_origin"], x, y))
            for x in (xmin, xmax)
            for y in (ymin, ymax)
        ]
        return [
            min(x for x, _y in points),
            max(x for x, _y in points),
            min(y for _x, y in points),
            max(y for _x, y in points),
        ]

    def _m495Command(self, zprobe, leveling, goto_origin, i, j, h, upcoming_tool, plan, pcb_options=""):
        """The M495 for Z probe, leveling and the go to path origin of a plan, in its probe WCS."""
        # rounded, so that %g never writes an exponent from a rotation, its e would be read as a word
        path_x, path_y = round(plan["path"][0], 4), round(plan["path"][1], 4)
        cmd = "M495 X%gY%g" % (path_x, path_y)
        if zprobe:
            # M495 probes at X + O, Y + F
            cmd = cmd + "O%gF%g" % (round(plan["zprobe"][0] - path_x, 4), round(plan["zprobe"][1] - path_y, 4))
        if leveling:
            cmd = cmd + "A%gB%gI%dJ%dH%d" % (round(plan["leveling"][2], 4), round(plan["leveling"][3], 4), i, j, h)
            cmd += pcb_options
        if goto_origin:
            cmd = cmd + "P1"
            # Include the first tool number so firmware can do tool change/TLO before going to origin
            if upcoming_tool > 0:
                cmd = cmd + "T%d" % upcoming_tool
        return cmd + "\n"

    def xyzProbe(self, height=9.0, diameter=3.175, buffer=False):
        cmd = "M495.3 H%g D%g" % (height, diameter)
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def pairWP(self):
        self.executeCommand("M471")

    def syncTime(self, *args):
        self.executeCommand("time " + str(Utils.local_unix_time()))

    def queryTime(self, *args):
        self.executeCommand("time")

    def queryVersion(self, *args):
        self.executeCommand("version")

    def queryModel(self, *args):
        self.executeCommand("model")

    def queryFtype(self, *args):
        self.executeCommand("ftype")

    # # ----------------------------------------------------------------------
    # def zProbeCommand(self, c=0, d=0, buffer=False):
    #     cmd = "M494 X%gY%gC%gD%g\n" % (CNC.vars['xmin'], CNC.vars['ymin'], c, d)
    #     if buffer:
    #         cmd = "buffer " + cmd
    #     self.executeCommand(cmd)

    # def autoLevelCommand(self, i=3, j=3, buffer=False):
    #     cmd = "M495 X%gY%gA%gB%gI%dJ%d\n" % (CNC.vars['xmin'], CNC.vars['ymin'], CNC.vars['xmax'] - CNC.vars['xmin'], CNC.vars['ymax'] - CNC.vars['ymin'], i, j)
    #     if buffer:
    #         cmd = "buffer " + cmd
    #     self.executeCommand(cmd)

    # def probeLevelCommand(self, i=3, j=3, buffer=False):
    #     cmd = "M496 X%gY%gA%gB%gI%dJ%d\n" % (CNC.vars['xmin'], CNC.vars['ymin'], CNC.vars['xmax'] - CNC.vars['xmin'], CNC.vars['ymax'] - CNC.vars['ymin'], i, j)
    #     if buffer:
    #         cmd = "buffer " + cmd
    #     self.executeCommand(cmd)

    def liftToClearance(self, buffer=False):
        # only Z to coordinate.clearance_z (machine coordinates); XY stays where it is
        cmd = "G90 G53 G0 Z%g\n" % self._vars()["clearance_z"]
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def gotoClearance(self, buffer=False):
        cmd = "M496.1\n"
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def gotoWorkOrigin(self, buffer=False):
        cmd = "M496.2\n"
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def gotoAnchor1(self, buffer=False):
        cmd = "M496.3\n"
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def gotoAnchor2(self, buffer=False):
        cmd = "M496.4\n"
        if buffer:
            cmd = "buffer " + cmd
        self.executeCommand(cmd)

    def gotoPathOrigin(self, buffer=False):
        x, y = self._vars()["xmin"], self._vars()["ymin"]
        area = self.startArea()
        if area is not None:
            # the path origin the job starts at, given in the active WCS M496.5 moves in
            active = CNC.wcs_names[self._vars()["active_coord_system"]]
            x, y = CNC.machineToWCS(self.wcsOrigin(active), *area["path_origin"])
            x, y = round(x, 4), round(y, 4)
        if abs(x) <= self._vars()["worksize_x"] and abs(y) <= self._vars()["worksize_y"]:
            cmd = "M496.5 X%gY%g\n" % (x, y)
            if buffer:
                cmd = "buffer " + cmd
            self.executeCommand(cmd)

    def gotoPosition(self, position, buffer=False):
        """Legacy method to route to appropriate goto method based on position string"""
        if position is None:
            return
        if position == "Clearance":
            self.gotoClearance(buffer)
        elif position == "Work Origin":
            self.gotoWorkOrigin(buffer)
        elif position == "Anchor1":
            self.gotoAnchor1(buffer)
        elif position == "Anchor2":
            self.gotoAnchor2(buffer)
        elif position == "Path Origin":
            self.gotoPathOrigin(buffer)

    def reset(self):
        self.executeCommand("reset\n")

    def change(self):
        machine = self._machine()
        if machine is not None and machine.has_atc:
            self.executeCommand("M490.4\n")
        else:
            self.executeCommand("M490.2\n")

    def _instant_feed_override(self, machine) -> bool:
        if machine is not None and hasattr(machine, "instantFSoverride"):
            return bool(machine.instantFSoverride)
        app = App.get_running_app()
        root = getattr(app, "root", None) if app is not None else None
        return bool(getattr(root, "instantFSoverride", False))

    def _machine(self):
        """Connection this controller serves, or the one on screen."""
        session = getattr(self, "session", None)
        if isinstance(getattr(session, "_cnc_vars", None), dict):
            return session
        app = App.get_running_app()
        if app is None:
            return None
        visible = getattr(app, "session", None)
        if isinstance(getattr(visible, "_cnc_vars", None), dict):
            return visible
        return None

    def setFeedScale(self, scale):
        machine = self._machine()
        if (
            machine is not None
            and machine.is_community_firmware
            and machine.fw_version_digitized >= Utils.digitize_v("2.1.0")
            and self._instant_feed_override(machine)
        ):
            self.executeCommand("$F S%d\n" % (scale))
            return
        self.executeCommand("M220 S%d\n" % (scale))

    def setLaserScale(self, scale):
        self.executeCommand("M325 S%d\n" % (scale))

    def setSpindleScale(self, scale):
        machine = self._machine()
        if (
            machine is not None
            and machine.is_community_firmware
            and machine.fw_version_digitized >= Utils.digitize_v("2.1.0")
            and self._instant_feed_override(machine)
        ):
            self.executeCommand("$O S%d\n" % (scale))
            return
        self.executeCommand("M223 S%d\n" % (scale))

    def clearAutoLeveling(self):
        self.executeCommand("M370\n")

    def setSpindleSwitch(self, switch, rpm=None):
        if switch and rpm is not None:
            cmd = f"M3 S{int(rpm)}\n"
        elif switch and rpm is None:
            cmd = "M3\n"
        else:
            cmd = "M5\n"
        self.executeCommand(cmd)

    def setVacuumPower(self, power=0):
        if power > 0:
            self.executeCommand("M801 S%d\n" % (power))
        else:
            self.executeCommand("M802\n")

    def setSpindlefanPower(self, power=0):
        if power > 0:
            self.executeCommand("M811 S%d\n" % (power))
        else:
            self.executeCommand("M812\n")

    def setLaserPower(self, power=0):
        if power > 0:
            self.executeCommand("M3 S%g\n" % (power * 1.0 / 100))
        else:
            self.executeCommand("M5\n")

    def setLightSwitch(self, switch):
        if switch:
            self.executeCommand("M821\n")
        else:
            self.executeCommand("M822\n")

    def _auto_lights_enabled(self):
        if App is None:
            return False
        try:
            from kivy.config import Config

            return Config.getboolean("carvera", "auto_lights_on_connect", fallback=False)
        except Exception:
            return False

    def apply_session_lights(self, turn_on, *, enabled=None):
        """Turn enclosure light on at connect or off before disconnect."""
        if turn_on and self._session_lights_applied:
            return
        if enabled is None:
            enabled = self._auto_lights_enabled()
        if not enabled:
            # Remember that this session already decided, so connect is not retried.
            if turn_on:
                self._session_lights_applied = True
            return
        if self.stream is None:
            return
        self.setLightSwitch(turn_on)
        self._session_lights_applied = turn_on

    def setExternalControl(self, pwm=100):
        if pwm > 0:
            self.executeCommand("M851 S%g\n" % (pwm))
        else:
            self.executeCommand("M852\n")

    def setToolSensorSwitch(self, switch):
        if switch:
            self.executeCommand("M831\n")
        else:
            self.executeCommand("M832\n")

    def setAirSwitch(self, switch):
        if switch:
            self.executeCommand("M7\n")
        else:
            self.executeCommand("M9\n")

    def setPWChargeSwitch(self, switch):
        if switch:
            self.executeCommand("M841\n")
        else:
            self.executeCommand("M842\n")

    def setVacuumMode(self, mode):
        if mode:
            self.executeCommand("M331\n")
        else:
            self.executeCommand("M332\n")

    def setExtOutMode(self, mode):
        if mode:
            self.executeCommand("M331.3\n")
        else:
            self.executeCommand("M332.3\n")

    def setAutoBlowMode(self, mode):
        self._vars()["autoblowmode"] = 1 if mode else 0
        if mode:
            self.executeCommand("M331.1\n")
        else:
            self.executeCommand("M332.1\n")

    def setAutoBedCleanMode(self, mode):
        self._vars()["autobedcleanmode"] = 1 if mode else 0
        if mode:
            self.executeCommand("M331.2\n")
        else:
            self.executeCommand("M332.2\n")

    def setIonizerMode(self, mode):
        self._vars()["ionizermode"] = 1 if mode else 0
        if mode:
            self.executeCommand("M331.4\n")
        else:
            self.executeCommand("M332.4\n")

    def setTimelapseRecord(self, mode):
        """Enable or disable auto timelapse recording on the Z1. Capture starts once the machine is running."""
        self._vars()["tl_requested"] = 1 if mode else 0
        if mode:
            self.executeCommand("M951\n")
        else:
            self.executeCommand("M952\n")

    def setLaserMode(self, mode):
        if mode:
            self.executeCommand("M321\n")
        else:
            self.executeCommand("M322\n")

    def setLaserTest(self, test):
        if test:
            self.executeCommand("M323\n")
        else:
            self.executeCommand("M324\n")

    def setConfigValue(self, key, value):
        if key and value:
            self.executeCommand("config-set sd %s %s\n" % (key, value))

    def dropToolCommand(self):
        self.executeCommand("M6T-1\n")

    def calibrateToolCommand(self):
        self.executeCommand("M491\n")

    def calibrate_tool_advanced_command(self, repeat_count=1, x_offset=0.0, y_offset=0.0):
        parts = ["M491"]
        if x_offset != 0:
            parts.append("X%g" % x_offset)
        if y_offset != 0:
            parts.append("Y%g" % y_offset)
        if repeat_count != 1:
            parts.append("R%d" % repeat_count)
        self.executeCommand(" ".join(parts) + "\n")

    def executeCommands(self, commands):
        """Send each command as its own line."""
        for command in commands:
            self.executeCommand("%s\n" % command)

    def clampToolCommand(self):
        self.executeCommand("M490.1\n")

    def unclampToolCommand(self):
        self.executeCommand("M490.2\n")

    def change_tool_command(self, tool):
        if tool == "e":
            self.executeCommand("M6T%d\n" % ZPROBE_TOOL_NUMBER)
        elif tool == "r":
            self.executeCommand("M6T%d\n" % LASER_TOOL_NUMBER)
        elif tool == "m":
            # custom tool number
            pass
        else:
            self.executeCommand("M6T%s\n" % tool)

    def set_tool_command(self, tool):
        if tool == "e":
            self.executeCommand("M493.2T%d\n" % ZPROBE_TOOL_NUMBER)
        elif tool == "r":
            self.executeCommand("M493.2T%d\n" % LASER_TOOL_NUMBER)
        elif tool == "m":
            # custom tool number
            pass
        elif tool == "y":
            self.executeCommand("M493.2T-1\n")
        else:
            self.executeCommand("M493.2T%s\n" % tool)

    def bufferChangeToolCommand(self, tool):
        self.executeCommand("buffer M6T%s\n" % tool)

    # ------------------------------------------------------------------------------
    # escape special characters
    # ------------------------------------------------------------------------------
    def escape(self, value):
        """Escape special characters for protocol transmission"""
        return value.replace("?", "\x02").replace("&", "\x03").replace("!", "\x04").replace("~", "\x05")

    def lsCommand(self, ls_dir):
        ls_command = "ls -e -s %s\n" % ls_dir.replace(" ", "\x01")
        if "\\" in ls_dir:
            ls_command = "ls -e -s %s\n" % "/".join(ls_dir.split("\\")).replace(" ", "\x01")
        self.executeCommand(self.escape(ls_command))

    def catCommand(self, filename):
        cat_command = "cat %s -e\n" % filename.replace(" ", "\x01")
        if "\\" in filename:
            cat_command = "cat %s -e\n" % "/".join(filename.split("\\")).replace(" ", "\x01")
        self.executeCommand(self.escape(cat_command))

    def rmCommand(self, filename):
        rm_command = "rm %s -e\n" % filename.replace(" ", "\x01")
        if "\\" in filename:
            rm_command = "rm %s -e\n" % "/".join(filename.split("\\")).replace(" ", "\x01")
        self.executeCommand(self.escape(rm_command))

    def mvCommand(self, file, newfile):
        mv_command = "mv %s %s -e\n" % (file.replace(" ", "\x01"), newfile.replace(" ", "\x01"))
        if "\\" in file or "\\" in newfile:
            mv_command = "mv %s %s -e\n" % (
                "/".join(file.split("\\")).replace(" ", "\x01"),
                "/".join(newfile.split("\\")).replace(" ", "\x01"),
            )
        self.executeCommand(self.escape(mv_command))

    def mkdirCommand(self, dirname):
        mkdir_command = "mkdir %s -e\n" % dirname.replace(" ", "\x01")
        if "\\" in dirname:
            mkdir_command = "mkdir %s -e\n" % "/".join(dirname.split("\\")).replace(" ", "\x01")
        self.executeCommand(self.escape(mkdir_command))

    def md5Command(self, filename):
        md5_command = "md5sum %s -e\n" % filename.replace(" ", "\x01")
        if "\\" in filename:
            md5_command = "md5sum %s -e\n" % "/".join(filename.split("\\")).replace(" ", "\x01")
        self.executeCommand(self.escape(md5_command))

    def loadWiFiCommand(self):
        self.executeCommand("wlan -e\n")

    def disconnectWiFiCommand(self):
        self.executeCommand("wlan -d disconnect\n")

    def connectWiFiCommand(self, ssid, password):
        wifi_command = "wlan %s %s -e\n" % (ssid.replace(" ", "\x01"), password.replace(" ", "\x01"))
        self.executeCommand(self.escape(wifi_command))

    def loadConfigCommand(self):
        self.executeCommand("config-get-all -e\n")

    def restoreConfigCommand(self):
        self.executeCommand("config-restore\n")

    def defaultConfigCommand(self):
        self.executeCommand("config-default\n")

    def uploadCommand(self, filename):
        upload_command = "upload %s\n" % filename.replace(" ", "\x01")
        if "\\" in filename:
            upload_command = "upload %s\n" % "/".join(filename.split("\\")).replace(" ", "\x01")
        self.executeFileCommand(self.escape(upload_command))

    def downloadCommand(self, filename):
        download_command = "download %s\n" % filename.replace(" ", "\x01")
        if "\\" in filename:
            download_command = "download %s\n" % "/".join(filename.split("\\")).replace(" ", "\x01")
        self.executeFileCommand(self.escape(download_command))

    def suspendCommand(self):
        self.executeCommand("suspend\n")

    def resumeCommand(self):
        self.executeCommand("resume\n")

    def playCommand(self, filename, has_ocodes=False, pcb_job=None):
        flag = " -O" if has_ocodes else ""
        if pcb_job:
            flag += f" -Q{pcb_job}"
        play_command = "play %s%s\n" % (filename.replace(" ", "\x01"), flag)
        if "\\" in filename:
            play_command = "play %s%s\n" % ("/".join(filename.split("\\")).replace(" ", "\x01"), flag)
        self.executeCommand(self.escape(play_command))

    def _binary_find_left(self, array, key):
        """
        Binary search to find the leftmost position where key could be inserted.
        Returns the index of the last element less than key, or -1 if key is smaller than all elements.
        """
        length = len(array)
        ans = length
        l = 0
        r = length - 1
        while l <= r:
            mid = (l + r) >> 1
            if array[mid] >= key:
                ans = mid
                r = mid - 1
            else:
                l = mid + 1
        return ans - 1

    def _get_line_position_from_gcode_viewer(self, line_number):
        """
        Get the X/Y/Z/A position for a specific line number from the loaded gcode file using GcodeViewer.

        Args:
            line_number: The line number (1-based) to get position for

        Returns:
            Tuple of (x, y, z, a) where x, y, z are floats and a is float or None.
            Returns (None, None, None, None) if position cannot be determined.
        """
        if App is None:
            return (None, None, None, None)

        try:
            machine = self._machine()
            viewer = getattr(machine, "gcode_viewer", None) if machine is not None else None
            if viewer is None:
                return (None, None, None, None)

            gcode_viewer = viewer

            # Check if gcode_viewer has the necessary data
            if not hasattr(gcode_viewer, "raw_linenumbers") or not gcode_viewer.raw_linenumbers:
                return (None, None, None, None)

            # Convert line_number to float for comparison (raw_linenumbers stores floats)
            line_num_float = float(line_number)

            # Find the vertex index for this line number using binary search
            left_pos = self._binary_find_left(gcode_viewer.raw_linenumbers, line_num_float)

            # Find the rightmost position with the same line number
            right_pos = left_pos
            while (
                right_pos < len(gcode_viewer.raw_linenumbers) - 1
                and gcode_viewer.raw_linenumbers[right_pos + 1] == line_num_float
            ):
                right_pos = right_pos + 1

            # Use the rightmost position (end of line) to get the final position
            vertex_idx = right_pos

            # Validate vertex index
            if vertex_idx < 0 or vertex_idx >= len(gcode_viewer.raw_linenumbers):
                return (None, None, None, None)

            # Get position from meshmanager (use raw_positions for unrotated G-code coordinates)
            if hasattr(gcode_viewer, "meshmanager") and gcode_viewer.meshmanager:
                # Use raw_positions array for unrotated G-code coordinates
                if hasattr(gcode_viewer.meshmanager, "raw_positions") and gcode_viewer.meshmanager.raw_positions:
                    pos_idx = vertex_idx * 3
                    if pos_idx + 2 < len(gcode_viewer.meshmanager.raw_positions):
                        x = gcode_viewer.meshmanager.raw_positions[pos_idx]
                        y = gcode_viewer.meshmanager.raw_positions[pos_idx + 1]
                        z = gcode_viewer.meshmanager.raw_positions[pos_idx + 2]

                        # Get angle if 4-axis
                        a = None
                        if (
                            hasattr(gcode_viewer.meshmanager, "angles_of_vertices")
                            and gcode_viewer.meshmanager.angles_of_vertices
                        ):
                            if vertex_idx < len(gcode_viewer.meshmanager.angles_of_vertices):
                                a = gcode_viewer.meshmanager.angles_of_vertices[vertex_idx]

                        return (x, y, z, a)
            else:
                # Fallback: use raw_positions array directly from gcode_viewer
                if hasattr(gcode_viewer, "raw_positions") and gcode_viewer.raw_positions:
                    pos_idx = vertex_idx * 3
                    if pos_idx + 2 < len(gcode_viewer.raw_positions):
                        x = gcode_viewer.raw_positions[pos_idx]
                        y = gcode_viewer.raw_positions[pos_idx + 1]
                        z = gcode_viewer.raw_positions[pos_idx + 2]

                        # Get angle if 4-axis
                        a = None
                        if hasattr(gcode_viewer, "angles_of_vertices") and gcode_viewer.angles_of_vertices:
                            if vertex_idx < len(gcode_viewer.angles_of_vertices):
                                a = gcode_viewer.angles_of_vertices[vertex_idx]

                        return (x, y, z, a)

            return (None, None, None, None)

        except Exception as e:
            logger.warning(f"Error getting line position from gcode_viewer for line {line_number}: {e}")
            return (None, None, None, None)

    def _find_m3_spindle_speed(self, lines, start_line):
        """
        Search backwards from start_line to find M3 commands and extract S (spindle speed) parameter.
        First checks the most recent M3 command, then searches backwards if no S parameter found.

        Args:
            lines: Gcode file lines (1-based line numbers index into this list)
            start_line: Line number to search backwards from (1-based)

        Returns:
            Spindle speed value as float, or None if not found
        """
        if not lines:
            return None

        try:
            # Ensure start_line is an integer
            try:
                start_line = int(start_line)
            except (ValueError, TypeError):
                logger.warning(f"Invalid start_line value: {start_line}")
                return None

            if start_line < 1 or start_line > len(lines):
                return None

            # First, find the most recent M3 command and check if it has S parameter.
            # Token matching normalizes zero-padded forms such as M03 without
            # confusing other M-codes such as M30.
            most_recent_m3_line = None
            for i in range(start_line - 2, -1, -1):
                has_m3, spindle_speed = self._m3_spindle_speed_from_line(lines[i])
                if has_m3:
                    most_recent_m3_line = i
                    if spindle_speed is not None:
                        return spindle_speed
                    # Found M3 but no S parameter, continue searching backwards
                    break

            # If we found M3 but no S parameter, search backwards for previous M3 with S
            if most_recent_m3_line is not None:
                for i in range(most_recent_m3_line - 1, -1, -1):
                    has_m3, spindle_speed = self._m3_spindle_speed_from_line(lines[i])
                    if has_m3 and spindle_speed is not None:
                        return spindle_speed

            return None

        except Exception as e:
            logger.warning(f"Error finding M3 spindle speed before line {start_line}: {e}")
            return None

    def _m3_spindle_speed_from_line(self, line):
        tokens = self._gcode_line_to_cmd_tokens(line)
        has_m3 = any(self._command_token_matches_base(token, "M3") for token in tokens)
        if not has_m3:
            return (False, None)

        for token in reversed(tokens):
            if token[:1].upper() != "S":
                continue
            try:
                return (True, float(token[1:]))
            except (ValueError, TypeError):
                continue
        return (True, None)

    def _find_last_feed_rate(self, lines, start_line):
        """
        Return the cutting feed rate in effect at start_line by scanning gcode lines.

        Args:
            lines: Gcode file lines
            start_line: Line number to search backwards from (1-based)

        Returns:
            Feed rate value as float, or None if not found
        """
        return self._find_last_feed_rate_with_line(lines, start_line)[0]

    def _find_last_feed_rate_with_line(self, lines, start_line):
        """Like _find_last_feed_rate, but return (feed, line_number) or (None, None)."""
        if not lines:
            return (None, None)

        try:
            # Ensure start_line is an integer
            try:
                start_line = int(start_line)
            except (ValueError, TypeError):
                logger.warning(f"Invalid start_line value: {start_line}")
                return (None, None)

            if start_line < 1 or start_line > len(lines):
                return (None, None)

            # A standalone F sets the cutting feed, but F on G0 (explicit or modal)
            # only affects that rapid move in the firmware and must not replace it.
            for i in range(start_line - 2, -1, -1):
                tokens = self._gcode_line_to_cmd_tokens(lines[i])
                for index in range(len(tokens) - 1, -1, -1):
                    token = tokens[index]
                    if token[:1].upper() != "F":
                        continue
                    preceding_motion = next(
                        (
                            cmd
                            for previous in reversed(tokens[:index])
                            for cmd in ("G0", "G1", "G2", "G3")
                            if self._command_token_matches_base(previous, cmd)
                        ),
                        None,
                    )
                    if preceding_motion is None and tokens[0][:1].upper() != "F":
                        # GcodeDispatch replays an X/Y/Z/A-leading block in the last motion mode
                        preceding_motion = self._find_last_motion_mode(lines, i + 1)
                    if preceding_motion == "G0":
                        continue
                    try:
                        return (float(token[1:]), i + 1)
                    except (ValueError, TypeError):
                        continue

            return (None, None)

        except Exception as e:
            logger.warning(f"Error finding feed rate before line {start_line}: {e}")
            return (None, None)

    def _find_last_units_per_minute_feed(self, lines, start_line):
        """
        Return the last valid cutting feed set while G94 was active before start_line.

        Skips inverse-time (G93) sections one at a time, so long G93 sections are
        not rescanned once per F word.
        """
        search_line = start_line
        while True:
            feed, line_num = self._find_last_feed_rate_with_line(lines, search_line)
            if line_num is None:
                return None
            # line_num + 1 includes a G93/G94 word on the F's own line
            if self._find_last_modal_word(lines, line_num + 1, ("G93", "G94")) != "G93":
                if math.isfinite(feed) and feed > 0:
                    return feed
                search_line = line_num
                continue
            _, search_line = self._find_command_line_number(lines, line_num + 1, "G93")

    def _gcode_line_to_cmd_tokens(self, original_line):
        """
        Split a physical line into G-code words the same way CNC.parseLine does.
        Handles multi-command blocks (e.g. 'G90 G94', 'G17 G21 G54') without false
        substring matches (e.g. G17 matching a search for G1).
        """
        line = original_line.strip()
        if not line or line[0] in ("%", "#", ";"):
            return []
        line = PARENPAT.sub("", line)
        line = SEMIPAT.sub("", line)
        if not line.strip():
            return []
        line = line.replace(" ", "")
        if not line:
            return []
        tokenized = CMDPAT.sub(r" \1", line).lstrip()
        return tokenized.split()

    def _command_token_matches_base(self, token, base_command):
        """True if token is the same modal word as base_command (G0/G00, but not G17 for G1)."""
        if not token or not base_command:
            return False
        t, b = token.upper(), base_command.upper()
        if t == b:
            return True
        if len(b) < 2 or len(t) < 2 or t[0] != b[0] or b[0] not in ("G", "M"):
            return False
        if "." in b or "." in t:
            return False
        try:
            return int(float(t[1:])) == int(float(b[1:]))
        except ValueError:
            return False

    def _is_tool_select_token(self, token):
        tu = token.upper()
        if len(tu) < 2 or tu[0] != "T":
            return False
        return tu[1:].isdigit()

    def _compose_m6_command_from_tokens(self, tokens, m6_index):
        """Build e.g. 'T4 M6' or 'M6 T4' from the line's tokens (same line as M6)."""
        parts = []
        if m6_index > 0 and self._is_tool_select_token(tokens[m6_index - 1]):
            parts.append(tokens[m6_index - 1].upper())
        parts.append(tokens[m6_index].upper())
        if m6_index + 1 < len(tokens) and self._is_tool_select_token(tokens[m6_index + 1]):
            parts.append(tokens[m6_index + 1].upper())
        return " ".join(parts)

    def _find_command_line_number(self, lines, start_line, gcode_command):
        """
        Search backwards from start_line to find the last occurrence of a gcode command.

        Args:
            lines: Gcode file lines (1-based line numbers index into this list)
            start_line: Line number to search backwards from (1-based)
            gcode_command: Literal gcode command to search for (e.g., "G20", "G21", "M3", "M6")
                          Can include parameters (e.g., "M3 S1000", "M6 T1")

        Returns:
            Tuple of (command_string, line_number). For M6, includes adjacent T on the same line
            (e.g. 'T4 M6'). Otherwise the matched modal word (e.g. G90 from 'G90 G94').
        """
        if not lines:
            return (None, None)

        try:
            # Ensure start_line is an integer
            try:
                start_line = int(start_line)
            except (ValueError, TypeError):
                logger.warning(f"Invalid start_line value: {start_line}")
                return (None, None)

            if start_line < 1 or start_line > len(lines):
                return (None, None)

            command_upper = gcode_command.upper().strip()
            base_command = command_upper.split()[0]

            for i in range(start_line - 2, -1, -1):
                tokens = self._gcode_line_to_cmd_tokens(lines[i])
                for ti in range(len(tokens) - 1, -1, -1):
                    token = tokens[ti]
                    if self._command_token_matches_base(token, base_command):
                        if base_command.upper() == "M6":
                            return (self._compose_m6_command_from_tokens(tokens, ti), i + 1)
                        return (token.upper(), i + 1)

        except Exception as e:
            logger.warning(f"Error finding command {gcode_command} before line {start_line}: {e}")

        return (None, None)

    def _has_movement_after_line(self, lines, after_line, before_start_line):
        """
        Return True if any G0–G3 command appears on a line strictly after after_line
        and before before_start_line.
        """
        for cmd in ("G0", "G1", "G2", "G3"):
            _, line_num = self._find_command_line_number(lines, before_start_line, cmd)
            if line_num is not None and line_num > after_line:
                return True
        return False

    def _find_last_modal_word(self, lines, start_line, commands):
        """
        Return the command from ``commands`` in effect before start_line.

        Searches only lines before start_line. When several candidates share a
        line, the last matching word on that line wins.
        """
        found = []
        for cmd in commands:
            _, line_num = self._find_command_line_number(lines, start_line, cmd)
            if line_num is not None:
                found.append((line_num, cmd))
        if not found:
            return None

        last_line = max(line_num for line_num, _cmd in found)
        on_line = [cmd for line_num, cmd in found if line_num == last_line]
        if len(on_line) == 1:
            return on_line[0]

        last_mode = None
        try:
            for tok in self._gcode_line_to_cmd_tokens(lines[last_line - 1]):
                for cmd in commands:
                    if self._command_token_matches_base(tok, cmd):
                        last_mode = cmd
        except IndexError as e:
            logger.warning("Could not read line %s for modal tie-break: %s", last_line, e)
        return last_mode or on_line[-1]

    def _find_last_motion_mode(self, lines, start_line):
        """Find the motion mode, including the firmware's standalone F shorthand."""
        for line in reversed(lines[: int(start_line) - 1]):
            tokens = self._gcode_line_to_cmd_tokens(line)
            for token in reversed(tokens):
                for cmd in ("G0", "G1", "G2", "G3"):
                    if self._command_token_matches_base(token, cmd):
                        return cmd
            if tokens and tokens[0][:1].upper() == "F":
                # GcodeDispatch rewrites an F-leading block to G1 F...
                return "G1"
        return None

    def _next_move_needs_motion_mode(self, lines, start_line):
        """
        Return True if the first move played from start_line requires the
        motion mode (G0, G1, G2, G3) to be specified.
        """
        for i in range(int(start_line) - 1, len(lines)):
            tokens = self._gcode_line_to_cmd_tokens(lines[i])
            if tokens and tokens[0][:1].upper() == "F":
                # GcodeDispatch rewrites an F-leading block to G1 F...
                return False
            for token in tokens:
                if any(self._command_token_matches_base(token, cmd) for cmd in ("G0", "G1", "G2", "G3")):
                    return False
                # Axis words placed before the motion word still use the active mode
                if token[:1].upper() in "XYZABCO" or any(
                    self._command_token_matches_base(token, cmd) for cmd in ("M97", "M98", "M99")
                ):
                    return True
        return False

    def resume_playback_warnings(self, commands):
        """
        Inspect resume-at-line command preview and return missing-state warning keys.

        Returns a list that may include:
          - "tool_change": no M6 tool change in the recovery sequence
          - "feed": no G1 F feed rate restored
          - "spindle_speed": no M3 S spindle speed restored (skipped for laser/M321)
        """
        if not commands:
            return ["tool_change", "feed", "spindle_speed"]

        joined = "\n".join(commands).upper()
        warnings = []
        if not re.search(r"\bM0*6\b", joined):
            warnings.append("tool_change")
        if not re.search(r"\bG0*1\s+F\d", joined):
            warnings.append("feed")
        # Laser mode does not use spindle S recovery
        if not re.search(r"\bM321\b", joined) and not re.search(r"\bM0*3\s+S\d", joined):
            warnings.append("spindle_speed")
        return warnings

    def playStartLineCommand(self, filename, start_line, preview=False, lines=None, has_ocodes=False):
        # Build the play command with proper formatting
        flag = " -O" if has_ocodes else ""
        play_command = "play %s%s\n" % (filename.replace(" ", "\x01"), flag)
        if "\\" in filename:
            play_command = "play %s%s" % ("/".join(filename.split("\\")).replace(" ", "\x01"), flag)

        # Position to move to before start: derive from GcodeViewer state at (start_line - 1)
        try:
            start_line_int = int(start_line)
        except (ValueError, TypeError):
            raise ValueError(f"Invalid start line: {start_line!r}")

        if not lines:
            raise ValueError("Gcode lines required for resume-at-line")

        # Use the line immediately before start_line so that _get_line_position_from_gcode_viewer
        # returns the machine state after executing through that line.
        x, y, z, a = self._get_line_position_from_gcode_viewer(max(1, start_line_int - 1))

        machine = self._machine()

        # Find additional commands to insert after "goto"
        # Note the use of buffer is to avoid the firmware bug https://github.com/Carvera-Community/Carvera_Community_Firmware/issues/211
        additional_commands = []

        # Units and arc plane. G0/G1 positioning does not change the plane, but
        # play/goto skips the G17/G18/G19 that the resumed arc was using.
        for group in (("G20", "G21"), ("G17", "G18", "G19")):
            mode = self._find_last_modal_word(lines, start_line, group)
            if mode:
                additional_commands.append(f"buffer {mode}")

        # The recovery moves use absolute positions from the viewer, so G91 is
        # only restored once positioning is done.
        distance_mode = self._find_last_modal_word(lines, start_line, ("G90", "G91"))
        additional_commands.append("buffer G90")

        # A previous job may have left G93 active, and the firmware keeps it
        # through abort and resume. Tool change scripts issue G1 F moves that
        # must be read as mm/min, so G93 is only switched on after positioning.
        additional_commands.append("buffer G94")

        # Last WCS
        wcs = self._find_last_modal_word(
            lines, start_line, ("G54", "G55", "G56", "G57", "G58", "G59", "G59.1", "G59.2", "G59.3")
        )
        if wcs:
            additional_commands.append(f"buffer {wcs}")

        # M7 (air assist on) and M9 (air assist off)
        if self._find_last_modal_word(lines, start_line, ("M7", "M9")) == "M7":
            additional_commands.append("buffer M7")

        # Search for M6 (tool change)
        # +1 to start_line because would be silly to change to the previous tool only to change to something else
        # _find_command_line_number() only searchs backwards
        m6_cmd, m6_line = self._find_command_line_number(lines, start_line_int + 1, "M6")
        if m6_cmd:
            additional_commands.append(f"buffer {m6_cmd}")

        # Search for M3 (spindle on), M5 (spindle off), M321 (laser mode on), and M322 (laser mode off)
        m3_cmd, m3_line = self._find_command_line_number(lines, start_line, "M3")
        _, m5_line = self._find_command_line_number(lines, start_line, "M5")
        _, m321_line = self._find_command_line_number(lines, start_line, "M321")
        _, m322_line = self._find_command_line_number(lines, start_line, "M322")

        if (m321_line or 0) > max(
            m322_line or 0, m5_line or 0, m3_line or 0
        ):  # Yucky way to compare with vars that might be NoneType. Sorry
            # Laser mode was last used
            additional_commands.append("buffer M321")
        elif (m3_line or 0) > max(m321_line or 0, m5_line or 0):
            # Spindle mode was last used
            # Need to search for last spindle speed since it could have been set in a different command
            spindle_speed = self._find_m3_spindle_speed(lines, start_line)
            if spindle_speed is not None:
                additional_commands.append(f"buffer M3 S{spindle_speed:.0f}")
            else:
                additional_commands.append("buffer M3")

        feed_mode = self._find_last_modal_word(lines, start_line, ("G93", "G94")) or "G94"
        feed_rate = self._find_last_feed_rate(lines, start_line)
        if feed_rate is not None and (not math.isfinite(feed_rate) or feed_rate <= 0):
            feed_rate = None
        motion_mode = self._find_last_motion_mode(lines, start_line)
        restore_z = z is not None and (m6_line is None or self._has_movement_after_line(lines, m6_line, start_line_int))

        # An inverse-time F describes the duration of a particular CAM move, not a
        # safe plunge speed. Plunge in G94 at the file's last per-minute feed and
        # switch to G93 afterwards.
        plunge_in_g94 = feed_mode == "G93" and restore_z
        plunge_feed = feed_rate
        if plunge_in_g94:
            plunge_feed = self._find_last_units_per_minute_feed(lines, start_line)
            if plunge_feed is None:
                raise ValueError(
                    "Cannot safely restore the Z position in G93 inverse-time feed mode: "
                    "no G94 feed rate found before the resume line"
                )

        def format_feed(value):
            # G-code does not support exponent notation. Preserve fractional feeds,
            # particularly the small values commonly used with inverse-time mode.
            return format(Decimal(str(value)).normalize(), "f")

        # Add SafeZ movement (G53 G0 Z-2)
        # This should come after coordinate system setup but before position movement
        additional_commands.append("buffer G53 G0 Z-2")

        # Rapid XY first, then A. A combined G0 XY+A is often very slow because
        # the planner must synchronize all axes

        if x is not None or y is not None:
            g0_xy = "G0"
            if x is not None:
                g0_xy += f" X{x:.3f}"
            if y is not None:
                g0_xy += f" Y{y:.3f}"
            additional_commands.append(f"buffer {g0_xy}")

        # Only move A when CNC parser marked the loaded program as 4-axis
        if a is not None and machine is not None and machine.has_4axis:
            a_machine = a * -1  # need to flip positive to negative due to a "right hand rule" rotation in gcode viewer
            additional_commands.append(f"buffer G0 A{a_machine:.3f}")
        if feed_mode == "G93" and not plunge_in_g94:
            additional_commands.append("buffer G93")

        # Set the G1 feed modal
        if plunge_feed is not None:
            additional_commands.append(f"buffer G1 F{format_feed(plunge_feed)}")

        # Add G1 movement into the Z position if tool change line is before than any movements
        # If no movements have occured between tool change and prev_line then the Z position isn't correct
        if restore_z:
            additional_commands.append(f"buffer G1 Z{z:.3f}")

        if plunge_in_g94:
            additional_commands.append("buffer G93")

        if distance_mode == "G91":
            additional_commands.append("buffer G91")

        # Positioning above leaves motion mode at whichever of G0/G1 ran last. A
        # later file line that omits the motion word is replayed in that mode, so
        # a modal G1 cut could run as a rapid and a modal G2/G3 chain as straight
        # moves. Restore the file's motion mode last. The firmware treats a motion
        # word with no endpoint as a mode change (zero travel).
        # This is skipped when positioning already ended in that mode, or when the
        # next move of the file sets its own.
        recovery_lines = [cmd.removeprefix("buffer ") for cmd in additional_commands]
        recovery_mode = self._find_last_motion_mode(recovery_lines, len(recovery_lines) + 1)
        if motion_mode not in (None, recovery_mode) and self._next_move_needs_motion_mode(lines, start_line_int):
            motion_feed = ""
            if feed_mode == "G93" and motion_mode != "G0":
                # The firmware halts on a G93 G1/G2/G3 without F, even with zero travel
                if feed_rate is None:
                    raise ValueError("Cannot safely resume: no valid feed rate found before the resume line")
                motion_feed = f" F{format_feed(feed_rate)}"
            additional_commands.append(f"buffer {motion_mode}{motion_feed}")

        # the goto command in firmware is bugged in versions < 2.1.0c and Makera releases
        # the bug is that it goes to the end of the line specified instead of start.
        start_line_comment = ""

        if machine is not None and not (
            machine.is_community_firmware and machine.fw_version_digitized >= Utils.digitize_v("2.1.0")
        ):
            start_line = int(start_line) - 1
            start_line_comment = ";using number-1 as goto is bugged and off by one in this fw version"

        commands = [
            "buffer M600",
            play_command,
            f"goto {start_line} {start_line_comment}",
        ]
        # Insert additional commands after "goto"
        commands.extend(additional_commands)
        commands.append("resume")

        if preview:
            # Replace \x01 with spaces for better readability in preview
            return [cmd.replace("\x01", " ") for cmd in commands]

        # Some times the machine seems to have a race condition when pausing before executing the next queued command
        # and the next command after M600 is run while the machine isn't fully paused, causing it to fail.
        # To avoid this problem we wait for the machine state to change to pause before executing the commands after "play"
        play_index = None
        for i, cmd in enumerate(commands):
            self.executeCommand(self.escape(cmd))
            if cmd.startswith("play"):
                play_index = i
                break

        if play_index is not None and play_index < len(commands) - 1:
            remaining_commands = commands[play_index + 1 :]
            self._wait_for_pause_and_continue_cmd_list_execution(remaining_commands)

    def _wait_for_pause_and_continue_cmd_list_execution(self, remaining_commands, dt=None):
        """Wait for machine to be paused, then execute remaining commands"""
        if self._vars().get("state") == "Pause":
            for cmd in remaining_commands:
                self.executeCommand(self.escape(cmd))
        else:
            # Not paused yet, check again in 0.1 seconds
            Clock.schedule_once(partial(self._wait_for_pause_and_continue_cmd_list_execution, remaining_commands), 0.1)

    def abortCommand(self):
        # Lets the UI tell a user-aborted playback apart from one that completed
        self._vars()["abort_requested"] = True
        self.executeCommand("abort\n")

    def feedholdCommand(self):
        self.executeRealtime(ord("!"))

    def toggleFeedholdCommand(self, holding):
        if holding:
            self.executeRealtime(ord("~"))
        else:
            self.executeRealtime(ord("!"))

    def cyclestartCommand(self):
        self.executeRealtime(ord("~"))

    def estopCommand(self):
        self.executeRealtime(0x18)

    # ----------------------------------------------------------------------
    def hardResetPre(self):
        self.executeCommand("reset\n")

    def hardResetAfter(self):
        time.sleep(6)

    def parseBracketAngle(
        self,
        line,
    ):
        # R: Rotation Angle; G: active Coord System;
        # <Idle|MPos:68.9980,-49.9240,40.0000,12.3456|WPos:68.9980,-49.9240,40.0000,5.3|R:0.0|G:0|F:12345.12,100.0|S:1.2,100.0|T:1|L:0>
        # F: Feed, overide | S: Spindle RPM
        # Comms delivers newline-trimmed text; keep delimiter extraction so a
        # trailing junk byte after '>' cannot poison the last field.
        start = line.find("<")
        end = line.rfind(">")
        if start < 0 or end <= start:
            raise ValueError(f"Malformed status report: {line!r}")
        ln = line[start + 1 : end]

        # split fields
        l = ln.split("|")

        # strip off status
        self._vars()["state"] = l[0]

        # strip of rest into a dict of name: [values,...,]
        d = {a: [float(y) for y in b.split(",")] for a, b in [x.split(":") for x in l[1:]]}
        if "R" in d:
            self._vars()["rotation_angle"] = float(d["R"][0])
            self._vars()["can_rotate_wcs"] = True
        else:
            self._vars()["rotation_angle"] = 0.0
        if "G" in d:
            self._vars()["active_coord_system"] = int(d["G"][0])
        if "C" in d:
            self._vars()["MachineModel"] = int(d["C"][0])
            self._vars()["FuncSetting"] = int(d["C"][1])
            self._vars()["inch_mode"] = int(d["C"][2])
            self._vars()["absolute_mode"] = int(d["C"][3])
        if self._vars()["inch_mode"] != 999:
            if self._vars()["inch_mode"] == 1:
                CNC.UnitScale = 25.4
            else:
                CNC.UnitScale = 1
        else:
            CNC.UnitScale = 1
        self._vars()["mx"] = float(d["MPos"][0])
        self._vars()["my"] = float(d["MPos"][1])
        self._vars()["mz"] = float(d["MPos"][2])
        if len(d["MPos"]) > 3:
            self._vars()["ma"] = float(d["MPos"][3])
        else:
            self._vars()["ma"] = 0.0
        self._vars()["wx"] = float(d["WPos"][0])
        self._vars()["wy"] = float(d["WPos"][1])
        self._vars()["wz"] = float(d["WPos"][2])
        if len(d["WPos"]) > 3:
            self._vars()["wa"] = float(d["WPos"][3])
        else:
            self._vars()["wa"] = 0.0
        self._vars()["wcox"] = round(
            self._vars()["mx"]
            - (
                math.cos(self._vars()["rotation_angle"] * math.pi / 180) * self._vars()["wx"]
                - math.sin(self._vars()["rotation_angle"] * math.pi / 180) * self._vars()["wy"]
            ),
            3,
        )
        self._vars()["wcoy"] = round(
            self._vars()["my"]
            - (
                math.sin(self._vars()["rotation_angle"] * math.pi / 180) * self._vars()["wx"]
                + math.cos(self._vars()["rotation_angle"] * math.pi / 180) * self._vars()["wy"]
            ),
            3,
        )
        self._vars()["wcoz"] = round(self._vars()["mz"] - self._vars()["wz"], 3)
        self._vars()["wcoa"] = round(self._vars()["ma"] - self._vars()["wa"], 3)
        if "F" in d:
            self._vars()["curfeed"] = float(d["F"][0])
            self._vars()["tarfeed"] = float(d["F"][1])
            self._vars()["OvFeed"] = int(d["F"][2])
            if len(d["F"]) > 3:  # Analog type spindle reports temp via F status for some reason in FW <= 2.1.0
                self._vars()["spindletemp"] = float(d["F"][3])
        if "S" in d:
            self._vars()["curspindle"] = float(d["S"][0])
            self._vars()["tarspindle"] = float(d["S"][1])
            self._vars()["OvSpindle"] = float(d["S"][2])
            s_fields = d["S"]
            if len(s_fields) > 3:
                self._vars()["vacuummode"] = int(s_fields[3])
            if len(s_fields) >= 9 or len(s_fields) == 5:
                self._vars()["spindletemp"] = float(s_fields[4])
            # 10-value reports put Auto Ext. Out in field 8 and the ionizer (or a
            # fixed 0) in field 9. Shorter reports keep Auto Ext. Out last.
            if len(s_fields) >= 10:
                self._vars()["extoutmode"] = int(s_fields[8])
            elif len(s_fields) >= 8:
                self._vars()["extoutmode"] = int(s_fields[-1])
        if "T" in d:
            self._vars()["tool"] = int(d["T"][0])
            self._vars()["tlo"] = float(d["T"][1])
            if len(d["T"]) > 2:
                self._vars()["target_tool"] = int(d["T"][2])
            else:
                self._vars()["target_tool"] = -1
            if len(d["T"]) > 3:
                self._vars()["target_collet_size"] = float(d["T"][3])
            else:
                self._vars()["target_collet_size"] = 0
        else:
            self._vars()["tool"] = -1
            self._vars()["tlo"] = 0.0
            self._vars()["target_tool"] = -1
            self._vars()["target_collet_size"] = 0
        if "W" in d:
            self._vars()["wpvoltage"] = float(d["W"][0])
        if "L" in d:
            self._vars()["lasermode"] = int(d["L"][0])
            self._vars()["laserstate"] = int(d["L"][1])
            self._vars()["lasertesting"] = int(d["L"][2])
            self._vars()["laserpower"] = float(d["L"][3])
            self._vars()["laserscale"] = float(d["L"][4])
        if "P" in d:
            self._vars()["playedlines"] = int(d["P"][0])
            self._vars()["playedpercent"] = int(d["P"][1])
            self._vars()["playedseconds"] = int(d["P"][2])
            if len(d["P"]) >= 4:
                self._vars()["is_playing"] = int(d["P"][3])
        else:
            # not playing file
            self._vars()["playedlines"] = -1
            self._vars()["is_playing"] = 0

        if "A" in d:
            self._vars()["atc_state"] = int(d["A"][0])
        else:
            self._vars()["atc_state"] = 0

        if "O" in d:
            self._vars()["max_delta"] = float(d["O"][0])
        else:
            self._vars()["max_delta"] = 0.0

        # |CC:mode,radius,nominal_diameter,wear
        # mode is 0 (off), 41 (G41 left), or 42 (G42 right). Absent on older firmware.
        if "CC" in d:
            cc_fields = d["CC"]
            self._vars()["cutter_comp_mode"] = int(cc_fields[0]) if len(cc_fields) > 0 else 0
            self._vars()["cutter_comp_radius"] = float(cc_fields[1]) if len(cc_fields) > 1 else 0.0
            self._vars()["tool_diameter"] = float(cc_fields[2]) if len(cc_fields) > 2 else 0.0
            self._vars()["tool_diameter_wear"] = float(cc_fields[3]) if len(cc_fields) > 3 else 0.0
        else:
            self._vars()["cutter_comp_mode"] = 0
            self._vars()["cutter_comp_radius"] = 0.0
            self._vars()["tool_diameter"] = 0.0
            self._vars()["tool_diameter_wear"] = 0.0

        if "H" in d:
            self._vars()["halt_reason"] = int(d["H"][0])

        # Z1 status suffix: |E:transfer,record-requested,recording,sd-used,sd-total|OTA:phase,progress
        e_fields = d.get("E")
        if e_fields is not None and len(e_fields) >= 5:
            self._vars()["tl_status"] = 1
            self._vars()["tl_transfer"] = int(e_fields[0])
            self._vars()["tl_requested"] = int(e_fields[1])
            self._vars()["tl_recording"] = int(e_fields[2])
            self._vars()["tl_sd_used"] = int(e_fields[3])
            self._vars()["tl_sd_total"] = int(e_fields[4])
        else:
            self._vars()["tl_status"] = 0
            self._vars()["tl_transfer"] = 0
            self._vars()["tl_requested"] = 0
            self._vars()["tl_recording"] = 0
            self._vars()["tl_sd_used"] = 0
            self._vars()["tl_sd_total"] = 0

        ota_fields = d.get("OTA")
        if ota_fields is not None and len(ota_fields) >= 2:
            self._vars()["ota_phase"] = int(ota_fields[0])
            self._vars()["ota_progress"] = int(ota_fields[1])
        else:
            self._vars()["ota_phase"] = 0
            self._vars()["ota_progress"] = 0

        self.posUpdate = True

    def parseBigParentheses(self, line):
        # {S:0,5000|L:0,0|F:1,0|V:0,1|G:0|T:0|E:0,0,0,0,0,0|P:0,0|A:1,0|RSSI:-57}
        # Comms delivers newline-trimmed text; keep delimiter extraction so a
        # trailing junk byte after '}' cannot poison the last field.
        start = line.find("{")
        end = line.rfind("}")
        if start < 0 or end <= start:
            raise ValueError(f"Malformed diagnose report: {line!r}")
        ln = line[start + 1 : end]

        # split fields
        l = ln.split("|")

        # strip of rest into a dict of name: [values,...,]
        d = {}
        for x in l:
            if ":" in x:
                try:
                    a, b = x.split(":", 1)  # Split on first colon only
                    d[a] = [int(y) for y in b.split(",")]
                except (ValueError, IndexError) as e:
                    logger.warning(f"parseBigParentheses: Failed to parse line '{x}': {e}")
                    continue
        if "S" in d:
            self._vars()["sw_spindle"] = int(d["S"][0])
            self._vars()["sl_spindle"] = int(d["S"][1])
        if "L" in d:
            self._vars()["sw_laser"] = int(d["L"][0])
            self._vars()["sl_laser"] = int(d["L"][1])
        if "F" in d:
            self._vars()["sw_spindlefan"] = int(d["F"][0])
            self._vars()["sl_spindlefan"] = int(d["F"][1])
        if "V" in d:
            self._vars()["sw_vacuum"] = int(d["V"][0])
            self._vars()["sl_vacuum"] = int(d["V"][1])
        if "G" in d:
            self._vars()["sw_light"] = int(d["G"][0])
        if "T" in d:
            self._vars()["sw_tool_sensor_pwr"] = int(d["T"][0])
        if "R" in d:
            self._vars()["sw_air"] = int(d["R"][0])
        if "C" in d:
            self._vars()["sw_wp_charge_pwr"] = int(d["C"][0])

        if "E" in d:
            self._vars()["st_x_min"] = int(d["E"][0])
            self._vars()["st_x_max"] = int(d["E"][1])
            self._vars()["st_y_min"] = int(d["E"][2])
            self._vars()["st_y_max"] = int(d["E"][3])
            self._vars()["st_z_max"] = int(d["E"][4])
            self._vars()["st_cover"] = int(d["E"][5])
        if "P" in d:
            self._vars()["st_probe"] = int(d["P"][0])
            self._vars()["st_calibrate"] = int(d["P"][1])
        if "A" in d:
            self._vars()["st_atc_home"] = int(d["A"][0])
            self._vars()["st_tool_sensor"] = int(d["A"][1])
        if "I" in d:
            self._vars()["st_e_stop"] = int(d["I"][0])
        if "RSSI" in d:
            self._vars()["RSSI"] = int(d["RSSI"][0])

        self.diagnoseUpdate = True

    # ----------------------------------------------------------------------
    def help(self, event=None):
        webbrowser.open(WIKI, new=2)

    # ----------------------------------------------------------------------
    # Open serial port or wifi connect
    # ----------------------------------------------------------------------
    def _close_existing_connection(self):
        """Stop streamIO and close any active transport before opening a new one."""
        if self.stream is None and self.thread is None:
            return
        self.stopRun()
        self._join_stream_io()
        self.apply_session_lights(False)
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        self.comms.reset()
        self.clearRun()

    def _join_stream_io(self):
        thread = self.thread
        self.thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def _usb_transport_for_address(self, address):
        if is_usb_bulk_address(address):
            return self.usb_bulk_stream
        return self.usb_stream

    def _connection_method_label(self, conn_type=None, address=None):
        if conn_type is None:
            conn_type = self.connection_type
        if address is None:
            address = self.connection_address
        if conn_type == CONN_USB:
            return "USB" if is_usb_bulk_address(address) else "USB serial"
        return "WiFi"

    def _vars(self) -> dict:
        """Status dict for this connection.

        Parses and motion commands must ignore whichever session the UI thread
        last bound. A controller built outside a session still uses the proxy.
        """
        data = getattr(self, "_cnc_vars", None)
        if isinstance(data, dict):
            return data
        return CNC.vars

    def _bind_session_vars(self):
        """Status parsed on this thread belongs to this connection."""
        vars_dict = getattr(self, "_cnc_vars", None)
        if vars_dict is not None:
            bind_cnc_vars(vars_dict)

    def open(self, conn_type, address):
        if demo_is_active():
            return False
        self._bind_session_vars()
        # init connection
        method = self._connection_method_label(conn_type, address)
        # Single user-visible connect log (monitorSerial emits one MDI Received line).
        self.log.put((self.MSG_NORMAL, f"Connecting via {method}: {address}"))

        self.connection_type = conn_type
        # Persist the last connection target so callers can detect "same machine"
        # reconnects (e.g. for resume-at-line selection / loaded lines behavior).
        self.connection_address = address
        self._connecting = True
        self._heartbeat_grace_until = 0.0
        # Keep self.stream unset until open + protocol detect finish so heartbeat
        # cannot treat a half-open link as a live connection and tear it down.
        if conn_type == CONN_USB:
            transport = self._usb_transport_for_address(address)
            self._baud_upgrade_attempted = False
        else:
            transport = self.wifi_stream

        try:
            # Switching WiFi ↔ USB (or reconnecting) must tear down the old link first.
            self._close_existing_connection()

            try:
                opened = transport.open(address)
            except Exception as exc:
                self.log.put((self.MSG_ERROR, str(exc)))
                raise

            if not opened:
                self.log.put((self.MSG_ERROR, "Connection Failed!"))
                return False

            if conn_type == CONN_USB and getattr(transport, "resets_on_open", True):
                # USB serial open toggles DTR and resets the machine; wait for firmware boot
                # before protocol probe / status polling. Vendor bulk USB does not reset.
                time.sleep(2.0)

            self._vars()["state"] = CONNECTED
            self._vars()["color"] = STATECOLOR[self._vars()["state"]]
            self.log.put((self.MSG_NORMAL, "Connected to machine!"))
            self._gcount = 0
            self._alarm = True
            self._vars()["alarm_message"] = ""
            # Reset manual disconnect flag when connection is established
            self._manual_disconnect = False
            self._session_lights_applied = False
            try:
                self.clearRun()
            except Exception:
                self.log.put((self.MSG_ERROR, "Controller clear thread error!"))
            self.comms.detect_and_select(transport)
            self.stream = transport
            self.thread = threading.Thread(target=self.streamIO, daemon=True)
            self.thread.start()
            self._refresh_heartbeat = True
            # USB serial needs a longer post-reset grace; bulk USB and WiFi are ready sooner.
            if conn_type == CONN_USB and getattr(transport, "resets_on_open", True):
                grace = 20.0
            else:
                grace = 5.0
            self._heartbeat_grace_until = time.time() + grace
            return True
        finally:
            self._connecting = False

    # ----------------------------------------------------------------------
    # Close connection port
    # ----------------------------------------------------------------------
    def close(self):
        self._bind_session_vars()
        if self.stream is None:
            return
        try:
            self.stopRun()
        except Exception:
            self.log.put((self.MSG_ERROR, "Controller stop thread error!"))
        self._runLines = 0
        self._join_stream_io()
        self.apply_session_lights(False)
        try:
            self.stream.close()
        except Exception:
            self.log.put((self.MSG_ERROR, "Controller close stream error!"))
        self.stream = None
        self.comms.reset()
        self._vars()["state"] = NOT_CONNECTED
        self._vars()["color"] = STATECOLOR[self._vars()["state"]]
        # Signal the UI thread so monitorSerial → updateStatus picks up the
        # NOT_CONNECTED transition (reconnection popup, state cleanup, etc.).
        self.posUpdate = True

    def close_manual(self):
        """Close connection manually (user initiated) - don't auto-reconnect"""
        self._bind_session_vars()
        if self.stream is None:
            return
        method = self._connection_method_label()
        address = self.connection_address or "unknown"
        self.log.put((self.MSG_NORMAL, f"Disconnected via {method}: {address}"))
        try:
            self.stopRun()
        except Exception:
            self.log.put((self.MSG_ERROR, "Controller stop thread error!"))
        self._runLines = 0
        self._join_stream_io()
        self.apply_session_lights(False)
        try:
            self.stream.close()
        except Exception:
            self.log.put((self.MSG_ERROR, "Controller close stream error!"))
        self.stream = None
        self.comms.reset()
        # Set a flag to indicate this was a manual disconnection
        self._manual_disconnect = True
        self._vars()["state"] = NOT_CONNECTED
        self._vars()["color"] = STATECOLOR[self._vars()["state"]]

    def set_reconnection_config(self, enabled, wait_time, attempts):
        """Set reconnection configuration"""
        self.reconnect_enabled = enabled
        self.reconnect_wait_time = wait_time
        self.reconnect_attempts = attempts

    def set_reconnection_callbacks(self, reconnect_callback, cancel_callback, success_callback=None):
        """Set reconnection callbacks"""
        self.reconnect_callback = reconnect_callback
        self.cancel_reconnect_callback = cancel_callback
        self.reconnect_success_callback = success_callback

    def cancel_reconnection(self):
        """Stop a leftover controller retry timer.

        ReconnectionPopup owns attempts and reports failure itself. Calling the
        cancel callback here used to surface "auto-reconnection failed" on a
        successful reconnect and on shutdown.
        """
        timer = self.reconnect_timer
        self.reconnect_timer = None
        self.reconnect_countdown = 0
        if timer is not None:
            timer.cancel()

    def notify_reconnection_success(self):
        """Notify that reconnection was successful"""
        if self.reconnect_success_callback:
            self.reconnect_success_callback()

    # ----------------------------------------------------------------------
    def stopRun(self):
        self.stop.set()

    # ----------------------------------------------------------------------
    def clearRun(self):
        self.stop.clear()

    # ----------------------------------------------------------------------
    # Send to controller a gcode or command
    # WARNING: it has to be a single line!
    # ----------------------------------------------------------------------
    def sendGCode(self, cmd):
        if blocks_machine_io(self.stream):
            return
        self.executeCommand(cmd)

    # ----------------------------------------------------------------------
    def sendHex(self, hexcode):
        if self.stream is None:
            return
        self.executeRealtime(int(hexcode, 16))

    def viewStatusReport(self, sio_status):
        if self.loadNUM == 0 and self.sendNUM == 0:
            if self.stream is None or not self.protocol_ready:
                return
            if self.continuous_jog_active and not self._continuous_jog_stop_requested_at:
                # Smoothie uses "?1"; Makera uses "?" + Ctrl+Z keepalive.
                # Always one write so keepalive can't be interleaved/orphaned.
                if self.comms.uses_framed_transfer:
                    self.executeRealtimeSequence(ord("?"), 0x1A)
                else:
                    self.executeRealtimeSequence(ord("?"), ord("1"))
            else:
                self.executeRealtime(ord("?"))
            self.sio_status = sio_status

    def viewDiagnoseReport(self, sio_diagnose):
        if self.loadNUM == 0 and self.sendNUM == 0:
            if self.stream is None or not self.protocol_ready:
                return
            self.sio_diagnose = sio_diagnose
            self.executeCommand("diagnose\n")

    # ----------------------------------------------------------------------
    def hardReset(self):
        self.busy()
        if self.stream is not None:
            self.hardResetPre()
            self.openClose()
            self.hardResetAfter()
        self.openClose()
        self.stopProbe()
        self._alarm = False
        self._vars()["alarm_message"] = ""
        self._vars()["_OvChanged"] = True  # force a feed change if any
        self.notBusy()

    def softReset(self, clearAlarm=True):
        self.executeRealtime(0x18)
        self.stopProbe()
        if clearAlarm:
            self._alarm = False
            self._vars()["alarm_message"] = ""
        self._vars()["_OvChanged"] = True  # force a feed change if any

    def unlock(self, clearAlarm=True):
        if clearAlarm:
            self._alarm = False
            self._vars()["alarm_message"] = ""
        self.sendGCode("$X")

    def home(self, event=None):
        self.sendGCode("$H")

    def viewSettings(self):
        pass

    def viewParameters(self):
        self.sendGCode("$#")

    def viewWCS(self):
        self.sendGCode("get wcs")

    def viewState(self):
        self.sendGCode("$G")

    def viewBuild(self):
        self.executeCommand("version\n")
        self.sendGCode("$I")

    def viewStartup(self):
        pass

    def checkGcode(self):
        pass

    def grblHelp(self):
        self.executeCommand("help\n")

    def grblRestoreSettings(self):
        pass

    def grblRestoreWCS(self):
        pass

    def grblRestoreAll(self):
        pass

    # ----------------------------------------------------------------------
    def setJogMode(self, mode):
        """Set the jog mode (step or continuous)"""
        if not self.is_community_firmware:
            return

        if mode in [Controller.JOG_MODE_STEP, Controller.JOG_MODE_CONTINUOUS]:
            if self.continuous_jog_active:
                self.stopContinuousJog()
            self.jog_mode = mode

    def continuousJogBusy(self):
        """True while a continuous jog is running or a recent stop is waiting for ^Y."""
        if self._continuous_jog_stop_requested_at and (
            time.monotonic() - self._continuous_jog_stop_requested_at > CONTINUOUS_JOG_STOP_TIMEOUT
        ):
            self._clear_continuous_jog_state()
        return bool(self.continuous_jog_active or self._continuous_jog_stop_requested_at)

    def startContinuousJog(self, _dir, speed=None, scale_feed_override=None):
        """Start continuous jogging in the specified direction"""
        if self.continuousJogBusy() or self.jog_mode != Controller.JOG_MODE_CONTINUOUS:
            return
        self.continuous_jog_active = True
        if speed is None:
            if self.jog_speed > 0 and self.jog_speed < 10000:
                self.executeCommand(f"$J -c {_dir} F{self.jog_speed}")
            else:
                if scale_feed_override is not None:
                    self.executeCommand(f"$J -c {_dir} {scale_feed_override}")
                else:
                    self.executeCommand(f"$J -c {_dir}")
        else:
            self.executeCommand(f"$J -c {_dir} F{speed}")

    def stopContinuousJog(self):
        """Stop continuous jogging"""

        if self.jog_mode != Controller.JOG_MODE_CONTINUOUS:
            return

        # Send Ctrl+Y, then wait for firmware ^Y before allowing a new $J -c.
        # Mark stopping immediately so status polls stop sending keepalives that
        # would otherwise fight the stop request.
        if self.stream is not None and self.continuous_jog_active and not self._continuous_jog_stop_requested_at:
            self._continuous_jog_stop_requested_at = time.monotonic()
            self.executeRealtime(0x19)

    def _clear_continuous_jog_state(self):
        self.continuous_jog_active = False
        self._continuous_jog_stop_requested_at = 0.0

    def jog(self, _dir, speed=None):
        if self.jog_mode == Controller.JOG_MODE_STEP:
            if speed is None:
                if self.jog_speed == 0:
                    self.executeCommand(f"$J {_dir}")
                else:
                    self.executeCommand(f"$J {_dir} F{self.jog_speed}")
            else:
                self.executeCommand(f"$J {_dir} F{speed}")
        elif self.jog_mode == Controller.JOG_MODE_CONTINUOUS:
            self.startContinuousJog(_dir)

    # ----------------------------------------------------------------------

    def goto(self, x=None, y=None, z=None):
        cmd = "G90G0"
        if x is not None:
            cmd += "X%g" % (x)
        if y is not None:
            cmd += "Y%g" % (y)
        if z is not None:
            cmd += "Z%g" % (z)
        self.sendGCode("%s" % (cmd))

    def gotoSafeZ(self):
        # using 2mm below the homing point as CA1 x-sag compensation could be a whole mm
        self.sendGCode("G53 G0 Z-2")

    def gotoMachineHome(self):
        self.gotoSafeZ()
        # CA1 x-sag compensation could be a whole mm in Y, so use 2mm to be safe. Same for X for consistency
        self.sendGCode("G53 G0 X-2 Y-2")

    def gotoWCSHome(self):
        self.gotoSafeZ()
        self.sendGCode("G53 G0 X%g Y%g" % (self._vars()["wcox"], self._vars()["wcoy"]))

    def wcs_set_a(self, a=None):
        cmd = "G10L20P0"
        if a is not None and abs(a) < 3600000.0:
            cmd += "A" + str(round(a, 5))

        self.sendGCode(cmd)

    def shrinkA(self):
        self.sendGCode("G92.4 A0 S0")

    def rapid_move_a(self, a=None):
        cmd = "G90G0"
        cmd += "X" + str(round(a, 5))
        cmd = "G92.4"
        cmd += " A " + str(round(a, 5)) + " R0"
        if a is not None and abs(a) < 3600000.0:
            self.sendGCode(cmd)

    def wcs_set(self, x=None, y=None, z=None, a=None):
        cmd = "G10L20P0"

        pos = ""
        if x is not None and abs(x) < 10000.0:
            pos += "X" + str(round(x, 4))
        if y is not None and abs(y) < 10000.0:
            pos += "Y" + str(round(y, 4))
        if z is not None and abs(z) < 10000.0:
            pos += "Z" + str(round(z, 4))
        if a is not None and abs(a) < 3600000.0:
            pos += "A" + str(round(a, 4))
        cmd += pos

        self.sendGCode(cmd)

    def wcsSetM(self, x=None, y=None, z=None, a=None, wcs=None):
        # wcs: the name of the WCS to set, None for the active one
        cmd = "G10L2P%d" % (CNC.wcs_names.index(wcs) + 1 if wcs else 0)

        pos = ""
        if x is not None and abs(x) < 10000.0:
            pos += "X" + str(round(x, 4))
        if y is not None and abs(y) < 10000.0:
            pos += "Y" + str(round(y, 4))
        if z is not None and abs(z) < 10000.0:
            pos += "Z" + str(round(z, 4))
        if a is not None and abs(a) < 3600000.0:
            pos += "A" + str(round(a, 4))
        cmd += pos

        self.sendGCode(cmd)

    def wcsClearRotation(self, wcs=None):
        # wcs: the name of the WCS to clear, None for the active one
        cmd = "G10L2R0P%d" % (CNC.wcs_names.index(wcs) + 1 if wcs else 0)
        self.sendGCode(cmd)

    def setRotation(self, rotation):
        """Set the rotation angle for the current coordinate system"""
        cmd = f"G10L2R{rotation:.3f}P0"
        self.sendGCode(cmd)

    def feedHold(self, event=None):
        if event is not None and not self.acceptKey(True):
            return
        if self.stream is None:
            return
        self.executeRealtime(ord("!"))
        self._pause = True

    def resume(self, event=None):
        if event is not None and not self.acceptKey(True):
            return
        if self.stream is None:
            return
        self.executeRealtime(ord("~"))
        self._alarm = False
        self._vars()["alarm_message"] = ""
        self._pause = False

    def pause(self, event=None):
        if self.stream is None:
            return
        if self._pause:
            self.resume()
        else:
            self.feedHold()

    # ----------------------------------------------------------------------
    def _drain_stream_messages(self, timeout_s=0.3):
        """Read and parse pending RX bytes for up to timeout_s; return messages."""
        messages = []
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if not self.stream or not self.stream.waiting_for_recv():
                time.sleep(0.01)
                continue
            data = self.stream.recv()
            if data:
                messages.extend(self.comms.feed(data, allow_wire_switch=False))
        return messages

    def _flush_rx(self):
        """Discard any unread host RX bytes and reset the protocol parser."""
        if self.stream is not None and hasattr(self.stream, "reset_input_buffer"):
            try:
                self.stream.reset_input_buffer()
            except Exception:
                pass
        serial_port = getattr(self.stream, "serial", None) if self.stream else None
        if serial_port is not None:
            try:
                serial_port.reset_input_buffer()
            except Exception:
                pass
            try:
                while serial_port.in_waiting:
                    serial_port.read(serial_port.in_waiting)
            except Exception:
                pass
        self.comms.reset_parser()

    @staticmethod
    def _looks_like_status(text):
        t = (text or "").lstrip()
        return t.startswith("<") and ("|" in t or "MPos" in t or "Idle" in t or "Run" in t)

    def _await_status_response(self, timeout_s=1.0):
        """Send a status query and wait for a status frame/line."""
        self.executeRealtime(ord("?"))
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            for message in self._drain_stream_messages(timeout_s=0.05):
                if self._looks_like_status(message.text):
                    return True
        return False

    def request_baud_upgrade(self, baud):
        """Send firmware baud command, then switch the host UART to match."""
        if self.connection_type != CONN_USB or self.stream != self.usb_stream:
            return
        if not hasattr(self.usb_stream, "reopen_at_baud"):
            return
        if self.sendNUM != 0 or self.loadNUM != 0:
            self.log.put((self.MSG_ERROR, "Failed to change serial speed: transfer in progress"))
            return
        baud = int(baud)
        self._baud_switch_in_progress = True
        self._refresh_heartbeat = True
        # Stop streamIO and wait until it is parked so it cannot steal the "ok".
        self.pauseStream(0.0)
        try:
            self.executeCommand(f"baud {baud}\n")
            # Firmware prints framed/text "ok" at the old baud, then switches.
            # Give TX time to finish, then reopen the host port at the new rate.
            time.sleep(0.15)
            self._flush_rx()
            if not self.usb_stream.reopen_at_baud(baud):
                raise RuntimeError("Failed to set host serial baud rate")
            # Ensure Controller still points at the reopened USB stream.
            self.stream = self.usb_stream
            self.comms.reset_parser()
            if not self._await_status_response(timeout_s=1.5):
                # Recover: try bringing both sides back to 115200.
                self._recover_baud_after_failed_upgrade(baud)
                raise RuntimeError(f"no status response after switching to {baud} baud")
            self.log.put((self.MSG_NORMAL, f"Serial speed set to {baud} baud"))
            self._refresh_heartbeat = True
        except Exception as e:
            self.log.put((self.MSG_ERROR, f"Failed to change serial speed: {e}"))
            self._refresh_heartbeat = True
        finally:
            self._baud_switch_in_progress = False
            self.resumeStream()

    def _recover_baud_after_failed_upgrade(self, attempted_baud):
        """Best-effort restore of 115200 after a failed high-baud switch."""
        try:
            # Machine may already be at attempted_baud — ask it to drop back.
            self.executeCommand("baud 115200\n")
            time.sleep(0.15)
        except Exception:
            pass
        try:
            self._flush_rx()
            if self.usb_stream.reopen_at_baud(115200):
                self.stream = self.usb_stream
            self.comms.reset_parser()
        except Exception:
            logger.exception("Failed to revert host baud to 115200 after upgrade to %s", attempted_baud)

    # ----------------------------------------------------------------------
    def parseLine(self, line):
        if not line:
            return True
        try:
            if line[0] == "<":
                self.parseBracketAngle(line)
                self.sio_status = False
            elif line[0] == "{":
                if not self.sio_diagnose:
                    self.log.put((self.MSG_NORMAL, line))
                else:
                    self.parseBigParentheses(line)
                    self.sio_diagnose = False
            elif line[0] == "[" in line:
                # Log raw WCS parameters before parsing
                self.log.put((self.MSG_NORMAL, line))
                # Parse WCS parameters: [G54:-123.6800,-123.6800,-123.6800,-50,0.000,25.123]
                self.parseWCSParameters(line)
            elif line[0] == "#":
                self.log.put((self.MSG_INTERIOR, line))
            elif line[0] == "^":
                if line[1] == "Y":
                    self._clear_continuous_jog_state()
            elif "error" in line.lower() or "alarm" in line.lower():
                self.log.put((self.MSG_ERROR, line))
                if line.upper().startswith("ERROR:"):
                    msg = line[len("ERROR:") :].strip()
                    if msg:
                        self._vars()["alarm_message"] = msg
            else:
                self.log.put((self.MSG_NORMAL, line))
        except (LookupError, ArithmeticError, ValueError) as e:
            self.log.put((self.MSG_ERROR, f"Failed to parse machine response: {line}"))
            logger.error(f"Parser error in parseLine: {e}, line: {line}")

    # ----------------------------------------------------------------------
    def g28Command(self):
        self.sendGCode("G28.1")  # FIXME: ???

    def g30Command(self):
        self.sendGCode("G30.1")  # FIXME: ???

    # ----------------------------------------------------------------------
    def emptyQueue(self):
        while self.queue.qsize() > 0:
            try:
                self.queue.get_nowait()
            except Empty:
                break

    def pauseStream(self, wait_s=0.0):
        """Stop the streamIO RX loop so file transfer owns the byte stream."""
        self.pausing = True
        # Pause RX immediately — do not wait before setting paused, or framed
        # file-transfer packets (MD5/etc.) can be consumed by streamIO.
        self.paused = True
        # Wait until streamIO acknowledges the pause before the caller touches RX.
        deadline = time.time() + 1.0
        while not self._stream_io_parked and time.time() < deadline:
            time.sleep(0.01)
        if wait_s > 0:
            time.sleep(wait_s)
        self.pausing = False

    def resumeStream(self):
        self.paused = False
        self.pausing = False
        self._stream_io_parked = False

    def _handle_protocol_message(self, message):
        """Dispatch a ParsedMessage from the active communication protocol."""
        if message.kind == MessageKind.LOAD_EOF:
            self.loadEOF = True
            return
        if message.kind == MessageKind.LOAD_ERROR:
            self.loadERR = True
            return

        text = message.text or ""
        if message.kind == MessageKind.LOAD_CHUNK:
            cleaned = re.sub(r"<.*?>", "", text).strip()
            if not cleaned:
                return
            for line2 in cleaned.replace("\r\n", "\n").split("\n"):
                if line2:
                    self.load_buffer.put(line2)
                    self.load_buffer_size += len(line2) + 1
            return

        # LINE
        if self.loadNUM == 0 or "|MPos" in text:
            self.parseLine(text)
            return
        cleaned_line = re.sub(r"<.*?>", "", text).strip()
        if cleaned_line:
            for line2 in cleaned_line.replace("\r\n", "\n").split("\n"):
                if line2:
                    self.load_buffer.put(line2)
                    self.load_buffer_size += len(line2) + 1

    def _link_lost(self):
        """Close when the active transport reports the link is down.

        Returns True when ``streamIO`` should leave its loop. A probe that
        raises is treated as link loss so the I/O thread cannot die with the
        session still marked open.
        """
        stream = self.stream
        if stream is None:
            return False
        try:
            up = stream.is_link_up()
        except Exception:
            logger.exception("Link probe failed — closing connection")
            up = False
        if up:
            return False
        logger.error("Transport link lost — closing connection")
        self.close()
        return True

    # ----------------------------------------------------------------------
    # thread performing I/O on serial line
    # ----------------------------------------------------------------------
    def streamIO(self):
        self._bind_session_vars()
        self.sio_status = False
        self.sio_diagnose = False
        dynamic_delay = 0.1
        tr = td = time.time()
        last_error = ""
        last_link_check = 0.0

        while not self.stop.is_set():
            if not self.stream or self.paused:
                self._stream_io_parked = True
                # Short sleep so baud-switch / file-transfer pause ends promptly.
                time.sleep(0.05)
                continue
            self._stream_io_parked = False
            t = time.time()
            # refresh machine position?
            running = self.sendNUM > 0 or self.loadNUM > 0 or self.pausing
            try:
                if not running and self.protocol_ready:
                    if t - tr > STREAM_POLL:
                        self.viewStatusReport(True)
                        tr = t
                    if self.diagnosing and t - td > DIAGNOSE_POLL:
                        self.viewDiagnoseReport(True)
                        td = t
                else:
                    tr = t
                    td = t

                if self.stream.waiting_for_recv():
                    data = self.stream.recv()
                    if data:
                        allow_wire_switch = self.sendNUM == 0 and self.loadNUM == 0
                        for message in self.comms.feed(data, allow_wire_switch=allow_wire_switch):
                            self._handle_protocol_message(message)
                        dynamic_delay = 0
                    elif self._link_lost():
                        # Readable socket/port returned no data — link is dead
                        # (e.g. TCP peer sent FIN, or USB port vanished).
                        break
                    else:
                        # Readable but empty while the link is still up. Sleep
                        # so a disagreeing probe cannot peg a core.
                        dynamic_delay = 0.05
                else:
                    # Idle fds are not "readable", so a dead USB port that
                    # returns 0 bytes, or a TCP socket the kernel has since
                    # failed, would otherwise never be probed.
                    if t - last_link_check >= LINK_CHECK_INTERVAL:
                        last_link_check = t
                        if self._link_lost():
                            break
                    if self.sendNUM == 0 and self.loadNUM == 0:
                        dynamic_delay = 0.1 if dynamic_delay >= 0.09 else dynamic_delay + 0.01
                    else:
                        dynamic_delay = 0

            except Exception:
                self.comms.reset_parser()
                exc_msg = str(sys.exc_info()[1])
                if self._baud_switch_in_progress:
                    last_error = exc_msg
                    continue
                if last_error != exc_msg:
                    self.log.put((Controller.MSG_ERROR, exc_msg))
                    last_error = exc_msg
                if self._link_lost():
                    break

            if dynamic_delay > 0:
                time.sleep(dynamic_delay)

    def parseWCSParameters(self, line):
        """Parse WCS parameters from machine response"""
        # Parse format: [G54:-123.6800,-123.6800,-123.6800,-50,0.000,25.123]
        # Extract all WCS entries from the line

        # parse the current WCS from the "get wcs" command
        get_wcs_pattern = r"\[current WCS: (G5[4-9][.1-3]*)\]"
        current_wcs_matches = re.findall(get_wcs_pattern, line)

        if current_wcs_matches:
            # if not on community firmware or rotation angle is not set,
            # the active coordinate system is tracked through the "get wcs" command
            if not self.is_community_firmware or not self._vars().get("can_rotate_wcs", False):
                self._vars()["active_coord_system"] = CNC.wcs_names.index(current_wcs_matches[0])
            return

        wcs_pattern = r"\[(G5[4-9][.1-3]*):([^]]+)\]"
        matches = re.findall(wcs_pattern, line)
        wcs_data = {}
        for wcs_code, values_str in matches:
            # Split the values by comma
            values = values_str.split(",")
            if len(values) >= 5:  # X, Y, Z, A, B, Rotation
                try:
                    x = float(values[0])
                    y = float(values[1])
                    z = float(values[2])
                    a = float(values[3])
                    b = float(values[4])  # B is always 0
                    if self.is_community_firmware and self._vars().get("can_rotate_wcs", False):
                        rotation = float(values[5])
                    else:
                        rotation = 0.0
                    wcs_data[wcs_code] = [x, y, z, a, b, rotation]  # Store only X, Y, Z, A, B, Rotation

                except (ValueError, IndexError):
                    logger.error(f"Error parsing WCS values for {wcs_code}: {values_str}")

        if wcs_data:
            self.wcs_table.update(wcs_data)
            if self.wcs_table_callback:
                self.wcs_table_callback()

        # Send the parsed data to the WCS Settings popup if it's open
        if hasattr(self, "wcs_popup_callback") and self.wcs_popup_callback:
            self.wcs_popup_callback(wcs_data)
