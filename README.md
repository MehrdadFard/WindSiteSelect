# Wind Site Select

**GIS-based Wind Energy Site Selection**

A QGIS plugin for wind energy site suitability assessment, spatial filtering, and multi-criteria decision analysis.

Wind Site Select is intended for professional GIS users working on onshore and offshore wind energy site screening. It is a **GIS-based site screening and suitability tool**. It does **not** perform bankable energy-yield calculations, and it does **not** replace detailed engineering, environmental, grid-connection, or permitting studies.

Users must provide appropriate source datasets wherever required. **No Germany raster dataset (or any other regional sample) is automatically selected as a fallback.**

---

## 1. Product overview

Wind Site Select helps analysts:

- Define an area of interest (AOI)
- Screen wind and depth/bathymetry criteria to derive a prospect area
- Apply spatial filters (exclusion / inclusion constraints)
- Run multi-criteria analysis (MCA) with user-defined criteria and weights
- Produce raster and vector suitability outputs and optional tabular reports

Package identifier (QGIS plugin directory / ZIP root): `wind_site_select`
Public display name: **Wind Site Select**

---

## 2. Main capabilities

| Capability | Description |
|---|---|
| AOI definition | Draw or select AOI geometries for analysis |
| Wind screening | Clip / threshold user-supplied wind rasters |
| Depth / bathymetry | Clip / threshold user-supplied DEM or bathymetry rasters |
| Prospect area | Combine wind and depth screens into a prospect mask / polygon |
| Spatial filtering | Exclude and include layers with buffering; produce final suitable mask and polygons |
| MCA | Weighted multi-criteria scoring over a grid within suitable areas |
| Criteria management | Add/remove criteria, edit weights/roles, export/import JSON, project-scoped persistence |
| Outputs | Suitability rasters, polygons (GeoPackage), optional Excel/CSV reports |
| Results lifecycle | Run-scoped outputs under a project `results/` tree with a `current_run.json` manifest |

---

## 3. Installation

### From a release ZIP (recommended)

1. In QGIS: **Plugins → Manage and Install Plugins → Install from ZIP**
2. Select `Wind_Site_Select_<version>.zip`
3. Enable **Wind Site Select** in the Plugin Manager
4. Open via the Plugins menu or toolbar action **Wind Site Select**

The ZIP contains a single top-level folder `wind_site_select/`.

### From source (developers)

Copy or symlink the plugin package directory into your QGIS profile:

`profiles/<profile>/python/plugins/wind_site_select/`

Do not overwrite an existing production installation with a development copy without a backup.

---

## 4. Data requirements

You must supply project-appropriate datasets, for example:

- Wind speed (or related) raster
- DEM / bathymetry raster (where depth screening is used)
- Vector layers for exclusion / inclusion constraints (protected areas, infrastructure, etc.)
- Optional MCA criterion rasters

Supported inputs follow normal QGIS/GDAL raster and vector formats. The plugin suggests a metric analysis CRS from the AOI: EPSG:3035 inside Europe, otherwise the local UTM zone. After the AOI is set, the suggested CRS is shown and can be confirmed or replaced with another projected CRS in metres. Later clipping, buffers, slope, spatial filtering, and MCA use that confirmed CRS. Mismatched input layers are reprojected to it.

**Important:** empty wind/DEM path fields do **not** load bundled sample Germany rasters. Analysis stops until a valid user path or map layer is provided.

---

## 5. Typical workflow

