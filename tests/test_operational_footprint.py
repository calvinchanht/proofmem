from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_operational_footprint import normalized_text_bytes, validate
REPORT = ROOT / "evals" / "operational_footprint_v1.json"

class OperationalFootprintTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = json.loads(REPORT.read_text(encoding="utf-8"))

    def test_receipt_validates(self) -> None:
        self.assertEqual({"ota_memory":0,"graphiti_oss":7,"mem0_oss":8,"letta_oss":69}, validate()["comparison"]["mandatory_direct_dependency_counts"])

    def test_narrow_claim_only(self) -> None:
        c=self.report["comparison"]
        self.assertTrue(c["comparative_small_mandatory_distribution_surface_supported"])
        self.assertFalse(c["universal_operational_cost_edge_supported"])
        self.assertFalse(c["universal_product_quality_edge_supported"])

    def test_backend_caveats_are_retained(self) -> None:
        s=self.report["default_surface_caveats"]
        self.assertTrue(s["mem0_oss"]["default_vector_store_can_be_embedded_local"])
        self.assertTrue(s["graphiti_oss"]["graph_uri_required_without_custom_driver"])
        self.assertTrue(s["letta_oss"]["local_storage_modes_include_sqlite"])

    def test_pyproject_identity_is_newline_portable(self) -> None:
        self.assertEqual(b"a\nb\n", normalized_text_bytes(b"a\r\nb\r\n"))
        self.assertEqual(b"a\nb\n", normalized_text_bytes(b"a\rb\r"))

    def test_reverification_triggers_are_explicit(self) -> None:
        self.assertEqual(3, len(self.report["reverify_when"]))

if __name__ == "__main__": unittest.main()
