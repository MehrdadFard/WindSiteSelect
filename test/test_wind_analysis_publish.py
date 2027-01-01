# -*- coding: utf-8 -*-
"""
Wind / DEM analysis output publication reliability (Windows lock + unique fallback).
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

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


def _write_byte_tif(path, arr, ox=4500000.0, oy=3200000.0, px=100.0):
    from osgeo import gdal, osr
    import numpy as np

    gdal.UseExceptions()
    h, w = arr.shape
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((ox, px, 0, oy, 0, -px))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3035)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.WriteArray(arr.astype(np.uint8))
    band.SetNoDataValue(255)
    ds = None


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
class WindAnalysisPublishTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from qgis.core import QgsProject
        from qgis.PyQt.QtWidgets import QMessageBox

        QgsProject.instance().clear()
        self.workdir = tempfile.mkdtemp(prefix="wss_wind_pub_")
        self.results = os.path.join(self.workdir, "results")
        os.makedirs(self.results, exist_ok=True)
        self.master = os.path.join(self.workdir, "wind_master.tif")
        _write_byte_tif(self.master, np.ones((8, 8), dtype=np.uint8) * 1)

        self.plugin = _plugin.classFactory(_FakeIface())
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None
        self.plugin.run()
        self.plugin.get_canonical_results_root = lambda: self.results
        self.plugin.get_plugin_results_dir = lambda: self.results
        self.plugin.get_plugin_temp_dir = lambda: os.path.join(self.workdir, "temp")
        os.makedirs(self.plugin.get_plugin_temp_dir(), exist_ok=True)
        QMessageBox.critical = staticmethod(lambda *a, **k: 1)
        QMessageBox.warning = staticmethod(lambda *a, **k: 1)
        QMessageBox.information = staticmethod(lambda *a, **k: 1)

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)

    def test_01_auto_paths_are_unique_within_same_second(self):
        p1 = self.plugin._resolve_output_raster_path("", "wind_analysis", ".tif")
        p2 = self.plugin._resolve_output_raster_path("", "wind_analysis", ".tif")
        self.assertNotEqual(p1, p2)
        self.assertTrue(p1.endswith(".tif"))
        self.assertIn("wind_analysis_", os.path.basename(p1))

    def test_02_locked_destination_uses_immutable_fallback(self):
        import numpy as np
        from qgis.core import QgsProject, QgsRasterLayer

        dest = os.path.join(self.results, "wind_analysis_locked.tif")
        staging = os.path.join(self.workdir, "temp", "wind_analysis_stage.tif")
        os.makedirs(os.path.dirname(staging), exist_ok=True)
        _write_byte_tif(dest, np.ones((8, 8), dtype=np.uint8))
        _write_byte_tif(staging, np.ones((8, 8), dtype=np.uint8) * 1)

        # Simulate an open QGIS layer holding the destination.
        existing = QgsRasterLayer(dest, "Wind analysis (old)", "gdal")
        self.assertTrue(existing.isValid())
        QgsProject.instance().addMapLayer(existing)
        before_count = len(QgsProject.instance().mapLayers())

        # Force replace to behave like WinError 5 / access denied.
        def _locked_replace(src, dst):
            return False, "Cannot replace output (file may be open or locked).\n[WinError 5] Access is denied"

        with mock.patch.object(self.plugin, "_replace_raster_atomically", side_effect=_locked_replace):
            # Bypass strict byte/master validation for this unit test.
            with mock.patch.object(
                self.plugin,
                "_validate_byte_suitability_raster",
                return_value=(True, ""),
            ):
                published = self.plugin._publish_analysis_raster_result(
                    staging,
                    dest,
                    reference_path=self.master,
                    line_edit_attr="lineEditWindAnalysisPath",
                    layer_title="Wind analysis",
                    symbology_color_key="green",
                    dialog_title="Wind Analysis",
                )

        self.assertIsNotNone(published)
        self.assertNotEqual(self.plugin._normalize_path(published), self.plugin._normalize_path(dest))
        self.assertTrue(os.path.isfile(dest), "previous destination must remain intact")
        self.assertTrue(os.path.isfile(published), "fallback path must exist")
        self.assertEqual(
            self.plugin.dlg.lineEditWindAnalysisPath.text().replace("\\", "/"),
            published.replace("\\", "/"),
        )
        # Old layer still present; new layer added.
        self.assertGreaterEqual(len(QgsProject.instance().mapLayers()), before_count)

    def test_04_int16_calculator_output_is_normalized_to_byte(self):
        import numpy as np
        from osgeo import gdal, osr

        calc = os.path.join(self.workdir, "temp", "wind_analysis_int16.tif")
        os.makedirs(os.path.dirname(calc), exist_ok=True)
        arr = np.zeros((8, 8), dtype=np.int16)
        arr[2:6, 2:6] = 1
        ds = gdal.GetDriverByName("GTiff").Create(calc, 8, 8, 1, gdal.GDT_Int16)
        ds.SetGeoTransform((4500000.0, 100.0, 0, 3200000.0, 0, -100.0))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(3035)
        ds.SetProjection(srs.ExportToWkt())
        band = ds.GetRasterBand(1)
        band.WriteArray(arr)
        band.SetNoDataValue(-9999)
        ds = None

        ok, err = self.plugin._validate_byte_suitability_raster(calc, reference_path=self.master)
        self.assertFalse(ok)
        self.assertIn("datatype 3", err)

        byte_path, norm_err = self.plugin._byte_binary_analysis_output(
            calc, self.master, "wind_analysis_byte"
        )
        self.assertTrue(byte_path, norm_err)
        ok, err = self.plugin._validate_byte_suitability_raster(byte_path, reference_path=self.master)
        self.assertTrue(ok, err)
        ds = gdal.Open(byte_path)
        self.assertEqual(ds.GetRasterBand(1).DataType, gdal.GDT_Byte)
        self.assertEqual(int(ds.GetRasterBand(1).GetNoDataValue()), 255)
        out = ds.GetRasterBand(1).ReadAsArray()
        ds = None
        self.assertEqual(set(np.unique(out).tolist()), {0, 1})

    def test_03_slope_defaults_are_1_3_5(self):
        from wind_site_select.wind_suitability import (
            GOOD_SLOPE_THRESHOLD,
            MODERATE_SLOPE_THRESHOLD,
            MAX_SLOPE_THRESHOLD,
        )

        self.assertEqual(GOOD_SLOPE_THRESHOLD, 1.0)
        self.assertEqual(MODERATE_SLOPE_THRESHOLD, 3.0)
        self.assertEqual(MAX_SLOPE_THRESHOLD, 5.0)
        self.plugin._reset_dialog_ui_to_defaults()
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeGood.value(), 1.0)
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeModerate.value(), 3.0)
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeMax.value(), 5.0)
        self.plugin.dlg.spinSlopeGood.setValue(1.0)
        self.plugin.dlg.spinSlopeModerate.setValue(7.0)
        self.plugin.dlg.spinSlopeMax.setValue(5.0)
        self.plugin._ensure_ordered_slope_thresholds()
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeGood.value(), 1.0)
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeModerate.value(), 3.0)
        self.assertAlmostEqual(self.plugin.dlg.spinSlopeMax.value(), 5.0)


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class UiPolishContractTests(unittest.TestCase):
    def test_01_threshold_groups_and_primary_style_exist(self):
        from wind_site_select.wind_suitability_dialog import WindSuitabilityPanel

        panel = WindSuitabilityPanel()
        self.assertIsNotNone(getattr(panel, "group_wind_thresholds", None))
        self.assertIsNotNone(getattr(panel, "group_depth_thresholds", None))
        self.assertTrue(panel.btnDownloadWind.property("wssPrimary"))
        self.assertTrue(panel.btnProspectArea.property("wssPrimary"))
        self.assertFalse(bool(panel.btnBrowseWindPath.property("wssPrimary")))
        # Prospect actions stacked: polygon before save row association preserved via widgets
        self.assertIsNotNone(panel.btnProspectPolygon)
        self.assertIsNotNone(panel.lineEditProspectPath)
        panel.close()
        panel.deleteLater()


if __name__ == "__main__":
    unittest.main()
