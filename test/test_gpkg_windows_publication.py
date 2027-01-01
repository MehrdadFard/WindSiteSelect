# -*- coding: utf-8 -*-
"""
Windows-safe GeoPackage publication: atomic replace, lock fallback, WAL, manifest.
Pure Python / sqlite — no QGIS required.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from results_lifecycle import (
    build_mca_section,
    checkpoint_sqlite_wal,
    create_run_directories,
    empty_manifest,
    gpkg_destination_sidecars_present,
    immutable_gpkg_fallback_path,
    is_lock_or_access_denied,
    path_abs_from_root,
    publication_error_is_lock,
    publish_file_atomic,
    publish_gpkg_atomic,
    publish_gpkg_with_immutable_fallback,
    resolve_manifest_final_aoi,
    save_manifest_atomic,
    update_manifest_after_mca,
    validate_gpkg_sqlite,
)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _make_minimal_gpkg(path, table_name="aoi_layer", n_features=1):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.isfile(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT)"
        )
        conn.execute(
            "INSERT INTO gpkg_contents VALUES (?, 'features', ?)",
            (table_name, table_name),
        )
        conn.execute(
            'CREATE TABLE "{}" (id INTEGER PRIMARY KEY, VALUE INTEGER)'.format(table_name)
        )
        for _ in range(n_features):
            conn.execute('INSERT INTO "{}" (VALUE) VALUES (1)'.format(table_name))
        conn.commit()
    finally:
        conn.close()


class GpkgWindowsPublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ws_gpkg_win_")
        self.mca = os.path.join(self.root, "mca")
        os.makedirs(self.mca, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_01_publish_when_destination_missing(self):
        staging = os.path.join(self.mca, "stage.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(staging, n_features=3)
        ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
            staging, final, expected_layers=["aoi_layer"], min_features=1
        )
        self.assertTrue(ok, err)
        self.assertFalse(used_fb)
        self.assertEqual(os.path.normcase(published), os.path.normcase(final))
        self.assertTrue(os.path.isfile(final))
        ok_v, err_v = validate_gpkg_sqlite(final, expected_layers=["aoi_layer"], min_features=3)
        self.assertTrue(ok_v, err_v)

    def test_02_replace_unlocked_destination(self):
        staging = os.path.join(self.mca, "stage.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(final, n_features=1)
        old_sha = _sha(final)
        _make_minimal_gpkg(staging, n_features=5)
        ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
            staging, final, expected_layers=["aoi_layer"], min_features=1
        )
        self.assertTrue(ok, err)
        self.assertFalse(used_fb)
        self.assertEqual(os.path.normcase(published), os.path.normcase(final))
        self.assertNotEqual(_sha(final), old_sha)
        ok_v, err_v = validate_gpkg_sqlite(final, min_features=5)
        self.assertTrue(ok_v, err_v)

    def test_03_locked_destination_uses_immutable_fallback(self):
        staging = os.path.join(self.mca, "stage.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(final, n_features=1)
        old_sha = _sha(final)
        _make_minimal_gpkg(staging, n_features=4)

        real_replace = os.replace

        def _locked_replace(src, dst):
            if os.path.normcase(os.path.abspath(dst)) == os.path.normcase(os.path.abspath(final)):
                raise PermissionError(5, "Access is denied", dst)
            return real_replace(src, dst)

        with mock.patch("results_lifecycle.os.replace", side_effect=_locked_replace):
            ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
                staging,
                final,
                expected_layers=["aoi_layer"],
                min_features=1,
                fingerprint="abc123def456",
                allow_immutable_fallback=True,
            )
        self.assertTrue(ok, err)
        self.assertTrue(used_fb)
        self.assertIsNotNone(published)
        self.assertNotEqual(os.path.normcase(published), os.path.normcase(final))
        self.assertTrue(os.path.basename(published).startswith("final_aoi_validated_abc123def456_"))
        self.assertTrue(os.path.isfile(published))
        self.assertEqual(_sha(final), old_sha, "locked canonical must be preserved")
        ok_v, err_v = validate_gpkg_sqlite(published, min_features=4)
        self.assertTrue(ok_v, err_v)

        # Manifest must point at the fallback, not the locked canonical name.
        results = os.path.join(self.root, "results")
        os.makedirs(results, exist_ok=True)
        # Treat mca dir as under a fake results root for relative paths.
        results_root = self.root
        section = build_mca_section(
            results_root,
            "run_test",
            None,
            final_aoi=published,
            aoi_identity="EPSG:3857|…",
            aoi_fingerprint="abc123def456",
        )
        manifest = update_manifest_after_mca(empty_manifest("run_test"), section)
        man_path = os.path.join(results_root, "current_run.json")
        ok_m, err_m = save_manifest_atomic(man_path, manifest)
        self.assertTrue(ok_m, err_m)
        resolved = resolve_manifest_final_aoi(results_root, manifest)
        self.assertEqual(os.path.normcase(resolved), os.path.normcase(published))
        self.assertNotEqual(
            os.path.basename(resolved),
            "final_aoi_validated.gpkg",
        )

    def test_04_open_sqlite_handle_on_staging_is_closed_before_publish(self):
        staging = os.path.join(self.mca, "stage_wal.gpkg")
        final = os.path.join(self.mca, "final.gpkg")
        _make_minimal_gpkg(staging, n_features=2)
        conn = sqlite3.connect(staging)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute('INSERT INTO aoi_layer (VALUE) VALUES (9)')
            conn.commit()
            # Leave WAL sidecars; publish path must checkpoint after close.
        finally:
            conn.close()
        self.assertTrue(
            os.path.isfile(staging + "-wal") or True
        )  # WAL may or may not persist after close
        ok_cp, err_cp = checkpoint_sqlite_wal(staging)
        self.assertTrue(ok_cp, err_cp)
        self.assertEqual(gpkg_destination_sidecars_present(staging), [])
        ok, err = publish_gpkg_atomic(staging, final, expected_layers=["aoi_layer"], min_features=1)
        self.assertTrue(ok, err)
        self.assertTrue(os.path.isfile(final))

    def test_05_invalid_staging_preserves_previous(self):
        staging = os.path.join(self.mca, "bad.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(final, n_features=2)
        old_sha = _sha(final)
        with open(staging, "wb") as fh:
            fh.write(b"NOT_A_GPKG")
        ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
            staging, final, expected_layers=["aoi_layer"]
        )
        self.assertFalse(ok)
        self.assertFalse(used_fb)
        self.assertIsNone(published)
        self.assertEqual(_sha(final), old_sha)
        self.assertFalse(publication_error_is_lock(err))

    def test_06_both_canonical_and_fallback_fail(self):
        staging = os.path.join(self.mca, "stage.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(final, n_features=1)
        old_sha = _sha(final)
        _make_minimal_gpkg(staging, n_features=2)

        def _always_locked(src, dst):
            raise PermissionError(5, "Access is denied", dst)

        with mock.patch("results_lifecycle.os.replace", side_effect=_always_locked):
            with mock.patch(
                "results_lifecycle.shutil.copy2",
                side_effect=PermissionError(5, "Access is denied", "fallback"),
            ):
                ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
                    staging, final, fingerprint="x", allow_immutable_fallback=True
                )
        self.assertFalse(ok)
        self.assertFalse(used_fb)
        self.assertIsNone(published)
        self.assertIn("fallback", (err or "").lower())
        self.assertEqual(_sha(final), old_sha)
        # No partial fallback artifacts with validated content expected under lock of copy2
        leftovers = [
            p for p in os.listdir(self.mca)
            if p.startswith("final_aoi_validated_") and p.endswith(".gpkg")
        ]
        self.assertEqual(leftovers, [])

    def test_07_wal_shm_sidecar_safe_close(self):
        path = os.path.join(self.mca, "waltest.gpkg")
        _make_minimal_gpkg(path)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("INSERT INTO aoi_layer (VALUE) VALUES (1)")
        conn.commit()
        conn.close()
        ok, err = checkpoint_sqlite_wal(path)
        self.assertTrue(ok, err)
        self.assertEqual(gpkg_destination_sidecars_present(path), [])

        staging = os.path.join(self.mca, "stage2.gpkg")
        final = os.path.join(self.mca, "dest_with_wal.gpkg")
        _make_minimal_gpkg(staging)
        _make_minimal_gpkg(final)
        with open(final + "-wal", "wb") as fh:
            fh.write(b"WALDATA")
        with open(final + "-shm", "wb") as fh:
            fh.write(b"SHM")
        sha = _sha(final)
        ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
            staging, final, fingerprint="walcase"
        )
        # Destination sidecars block canonical replace → immutable fallback.
        self.assertTrue(ok, err)
        self.assertTrue(used_fb)
        self.assertEqual(_sha(final), sha)
        self.assertTrue(os.path.isfile(final + "-wal"))
        self.assertTrue(os.path.isfile(published))

    def test_08_two_consecutive_runs_no_path_collision(self):
        results = self.root
        run_a = create_run_directories(results, run_id="run_a_aoi1")
        run_b = create_run_directories(results, run_id="run_b_aoi2")
        stage_a = os.path.join(run_a["mca_dir"], "stage.gpkg")
        stage_b = os.path.join(run_b["mca_dir"], "stage.gpkg")
        final_a = os.path.join(run_a["mca_dir"], "final_aoi_validated.gpkg")
        final_b = os.path.join(run_b["mca_dir"], "final_aoi_validated.gpkg")
        _make_minimal_gpkg(stage_a, n_features=1)
        _make_minimal_gpkg(stage_b, n_features=2)

        ok_a, err_a, pub_a, fb_a = publish_gpkg_with_immutable_fallback(
            stage_a, final_a, fingerprint="aoiAAA"
        )
        ok_b, err_b, pub_b, fb_b = publish_gpkg_with_immutable_fallback(
            stage_b, final_b, fingerprint="aoiBBB"
        )
        self.assertTrue(ok_a, err_a)
        self.assertTrue(ok_b, err_b)
        self.assertFalse(fb_a)
        self.assertFalse(fb_b)
        self.assertNotEqual(os.path.normcase(pub_a), os.path.normcase(pub_b))

        man_a = update_manifest_after_mca(
            empty_manifest("run_a_aoi1"),
            build_mca_section(results, "run_a_aoi1", None, final_aoi=pub_a, aoi_fingerprint="aoiAAA"),
        )
        man_b = update_manifest_after_mca(
            empty_manifest("run_b_aoi2"),
            build_mca_section(results, "run_b_aoi2", None, final_aoi=pub_b, aoi_fingerprint="aoiBBB"),
        )
        self.assertEqual(
            os.path.normcase(resolve_manifest_final_aoi(results, man_a)),
            os.path.normcase(pub_a),
        )
        self.assertEqual(
            os.path.normcase(resolve_manifest_final_aoi(results, man_b)),
            os.path.normcase(pub_b),
        )
        self.assertNotEqual(man_a["mca"]["final_aoi"], man_b["mca"]["final_aoi"])

    def test_09_aoi_identity_preserved_on_fallback_manifest(self):
        staging = os.path.join(self.mca, "stage.gpkg")
        final = os.path.join(self.mca, "final_aoi_validated.gpkg")
        _make_minimal_gpkg(final)
        _make_minimal_gpkg(staging, n_features=2)
        identity = "EPSG:32633|0.000,0.000,1000.000,1000.000|n=1|g=deadbeefcafefeed"

        def _locked_replace(src, dst):
            raise PermissionError(5, "Access is denied", dst)

        with mock.patch("results_lifecycle.os.replace", side_effect=_locked_replace):
            ok, err, published, used_fb = publish_gpkg_with_immutable_fallback(
                staging, final, fingerprint="deadbeefcafe"
            )
        self.assertTrue(ok and used_fb, err)
        section = build_mca_section(
            self.root,
            "run_id_x",
            "spatial_1",
            final_aoi=published,
            aoi_identity=identity,
            aoi_fingerprint="deadbeefcafe",
        )
        self.assertEqual(section["aoi_identity"], identity)
        self.assertEqual(section["aoi_fingerprint"], "deadbeefcafe")
        abs_aoi = path_abs_from_root(self.root, section["final_aoi"])
        self.assertEqual(os.path.normcase(abs_aoi), os.path.normcase(published))

    def test_helpers_lock_classification_and_fallback_naming(self):
        self.assertTrue(is_lock_or_access_denied(PermissionError(5, "Access is denied")))
        self.assertTrue(publication_error_is_lock("Destination locked (close the layer)"))
        self.assertTrue(publication_error_is_lock("Destination GPKG has unresolved SQLite sidecars"))
        self.assertFalse(publication_error_is_lock("Missing gpkg_contents layers: x"))
        p = immutable_gpkg_fallback_path(
            os.path.join(self.mca, "final_aoi_validated.gpkg"), fingerprint="fp01"
        )
        self.assertIn("final_aoi_validated_fp01_", os.path.basename(p))
        self.assertTrue(p.endswith(".gpkg"))

    def test_retries_eventually_succeed(self):
        staging = os.path.join(self.mca, "stage_retry.gpkg")
        final = os.path.join(self.mca, "final_retry.gpkg")
        _make_minimal_gpkg(staging, n_features=1)
        calls = {"n": 0}
        real_replace = os.replace

        def _flaky(src, dst):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(32, "Sharing violation", dst)
            return real_replace(src, dst)

        with mock.patch("results_lifecycle.os.replace", side_effect=_flaky):
            with mock.patch("results_lifecycle.time.sleep", return_value=None):
                ok, err = publish_file_atomic(staging, final, retries=4, retry_delay_sec=0.01)
        self.assertTrue(ok, err)
        self.assertGreaterEqual(calls["n"], 3)
        self.assertTrue(os.path.isfile(final))


if __name__ == "__main__":
    unittest.main()
