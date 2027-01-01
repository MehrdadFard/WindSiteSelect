# -*- coding: utf-8 -*-
"""MCA grid estimate, batch ids, hidden fishnet, and ready-status tests."""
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
        from qgis.analysis import QgsNativeAlgorithms
        from processing.core.Processing import Processing
        from qgis.PyQt.QtWidgets import QMessageBox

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


def _make_aoi(xmin, ymin, xmax, ymax):
    from qgis.core import (
        QgsFeature,
        QgsGeometry,
        QgsPointXY,
        QgsProject,
        QgsVectorLayer,
    )

    layer = QgsVectorLayer("Polygon?crs=EPSG:3035", "Wind Site Select AOI", "memory")
    feat = QgsFeature()
    feat.setGeometry(
        QgsGeometry.fromPolygonXY(
            [[
                QgsPointXY(xmin, ymin),
                QgsPointXY(xmax, ymin),
                QgsPointXY(xmax, ymax),
                QgsPointXY(xmin, ymax),
                QgsPointXY(xmin, ymin),
            ]]
        )
    )
    layer.dataProvider().addFeature(feat)
    layer.updateExtents()
    layer.setCustomProperty("wind_plugin_user_aoi", True)
    QgsProject.instance().addMapLayer(layer)
    return layer


def _layer_visible(layer):
    from qgis.core import QgsProject

    node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
    if node is None:
        return False
    return bool(node.itemVisibilityChecked())


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class McaGridPerformanceTests(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsProject
        from qgis.PyQt.QtWidgets import QMessageBox

        QgsProject.instance().clear()
        self.workdir = tempfile.mkdtemp(prefix="wss_mca_grid_")
        self.results = os.path.join(self.workdir, "results")
        os.makedirs(self.results, exist_ok=True)
        self.plugin = _plugin.classFactory(_FakeIface())
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None
        self.plugin.run()
        self.plugin.results_dir = self.results
        self.plugin.output_dir = self.workdir
        self.plugin.mca_output_dir = None
        self.plugin._restore_results_root_from_settings = lambda: None
        self.plugin.get_canonical_results_root = lambda: self.results
        self.plugin.get_plugin_results_dir = lambda: self.results
        self.plugin.get_plugin_temp_dir = lambda: os.path.join(self.workdir, "temp")
        os.makedirs(self.plugin.get_plugin_temp_dir(), exist_ok=True)
        self.plugin.analysis_crs = QgsCoordinateReferenceSystem("EPSG:3035")
        QMessageBox.critical = staticmethod(lambda *a, **k: 1)
        QMessageBox.warning = staticmethod(lambda *a, **k: 1)
        QMessageBox.information = staticmethod(lambda *a, **k: 1)
        yes = getattr(getattr(QMessageBox, "StandardButton", QMessageBox), "Yes", 1)
        QMessageBox.question = staticmethod(lambda *a, **k: yes)

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)

    def test_01_estimate_uses_aoi_bbox_and_cell_size(self):
        from qgis.core import QgsRectangle
        from wind_site_select.wind_suitability import MCA_GRID_MAX_CELLS, MCA_GRID_WARN_CELLS

        extent = QgsRectangle(0, 0, 293000, 247000)
        self.assertEqual(self.plugin._estimate_mca_grid_cell_count(extent, 1000), 293 * 247)
        self.assertEqual(self.plugin._estimate_mca_grid_cell_count(extent, 500), 586 * 494)
        self.assertGreater(self.plugin._estimate_mca_grid_cell_count(extent, 100), MCA_GRID_MAX_CELLS)
        self.assertGreater(MCA_GRID_WARN_CELLS, 0)
        self.assertGreater(MCA_GRID_MAX_CELLS, MCA_GRID_WARN_CELLS)

    def test_02_batch_grid_id_assignment(self):
        from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

        layer = QgsVectorLayer("Polygon?crs=EPSG:3035", "grid", "memory")
        provider = layer.dataProvider()
        for i in range(4):
            feat = QgsFeature()
            x = float(i * 100)
            feat.setGeometry(
                QgsGeometry.fromPolygonXY(
                    [[
                        QgsPointXY(x, 0),
                        QgsPointXY(x + 100, 0),
                        QgsPointXY(x + 100, 100),
                        QgsPointXY(x, 100),
                        QgsPointXY(x, 0),
                    ]]
                )
            )
            provider.addFeature(feat)
        layer.updateExtents()
        ok, count, missing = self.plugin._assign_grid_ids_batch(layer)
        self.assertTrue(ok)
        self.assertEqual(count, 4)
        self.assertEqual(missing, 0)
        ids = sorted(int(f.attribute("grid_id")) for f in layer.getFeatures())
        self.assertEqual(ids, [1, 2, 3, 4])

    def test_03_small_grid_is_ready_and_not_drawn(self):
        aoi = _make_aoi(4500000, 3200000, 4502500, 3202500)
        self.plugin.user_aoi_layer = aoi
        self.plugin.dlg.spin_grid_size.setValue(500)
        self.plugin.generate_mca_grid()

        grid = self.plugin.mca_grid_layer
        self.assertIsNotNone(grid)
        self.assertTrue(grid.isValid())
        self.assertGreater(grid.featureCount(), 0)
        ids = [f.attribute("grid_id") for f in grid.getFeatures()]
        self.assertTrue(all(v is not None for v in ids))
        self.assertFalse(_layer_visible(grid))
        self.assertTrue(bool(grid.customProperty("wind_plugin_hidden")))
        text = self.plugin.dlg.lbl_grid_info.text()
        self.assertIn("Grid ready", text)
        self.assertIn("not drawn on the map", text)
        self.assertIn("Run MCA Analysis", text)
        self.assertTrue(self.plugin.dlg.btn_generate_grid.isEnabled())
        self.assertTrue(self.plugin.dlg.btn_run_mca.isEnabled())

    def test_04_hard_stop_when_estimate_exceeds_limit(self):
        aoi = _make_aoi(4500000, 3200000, 4800000, 3450000)
        self.plugin.user_aoi_layer = aoi
        self.plugin.dlg.spin_grid_size.setValue(500)
        self.plugin.mca_grid_layer = None
        self.plugin.generate_mca_grid()
        self.assertIsNone(self.plugin.mca_grid_layer)
        log = self.plugin.dlg.txt_mca_log.toPlainText()
        self.assertIn("exceed the limit", log)

    def test_05_large_grid_cancel_when_user_declines(self):
        from qgis.PyQt.QtWidgets import QMessageBox

        no = getattr(getattr(QMessageBox, "StandardButton", QMessageBox), "No", 0)
        QMessageBox.question = staticmethod(lambda *a, **k: no)
        aoi = _make_aoi(4500000, 3200000, 4700000, 3400000)
        self.plugin.user_aoi_layer = aoi
        self.plugin.dlg.spin_grid_size.setValue(1000)
        self.plugin.mca_grid_layer = None
        self.plugin.generate_mca_grid()
        self.assertIsNone(self.plugin.mca_grid_layer)
        self.assertIn("cancelled", self.plugin.dlg.txt_mca_log.toPlainText().lower())

    def test_06_second_grid_replaces_previous_mca_results(self):
        from qgis.core import QgsProject, QgsVectorLayer

        aoi = _make_aoi(4500000, 3200000, 4502500, 3202500)
        self.plugin.user_aoi_layer = aoi
        self.plugin.dlg.spin_grid_size.setValue(500)
        self.plugin.generate_mca_grid()
        first = self.plugin.mca_grid_layer
        self.assertIsNotNone(first)
        self.assertEqual(first.featureCount(), 25)
        self.assertTrue(self.plugin._layer_cpp_alive(self.plugin.final_aoi_layer))

        stale = QgsVectorLayer("Polygon?crs=EPSG:3035", "MCA Suitability Map", "memory")
        QgsProject.instance().addMapLayer(stale)
        self.plugin.mca_data_matrix = [{"grid_id": 1}]
        self.plugin.mca_scores_are_current = True
        self.plugin.mca_grid_scores_path = os.path.join(self.results, "old_scores.gpkg")

        self.plugin.dlg.spin_grid_size.setValue(250)
        self.plugin.generate_mca_grid()
        second = self.plugin.mca_grid_layer
        self.assertIsNotNone(second)
        self.assertTrue(second.isValid())
        self.assertEqual(second.featureCount(), 100)
        log = self.plugin.dlg.txt_mca_log.toPlainText()
        self.assertNotIn("Failed to save final AOI layer", log)
        self.assertIn("Previous MCA results were cleared", log)
        self.assertEqual(self.plugin.mca_data_matrix, [])
        self.assertFalse(self.plugin.mca_scores_are_current)
        self.assertIsNone(self.plugin.mca_grid_scores_path)
        self.assertEqual(QgsProject.instance().mapLayersByName("MCA Suitability Map"), [])
        self.assertTrue(self.plugin._layer_cpp_alive(self.plugin.final_aoi_layer))
        self.assertIn("Grid ready", self.plugin.dlg.lbl_grid_info.text())
        self.assertIn("250", self.plugin.dlg.lbl_grid_info.text())
