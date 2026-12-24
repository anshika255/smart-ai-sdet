"""Tests for the pipeline-level static validation stage."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.static_validation import (
    PROPOSAL_RELATIVE_PATH,
    SUMMARY_RELATIVE_PATH,
    run_static_validation,
)
import pipeline as pipeline_module


class StaticValidationStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "artifacts").mkdir()
        (self.root / "test-data").mkdir()
        (self.root / "config").mkdir()
        (self.root / "package.json").write_text(
            json.dumps({"scripts": {"typecheck": "tsc --noEmit"}}), encoding="utf-8"
        )
        (self.root / "tsconfig.json").write_text("{}", encoding="utf-8")
        (self.root / "test-data" / "test-catalog.json").write_text(
            json.dumps({"ui": [{"id": "UI001", "title": "Login with valid standard user", "layer": "ui"}], "api": []}),
            encoding="utf-8",
        )
        (self.root / "config" / "environments.json").write_text(
            json.dumps({"demo": {"uiBaseUrl": "https://www.saucedemo.com", "apiBaseUrl": "https://dummyjson.com"}}),
            encoding="utf-8",
        )
        self.proposal_path = self.root / PROPOSAL_RELATIVE_PATH
        self.proposal_path.write_text(
            "import { test, expect, login } from './fixtures';\n"
            "test('UI001 - Login with valid standard user', async ({ page }) => {\n"
            "  await login(page);\n"
            "  await expect(page).toHaveURL(/inventory.html/);\n"
            "});\n",
            encoding="utf-8",
        )
        self.cases = {
            "ui": [{"id": "UI001", "title": "Login with valid standard user", "layer": "ui"}],
            "api": [],
        }
        self.manifest = {"proposalFile": PROPOSAL_RELATIVE_PATH.as_posix(), "scriptFiles": {"ui": "ui-tests/ui.spec.ts", "api": "api-tests/api.spec.ts"}}
        self.passing_proposal_result = {
            "testId": "UI001",
            "status": "STATIC_CHECKS_PASSED",
            "checks": {"typescript_syntax_check": True},
            "blockingReasons": [],
            "reviewReasons": [],
            "humanReviewRequired": True,
            "executionPerformed": False,
        }

    def tearDown(self):
        self.temp.cleanup()

    @patch("agents.static_validation._typecheck_project_with_virtual_proposal")
    @patch("agents.static_validation.validate_proposal_source")
    def test_successful_static_validation_writes_a_summary(self, validate_source, typecheck):
        validate_source.return_value = self.passing_proposal_result
        typecheck.return_value = {"status": "PASS", "message": "virtual proposal typecheck passed"}

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "STATIC_CHECKS_PASSED")
        self.assertEqual(result["testId"], "UI001")
        self.assertFalse(result["executionPerformed"])
        self.assertFalse(result["proposalExecuted"])
        self.assertFalse(result["maintainedSourcesModified"])
        self.assertFalse(result["executionGateApplied"])
        self.assertTrue((self.root / SUMMARY_RELATIVE_PATH).is_file())
        saved = json.loads((self.root / SUMMARY_RELATIVE_PATH).read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "STATIC_CHECKS_PASSED")
        validate_source.assert_called_once()
        self.assertEqual(validate_source.call_args.args[1], "UI001")

    @patch("agents.static_validation._typecheck_project_with_virtual_proposal")
    @patch("agents.static_validation.validate_proposal_source")
    def test_review_required_proposal_remains_non_executable(self, validate_source, typecheck):
        review_result = dict(self.passing_proposal_result)
        review_result["status"] = "REVIEW_REQUIRED"
        review_result["reviewReasons"] = ["UI title requires review."]
        validate_source.return_value = review_result
        typecheck.return_value = {"status": "PASS"}

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertIn("UI title requires review.", result["reviewReasons"])
        self.assertFalse(result["proposalExecuted"])

    @patch("agents.static_validation._typecheck_project_with_virtual_proposal")
    @patch("agents.static_validation.validate_proposal_source")
    def test_blocked_proposal_is_reported_as_blocked(self, validate_source, typecheck):
        blocked = dict(self.passing_proposal_result)
        blocked["status"] = "BLOCKED"
        blocked["blockingReasons"] = ["Unapproved host."]
        validate_source.return_value = blocked
        typecheck.return_value = {"status": "PASS"}

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Unapproved host.", result["blockingReasons"])

    @patch("agents.static_validation._typecheck_project_with_virtual_proposal")
    @patch("agents.static_validation.validate_proposal_source")
    def test_project_typecheck_failure_blocks_stage(self, validate_source, typecheck):
        validate_source.return_value = self.passing_proposal_result
        typecheck.return_value = {"status": "FAIL", "diagnostics": [{"message": "Type error"}]}

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("The maintained TypeScript project and in-memory proposal typecheck failed.", result["blockingReasons"])

    @patch("agents.static_validation._typecheck_project_with_virtual_proposal")
    @patch("agents.static_validation.validate_proposal_source")
    def test_unavailable_project_typecheck_requires_human_review(self, validate_source, typecheck):
        validate_source.return_value = self.passing_proposal_result
        typecheck.return_value = {"status": "NOT_AVAILABLE", "message": "TypeScript dependencies missing"}

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertTrue(any("TypeScript project/proposal typecheck was unavailable" in item for item in result["reviewReasons"]))

    def test_invalid_manifest_path_is_blocked(self):
        bad_manifest = {"proposalFile": "../../ui-tests/ui.spec.ts"}

        result = run_static_validation(self.cases, bad_manifest, self.root)

        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["maintainedSourcesModified"])

    def test_missing_proposal_is_not_available(self):
        self.proposal_path.unlink()

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertTrue(any("proposal file was not found" in item for item in result["reviewReasons"]))

    def test_proposal_size_limit_is_enforced(self):
        self.proposal_path.write_text("x" * 100_001, encoding="utf-8")

        result = run_static_validation(self.cases, self.manifest, self.root)

        self.assertEqual(result["status"], "BLOCKED")
        self.assertTrue(any("validation limit" in item for item in result["blockingReasons"]))

    def test_missing_ui_case_is_reported_without_validation(self):
        result = run_static_validation({"ui": [], "api": []}, self.manifest, self.root)

        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertIsNone(result["testId"])

    def test_pipeline_no_execute_includes_static_validation_stage(self):
        static_result = {
            "stage": "STATIC_VALIDATION",
            "status": "REVIEW_REQUIRED",
            "executionPerformed": False,
            "proposalExecuted": False,
        }
        cases = {"ui": [{"id": "UI001", "title": "Login with valid standard user"}], "api": []}
        manifest = {"proposalFile": PROPOSAL_RELATIVE_PATH.as_posix()}

        with (
            patch.object(pipeline_module, "ROOT", self.root),
            patch.object(pipeline_module, "LLM", return_value=SimpleNamespace(enabled=False)),
            patch.object(pipeline_module, "RequirementAgent") as requirement_agent,
            patch.object(pipeline_module, "ScopeAgent") as scope_agent,
            patch.object(pipeline_module, "TestGenerationAgent") as generation_agent,
            patch.object(pipeline_module, "TestReviewAgent") as review_agent,
            patch.object(pipeline_module, "ScriptGenerationAgent") as script_agent,
            patch.object(pipeline_module, "run_static_validation", return_value=static_result) as static_stage,
        ):
            requirement_agent.return_value.run.return_value = {"feature": "demo"}
            scope_agent.return_value.run.return_value = {"inScope": {"total": 1}}
            generation_agent.return_value.run.return_value = cases
            review_agent.return_value.run.return_value = {"status": "PASS"}
            script_agent.return_value.run.return_value = manifest

            result = pipeline_module.run_pipeline(requirement="test requirement", execute=False)

        self.assertEqual(result["staticValidation"]["status"], "REVIEW_REQUIRED")
        self.assertEqual(result["execution"]["status"], "NOT_RUN")
        static_stage.assert_called_once_with(cases, manifest, self.root)
        saved_summary = json.loads((self.root / "artifacts" / "pipeline-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_summary["staticValidation"]["stage"], "STATIC_VALIDATION")

    def test_project_typecheck_is_skipped_without_local_compiler(self):
        from agents.static_validation import _typecheck_project_with_virtual_proposal

        result = _typecheck_project_with_virtual_proposal(
            "const value: number = 1;", "ui-tests/ui.spec.ts", self.root
        )

        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertIn("no network install was attempted", result["message"])



if __name__ == "__main__":
    unittest.main()
