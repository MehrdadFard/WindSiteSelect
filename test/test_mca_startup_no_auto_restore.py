# -*- coding: utf-8 -*-
"""MCA result layers must not auto-load into QgsProject on plugin dialog open."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_QGIS = False
_qgis_err = None
_plugin_mod = None
_app = None


def _bootstrap():
    global _QGIS, _qgis_err, _plugin_mod, _app
    if _QGIS:
        return True
    try:
        qgis_prefix = r"C:\Program Files\QGIS 4.0.3"
        qgis_python = os.path.join(qgis_prefix, r"apps\qgis\python")
        for p in (qgis_python, os.path.join(qgis_python, "plugins")):
            if p not in sys.path:
                sys.path.insert(0, p)
        os.environ["PATH"] = (
            os.path.join(qgis_prefix, "bin")
            + os.pathsep
            + os.path.join(qgis_prefix, r"apps\Qt6\bin")
            + os.pathsep
            + os.environ.get("PATH", "")
        )
        os.environ["QGIS_PREFIX_PATH"] = qgis_prefix
        os.environ["GDAL_DATA"] = os.path.join(qgis_prefix, r"apps\gdal\share\gdal")
        os.environ["PROJ_LIB"] = os.path.join(qgis_prefix, r"share\proj")
        os.environ["PROJ_DATA"] = os.path.join(qgis_prefix, r"share\proj")

        from qgis.core import QgsApplication
        from qgis.PyQt.QtWidgets import QMessageBox
        from qgis.analysis import QgsNativeAlgorithms
        from processing.core.Processing import Processing
        import importlib.util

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
        _yes = getattr(getattr(QMessageBox, "StandardButton", QMessageBox), "Yes", 1)
        QMessageBox.question = staticmethod(lambda *a, **k: _yes)

        init_path = os.path.join(ROOT, "__init__.py")
        spec = importlib.util.spec_from_file_location(
            "wind_site_select", init_path, submodule_search_locations=[ROOT]
        )
        mod = importlib.util.module_from_spec(spec)
        sys.modules["wind_site_select"] = mod
        spec.loader.exec_module(mod)
        _plugin_mod = mod
        _QGIS = True
        return True
    except Exception as exc:
        _qgis_err = exc
        return False


def _write_dummy_gpkg(path):
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsFeature,
        QgsField,
        QgsFields,
        QgsGeometry,
        QgsRectangle,
        QgsVectorFileWriter,
        QgsWkbTypes,
    )
    from qgis.PyQt.QtCore import QVariant

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    crs = QgsCoordinateReferenceSystem("EPSG:3035")
    fields = QgsFields()
    fields.append(QgsField("score", QVariant.Double))
    writer = QgsVectorFileWriter(
        path, "UTF-8", fields, QgsWkbTypes.Polygon, crs, "GPKG"
    )
    feat = QgsFeature(fields)
    feat.setGeometry(QgsGeometry.fromRect(QgsRectangle(4500000, 3199000, 4500100, 3199100)))
    feat.setAttributes([0.5])
    writer.addFeature(feat)
    del writer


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


def _mca_layer_names():
    from qgis.core import QgsProject, QgsVectorLayer

    names = []
    for lyr in QgsProject.instance().mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.name() == "MCA Suitability Map":
            names.append(lyr.name())
    return names


def _mca_layer_count():
    return len(_mca_layer_names())


@unittest.skipUnless(_bootstrap(), "QGIS unavailable: {}".format(_qgis_err))
class McaStartupNoAutoRestoreTests(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsProject
        from qgis.PyQt.QtCore import QSettings

        QgsProject.instance().clear()
        self.workdir = tempfile.mkdtemp(prefix="wss_mca_startup_")
        self.results = os.path.join(self.workdir, "results")
        os.makedirs(self.results, exist_ok=True)
        self.mca_path = os.path.join(
            self.results, "runs", "run_prev", "mca", "mca_suitability_map.gpkg"
        )
        os.makedirs(os.path.dirname(self.mca_path), exist_ok=True)
        _write_dummy_gpkg(self.mca_path)

        from datetime import datetime, timezone

        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        rel = os.path.relpath(self.mca_path, self.results).replace("\\", "/")
        manifest = {
            "schema_version": 1,
            "run_id": "run_prev",
            "created_at": now,
            "updated_at": now,
            "spatial_filter": None,
            "mca": {
                "run_id": "run_prev",
                "suitability_map": rel,
                "grid_scores": None,
            },
        }
        with open(os.path.join(self.results, "current_run.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh)

        QSettings().setValue("wind_site_select/last_results_root", self.results)

        self.plugin = _plugin_mod.classFactory(_FakeIface())
        self.plugin.initGui()
        self.plugin.results_dir = self.results
        self.plugin.output_dir = self.workdir
        self.plugin.temp_dir = os.path.join(self.workdir, "temp")
        os.makedirs(self.plugin.temp_dir, exist_ok=True)
        self.plugin._remember_results_root()
        # Skip basemap XYZ (network) during unit tests
        self.plugin.add_basemap = lambda: None

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)

    def test_01_untitled_project_does_not_auto_add_mca_layer(self):
        self.assertTrue(os.path.isfile(self.mca_path))
        before = _mca_layer_count()
        self.assertEqual(before, 0)
        self.plugin.run()
        self.assertEqual(_mca_layer_count(), 0)
        # Session may know the path, but map stays clean
        self.assertTrue(os.path.isfile(self.mca_path))

    def test_02_repeated_open_does_not_duplicate(self):
        self.plugin.run()
        self.plugin.dlg.hide()
        self.plugin.run()
        self.plugin.dlg.hide()
        self.plugin.run()
        self.assertEqual(_mca_layer_count(), 0)

    def test_03_existing_project_layer_preserved_not_duplicated(self):
        from qgis.core import QgsProject, QgsVectorLayer

        existing = QgsVectorLayer(self.mca_path, "MCA Suitability Map", "ogr")
        self.assertTrue(existing.isValid())
        QgsProject.instance().addMapLayer(existing)
        self.assertEqual(_mca_layer_count(), 1)
        existing_id = existing.id()

        self.plugin.run()
        self.assertEqual(_mca_layer_count(), 1)
        still = QgsProject.instance().mapLayer(existing_id)
        self.assertIsNotNone(still)
        self.assertEqual(still.name(), "MCA Suitability Map")

    def test_04_manifest_paths_restored_without_map_side_effect(self):
        self.plugin.run()
        ok, err = self.plugin._apply_manifest_paths_to_session()
        self.assertTrue(ok, err)
        self.assertTrue(
            self.plugin.mca_suitability_map_path
            and os.path.isfile(self.plugin.mca_suitability_map_path)
        )
        self.assertEqual(_mca_layer_count(), 0)

    def test_05_restore_helper_registers_existing_only(self):
        from qgis.core import QgsProject, QgsVectorLayer

        self.plugin.mca_suitability_map_path = self.mca_path
        # No layer in project → no add
        self.plugin._restore_mca_session_on_dialog_open()
        self.assertEqual(_mca_layer_count(), 0)

        lyr = QgsVectorLayer(self.mca_path, "MCA Suitability Map", "ogr")
        QgsProject.instance().addMapLayer(lyr)
        self.plugin._restore_mca_session_on_dialog_open()
        self.assertEqual(_mca_layer_count(), 1)
        self.assertEqual(self.plugin.mca_suitability_map_layer_id, lyr.id())

    def test_06_disk_files_untouched(self):
        size_before = os.path.getsize(self.mca_path)
        manifest = os.path.join(self.results, "current_run.json")
        man_before = open(manifest, "rb").read()
        self.plugin.run()
        self.plugin._restore_mca_session_on_dialog_open()
        self.assertEqual(os.path.getsize(self.mca_path), size_before)
        self.assertEqual(open(manifest, "rb").read(), man_before)
        self.assertTrue(os.path.isfile(self.mca_path))
        self.assertTrue(os.path.isfile(manifest))


if __name__ == "__main__":
    unittest.main()
