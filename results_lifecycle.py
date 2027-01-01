# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""
Phase 1.4.3 – durable results root, current-run manifest, and safe publication helpers.

Pure-Python helpers (no QGIS imports) so unit tests can run without a QGIS app.
Plugin code in wind_suitability.py wraps these with GDAL/QGIS validation.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

# Bounded retries for transient Windows sharing / access-denied locks during os.replace.
PUBLISH_RETRY_ATTEMPTS = 4
PUBLISH_RETRY_DELAY_SEC = 0.25


def best_effort_ignore(exc, context=""):
    """
    Record a non-fatal exception during best-effort cleanup / optional fallback.

    Replaces silent ``except: pass`` so failures remain visible in debug logs without
    aborting the surrounding GIS workflow. Never raises.
    """
    try:
        import logging
        logging.getLogger("wind_site_select").debug(
            "best-effort ignored (%s): %s: %s",
            context or "unspecified",
            type(exc).__name__,
            exc,
        )
    except Exception:
        return

CURRENT_RUN_MANIFEST_NAME = "current_run.json"
MANIFEST_SCHEMA_VERSION = 1
# v1 = raster-only criteria export; v2 adds optional vector-derived criterion metadata.
# Exports use v2; validate_criteria_payload accepts v1 and v2.
CRITERIA_SCHEMA_VERSION = 2
CRITERIA_SCHEMA_VERSION_MIN = 1
RUNS_SUBDIR = "runs"
SPATIAL_SUBDIR = "spatial"
MCA_SUBDIR = "mca"
TEMP_SUBDIR = "temp"
STAGING_SUBDIR = "staging"

SPATIAL_FILTERED_TIF = "spatial_filtered.tif"
SPATIAL_POLYGONS_GPKG = "spatial_final_polygons.gpkg"
MERGED_EXCLUDE_MASK_TIF = "merged_exclude_mask.tif"
INCLUDE_MASK_TIF = "include_mask.tif"
MCA_GRID_SCORES_FILENAME = "mca_grid_with_scores.gpkg"
MCA_SUITABILITY_MAP_FILENAME = "mca_suitability_map.gpkg"
FINAL_AOI_VALIDATED_FILENAME = "final_aoi_validated.gpkg"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_run_id(prefix: str = "run") -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return "{}_{}_{}".format(prefix, stamp, uuid.uuid4().hex[:8])


def normalize_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    return os.path.normpath(os.path.abspath(str(path).replace("/", os.sep)))


def quote_sqlite_identifier(name: str) -> str:
    """
    Quote a SQLite/GeoPackage identifier safely for use in SQL.

    SQLite cannot bind table/column names as parameters. Callers must validate
    that ``name`` refers to an existing object (see ``sqlite_table_exists``)
    before interpolating the returned value into SQL.
    """
    if name is None:
        raise ValueError("SQLite identifier is None")
    if not isinstance(name, str):
        raise TypeError("SQLite identifier must be a string, got {}".format(type(name).__name__))
    if name == "":
        raise ValueError("SQLite identifier is empty")
    if "\x00" in name:
        raise ValueError("SQLite identifier contains NUL")
    # Reject ASCII control characters (other than TAB which is also invalid here).
    if any(ord(ch) < 32 for ch in name):
        raise ValueError("SQLite identifier contains control characters")
    return '"' + name.replace('"', '""') + '"'


def sqlite_table_exists(conn, name: str) -> bool:
    """True when ``name`` is a table or view in sqlite_master (parameterized lookup)."""
    if not isinstance(name, str) or not name or "\x00" in name:
        return False
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (name,),
    ).fetchone()
    return bool(row)


def count_rows_in_sqlite_table(conn, table_name: str) -> int:
    """
    COUNT(*) for a verified SQLite table/view name.

    Flow:
    1. Reject empty / NUL / control characters via quote_sqlite_identifier.
    2. Confirm the identifier exists in sqlite_master with a bound parameter.
    3. Only then interpolate the quoted identifier (identifiers cannot be bound).
    """
    quoted = quote_sqlite_identifier(table_name)
    if not sqlite_table_exists(conn, table_name):
        raise ValueError("SQLite table/view does not exist: {!r}".format(table_name))
    # Bandit B608: table identifiers cannot use bound parameters. Existence was
    # verified above with a parameterized sqlite_master query; ``quoted`` is
    # double-quote escaped and contains no raw user SQL.
    sql = "SELECT COUNT(*) FROM " + quoted  # nosec B608
    row = conn.execute(sql).fetchone()
    return int(row[0]) if row else 0


def path_is_under_root(root: str, path: Optional[str]) -> bool:
    """True when normalized path is the root or a descendant (case-aware on Windows)."""
    root_n = normalize_path(root)
    path_n = normalize_path(path)
    if not root_n or not path_n:
        return False
    root_case = os.path.normcase(root_n)
    path_case = os.path.normcase(path_n)
    if path_case == root_case:
        return True
    prefix = root_case if root_case.endswith(os.sep) else root_case + os.sep
    return path_case.startswith(prefix)


def path_rel_to_root(root: str, path: Optional[str]) -> Optional[str]:
    """
    Store path relative to results root when contained; otherwise None.
    Does not embed absolute external paths into manifests.
    """
    if not path:
        return None
    root_n = normalize_path(root)
    path_n = normalize_path(path)
    if not root_n or not path_n:
        return None
    if not path_is_under_root(root_n, path_n):
        return None
    try:
        rel = os.path.relpath(path_n, root_n)
        if rel.startswith("..") or os.path.isabs(rel):
            return None
        return rel.replace("\\", "/")
    except Exception:
        return None