1. **Create / open a QGIS project** and save it (recommended for MCA criteria persistence).
2. **Define AOI** using the AOI tools in the dialog.
3. **Wind analysis** — select a wind raster, set thresholds, run screening.
4. **Depth analysis** (as needed) — select DEM/bathymetry, set thresholds, run screening.
5. **Prospect area** — combine screens; optionally polygonize.
6. **Spatial filter** — add exclude/include layers, run spatial filtering to obtain the final suitable mask and polygons.
7. **Decision Making** — add raster and/or vector criteria (Add Layer from Map / Add Raster Criterion / Add Vector Criterion), or Load Criteria Setup; set weights and roles. Optionally Save Criteria Setup for reuse.
8. **MCA Evaluation** — generate the analysis grid, then Run MCA Analysis (requires Spatial Filtering outputs).
9. **Review outputs** — rasters, polygons, and optional Excel/CSV report in a user-chosen folder.
10. **Iterate** — re-run spatial or MCA steps as inputs change; the plugin tracks the current run via `results/current_run.json`.

Each wizard tab has a **Help** button. It opens a short guide for the current step. Scroll the guide, then close it.

---

## 6. Multi-criteria analysis (MCA)

MCA scores candidate locations using user-defined criteria and weights. Scoring always runs on rasters aligned to the current analysis master grid. Vector inputs are converted first (Binary or Proximity); they are never scored as raw geometries.

### Required order

1. Complete **Prospect Analysis** and **Spatial Filtering** (authoritative suitable mask / polygons for the current run).
2. On **Decision Making**, add criteria and set weights/roles.
3. On **MCA Evaluation**, **generate the analysis grid**, then **Run MCA Analysis**.

If Spatial Filtering has not been completed, MCA will stop with an actionable error asking you to finish Spatial Filtering before aligning criteria and running the analysis. The plugin does not silently substitute an unrelated old raster.

### Adding criteria

| Action | Meaning |
|---|---|
| **Add Layer from Map** | Add a raster or vector already loaded in the current QGIS project. Vectors open **Select Vector Analysis Method**. |
| **Add Raster Criterion...** | Browse for a raster file and **append** it as a new criterion (does not replace existing rows). |
| **Add Vector Criterion...** | Browse for a vector file (GPKG, SHP, GeoJSON, and other OGR-supported formats) and convert it via Binary or Proximity analysis. |
| **Remove Layer** / **Normalize Weights** | Manage the current table rows. |

### Vector criteria: Binary vs Proximity

When a vector is selected, choose one method in **Select Vector Analysis Method**:

| Method | Behaviour |
|---|---|
| **Binary Analysis** | Rasterize features onto the master grid: burn value **1** where features are present, background **0**, Byte NoData **255**. Point, line, and polygon geometries supported by the historical GDAL rasterize path are accepted; empty / null-geometry layers are rejected. |
| **Proximity Analysis** | Rasterize presence (as above), then compute distance to value **1** with `gdal:proximity` in **georeferenced units** (metres on the confirmed projected analysis CRS — EPSG:3035 in Europe, otherwise the local UTM zone or the CRS you confirmed — not geographic degrees). Unlimited max distance. The distance raster is inverse min–max normalized to suitability in **[0, 1]** (`1` = nearest, `0` = farthest within the observed range), matching the original Suitability Analysis workflow. |

Derived rasters are aligned to the current master reference grid (cell size, dimensions, CRS, geotransform). Beneficial / Penalizing roles apply after this conversion during MCA normalization: for Proximity suitability, **Beneficial** rewards proximity; choosing **Penalizing** inverts that ranking. Binary presence as **Penalizing** lowers scores where features exist (exclusion-like). Existing plain-raster scoring mathematics are unchanged.

CRS requirement: distance/proximity analysis expects a **metric projected** master grid. Do not interpret proximity outputs as degrees.

### Saving and loading a criteria setup

| Action | Meaning |
|---|---|
| **Save Criteria Setup...** | Write the current criteria names, weights, roles, and Include flags to a JSON file. |
| **Load Criteria Setup...** | Replace the table with a previously saved JSON configuration (validated first). Invalid JSON leaves the current configuration unchanged. |
| **New MCA Analysis** | Clears the current criteria configuration after confirmation. Cancel leaves settings unchanged. |

These are **not** duplicates of Add Raster Criterion: file-add appends one raster; load restores a full saved setup.

