# -*- coding: utf-8 -*-
"""Analysis CRS selection, validation, confirmation, and user override."""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_QGIS = False
_qgis_err = None
_plugin_mod = None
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
    global _QGIS, _qgis_err, _plugin_mod, _app
    if _QGIS:
        return True
    try:
        qgis_prefix = r"C:\Program Files\QGIS 4.0.3"
        qgis_python = os.path.join(qgis_prefix, r"apps\qgis\python")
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
        for p in (qgis_python, os.path.join(qgis_python, "plugins")):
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

        _plugin_mod = _mount_public_plugin()
        _QGIS = True
        return True
    except Exception as exc:
        _qgis_err = exc
        _QGIS = False
        return False


def _square(lon, lat, size=0.2):
    from qgis.core import QgsGeometry, QgsRectangle

    return QgsGeometry.fromRect(QgsRectangle(lon, lat, lon + size, lat + size))


class _FakeCanvas:
    def mapSettings(self):
        from qgis.core import QgsCoordinateReferenceSystem

        class MS:
            def destinationCrs(self):
                return QgsCoordinateReferenceSystem("EPSG:4326")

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
    def __init__(self):
        self._canvas = _FakeCanvas()

    def mainWindow(self):
        return None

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
class AnalysisCrsTests(unittest.TestCase):
    def test_europe_aoi_uses_epsg_3035(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from wind_site_select.analysis_crs import get_analysis_crs_for_geometry

        crs = get_analysis_crs_for_geometry(_square(10.0, 51.0), QgsCoordinateReferenceSystem("EPSG:4326"))
        self.assertEqual(crs.authid(), "EPSG:3035")

    def test_brazil_aoi_uses_southern_utm(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from wind_site_select.analysis_crs import get_analysis_crs_for_geometry

        crs = get_analysis_crs_for_geometry(_square(-47.0, -15.8), QgsCoordinateReferenceSystem("EPSG:4326"))
        self.assertEqual(crs.authid(), "EPSG:32723")

    def test_iran_aoi_uses_northern_utm(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from wind_site_select.analysis_crs import get_analysis_crs_for_geometry

        crs = get_analysis_crs_for_geometry(_square(51.2, 35.6), QgsCoordinateReferenceSystem("EPSG:4326"))
        self.assertEqual(crs.authid(), "EPSG:32639")

    def test_geographic_crs_is_rejected(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from wind_site_select.analysis_crs import validate_metric_analysis_crs

        ok, message = validate_metric_analysis_crs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.assertFalse(ok)
        self.assertIn("metres", message)

    def test_metric_utm_is_accepted(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from wind_site_select.analysis_crs import validate_metric_analysis_crs

        ok, message = validate_metric_analysis_crs(QgsCoordinateReferenceSystem("EPSG:32639"))
        self.assertTrue(ok, message)

    def test_plugin_confirms_non_europe_utm_and_keeps_override(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsProject

        QgsProject.instance().clear()
        plugin = _plugin_mod.classFactory(_FakeIface())
        plugin.initGui()
        plugin.run()
        try:
            self.assertIsNotNone(getattr(plugin.dlg, "lbl_analysis_crs", None))
            self.assertIsNotNone(getattr(plugin.dlg, "btn_change_analysis_crs", None))

            plugin._finalize_aoi_from_geometry(
                _square(51.2, 35.6),
                QgsCoordinateReferenceSystem("EPSG:4326"),
            )
            self.assertEqual(plugin.analysis_crs.authid(), "EPSG:32639")
            self.assertEqual(plugin.get_user_aoi_layer().crs().authid(), "EPSG:32639")
            self.assertIn("EPSG:32639", plugin.dlg.lbl_analysis_crs.text())

            override = QgsCoordinateReferenceSystem("EPSG:32638")
            plugin._replace_user_aoi_in_crs(override)
            self.assertTrue(plugin.analysis_crs_user_override)
            self.assertEqual(plugin._metric_analysis_crs().authid(), "EPSG:32638")
            self.assertEqual(plugin.get_user_aoi_layer().crs().authid(), "EPSG:32638")

            resolved, err = plugin._resolve_analysis_crs_for_aoi_layer(plugin.get_user_aoi_layer())
            self.assertIsNone(err)
            self.assertEqual(resolved.authid(), "EPSG:32638")
            plugin._refresh_analysis_crs_label()
            self.assertIn("EPSG:32638", plugin.dlg.lbl_analysis_crs.text())
            self.assertIn("confirmed by you", plugin.dlg.lbl_analysis_crs.text())
        finally:
            plugin.unload()

    def test_europe_plugin_aoi_stays_on_epsg_3035(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsProject

        QgsProject.instance().clear()
        plugin = _plugin_mod.classFactory(_FakeIface())
        plugin.initGui()
        plugin.run()
        try:
            plugin._finalize_aoi_from_geometry(
                _square(10.0, 51.0),
                QgsCoordinateReferenceSystem("EPSG:4326"),
            )
            self.assertEqual(plugin.analysis_crs.authid(), "EPSG:3035")
            self.assertEqual(plugin.get_user_aoi_layer().crs().authid(), "EPSG:3035")
        finally:
            plugin.unload()


if __name__ == "__main__":
    unittest.main()