def path_abs_from_root(
    root: str,
    path: Optional[str],
    *,
    confine: bool = True,
) -> Optional[str]:
    """
    Resolve a manifest-owned path under results root.

    When confine=True (default for manifest paths):
    - Reject absolute paths outside the results root.
    - Reject relative paths that escape via '..' or similar.
    When confine=False, absolute paths are returned normalized (for rare non-manifest uses).
    """
    if not path:
        return None
    root_n = normalize_path(root)
    if not root_n:
        return None

    raw = str(path).replace("/", os.sep)
    if os.path.isabs(path) or (len(raw) >= 2 and raw[1] == ":"):
        abs_p = normalize_path(path)
        if confine and not path_is_under_root(root_n, abs_p):
            return None
        return abs_p

    # Reject explicit traversal segments before join
    parts = [p for p in raw.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        if confine:
            return None

    joined = normalize_path(os.path.join(root_n, raw))
    if confine and not path_is_under_root(root_n, joined):
        return None
    return joined


def empty_manifest(run_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "run_id": run_id or "",
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "spatial_filter": None,
        "mca": None,
    }


def validate_manifest_structure(data: Any) -> Tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "Manifest root must be an object"
    version = data.get("schema_version")
    if version != MANIFEST_SCHEMA_VERSION:
        return False, "Unsupported manifest schema_version: {!r}".format(version)
    if "run_id" not in data:
        return False, "Manifest missing run_id"
    sf = data.get("spatial_filter")
    if sf is not None and not isinstance(sf, dict):
        return False, "spatial_filter must be an object or null"
    mca = data.get("mca")
    if mca is not None and not isinstance(mca, dict):
        return False, "mca must be an object or null"
    return True, ""


def load_manifest(path: str) -> Tuple[Optional[Dict[str, Any]], str]:
    path_n = normalize_path(path)
    if not path_n or not os.path.isfile(path_n):
        return None, "Manifest file missing"
    try:
        with open(path_n, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        return None, "Cannot read manifest JSON: {}".format(exc)
    ok, err = validate_manifest_structure(data)
    if not ok:
        return None, err
    return data, ""


def write_json_atomic(path: str, data: Any) -> Tuple[bool, str]:
    """Write JSON via sibling temp file + os.replace. Does not delete destination first."""
    path_n = normalize_path(path)
    if not path_n:
        return False, "Destination path is empty"
    dest_dir = os.path.dirname(path_n)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError as exc:
        return False, "Cannot create directory {}: {}".format(dest_dir, exc)

    fd, tmp_path = tempfile.mkstemp(
        prefix=".ws_manifest_",
        suffix=".json.tmp",
        dir=dest_dir,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        # Validate staging JSON before replace
        with open(tmp_path, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        ok, err = validate_manifest_structure(loaded) if isinstance(data, dict) and "schema_version" in data else (True, "")
        if not ok:
            try:
                os.remove(tmp_path)
            except OSError as _be_exc:
                best_effort_ignore(_be_exc, "results_lifecycle.py:L274")
            return False, err
        os.replace(tmp_path, path_n)
        return True, ""
    except Exception as exc:
        try:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        except OSError as _be_exc:
            best_effort_ignore(_be_exc, "results_lifecycle.py:L283")
        return False, "Atomic JSON write failed: {}".format(exc)


def save_manifest_atomic(path: str, data: Dict[str, Any]) -> Tuple[bool, str]:
    ok, err = validate_manifest_structure(data)
    if not ok:
        return False, err
    payload = dict(data)
    payload["updated_at"] = utc_now_iso()
    return write_json_atomic(path, payload)


def ensure_results_layout(results_root: str) -> Dict[str, str]:
    """
    Ensure durable layout under the plugin results directory:
      results/
        current_run.json
        runs/
        staging/
        (legacy flat files may still exist)
    Parent output_dir/temp remains the intermediate temp root.
    """
    root = normalize_path(results_root)
    if not root:
        raise ValueError("results_root is empty")
    runs = os.path.join(root, RUNS_SUBDIR)
    staging = os.path.join(root, STAGING_SUBDIR)
    os.makedirs(runs, exist_ok=True)
    os.makedirs(staging, exist_ok=True)
    return {
        "results_root": root,
        "runs_dir": normalize_path(runs),
        "staging_dir": normalize_path(staging),
        "manifest_path": normalize_path(os.path.join(root, CURRENT_RUN_MANIFEST_NAME)),
    }


def create_run_directories(results_root: str, run_id: Optional[str] = None) -> Dict[str, str]:
    layout = ensure_results_layout(results_root)
    rid = run_id or new_run_id()
    run_root = os.path.join(layout["runs_dir"], rid)
    spatial = os.path.join(run_root, SPATIAL_SUBDIR)
    mca = os.path.join(run_root, MCA_SUBDIR)
    os.makedirs(spatial, exist_ok=True)
    os.makedirs(mca, exist_ok=True)
    return {
        "run_id": rid,
        "run_root": normalize_path(run_root),
        "spatial_dir": normalize_path(spatial),
        "mca_dir": normalize_path(mca),
        "manifest_path": layout["manifest_path"],
        "results_root": layout["results_root"],
        "staging_dir": layout["staging_dir"],
    }


def create_staging_directory(results_root: str, kind: str = "run") -> str:
    layout = ensure_results_layout(results_root)
    path = os.path.join(layout["staging_dir"], "{}_{}".format(kind, uuid.uuid4().hex[:12]))
    os.makedirs(path, exist_ok=True)
    return normalize_path(path)


def safe_remove_tree(path: Optional[str], protected_paths: Optional[List[str]] = None) -> Tuple[bool, str]:
    """
    Remove a directory tree only if it does not contain any protected paths.
    Never raises; returns (ok, message).
    """
    path_n = normalize_path(path)
    if not path_n or not os.path.isdir(path_n):
        return True, ""
    protected = [normalize_path(p) for p in (protected_paths or []) if p]
    path_case = os.path.normcase(path_n)
    for prot in protected:
        if not prot:
            continue
        prot_case = os.path.normcase(prot)
        if prot_case == path_case or prot_case.startswith(path_case + os.sep):
            return False, "Refusing to delete directory containing protected path: {}".format(prot)
    try:
        shutil.rmtree(path_n)
        return True, ""
    except Exception as exc:
        return False, "Could not remove staging directory (left for later cleanup): {}".format(exc)


def gpkg_sidecar_paths(gpkg_path: str) -> List[str]:
    base = normalize_path(gpkg_path) or ""
    return [base + suffix for suffix in ("-wal", "-shm", "-journal")]


def close_path_handles_best_effort(path: Optional[str]) -> None:
    """Placeholder for plugin to override via GDAL/QGIS handle release before replace."""
    return None


def is_lock_or_access_denied(exc: BaseException) -> bool:
    """True for Windows sharing violations / access-denied and equivalent lock errors."""
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, "winerror", None)
    if winerr in (5, 32):  # ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION
        return True
    errno_v = getattr(exc, "errno", None)
    if errno_v in (13, 11):  # EACCES, EAGAIN
        return True
    msg = str(exc).lower()
    needles = (
        "access is denied",
        "being used by another",
        "sharing violation",
        "destination locked",
        "winerror 5",
        "winerror 32",
    )
    return any(n in msg for n in needles)


def publication_error_is_lock(err: Optional[str]) -> bool:
    """Classify a publish_file_atomic / publish_gpkg_atomic / raster replace error as a lock conflict."""
    if not err:
        return False
    low = str(err).lower()
    return any(
        s in low
        for s in (
            "destination locked",
            "access is denied",
            "winerror 5",
            "winerror 32",
            "sharing violation",
            "unresolved sqlite sidecars",
            "destination gpkg has unresolved",
            "cannot replace output",
            "file may be open or locked",
            "being used by another process",
        )
    )


def immutable_output_fallback_path(
    canonical_path: str,
    fingerprint: Optional[str] = None,
    default_ext: str = ".gpkg",
) -> str:
    """
    Unique immutable sibling path when the canonical output cannot be replaced.

    Example: mca_score_raster_<run_id>_<unique_id>.tif
    """
    dst = normalize_path(canonical_path) or str(canonical_path)
    dest_dir = os.path.dirname(dst) or "."
    base = os.path.basename(dst)
    stem, ext = os.path.splitext(base)
    if not ext:
        ext = default_ext or ".bin"
    fp = "".join(ch for ch in str(fingerprint or "na") if ch.isalnum() or ch in ("-", "_"))[:24]
    if not fp:
        fp = "na"
    uid = uuid.uuid4().hex[:8]
    return normalize_path(os.path.join(dest_dir, "{}_{}_{}{}".format(stem, fp, uid, ext))) or os.path.join(
        dest_dir, "{}_{}_{}{}".format(stem, fp, uid, ext)
    )


def immutable_gpkg_fallback_path(
    canonical_path: str,
    fingerprint: Optional[str] = None,
) -> str:
    """Unique immutable sibling path for when the canonical GPKG cannot be replaced."""
    return immutable_output_fallback_path(canonical_path, fingerprint=fingerprint, default_ext=".gpkg")


def geotiff_sidecar_paths(tif_path: str) -> List[str]:
    """Common GeoTIFF sidecar paths (.aux.xml, .ovr, .tfw, .xml)."""
    base = normalize_path(tif_path) or ""
    if not base:
        return []
    return [
        base + ".aux.xml",
        base + ".ovr",
        base + ".tfw",
        base + ".xml",
        os.path.splitext(base)[0] + ".tfw",
        os.path.splitext(base)[0] + ".aux.xml",
    ]


def publish_raster_with_immutable_fallback(
    staging_path: str,
    final_path: str,
    validate_fn: Optional[Callable[[str], Tuple[bool, str]]] = None,
    allow_immutable_fallback: bool = True,
    fingerprint: Optional[str] = None,
    replace_fn: Optional[Callable[[str, str], Tuple[bool, str]]] = None,
) -> Tuple[bool, str, Optional[str], bool]:
    """
    Publish a staging raster to the canonical path; on lock, copy to a unique sibling.

    ``replace_fn(staging, final) -> (ok, err)`` may wrap GDAL/QGIS-aware atomic replace.
    When omitted, uses ``publish_file_atomic``.

    Returns:
        (ok, err, published_path, used_fallback)
    """
    staging = normalize_path(staging_path)
    final = normalize_path(final_path)
    if not staging or not final:
        return False, "Raster publish paths are empty", None, False
    if not os.path.isfile(staging):
        return False, "Staging raster missing: {}".format(staging_path), None, False
    try:
        if os.path.getsize(staging) <= 0:
            return False, "Staging raster is empty: {}".format(staging), None, False
    except OSError as exc:
        return False, "Cannot stat staging raster: {}".format(exc), None, False

    if validate_fn is not None:
        ok_v, err_v = validate_fn(staging)
        if not ok_v:
            return False, err_v or "Staging raster validation failed", None, False

    if replace_fn is not None:
        ok, err = replace_fn(staging, final)
    else:
        ok, err = publish_file_atomic(staging, final, validate_fn=None)
    if ok:
        return True, err or "", final, False

    if not allow_immutable_fallback or not publication_error_is_lock(err):
        return False, err or "Raster publication failed", None, False

    # Re-validate staging before creating a unique sibling (never invent from a bad product).
    if validate_fn is not None:
        ok_v2, err_v2 = validate_fn(staging)
        if not ok_v2:
            return False, err_v2 or "Staging invalid after locked publish", None, False

    fallback = immutable_output_fallback_path(final, fingerprint=fingerprint, default_ext=".tif")
    if os.path.exists(fallback):
        fallback = immutable_output_fallback_path(final, fingerprint=fingerprint, default_ext=".tif")

    try:
        os.makedirs(os.path.dirname(fallback) or ".", exist_ok=True)
        shutil.copy2(staging, fallback)
    except Exception as exc:
        return (
            False,
            (
                "Canonical raster publish failed ({}); "
                "unique-path fallback also failed: {}"
            ).format(err, exc),
            None,
            False,
        )

    if validate_fn is not None:
        ok_fb, err_fb = validate_fn(fallback)
        if not ok_fb:
            try:
                if os.path.isfile(fallback):
                    os.remove(fallback)
            except OSError as _be_exc:
                best_effort_ignore(_be_exc, "results_lifecycle.py:raster_fallback:remove_bad")
            # Also drop any accidental new sidecars next to a rejected fallback.
            for side in geotiff_sidecar_paths(fallback):
                try:
                    if os.path.isfile(side):
                        os.remove(side)
                except OSError as _be_exc:
                    best_effort_ignore(_be_exc, "results_lifecycle.py:raster_fallback:side_cleanup")
            return (
                False,
                (
                    "Canonical raster publish failed ({}); "
                    "fallback validation failed: {}"
                ).format(err, err_fb),
                None,
                False,
            )

    note = (
        "Published immutable raster fallback (canonical path locked/unavailable). "
        "Previous file left unchanged: {}\nFallback: {}"
    ).format(final, fallback)
    return True, note, fallback, True


def publish_file_atomic(
    staging_path: str,
    final_path: str,
    validate_fn: Optional[Callable[[str], Tuple[bool, str]]] = None,
    retries: int = PUBLISH_RETRY_ATTEMPTS,
    retry_delay_sec: float = PUBLISH_RETRY_DELAY_SEC,
) -> Tuple[bool, str]:
    """
    Validate staging file, then os.replace onto final_path.
    Does not delete final_path before a successful replace.
    Cross-volume: copy to sibling staging then replace.
    Retries briefly on transient Windows lock / access-denied errors.
    """
    src = normalize_path(staging_path)
    dst = normalize_path(final_path)
    if not src or not os.path.isfile(src):
        return False, "Staging file missing: {}".format(staging_path)
    if not dst:
        return False, "Final path is empty"
    try:
        if os.path.getsize(src) <= 0:
            return False, "Staging file is empty: {}".format(src)
    except OSError as exc:
        return False, "Cannot stat staging file: {}".format(exc)

    if validate_fn is not None:
        ok, err = validate_fn(src)
        if not ok:
            return False, err or "Staging validation failed"

    dest_dir = os.path.dirname(dst)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError as exc:
        return False, "Cannot create destination directory: {}".format(exc)

    abs_src = os.path.normcase(os.path.abspath(src))
    abs_dst = os.path.normcase(os.path.abspath(dst))
    if abs_src == abs_dst:
        return True, ""

    replace_src = src
    staging_copy = None
    attempts = max(1, int(retries or 1))
    try:
        # Prefer same-directory staging for atomic replace across volumes
        same_dir = os.path.normcase(os.path.dirname(abs_src)) == os.path.normcase(os.path.dirname(abs_dst))
        if not same_dir:
            staging_copy = normalize_path(
                os.path.join(dest_dir, ".ws_pub_{}{}".format(uuid.uuid4().hex[:8], os.path.splitext(dst)[1]))
            )
            shutil.copy2(src, staging_copy)
            if validate_fn is not None:
                ok, err = validate_fn(staging_copy)
                if not ok:
                    try:
                        os.remove(staging_copy)
                    except OSError as _be_exc:
                        best_effort_ignore(_be_exc, "results_lifecycle.py:publish_file_atomic:copy_validate")
                    return False, err or "Copied staging validation failed"
            replace_src = staging_copy

        last_exc = None  # type: Optional[BaseException]
        for attempt in range(attempts):
            try:
                os.replace(replace_src, dst)
                staging_copy = None  # consumed by replace
                return True, ""
            except PermissionError as exc:
                last_exc = exc
            except OSError as exc:
                if is_lock_or_access_denied(exc):
                    last_exc = exc
                else:
                    return False, "Publication failed (previous output left unchanged): {}".format(exc)
            if attempt + 1 < attempts:
                time.sleep(float(retry_delay_sec) * (attempt + 1))
        return False, (
            "Destination locked (close the layer/file and retry). "
            "Previous output left unchanged: {}\n{}"
        ).format(dst, last_exc)
    except Exception as exc:
        return False, "Publication failed (previous output left unchanged): {}".format(exc)
    finally:
        if staging_copy and os.path.isfile(staging_copy):
            try:
                os.remove(staging_copy)
            except OSError as _be_exc:
                best_effort_ignore(_be_exc, "results_lifecycle.py:publish_file_atomic:cleanup")


def gpkg_destination_sidecars_present(gpkg_path: str) -> List[str]:
    """Return existing destination SQLite sidecars (-wal/-shm/-journal)."""
    found = []
    for side in gpkg_sidecar_paths(gpkg_path):
        if side and os.path.isfile(side):
            found.append(side)
    return found


def checkpoint_sqlite_wal(db_path: str) -> Tuple[bool, str]:
    """
    Checkpoint and truncate WAL for a SQLite/GPKG file after writers are closed.
    Does not delete -wal/-shm blindly while connections may be open.
    """
    path_n = normalize_path(db_path)
    if not path_n or not os.path.isfile(path_n):
        return False, "Database missing for WAL checkpoint"
    try:
        import sqlite3
    except ImportError:
        return False, "sqlite3 module unavailable"
    try:
        conn = sqlite3.connect(path_n, timeout=5.0)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.commit()
        finally:
            conn.close()
        # After truncate, sidecars should be gone or empty; do not force-delete if still present
        remaining = gpkg_destination_sidecars_present(path_n)
        if remaining:
            return False, "WAL sidecars remain after checkpoint: {}".format(
                ", ".join(remaining)
            )
        return True, ""
    except Exception as exc:
        return False, "SQLite WAL checkpoint failed: {}".format(exc)


def validate_gpkg_sqlite(
    path: str,
    expected_layers: Optional[List[str]] = None,
    min_features: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Validate a GeoPackage via sqlite3 (readable + integrity + optional layer names).
    Does not require QGIS. expected_layers match gpkg_contents.table_name when provided.
    """
    path_n = normalize_path(path)
    if not path_n or not os.path.isfile(path_n):
        return False, "GPKG missing: {}".format(path)
    try:
        if os.path.getsize(path_n) <= 0:
            return False, "GPKG empty: {}".format(path_n)
    except OSError as exc:
        return False, str(exc)

    # Refuse to treat an uncheckpointed WAL-only state as a complete staging product
    wal = path_n + "-wal"
    if os.path.isfile(wal):
        ok_cp, err_cp = checkpoint_sqlite_wal(path_n)
        if not ok_cp:
            return False, "Staged GPKG has unresolved WAL: {}".format(err_cp)

    try:
        import sqlite3
        conn = sqlite3.connect(path_n, timeout=5.0)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            if not row or str(row[0]).lower() != "ok":
                return False, "SQLite integrity_check failed: {}".format(row)
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            if "gpkg_contents" not in tables:
                return False, "Not a GeoPackage (missing gpkg_contents)"
            contents = [
                r[0]
                for r in conn.execute("SELECT table_name FROM gpkg_contents").fetchall()
            ]
            if expected_layers:
                missing = [n for n in expected_layers if n not in contents]
                if missing:
                    return False, "Missing gpkg_contents layers: {}".format(
                        ", ".join(missing)
                    )
            if min_features is not None and contents:
                # Count features from first expected layer or first contents table.
                # ``layer`` comes from gpkg_contents / expected_layers (file metadata),
                # never from free-form SQL text. Still validate via sqlite_master.
                layer = (expected_layers[0] if expected_layers else contents[0])
                if layer in tables:
                    try:
                        cnt = count_rows_in_sqlite_table(conn, layer)
                    except ValueError as exc:
                        return False, "Invalid/unsafe GPKG layer name {!r}: {}".format(
                            layer, exc
                        )
                    if int(cnt) < int(min_features):
                        return False, "Layer {} feature count {} < {}".format(
                            layer, cnt, min_features
                        )
        finally:
            conn.close()
    except Exception as exc:
        return False, "GPKG sqlite validation failed: {}".format(exc)
    return True, ""


def publish_gpkg_atomic(
    staging_path: str,
    final_path: str,
    validate_fn: Optional[Callable[[str], Tuple[bool, str]]] = None,
    expected_layers: Optional[List[str]] = None,
    min_features: Optional[int] = None,
    allow_destination_sidecars: bool = False,
) -> Tuple[bool, str]:
    """
    Publish a GPKG after WAL checkpoint + sqlite validation of staging.

    Never deletes the destination before a successful os.replace.
    Never deletes destination -wal/-shm. If destination sidecars exist and
    allow_destination_sidecars is False, abort (previous main + sidecars preserved).
    """
    staging = normalize_path(staging_path)
    final = normalize_path(final_path)
    if not staging or not final:
        return False, "GPKG publish paths are empty"

    # Checkpoint / validate staging (do not blindly delete staging WAL)
    ok_cp, err_cp = checkpoint_sqlite_wal(staging)
    if not ok_cp and os.path.isfile(staging + "-wal"):
        return False, err_cp
    # Even without WAL, run structural validation
    ok_v, err_v = validate_gpkg_sqlite(
        staging, expected_layers=expected_layers, min_features=min_features
    )
    if not ok_v:
        return False, err_v
    if validate_fn is not None:
        ok_u, err_u = validate_fn(staging)
        if not ok_u:
            return False, err_u or "Staged GPKG user validation failed"

    if os.path.isfile(final) and not allow_destination_sidecars:
        dest_sides = gpkg_destination_sidecars_present(final)
        if dest_sides:
            return False, (
                "Destination GPKG has unresolved SQLite sidecars "
                "(close layers/connections and retry; previous output left unchanged):\n{}"
            ).format("\n".join(dest_sides))

    ok, err = publish_file_atomic(staging, final, validate_fn=None)
    if not ok:
        return ok, err

    # Only remove staging sidecars after main file was consumed/replaced
    for side in gpkg_sidecar_paths(staging):
        try:
            if os.path.isfile(side):
                os.remove(side)
        except OSError as _be_exc:
            best_effort_ignore(_be_exc, "results_lifecycle.py:publish_gpkg_atomic:sidecar_cleanup")
    return True, ""


def publish_gpkg_with_immutable_fallback(
    staging_path: str,
    final_path: str,
    validate_fn: Optional[Callable[[str], Tuple[bool, str]]] = None,
    expected_layers: Optional[List[str]] = None,
    min_features: Optional[int] = None,
    allow_destination_sidecars: bool = False,
    allow_immutable_fallback: bool = True,
    fingerprint: Optional[str] = None,
) -> Tuple[bool, str, Optional[str], bool]:
    """
    Publish staging GPKG to the canonical path; on Windows lock / sidecar conflict,
    publish to a unique immutable sibling instead of failing hard.

    Returns:
        (ok, err, published_path, used_fallback)

    Previous locked canonical file is never deleted or overwritten when fallback is used.
    Invalid staging still fails without creating a fallback (previous output preserved).
    """
    staging = normalize_path(staging_path)
    final = normalize_path(final_path)
    if not staging or not final:
        return False, "GPKG publish paths are empty", None, False

    ok, err = publish_gpkg_atomic(
        staging,
        final,
        validate_fn=validate_fn,
        expected_layers=expected_layers,
        min_features=min_features,
        allow_destination_sidecars=allow_destination_sidecars,
    )
    if ok:
        return True, "", final, False

    if not allow_immutable_fallback or not publication_error_is_lock(err):
        return False, err or "GPKG publication failed", None, False

    # Staging must still be valid; do not invent a fallback from a bad product.
    ok_v, err_v = validate_gpkg_sqlite(
        staging, expected_layers=expected_layers, min_features=min_features
    )
    if not ok_v:
        return False, err_v or "Staging invalid after locked publish", None, False
    if validate_fn is not None:
        ok_u, err_u = validate_fn(staging)
        if not ok_u:
            return False, err_u or "Staging user validation failed", None, False

    fallback = immutable_gpkg_fallback_path(final, fingerprint=fingerprint)
    if os.path.exists(fallback):
        # Extremely unlikely collision — mint another unique path.
        fallback = immutable_gpkg_fallback_path(final, fingerprint=fingerprint)

    try:
        os.makedirs(os.path.dirname(fallback) or ".", exist_ok=True)
        shutil.copy2(staging, fallback)
    except Exception as exc:
        return (
            False,
            (
                "Canonical GPKG publish failed ({}); "
                "unique-path fallback also failed: {}"
            ).format(err, exc),
            None,
            False,
        )

    ok_fb, err_fb = validate_gpkg_sqlite(
        fallback, expected_layers=expected_layers, min_features=min_features
    )
    if not ok_fb:
        try:
            if os.path.isfile(fallback):
                os.remove(fallback)
        except OSError as _be_exc:
            best_effort_ignore(_be_exc, "results_lifecycle.py:fallback:remove_bad")
        return (
            False,
            (
                "Canonical GPKG publish failed ({}); "
                "fallback file failed validation: {}"
            ).format(err, err_fb),
            None,
            False,
        )
    if validate_fn is not None:
        ok_u2, err_u2 = validate_fn(fallback)
        if not ok_u2:
            try:
                if os.path.isfile(fallback):
                    os.remove(fallback)
            except OSError as _be_exc:
                best_effort_ignore(_be_exc, "results_lifecycle.py:fallback:remove_user_invalid")
            return (
                False,
                (
                    "Canonical GPKG publish failed ({}); "
                    "fallback user validation failed: {}"
                ).format(err, err_u2),
                None,
                False,
            )

    # Safe to drop staging sidecars only; leave locked canonical + its sidecars alone.
    for side in gpkg_sidecar_paths(staging):
        try:
            if os.path.isfile(side):
                os.remove(side)
        except OSError as _be_exc:
            best_effort_ignore(_be_exc, "results_lifecycle.py:fallback:staging_sidecar")
    try:
        if os.path.isfile(staging) and os.path.normcase(os.path.abspath(staging)) != os.path.normcase(
            os.path.abspath(fallback)
        ):
            # Staging may still be needed by callers; do not delete here.
            pass
    except OSError as _be_exc:
        best_effort_ignore(_be_exc, "results_lifecycle.py:fallback:staging_keep")

    note = (
        "Published immutable fallback (canonical path locked/unavailable). "
        "Previous file left unchanged: {}\nFallback: {}"
    ).format(final, fallback)
    return True, note, fallback, True


def resolve_authoritative_spatial_paths(
    results_root: str,
    session_raster: Optional[str] = None,
    session_polygons: Optional[str] = None,
    manifest: Optional[Dict[str, Any]] = None,
    alias_raster_name: str = SPATIAL_FILTERED_TIF,
    alias_polygons_name: str = SPATIAL_POLYGONS_GPKG,
) -> Dict[str, Any]:
    """
    Pure resolution of current spatial raster/polygons (no QGIS).

    Order: valid session file → confined manifest path → logged alias fallback.
    Never returns a prospect-directory candidate.
    Rejects mixing a canonical runs/ raster with a flat alias polygon.
    """
    root = normalize_path(results_root) if results_root else None
    out: Dict[str, Any] = {
        "run_id": None,
        "raster": None,
        "polygons": None,
        "source": None,
        "alias_used": False,
        "rejected_stale_alias_polygons": False,
        "notes": [],
    }

    # Session paths are authoritative when present, even if results_root is unset.
    sr = normalize_path(session_raster) if session_raster else None
    sp = normalize_path(session_polygons) if session_polygons else None
    if sr and os.path.isfile(sr):
        out["raster"] = sr
        out["source"] = "session"
    if sp and os.path.isfile(sp):
        out["polygons"] = sp
        out["source"] = out["source"] or "session"

    if not root:
        return out

    sf = (manifest or {}).get("spatial_filter") if isinstance(manifest, dict) else None
    if isinstance(sf, dict):
        out["run_id"] = sf.get("run_id") or (manifest or {}).get("run_id")
        mr = path_abs_from_root(root, sf.get("raster_output"), confine=True)
        mp = path_abs_from_root(root, sf.get("polygons_output"), confine=True)
        if mr and os.path.isfile(mr):
            if not out["raster"]:
                out["raster"] = mr
                out["source"] = "manifest"
        if mp and os.path.isfile(mp):
            if not out["polygons"]:
                out["polygons"] = mp
                out["source"] = out["source"] or "manifest"
            elif out["raster"] and mr:
                if os.path.normcase(os.path.dirname(out["raster"])) == os.path.normcase(
                    os.path.dirname(mr)
                ):
                    out["polygons"] = mp

    def _under_runs(path: Optional[str]) -> bool:
        if not path:
            return False
        return (os.sep + "runs" + os.sep) in (os.path.normcase(path) + os.sep)

    alias_r = normalize_path(os.path.join(root, alias_raster_name))
    alias_p = normalize_path(os.path.join(root, alias_polygons_name))
    if not out["raster"] and alias_r and os.path.isfile(alias_r):
        out["raster"] = alias_r
        out["source"] = "alias"
        out["alias_used"] = True
        out["notes"].append("alias_raster")
    if not out["polygons"] and alias_p and os.path.isfile(alias_p):
        if _under_runs(out.get("raster")):
            # Never pair a canonical runs/ raster with a flat alias polygon.
            out["rejected_stale_alias_polygons"] = True
            out["notes"].append("rejected_stale_alias_polygons")
        else:
            out["polygons"] = alias_p
            out["alias_used"] = True
            out["notes"].append("alias_polygons")
            out["source"] = out["source"] or "alias"

    # Final same-directory consistency: drop polygons that don't match runs/ raster dir
    if out["raster"] and out["polygons"]:
        rdir = os.path.normcase(os.path.dirname(out["raster"]))
        pdir = os.path.normcase(os.path.dirname(out["polygons"]))
        if rdir != pdir and _under_runs(out["raster"]) and not _under_runs(out["polygons"]):
            out["polygons"] = None
            out["rejected_stale_alias_polygons"] = True
            out["notes"].append("rejected_mismatched_polygons")

    return out


def referenced_paths_from_manifest(manifest: Dict[str, Any], results_root: str) -> List[str]:
    """Absolute paths referenced by the current manifest (must never be cleaned as temp)."""
    out: List[str] = []
    sf = manifest.get("spatial_filter") or {}
    mca = manifest.get("mca") or {}
    for key in ("raster_output", "polygons_output", "exclude_mask", "include_mask"):
        p = path_abs_from_root(results_root, sf.get(key))
        if p:
            out.append(p)
    for key in ("grid_scores", "suitability_map", "score_raster", "clipped_polygons"):
        p = path_abs_from_root(results_root, mca.get(key))
        if p:
            out.append(p)
    for extra in mca.get("extra_outputs") or []:
        p = path_abs_from_root(results_root, extra)
        if p:
            out.append(p)
    return out


def build_spatial_section(
    results_root: str,
    run_id: str,
    raster_path: str,
    polygons_path: str,
    exclude_mask: Optional[str] = None,
    include_mask: Optional[str] = None,
    input_refs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": utc_now_iso(),
        "input_refs": input_refs or {},
        "raster_output": path_rel_to_root(results_root, raster_path),
        "polygons_output": path_rel_to_root(results_root, polygons_path),
        "exclude_mask": path_rel_to_root(results_root, exclude_mask) if exclude_mask else None,
        "include_mask": path_rel_to_root(results_root, include_mask) if include_mask else None,
    }


def build_mca_section(
    results_root: str,
    run_id: str,
    spatial_run_id: Optional[str],
    grid_scores: Optional[str] = None,
    suitability_map: Optional[str] = None,
    criteria_ref: Optional[str] = None,
    extra_outputs: Optional[List[str]] = None,
    final_aoi: Optional[str] = None,
    aoi_identity: Optional[str] = None,
    aoi_fingerprint: Optional[str] = None,
) -> Dict[str, Any]:
    section = {
        "run_id": run_id,
        "created_at": utc_now_iso(),
        "spatial_run_id": spatial_run_id,
        "grid_scores": path_rel_to_root(results_root, grid_scores) if grid_scores else None,
        "suitability_map": path_rel_to_root(results_root, suitability_map) if suitability_map else None,
        "criteria_configuration": criteria_ref,
        "extra_outputs": [
            path_rel_to_root(results_root, p) for p in (extra_outputs or []) if p
        ],
    }
    if final_aoi:
        section["final_aoi"] = path_rel_to_root(results_root, final_aoi)
    if aoi_identity:
        section["aoi_identity"] = aoi_identity
    if aoi_fingerprint:
        section["aoi_fingerprint"] = aoi_fingerprint
    return section


def resolve_manifest_final_aoi(
    results_root: str,
    manifest: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """
    Absolute path of the current-run final AOI from the manifest, if present and on disk.
    Prefers mca.final_aoi (may be an immutable fallback filename).
    """
    if not isinstance(manifest, dict):
        return None
    mca = manifest.get("mca")
    if not isinstance(mca, dict):
        return None
    rel = mca.get("final_aoi")
    if not rel:
        return None
    abs_p = path_abs_from_root(results_root, rel)
    if abs_p and os.path.isfile(abs_p):
        return normalize_path(abs_p)
    return None


def update_manifest_after_spatial(
    existing: Optional[Dict[str, Any]],
    results_root: str,
    spatial_section: Dict[str, Any],
) -> Dict[str, Any]:
    """Successful spatial run becomes current; MCA is invalidated as current."""
    base = dict(existing) if existing else empty_manifest(spatial_section.get("run_id"))
    base["schema_version"] = MANIFEST_SCHEMA_VERSION
    base["run_id"] = spatial_section.get("run_id") or base.get("run_id") or ""
    if not base.get("created_at"):
        base["created_at"] = utc_now_iso()
    base["spatial_filter"] = spatial_section
    base["mca"] = None  # invalidate previous MCA as current
    return base


def update_manifest_after_mca(
    existing: Optional[Dict[str, Any]],
    mca_section: Dict[str, Any],
) -> Dict[str, Any]:
    base = dict(existing) if existing else empty_manifest(mca_section.get("run_id"))
    base["schema_version"] = MANIFEST_SCHEMA_VERSION
    if not base.get("run_id"):
        base["run_id"] = mca_section.get("spatial_run_id") or mca_section.get("run_id") or ""
    if not base.get("created_at"):
        base["created_at"] = utc_now_iso()
    base["mca"] = mca_section
    return base


def manifest_paths_exist(manifest: Dict[str, Any], results_root: str) -> Tuple[bool, List[str]]:
    """Return (all_required_exist, missing_list) for current spatial (+ MCA if present)."""
    missing: List[str] = []
    sf = manifest.get("spatial_filter")
    if isinstance(sf, dict):
        for key in ("raster_output", "polygons_output"):
            rel = sf.get(key)
            if not rel:
                missing.append(key)
                continue
            abs_p = path_abs_from_root(results_root, rel)
            if not abs_p or not os.path.exists(abs_p):
                missing.append(abs_p or key)
    mca = manifest.get("mca")
    if isinstance(mca, dict):
        for key in ("grid_scores", "suitability_map"):
            rel = mca.get(key)
            if not rel:
                continue
            abs_p = path_abs_from_root(results_root, rel)
            if abs_p and not os.path.exists(abs_p):
                missing.append(abs_p)
    return (len(missing) == 0), missing


# ---------------------------------------------------------------------------
# MCA criteria JSON (export/import)
# ---------------------------------------------------------------------------

_VECTOR_CRITERION_OPTIONAL_KEYS = (
    "source_type",  # "raster" | "vector"
    "analysis_mode",  # "binary" | "proximity" | None for plain raster
    "geometry_type",
    "source_vector_path",
    "source_vector_id",
    "source_vector_name",
    "derived_raster_path",
    "processing_params",
)


def build_criteria_export_payload(criteria: List[Dict[str, Any]], metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    clean_criteria = []
    for c in criteria:
        item = {
            "layer_name": c.get("layer_name"),
            "weight": c.get("weight"),
            "role": c.get("role"),
            "include": c.get("include"),
            "save": c.get("save", True),
            "layer_id": c.get("layer_id"),
            "layer_path": c.get("layer_path"),
        }
        if c.get("crs"):
            item["crs"] = c["crs"]
        source_type = c.get("source_type") or "raster"
        item["source_type"] = source_type if source_type in ("raster", "vector") else "raster"
        for key in _VECTOR_CRITERION_OPTIONAL_KEYS:
            if key == "source_type":
                continue
            if c.get(key) is not None:
                item[key] = c.get(key)
        clean_criteria.append(item)
    return {
        "schema_version": CRITERIA_SCHEMA_VERSION,
        "metadata": metadata or {
            "export_timestamp": utc_now_iso(),
            "total_criteria": len(clean_criteria),
            "plugin_version": "Phase 1.4.3",
        },
        "settings": {
            "apply_on_prospect_only": False,
            "use_continuous_criteria": False,
        },
        "criteria": clean_criteria,
    }


def validate_criteria_payload(data: Any) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Validate imported criteria JSON without mutating UI state.
    Returns (ok, error, normalized_payload).
    Accepts schema_version 1 (legacy raster-only) and 2 (vector metadata).
    """
    if not isinstance(data, dict):
        return False, "Criteria JSON root must be an object", None
    version = data.get("schema_version", 1)  # accept legacy exports without version as v1
    try:
        version = int(version)
    except (TypeError, ValueError):
        return False, "Invalid schema_version", None
    if version < CRITERIA_SCHEMA_VERSION_MIN or version > CRITERIA_SCHEMA_VERSION:
        return False, "Unsupported criteria schema_version: {}".format(version), None
    criteria = data.get("criteria")
    if not isinstance(criteria, list):
        return False, "criteria must be a list", None
    if not criteria:
        return False, "criteria list is empty", None

    normalized = []
    for i, c in enumerate(criteria):
        if not isinstance(c, dict):
            return False, "criteria[{}] must be an object".format(i), None
        name = c.get("layer_name")
        if not name or not isinstance(name, str):
            return False, "criteria[{}] missing layer_name".format(i), None
        try:
            weight = float(c.get("weight"))
        except (TypeError, ValueError):
            return False, "criteria[{}] has invalid weight".format(i), None
        if not (weight == weight) or weight in (float("inf"), float("-inf")):  # NaN/inf
            return False, "criteria[{}] weight must be a finite number".format(i), None
        if weight < 0:
            return False, "criteria[{}] weight must be >= 0".format(i), None
        role = c.get("role", "Beneficial")
        if not isinstance(role, str) or not role.strip():
            return False, "criteria[{}] has invalid role".format(i), None
        # Accept Beneficial/Penalizing and legacy Benefit/Cost aliases
        role_l = role.lower()
        if not (
            role_l.startswith("b")
            or role_l.startswith("p")
            or role_l.startswith("c")
            or "benefit" in role_l
            or "penal" in role_l
            or "cost" in role_l
        ):
            return False, "criteria[{}] has unsupported role {!r}".format(i, role), None
        include = c.get("include", True)
        if not isinstance(include, bool):
            include = bool(include)
        layer_path = c.get("layer_path")
        if layer_path is not None and not isinstance(layer_path, str):
            return False, "criteria[{}] layer_path must be a string".format(i), None
        source_type = c.get("source_type") or "raster"
        if source_type not in ("raster", "vector"):
            return False, "criteria[{}] has invalid source_type {!r}".format(i, source_type), None
        analysis_mode = c.get("analysis_mode")
        if analysis_mode is not None and analysis_mode not in ("binary", "proximity"):
            return False, "criteria[{}] has invalid analysis_mode {!r}".format(i, analysis_mode), None
        if source_type == "vector" and analysis_mode is None:
            return False, "criteria[{}] vector criterion requires analysis_mode".format(i), None
        item = {
            "layer_name": name,
            "weight": weight,
            "role": role,
            "include": include,
            "save": bool(c.get("save", True)),
            "layer_id": c.get("layer_id"),
            "layer_path": layer_path,
            "source_type": source_type,
        }
        if analysis_mode is not None:
            item["analysis_mode"] = analysis_mode
        for key in (
            "geometry_type",
            "source_vector_path",
            "source_vector_id",
            "source_vector_name",
            "derived_raster_path",
        ):
            val = c.get(key)
            if val is not None and not isinstance(val, str):
                return False, "criteria[{}] {} must be a string".format(i, key), None
            if val is not None:
                item[key] = val
        params = c.get("processing_params")
        if params is not None:
            if not isinstance(params, dict):
                return False, "criteria[{}] processing_params must be an object".format(i), None
            item["processing_params"] = params
        if isinstance(c.get("crs"), dict):
            item["crs"] = c["crs"]
        # Prefer derived raster path as the MCA scoring path when present
        if item.get("derived_raster_path") and not item.get("layer_path"):
            item["layer_path"] = item["derived_raster_path"]
        normalized.append(item)

    payload = {
        "schema_version": CRITERIA_SCHEMA_VERSION,
        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
        "settings": data.get("settings") if isinstance(data.get("settings"), dict) else {},
        "criteria": normalized,
    }
    return True, "", payload


def load_and_validate_criteria_file(path: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    path_n = normalize_path(path)
    if not path_n or not os.path.isfile(path_n):
        return False, "Criteria file not found", None
    try:
        with open(path_n, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        return False, "Malformed JSON: {}".format(exc), None
    return validate_criteria_payload(data)


def project_settings_key(project_path: Optional[str]) -> Optional[str]:
    """Stable QSettings suffix from a saved QGIS project path, or None if unsaved."""
    if not project_path:
        return None
    norm = normalize_path(project_path)
    if not norm or not norm.lower().endswith(".qgs") and not norm.lower().endswith(".qgz"):
        # Still allow any non-empty saved path
        if not norm:
            return None
    try:
        digest = uuid.uuid5(uuid.NAMESPACE_URL, os.path.normcase(norm)).hex
        return digest
    except Exception:
        return None