Additional notes:

- Criteria can be marked beneficial or penalizing and included/excluded from a run.
- Weights are user-controlled; an explicit normalize action is available (weights are **not** silently rewritten on restore).
- For **saved projects**, criteria/weights are also persisted in QSettings under a project-scoped key (legacy internal namespace retained for compatibility).
- Computed score matrices are **not** restored from settings; re-run MCA to recompute scores.
- MCA operates on the authoritative spatial suitability outputs for the current run (session → manifest → logged legacy alias fallback). Mixing a new-run raster with stale flat alias polygons is rejected.

Optional Excel export (`mca_report.xlsx`) uses **openpyxl** when available; CSV fallback may be used when enabled if Excel writing fails.

---

## 7. Outputs

Typical outputs (names may vary by run layout):

| Output | Role |
|---|---|
| Prospect / spatial filter rasters | Byte masks of screened or final suitable areas |
| `spatial_final_polygons.gpkg` | Vector polygons of suitable areas |
| MCA suitability map (GeoPackage) | Scored suitable areas shown after Run MCA and saved by Save MCA Results |
| `mca_report.xlsx` / CSV | Short MCA report: suitable area, score, category, and criterion values |
| `results/current_run.json` | Manifest of the authoritative current run |

Canonical durable outputs live under the project’s `results/runs/<run_id>/` tree. Flat `results/` alias files may exist for compatibility but are not authoritative when a valid manifest/session path exists.

---

## 8. Dependencies

| Dependency | Role | Provided by |
|---|---|---|
| Python 3 (QGIS-bundled) | Runtime | QGIS |
| PyQGIS / PyQt | UI and GIS API | QGIS |
| GDAL/OGR | Raster/vector I/O | QGIS |
| NumPy | Array processing where used | Typically bundled with QGIS |
| QGIS Processing | Geoprocessing algorithms | QGIS |
| **openpyxl** (optional) | Writes `mca_report.xlsx` when the user clicks Save MCA Results | Not bundled with this plugin; not guaranteed in every QGIS install |

**openpyxl** is optional and used only for Excel MCA reporting. If it is not installed in the QGIS Python environment, Excel export fails gracefully and does not prevent plugin load or MCA computation. When CSV export is enabled, a CSV report may still be written. To enable Excel reports, install openpyxl into the same Python environment that QGIS uses (for example via the OSGeo4W / QGIS Python shell: `python -m pip install openpyxl`).

No separate pip install is required for core functionality on a standard QGIS desktop install.

---

## 9. Supported and tested QGIS versions

| Environment | Status |
|---|---|
| Windows + QGIS **4.0.3** | **Verified** (Stable 0.3.6) |
| QGIS 3.44 LTR / other QGIS 3.x | **Not supported** by this Stable release |
| Linux | **Not verified** |
| macOS | **Not verified** |

`metadata.txt` declares `qgisMinimumVersion=4.0` and `qgisMaximumVersion=4.99`. QGIS 3.44 LTR users should not treat 0.3.6 as compatible until a separately verified build exists. Impact: LTR 3.x deployments cannot install this Stable build under the declared minimum without overriding metadata.

---

## 10. Current limitations

- Stable **0.3.6** is verified on **Windows QGIS 4.0.3** only.
- Optional Excel reporting depends on **openpyxl** (not bundled; install into the QGIS Python environment if Excel export is required).
- Interactive workflows assume a desktop QGIS session (not QGIS Server).
- Large rasters and complex MCA grids can be memory- and disk-intensive.
- After changing the AOI, Spatial Filtering must be re-run before Proximity or MCA can use the master grid for the new AOI.
- Legacy internal identifiers (module/class names, QSettings namespace, Qt resource prefix) remain for compatibility and are not the public product name.

---

## 11. Troubleshooting

