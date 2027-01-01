# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""
Per-tab Help for the Wind Site Select wizard.

Each wizard page has one visible Help button. Help opens a short, scrollable
guide for the current step and can be closed after reading.
"""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

TOPIC_PROSPECT = "prospect"
TOPIC_SPATIAL = "spatial"
TOPIC_DECISION = "decision"
TOPIC_MCA = "mca"

TAB_TOPICS = (
    (0, TOPIC_PROSPECT, "Prospect Area"),
    (1, TOPIC_SPATIAL, "Spatial Filter Layers"),
    (2, TOPIC_DECISION, "Decision Making"),
    (3, TOPIC_MCA, "MCA Evaluation"),
)

HELP_BUTTON_CSS = """
QPushButton[wssHelp="true"] {
  background-color: #C47B17;
  color: #FFFFFF;
  font-weight: 700;
  border: 1px solid #9A6112;
  border-radius: 4px;
  padding: 5px 12px;
  min-height: 28px;
}
QPushButton[wssHelp="true"]:hover {
  background-color: #B06E12;
}
QPushButton[wssHelp="true"]:pressed {
  background-color: #8F590E;
}
"""

_HELP_HTML = {
    TOPIC_PROSPECT: """
<h2>Prospect Area</h2>
<p><b>Step 1 of 4.</b> This page defines where you want to look, then keeps only
the places that meet your wind and elevation or water-depth limits.</p>
<h3>What to do</h3>
<ol>
<li>Choose how to define the Area of Interest: draw a rectangle, draw a polygon, or load a file.</li>
<li>Check the Analysis CRS. The plugin suggests a projected CRS in metres. Keep it, or change it if your project needs another metric CRS.</li>
<li>Select a wind-speed raster and clip it to the AOI.</li>
<li>Select a DEM or bathymetry raster and clip it to the AOI.</li>
<li>Enter the thresholds, then run <b>Wind Analysis</b> and <b>DEM Analysis</b>.</li>
<li>Find the prospect area as a raster and, if you want, as polygons.</li>
</ol>
<h3>Why these values</h3>
<ul>
<li>Wind speed is in metres per second (m/s). Cells below Min or above Max are not kept.</li>
<li>Elevation or water depth is in metres (m). Use the range that matches an onshore or offshore study.</li>
<li>The plugin does not load sample rasters for you. Provide your own wind and DEM or bathymetry data.</li>
</ul>
<h3>What happens next</h3>
<p>Go to <b>Spatial Filter Layers</b> to remove protected areas, settlements, and other constraints.</p>
<p>A rectangle drawn in the analysis CRS can look slightly curved on the QGIS map. That is a display effect when the map uses a different CRS. The analysis geometry is unchanged.</p>
""",
    TOPIC_SPATIAL: """
<h2>Spatial Filter Layers</h2>
<p><b>Step 2 of 4.</b> This page starts from the prospect area and applies planning constraints.</p>
<h3>What to do</h3>
<ol>
<li>Click <b>ADD Excluded / Included Layer</b> and choose a vector layer.</li>
<li>Set the role:
<ul>
<li><b>Exclude</b> removes the layer, and its buffer, from the prospect area.</li>
<li><b>Include</b> keeps only the parts that fall inside the layer.</li>
</ul>
</li>
<li>Set <b>Buffer</b> in metres. Use 0 if no extra distance is needed. A buffer is useful for setbacks around protected areas, roads, or settlements.</li>
<li>Repeat for each constraint.</li>
<li>Click <b>Subtract All Layers</b>.</li>
</ol>
<h3>What you get</h3>
<p>A final suitable-area mask and hatched polygons. Later MCA scores only these remaining areas.</p>
<h3>What happens next</h3>
<p>Go to <b>Decision Making</b> to add the criteria that will be scored.</p>
""",
    TOPIC_DECISION: """
<h2>Decision Making</h2>
<p><b>Step 3 of 4.</b> This page prepares the criteria that MCA will score. It does not run the final ranking yet.</p>
<h3>What to do</h3>
<ol>
<li>Add raster criteria from the map or from a file.</li>
<li>Add vector criteria if needed. <b>Binary</b> marks presence. <b>Proximity</b> measures distance in metres on the analysis CRS.</li>
<li>Set <b>Weight (%)</b>, <b>Role</b>, and <b>Include</b> for each row.</li>
<li>Weights of included criteria should add up to 100. Use <b>Normalize Weights</b> if they do not.</li>
<li>Optional slope: choose the clipped DEM, check the degree thresholds, then add slope to the criteria.</li>
</ol>
<h3>What the numbers mean</h3>
<ul>
<li>Weight is the importance of that criterion in the final score.</li>
<li><b>Beneficial</b> means a higher criterion value is better. <b>Penalizing</b> means a higher value is worse.</li>
<li>Slope thresholds are in degrees. The defaults are Good 1°, Moderate 3°, and Max 5°. The DEM itself is in metres. The plugin calculates slope from that DEM.</li>
</ul>
<h3>What happens behind the scenes</h3>
<p>Rasters are aligned to the analysis grid. Vectors are converted to rasters first. Slope is derived from the DEM, then turned into a suitability layer. The weighted score is calculated later on <b>MCA Evaluation</b>.</p>
""",
    TOPIC_MCA: """
