import logging
import math
import os
import re
import types
from typing import cast

from carveracontroller.cnc_session import install_cnc_vars
from carveracontroller.ui.themes import BASE_THEME, gcode_syntax_colors, load_palette

logger = logging.getLogger(__name__)

PARENPAT = re.compile(r"(\(.*?\))")
SEMIPAT = re.compile(r"(;.*)")
CMDPAT = re.compile(r"([A-Za-z]+)")

# G20 = inches, G21 = mm
DOCUMENT_UNIT_PATTERN = re.compile(r"\bG0*2([01])\b", re.IGNORECASE)
DOCUMENT_UNIT_DETECT_MAX_LINES = 1000

_O_KEYWORDS = r"elseif|endwhile|endrepeat|endsub|endif|continue|" r"repeat|while|break|call|else|sub|do|if"
OCODE_PATTERN = re.compile(r"(?:^|\s)[Oo]\d+\s+(?:" + _O_KEYWORDS + r")\b")

_MATH_KEYWORDS_COMPACT = r"xor|and|nor|mod|eq|ne|gt|ge|lt|le|or"
_MATH_KEYWORDS_FUNCTIONS = r"sqrt|round|asin|acos|atan|sin|cos|tan|abs|fix|fup|ln|exp"
_MATH_KEYWORDS_SPACED = (
    r"sqrt|round|asin|acos|atan|xor|and|nor|mod|" r"sin|cos|tan|abs|fix|fup|exp|" r"eq|ne|gt|ge|lt|le|ln|or"
)

GCODE_TOKEN_RE = re.compile(
    r"(?P<comment>\(.*?\)|;.*)"  # paren or semicolon comment
    r"|(?:^|\s)(?P<o_label>[Oo]\d+)(?=\s+(?:" + _O_KEYWORDS + r")\b)"  # O-codes labels
    r"|(?P<o_keyword>\b(?:" + _O_KEYWORDS + r")\b)"  # O-codes keywords
    r"|(?P<param_ref>#\d+)"  # parameter variables
    r"|(?P<math_keyword>(?:(?<=[\d#\]%\)])(?:"
    + _MATH_KEYWORDS_COMPACT
    + r")(?=[\d#\[\(])"  # compact form keywords (ex: 5eq5, 1and1)
    r"|(?<![A-Za-z])(?:" + _MATH_KEYWORDS_FUNCTIONS + r")(?=\[)"  # functions keywords (ex: sin[45])
    r"|\b(?:" + _MATH_KEYWORDS_SPACED + r")\b))"  # spaced keywords (ex: #100 gt 5)
    r"|(?P<g_command>[Gg]\d+\.?\d*)"  # G command
    r"|(?P<m_command>[Mm]\d+\.?\d*)"  # M command
    r"|(?P<coordinate>[XYZAxyza][-+]?\d*\.?\d*)"  # coordinate axis
    r"|(?P<feedrate>[Ff][-+]?\d*\.?\d*)"  # feed rate
    r"|(?P<spindle>[Ss][-+]?\d*\.?\d*)"  # spindle speed
    r"|(?P<tool>[Tt]\d+)"  # tool number
    r"|(?P<line_number>[Nn]\d+)"  # line number
    r"|(?P<parameter>[IJKPRHLDQEijkprhldqe][-+]?\d*\.?\d*)"  # other parameters
)

M118_HIGHLIGHT_STOP = re.compile(r"[Mm]118(?!\.\d)\b")

# Dark-theme syntax colors. Callers that have a live theme pass their own map.
GCODE_DEFAULT_COLORS = gcode_syntax_colors(load_palette(BASE_THEME))


def escape_gcode_markup(text):
    """Escape characters that Kivy label markup interprets."""
    return text.replace("&", "&amp;").replace("[", "&bl;").replace("]", "&br;")


def highlight_gcode_line(line, colors=None):
    """Return *line* wrapped in Kivy ``[color]`` markup tags.

    *colors* is an optional dict mapping category names (see
    ``GCODE_DEFAULT_COLORS``) to ``#RRGGBB`` hex strings.  Missing keys
    fall back to the built-in defaults; pass ``None`` to use defaults for
    everything.
    """
    if colors is None:
        effective = GCODE_DEFAULT_COLORS
    else:
        effective = {**GCODE_DEFAULT_COLORS, **colors}

    highlight_end = len(line)
    m118 = M118_HIGHLIGHT_STOP.search(line)
    if m118:
        highlight_end = m118.end()

    result = []
    pos = 0
    for m in GCODE_TOKEN_RE.finditer(line, 0, highlight_end):
        if m.start() > pos:
            result.append(escape_gcode_markup(line[pos : m.start()]))

        group_name = m.lastgroup
        if group_name and m.start(group_name) != -1:
            token_text = m.group(group_name)
        else:
            token_text = m.group()

        hex_color = effective.get(group_name, "#C8C8C8")
        result.append(f"[color={hex_color}]{escape_gcode_markup(token_text)}[/color]")
        pos = m.end()

    if pos < highlight_end:
        result.append(escape_gcode_markup(line[pos:highlight_end]))
    if highlight_end < len(line):
        result.append(escape_gcode_markup(line[highlight_end:]))
    return "".join(result)