| Issue | What to check |
|---|---|
| Plugin does not appear | Confirm ZIP top-level folder is `wind_site_select/` and Plugin Manager refresh |
| Import / load error | Check the Python error log; ensure QGIS provides GDAL and Processing |
| Empty wind/DEM path | Provide a valid file or map layer — no automatic sample raster is used |
| MCA criteria not restored | Save the QGIS project first; unsaved projects cannot use project-scoped persistence |
| Stale spatial polygons | Prefer re-running spatial filter; check `results/current_run.json` |
| Excel report missing | Install openpyxl into the QGIS Python environment, or use CSV export |
| Destination GPKG locked | Close layers using the file and retry; previous output is left unchanged |

---

## 12. Issues and support

For bugs and public feature requests, please open a GitHub Issue:

https://github.com/MehrdadFard/WindSiteSelect/issues

When reporting a bug, include:

- QGIS version and OS
- Plugin version from Plugin Manager / `metadata.txt`
- Steps to reproduce
- Relevant Log Messages panel entries (category may still show the legacy tag `WindSuitability`)

Do not send confidential project data unless you intend to share it.

---

## 13. Contact

**Contact:** greensite.ai@gmail.com

You can use this email for:

- General inquiries
- Collaboration proposals
- Custom GIS development requests
- Professional services

