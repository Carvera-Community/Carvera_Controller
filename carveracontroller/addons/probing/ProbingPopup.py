import logging

from kivy.clock import Clock
from kivy.uix.modalview import ModalView

from carveracontroller.translation import tr

from ... import Controller
from .operations.Angle.AngleOperationType import AngleOperationType
from .operations.Angle.AngleSettings import AngleSettings
from .operations.Bore.BoreOperationType import BoreOperationType
from .operations.Bore.BoreSettings import BoreSettings
from .operations.Boss.BossOperationType import BossOperationType
from .operations.Boss.BossSettings import BossSettings
from .operations.Calibration.CalibrationOperationType import CalibrationOperationType
from .operations.Calibration.CalibrationSettings import CalibrationSettings
from .operations.ConfigUtils import get_machine_config_hint
from .operations.FourthAxis.FourthAxisOperationType import FourthAxisOperationType
from .operations.FourthAxis.FourthAxisSettings import FourthAxisSettings
from .operations.InsideCorner.InsideCornerOperationType import InsideCornerOperationType
from .operations.InsideCorner.InsideCornerSettings import InsideCornerSettings
from .operations.OperationsBase import OperationsBase
from .operations.OutsideCorner.OutsideCornerOperationType import OutsideCornerOperationType
from .operations.OutsideCorner.OutsideCornerSettings import OutsideCornerSettings
from .operations.ProbeTip.ProbeTipOperationType import ProbeTipOperationType
from .operations.ProbeTip.ProbeTipSettings import ProbeTipSettings
from .operations.SingleAxis.SingleAxisProbeOperationType import SingleAxisProbeOperationType
from .operations.SingleAxis.SingleAxisProbeSettings import SingleAxisProbeSettings
from .preview.ProbingPreviewPopup import ProbingPreviewPopup

logger = logging.getLogger(__name__)

from kivy.app import App

from carveracontroller.connections import visible_machine