def detect_document_unit(lines):
    """Return ``"in"`` or ``"mm"`` from the first G20/G21 in *lines*.
    Can be used to display things like the tool table dimensions in the correct unit.
    Defaults to ``"mm"`` when no unit command is found (or only inside comments).
    """
    for count, line in enumerate(lines):
        if count >= DOCUMENT_UNIT_DETECT_MAX_LINES:
            break
        stripped = SEMIPAT.sub("", PARENPAT.sub("", line))
        match = DOCUMENT_UNIT_PATTERN.search(stripped)
        if match:
            unit = "in" if match.group(1) == "0" else "mm"
            logger.info(f"Detected document unit '{unit}' from {match.group(0)} on line {count + 1}")
            return unit

    logger.info(f"No G20/G21 found in the first {DOCUMENT_UNIT_DETECT_MAX_LINES} lines; assuming document unit 'mm'")
    return "mm"


def unit_scale_to_mm(unit):
    """Return the multiplier that converts *unit* lengths into millimetres."""
    return 25.4 if unit == "in" else 1.0


XY = 0
XZ = 1
YZ = 2

# Detect off-axis Y (feed moves with max |Y| above the tolerancy threshold).
# This is used by the stock simulator to determine the default carver mode of 4 axis jobs.
OFF_AXIS_Y_TOL_MM = 1.0
OFF_AXIS_Y_OUTLIER_FRAC = 0.05

LASER_TOOL_NUMBER = 8888
ZPROBE_TOOL_NUMBER = 0
PROBE_TOOLS_RANGE_START = 999990
PROBE_TOOLS_RANGE_END = 999999
PROBE_3D_TOOL_NUMBER = PROBE_TOOLS_RANGE_START


def is_probe_tools_range(tool_num):
    """True if *tool_num* is in the firmware probe tool number range."""
    try:
        n = int(tool_num)
    except (TypeError, ValueError):
        return False
    return PROBE_TOOLS_RANGE_START <= n <= PROBE_TOOLS_RANGE_END


