# -*- coding: utf-8 -*-
"""Shared MCA class-break scheme (pure helpers + source contracts)."""
from __future__ import annotations

import os
import unittest


def _equal_interval_breaks(min_score, max_score, class_count=6):
    """Mirror WindSuitability._mca_equal_interval_breaks for headless tests."""
    if class_count < 1:
        return [min_score, max_score]
    if max_score <= min_score:
        upper = min_score + 1e-9
        return [min_score] + [upper] * class_count
    span = max_score - min_score
    return [min_score + span * (i / float(class_count)) for i in range(class_count + 1)]


class SharedClassBreakTests(unittest.TestCase):
    def test_equal_interval_six_classes_stable(self):
        breaks = _equal_interval_breaks(0.2003, 0.9635, 6)
        self.assertEqual(len(breaks), 7)
        self.assertAlmostEqual(breaks[0], 0.2003, places=6)
        self.assertAlmostEqual(breaks[-1], 0.9635, places=6)
        spans = [breaks[i + 1] - breaks[i] for i in range(6)]
        for s in spans[1:]:
            self.assertAlmostEqual(s, spans[0], places=6)

    def test_independent_layer_minmax_explains_legacy_drift(self):
        # Historical bug: raster and vector each computed equal-interval from their
        # own slightly different min/max → ~0.0001–0.0003 legend drift.
        br_shared_a = _equal_interval_breaks(0.2003, 0.9635, 6)
        br_shared_b = _equal_interval_breaks(0.2003, 0.9635, 6)
        self.assertEqual(br_shared_a, br_shared_b)
        # Independent populations (different max) change internal 4-dp break labels.
        br_clip = _equal_interval_breaks(0.2003, 0.9635, 6)
        br_raster_pop = _equal_interval_breaks(0.2003, 0.9653, 6)
        self.assertNotEqual(
            ["{:.4f}".format(x) for x in br_clip[1:6]],
            ["{:.4f}".format(x) for x in br_raster_pop[1:6]],
        )

    def test_source_contracts(self):
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        with open(os.path.join(root, "wind_suitability_dialog_base.ui"), encoding="utf-8") as fh:
            ui = fh.read()
        self.assertNotIn("Export MCA score GeoTIFF", ui)
        self.assertIn("Save writes the MCA Suitability Map and a short Excel report", ui)
        self.assertIn("Export MCA CSV reports (optional)", ui)
        with open(os.path.join(root, "wind_suitability.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("_store_mca_shared_class_breaks", src)
        self.assertIn("_get_mca_shared_class_breaks", src)
        self.assertIn("[MCA-EXPORT-PERF]", src)
        self.assertIn("reusing current-run", src)
        self.assertIn("use_shared_breaks=True", src)
        self.assertIn("_set_project_layers_visible_by_name", src)


if __name__ == "__main__":
    unittest.main()
