"""Offline unit tests for Gemini–MCP Supervisor safety helpers."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.supervisor import (
    READ_ONLY_TOOL_NAMES,
    filter_read_only_tools,
    filter_supervisor_tools,
    AUTOMATION_ASSISTANCE_TOOL_NAMES,
    TEST_CASE_PROPOSAL_TOOL_NAMES,
    WORKFLOW_TOOL_NAMES,
    validate_tool_arguments,
    extract_explicit_test_ids,
    validate_current_request_tool_intent,
)


class SupervisorSafetyTests(unittest.TestCase):
    def test_execution_tool_is_not_exposed(self):
        tools = [
            {"name": "read_test_catalog", "description": "Read catalog", "inputSchema": {}},
            {"name": "run_test_suite", "description": "Execute tests", "inputSchema": {}},
        ]
        filtered = filter_read_only_tools(tools)
        self.assertEqual([tool["name"] for tool in filtered], ["read_test_catalog"])
        self.assertNotIn("run_test_suite", READ_ONLY_TOOL_NAMES)


    def test_supervisor_exposes_safe_automation_assistance_but_not_execution(self):
        names = [
            "read_test_catalog",
            "get_automation_framework_structure",
            "generate_test_script_proposal",
            "get_generated_script_proposal",
            "validate_generated_script",
            "get_script_validation_result",
            "generate_test_case_proposals",
            "get_test_case_proposal",
            "generate_test_script_proposals",
            "create_qa_workflow",
            "get_qa_workflow",
            "list_qa_workflows",
            "get_qa_workflow_traceability",
            "sync_qa_workflow",
            "run_test_suite",
        ]
        filtered = filter_supervisor_tools([{"name": name} for name in names])
        exposed = {tool["name"] for tool in filtered}
        self.assertTrue(AUTOMATION_ASSISTANCE_TOOL_NAMES.issubset(exposed))
        self.assertTrue(WORKFLOW_TOOL_NAMES.issubset(exposed))
        self.assertIn("read_test_catalog", exposed)
        self.assertNotIn("run_test_suite", exposed)

    def test_required_argument_is_enforced(self):
        schema = {
            "name": "get_test_case",
            "inputSchema": {
                "type": "object",
                "properties": {"test_id": {"type": "string"}},
                "required": ["test_id"],
            },
        }
        with self.assertRaisesRegex(ValueError, "Missing required"):
            validate_tool_arguments(schema, {})

    def test_unknown_argument_is_rejected(self):
        schema = {
            "name": "get_test_case",
            "inputSchema": {
                "type": "object",
                "properties": {"test_id": {"type": "string"}},
                "required": ["test_id"],
            },
        }
        with self.assertRaisesRegex(ValueError, "Unknown argument"):
            validate_tool_arguments(schema, {"test_id": "UI001", "path": "/"})

    def test_wrong_argument_type_is_rejected(self):
        schema = {
            "name": "search_framework_knowledge",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer"},
                },
                "required": ["query"],
            },
        }
        with self.assertRaisesRegex(ValueError, "must have type integer"):
            validate_tool_arguments(schema, {"query": "Playwright", "top_k": "2"})


    def test_function_call_wrapper_shape_is_supported(self):
        class NestedCall:
            name = "get_test_case"
            args = {"test_id": "UI001"}

        class WrappedCall:
            name = "get_test_case"
            args = None
            function_call = NestedCall()

        from agents.supervisor import GeminiMCPsupervisor

        name, args = GeminiMCPsupervisor._read_function_call(WrappedCall())
        self.assertEqual(name, "get_test_case")
        self.assertEqual(args, {"test_id": "UI001"})

    def test_test_case_and_script_proposal_tools_are_separate(self):
        self.assertIn("generate_test_case_proposals", TEST_CASE_PROPOSAL_TOOL_NAMES)
        self.assertIn("generate_test_script_proposals", AUTOMATION_ASSISTANCE_TOOL_NAMES)

    def test_script_generation_is_blocked_for_test_case_request(self):
        with self.assertRaisesRegex(PermissionError, "test-case scenarios"):
            validate_current_request_tool_intent(
                "Generate 4 test cases for product sorting.",
                "generate_test_script_proposals",
                {"test_ids": ["UI012", "UI013"]},
            )

    def test_case_request_routes_to_test_case_proposals(self):
        validate_current_request_tool_intent(
            "Generate 3,4 cases for product functionality.",
            "generate_test_case_proposals",
            {"feature": "Product functionality", "layer": "both", "count": 4},
        )

    def test_batch_script_ids_must_match_the_current_user_request(self):
        with self.assertRaisesRegex(PermissionError, "requested test IDs"):
            validate_current_request_tool_intent(
                "Generate scripts for UI012 through UI015.",
                "generate_test_script_proposals",
                {"test_ids": ["UI012", "UI013", "UI014", "UI016"]},
            )

    def test_test_case_request_can_explicitly_exclude_script_generation(self):
        # A negative mention of scripts must not change the request into script generation.
        validate_current_request_tool_intent(
            "Generate three UI test case proposals for product sorting. Do not generate automation scripts.",
            "generate_test_case_proposals",
            {"feature": "product sorting", "layer": "ui", "count": 3},
        )

    def test_explicit_single_test_id_cannot_be_silently_changed(self):
        with self.assertRaisesRegex(PermissionError, "explicitly identifies"):
            validate_current_request_tool_intent(
                "Generate an automation proposal exclusively for UI001.",
                "generate_test_script_proposal",
                {"test_id": "UI011"},
            )

    def test_negated_test_ids_are_not_treated_as_requested_ids(self):
        self.assertEqual(
            extract_explicit_test_ids(
                "Generate an automation proposal exclusively for UI001. Do not generate UI011."
            ),
            ["UI001"],
        )

    def test_explicit_test_id_range_is_expanded_for_batch(self):
        self.assertEqual(
            extract_explicit_test_ids("Generate scripts for UI012 through UI015."),
            ["UI012", "UI013", "UI014", "UI015"],
        )

    def test_batch_arguments_must_contain_strings(self):
        schema = {
            "inputSchema": {
                "type": "object",
                "properties": {"test_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 5}},
                "required": ["test_ids"],
            }
        }
        with self.assertRaisesRegex(ValueError, "Every item"):
            validate_tool_arguments(schema, {"test_ids": ["UI001", 12]})

    def test_explicit_workflow_id_cannot_be_silently_changed(self):
        workflow_id = "QA-WF-20261224-A1B2C3"
        with self.assertRaisesRegex(PermissionError, "explicitly identifies workflow"):
            validate_current_request_tool_intent(
                f"Show workflow {workflow_id} status.",
                "get_qa_workflow",
                {"workflow_id": "QA-WF-20261224-FFFFFF"},
            )

    def test_explicit_workflow_id_is_forwarded_to_script_proposal(self):
        workflow_id = "QA-WF-20261224-A1B2C3"
        validate_current_request_tool_intent(
            f"Generate a script proposal for UI012 and attach it to workflow {workflow_id}.",
            "generate_test_script_proposal",
            {"test_id": "UI012", "workflow_id": workflow_id},
        )

    def test_valid_arguments_are_accepted(self):
        schema = {
            "name": "search_framework_knowledge",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer"},
                },
                "required": ["query"],
            },
        }
        validate_tool_arguments(schema, {"query": "Playwright", "top_k": 2})


if __name__ == "__main__":
    unittest.main(verbosity=2)
