# -*- coding: utf-8 -*-
"""Final Suitable Areas hatch symbology."""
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
class SuitableAreaHatchTests(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsProject

        QgsProject.instance().clear()
        self.plugin = _plugin.classFactory(_FakeIface())
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None
        self.plugin.run()

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass

    def test_hatch_keeps_outline_and_cross_pattern(self):
        from qgis.core import (
            QgsFeature,
            QgsGeometry,
            QgsPointXY,
            QgsLinePatternFillSymbolLayer,
            QgsSimpleFillSymbolLayer,
            QgsSingleSymbolRenderer,
            QgsVectorLayer,
            QgsWkbTypes,
        )

        layer = QgsVectorLayer("Polygon?crs=EPSG:3035", "Final_Suitable_Areas", "memory")
        feat = QgsFeature()
        feat.setGeometry(
            QgsGeometry.fromPolygonXY(
                [[
                    QgsPointXY(0, 0),
                    QgsPointXY(100, 0),
                    QgsPointXY(100, 100),
                    QgsPointXY(0, 100),
                    QgsPointXY(0, 0),
                ]]
            )
        )
        layer.dataProvider().addFeature(feat)
        layer.updateExtents()
        self.assertEqual(layer.geometryType(), QgsWkbTypes.GeometryType.PolygonGeometry)

        self.plugin.apply_suitable_area_hatch_symbology(layer)
        renderer = layer.renderer()
        self.assertIsInstance(renderer, QgsSingleSymbolRenderer)
        symbol = renderer.symbol()
        self.assertGreaterEqual(symbol.symbolLayerCount(), 3)
        fill = symbol.symbolLayer(0)
        self.assertIsInstance(fill, QgsSimpleFillSymbolLayer)
        self.assertGreater(fill.strokeWidth(), 0.0)
        self.assertEqual(fill.strokeColor().alpha(), 255)
        self.assertEqual(fill.fillColor().alpha(), 0)
        angles = []
        for idx in range(1, symbol.symbolLayerCount()):
            hatch = symbol.symbolLayer(idx)
            self.assertIsInstance(hatch, QgsLinePatternFillSymbolLayer)
            self.assertEqual(hatch.color().alpha(), 255)
            self.assertLess(hatch.color().lightness(), 80)
            angles.append(round(float(hatch.angle()), 1))
        self.assertEqual(sorted(angles), [45.0, 135.0])
        self.assertAlmostEqual(layer.opacity(), 1.0)
