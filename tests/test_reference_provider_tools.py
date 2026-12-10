from __future__ import annotations

import copy
import unittest

from memory_api.capability_surface import load_capability_surface
from reference.provider_tools import (
    ProviderToolContractError,
    TOOL_DESCRIPTION_VERSION,
    provider_tool_definitions,
)


class ReferenceProviderToolTests(unittest.TestCase):
    def test_definitions_are_exact_three_stable_lifecycle_tools(self) -> None:
        definitions = provider_tool_definitions()
        self.assertEqual(
            [item["operation"] for item in definitions],
            ["memory.begin_turn", "memory.commit_turn", "memory.flush_session"],
        )
        self.assertEqual(
            [item["name"] for item in definitions],
            ["proofmem_begin_turn", "proofmem_commit_turn", "proofmem_flush_session"],
        )
        self.assertTrue(all(item["contract_version"] == TOOL_DESCRIPTION_VERSION for item in definitions))
        self.assertEqual([item["mode"] for item in definitions], ["read", "write", "write"])

    def test_schemas_preserve_manifest_arguments_and_fail_closed_on_extra_fields(self) -> None:
        begin, commit, flush = provider_tool_definitions()
        self.assertEqual(begin["input_schema"]["required"], ["intent", "request_id", "scope"])
        self.assertEqual(begin["input_schema"]["properties"]["scope"], {"type": "object"})
        self.assertEqual(commit["input_schema"]["properties"]["candidates"], {"type": "array"})
        self.assertEqual(flush["input_schema"]["properties"]["decisions"], {"type": "array"})
        self.assertTrue(all(item["input_schema"]["additionalProperties"] is False for item in (begin, commit, flush)))
        self.assertNotIn("owner_agent_id", begin["input_schema"]["properties"])
        self.assertNotIn("database_path", begin["input_schema"]["properties"])

    def test_descriptions_preserve_proactive_read_and_conservative_write_boundary(self) -> None:
        begin, commit, flush = provider_tool_definitions()
        self.assertIn("proactively", begin["description"])
        self.assertIn("read-only", begin["description"])
        self.assertIn("explicit host-selected", commit["description"])
        self.assertIn("Never submit the full conversation", commit["description"])
        self.assertIn("explicit bounded continuation handoff", flush["description"])
        self.assertIn("Do not silently ingest messages", flush["description"])

    def test_manifest_default_surface_drift_is_rejected(self) -> None:
        surface = copy.deepcopy(load_capability_surface())
        surface["default_agent_operations"].append("memory.search_context")
        with self.assertRaisesRegex(ProviderToolContractError, "exact lifecycle-v1 operation trio"):
            provider_tool_definitions(surface)

    def test_missing_or_unstable_default_operation_is_rejected(self) -> None:
        surface = copy.deepcopy(load_capability_surface())
        surface["operations"] = [
            item for item in surface["operations"] if item.get("name") != "memory.commit_turn"
        ]
        with self.assertRaisesRegex(ProviderToolContractError, "missing capability operation"):
            provider_tool_definitions(surface)

        surface = copy.deepcopy(load_capability_surface())
        for item in surface["operations"]:
            if item.get("name") == "memory.commit_turn":
                item["stability"] = "provisional"
        with self.assertRaisesRegex(ProviderToolContractError, "must be stable"):
            provider_tool_definitions(surface)

    def test_unknown_manifest_type_is_rejected_instead_of_guessed(self) -> None:
        surface = copy.deepcopy(load_capability_surface())
        for item in surface["operations"]:
            if item.get("name") == "memory.begin_turn":
                item["args"]["optional"]["budget"] = "map"
        with self.assertRaisesRegex(ProviderToolContractError, "unsupported JSON type"):
            provider_tool_definitions(surface)


if __name__ == "__main__":
    unittest.main()
