# -*- coding: utf-8 -*-
from .results_lifecycle import best_effort_ignore
# SPDX-License-Identifier: GPL-2.0-or-later
"""
AOI map tools and vector file helpers for Wind Site Select.
"""
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.core import (
    QgsDistanceArea,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsProviderRegistry,
    QgsVectorLayer,
    QgsWkbTypes,
)
try:
    from qgis.core import Qgis
except ImportError:
    Qgis = None
from qgis.gui import QgsMapTool, QgsRubberBand

AOI_MIN_POLYGON_VERTICES = 3
# Reject accidental clicks: require at least a few canvas pixels of drag.
AOI_RECTANGLE_MIN_PIXEL_SIZE = 3
# Extra vertices per edge before CRS transforms so reprojected sides stay close
# to the visual canvas rectangle (straight in canvas space).
AOI_RECTANGLE_DENSIFY_NODES_PER_EDGE = 16


def _qt_enum(group_name, member_name, fallback_attr=None):
    """Resolve Qt enums for PyQt5 (Qt.Member) and PyQt6 (Qt.Group.Member)."""
    fallback_attr = fallback_attr or member_name
    group = getattr(Qt, group_name, None)
    if group is not None and hasattr(group, member_name):
        return getattr(group, member_name)
    return getattr(Qt, fallback_attr)


QT_CROSS_CURSOR = _qt_enum("CursorShape", "CrossCursor", "CrossCursor")
QT_LEFT_BUTTON = _qt_enum("MouseButton", "LeftButton", "LeftButton")
QT_RIGHT_BUTTON = _qt_enum("MouseButton", "RightButton", "RightButton")
QT_KEY_ESCAPE = _qt_enum("Key", "Key_Escape", "Key_Escape")
QT_KEY_BACKSPACE = _qt_enum("Key", "Key_Backspace", "Key_Backspace")
QT_KEY_DELETE = _qt_enum("Key", "Key_Delete", "Key_Delete")
QT_KEY_Z = _qt_enum("Key", "Key_Z", "Key_Z")
QT_CONTROL_MODIFIER = _qt_enum("KeyboardModifier", "ControlModifier", "ControlModifier")


def _geometry_is_polygonal(g):
    """True if QgsGeometry is polygon/multipolygon (not point/line/collection-only)."""
    if not g or g.isEmpty():
        return False
    try:
        t = g.type()
        if t == QgsWkbTypes.GeometryType.PolygonGeometry or (Qgis is not None and t == Qgis.GeometryType.Polygon):
            return True
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L54")
    try:
        gt = QgsWkbTypes.geometryType(g.wkbType())
        if gt == QgsWkbTypes.GeometryType.PolygonGeometry or (Qgis is not None and gt == Qgis.GeometryType.Polygon):
            return True
        if hasattr(QgsWkbTypes, "GeometryType") and gt == QgsWkbTypes.GeometryType.Polygon:
            return True
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L62")
    return False


def is_polygonal_aoi_geometry(g):
    """Public check for polygon AOI (after normalize); use in create_aoi_layer_from_geometry."""
    return _geometry_is_polygonal(g)


def _collect_polygon_parts(geom):
    """Collect polygon QgsGeometry parts from a geometry (handles collections / multiparts)."""
    out = []
    g = QgsGeometry(geom)
    if g.isEmpty():
        return out
    if _geometry_is_polygonal(g):
        return [QgsGeometry(g)]
    try:
        for part in g.parts():
            pg = QgsGeometry(part)
            if _geometry_is_polygonal(pg) and not pg.isEmpty():
                out.append(pg)
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L85")
    return out


