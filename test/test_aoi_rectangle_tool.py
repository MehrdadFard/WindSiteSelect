# -*- coding: utf-8 -*-
"""
AOI rectangle drawing / CRS fidelity tests for Wind Site Select 0.3.4.

Evidence type: helper + map-tool integration under QGIS 4.0.3 (offscreen).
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

        QgsApplication.setPrefixPath(qgis_prefix, True)
        _app = QgsApplication([], False)
        _app.initQgis()
        _plugin = _mount_public_plugin()
        _QGIS = True
        return True
    except Exception as exc:
        _qgis_err = exc
        _QGIS = False
        return False


class _FakeMapSettings:
    def __init__(self, crs):
        self._crs = crs

    def destinationCrs(self):
        return self._crs


class _FakeCanvas:
    def __init__(self, crs_authid="EPSG:3857"):
        from qgis.core import QgsCoordinateReferenceSystem

        self._crs = QgsCoordinateReferenceSystem(crs_authid)
        self._tool = None
        self._scene = object()

    def mapSettings(self):
        return _FakeMapSettings(self._crs)

    def setMapTool(self, tool):
        self._tool = tool
        if tool is not None:
            tool.activate()

    def unsetMapTool(self, tool):
        if self._tool is tool:
            if tool is not None:
                tool.deactivate()
            self._tool = None

    def mapTool(self):
        return self._tool

    def scene(self):
        return self._scene

    def window(self):
        return None

    def setToolTip(self, *a, **k):
        pass


class _FakeEvent:
    def __init__(self, x, y, button=None, key=None):
        from qgis.PyQt.QtCore import QPoint
        from wind_site_select.aoi_tools import QT_LEFT_BUTTON

        self._pos = QPoint(int(x), int(y))
        self._button = button if button is not None else QT_LEFT_BUTTON
        self._key = key
        self.accepted = False

    def pos(self):
        return self._pos

    def button(self):
        return self._button

    def key(self):
        return self._key

    def accept(self):
        self.accepted = True


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class AoiRectangleHelperTests(unittest.TestCase):
    def test_01_pixel_drag_usability(self):
        from qgis.PyQt.QtCore import QPoint
        from wind_site_select.aoi_tools import rectangle_drag_is_usable

        self.assertFalse(rectangle_drag_is_usable(QPoint(10, 10), QPoint(11, 12)))
        self.assertTrue(rectangle_drag_is_usable(QPoint(10, 10), QPoint(20, 25)))

    def test_02_screen_aligned_corners_axis_order(self):
        from qgis.PyQt.QtCore import QPoint
        from wind_site_select.aoi_tools import (
            rectangle_polygon_from_map_points,
            screen_aligned_rectangle_map_points,
        )

        def identity(pt):
            from qgis.core import QgsPointXY

            return QgsPointXY(float(pt.x()), float(-pt.y()))

        pts = screen_aligned_rectangle_map_points(
            identity, QPoint(10, 40), QPoint(50, 10)
        )
        self.assertEqual(len(pts), 4)
        # left/top, right/top, right/bottom, left/bottom in pixel space
        self.assertEqual((pts[0].x(), pts[0].y()), (10.0, -10.0))
        self.assertEqual((pts[1].x(), pts[1].y()), (50.0, -10.0))
        self.assertEqual((pts[2].x(), pts[2].y()), (50.0, -40.0))
        self.assertEqual((pts[3].x(), pts[3].y()), (10.0, -40.0))
        geom = rectangle_polygon_from_map_points(pts)
        self.assertFalse(geom.isEmpty())
        self.assertTrue(geom.isGeosValid())

    def test_03_size_label_units(self):
        from wind_site_select.aoi_tools import format_rectangle_size_label

        self.assertIn("km", format_rectangle_size_label(2500.0, 1800.0))
        self.assertIn("m", format_rectangle_size_label(120.0, 80.0))
        self.assertEqual(format_rectangle_size_label(None, 1.0), "")

    def test_04_densify_increases_vertices(self):
        from qgis.core import QgsGeometry, QgsRectangle
        from wind_site_select.aoi_tools import densify_polygon_for_crs_transform

        g = QgsGeometry.fromRect(QgsRectangle(0, 0, 100, 50))
        before = len(g.asPolygon()[0]) if g.asPolygon() else 0
        d = densify_polygon_for_crs_transform(g, extra_nodes_per_edge=8)
        after = len(d.asPolygon()[0]) if d.asPolygon() else 0
        self.assertGreater(after, before)

    def test_05_reproject_without_axis_align_preserves_non_bbox_shape(self):
        """
        Corner-only rectangle reprojected then bbox-snapped enlarges / tilts on
        reverse display. Densified polygon without axis-align keeps the drawn area.
        """
        from qgis.core import (
            QgsCoordinateReferenceSystem,
            QgsCoordinateTransform,
            QgsGeometry,
            QgsPointXY,
            QgsProject,
        )
        from wind_site_select.aoi_tools import densify_polygon_for_crs_transform

        # Synthetic canvas-CRS parallelogram (simulates rotated-canvas corners)
        ring = [
            QgsPointXY(1000000, 6000000),
            QgsPointXY(1001000, 6000200),
            QgsPointXY(1001200, 5999200),
            QgsPointXY(1000200, 5999000),
            QgsPointXY(1000000, 6000000),
        ]
        src = QgsGeometry.fromPolygonXY([ring])
        densified = densify_polygon_for_crs_transform(src, 12)
        src_crs = QgsCoordinateReferenceSystem("EPSG:3857")
        dst_crs = QgsCoordinateReferenceSystem("EPSG:3035")
        tr = QgsCoordinateTransform(src_crs, dst_crs, QgsProject.instance())
        g = QgsGeometry(densified)
        result = g.transform(tr)
        self.assertIn(result, (0, True))  # PyQGIS may return 0 / enum
        self.assertFalse(g.isEmpty())
        self.assertTrue(g.isGeosValid())
        bbox = QgsGeometry.fromRect(g.boundingBox())
        # Drawn/reprojected polygon must not be identical to its EN bbox in general
        # (axis-align was the old tilted-display bug source).
        self.assertFalse(g.equals(bbox))

    def test_06_measure_meters_projected(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY
        from wind_site_select.aoi_tools import measure_rectangle_width_height_meters

        crs = QgsCoordinateReferenceSystem("EPSG:3035")
        pts = [
            QgsPointXY(4500000, 3200000),
            QgsPointXY(4501000, 3200000),
            QgsPointXY(4501000, 3200500),
            QgsPointXY(4500000, 3200500),
        ]
        w, h = measure_rectangle_width_height_meters(pts, crs)
        self.assertIsNotNone(w)
        self.assertIsNotNone(h)
        self.assertAlmostEqual(w, 1000.0, delta=5.0)
        self.assertAlmostEqual(h, 500.0, delta=5.0)


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class AoiRectangleMapToolTests(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle
        from qgis.gui import QgsMapCanvas
        from wind_site_select.aoi_tools import RectangleMapTool

        self.finished = []
        self.cancelled = []
        self.status = []
        self.canvas = QgsMapCanvas()
        self.canvas.resize(400, 300)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
        self.canvas.setExtent(QgsRectangle(0, 0, 4000, 3000))
        self.canvas.show()

        self.tool = RectangleMapTool(
            self.canvas,
            on_finished=lambda g: self.finished.append(g),
            on_cancelled=lambda: self.cancelled.append(True),
            parent=None,
            status_callback=lambda m: self.status.append(m),
        )
        self.canvas.setMapTool(self.tool)

    def tearDown(self):
        try:
            self.canvas.unsetMapTool(self.tool)
        except Exception:
            pass
        try:
            self.tool.deactivate()
        except Exception:
            pass
        self.canvas.close()

    def test_07_preview_updates_on_move_finalize_on_release(self):
        from wind_site_select.aoi_tools import QT_LEFT_BUTTON

        self.tool.canvasPressEvent(_FakeEvent(10, 10, QT_LEFT_BUTTON))
        self.assertTrue(self.tool._dragging)
        self.assertEqual(len(self.finished), 0)
        self.tool.canvasMoveEvent(_FakeEvent(80, 90, QT_LEFT_BUTTON))
        self.assertIsNotNone(self.tool._rubber_band)
        self.assertEqual(len(self.finished), 0)
        self.tool.canvasReleaseEvent(_FakeEvent(80, 90, QT_LEFT_BUTTON))
        self.assertEqual(len(self.finished), 1)
        self.assertFalse(self.finished[0].isEmpty())
        self.assertFalse(self.tool._dragging)

    def test_08_zero_area_rejected(self):
        from wind_site_select.aoi_tools import QT_LEFT_BUTTON

        self.tool.canvasPressEvent(_FakeEvent(10, 10, QT_LEFT_BUTTON))
        self.tool.canvasReleaseEvent(_FakeEvent(11, 11, QT_LEFT_BUTTON))
        self.assertEqual(len(self.finished), 0)

    def test_09_escape_cancels(self):
        from wind_site_select.aoi_tools import QT_KEY_ESCAPE, QT_LEFT_BUTTON

        self.tool.canvasPressEvent(_FakeEvent(10, 10, QT_LEFT_BUTTON))
        self.tool.canvasMoveEvent(_FakeEvent(80, 90, QT_LEFT_BUTTON))

        class KeyEv:
            def __init__(self, key):
                self._key = key
                self.accepted = False

            def key(self):
                return self._key

            def accept(self):
                self.accepted = True

        self.tool.keyPressEvent(KeyEv(QT_KEY_ESCAPE))
        self.assertEqual(len(self.finished), 0)
        self.assertEqual(len(self.cancelled), 1)
        self.assertFalse(self.tool._dragging)

    def test_10_deactivate_cleans_orphan_rubber(self):
        from wind_site_select.aoi_tools import QT_LEFT_BUTTON

        self.tool.canvasPressEvent(_FakeEvent(10, 10, QT_LEFT_BUTTON))
        self.tool.canvasMoveEvent(_FakeEvent(80, 90, QT_LEFT_BUTTON))
        self.assertIsNotNone(self.tool._rubber_band)
        self.tool.deactivate()
        self.assertIsNone(self.tool._rubber_band)


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class AoiRectangleControllerContractTests(unittest.TestCase):
    def test_11_area_selected_no_longer_axis_aligns(self):
        """Source contract: rectangle finalize must not force analysis-CRS bbox."""
        path = os.path.join(ROOT, "wind_suitability.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        # Find area_selected body region
        idx = text.find("def area_selected(")
        self.assertGreater(idx, 0)
        body = text[idx : idx + 1200]
        self.assertIn("axis_align_in_analysis_crs=False", body)
        self.assertNotIn("axis_align_in_analysis_crs=True", body)
        self.assertIn("densify_polygon_for_crs_transform", body)

    def test_12_polygon_tool_still_exported(self):
        from wind_site_select.aoi_tools import PolygonMapTool, RectangleMapTool

        self.assertTrue(callable(PolygonMapTool))
        self.assertTrue(callable(RectangleMapTool))


if __name__ == "__main__":
    unittest.main()
