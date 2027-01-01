# -*- coding: utf-8 -*-
"""
Dual presentation mode lifecycle tests (window / dock).

Evidence type: Production-helper integration under QGIS 4.0.3 (offscreen).
Verifies shared panel identity, mode persistence, hide≠reset, and unload cleanup.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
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
        os.environ["GDAL_DATA"] = os.path.join(qgis_prefix, r"apps\gdal\share\gdal")
        os.environ["PROJ_LIB"] = os.path.join(qgis_prefix, r"share\proj")
        os.environ["PROJ_DATA"] = os.path.join(qgis_prefix, r"share\proj")
        for p in (qgis_python, qgis_py_plugins):
            if p not in sys.path:
                sys.path.insert(0, p)

        from qgis.core import QgsApplication
        from qgis.PyQt.QtWidgets import QMessageBox
        from qgis.analysis import QgsNativeAlgorithms
        from processing.core.Processing import Processing

        QgsApplication.setPrefixPath(qgis_prefix, True)
        _app = QgsApplication([], False)
        _app.initQgis()
        Processing.initialize()
        reg = QgsApplication.processingRegistry()
        if reg.providerById("native") is None:
            reg.addProvider(QgsNativeAlgorithms())

        QMessageBox.warning = staticmethod(lambda *a, **k: 1)
        QMessageBox.critical = staticmethod(lambda *a, **k: 1)
        QMessageBox.information = staticmethod(lambda *a, **k: 1)
        yes = getattr(getattr(QMessageBox, "StandardButton", QMessageBox), "Yes", 1)
        QMessageBox.question = staticmethod(lambda *a, **k: yes)

        _plugin = _mount_public_plugin()
        _QGIS = True
        return True
    except Exception as exc:
        _qgis_err = exc
        _QGIS = False
        return False


class _FakeCanvas:
    def mapSettings(self):
        from qgis.core import QgsCoordinateReferenceSystem

        class MS:
            def destinationCrs(self):
                return QgsCoordinateReferenceSystem("EPSG:3035")

        return MS()

    def mapTool(self):
        return None

    def unsetMapTool(self, *a, **k):
        pass

    def setMapTool(self, *a, **k):
        pass

    def setExtent(self, *a, **k):
        pass

    def scene(self):
        return None

    def refresh(self):
        pass


class _FakeIface:
    def __init__(self, main_window=None):
        self._canvas = _FakeCanvas()
        self._main = main_window
        self._docks = []

    def mainWindow(self):
        return self._main

    def mapCanvas(self):
        return self._canvas

    def addPluginToMenu(self, *a, **k):
        pass

    def addToolBarIcon(self, *a, **k):
        pass

    def removePluginMenu(self, *a, **k):
        pass

    def removeToolBarIcon(self, *a, **k):
        pass

    def addDockWidget(self, area, dock):
        self._docks.append((area, dock))
        if self._main is not None:
            try:
                self._main.addDockWidget(area, dock)
            except Exception:
                pass

    def removeDockWidget(self, dock):
        self._docks = [(a, d) for (a, d) in self._docks if d is not dock]
        if self._main is not None:
            try:
                self._main.removeDockWidget(dock)
            except Exception:
                pass

    def messageBar(self):
        class MB:
            def pushMessage(self, *a, **k):
                pass

            def pushWarning(self, *a, **k):
                pass

            def pushSuccess(self, *a, **k):
                pass

        return MB()

    def layerTreeView(self):
        return None


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class PresentationModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qgis.core import QgsProject
        from qgis.PyQt.QtWidgets import QMainWindow

        QgsProject.instance().clear()
        cls._main = QMainWindow()
        cls._main.resize(1200, 800)
        cls._main.show()

    @staticmethod
    def _host_shown(host):
        if host is None:
            return False
        try:
            if hasattr(host, "isUserVisible") and host.isUserVisible():
                return True
        except Exception:
            pass
        try:
            return bool(host.isVisible())
        except Exception:
            return False

    def setUp(self):
        from qgis.core import QgsProject
        from qgis.PyQt.QtCore import QSettings

        QgsProject.instance().clear()
        QSettings().setValue("wind_site_select/ui_presentation_mode", "window")
        self.workdir = tempfile.mkdtemp(prefix="wss_ui_mode_")
        self.iface = _FakeIface(self._main)
        self.plugin = _plugin.classFactory(self.iface)
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)

    def test_01_default_opens_window_mode(self):
        from wind_site_select.wind_suitability_dialog import UI_MODE_WINDOW

        self.plugin.run()
        self.assertIsNotNone(self.plugin.panel)
        self.assertIs(self.plugin.dlg, self.plugin.panel)
        self.assertEqual(self.plugin._get_preferred_ui_mode(), UI_MODE_WINDOW)
        self.assertIsNotNone(self.plugin.window_host)
        self.assertTrue(self.plugin.window_host.isVisible())
        self.assertIs(self.plugin.window_host.panel(), self.plugin.panel)

    def test_02_shared_panel_survives_mode_switch(self):
        from wind_site_select.wind_suitability_dialog import UI_MODE_DOCK, UI_MODE_WINDOW

        self.plugin.run()
        panel_id = id(self.plugin.panel)
        # Seed UI state that must survive host reparenting
        self.plugin.dlg.lineEditWindPath.setText(r"C:\temp\wind_keep.tif")
        self.plugin.current_aoi = "AOI_SENTINEL"
        self.plugin.decision_making_layers = [{"name": "crit_a", "weight": 1.0}]

        self.plugin._on_presentation_mode_requested(UI_MODE_DOCK)
        self.assertEqual(id(self.plugin.panel), panel_id)
        self.assertEqual(self.plugin.dlg.lineEditWindPath.text(), r"C:\temp\wind_keep.tif")
        self.assertEqual(self.plugin.current_aoi, "AOI_SENTINEL")
        self.assertEqual(len(self.plugin.decision_making_layers), 1)
        self.assertIsNotNone(self.plugin.dock_host)
        self.assertEqual(self.plugin._active_presentation_mode, UI_MODE_DOCK)
        self.assertTrue(self._host_shown(self.plugin.dock_host))
        self.assertIs(self.plugin.dock_host.panel(), self.plugin.panel)
        self.assertFalse(self._host_shown(self.plugin.window_host))

        self.plugin._on_presentation_mode_requested(UI_MODE_WINDOW)
        self.assertEqual(id(self.plugin.panel), panel_id)
        self.assertEqual(self.plugin.dlg.lineEditWindPath.text(), r"C:\temp\wind_keep.tif")
        self.assertEqual(self.plugin.current_aoi, "AOI_SENTINEL")
        self.assertEqual(self.plugin._active_presentation_mode, UI_MODE_WINDOW)
        self.assertTrue(self._host_shown(self.plugin.window_host))
        self.assertIs(self.plugin.window_host.panel(), self.plugin.panel)

    def test_03_hide_show_does_not_reset_state(self):
        self.plugin.run()
        self.plugin.dlg.lineEditProspectPath.setText(r"C:\temp\prospect_keep.tif")
        self.plugin.wind_result_path = r"C:\temp\wind_result.tif"
        self.plugin.current_aoi = "KEEP_AOI"

        self.plugin.window_host.hide()
        self.assertFalse(self.plugin.window_host.isVisible())
        # Toolbar / menu again must not wipe session
        self.plugin.run()
        self.assertEqual(self.plugin.dlg.lineEditProspectPath.text(), r"C:\temp\prospect_keep.tif")
        self.assertEqual(self.plugin.wind_result_path, r"C:\temp\wind_result.tif")
        self.assertEqual(self.plugin.current_aoi, "KEEP_AOI")
        self.assertTrue(self.plugin.window_host.isVisible())

    def test_04_mode_preference_persists_in_qsettings(self):
        from qgis.PyQt.QtCore import QSettings
        from wind_site_select.wind_suitability_dialog import (
            UI_MODE_DOCK,
            UI_MODE_SETTINGS_KEY,
            normalize_ui_mode,
        )

        self.plugin.run()
        self.plugin._on_presentation_mode_requested(UI_MODE_DOCK)
        stored = normalize_ui_mode(QSettings().value(UI_MODE_SETTINGS_KEY, "window"))
        self.assertEqual(stored, UI_MODE_DOCK)

        # New plugin instance should open in dock mode
        self.plugin.unload()
        self.iface = _FakeIface(self._main)
        self.plugin = _plugin.classFactory(self.iface)
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None
        self.plugin.run()
        self.assertEqual(self.plugin._get_preferred_ui_mode(), UI_MODE_DOCK)
        self.assertEqual(self.plugin._active_presentation_mode, UI_MODE_DOCK)
        self.assertIsNotNone(self.plugin.dock_host)
        self.assertTrue(self._host_shown(self.plugin.dock_host))
        self.assertIs(self.plugin.dock_host.panel(), self.plugin.panel)

    def test_05_repeated_toolbar_clicks_single_panel(self):
        self.plugin.run()
        panel_id = id(self.plugin.panel)
        for _ in range(5):
            self.plugin.run()
        self.assertEqual(id(self.plugin.panel), panel_id)
        self.assertIs(self.plugin.dlg, self.plugin.panel)

    def test_06_unload_releases_hosts(self):
        from wind_site_select.wind_suitability_dialog import UI_MODE_DOCK

        self.plugin.run()
        self.plugin._on_presentation_mode_requested(UI_MODE_DOCK)
        self.assertIsNotNone(self.plugin.dock_host)
        self.plugin.unload()
        self.assertIsNone(self.plugin.panel)
        self.assertIsNone(self.plugin.dlg)
        self.assertIsNone(self.plugin.window_host)
        self.assertIsNone(self.plugin.dock_host)

    def test_07_mode_selector_widget_exists(self):
        self.plugin.run()
        combo = getattr(self.plugin.dlg, "_mode_combo", None)
        self.assertIsNotNone(combo)
        self.assertGreaterEqual(combo.count(), 2)
        names = [combo.itemData(i) for i in range(combo.count())]
        self.assertIn("window", names)
        self.assertIn("dock", names)

    def test_08_explicit_reset_still_clears_session(self):
        self.plugin.run()
        self.plugin.dlg.lineEditWindPath.setText(r"C:\temp\will_clear.tif")
        self.plugin.current_aoi = "WILL_CLEAR"
        self.plugin.wind_result_path = r"C:\temp\will_clear_result.tif"
        self.plugin.reset_analysis_session()
        self.assertIsNone(self.plugin.current_aoi)
        self.assertIsNone(self.plugin.wind_result_path)

    def test_09_deleted_window_host_is_recreated(self):
        """Destroyed SIP hosts must be dropped and replaced, not reused."""
        from qgis.PyQt import sip

        self.plugin.run()
        host = self.plugin.window_host
        panel = self.plugin.panel
        self.assertIsNotNone(host)
        self.assertIsNotNone(panel)
        panel_id = id(panel)
        # Detach first so deleting the host does not destroy the shared panel child.
        self.plugin._detach_panel_from_hosts()
        sip.delete(host)
        self.plugin.window_host = host  # simulate a stale reference after external delete
        self.assertFalse(self.plugin._host_is_alive(self.plugin.window_host))
        recreated = self.plugin._ensure_window_host()
        self.assertIsNot(recreated, host)
        self.assertTrue(self.plugin._host_is_alive(recreated))
        recreated.set_panel(panel)
        self.assertEqual(id(self.plugin.panel), panel_id)
        self.assertIs(recreated.panel(), panel)

    def test_10_active_ui_parent_survives_stale_host(self):
        from qgis.PyQt import sip

        self.plugin.run()
        stale = self.plugin.window_host
        self.assertIsNotNone(stale)
        self.plugin._detach_panel_from_hosts()
        sip.delete(stale)
        self.plugin.window_host = stale
        parent = self.plugin._active_ui_parent()
        self.assertIsNotNone(parent)
        # Prefer the still-living shared panel over a deleted host.
        self.assertIs(parent, self.plugin.dlg)


if __name__ == "__main__":
    unittest.main()
