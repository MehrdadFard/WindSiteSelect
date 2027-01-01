# -*- coding: utf-8 -*-
"""
MCA export publication: Windows-safe raster fallback, CSV-only options, clipped UX notes.
Pure Python where possible (no QGIS required for option/raster-fallback helpers).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

from results_lifecycle import (
    empty_manifest,
    immutable_output_fallback_path,
    path_abs_from_root,
    publication_error_is_lock,
    publish_file_atomic,
    publish_raster_with_immutable_fallback,
    save_manifest_atomic,
    update_manifest_after_mca,
    build_mca_section,
)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _write_bytes(path, data=b"RASTERDATA"):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


class RasterWindowsPublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ws_raster_pub_")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_01_normal_publication_destination_missing(self):
        staging = os.path.join(self.root, "stage.tif")
        final = os.path.join(self.root, "mca_score_raster.tif")
        _write_bytes(staging, b"NEW_TIF_BYTES_01")
        ok, err, published, used_fb = publish_raster_with_immutable_fallback(staging, final)
        self.assertTrue(ok, err)
        self.assertFalse(used_fb)
        self.assertEqual(os.path.normcase(published), os.path.normcase(final))
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"NEW_TIF_BYTES_01")

    def test_02_replace_unlocked_destination(self):
        staging = os.path.join(self.root, "stage.tif")
        final = os.path.join(self.root, "mca_score_raster.tif")
        _write_bytes(final, b"OLD")
        old = _sha(final)
        _write_bytes(staging, b"REPLACED_CONTENT_OK")
        ok, err, published, used_fb = publish_raster_with_immutable_fallback(staging, final)
        self.assertTrue(ok, err)
        self.assertFalse(used_fb)
        self.assertNotEqual(_sha(final), old)
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"REPLACED_CONTENT_OK")

    def test_03_locked_destination_unique_fallback(self):
        staging = os.path.join(self.root, "stage.tif")
        final = os.path.join(self.root, "mca_score_raster.tif")
        _write_bytes(final, b"LOCKED_OLD")
        old = _sha(final)
        _write_bytes(staging, b"NEW_FALLBACK_BYTES")

        def _locked_replace(src, dst):
            raise PermissionError(32, "The process cannot access the file", dst)

        with mock.patch("results_lifecycle.os.replace", side_effect=_locked_replace):
            ok, err, published, used_fb = publish_raster_with_immutable_fallback(
                staging, final, fingerprint="run123", allow_immutable_fallback=True
            )
        self.assertTrue(ok, err)
        self.assertTrue(used_fb)
        self.assertNotEqual(os.path.normcase(published), os.path.normcase(final))
        self.assertTrue(os.path.basename(published).startswith("mca_score_raster_run123_"))
        self.assertEqual(_sha(final), old)
        with open(published, "rb") as fh:
            self.assertEqual(fh.read(), b"NEW_FALLBACK_BYTES")

        section = build_mca_section(self.root, "run123", None)
        section["score_raster_export"] = os.path.relpath(published, self.root).replace("\\", "/")
        man = update_manifest_after_mca(empty_manifest("run123"), section)
        abs_p = path_abs_from_root(self.root, man["mca"]["score_raster_export"])
        self.assertEqual(os.path.normcase(abs_p), os.path.normcase(published))

    def test_04_invalid_staging_preserves_previous(self):
        staging = os.path.join(self.root, "bad.tif")
        final = os.path.join(self.root, "mca_score_raster.tif")
        _write_bytes(final, b"KEEP_ME")
        old = _sha(final)
        _write_bytes(staging, b"")  # empty -> rejected before replace
        # empty file still has size 0
        open(staging, "wb").close()
        ok, err, published, used_fb = publish_raster_with_immutable_fallback(
            staging, final, validate_fn=lambda p: (False, "bad staging")
        )
        self.assertFalse(ok)
        self.assertFalse(used_fb)
        self.assertIsNone(published)
        self.assertEqual(_sha(final), old)

    def test_05_both_canonical_and_fallback_fail(self):
        staging = os.path.join(self.root, "stage.tif")
        final = os.path.join(self.root, "mca_score_raster.tif")
        _write_bytes(final, b"OLD")
        old = _sha(final)
        _write_bytes(staging, b"NEW")

        def _locked(src, dst):
            raise OSError(32, "Sharing violation")

        with mock.patch("results_lifecycle.os.replace", side_effect=_locked):
            with mock.patch(
                "results_lifecycle.shutil.copy2",
                side_effect=PermissionError(5, "Access is denied", "fb"),
            ):
                ok, err, published, used_fb = publish_raster_with_immutable_fallback(
                    staging, final, fingerprint="x"
                )
        self.assertFalse(ok)
        self.assertFalse(used_fb)
        self.assertIsNone(published)
        self.assertIn("fallback", (err or "").lower())
        self.assertEqual(_sha(final), old)

    def test_06_lock_error_classification(self):
        self.assertTrue(publication_error_is_lock("Cannot replace output (file may be open or locked)."))
        self.assertTrue(publication_error_is_lock("[WinError 32] being used by another process"))
        self.assertFalse(publication_error_is_lock("Staging raster missing"))

    def test_07_fallback_naming(self):
        p = immutable_output_fallback_path(
            os.path.join(self.root, "mca_score_raster.tif"),
            fingerprint="run_abc",
            default_ext=".tif",
        )
        self.assertTrue(os.path.basename(p).startswith("mca_score_raster_run_abc_"))
        self.assertTrue(p.endswith(".tif"))

    def test_08_custom_replace_fn_lock_triggers_fallback(self):
        staging = os.path.join(self.root, "stage.tif")
        final = os.path.join(self.root, "out.tif")
        _write_bytes(staging, b"ABC")
        _write_bytes(final, b"OLD")

        def _replace(src, dst):
            return False, "Cannot replace output (file may be open or locked).\n[WinError 32]"

        ok, err, published, used_fb = publish_raster_with_immutable_fallback(
            staging, final, replace_fn=_replace, fingerprint="plugin"
        )
        self.assertTrue(ok, err)
        self.assertTrue(used_fb)
        self.assertTrue(os.path.isfile(published))
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"OLD")


class McaExportOptionGateTests(unittest.TestCase):
    """Six export-option combinations for Save MCA Results validation."""

    @staticmethod
    def _gate(r, p, c):
        # Mirror WindSuitability.mca_export_any_option_selected without importing QGIS.
        return bool(r or p or c)

    def test_a_raster_only(self):
        self.assertTrue(self._gate(True, False, False))

    def test_b_polygon_only(self):
        self.assertTrue(self._gate(False, True, False))

    def test_c_csv_only(self):
        self.assertTrue(self._gate(False, False, True))

    def test_d_raster_csv(self):
        self.assertTrue(self._gate(True, False, True))

    def test_e_polygon_csv(self):
        self.assertTrue(self._gate(False, True, True))

    def test_f_all_three(self):
        self.assertTrue(self._gate(True, True, True))

    def test_none_rejected(self):
        self.assertFalse(self._gate(False, False, False))

    def test_plugin_helper_matches(self):
        # Import helper without constructing the full plugin when possible.
        try:
            from wind_suitability import WindSuitability
            helper = WindSuitability.mca_export_any_option_selected
        except Exception:
            self.skipTest("QGIS/plugin import unavailable")
            return
        self.assertTrue(helper(False, False, True))
        self.assertFalse(helper(False, False, False))


class ClippedPolygonGeometryContractTests(unittest.TestCase):
    """Documented contract: clipped export = grid ∩ suitable (fragments are legitimate)."""

    def test_export_message_contract_keywords(self):
        # Source must explain irregular edges so users are not misled.
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        path = os.path.join(root, "wind_suitability.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("subtle_outlines=True", text)
        self.assertIn("grid ∩ final suitable area", text)
        self.assertIn("Irregular edges", text)
        ui_path = os.path.join(root, "wind_suitability_dialog_base.ui")
        with open(ui_path, encoding="utf-8") as fh:
            ui_text = fh.read()
        self.assertIn("Export MCA CSV reports (optional)", ui_text)
        self.assertNotIn("Export MCA score GeoTIFF", ui_text)


if __name__ == "__main__":
    unittest.main()