def normalize_polygon_aoi_geometry(geom):
    """
    Run makeValid(); if GEOS returns a GeometryCollection, merge polygon parts or buffer(0).
    """
    g = QgsGeometry(geom)
    if g.isEmpty():
        return g
    g = g.makeValid()
    if g.isEmpty():
        return g
    if _geometry_is_polygonal(g):
        return g
    u = QgsGeometry.unaryUnion([g])
    if not u.isEmpty() and _geometry_is_polygonal(u):
        return u
    polys = _collect_polygon_parts(u if not u.isEmpty() else g)
    if polys:
        merged = QgsGeometry.unaryUnion(polys)
        if not merged.isEmpty() and _geometry_is_polygonal(merged):
            return merged
        if len(polys) == 1:
            return polys[0]
    try:
        buf = u.buffer(0.0, 8) if not u.isEmpty() else g.buffer(0.0, 8)
        if not buf.isEmpty() and _geometry_is_polygonal(buf):
            return buf
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L116")
    try:
        src = u if not u.isEmpty() else g
        if not _geometry_is_polygonal(src) and not src.isEmpty():
            e = src.boundingBox()
            if e.isValid():
                pad = max(abs(e.width()), abs(e.height()), 1e-18) * 1e-6 + 1e-12
                buf2 = src.buffer(pad, 8)
                if not buf2.isEmpty() and _geometry_is_polygonal(buf2):
                    return buf2
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L127")
    try:
        e = g.boundingBox()
        if e.isValid() and e.width() > 0 and e.height() > 0:
            br = QgsGeometry.fromRect(e)
            if not br.isEmpty() and _geometry_is_polygonal(br):
                return br
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:L135")
    return g


VECTOR_FILE_FILTER = (
    "Vector files (*.shp *.SHP *.gpkg *.GPKG *.geojson *.GEOJSON *.json *.JSON);;"
    "All files (*.*)"
)


def screen_aligned_rectangle_map_points(to_map_coordinates, start_pos, end_pos):
    """
    Build four map-CRS corners of a rectangle that is axis-aligned in *canvas
    pixel space* (horizontal/vertical on screen), including when the canvas is
    rotated. ``to_map_coordinates`` is typically QgsMapTool.toMapCoordinates.
    """
    x1 = int(start_pos.x())
    y1 = int(start_pos.y())
    x2 = int(end_pos.x())
    y2 = int(end_pos.y())
    left, right = (x1, x2) if x1 <= x2 else (x2, x1)
    top, bottom = (y1, y2) if y1 <= y2 else (y2, y1)
    pixel_corners = (
        QPoint(left, top),
        QPoint(right, top),
        QPoint(right, bottom),
        QPoint(left, bottom),
    )
    return [QgsPointXY(to_map_coordinates(p)) for p in pixel_corners]


def rectangle_polygon_from_map_points(map_points):
    """Closed polygon QgsGeometry from four (or more) map corner points."""
    if not map_points or len(map_points) < 4:
        return QgsGeometry()
    ring = [QgsPointXY(p) for p in map_points]
    if ring[0] != ring[-1]:
        ring.append(QgsPointXY(ring[0]))
    return QgsGeometry.fromPolygonXY([ring])


def rectangle_drag_is_usable(start_pos, end_pos, min_pixel_size=AOI_RECTANGLE_MIN_PIXEL_SIZE):
    """True when the canvas-pixel drag has non-trivial width and height."""
    if start_pos is None or end_pos is None:
        return False
    try:
        w = abs(int(end_pos.x()) - int(start_pos.x()))
        h = abs(int(end_pos.y()) - int(start_pos.y()))
    except Exception:
        return False
    return w >= int(min_pixel_size) and h >= int(min_pixel_size)


def densify_polygon_for_crs_transform(
    geometry, extra_nodes_per_edge=AOI_RECTANGLE_DENSIFY_NODES_PER_EDGE
):
    """
    Densify polygon edges before / after CRS transforms so straight canvas
    edges do not collapse to sparse corner-only segments that look skewed.
    """
    if not geometry or geometry.isEmpty():
        return geometry
    g = QgsGeometry(geometry)
    try:
        densified = g.densifyByCount(int(extra_nodes_per_edge))
        if densified and not densified.isEmpty():
            return densified
    except Exception as _be_exc:
        best_effort_ignore(_be_exc, "aoi_tools.py:densify_polygon_for_crs_transform")
    return g


