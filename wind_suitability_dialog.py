# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""
/***************************************************************************
 Wind Site Select — presentation hosts
                                 A QGIS plugin
 Wind Site Select — GIS-based Wind Energy Site Selection
                             -------------------
        begin                : 2025-06-11
    copyright            : (C) 2025 by Mehrdad Fard
        email                : greensite.ai@gmail.com
 ***************************************************************************/

Shared UI content (WindSuitabilityPanel) can be hosted either in a standalone
QDialog window or in a QgsDockWidget. One panel instance is reparented between
hosts; workflow state lives on the controller, not on the host.
"""

import os

from qgis.PyQt import uic
from qgis.PyQt import QtWidgets
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal, QEvent
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
)

try:
    from qgis.gui import QgsDockWidget
except ImportError:  # pragma: no cover - QGIS always provides this in target builds
    QgsDockWidget = QtWidgets.QDockWidget  # type: ignore

from . import results_lifecycle as _rl
from .wizard_help import install_wizard_help

FORM_CLASS, _ = uic.loadUiType(
    os.path.join(os.path.dirname(__file__), "wind_suitability_dialog_base.ui")
)

UI_MODE_WINDOW = "window"
UI_MODE_DOCK = "dock"
UI_MODE_SETTINGS_KEY = "wind_site_select/ui_presentation_mode"
UI_MODE_DEFAULT = UI_MODE_WINDOW

# Recommended host sizes (logical px; DPI may scale).
DOCK_PREFERRED_WIDTH = 540
DOCK_MINIMUM_WIDTH = 480
WINDOW_PREFERRED_WIDTH = 700
WINDOW_PREFERRED_HEIGHT = 720
WINDOW_MINIMUM_WIDTH = 520
PANEL_MINIMUM_WIDTH = 460


def normalize_ui_mode(value):
    """Return a canonical presentation mode string."""
    raw = (value or "").strip().lower() if isinstance(value, str) else UI_MODE_DEFAULT
    if raw in ("dock", "docked", "panel", "docked_panel", "docked-panel"):
        return UI_MODE_DOCK
    return UI_MODE_WINDOW


def _expanding_h():
    return QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


def _expanding_both():
    return QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)


def _qt_object_alive(obj):
    """Return False when a Qt/SIP wrapper is missing or already deleted."""
    if obj is None:
        return False
    try:
        return not sip.isdeleted(obj)
    except (RuntimeError, TypeError) as exc:
        _rl.best_effort_ignore(exc, "wind_suitability_dialog.py:_qt_object_alive")
        return False


def _ignore_qt_lifecycle(exc, context):
    """
    Record expected Qt/SIP lifecycle failures (deleted wrappers, torn-down hosts).

    Used for optional UI polish and host close notifications where continuing is
    safe after clearing or falling back. Never raises.
    """
    _rl.best_effort_ignore(exc, context)


def _clear_fixed_width_constraints(widget):
    """Drop Designer min/max widths that cause clipping in narrow docks."""
    if not _qt_object_alive(widget):
        return
    # QWidget size APIs are stable on QGIS 4 / Qt6; no try/except needed once alive.
    widget.setMinimumWidth(0)
    widget.setMaximumWidth(16777215)
    # Keep height hints usable but allow layout to manage width.
    sp = widget.sizePolicy()
    if isinstance(widget, QLineEdit):
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, sp.verticalPolicy())
    elif isinstance(widget, QPushButton):
        widget.setSizePolicy(QSizePolicy.Policy.Preferred, sp.verticalPolicy())
        widget.setMinimumHeight(max(widget.minimumHeight(), 26))


def _hbox(*widgets, stretch_index=None, spacing=6):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    for i, w in enumerate(widgets):
        if w is None:
            continue
        if isinstance(w, int):
            row.addSpacing(w)
            continue
        if isinstance(w, QSpacerItem):
            row.addItem(w)
            continue
        row.addWidget(w)
        if stretch_index is not None and i == stretch_index:
            row.setStretch(row.count() - 1, 1)
    return row


class WindSuitabilityPanel(QWidget, FORM_CLASS):
    """Reusable main UI content shared by window and dock hosts."""

    presentationModeChangeRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super(WindSuitabilityPanel, self).__init__(parent)
        self.setupUi(self)
        self._mode_combo = None
        self._suppress_mode_signal = False
        self._apply_responsive_shell()
        self._build_presentation_mode_selector()
        self._relayout_prospect_area_tab()
        self._relax_other_tabs()
        self._relayout_decision_making_tab()
        self._apply_primary_action_styles()
        install_wizard_help(self)

    def _apply_responsive_shell(self):
        """Allow the shell to resize; keep Designer object names intact."""
        tw = getattr(self, "tabWidget_EXC", None)
        if tw is None:
            return

        tw.setMinimumSize(0, 0)
        tw.setMaximumSize(16777215, 16777215)
        tw.setSizePolicy(_expanding_both())
        # Prefer eliding long tab titles over forcing horizontal growth (Qt6 API).
        elide_enum = getattr(Qt, "TextElideMode", None)
        elide_right = getattr(elide_enum, "ElideRight", None) if elide_enum is not None else None
        if elide_right is not None and callable(getattr(tw, "setElideMode", None)):
            tw.setElideMode(elide_right)

        self.setMinimumWidth(PANEL_MINIMUM_WIDTH)
        self.setMinimumHeight(420)
        self.setSizePolicy(_expanding_both())

        if self.layout() is not None:
            return

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)

        self._mode_row_host = QWidget(self)
        self._mode_row_host.setObjectName("presentation_mode_row")
        mode_row = QHBoxLayout(self._mode_row_host)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(8)
        outer.addWidget(self._mode_row_host)

        scroll = QScrollArea(self)
        scroll.setObjectName("presentation_scroll_area")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # Prefer vertical scrolling; avoid horizontal clipping of controls.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setSizePolicy(_expanding_both())
        tw.setMinimumWidth(0)
        scroll.setWidget(tw)
        outer.addWidget(scroll, 1)
        self._presentation_scroll = scroll
        # Keep tab content width tied to the viewport so rows reflow instead of clipping.
        scroll.viewport().installEventFilter(self)

    def _build_presentation_mode_selector(self):
        host = getattr(self, "_mode_row_host", None)
        if host is None:
            return
        layout = host.layout()
        if layout is None:
            return

        lbl = QLabel(self.tr("Presentation:"), host)
        lbl.setObjectName("lbl_presentation_mode")
        combo = QComboBox(host)
        combo.setObjectName("combo_presentation_mode")
        combo.setMinimumWidth(140)
        combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        combo.addItem(self.tr("Standalone Window"), UI_MODE_WINDOW)
        combo.addItem(self.tr("Docked Panel"), UI_MODE_DOCK)
        combo.setToolTip(
            self.tr(
                "Choose how Wind Site Select is shown. "
                "Your choice is remembered between QGIS sessions."
            )
        )
        layout.addWidget(lbl)
        layout.addWidget(combo)
        layout.addStretch(1)
        self._mode_combo = combo
        self.combo_presentation_mode = combo
        self.lbl_presentation_mode = lbl
        combo.currentIndexChanged.connect(self._on_mode_combo_changed)

    def _on_mode_combo_changed(self, _index):
        if self._suppress_mode_signal or self._mode_combo is None:
            return
        mode = normalize_ui_mode(self._mode_combo.currentData())
        self.presentationModeChangeRequested.emit(mode)

    def set_presentation_mode_selector(self, mode, emit_signal=False):
        """Sync the selector with the active mode without optional feedback loops."""
        if self._mode_combo is None:
            return
        mode = normalize_ui_mode(mode)
        idx = self._mode_combo.findData(mode)
        if idx < 0:
            idx = self._mode_combo.findData(UI_MODE_WINDOW)
        if idx < 0:
            return
        prev = self._suppress_mode_signal
        self._suppress_mode_signal = not emit_signal
        try:
            self._mode_combo.setCurrentIndex(idx)
        finally:
            self._suppress_mode_signal = prev

    def current_presentation_mode_selector(self):
        if self._mode_combo is None:
            return UI_MODE_DEFAULT
        return normalize_ui_mode(self._mode_combo.currentData())

    def eventFilter(self, obj, event):
        scroll = getattr(self, "_presentation_scroll", None)
        tw = getattr(self, "tabWidget_EXC", None)
        if (
            scroll is not None
            and tw is not None
            and obj is scroll.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            if _qt_object_alive(tw) and _qt_object_alive(scroll.viewport()):
                try:
                    vw = max(int(scroll.viewport().width()), PANEL_MINIMUM_WIDTH - 24)
                    # Cap width so layouts compress; height stays free for vertical scroll.
                    tw.setMinimumWidth(0)
                    tw.setMaximumWidth(vw)
                    tw.updateGeometry()
                except RuntimeError as exc:
                    # Viewport/tab can be mid-teardown during host reparent.
                    _ignore_qt_lifecycle(exc, "WindSuitabilityPanel.eventFilter:resize")
        return super(WindSuitabilityPanel, self).eventFilter(obj, event)

    # ------------------------------------------------------------------
    # Prospect Area — absolute geometry → responsive layouts
    # ------------------------------------------------------------------

    def _relayout_clip_group(self, group, label_in, line_in, btn_file, btn_map,
                             label_out, line_out, btn_save, btn_action):
        """Rebuild a clip group box with stacked, width-flexible rows."""
        if group is None:
            return
        # Detach existing absolute children, then apply a fresh layout.
        widgets = [
            label_in, line_in, btn_file, btn_map,
            label_out, line_out, btn_save, btn_action,
        ]
        for w in widgets:
            if w is not None:
                _clear_fixed_width_constraints(w)
                w.setParent(group)

        if line_in is not None:
            line_in.setSizePolicy(_expanding_h())
        if line_out is not None:
            line_out.setSizePolicy(_expanding_h())
        if label_in is not None:
            label_in.setWordWrap(True)
        if label_out is not None:
            label_out.setWordWrap(True)

        # Remove any previous layout by reparenting into a content widget pattern:
        # QGroupBox can only have one layout; if one exists from Designer (unlikely
        # for absolute tabs), replace carefully.
        old = group.layout()
        if old is not None:
            # Leave widgets; just abandon old layout object by transferring ownership.
            while old.count():
                item = old.takeAt(0)
                del item

        root = QVBoxLayout(group)
        root.setContentsMargins(8, 10, 8, 8)
        root.setSpacing(6)

        if label_in is not None:
            root.addWidget(label_in)
        in_row = _hbox(line_in, btn_file, btn_map, stretch_index=0)
        root.addLayout(in_row)

        if label_out is not None:
            root.addWidget(label_out)
        out_row = _hbox(line_out, btn_save, btn_action, stretch_index=0)
        root.addLayout(out_row)

    def _relayout_prospect_area_tab(self):
        tab = getattr(self, "tab", None)
        if tab is None:
            return
        if getattr(self, "_prospect_relayout_done", False):
            return

        # Collect Designer widgets by object name (already attributes on self).
        w = self

        # Clear absolute geometry constraints on all prospect children.
        # Layout managers replace Designer absolute geometry; no setGeometry needed.
        for child in tab.findChildren(QWidget):
            _clear_fixed_width_constraints(child)

        # Tiny threshold fields → usable width.
        for name in ("txtMinWindSpeed", "txtMaxWindSpeed", "txtMinDepth", "txtMaxDepth"):
            edit = getattr(w, name, None)
            if edit is not None:
                edit.setMinimumWidth(64)
                edit.setMaximumWidth(120)
                edit.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        for name in (
            "lineEdit_wind_input",
            "lineEditWindPath",
            "lineEdit_dem_input",
            "lineEditBathymetryPath",
            "lineEditWindAnalysisPath",
            "lineEditDepthAnalysisPath",
            "lineEditProspectPath",
        ):
            edit = getattr(w, name, None)
            if edit is not None:
                edit.setMinimumWidth(80)
                edit.setSizePolicy(_expanding_h())

        # Rebuild wind / DEM clip groups in place.
        self._relayout_clip_group(
            getattr(w, "group_wind_clip", None),
            getattr(w, "label_wind_in", None),
            getattr(w, "lineEdit_wind_input", None),
            getattr(w, "btn_browse_wind_input", None),
            getattr(w, "btn_wind_input_layer", None),
            getattr(w, "label_wind_out", None),
            getattr(w, "lineEditWindPath", None),
            getattr(w, "btnBrowseWindPath", None),
            getattr(w, "btnDownloadWind", None),
        )
        self._relayout_clip_group(
            getattr(w, "group_dem_clip", None),
            getattr(w, "label_dem_in", None),
            getattr(w, "lineEdit_dem_input", None),
            getattr(w, "btn_browse_dem_input", None),
            getattr(w, "btn_dem_input_layer", None),
            getattr(w, "label_dem_out", None),
            getattr(w, "lineEditBathymetryPath", None),
            getattr(w, "btnBrowseBathymetryPath", None),
            getattr(w, "btnDownloadDepth", None),
        )

        # Parameters / analysis / prospect section.
        params = QGroupBox(self.tr("Input Parameters"), tab)
        params.setObjectName("group_input_parameters")
        params_root = QVBoxLayout(params)
        params_root.setContentsMargins(8, 10, 8, 8)
        params_root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        lbl_params = getattr(w, "labelInputParameter", None)
        if lbl_params is not None:
            lbl_params.setText(self.tr("Analysis thresholds"))
            header.addWidget(lbl_params)
        header.addStretch(1)
        btn_reset = getattr(w, "btnResetAnalysis", None)
        if btn_reset is not None:
            _clear_fixed_width_constraints(btn_reset)
            header.addWidget(btn_reset)
        params_root.addLayout(header)

        # Concise labels (full descriptions remain in tooltips).
        label_map = (
            ("label_3", self.tr("Min wind (m/s)"),
             self.tr("Minimum wind speed threshold in metres per second (m/s).")),
            ("label_2", self.tr("Max wind (m/s)"),
             self.tr("Maximum wind speed threshold in metres per second (m/s).")),
            ("label_4", self.tr("Min elev./depth (m)"),
             self.tr("Minimum elevation or water-depth threshold in metres (m).")),
            ("label_5", self.tr("Max elev./depth (m)"),
             self.tr("Maximum elevation or water-depth threshold in metres (m).")),
        )
        for attr, text, tip in label_map:
            lbl = getattr(w, attr, None)
            if lbl is not None:
                lbl.setText(text)
                lbl.setToolTip(tip)
                lbl.setWordWrap(False)

        wind_box = QGroupBox(self.tr("Wind speed thresholds"), params)
        wind_box.setObjectName("group_wind_thresholds")
        self.group_wind_thresholds = wind_box
        wind_grid = QGridLayout(wind_box)
        wind_grid.setContentsMargins(6, 8, 6, 6)
        wind_grid.setHorizontalSpacing(8)
        wind_grid.setVerticalSpacing(4)
        wind_grid.setColumnStretch(1, 1)
        wind_grid.setColumnStretch(3, 1)
        if getattr(w, "label_3", None) is not None:
            wind_grid.addWidget(w.label_3, 0, 0)
        if getattr(w, "txtMinWindSpeed", None) is not None:
            wind_grid.addWidget(w.txtMinWindSpeed, 0, 1)
        if getattr(w, "label_2", None) is not None:
            wind_grid.addWidget(w.label_2, 0, 2)
        if getattr(w, "txtMaxWindSpeed", None) is not None:
            wind_grid.addWidget(w.txtMaxWindSpeed, 0, 3)
        params_root.addWidget(wind_box)

        depth_box = QGroupBox(self.tr("Elevation / water depth thresholds"), params)
        depth_box.setObjectName("group_depth_thresholds")
        self.group_depth_thresholds = depth_box
        depth_grid = QGridLayout(depth_box)
        depth_grid.setContentsMargins(6, 8, 6, 6)
        depth_grid.setHorizontalSpacing(8)
        depth_grid.setVerticalSpacing(4)
        depth_grid.setColumnStretch(1, 1)
        depth_grid.setColumnStretch(3, 1)
        if getattr(w, "label_4", None) is not None:
            depth_grid.addWidget(w.label_4, 0, 0)
        if getattr(w, "txtMinDepth", None) is not None:
            depth_grid.addWidget(w.txtMinDepth, 0, 1)
        if getattr(w, "label_5", None) is not None:
            depth_grid.addWidget(w.label_5, 0, 2)
        if getattr(w, "txtMaxDepth", None) is not None:
            depth_grid.addWidget(w.txtMaxDepth, 0, 3)
        params_root.addWidget(depth_box)

        # Analysis action blocks: action on its own row, then Save To + path.
        def _action_block(btn_run, btn_save, line_path):
            block = QVBoxLayout()
            block.setContentsMargins(0, 0, 0, 0)
            block.setSpacing(4)
            if btn_run is not None:
                block.addWidget(btn_run)
            block.addLayout(_hbox(btn_save, line_path, stretch_index=1))
            return block

        params_root.addLayout(
            _action_block(
                getattr(w, "btnRunAnalysis", None),
                getattr(w, "btnBrowseWindAnalysis", None),
                getattr(w, "lineEditWindAnalysisPath", None),
            )
        )
        params_root.addLayout(
            _action_block(
                getattr(w, "btnRunDepthAnalysis", None),
                getattr(w, "btnBrowseDepthAnalysis", None),
                getattr(w, "lineEditDepthAnalysisPath", None),
            )
        )

        # Prospect outputs: stack both Find actions, then Save To for prospect raster path.
        # lineEditProspectPath / btnBrowseProspectPath are used by Find Prospect Area-Raster.
        prospect = QGroupBox(self.tr("Prospect Area"), tab)
        prospect.setObjectName("group_prospect_actions")
        prospect_root = QVBoxLayout(prospect)
        prospect_root.setContentsMargins(8, 10, 8, 8)
        prospect_root.setSpacing(6)
        if getattr(w, "btnProspectArea", None) is not None:
            prospect_root.addWidget(w.btnProspectArea)
        if getattr(w, "btnProspectPolygon", None) is not None:
            prospect_root.addWidget(w.btnProspectPolygon)
        prospect_root.addLayout(
            _hbox(
                getattr(w, "btnBrowseProspectPath", None),
                getattr(w, "lineEditProspectPath", None),
                stretch_index=1,
            )
        )

        # Top-level tab layout
        if tab.layout() is not None:
            # Should not happen for absolute tab; if it does, skip to avoid double layout.
            self._prospect_relayout_done = True
            return

        root = QVBoxLayout(tab)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        aoi_row = _hbox(
            getattr(w, "label_aoi_source", None),
            getattr(w, "combo_aoi_source", None),
            stretch_index=1,
        )
        root.addLayout(aoi_row)
        hint = getattr(w, "lbl_aoi_hint", None)
        if hint is not None:
            hint.setWordWrap(True)
            hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            root.addWidget(hint)

        if getattr(self, "lbl_analysis_crs", None) is None:
            self.lbl_analysis_crs = QLabel(self)
            self.lbl_analysis_crs.setObjectName("lbl_analysis_crs")
            self.lbl_analysis_crs.setWordWrap(True)
            self.lbl_analysis_crs.setText("Analysis CRS: not set yet. Draw or load an Area of Interest.")
        if getattr(self, "btn_change_analysis_crs", None) is None:
            self.btn_change_analysis_crs = QPushButton("Change analysis CRS", self)
            self.btn_change_analysis_crs.setObjectName("btn_change_analysis_crs")
            self.btn_change_analysis_crs.setToolTip(
                "Keep the suggested CRS, or choose another projected CRS in metres."
            )
        root.addLayout(
            _hbox(self.lbl_analysis_crs, self.btn_change_analysis_crs, stretch_index=0)
        )

        for g in (getattr(w, "group_wind_clip", None), getattr(w, "group_dem_clip", None)):
            if g is not None:
                g.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                root.addWidget(g)

        root.addWidget(params)
        root.addWidget(prospect)
        root.addStretch(1)

        self._prospect_relayout_done = True

    # ------------------------------------------------------------------
    # Other tabs — relax fixed widths / compact Decision Making
    # ------------------------------------------------------------------

    def _relax_other_tabs(self):
        # Spatial filter action buttons: allow wrapping width
        for name in ("btn_add_excluded_layer", "btn_subtract_excluded_layers"):
            btn = getattr(self, name, None)
            _clear_fixed_width_constraints(btn)

        # Decision Making side buttons had min width 150 in Designer.
        for name in (
            "btn_add_layer_to_table",
            "btn_add_layer_from_file",
            "btn_add_vector_criterion",
            "btn_remove_layer_from_table",
            "btn_normalize_weights",
            "btn_export_criteria",
            "btn_import_criteria",
            "btn_new_mca_analysis",
            "btn_validate_criteria",
            "btn_generate_grid",
            "btn_run_mca",
            "btn_save_results",
            "btnBrowseSlopeDem",
            "btnAddSlopeCriterion",
        ):
            btn = getattr(self, name, None)
            _clear_fixed_width_constraints(btn)

        for name in (
            "lineEditSlopeDemPath",
            "txt_validation_output",
            "tbl_weights",
        ):
            w = getattr(self, name, None)
            if _qt_object_alive(w):
                w.setMinimumWidth(0)
                if isinstance(w, QLineEdit):
                    w.setSizePolicy(_expanding_h())

        # Slope thresholds: make the row wrap-friendly by reducing stretch pressure.
        slope = getattr(self, "groupBox_slope", None)
        if slope is not None:
            slope.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        # Spatial / Decision / MCA margins tighter
        for layout_name in ("verticalLayout_tab4", "verticalLayout_tab6", "verticalLayout_tab9"):
            lay = getattr(self, layout_name, None)
            if lay is not None and callable(getattr(lay, "setContentsMargins", None)):
                lay.setContentsMargins(6, 6, 6, 6)
                lay.setSpacing(8)

        # Decision Making: allow the criteria button column to shrink with the dock.
        btn_col = getattr(self, "verticalLayout_weights_buttons", None)
        if btn_col is not None:
            for i in range(btn_col.count()):
                item = btn_col.itemAt(i)
                widget = item.widget() if item is not None else None
                if isinstance(widget, QPushButton) and _qt_object_alive(widget):
                    _clear_fixed_width_constraints(widget)
                    widget.setMaximumWidth(220)

    def _relayout_decision_making_tab(self):
        """Stack criteria controls under the table and rebuild the Slope group for narrow docks."""
        if getattr(self, "_decision_relayout_done", False):
            return

        tab = getattr(self, "tab_6", None)
        tab_layout = getattr(self, "verticalLayout_tab6", None)
        weights_row = getattr(self, "horizontalLayout_weights", None)
        table = getattr(self, "tbl_weights", None)
        btn_layout = getattr(self, "verticalLayout_weights_buttons", None)
        if tab is not None and tab_layout is not None and weights_row is not None and table is not None and btn_layout is not None:
            # Move button column into a host stacked below the table so Layer names get width.
            btn_host = QWidget(tab)
            btn_host.setObjectName("decision_buttons_host")
            new_btn_layout = QVBoxLayout(btn_host)
            new_btn_layout.setContentsMargins(0, 0, 0, 0)
            new_btn_layout.setSpacing(4)
            while btn_layout.count():
                item = btn_layout.takeAt(0)
                if item.widget() is not None:
                    new_btn_layout.addWidget(item.widget())
                elif item.spacerItem() is not None:
                    new_btn_layout.addItem(item.spacerItem())
                elif item.layout() is not None:
                    new_btn_layout.addLayout(item.layout())
            # removeItem/removeWidget raise RuntimeError only if the layout item is invalid
            # or the wrapper was deleted during a prior partial relayout.
            try:
                weights_row.removeItem(btn_layout)
            except (RuntimeError, TypeError) as exc:
                _ignore_qt_lifecycle(exc, "decision_relayout:removeItem(btn_layout)")
            try:
                weights_row.removeWidget(table)
            except (RuntimeError, TypeError) as exc:
                _ignore_qt_lifecycle(exc, "decision_relayout:removeWidget(table)")

            # Replace the empty horizontal weights row with stacked table + buttons.
            insert_at = 0
            for i in range(tab_layout.count()):
                if tab_layout.itemAt(i) is weights_row:
                    insert_at = i
                    break
            try:
                tab_layout.removeItem(weights_row)
            except (RuntimeError, TypeError) as exc:
                _ignore_qt_lifecycle(exc, "decision_relayout:removeItem(weights_row)")
            tab_layout.insertWidget(insert_at, table, 1)
            tab_layout.insertWidget(insert_at + 1, btn_host, 0)
            if _qt_object_alive(table):
                table.setMinimumWidth(0)
                header = table.horizontalHeader() if callable(getattr(table, "horizontalHeader", None)) else None
                if header is not None and callable(getattr(header, "setStretchLastSection", None)):
                    header.setStretchLastSection(False)
                # Tooltips for truncated layer names are set when rows are filled; enable text elide.
                elide_enum = getattr(Qt, "TextElideMode", None)
                elide_right = getattr(elide_enum, "ElideRight", None) if elide_enum is not None else None
                if elide_right is not None and callable(getattr(table, "setTextElideMode", None)):
                    table.setTextElideMode(elide_right)
                if callable(getattr(table, "setWordWrap", None)):
                    table.setWordWrap(False)

        # Rebuild Slope group into stacked responsive sections.
        slope = getattr(self, "groupBox_slope", None)
        if slope is not None:
            dem_path = getattr(self, "lineEditSlopeDemPath", None)
            btn_browse = getattr(self, "btnBrowseSlopeDem", None)
            lbl_dem = getattr(self, "label_slope_dem", None)
            spin_g = getattr(self, "spinSlopeGood", None)
            spin_m = getattr(self, "spinSlopeModerate", None)
            spin_x = getattr(self, "spinSlopeMax", None)
            lbl_g = getattr(self, "label_slope_good", None)
            lbl_m = getattr(self, "label_slope_moderate", None)
            lbl_x = getattr(self, "label_slope_max", None)
            btn_add = getattr(self, "btnAddSlopeCriterion", None)

            old = slope.layout()
            if old is not None:
                while old.count():
                    item = old.takeAt(0)
                    # Don't delete widgets; only clear layout structure.
                    if item.layout() is not None:
                        sub = item.layout()
                        while sub.count():
                            sub.takeAt(0)

            if old is None:
                root = QVBoxLayout(slope)
            else:
                # Recreate cleanly: orphan the Designer layout onto a temporary widget.
                try:
                    QtWidgets.QWidget().setLayout(old)
                except (RuntimeError, TypeError) as exc:
                    _ignore_qt_lifecycle(exc, "decision_relayout:orphan_slope_layout")
                root = QVBoxLayout(slope)
            root.setContentsMargins(8, 10, 8, 8)
            root.setSpacing(6)

            if lbl_dem is not None:
                lbl_dem.setText(self.tr("DEM (clipped to AOI)"))
                lbl_dem.setWordWrap(True)
                root.addWidget(lbl_dem)
            root.addLayout(_hbox(dem_path, btn_browse, stretch_index=0))

            thr = QGridLayout()
            thr.setHorizontalSpacing(8)
            thr.setVerticalSpacing(4)
            thr.setColumnStretch(1, 1)
            thr.setColumnStretch(3, 1)
            thr.setColumnStretch(5, 1)
            if lbl_g is not None:
                lbl_g.setText(self.tr("Good (°)"))
                thr.addWidget(lbl_g, 0, 0)
            if spin_g is not None:
                thr.addWidget(spin_g, 0, 1)
            if lbl_m is not None:
                lbl_m.setText(self.tr("Moderate (°)"))
                thr.addWidget(lbl_m, 0, 2)
            if spin_m is not None:
                thr.addWidget(spin_m, 0, 3)
            if lbl_x is not None:
                lbl_x.setText(self.tr("Max (°)"))
                thr.addWidget(lbl_x, 0, 4)
            if spin_x is not None:
                thr.addWidget(spin_x, 0, 5)
            root.addLayout(thr)
            if btn_add is not None:
                root.addWidget(btn_add)

        self._decision_relayout_done = True

    def _apply_primary_action_styles(self):
        """Selective primary/secondary button styling (object-name based)."""
        primary = (
            "btnDownloadWind",
            "btnDownloadDepth",
            "btnRunAnalysis",
            "btnRunDepthAnalysis",
            "btnProspectArea",
            "btnProspectPolygon",
            "btn_new_mca_analysis",
            "btnAddSlopeCriterion",
            "btn_subtract_excluded_layers",
            "btn_run_mca",
            "btn_generate_grid",
            "btn_save_results",
        )
        # Muted slate-teal primary accent: softer than saturated teal so it sits with
        # QGIS cool-gray chrome while remaining distinct from secondary controls.
        # Normal #487B77 + white text ≈ 4.8:1 (WCAG 2.2 AA for normal text).
        primary_css = (
            "QPushButton[wssPrimary=\"true\"] {"
            "  background-color: #487B77;"
            "  color: #FFFFFF;"
            "  font-weight: 600;"
            "  border: 1px solid #3D6A66;"
            "  border-radius: 4px;"
            "  padding: 6px 10px;"
            "  min-height: 28px;"
            "}"
            "QPushButton[wssPrimary=\"true\"]:hover {"
            "  background-color: #3F6E6A;"
            "}"
            "QPushButton[wssPrimary=\"true\"]:pressed {"
            "  background-color: #355E5A;"
            "}"
            "QPushButton[wssPrimary=\"true\"]:disabled {"
            "  background-color: #9AA3A2;"
            "  color: #F2F2F2;"
            "  border-color: #8A8A8A;"
            "}"
        )

        # Apply property + stylesheet on the panel so selectors resolve.
        existing = self.styleSheet() or ""
        if "wssPrimary" not in existing:
            self.setStyleSheet(existing + "\n" + primary_css)

        for name in primary:
            btn = getattr(self, name, None)
            if not isinstance(btn, QPushButton) or not _qt_object_alive(btn):
                continue
            btn.setProperty("wssPrimary", True)
            style = btn.style()
            if style is not None:
                try:
                    style.unpolish(btn)
                    style.polish(btn)
                except RuntimeError as exc:
                    _ignore_qt_lifecycle(exc, "primary_style:polish:{}".format(name))
            btn.update()


class WindSuitabilityWindow(QDialog):
    """Standalone window host for the shared panel."""

    hostClosing = pyqtSignal()

    def __init__(self, parent=None):
        super(WindSuitabilityWindow, self).__init__(parent)
        self.setObjectName("WindSuitabilityWindow")
        self.setWindowTitle(self.tr("Wind Site Select"))
        self.setMinimumSize(WINDOW_MINIMUM_WIDTH, 480)
        self.resize(WINDOW_PREFERRED_WIDTH, WINDOW_PREFERRED_HEIGHT)
        self._panel = None
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    def set_panel(self, panel):
        """Attach the shared panel (reparents as needed)."""
        if self._panel is panel and panel is not None and panel.parent() is self:
            return
        if self._panel is not None and self._panel is not panel:
            self._layout.removeWidget(self._panel)
            self._panel.setParent(None)
        self._panel = panel
        if panel is not None:
            self._layout.addWidget(panel)

    def panel(self):
        return self._panel

    def closeEvent(self, event):
        # Keep the host and panel alive; closing only hides the window.
        # Do not call reject()/accept() so QDialog.finished is not emitted.
        try:
            self.hostClosing.emit()
        except RuntimeError as exc:
            # Host may already be mid-delete during unload; persist is best-effort.
            _ignore_qt_lifecycle(exc, "WindSuitabilityWindow.closeEvent:hostClosing")
        self.hide()
        event.ignore()


class WindSuitabilityDock(QgsDockWidget):
    """Dockable panel host for the shared UI content."""

    hostClosing = pyqtSignal()

    def __init__(self, parent=None):
        super(WindSuitabilityDock, self).__init__("Wind Site Select", parent)
        self.setObjectName("WindSuitabilityDock")
        self.setWindowTitle(self.tr("Wind Site Select"))
        # QGIS 4 / Qt6 DockWidgetArea enums are required APIs for this release.
        areas = getattr(Qt, "DockWidgetArea", None)
        if areas is not None and callable(getattr(self, "setAllowedAreas", None)):
            self.setAllowedAreas(
                areas.LeftDockWidgetArea
                | areas.RightDockWidgetArea
                | areas.BottomDockWidgetArea
                | areas.TopDockWidgetArea
            )
        self.setMinimumWidth(DOCK_MINIMUM_WIDTH)
        self._panel = None
        self._container = QWidget(self)
        self._container.setObjectName("WindSuitabilityDockContainer")
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.setWidget(self._container)
        # QgsDockWidget.closed is the supported close notification; connect when present.
        closed_signal = getattr(self, "closed", None)
        if closed_signal is not None and callable(getattr(closed_signal, "connect", None)):
            closed_signal.connect(self._on_dock_closed)

    def set_panel(self, panel):
        if self._panel is panel and panel is not None and panel.parent() is self._container:
            return
        if self._panel is not None and self._panel is not panel:
            self._layout.removeWidget(self._panel)
            self._panel.setParent(None)
        self._panel = panel
        if panel is not None:
            self._layout.addWidget(panel)
            # Prefer a compact dock width on first attach.
            if _qt_object_alive(self):
                try:
                    self.resize(DOCK_PREFERRED_WIDTH, max(int(self.height()), 1))
                except RuntimeError as exc:
                    _ignore_qt_lifecycle(exc, "WindSuitabilityDock.set_panel:resize")

    def panel(self):
        return self._panel

    def _on_dock_closed(self):
        try:
            self.hostClosing.emit()
        except RuntimeError as exc:
            _ignore_qt_lifecycle(exc, "WindSuitabilityDock._on_dock_closed:hostClosing")


# Backward-compatible name used by older imports / docs.
# Historically this was the QDialog+UI hybrid; callers that need the shared
# content should use WindSuitabilityPanel. The controller uses the panel.
WindSuitabilityDialog = WindSuitabilityPanel