# ===============================================================================
# Command operations on a CNC
# ===============================================================================
class CNC:
    has_4axis = False
    can_rotate_wcs = False
    inch = False
    travel_x = 340
    travel_y = 240
    travel_z = 140
    feedmax_x = 3000
    feedmax_y = 3000
    feedmax_z = 2000
    feedmax_a = 2000
    accuracy = 0.01  # sagitta error during arc conversion
    digits = 4
    startup = "G90"
    stdexpr = False  # standard way of defining expressions with []
    comment = ""  # last parsed comment
    developer = False
    drozeropad = 0
    curr_tool = 0
    coordinates = []  # list of coordinates
    laser_names = ["laser_module_offset_x", "laser_module_offset_y"]
    coord_names = [
        "anchor1_x",
        "anchor1_y",
        "anchor2_offset_x",
        "anchor2_offset_y",
        "anchor_width",
        "anchor_length",
        "worksize_x",
        "worksize_y",
        "clearance_x",
        "clearance_y",
        "clearance_z",
        "rotation_offset_x",
        "rotation_offset_y",
    ]
    wcs_names = ["G54", "G55", "G56", "G57", "G58", "G59", "G59.1", "G59.2", "G59.3"]
    vars = {
        "prbx": 0.0,
        "prby": 0.0,
        "prbz": 0.0,
        "prbcmd": "G38.2",
        "prbfeed": 10.0,
        "errline": "",
        "wx": 0.0,
        "wy": 0.0,
        "wz": 0.0,
        "wa": 0.0,
        "mx": 0.0,
        "my": 0.0,
        "mz": 0.0,
        "ma": 0.0,
        "wcox": 0.0,
        "wcoy": 0.0,
        "wcoz": 0.0,
        "active_coord_system": 0,
        "rotation_angle": 0,
        "curfeed": 0.0,
        "curspindle": 0.0,
        "spindletemp": 0.0,
        "lasermode": 0,
        "laserstate": 0,
        "lasertesting": 0,
        "laserpower": 0.0,
        "laserscale": 0.0,
        "max_delta": 0.0,
        # |CC:mode,radius,nominal_diameter,wear from community firmware.
        # mode is 0 (off), 41 (G41 left), or 42 (G42 right).
        "cutter_comp_mode": 0,
        "cutter_comp_radius": 0.0,
        "tool_diameter": 0.0,
        "tool_diameter_wear": 0.0,
        "laser_module_offset_x": -37.3,
        "laser_module_offset_y": 4.8,
        "tarspindle": 0.0,
        "_camwx": 0.0,
        "_camwy": 0.0,
        "G": [],
        "motion": "G0",
        "WCS": "G54",
        "plane": "G17",
        "feedmode": "G94",
        "distance": "G90",
        "arc": "G91.1",
        "units": "G20",
        "cutter": "",
        "tlo": 0.0,
        "target_tool": -1,
        "target_collet_size": 0,
        "program": "M0",
        "spindle": "M5",
        "coolant": "M9",
        "playedlines": 0,
        "playedpercent": 0,
        "playedseconds": 0,
        "abort_requested": False,
        "atc_state": 0,
        "tool": 0,
        "feed": 0.0,
        "rpm": 0.0,
        "wpvoltage": 0.0,
        "halt_reason": 1,
        "alarm_message": "",
        "planner": 0,
        "rxbytes": 0,
        "tarfeed": 0.0,
        "OvFeed": 100,  # Override status
        "OvRapid": 100,
        "OvSpindle": 100,
        "vacuummode": 0,
        "extoutmode": 0,
        "autoblowmode": 0,
        "autobedcleanmode": 0,
        "ionizermode": 0,
        # Z1 |E: timelapse suffix. tl_status is 1 only after a status report includes it.
        "tl_status": 0,
        "tl_transfer": 0,
        "tl_requested": 0,
        "tl_recording": 0,
        "tl_sd_used": 0,
        "tl_sd_total": 0,
        "ota_phase": 0,
        "ota_progress": 0,
        "_OvChanged": False,
        "_OvFeed": 100,  # Override target values
        "_OvRapid": 100,
        "_OvSpindle": 100,
        "version": "",
        "running": False,
        # Basic coordinates
        "anchor1_x": -360.158,
        "anchor1_y": -234.568,
        "anchor2_offset_x": 90.0,
        "anchor2_offset_y": 45,
        "anchor_width": 15.0,
        "anchor_length": 100.0,
        "worksize_x": 340.0,
        "worksize_y": 240.0,
        "clearance_x": -75.0,
        "clearance_y": -3.0,
        "clearance_z": -3.0,
        # rotation coordinates
        "rotation_base_width": 330.0,
        "rotation_base_height": 102.5,
        "rotation_head_width": 7.0,
        "rotation_head_height": 102.5,
        "rotation_chuck_dia": 50.0,
        "rotation_chuck_interval": 4.0,
        "rotation_chuck_width": 40.0,
        "rotation_tail_width": 70.0,
        "rotation_tail_height": 30.0,
        "rotation_offset_x": -8.0,
        "rotation_offset_y": 37.5,
        "rotation_offset_z": 22.5,
        # diagnose states
        "sw_spindle": 0,
        "sw_spindlefan": 0,
        "sw_vacuum": 0,
        "sw_light": 0,
        "sw_tool_sensor_pwr": 0,
        "sw_air": 0,
        "sw_wp_charge_pwr": 0,
        "sl_spindle": 0,
        "sl_spindlefan": 0,
        "sl_vacuum": 0,
        "sl_laser": 0,
        "st_x_min": 0,
        "st_x_max": 0,
        "st_y_min": 0,
        "st_y_max": 0,
        "st_z_max": 0,
        "st_atc_home": 0,
        "st_probe": 0,
        "st_calibrate": 0,
        "st_cover": 0,
        "st_tool_sensor": 0,
        "st_e_stop": 0,
        # Machine model/feature flags updated from status or model command
        "MachineModel": 1,
        "FuncSetting": 0,
        "inch_mode": 0,
        "absolute_mode": 0,
        "can_rotate_wcs": False,
    }

    # ----------------------------------------------------------------------
    def __init__(self):
        self.init()

    # ----------------------------------------------------------------------
    def __getitem__(self, name):
        return CNC.vars[name]

    # ----------------------------------------------------------------------
    def __setitem__(self, name, value):
        CNC.vars[name] = value

    # ----------------------------------------------------------------------
    def initPath(self, x=None, y=None, z=None, a=None):
        self.x = self.xval = 0 if x is None else x
        self.y = self.yval = 0 if y is None else y
        self.z = self.zval = 0 if z is None else z
        self.a = self.aval = 0 if a is None else a
        self.ival = self.jval = self.kval = 0.0
        self.uval = self.vval = self.wval = 0.0
        self.dx = self.dy = self.dz = self.da = 0.0
        self.di = self.dj = self.dk = 0.0
        self.rval = 0.0
        self.pval = 0.0
        self.qval = 0.0
        self.unit = 1.0
        self.mval = 0
        self.lval = 1
        self.tool = 0
        self.tool_cmd = False

        self.absolute = True  # G90/G91     absolute/relative motion
        self.arcabsolute = False  # G90.1/G91.1 absolute/relative arc
        self.retractz = True  # G98/G99     retract to Z or R
        self.gcode = None
        self.plane = XY
        self.feed = 0  # Actual gcode feed rate (not to confuse with cutfeed
        self.speed = 0  # Spindle RPM
        self.totalLength = 0.0
        self.totalTime = 0.0
        self.coordinates = []
        self.last_xyz = (-10000, -10000, -10000)
        self.has_motion = False
        self.feed_move_count = 0
        self.off_axis_y_count = 0

    # ----------------------------------------------------------------------
    def _safe_z_wcs(self):
        """WCS Z equivalent of coordinate.clearance_z (MCS clearance height from config.txt)."""
        return float(CNC.vars.get("clearance_z", -3.0)) - CNC.vars.get("wcoz", 0.0)

    # ----------------------------------------------------------------------
    def resetMargins(self):
        CNC.vars["xmin"] = CNC.vars["ymin"] = CNC.vars["zmin"] = 1000000.0
        CNC.vars["xmax"] = CNC.vars["ymax"] = CNC.vars["zmax"] = -1000000.0

    # ----------------------------------------------------------------------
    # @return line in broken a list of commands, None if empty or comment
    # ----------------------------------------------------------------------
    def parseLine(self, line, line_no):
        # skip empty lines
        if len(line) == 0 or line[0] in ("%", "(", "#", ";"):
            return
        # remove comments
        line = PARENPAT.sub("", line)
        line = SEMIPAT.sub("", line)
        # M118 prints the remainder of the line as text; do not parse it as G-code
        m118 = M118_HIGHLIGHT_STOP.search(line)
        if m118:
            line = line[: m118.end()]
        # remove spaces
        line = line.replace(" ", "")
        # Insert space before each command
        line = CMDPAT.sub(r" \1", line).lstrip()
        cmds = line.split()
        if cmds is None:
            return

        # start motion
        self.motionStart(cmds)

        if 460 <= self.mval <= 469:
            # probing macros and M468: their X, Y, Z words are parameters, not a move
            self.probingCommand(cmds)
            return

        # calculate path
        xyzs = self.motionPath()

        if not self.has_motion and self.gcode in (0, 1, 2, 3):
            # Parser assumes the machine starts at WCS origin; skip visualising
            # travel from that assumed position on the first motion command.
            # A zero-length first move (e.g. G1 X0 Y0 already at origin) still
            # counts, so the next real move is drawn instead of being collapsed.
            self.has_motion = True
            if len(xyzs) > 0:
                end = xyzs[-1]
                if not self.z_command:
                    # Playback reaches clearance height (coordinate.clearance_z) before the first XY move.
                    safe_z = self._safe_z_wcs()
                    end = (end[0], end[1], safe_z, end[3])
                    self.zval = safe_z
                xyzs = [end]
        elif len(xyzs) > 0 and not self.has_motion:
            self.has_motion = True
            if self.gcode in (81, 82, 83, 85, 86, 89) and len(xyzs) > 1:
                xyzs = xyzs[1:]

        if len(xyzs) > 0:
            for xyz in xyzs:
                if xyz != self.last_xyz:
                    self.last_xyz = xyz
                    self.coordinates.append(
                        [
                            xyz[0],
                            xyz[1],
                            xyz[2],
                            xyz[3],
                            0 if self.gcode == 0 or self.speed < 0.001 else 1,
                            line_no,
                            self.tool,
                            self.feed,
                            self.speed,
                        ]
                    )
                    # self.coordinates.append('X: {} Y: {} Z: {} A: {} Color: {} Line: {} Tool: {}'.format(
                    #     xyz[0],
                    #     xyz[1],
                    #     xyz[2],
                    #     xyz[3],
                    #     'Red' if self.gcode == 0 or self.speed < 0.001 else 'Green',
                    #     line_no,
                    #     self.tool))

            if self.gcode != 0:
                self.pathMargins(xyzs)
            self._count_feed_y_axis(xyzs)

        # a move without path, to where the tool already is, also counts for its WCS; G38 probing
        # moves and the feed moves of a probe cut nothing
        if not self.machine_coordinates and (
            xyzs or (self.gcode in (0, 1, 2, 3) and any(cmd[0].upper() in "XYZA" for cmd in cmds))
        ):
            self.wcsExtents(xyzs, self.gcode in (1, 2, 3) and not is_probe_tools_range(self.tool))

        # end motion
        self.motionEnd()

    # ----------------------------------------------------------------------
    # Create path for one g command
    # ----------------------------------------------------------------------
    def motionStart(self, cmds):
        self.mval = 0  # reset m command
        self.tool_cmd = False
        self.z_command = False
        self.machine_coordinates = False  # G53 on this line
        for cmd in cmds:
            c = cmd[0].upper()
            try:
                value = float(cmd[1:])
            except:
                value = 0

            if c == "X":
                self.xval = value * self.unit
                if not self.absolute:
                    self.xval += self.x
                self.dx = self.xval - self.x

            elif c == "Y":
                self.yval = value * self.unit
                if not self.absolute:
                    self.yval += self.y
                self.dy = self.yval - self.y

            elif c == "Z":
                self.z_command = True
                self.zval = value * self.unit
                if not self.absolute:
                    self.zval += self.z
                self.dz = self.zval - self.z

            elif c == "A":
                self.has_4axis = True
                self.aval = (
                    value * self.unit * -1
                )  # Right Hand Rule rotation. A+ movement when looking at rotary jaws is CCW rotation
                if not self.absolute:
                    self.aval += self.a
                self.da = self.aval - self.a

            elif c == "F":
                self.feed = value * self.unit

            elif c == "S":
                self.speed = value

            elif c == "G":
                gcode = int(value)
                decimal = int(round((value - gcode) * 10))

                # Execute immediately
                if gcode in (4, 10, 53, 54, 55, 56, 57, 58, 59):
                    # do nothing but don't record to motion
                    if gcode == 53:
                        self.machine_coordinates = True
                    elif gcode >= 54:
                        name = "G59.%d" % decimal if gcode == 59 and decimal else "G%d" % gcode
                        if name in self.wcs_names:
                            self.wcs = name
                elif gcode == 17:
                    self.plane = XY
                elif gcode == 18:
                    self.plane = XZ
                elif gcode == 19:
                    self.plane = YZ
                elif gcode == 20:  # Switch to inches
                    if CNC.inch:
                        self.unit = 1.0
                    else:
                        self.unit = 25.4
                elif gcode == 21:  # Switch to mm
                    if CNC.inch:
                        self.unit = 1.0 / 25.4
                    else:
                        self.unit = 1.0
                elif gcode == 80:
                    # turn off canned cycles
                    self.gcode = None
                    self.dz = 0
                    self.zval = self.z
                elif gcode == 90:
                    if decimal == 0:
                        self.absolute = True
                    elif decimal == 1:
                        self.arcabsolute = True
                elif gcode == 91:
                    if decimal == 0:
                        self.absolute = False
                    elif decimal == 1:
                        self.arcabsolute = False
                elif gcode in (93, 94, 95):
                    CNC.vars["feedmode"] = gcode
                elif gcode == 98:
                    self.retractz = True
                elif gcode == 99:
                    self.retractz = False
                else:
                    self.gcode = gcode

            elif c == "I":
                self.ival = value * self.unit
                if self.arcabsolute:
                    self.ival -= self.x

            elif c == "J":
                self.jval = value * self.unit
                if self.arcabsolute:
                    self.jval -= self.y

            elif c == "K":
                self.kval = value * self.unit
                if self.arcabsolute:
                    self.kval -= self.z

            elif c == "L":
                self.lval = int(value)

            elif c == "M":
                self.mval = int(value)
                if self.mval == 321:
                    self.tool = LASER_TOOL_NUMBER
                    self.speed = 0  # Laser S is different from mill RPM

            elif c == "N":
                pass

            elif c == "P":
                self.pval = value

            elif c == "Q":
                self.qval = value * self.unit

            elif c == "R":
                self.rval = value * self.unit

            elif c == "T":
                # T of the probing macros and M468 is a tolerance, not a tool
                if not 460 <= self.mval <= 469:
                    self.tool = int(value)
                    self.tool_cmd = True

            elif c == "U":
                self.uval = value * self.unit

            elif c == "V":
                self.vval = value * self.unit

            elif c == "W":
                self.wval = value * self.unit

    # ----------------------------------------------------------------------
    # Return center x, y, z, r for arc motions 2,3 and set self.rval
    # ----------------------------------------------------------------------
    def motionCenter(self):
        if self.rval > 0.0:
            if self.plane == XY:
                x = self.x
                y = self.y
                xv = self.xval
                yv = self.yval
            elif self.plane == XZ:
                x = self.x
                y = self.z
                xv = self.xval
                yv = self.zval
            else:
                x = self.y
                y = self.z
                xv = self.yval
                yv = self.zval

            ABx = xv - x
            ABy = yv - y
            Cx = 0.5 * (x + xv)
            Cy = 0.5 * (y + yv)
            AB = math.sqrt(ABx**2 + ABy**2)
            try:
                OC = math.sqrt(self.rval**2 - AB**2 / 4.0)
            except:
                OC = 0.0
            if self.gcode == 2:
                OC = -OC  # CW
            if AB != 0.0:
                return Cx - OC * ABy / AB, Cy + OC * ABx / AB
            # Error!!!
            return x, y
        # Center
        xc = self.x + self.ival
        yc = self.y + self.jval
        zc = self.z + self.kval
        self.rval = math.sqrt(self.ival**2 + self.jval**2 + self.kval**2)

        if self.plane == XY:
            return xc, yc
        if self.plane == XZ:
            return xc, zc
        return yc, zc

    # ----------------------------------------------------------------------
    # Create path for one g command
    # ----------------------------------------------------------------------
    def motionPath(self):
        xyz = []

        # Execute g-code
        if self.gcode in (0, 1):  # fast move or line
            if self.dx != 0.0 or self.dy != 0.0 or self.dz != 0.0 or self.da != 0.0:
                # 3-axis move: directly use target position
                # A axis rotation: densify so the helix around X stays within the same sagitta budget as G2/G3 (CNC.accuracy).
                if abs(self.da) < 1e-12:
                    xyz.append((self.xval, self.yval, self.zval, self.aval))
                else:
                    steps = self._rotary_sagitta_steps()
                    for i in range(1, steps + 1):
                        t = i / steps
                        x = self.x + t * self.dx
                        y = self.y + t * self.dy
                        z = self.z + t * self.dz
                        a = self.a + t * self.da
                        xyz.append((x, y, z, a))

        elif self.gcode in (2, 3):  # CW = 2, CCW = 3 circle
            uc, vc = self.motionCenter()

            gcode = self.gcode
            if self.plane == XY:
                u0 = self.x
                v0 = self.y
                w0 = self.z
                a0 = self.a
                u1 = self.xval
                v1 = self.yval
                w1 = self.zval
                a1 = self.aval
            elif self.plane == XZ:
                u0 = self.x
                v0 = self.z
                w0 = self.y
                a0 = self.a
                u1 = self.xval
                v1 = self.zval
                w1 = self.yval
                a1 = self.aval
                gcode = 5 - gcode  # flip 2-3 when XZ plane is used
            else:
                u0 = self.y
                v0 = self.z
                w0 = self.x
                a0 = self.a
                u1 = self.yval
                v1 = self.zval
                w1 = self.xval
                a1 = self.aval
            phi0 = math.atan2(v0 - vc, u0 - uc)
            phi1 = math.atan2(v1 - vc, u1 - uc)
            try:
                sagitta = 1.0 - CNC.accuracy / self.rval
            except ZeroDivisionError:
                sagitta = 0.0
            if sagitta > 0.0:
                df = 2.0 * math.acos(sagitta)
                df = min(df, math.pi / 4.0)
            else:
                df = math.pi / 4.0

            # Interpolate A axis
            da = a1 - a0
            dphi = phi1 - phi0 if (phi1 - phi0) != 0 else 1e-9  # avoid division by zero

            if gcode == 2:
                if phi1 >= phi0 - 1e-10:
                    phi1 -= 2.0 * math.pi
                ws = (w1 - w0) / (phi1 - phi0)
                as_ = da / (phi1 - phi0)
                phi = phi0 - df
                while phi > phi1:
                    u = uc + self.rval * math.cos(phi)
                    v = vc + self.rval * math.sin(phi)
                    w = w0 + (phi - phi0) * ws
                    a = a0 + (phi - phi0) * as_
                    if self.plane == XY:
                        xyz.append((u, v, w, a))
                    elif self.plane == XZ:
                        xyz.append((u, w, v, a))
                    else:
                        xyz.append((w, u, v, a))
                    phi -= df
            else:
                if phi1 <= phi0 + 1e-10:
                    phi1 += 2.0 * math.pi
                ws = (w1 - w0) / (phi1 - phi0)
                as_ = da / (phi1 - phi0)
                phi = phi0 + df
                while phi < phi1:
                    u = uc + self.rval * math.cos(phi)
                    v = vc + self.rval * math.sin(phi)
                    w = w0 + (phi - phi0) * ws
                    a = a0 + (phi - phi0) * as_
                    if self.plane == XY:
                        xyz.append((u, v, w, a))
                    elif self.plane == XZ:
                        xyz.append((u, w, v, a))
                    else:
                        xyz.append((w, u, v, a))
                    phi += df

            xyz.append((self.xval, self.yval, self.zval, self.aval))

        elif self.gcode == 4:  # Dwell
            pass
            # self.totalTime += self.pval

        elif self.gcode in (81, 82, 83, 85, 86, 89):  # Canned cycles
            # FIXME Assuming only on plane XY
            if self.absolute:
                # FIXME is it correct?
                self.lval = 1
                if self.retractz:
                    clearz = max(self.rval, self.z)
                else:
                    clearz = self.rval
                drill = self.zval
            else:
                clearz = self.z + self.rval
                drill = clearz + self.dz

            x, y, z, a = self.x, self.y, self.z, self.a
            xyz.append((x, y, z, a))
            if z != clearz:
                z = clearz
                xyz.append((x, y, z, a))
            for l in range(self.lval):
                # Rapid move parallel to XY
                x += self.dx
                y += self.dy
                xyz.append((x, y, z, a))

                # Rapid move parallel to clearz
                if self.z > clearz:
                    xyz.append((x, y, clearz, a))

                # Drill to z
                xyz.append((x, y, drill, a))

                # Move to original position
                z = clearz
                xyz.append((x, y, z, a))  # ???
        return xyz

    def _rotary_sagitta_steps(self):
        """Samples along ΔA so world-space helix sagitta stays within ``CNC.accuracy``"""
        r = max(math.hypot(self.y, self.z), math.hypot(self.yval, self.zval), 1e-9)
        da_rad = abs(math.radians(self.da))
        try:
            sagitta = 1.0 - CNC.accuracy / r
        except ZeroDivisionError:
            sagitta = 0.0
        if 0.0 < sagitta < 1.0:
            df = 2.0 * math.acos(sagitta)
            df = min(df, math.pi / 4.0)
        else:
            df = math.pi / 4.0
        if df < 1e-12:
            df = math.pi / 4.0
        return max(int(math.ceil(da_rad / df)), 1)

    # ----------------------------------------------------------------------
    # move to end position
    # ----------------------------------------------------------------------
    def motionEnd(self):
        if self.gcode in (0, 1, 2, 3):
            self.x = self.xval
            self.y = self.yval
            self.z = self.zval
            self.a = self.aval
            self.dx = 0
            self.dy = 0
            self.dz = 0
            self.da = 0
            if self.gcode >= 2:  # reset at the end
                self.rval = self.ival = self.jval = self.kval = 0.0

        elif self.gcode in (28, 30, 92):
            self.x = 0.0
            self.y = 0.0
            self.z = 0.0
            self.a = 0.0
            self.dx = 0
            self.dy = 0
            self.dz = 0
            self.da = 0

        # FIXME L is not taken into account for repetitions!!!
        elif self.gcode in (81, 82, 83):
            # FIXME Assuming only on plane XY
            if self.absolute:
                self.lval = 1
                if self.retractz:
                    retract = max(self.rval, self.z)
                else:
                    retract = self.rval
                drill = self.zval
            else:
                retract = self.z + self.rval
                drill = retract + self.dz

            self.x += self.dx * self.lval
            self.y += self.dy * self.lval
            self.z = retract

            self.xval = self.x
            self.yval = self.y
            self.dx = 0
            self.dy = 0
            self.dz = drill - retract

    # ----------------------------------------------------------------------
    def _count_feed_y_axis(self, xyzs):
        """Count 4-axis feed moves that leave Y=0 (index jobs vs wrapping)."""
        if not self.has_4axis or self.gcode in (None, 0) or not xyzs:
            return
        self.feed_move_count += 1
        if self.gcode in (2, 3):
            max_abs_y = abs(self.y)
            for xyz in xyzs:
                ay = abs(xyz[1])
                if ay > max_abs_y:
                    max_abs_y = ay
        else:
            max_abs_y = max(abs(self.y), abs(self.yval))
        if max_abs_y > OFF_AXIS_Y_TOL_MM:
            self.off_axis_y_count += 1

    @property
    def has_off_axis_y(self):
        """True when more than 5% of 4-axis feed moves left Y=0 (index vs wrapping)."""
        n_feed = self.feed_move_count
        if n_feed <= 0:
            return False
        return self.off_axis_y_count > OFF_AXIS_Y_OUTLIER_FRAC * n_feed

    # ----------------------------------------------------------------------
    def pathMargins(self, xyzs):
        for xyz in xyzs:
            CNC.vars["xmin"] = min(CNC.vars["xmin"], xyz[0])
            CNC.vars["xmax"] = max(CNC.vars["xmax"], xyz[0])
            CNC.vars["ymin"] = min(CNC.vars["ymin"], xyz[1])
            CNC.vars["ymax"] = max(CNC.vars["ymax"], xyz[1])
            CNC.vars["zmin"] = min(CNC.vars["zmin"], xyz[2])
            CNC.vars["zmax"] = max(CNC.vars["zmax"], xyz[2])

    # ----------------------------------------------------------------------
    def probingCommand(self, cmds):
        """
        A probing or calibration macro (M460 to M469) with its parameters: undo the target motionStart
        took from them. For an M468 S1 that writes a WCS without feed moves yet, note (wcs, written
        wcs): the origin of the written WCS is only known once the job ran up to there.
        """
        self.xval, self.yval, self.zval, self.aval = self.x, self.y, self.z, self.a
        self.dx = self.dy = self.dz = self.da = 0
        self.wcs_extents.setdefault(self.wcs, None)
        if self.mval != 468:
            return
        try:
            words = {cmd[0].upper(): int(float(cmd[1:])) for cmd in cmds if cmd[0].upper() in "PS"}
        except ValueError:
            return
        # the firmware writes only with S1 and one of X, Y, Z or R; D and E are only checked
        if words.get("S") != 1 or not any(cmd[0].upper() in "XYZR" for cmd in cmds):
            return
        # P0 or no P writes the active WCS
        p = words.get("P", 0)
        if 1 <= p <= len(self.wcs_names):
            write = (self.wcs, self.wcs_names[p - 1])
            if not self.wcs_extents.get(write[1]) and write not in self.wcs_writes:
                self.wcs_writes.append(write)

    # ----------------------------------------------------------------------
    def wcsExtents(self, xyzs, feed):
        """
        The work coordinate systems the program moves in, in the order it first moves in them, with
        the XY extents of their feed moves: {name: [xmin, xmax, ymin, ymax] or None}. The name None
        is the WCS active when the program starts, before it selects one.
        """
        extents = self.wcs_extents.setdefault(self.wcs, None)
        if not feed:
            return
        for xyz in xyzs:
            if extents is None:
                extents = self.wcs_extents[self.wcs] = [xyz[0], xyz[0], xyz[1], xyz[1]]
            extents[0] = min(extents[0], xyz[0])
            extents[1] = max(extents[1], xyz[0])
            extents[2] = min(extents[2], xyz[1])
            extents[3] = max(extents[3], xyz[1])

    # ----------------------------------------------------------------------
    def programWCS(self, start):
        """
        The WCS the program moves in, in program order, with the XY extents of their feed moves:
        [(name, [xmin, xmax, ymin, ymax] or None)]. Moves before the program selects a WCS run in
        the start WCS.
        """
        merged = {}
        for name, extents in self.wcs_extents.items():
            name = name or start
            known = merged.get(name)
            if known is None:
                merged[name] = list(extents) if extents else None
            elif extents:
                merged[name] = [
                    min(known[0], extents[0]),
                    max(known[1], extents[1]),
                    min(known[2], extents[2]),
                    max(known[3], extents[3]),
                ]
        return list(merged.items())

    # ----------------------------------------------------------------------
    def programWCSWrites(self, start):
        """
        (wcs, written wcs) for each WCS an M468 of the program writes from another WCS before the
        written one has feed moves: its origin now is not the one it cuts with.
        """
        return [(writer or start, name) for writer, name in self.wcs_writes if (writer or start) != name]

    # ----------------------------------------------------------------------
    @staticmethod
    def wcsToMachine(origin, x, y):
        """Machine X, Y of the point x, y of the WCS with origin (machine X, Y, rotation)."""
        ox, oy, rotation = origin
        c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
        return ox + c * x - s * y, oy + s * x + c * y

    # ----------------------------------------------------------------------
    @staticmethod
    def machineToWCS(origin, x, y):
        """Point of the WCS with origin (machine X, Y, rotation) at machine X, Y."""
        ox, oy, rotation = origin
        c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
        return c * (x - ox) + s * (y - oy), c * (y - oy) - s * (x - ox)

    # ----------------------------------------------------------------------
    # init CNC
    # ----------------------------------------------------------------------
    def init(self, filename=None):
        self.has_4axis = False
        self.wcs = None
        self.wcs_extents = {}
        self.wcs_writes = []
        self.initPath()
        self.resetMargins()

    # ----------------------------------------------------------------------
    # get document margins
    # ----------------------------------------------------------------------
    def getMargins(self):
        # Get bounding box of document
        minx, miny, maxx, maxy = 0, 0, 0, 0
        for i, block in enumerate(self.tool_blocks):
            paths = self.toPath(i)
            for path in paths:
                minx2, miny2, maxx2, maxy2 = path.bbox()
                minx, miny, maxx, maxy = min(minx, minx2), min(miny, miny2), max(maxx, maxx2), max(maxy, maxy2)
        return minx, miny, maxx, maxy

    # ----------------------------------------------------------------------
    # get wcs names
    # ----------------------------------------------------------------------
    def getWCSNames(self):
        return self.wcs_names

    # ----------------------------------------------------------------------
    def fmt(self, c, v, d=None):
        return self.cnc.fmt(c, v, d)


# The proxy behaves as the dict the rest of the app reads and writes.
CNC.vars = cast(dict[str, object], install_cnc_vars(CNC.vars))