def measure_rectangle_width_height_meters(map_points, crs):
    """
    Approximate width (first→second edge) and height (second→third edge) in
    meters using QgsDistanceArea. Returns (width_m, height_m) or (None, None).
    """
    if not map_points or len(map_points) < 4 or crs is None or not crs.isValid():
        return None, None
    da = QgsDistanceArea()
    try:
        da.setSourceCrs(crs, QgsProject.instance().transformContext())
    except Exception:
        return None, None
    try:
        ell = QgsProject.instance().ellipsoid()
        if ell:
            da.setEllipsoid(ell)
        else:
            da.setEllipsoid("WGS84")
    except Exception:
        try:
            da.setEllipsoid("WGS84")
        except Exception:
            return None, None
    try:
        width_m = float(da.measureLine(map_points[0], map_points[1]))
        height_m = float(da.measureLine(map_points[1], map_points[2]))
    except Exception:
        return None, None
    if width_m != width_m or height_m != height_m:  # NaN
        return None, None
    return abs(width_m), abs(height_m)


def format_rectangle_size_label(width_m, height_m):
    """Compact width × height label in m or km."""
    if width_m is None or height_m is None:
        return ""
    try:
        w = float(width_m)
        h = float(height_m)
    except (TypeError, ValueError):
        return ""
    if w != w or h != h or w < 0 or h < 0:
        return ""
    if max(w, h) >= 1000.0:
        return "{:.2f} km × {:.2f} km".format(w / 1000.0, h / 1000.0)
    if max(w, h) >= 10.0:
        return "{:.0f} m × {:.0f} m".format(w, h)
    return "{:.1f} m × {:.1f} m".format(w, h)


def iter_vector_layers_from_path(path: str):
    """
    Yield valid QgsVectorLayer instances for the given path (handles multi-layer containers).
    """
    if not path:
        return
    vl = QgsVectorLayer(path, "aoi_import", "ogr")
    if vl.isValid():
        yield vl
        return
    try:
        registry = QgsProviderRegistry.instance()
        subs = registry.querySublayers(path)
    except (AttributeError, Exception):
        subs = []
    for sub in subs:
        try:
            uri = sub.uri()
            name = sub.name() or "layer"
            provider = sub.providerKey() or "ogr"
        except Exception as _be_exc:
            best_effort_ignore(_be_exc, "aoi_tools.py:L166")
            continue
        if not uri:
            continue
        layer = QgsVectorLayer(uri, name, provider)
        if layer.isValid():
            yield layer


def collect_polygon_geometries_from_layer(layer: QgsVectorLayer):
    """Collect polygon geometries from a vector layer (skips empty / non-polygon)."""
    geoms = []
    if not layer or not layer.isValid():
        return geoms
    for feat in layer.getFeatures():
        g = feat.geometry()
        if g is None or g.isEmpty():
            continue
        if g.type() != QgsWkbTypes.GeometryType.PolygonGeometry:
            continue
        geoms.append(QgsGeometry(g))
    return geoms


def merge_polygon_geometries(geoms):
    """Merge polygon geometries with unaryUnion; returns single QgsGeometry or None."""
    if not geoms:
        return None
    if len(geoms) == 1:
        return QgsGeometry(geoms[0])
    return QgsGeometry.unaryUnion(geoms)


