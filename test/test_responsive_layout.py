# -*- coding: utf-8 -*-
"""
Responsive compact UI layout tests for Wind Site Select dual presentation modes.
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_QGIS = False
_qgis_err = None
_plugin = None
_app = None


def _mount_public_plugin():
    import importlib.util

    init_path = os.path.join(ROOT, "__init__.py")
    spec = importlib.util.spec_from_file_location(
        "wind_site_select",
        init_path,
        submodule_search_locations=[ROOT],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["wind_site_select"] = mod
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    spec.loader.exec_module(mod)
    return mod


def _bootstrap_qgis():
    global _QGIS, _qgis_err, _plugin, _app
    if _QGIS:
        return True
    try:
        qgis_prefix = r"C:\Program Files\QGIS 4.0.3"
        qgis_python = os.path.join(qgis_prefix, r"apps\qgis\python")
        qgis_py_plugins = os.path.join(qgis_python, "plugins")
        env_path = os.environ.get("PATH", "")
        os.environ["PATH"] = (
            os.path.join(qgis_prefix, "bin")
            + os.pathsep
            + os.path.join(qgis_prefix, r"apps\Qt6\bin")
            + os.pathsep
            + os.path.join(qgis_prefix, r"apps\Python312")
            + os.pathsep
            + env_path
        )
        os.environ["QGIS_PREFIX_PATH"] = qgis_prefix
        for p in (qgis_python, qgis_py_plugins):
            if p not in sys.path:
                sys.path.insert(0, p)

        from qgis.core import QgsApplication
        from qgis.analysis import QgsNativeAlgorithms
        from processing.core.Processing import Processing

        QgsApplication.setPrefixPath(qgis_prefix, True)
        _app = QgsApplication([], False)
        _app.initQgis()
        Processing.initialize()
        reg = QgsApplication.processingRegistry()
        if reg.providerById("native") is None:
            reg.addProvider(QgsNativeAlgorithms())
        _plugin = _mount_public_plugin()
        _QGIS = True
        return True
    except Exception as exc:
        _qgis_err = exc
        _QGIS = False
        return False


REQUIRED_WIDGETS = (
    "combo_aoi_source",
    "lineEdit_wind_input",
    "btn_browse_wind_input",
    "btn_wind_input_layer",
    "lineEditWindPath",
    "btnBrowseWindPath",
    "btnDownloadWind",
    "lineEdit_dem_input",
    "btn_browse_dem_input",
    "btn_dem_input_layer",
    "lineEditBathymetryPath",
    "btnBrowseBathymetryPath",
    "btnDownloadDepth",
    "txtMinWindSpeed",
    "txtMaxWindSpeed",
    "txtMinDepth",
    "txtMaxDepth",
    "btnRunAnalysis",
    "btnRunDepthAnalysis",
    "btnResetAnalysis",
    "btnProspectArea",
    "btnProspectPolygon",
    "lineEditProspectPath",
    "btn_add_excluded_layer",
    "tbl_weights",
    "btn_run_mca",
    "combo_presentation_mode",
)


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class ResponsiveLayoutTests(unittest.TestCase):
    def setUp(self):
        from wind_site_select.wind_suitability_dialog import WindSuitabilityPanel

        self.panel = WindSuitabilityPanel()
        self.panel.show()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()

    def test_01_prospect_tab_has_layout_manager(self):
        tab = self.panel.tab
        self.assertIsNotNone(tab.layout())
        self.assertTrue(getattr(self.panel, "_prospect_relayout_done", False))
        self.assertIsNotNone(self.panel.group_wind_clip.layout())
        self.assertIsNotNone(self.panel.group_dem_clip.layout())

    def test_02_object_names_preserved(self):
        for name in REQUIRED_WIDGETS:
            w = getattr(self.panel, name, None)
            self.assertIsNotNone(w, "missing widget {}".format(name))
            if hasattr(w, "objectName") and name != "combo_presentation_mode":
                # Designer widgets keep names; presentation combo is created in code.
                if name.startswith("combo_presentation"):
                    continue

    def _assert_usable_at_width(self, width):
        from qgis.PyQt.QtWidgets import QApplication, QScrollArea

        self.panel.setMaximumWidth(width)
        self.panel.resize(width, 760)
        QApplication.processEvents()
        QApplication.processEvents()
        self.assertLessEqual(self.panel.width(), width + 2)
        # Prospect Area is the default tab — verify its controls are usable.
        for name in (
            "lineEdit_wind_input",
            "btnDownloadWind",
            "lineEditWindAnalysisPath",
            "btnProspectArea",
            "btnResetAnalysis",
            "btn_browse_wind_input",
            "btn_wind_input_layer",
        ):
            w = getattr(self.panel, name)
            self.assertGreater(w.width(), 20, "{} width at {}px".format(name, width))
            self.assertTrue(w.isVisibleTo(self.panel), "{} visible at {}px".format(name, width))
            self.assertLessEqual(
                w.width(), width,
                "{} must not exceed panel width {}".format(name, width),
            )
        # Path fields should expand with available width (not stay at Designer absolute widths)
        self.assertGreaterEqual(self.panel.lineEdit_wind_input.width(), min(120, width - 220))

        # Decision Making / MCA widgets remain accessible when their tab is selected.
        tw = self.panel.tabWidget_EXC
        for idx, check_name in (
            (1, "btn_add_excluded_layer"),
            (2, "tbl_weights"),
            (3, "btn_run_mca"),
        ):
            tw.setCurrentIndex(idx)
            QApplication.processEvents()
            w = getattr(self.panel, check_name)
            self.assertTrue(w.isVisibleTo(self.panel), "{} on tab {}".format(check_name, idx))
            self.assertGreater(w.width(), 10, "{} width on tab {}".format(check_name, idx))
        tw.setCurrentIndex(0)
        QApplication.processEvents()

        scroll = None
        for child in self.panel.findChildren(QScrollArea):
            if child.objectName() == "presentation_scroll_area":
                scroll = child
                break
        self.assertIsNotNone(scroll)
        self.assertGreaterEqual(self.panel.tabWidget_EXC.sizeHint().height(), 100)

    def test_03_dock_widths(self):
        for width in (520, 560, 600):
            with self.subTest(width=width):
                self._assert_usable_at_width(width)

    def test_04_window_widths(self):
        for width in (680, 720):
            with self.subTest(width=width):
                self._assert_usable_at_width(width)

    def test_05_fixed_max_widths_removed_from_clip_buttons(self):
        # Previously Map layer / Clip DEM had max width 120/121 causing crowding.
        self.assertGreaterEqual(self.panel.btn_dem_input_layer.maximumWidth(), 10000)
        self.assertGreaterEqual(self.panel.btnDownloadDepth.maximumWidth(), 10000)

    def test_06_hosts_use_compact_defaults(self):
        from wind_site_select.wind_suitability_dialog import (
            DOCK_MINIMUM_WIDTH,
            DOCK_PREFERRED_WIDTH,
            WINDOW_PREFERRED_WIDTH,
            WindSuitabilityDock,
            WindSuitabilityWindow,
        )

        self.assertLessEqual(DOCK_PREFERRED_WIDTH, 560)
        self.assertGreaterEqual(DOCK_MINIMUM_WIDTH, 400)
        win = WindSuitabilityWindow()
        self.assertEqual(win.width(), WINDOW_PREFERRED_WIDTH)
        dock = WindSuitabilityDock()
        self.assertEqual(dock.minimumWidth(), DOCK_MINIMUM_WIDTH)
        win.close()
        dock.close()


if __name__ == "__main__":
    unittest.main()
