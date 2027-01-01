# -*- coding: utf-8 -*-
"""Wizard Help buttons and per-tab guides."""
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


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class WizardHelpTests(unittest.TestCase):
    def setUp(self):
        from wind_site_select.wind_suitability_dialog import WindSuitabilityPanel

        self.panel = WindSuitabilityPanel()
        self.panel.show()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()

    def test_01_help_buttons_exist_on_each_tab_only(self):
        self.assertTrue(getattr(self.panel, "_wizard_help_installed", False))
        self.assertIsNone(getattr(self.panel, "btn_wizard_help", None))
        header = getattr(self.panel, "_mode_row_host", None)
        self.assertIsNotNone(header)
        header_help = [
            child for child in header.findChildren(type(self.panel.btn_help_prospect))
            if child.text() == "Help"
        ]
        self.assertEqual(header_help, [])

        for name in (
            "btn_help_prospect",
            "btn_help_spatial",
            "btn_help_decision",
            "btn_help_mca",
        ):
            button = getattr(self.panel, name, None)
            self.assertIsNotNone(button, name)
            self.assertEqual(button.text(), "Help")
            self.assertTrue(button.property("wssHelp"))

    def test_02_each_tab_help_is_visible_when_that_tab_is_open(self):
        from qgis.PyQt.QtWidgets import QApplication

        tw = self.panel.tabWidget_EXC
        checks = (
            (0, "btn_help_prospect"),
            (1, "btn_help_spatial"),
            (2, "btn_help_decision"),
            (3, "btn_help_mca"),
        )
        for index, name in checks:
            tw.setCurrentIndex(index)
            QApplication.processEvents()
            button = getattr(self.panel, name)
            self.assertTrue(button.isVisibleTo(self.panel), name)

    def test_03_help_dialogs_are_scrollable_and_closable(self):
        from wind_site_select.wizard_help import (
            TOPIC_DECISION,
            TOPIC_MCA,
            TOPIC_PROSPECT,
            TOPIC_SPATIAL,
            build_help_dialog,
        )

        expected = {
            TOPIC_PROSPECT: ("Prospect Area", "metres per second"),
            TOPIC_SPATIAL: ("Spatial Filter Layers", "Exclude"),
            TOPIC_DECISION: ("Decision Making", "Good 1"),
            TOPIC_MCA: ("MCA Evaluation", "Spatial Filtering"),
        }
        for topic_id, (title, needle) in expected.items():
            dialog = build_help_dialog(self.panel, topic_id)
            try:
                dialog.show()
                self.assertEqual(dialog.windowTitle(), "Help — {}".format(title))
                self.assertTrue(dialog.help_browser.isReadOnly())
                text = dialog.help_browser.toPlainText()
                self.assertIn(title, text)
                self.assertIn(needle, text)
                self.assertEqual(dialog.help_close_button.text(), "Close")
                dialog.help_close_button.click()
                self.assertFalse(dialog.isVisible())
            finally:
                dialog.close()
                dialog.deleteLater()

    def test_04_decision_help_explains_dem_units_without_deep_detail(self):
        from wind_site_select.wizard_help import TOPIC_DECISION, help_plain_text

        text = help_plain_text(TOPIC_DECISION)
        self.assertIn("DEM itself is in metres", text)
        self.assertIn("calculates slope from that DEM", text)
        self.assertIn("Moderate 3", text)
        self.assertIn("Max 5", text)
        self.assertLess(len(text), 1800)


if __name__ == "__main__":
    unittest.main()