def load_polygon_geometry_from_vector_file(path: str):
    """
    Load and merge all polygon features from supported vector files.

    Returns:
        tuple: (QgsGeometry, QgsCoordinateReferenceSystem)

    Raises:
        ValueError: with a user-facing message on failure.
    """
    if not path or not path.strip():
        raise ValueError("No file path provided.")
    layers = list(iter_vector_layers_from_path(path))
    if not layers:
        raise ValueError(
            "Could not open the file as a vector layer.\n\n"
            "Check that the path is valid and the format is supported (.shp, .gpkg, .geojson)."
        )
    all_geoms = []
    crs = None
    for layer in layers:
        if crs is None and layer.crs().isValid():
            crs = layer.crs()
        all_geoms.extend(collect_polygon_geometries_from_layer(layer))
    if not all_geoms:
        raise ValueError(
            "No polygon or multipolygon features were found in the file.\n\n"
            "Use a layer that contains at least one polygon feature."
        )
    merged = merge_polygon_geometries(all_geoms)
    if merged is None or merged.isEmpty():
        raise ValueError("Merged AOI geometry is empty.")
    merged = normalize_polygon_aoi_geometry(merged)
    if merged.isEmpty():
        raise ValueError("AOI geometry is empty after makeValid().")
    if not is_polygonal_aoi_geometry(merged):
        raise ValueError("AOI must be polygon or multipolygon geometry.")
    if crs is None or not crs.isValid():
        raise ValueError("The layer has no valid CRS. Please define CRS on the file or use another source.")
    return merged, crs