class ProbingPopup(ModalView):
    controller: Controller

    def __init__(self, controller, **kwargs):
        self.outside_corner_settings = None
        self.inside_corner_settings = None
        self.single_axis_settings = None
        self.bore_settings = None
        self.boss_settings = None
        self.angle_settings = None
        self.probeTipSettings = None
        self.calibration_settings = None
        self.fourth_axis_settings = None
        self._settings_panels = ()
        self.controller = controller

        self.preview_popup = ProbingPreviewPopup(controller)
        self._mdi_data_bound = False
        self._preview_link_event = None
        self._preview_link_token = 0
        self.preview_popup.bind(on_dismiss=self._on_preview_dismiss)

        # wait on UI to finish loading
        Clock.schedule_once(self.delayed_bind, 0.1)

        super().__init__(**kwargs)

    def on_dismiss(self):
        App.get_running_app().root.restore_keyboard_jog_control()

    def allows_external_jog(self) -> bool:
        """Allow keyboard/pendant jog while the probing screen is open."""
        return self._is_open

    def delayed_bind(self, dt):
        self.outside_corner_settings = self.ids.outside_corner_settings
        self.inside_corner_settings = self.ids.inside_corner_settings
        self.single_axis_settings = self.ids.single_axis_settings
        self.bore_settings = self.ids.bore_settings
        self.boss_settings = self.ids.boss_settings
        self.calibration_settings = self.ids.calibration_settings_id
        self.angle_settings = self.ids.angle_settings
        self.probeTipSettings = self.ids.probeTipSettings
        self.fourth_axis_settings = self.ids.fourth_axis_settings
        self._settings_panels = (
            self.angle_settings,
            self.bore_settings,
            self.boss_settings,
            self.inside_corner_settings,
            self.outside_corner_settings,
            self.single_axis_settings,
            self.calibration_settings,
        )

    def open(self, *args, **kwargs):
        self.refresh_probe_tip_diameter_hints()
        super().open(*args, **kwargs)

    def delayed_bind_complete(self, dt):
        # self.angle_settings = self.ids.angle_settings
        # self.probeTipSettings = self.ids.probeTipSettings
        return

    def refresh_probe_tip_diameter_hints(self):
        hint = get_machine_config_hint("zprobe.probe_tip_diameter") or tr._("config")
        for settings in self._settings_panels:
            if settings and "ProbeTipDiameter" in settings.ids:
                settings.ids.ProbeTipDiameter.hint_text = hint

    def on_single_axis_probing_pressed(self, operation_key: str):
        cfg = self.single_axis_settings.get_config()
        the_op = SingleAxisProbeOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_inside_corner_probing_pressed(self, operation_key: str):
        cfg = self.inside_corner_settings.get_config()
        the_op = InsideCornerOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_outside_corner_probing_pressed(self, operation_key: str):
        cfg = self.outside_corner_settings.get_config()
        the_op = OutsideCornerOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_bore_probing_pressed(self, operation_key: str):
        cfg = self.bore_settings.get_config()
        the_op = BoreOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_boss_probing_pressed(self, operation_key: str):
        cfg = self.boss_settings.get_config()
        the_op = BossOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_angle_probing_pressed(self, operation_key: str):
        cfg = self.angle_settings.get_config()
        the_op = AngleOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_probeTip_probing_pressed(self, operation_key: str):
        cfg = self.probeTipSettings.get_config()
        the_op = ProbeTipOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_callibration_probing_pressed(self, operation_key: str):
        cfg = self.calibration_settings.get_config()
        the_op = CalibrationOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def on_fourth_axis_probing_pressed(self, operation_key: str):
        cfg = self.fourth_axis_settings.get_config()
        the_op = FourthAxisOperationType[operation_key].value
        self.show_preview(the_op, cfg)

    def show_preview(self, operation: OperationsBase, cfg):
        missing_definition = operation.get_missing_config(cfg)

        if missing_definition is None:
            gcode = operation.generate(cfg)
            self.preview_popup.gcode = gcode
            self.preview_popup.probe_preview_label = gcode
        else:
            self.preview_popup.gcode = ""
            self.preview_popup.probe_preview_label = "Missing required parameter " + missing_definition.label

        self.preview_popup.open()
        self._schedule_preview_link()

    def _schedule_preview_link(self):
        self._cancel_preview_link()
        self._preview_link_token += 1
        token = self._preview_link_token
        self._preview_link_event = Clock.schedule_once(
            lambda dt, token=token: self._on_preview_link(token),
            0.1,
        )

    def _cancel_preview_link(self):
        event = self._preview_link_event
        self._preview_link_event = None
        if event is not None:
            event.cancel()

    def _on_preview_link(self, token):
        if token != self._preview_link_token:
            return
        self._preview_link_event = None
        self.link_shared_data_with_refresh(self.preview_popup)

    def _on_preview_dismiss(self, *_args):
        self._preview_link_token += 1
        self._cancel_preview_link()
        self._unbind_mdi_data()

    def _bind_mdi_data(self, app=None):
        if self._mdi_data_bound:
            return
        if app is None:
            app = App.get_running_app()
        owner = visible_machine(app)
        if owner is None or not hasattr(owner, "bind"):
            return
        owner.bind(mdi_data=self._on_mdi_data)
        self._mdi_owner = owner
        self._mdi_data_bound = True

    def _unbind_mdi_data(self):
        if not self._mdi_data_bound:
            return
        owner = getattr(self, "_mdi_owner", None)
        if owner is not None:
            owner.unbind(mdi_data=self._on_mdi_data)
        self._mdi_owner = None
        self._mdi_data_bound = False

    def _on_mdi_data(self, _instance, _value):
        self.on_mdi_data_changed(self.preview_popup)

    def link_shared_data_with_refresh(self, popup):
        app = App.get_running_app()
        owner = visible_machine(app)
        if owner is None:
            return
        owner.mdi_data.clear()
        try:
            popup.ids.manual_rvPopup.data = owner.mdi_data
        except IndexError:
            logger.error("Recycle view layout change ignored")

        self._bind_mdi_data(app)

    def on_mdi_data_changed(self, popup):
        try:
            popup.ids.manual_rvPopup.refresh_from_data()
            Clock.schedule_once(lambda dt: self.scroll_to_bottom(popup.ids.manual_rvPopup), 0.01)
        except Exception as e:
            print("Popup refresh failed:", e)

    def scroll_to_bottom(self, rv):
        try:
            Clock.schedule_once(lambda dt: setattr(rv, "scroll_y", 0), 0.01)
        except Exception as e:
            print("Scroll failed:", e)