<h2>MCA Evaluation</h2>
<p><b>Step 4 of 4.</b> This page scores the suitable areas.</p>
<h3>What to do</h3>
<ol>
<li>Finish <b>Prospect Area</b> and <b>Spatial Filter Layers</b> first.</li>
<li>Set <b>Grid cell size</b> in metres. The default is 100 m. Smaller cells give more detail and take longer.</li>
<li>Click <b>Generate Grid</b>. The grid is stored for calculation and is not drawn cell by cell on the map.</li>
<li>Keep <b>Mean value</b> unless you have a reason to use <b>Cell centroid</b>.</li>
<li>Click <b>Run MCA Analysis</b>.</li>
<li>Review the suitability map, then <b>Save MCA Results</b>.</li>
</ol>
<h3>Why Spatial Filtering is required</h3>
<p>MCA uses the current suitable-area result as its mask. If that result is missing, Run MCA Analysis stops and asks you to complete Spatial Filtering.</p>
<h3>What the result means</h3>
<p>The suitability map shows scored suitable areas. Higher scores are better under the criteria and weights you set. This is a GIS screening result, not a bankable energy-yield study.</p>
""",
}


def topic_for_tab_index(index):
    """Return the help topic id for a wizard tab index."""
    try:
        idx = int(index)
    except (TypeError, ValueError):
        idx = 0
    for tab_index, topic_id, _title in TAB_TOPICS:
        if tab_index == idx:
            return topic_id
    return TOPIC_PROSPECT


def topic_title(topic_id):
    for _tab_index, tid, title in TAB_TOPICS:
        if tid == topic_id:
            return title
    return "Prospect Area"


def help_html(topic_id):
    return _HELP_HTML.get(topic_id) or _HELP_HTML[TOPIC_PROSPECT]


def help_plain_text(topic_id):
    """Plain text used by tests and by the Help window."""
    html = help_html(topic_id)
    text = html.replace("<br>", "\n").replace("<br/>", "\n")
    for tag in (
        "<h2>", "</h2>", "<h3>", "</h3>", "<p>", "</p>",
        "<ol>", "</ol>", "<ul>", "</ul>", "<li>", "</li>",
        "<b>", "</b>",
    ):
        text = text.replace(tag, "")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def style_help_button(button):
    if button is None:
        return
    button.setProperty("wssHelp", True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip("Show a short guide for this step.")
    style = button.style()
    if style is not None:
        style.unpolish(button)
        style.polish(button)
    button.update()


def apply_help_styles(panel):
    existing = panel.styleSheet() or ""
    if "wssHelp" not in existing:
        panel.setStyleSheet(existing + "\n" + HELP_BUTTON_CSS)


def make_help_button(parent, object_name, text="Help"):
    button = QPushButton(text, parent)
    button.setObjectName(object_name)
    button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    style_help_button(button)
    return button


def build_help_dialog(parent, topic_id):
    """Create the scrollable Help window. Caller shows or execs it."""
    title = topic_title(topic_id)
    dialog = QDialog(parent)
    dialog.setObjectName("wizard_help_dialog")
    dialog.setWindowTitle("Help — {}".format(title))
    dialog.setModal(True)
    dialog.resize(560, 520)
    dialog.setMinimumSize(420, 360)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(8)

    browser = QTextBrowser(dialog)
    browser.setObjectName("wizard_help_browser")
    browser.setOpenExternalLinks(False)
    browser.setReadOnly(True)
    browser.setHtml(help_html(topic_id))
    layout.addWidget(browser, 1)

    close_row = QHBoxLayout()
    close_row.addStretch(1)
    close_button = QPushButton("Close", dialog)
    close_button.setObjectName("btn_wizard_help_close")
    close_button.setDefault(True)
    close_button.clicked.connect(dialog.accept)
    close_row.addWidget(close_button)
    layout.addLayout(close_row)

    dialog.help_browser = browser
    dialog.help_close_button = close_button
    dialog.help_topic_id = topic_id
    return dialog


def show_help_dialog(parent, topic_id):
    dialog = build_help_dialog(parent, topic_id)
    dialog.exec()
    return dialog


def _help_bar(parent, object_name, button_name, cue):
    bar = QWidget(parent)
    bar.setObjectName(object_name)
    row = QHBoxLayout(bar)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(cue, bar)
    label.setObjectName(object_name + "_label")
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    button = make_help_button(bar, button_name, "Help")
    row.addWidget(label, 1)
    row.addWidget(button, 0)
    bar.help_button = button
    return bar


def install_wizard_help(panel):
    """Add one Help button on every wizard tab."""
    if panel is None or getattr(panel, "_wizard_help_installed", False):
        return

    apply_help_styles(panel)

    tab_specs = (
        ("tab", "wizard_help_bar_prospect", "btn_help_prospect", TOPIC_PROSPECT,
         "Step 1: define the AOI, clip wind and DEM, then find the prospect area."),
        ("tab_4", "wizard_help_bar_spatial", "btn_help_spatial", TOPIC_SPATIAL,
         "Step 2: exclude or include constraint layers, then subtract them."),
        ("tab_6", "wizard_help_bar_decision", "btn_help_decision", TOPIC_DECISION,
         "Step 3: add criteria, weights, and optional slope. Scoring happens later."),
        ("tab_9", "wizard_help_bar_mca", "btn_help_mca", TOPIC_MCA,
         "Step 4: generate the grid, run MCA, then save the suitability map."),
    )

    for tab_name, bar_name, button_name, topic_id, cue in tab_specs:
        tab = getattr(panel, tab_name, None)
        if tab is None:
            continue
        layout = tab.layout()
        if layout is None:
            continue
        bar = _help_bar(tab, bar_name, button_name, cue)
        layout.insertWidget(0, bar)
        setattr(panel, button_name, bar.help_button)
        setattr(panel, bar_name, bar)
        bar.help_button.clicked.connect(
            lambda _checked=False, tid=topic_id: show_help_dialog(panel, tid)
        )

    panel._wizard_help_installed = True