class RectangleMapTool(QgsMapTool):
    """
    Draw a screen-aligned AOI rectangle with live rubber-band preview.

    Press–drag–release on the left button. The preview and the committed
    geometry use the same four canvas-pixel corners converted to map CRS, so
    the outline stays horizontal/vertical on screen (including under canvas
    rotation). Escape cancels. Finalization happens only on mouse release.
    """

    def __init__(self, canvas, on_finished, on_cancelled=None, parent=None, status_callback=None):
        super().__init__(canvas)
        self.canvas = canvas
        self._on_finished = on_finished
        self._on_cancelled = on_cancelled
        self._parent = parent
        self._status_callback = status_callback
        self._start_pos = None
        self._dragging = False
        self._rubber_band = None
        self._committed = False
        self.setCursor(QT_CROSS_CURSOR)

    def _qt(self):
        try:
            return self._parent.get_qt_constants() if self._parent else None
        except Exception:
            return None

    def _make_rubber(self):
        self._cleanup_rubber()
        qt = self._qt()
        red = qt.get("red", 0xFF0000) if qt else 0xFF0000
        rb = QgsRubberBand(self.canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
        rb.setColor(QColor(red))
        rb.setFillColor(QColor(0, 0, 0, 0))
        rb.setWidth(2)
        self._rubber_band = rb

    def _cleanup_rubber(self):
        if self._rubber_band is not None:
            try:
                self._rubber_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
                if self.canvas and self.canvas.scene():
                    self.canvas.scene().removeItem(self._rubber_band)
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool._cleanup_rubber")
            self._rubber_band = None

    def _clear_status(self):
        if self._status_callback:
            try:
                self._status_callback("")
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool._clear_status")

    def _geometry_from_drag(self, start_pos, end_pos):
        if not rectangle_drag_is_usable(start_pos, end_pos):
            return QgsGeometry()
        corners = screen_aligned_rectangle_map_points(
            self.toMapCoordinates, start_pos, end_pos
        )
        return rectangle_polygon_from_map_points(corners)

    def _update_preview(self, end_pos):
        if self._start_pos is None or end_pos is None:
            return
        if self._rubber_band is None:
            self._make_rubber()
        geom = self._geometry_from_drag(self._start_pos, end_pos)
        rb = self._rubber_band
        rb.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        if geom.isEmpty():
            self._clear_status()
            return
        rb.setToGeometry(geom, None)
        if self._status_callback:
            try:
                corners = screen_aligned_rectangle_map_points(
                    self.toMapCoordinates, self._start_pos, end_pos
                )
                crs = self.canvas.mapSettings().destinationCrs()
                w_m, h_m = measure_rectangle_width_height_meters(corners, crs)
                label = format_rectangle_size_label(w_m, h_m)
                self._status_callback(label)
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool.status")

    def canvasPressEvent(self, event):
        if event.button() != QT_LEFT_BUTTON:
            return
        self._committed = False
        self._dragging = True
        self._start_pos = QPoint(event.pos())
        self._make_rubber()
        self._update_preview(self._start_pos)
        event.accept()

    def canvasMoveEvent(self, event):
        if not self._dragging or self._start_pos is None:
            return
        self._update_preview(event.pos())
        event.accept()

    def canvasReleaseEvent(self, event):
        if event.button() != QT_LEFT_BUTTON or not self._dragging:
            return
        end_pos = QPoint(event.pos())
        self._dragging = False
        geom = self._geometry_from_drag(self._start_pos, end_pos)
        self._start_pos = None
        self._clear_status()
        if geom.isEmpty():
            self._cleanup_rubber()
            event.accept()
            return
        # Keep preview until the host replaces it with the committed AOI rubber band.
        self._cleanup_rubber()
        self._committed = True
        try:
            self.canvas.unsetMapTool(self)
        except Exception as _be_exc:
            best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool.unset")
        if self._on_finished:
            try:
                self._on_finished(geom)
            except Exception as e:
                QMessageBox.critical(
                    self._parent.dlg if self._parent and hasattr(self._parent, "dlg") else None,
                    "AOI Error",
                    str(e),
                )
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == QT_KEY_ESCAPE:
            self._cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def _cancel(self):
        self._dragging = False
        self._start_pos = None
        self._cleanup_rubber()
        self._clear_status()
        if self._on_cancelled:
            try:
                self._on_cancelled()
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool._on_cancelled")
        try:
            self.canvas.unsetMapTool(self)
        except Exception as _be_exc:
            best_effort_ignore(_be_exc, "aoi_tools.py:RectangleMapTool.cancel_unset")

    def activate(self):
        self._dragging = False
        self._start_pos = None
        self._committed = False
        self._cleanup_rubber()
        self._clear_status()
        super().activate()

    def deactivate(self):
        # If the tool is replaced mid-drag, drop the temporary rubber band.
        if not self._committed:
            self._cleanup_rubber()
        self._dragging = False
        self._start_pos = None
        self._clear_status()
        super().deactivate()


class PolygonMapTool(QgsMapTool):
    """
    Digitize a polygon AOI: left-click vertices, move shows preview,
    right-click or double-click to finish, Esc to cancel,
    Backspace / Ctrl+Z to undo last vertex.
    """

    def __init__(self, canvas, on_finished, on_cancelled=None, parent=None):
        super().__init__(canvas)
        self.canvas = canvas
        self._on_finished = on_finished
        self._on_cancelled = on_cancelled
        self._parent = parent
        self._msg_parent = None
        self.points = []
        self._cursor_point = None
        self._rubber_band = None
        self.setCursor(QT_CROSS_CURSOR)

    def _message_parent(self):
        if self._msg_parent is None:
            try:
                w = self.canvas.window()
                self._msg_parent = w if w is not None else self._parent
            except Exception:
                self._msg_parent = self._parent
        return self._msg_parent

    def _qt(self):
        try:
            return self._parent.get_qt_constants() if self._parent else None
        except Exception:
            return None

    def _make_rubber(self):
        self._cleanup_rubber()
        qt = self._qt()
        red = qt.get("red", 0xFF0000) if qt else 0xFF0000
        rb = QgsRubberBand(self.canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
        rb.setColor(QColor(red))
        rb.setFillColor(QColor(0, 0, 0, 0))
        rb.setWidth(2)
        self._rubber_band = rb

    def _cleanup_rubber(self):
        if self._rubber_band is not None:
            try:
                self._rubber_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
                if self.canvas and self.canvas.scene():
                    self.canvas.scene().removeItem(self._rubber_band)
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:L291")
            self._rubber_band = None

    def _redraw_rubber(self):
        if self._rubber_band is None:
            self._make_rubber()
        rb = self._rubber_band
        rb.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        if len(self.points) == 0:
            return
        ring = []
        for p in self.points:
            ring.append(p)
        if self._cursor_point is not None:
            ring.append(self._cursor_point)
        if len(ring) < 2:
            for p in ring:
                rb.addPoint(p)
            return
        if len(ring) >= 3:
            closed = list(ring)
            closed.append(self.points[0])
            poly = QgsGeometry.fromPolygonXY([closed])
            rb.setToGeometry(poly, None)
        else:
            ls = QgsGeometry.fromPolylineXY(ring)
            rb.setToGeometry(ls, None)

    def canvasMoveEvent(self, event):
        self._cursor_point = self.toMapCoordinates(event.pos())
        self._redraw_rubber()

    def canvasReleaseEvent(self, event):
        if event.button() == QT_RIGHT_BUTTON:
            self._cursor_point = None
            self._try_finish()
            event.accept()
            return
        if event.button() == QT_LEFT_BUTTON:
            self._cursor_point = None
            p = self.toMapCoordinates(event.pos())
            self.points.append(QgsPointXY(p))
            self._redraw_rubber()
            event.accept()
            return
        super().canvasReleaseEvent(event)

    def canvasDoubleClickEvent(self, event):
        """Finish digitizing (two-click finish gesture; may add one extra vertex — use Undo)."""
        self._cursor_point = None
        self._try_finish()
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        if key == QT_KEY_ESCAPE:
            self._cancel()
            event.accept()
            return
        if key == QT_KEY_BACKSPACE or key == QT_KEY_DELETE:
            self._undo_vertex()
            event.accept()
            return
        if key == QT_KEY_Z and (mods & QT_CONTROL_MODIFIER):
            self._undo_vertex()
            event.accept()
            return
        super().keyPressEvent(event)

    def _undo_vertex(self):
        if self.points:
            self.points.pop()
            self._redraw_rubber()

    def _cancel(self):
        self.points = []
        self._cursor_point = None
        self._cleanup_rubber()
        if self._on_cancelled:
            try:
                self._on_cancelled()
            except Exception as _be_exc:
                best_effort_ignore(_be_exc, "aoi_tools.py:L374")
        self.canvas.unsetMapTool(self)

    def _try_finish(self):
        self._cursor_point = None
        if len(self.points) < AOI_MIN_POLYGON_VERTICES:
            QMessageBox.warning(
                self._parent.dlg if self._parent and hasattr(self._parent, "dlg") else None,
                "AOI Polygon",
                f"At least {AOI_MIN_POLYGON_VERTICES} vertices are required to close the polygon.",
            )
            self._redraw_rubber()
            return
        ring = [QgsPointXY(p) for p in self.points]
        ring.append(ring[0])
        geom = QgsGeometry.fromPolygonXY([ring])
        geom = normalize_polygon_aoi_geometry(geom)
        if geom.isEmpty():
            QMessageBox.critical(
                self._message_parent(),
                "Invalid AOI",
                "The polygon geometry is empty after repair.\n\n"
                "Try again with a simpler shape.",
            )
            return
        if hasattr(geom, "isGeosValid") and not geom.isGeosValid():
            QMessageBox.critical(
                self._message_parent(),
                "Invalid AOI",
                "The polygon geometry is invalid even after repair.\n\n"
                "Try again with a simpler shape or more spacing between vertices.",
            )
            return
        self._cleanup_rubber()
        self.canvas.unsetMapTool(self)
        if self._on_finished:
            try:
                self._on_finished(geom)
            except Exception as e:
                QMessageBox.critical(
                    self._message_parent(),
                    "AOI Error",
                    str(e),
                )

    def activate(self):
        self.points = []
        self._cursor_point = None
        self._make_rubber()
        super().activate()

    def deactivate(self):
        self._cleanup_rubber()
        super().deactivate()
