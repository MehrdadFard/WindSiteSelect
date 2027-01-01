# -*- coding: utf-8 -*-
"""
Spatial Filter Layers initial empty-state layout and placeholder lifecycle tests.

Verifies the first-open placeholder uses the same compact 3-row card as dynamically
added entries, and that empty placeholders are not treated as active filter layers.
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


def _process_events():
    from qgis.PyQt.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        for _ in range(5):
            app.processEvents()


def _card_controls(row_info):
    """Return the three-row control widgets for a spatial-filter card."""
    return {
        "path": row_info.get("line_edit"),
        "browse": row_info.get("browse_button"),
        "filter": row_info.get("filter_button"),
        "buffer": row_info.get("buffer_spin"),
        "role": row_info.get("role_widget"),
        "subtract": row_info.get("subtract_button"),
        "remove": row_info.get("remove_button"),
        "widget": row_info.get("widget"),
    }


@unittest.skipUnless(_bootstrap_qgis(), "QGIS 4.0.3 unavailable: {}".format(_qgis_err))
class SpatialFilterEmptyStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qgis.core import QgsProject
        from qgis.PyQt.QtWidgets import QMainWindow

        QgsProject.instance().clear()
        cls._main = QMainWindow()
        cls._main.resize(1200, 800)
        cls._main.show()

    def setUp(self):
        from qgis.core import QgsProject
        from qgis.PyQt.QtCore import QSettings

        QgsProject.instance().clear()
        QSettings().setValue("wind_site_select/ui_presentation_mode", "window")
        self.workdir = tempfile.mkdtemp(prefix="wss_spatial_empty_")
        self.iface = _FakeIface(self._main)
        self.plugin = _plugin.classFactory(self.iface)
        self.plugin.initGui()
        self.plugin.add_basemap = lambda: None
        self.plugin.run()
        _process_events()

    def tearDown(self):
        try:
            self.plugin.unload()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)

    def _show_spatial_filter_tab(self):
        panel = self.plugin.panel
        tw = panel.tabWidget_EXC
        for i in range(tw.count()):
            if "Spatial Filter" in (tw.tabText(i) or ""):
                tw.setCurrentIndex(i)
                break
        else:
            # Fallback: tab_4 is Spatial Filter Layers in the .ui file
            tab = getattr(panel, "tab_4", None)
            if tab is not None:
                tw.setCurrentWidget(tab)
        _process_events()
        return panel

    def _resize_panel(self, width, height=720):
        panel = self._show_spatial_filter_tab()
        panel.setMaximumWidth(16777215)
        panel.resize(width, height)
        # Keep a ceiling for narrow-dock checks without permanently locking wide mode.
        if width <= 600:
            panel.setMaximumWidth(width)
        host = self.plugin.window_host or self.plugin.dock_host
        if host is not None:
            try:
                host.resize(max(width + 40, 560), height + 80)
            except Exception:
                pass
        _process_events()
        return panel

    def test_01_initial_placeholder_is_single_compact_three_row_card(self):
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        row = self.plugin.spatial_filter_rows[0]
        ctrls = _card_controls(row)
        for key in ("path", "browse", "filter", "buffer", "role", "subtract", "remove", "widget"):
            self.assertIsNotNone(ctrls[key], "missing control: {}".format(key))

        self.assertEqual(ctrls["path"].placeholderText(), "Select excluded / included layer...")
        self.assertFalse((ctrls["path"].text() or "").strip())
        self.assertFalse(ctrls["filter"].isEnabled())
        self.assertFalse(ctrls["subtract"].isEnabled())
        self.assertFalse(ctrls["remove"].isEnabled())
        self.assertEqual(ctrls["role"].currentText(), "Exclude")
        self.assertAlmostEqual(ctrls["buffer"].value(), 0.0, places=2)

        panel = self._resize_panel(900)
        scroll = getattr(panel, "scrollArea", None)
        self.assertIsNotNone(scroll)
        viewport_h = max(scroll.viewport().height(), 1)
        card_h = ctrls["widget"].height()
        hint_h = ctrls["widget"].sizeHint().height()
        # Compact card must not stretch to fill the scroll viewport (Screenshots 1/2 bug).
        self.assertLess(card_h, max(220, int(viewport_h * 0.55)))
        self.assertLessEqual(card_h, max(hint_h + 32, 180))
        self.assertGreater(card_h, 70)
        self.assertTrue(ctrls["widget"].isVisible())

        # Three control rows packed near the top of the card (no large internal gap).
        path_y = ctrls["path"].mapTo(ctrls["widget"], ctrls["path"].rect().topLeft()).y()
        buffer_y = ctrls["buffer"].mapTo(ctrls["widget"], ctrls["buffer"].rect().topLeft()).y()
        subtract_y = ctrls["subtract"].mapTo(ctrls["widget"], ctrls["subtract"].rect().topLeft()).y()
        self.assertLess(path_y, buffer_y)
        self.assertLess(buffer_y, subtract_y)
        self.assertLess(subtract_y - path_y, 160)

    def test_02_empty_placeholder_excluded_from_processing_rows(self):
        exclude_rows = self.plugin.get_spatial_filter_rows_by_role("exclude")
        self.assertEqual(len(exclude_rows), 1)
        # Dedup/processing path skips empty paths (same gate as apply_spatial_filters_raster).
        processable = [r for r in exclude_rows if (r.get("path") or "").strip()]
        self.assertEqual(processable, [])
        self.assertFalse(self.plugin._spatial_filter_row_has_path(exclude_rows[0]))

    def test_03_add_multiple_entries_reuse_same_card_structure(self):
        first = self.plugin.spatial_filter_rows[0]
        second = self.plugin.add_excluded_layer_row()
        third = self.plugin.add_excluded_layer_row()
        _process_events()
        self.assertEqual(len(self.plugin.spatial_filter_rows), 3)
        self.assertIs(self.plugin.spatial_filter_rows[0], first)
        self.assertIs(self.plugin.spatial_filter_rows[1], second)
        self.assertIs(self.plugin.spatial_filter_rows[2], third)

        heights = []
        for row in self.plugin.spatial_filter_rows:
            ctrls = _card_controls(row)
            for key in ("path", "browse", "filter", "buffer", "role", "subtract", "remove"):
                self.assertIsNotNone(ctrls[key])
            # Extra empty cards are removable; sole empty was not.
            self.assertTrue(ctrls["remove"].isEnabled())
            self.assertFalse(ctrls["subtract"].isEnabled())
            heights.append(ctrls["widget"].sizeHint().height())

        self.assertLessEqual(max(heights) - min(heights), 8)

    def test_04_remove_configured_entries_keeps_one_placeholder(self):
        row_a = self.plugin.spatial_filter_rows[0]
        row_a["path"] = os.path.join(self.workdir, "a.geojson")
        row_a["line_edit"].setText(row_a["path"])
        self.plugin._refresh_spatial_filter_row_actions()

        row_b = self.plugin.add_excluded_layer_row()
        row_b["path"] = os.path.join(self.workdir, "b.geojson")
        row_b["line_edit"].setText(row_b["path"])
        self.plugin._refresh_spatial_filter_row_actions()
        self.assertEqual(len(self.plugin.spatial_filter_rows), 2)

        self.plugin.remove_excluded_layer_row(row_a)
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        remaining = self.plugin.spatial_filter_rows[0]
        self.assertIs(remaining, row_b)

        self.plugin.remove_excluded_layer_row(row_b)
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        placeholder = self.plugin.spatial_filter_rows[0]
        self.assertIsNot(placeholder, row_b)
        self.assertFalse(self.plugin._spatial_filter_row_has_path(placeholder))
        self.assertFalse(placeholder["remove_button"].isEnabled())
        self.assertFalse(placeholder["subtract_button"].isEnabled())
        self.assertFalse(placeholder["filter_button"].isEnabled())

    def test_05_no_duplicate_placeholders_on_reset(self):
        self.plugin.add_excluded_layer_row()
        self.plugin.add_excluded_layer_row()
        self.assertGreaterEqual(len(self.plugin.spatial_filter_rows), 3)
        self.plugin._reset_spatial_filter_ui()
        _process_events()
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        self.assertFalse(self.plugin._spatial_filter_row_has_path(self.plugin.spatial_filter_rows[0]))

    def test_06_presentation_modes_preserve_compact_placeholder(self):
        from wind_site_select.wind_suitability_dialog import UI_MODE_DOCK, UI_MODE_WINDOW

        row = self.plugin.spatial_filter_rows[0]
        card = row["widget"]
        self._resize_panel(520)
        window_h = card.height()

        self.plugin._on_presentation_mode_requested(UI_MODE_DOCK)
        _process_events()
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        self.assertIs(self.plugin.spatial_filter_rows[0], row)
        self._show_spatial_filter_tab()
        dock_panel = self.plugin.panel
        dock_panel.setMaximumWidth(520)
        dock_panel.resize(520, 720)
        _process_events()
        dock_h = card.height()

        self.plugin._on_presentation_mode_requested(UI_MODE_WINDOW)
        _process_events()
        self._show_spatial_filter_tab()
        self.assertEqual(len(self.plugin.spatial_filter_rows), 1)
        self.assertLess(window_h, 220)
        self.assertLess(dock_h, 220)
        self.assertGreater(window_h, 70)
        self.assertGreater(dock_h, 70)
        self.assertLessEqual(abs(window_h - dock_h), 60)

    def test_07_narrow_and_wide_widths_keep_controls_visible(self):
        for width in (480, 520, 540, 800, 1000):
            with self.subTest(width=width):
                panel = self._resize_panel(width)
                row = self.plugin.spatial_filter_rows[0]
                ctrls = _card_controls(row)
                card = ctrls["widget"]
                self.assertTrue(card.isVisible())
                self.assertLess(card.height(), 220)
                self.assertGreater(card.height(), 70)
                for key in ("path", "browse", "filter", "buffer", "role", "subtract", "remove"):
                    w = ctrls[key]
                    self.assertTrue(w.isVisible(), "{} hidden at {}px".format(key, width))
                    self.assertGreater(w.width(), 0, "{} zero width at {}px".format(key, width))
                # Path row should not clip Browse/Filter off the card.
                browse_right = ctrls["browse"].mapTo(card, ctrls["browse"].rect().topRight()).x()
                filter_right = ctrls["filter"].mapTo(card, ctrls["filter"].rect().topRight()).x()
                self.assertLessEqual(browse_right, card.width() + 4)
                self.assertLessEqual(filter_right, card.width() + 4)
                scroll = panel.scrollArea
                self.assertLessEqual(card.width(), scroll.viewport().width() + 12)


if __name__ == "__main__":
    unittest.main()