For bugs and public feature requests, prefer [GitHub Issues](https://github.com/MehrdadFard/WindSiteSelect/issues) so that discussions remain visible to other users.

Repository: https://github.com/MehrdadFard/WindSiteSelect

---

## 14. Release history

### 0.3.6 – CRS, MCA reliability, hatch, and wizard Help (2027-01)

- Stable patch (`experimental=False`) for QGIS Plugin Repository upload, replacing 0.3.5.
- Analysis CRS is suggested from the AOI centroid: EPSG:3035 inside Europe, otherwise the local UTM zone. The suggestion is shown and can be confirmed or changed. The map canvas CRS is not used as the analysis CRS.
- Large AOI grid generation is faster. The ready grid is stored for MCA and is not drawn cell by cell on the map.
- Final Suitable Areas are shown with a visible dark cross-hatch, not only an outline.
- Slope thresholds stay in order. Defaults remain Good **1.0°**, Moderate **3.0°**, Max **5.0°**. Out-of-order values are reset when Decision Making opens.
- Spatial Filtering copies the current-run `spatial_filtered.tif` to the results alias and keeps the run file, so the first **Run MCA Analysis** can find the completed Spatial Filtering result.
- Regenerating the MCA grid after a previous final AOI was saved no longer fails with AOI validation / save errors.
- **Save MCA Results** writes the suitability map already shown after Run MCA, plus a short Excel report. Optional CSV copies remain available.
- Each wizard tab has one **Help** button that opens a short, scrollable guide for that step.
- No intentional change to core GIS scoring algorithms. Verified on Windows with QGIS **4.0.3** only.

### 0.3.5 – Dual UI, responsive layout, and workflow reliability (2026-11)

- Stable usability release (`experimental=False`) for QGIS Plugin Repository upload.
- Dual presentation modes: **Standalone Window** and **Docked Panel**, sharing one `WindSuitabilityPanel` with a remembered QSettings preference.
- Responsive compact layouts for narrow docks (~480–540 px) without horizontal clipping of primary workflow controls.
- AOI rectangle drawing with live preview and improved CRS handling during digitizing.
- Spatial Filter Layers initial empty state uses the same compact three-row layer-entry cards as dynamically added rows (placeholder is not processed as a filter layer).
- Softened primary-action button styling (muted slate-teal) for better visual harmony with QGIS chrome; secondary actions remain neutral.
- More reliable Wind Analysis and DEM Analysis raster publication (unique/immutable output paths; previous successful rasters preserved when a new run fails or is superseded).
- Decision Making layout refinements and slope-threshold defaults: Good **1.0°**, Moderate **3.0°**, Max **5.0°**.
- Security remediation for QGIS Plugin Repository Bandit **B110** (`try`/`except`/`pass`): capability checks, narrow Qt/SIP `RuntimeError` handling, and logged best-effort helpers instead of silent pass.
- No intentional change to core GIS analysis algorithms. Does not perform bankable energy-yield, AEP, or wake modelling. Verified on Windows with QGIS **4.0.3** only.

### 0.3.4 – Qt6 / Code Quality / startup UX patch (2026-11)

- Stable patch (`experimental=False`) for QGIS Plugin Repository Code Quality and Qt6 compatibility checks.
- Scoped Qt6 / PyQGIS 4 enums and `dialog.exec()` modernization via the official migration tooling, reviewed against QGIS 4.0.3 APIs.
- Flake8 cleanup: bare `except` removed; duplicate Decision Making methods and unused reimports consolidated.
- Opening Wind Site Select no longer auto-adds a previous **MCA Suitability Map** from `current_run.json` into a new/untitled project. Result files remain on disk; layers already saved in an opened QGIS project are left alone. To view an old map, re-run MCA or add the GeoPackage manually.
- No intentional change to GIS analysis algorithms. Verified on Windows with QGIS **4.0.3** only.

### 0.3.3 – Stable security patch (2026-11)

- Stable patch (`experimental=False`) addressing the QGIS Plugin Repository Bandit security scan.
- Safe SQLite/GeoPackage identifier quoting with `sqlite_master` existence checks before dynamic `COUNT(*)` queries.
- Silent `try/except/pass` and `try/except/continue` handlers replaced with logged best-effort helpers so cleanup/fallback failures remain visible without aborting GIS workflows.
- Verified on Windows with QGIS **4.0.3** only. QGIS 3.x (including 3.44 LTR), Linux, and macOS are not claimed as supported.

### 0.3.2 – Stable (2026-11)

- Stable release (`experimental=False`).
- Decision Making vector criteria restored: **Add Vector Criterion** with **Binary** and **Proximity Analysis**.
- Proximity requires a live AOI and the current Spatial Filtering `spatial_filtered` master grid; outputs match that grid, are masked to the AOI, and are validated before being added to the map.
- AOI changes invalidate prior Spatial Filtering session masters so a geographically unrelated flat `results/spatial_filtered.tif` alias cannot be reused across AOIs.
- Large-vector Proximity keeps spatial candidate filtering (does not fall back to first-100 feature sampling).
- Criteria JSON schema v2 with v1 compatibility.
- Verified on Windows with QGIS **4.0.3** only. QGIS 3.x (including 3.44 LTR), Linux, and macOS are not claimed as supported.

### 0.3.1 – First Stable (2026-11)

- First Stable release (`experimental=False`).
- MCA criteria restore and row-mapping corrections so Decision Making table rows stay aligned after add/remove/load.
- Improved Decision Making workflow: Add Raster Criterion vs Save/Load Criteria Setup, New MCA Analysis confirmation, clearer labels/tooltips.
- Spatial Filtering current-run master reference for MCA; durable `results/` root restore after session/dialog reset so MCA finds `spatial_filtered.tif` from the current spatial run.
- Verified on Windows with QGIS **4.0.3** only. QGIS 3.x (including 3.44 LTR), Linux, and macOS are not claimed as supported.

### 0.3.0 – Public release candidate

- First public packaging as Wind Site Select under package id `wind_site_select`.
- Spatial results lifecycle with authoritative run manifests, MCA criteria persistence, GPKG WAL-safe publication, GPL-2.0-or-later licensing.

---

## 15. License

**License:** [GPL-2.0-or-later](LICENSE) (GNU General Public License version 2 or any later version).

The full license text is in the repository file [`LICENSE`](LICENSE). Wind Site Select is free software: you may redistribute and/or modify it under the terms of the GPL. There is no warranty. See the license text for permissions, conditions, and the disclaimer of warranty.

This open-source license is compatible with the QGIS Official Plugin Repository requirement for GPLv2 or later.
