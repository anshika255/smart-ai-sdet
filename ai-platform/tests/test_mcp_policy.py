import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.policy import ensure_tool_allowed, ensure_execution_approved, audit_tool_call, ensure_demo_targets


class MCPPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir()
        (self.root / "artifacts").mkdir()
        (self.root / "config" / "ai-policy.json").write_text(json.dumps({
            "allowedTools": [
                "read_requirements",
                "get_automation_framework_structure",
                "generate_test_script_proposal",
                "get_generated_script_proposal",
                "validate_generated_script",
                "get_script_validation_result",
                "generate_test_case_proposals",
                "get_test_case_proposal",
                "generate_test_script_proposals",
                "run_test_suite",
                "create_qa_workflow",
                "get_qa_workflow",
                "list_qa_workflows",
                "get_qa_workflow_traceability",
                "sync_qa_workflow",
            ],
            "requireHumanApprovalForExecution": True,
            "executionApprovalPhrase": "APPROVE_TEST_EXECUTION"
        }))

    def tearDown(self):
        self.temp.cleanup()

    def test_allowed_tool_passes(self):
        self.assertIn("read_requirements", ensure_tool_allowed(self.root, "read_requirements")["allowedTools"])

    def test_safe_automation_proposal_tool_is_allowlisted(self):
        allowed = ensure_tool_allowed(self.root, "generate_test_script_proposal")
        self.assertIn("generate_test_script_proposal", allowed["allowedTools"])

    def test_new_proposal_tools_are_allowlisted(self):
        for tool_name in (
            "generate_test_case_proposals",
            "get_test_case_proposal",
            "generate_test_script_proposals",
        ):
            self.assertIn(tool_name, ensure_tool_allowed(self.root, tool_name)["allowedTools"])

    def test_workflow_tools_are_allowlisted(self):
        for tool_name in (
            "create_qa_workflow",
            "get_qa_workflow",
            "list_qa_workflows",
            "get_qa_workflow_traceability",
            "sync_qa_workflow",
        ):
            self.assertIn(tool_name, ensure_tool_allowed(self.root, tool_name)["allowedTools"])

    def test_unlisted_tool_is_blocked(self):
        with self.assertRaises(PermissionError):
            ensure_tool_allowed(self.root, "delete_everything")

    def test_execution_requires_server_side_token(self):
        with patch.dict(os.environ, {"MCP_EXECUTION_APPROVAL_TOKEN": "one-time-secret"}):
            with self.assertRaises(PermissionError):
                ensure_execution_approved(self.root, "")
            ensure_execution_approved(self.root, "one-time-secret")
            with self.assertRaises(PermissionError):
                ensure_execution_approved(self.root, "wrong-token")
        with patch.dict(os.environ, {"MCP_EXECUTION_APPROVAL_TOKEN": ""}):
            with self.assertRaises(PermissionError):
                ensure_execution_approved(self.root, "one-time-secret")


    def test_unknown_target_host_is_blocked(self):
        (self.root / "config" / "environments.json").write_text(json.dumps({
            "local": {"uiBaseUrl": "https://example.com", "apiBaseUrl": "https://dummyjson.com"}
        }))
        policy = {"allowedTargetHosts": ["dummyjson.com"], "allowProductionTargets": False}
        with patch.dict(os.environ, {"TEST_ENV": "local", "UI_BASE_URL": "", "API_BASE_URL": ""}, clear=False):
            with self.assertRaises(PermissionError):
                ensure_demo_targets(self.root, policy, suite="all")

    def test_audit_redacts_secret_like_arguments(self):
        audit_tool_call(self.root, "sample", {"password": "do-not-log", "suite": "ui"}, "success")
        line = (self.root / "artifacts" / "mcp-audit.jsonl").read_text()
        self.assertNotIn("do-not-log", line)
        self.assertIn('"suite": "ui"', line)


if __name__ == "__main__":
    unittest.main()
