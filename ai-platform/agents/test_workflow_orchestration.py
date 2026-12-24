"""Offline tests for persistent QA workflow orchestration."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.workflow_orchestration import WorkflowManager, STAGE_ORDER


REQUIREMENT_TEXT = """# Storefront
## User story
As a customer, I can sign in, browse products, manage my cart and complete checkout.

## Acceptance criteria
1. A valid standard user can sign in and see the product inventory.
2. Invalid credentials and locked users are rejected with an error message.
3. Inventory displays product names, images and prices; users can sort by name and price.
4. Users can add and remove products from the cart and see an accurate cart badge.
5. Checkout requires first name, last name and postal code.
6. A valid checkout displays an order confirmation.
7. Users can navigate product details and log out.
"""


class WorkflowManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "requirements").mkdir()
        (self.root / "artifacts").mkdir()
        (self.root / "test-data").mkdir()
        (self.root / "reports").mkdir()
        (self.root / "requirements" / "storefront.md").write_text(REQUIREMENT_TEXT, encoding="utf-8")
        self.catalog = {
            "ui": [
                {"id": "UI001", "title": "Login with valid standard user", "layer": "ui"},
                {"id": "UI011", "title": "Successful login displays inventory title", "layer": "ui"},
                {"id": "UI016", "title": "Sort products by name ascending", "layer": "ui"},
                {"id": "UI020", "title": "Add first product to cart", "layer": "ui"},
                {"id": "UI025", "title": "Cart item can be removed", "layer": "ui"},
                {"id": "UI028", "title": "Checkout requires first name", "layer": "ui"},
                {"id": "UI035", "title": "Finish checkout displays confirmation", "layer": "ui"},
                {"id": "UI037", "title": "Logout returns to login page", "layer": "ui"},
            ],
            "api": [{"id": "API001", "title": "List products returns 200", "layer": "api"}],
        }
        (self.root / "test-data" / "test-catalog.json").write_text(json.dumps(self.catalog), encoding="utf-8")
        self.manager = WorkflowManager(self.root)
        self.workflow = self.manager.create_from_file("Storefront QA", "requirements/storefront.md")
        self.workflow_id = self.workflow["workflowId"]

    def tearDown(self):
        self.temp.cleanup()

    def test_create_persists_workflow_and_requirement_snapshot(self):
        loaded = self.manager.get(self.workflow_id)
        self.assertEqual(loaded["name"], "Storefront QA")
        self.assertEqual(loaded["status"], "ACTIVE")
        self.assertGreaterEqual(len(loaded["requirementSnapshot"]["requirements"]), 7)
        self.assertTrue((self.root / "artifacts" / "workflows" / f"{self.workflow_id}.json").is_file())
        self.assertEqual(loaded["stages"]["REQUIREMENT_ANALYSIS"]["status"], "NOT_STARTED")
        self.assertEqual(loaded["nextActions"][0]["stage"], "REQUIREMENT_ANALYSIS")

    def test_requirement_file_path_traversal_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "parent-directory traversal"):
            self.manager.create_from_file("Bad", "requirements/../../outside.md")
        with self.assertRaisesRegex(ValueError, "inside requirements"):
            self.manager.create_from_file("Bad", "artifacts/pipeline-summary.json")

    def test_load_requirement_source_preserves_original_file_and_hash(self):
        content, source = self.manager.load_requirement_source(self.workflow_id)
        self.assertEqual(source, "requirements/storefront.md")
        self.assertEqual(content, REQUIREMENT_TEXT)

    def test_load_requirement_source_rejects_changed_file(self):
        requirement_file = self.root / "requirements" / "storefront.md"
        requirement_file.write_text(REQUIREMENT_TEXT + "\n## Additional requirement\n- New behavior.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "has changed since this workflow was created"):
            self.manager.load_requirement_source(self.workflow_id)

    def test_load_requirement_source_rejects_inline_snapshot_without_explicit_input(self):
        inline_workflow = self.manager.create("Inline", REQUIREMENT_TEXT, "provided_requirement")
        with self.assertRaisesRegex(ValueError, "Supply an explicit requirement"):
            self.manager.load_requirement_source(inline_workflow["workflowId"])

    def test_begin_run_resets_current_stage_state_and_records_run_id(self):
        self.manager.finish_stage(self.workflow_id, "REQUIREMENT_ANALYSIS", "COMPLETED")
        self.manager.begin_run(self.workflow_id, REQUIREMENT_TEXT, "inline")
        current = self.manager.get(self.workflow_id)
        self.assertTrue(current["currentRunId"].startswith("RUN-"))
        self.assertEqual(current["stages"]["REQUIREMENT_ANALYSIS"]["status"], "NOT_STARTED")
        self.assertTrue(any(event["event"] == "PIPELINE_RUN_STARTED" for event in current["events"]))

    def test_stage_completion_records_artifact_hash_and_event(self):
        artifact = self.root / "artifacts" / "requirement-analysis.json"
        artifact.write_text('{"summary":"reviewed"}', encoding="utf-8")
        self.manager.start_stage(self.workflow_id, "REQUIREMENT_ANALYSIS")
        updated = self.manager.finish_stage(
            self.workflow_id, "REQUIREMENT_ANALYSIS", "COMPLETED",
            artifact_paths=["artifacts/requirement-analysis.json"],
        )
        self.assertEqual(updated["stages"]["REQUIREMENT_ANALYSIS"]["status"], "COMPLETED")
        ref = updated["artifacts"][0]
        self.assertEqual(ref["path"], "artifacts/requirement-analysis.json")
        self.assertEqual(len(ref["sha256"]), 64)
        self.assertTrue(any(event["event"] == "STAGE_FINISHED" for event in updated["events"]))

    def test_artifact_outside_artifact_and_report_directories_is_rejected(self):
        source = self.root / "requirements" / "storefront.md"
        with self.assertRaisesRegex(ValueError, "must be stored under artifacts/ or reports/"):
            self.manager.record_artifact(self.workflow_id, "SCRIPT_GENERATION", "requirements/storefront.md")
        with self.assertRaisesRegex(ValueError, "parent-directory traversal"):
            self.manager.record_artifact(self.workflow_id, "SCRIPT_GENERATION", "artifacts/../../requirements/storefront.md")

    def test_traceability_creates_candidate_links_without_claiming_verified_coverage(self):
        trace = self.manager.build_traceability(self.workflow_id)
        by_id = {item["requirementId"]: item for item in trace["requirements"]}
        self.assertTrue(by_id["REQ-002"]["candidateTestIds"])
        self.assertIn("UI001", by_id["REQ-002"]["candidateTestIds"])
        self.assertFalse(by_id["REQ-002"]["verifiedTestIds"])
        self.assertEqual(trace["summary"]["verifiedLinks"], 0)
        self.assertIn("not verified requirement coverage", trace["importantLimitation"])

    def test_proposal_and_validation_are_linked_only_when_associated_with_workflow(self):
        proposal = self.root / "artifacts" / "script-proposals" / "ui001-proposal.ts"
        validation = self.root / "artifacts" / "script-validation" / "ui001-validation.json"
        proposal.parent.mkdir(parents=True)
        validation.parent.mkdir(parents=True)
        proposal.write_text("// proposal", encoding="utf-8")
        validation.write_text(json.dumps({"status": "STATIC_CHECKS_PASSED"}), encoding="utf-8")
        # Global files are not implicitly attached to this workflow.
        trace = self.manager.build_traceability(self.workflow_id)
        ui001 = next(item for item in trace["tests"] if item["testId"] == "UI001")
        self.assertIsNone(ui001["scriptProposal"])
        self.assertIsNone(ui001["staticValidation"])
        self.manager.record_artifact(
            self.workflow_id, "SCRIPT_GENERATION", "artifacts/script-proposals/ui001-proposal.ts",
            metadata={"testId": "UI001", "artifactType": "script_proposal"},
        )
        self.manager.record_artifact(
            self.workflow_id, "STATIC_VALIDATION", "artifacts/script-validation/ui001-validation.json",
            metadata={"testId": "UI001", "artifactType": "script_validation"},
        )
        trace = self.manager.build_traceability(self.workflow_id)
        ui001 = next(item for item in trace["tests"] if item["testId"] == "UI001")
        self.assertEqual(ui001["scriptProposal"]["path"], "artifacts/script-proposals/ui001-proposal.ts")
        self.assertEqual(ui001["staticValidation"]["status"], "STATIC_CHECKS_PASSED")

    def test_execution_evidence_is_linked_only_when_report_is_associated(self):
        report = self.root / "reports" / "results.json"
        report.write_text(json.dumps({
            "suites": [{
                "title": "UI inventory",
                "specs": [{
                    "title": "UI001 - Login with valid standard user",
                    "tests": [{
                        "title": "UI001 - Login with valid standard user",
                        "results": [{"status": "failed"}],
                    }],
                }],
            }]
        }), encoding="utf-8")
        # An unassociated global report must not be treated as this workflow's evidence.
        initial = self.manager.build_traceability(self.workflow_id)
        ui001 = next(item for item in initial["tests"] if item["testId"] == "UI001")
        self.assertIsNone(ui001["executionResult"])
        self.manager.record_artifact(
            self.workflow_id, "EXECUTION", "reports/results.json",
            metadata={"artifactType": "playwright_execution_report"},
        )
        linked = self.manager.build_traceability(self.workflow_id)
        ui001 = next(item for item in linked["tests"] if item["testId"] == "UI001")
        self.assertEqual(ui001["executionResult"]["status"], "FAILED")
        self.assertEqual(linked["summary"]["testsWithExecutionEvidence"], 1)

    def test_review_required_status_surfaces_human_review_action(self):
        validation = self.root / "artifacts" / "script-validation" / "ui001-validation.json"
        validation.parent.mkdir(parents=True)
        validation.write_text(json.dumps({"status": "REVIEW_REQUIRED"}), encoding="utf-8")
        for stage in ("REQUIREMENT_ANALYSIS", "SCOPE_IDENTIFICATION", "TEST_CASE_GENERATION", "TEST_REVIEW", "SCRIPT_GENERATION"):
            self.manager.finish_stage(self.workflow_id, stage, "COMPLETED")
        self.manager.record_artifact(
            self.workflow_id, "STATIC_VALIDATION", "artifacts/script-validation/ui001-validation.json",
            status="REVIEW_REQUIRED",
        )
        current = self.manager.get(self.workflow_id)
        self.assertEqual(current["status"], "REVIEW_REQUIRED")
        self.assertEqual(current["nextActions"][0]["stage"], "STATIC_VALIDATION")
        self.assertEqual(current["nextActions"][0]["action"], "Complete human review")

    def test_sync_ignores_artifacts_from_a_different_pipeline_workflow(self):
        (self.root / "artifacts" / "requirement-analysis.json").write_text('{}', encoding="utf-8")
        (self.root / "artifacts" / "pipeline-summary.json").write_text(json.dumps({"workflowId": "QA-WF-20261224-FFFFFF"}), encoding="utf-8")
        synced = self.manager.sync_from_artifacts(self.workflow_id)
        self.assertEqual(synced["stages"]["REQUIREMENT_ANALYSIS"]["status"], "NOT_STARTED")
        self.assertEqual(synced["artifacts"], [])

    def test_sync_uses_only_matching_pipeline_artifact_evidence(self):
        artifacts = {
            "requirement-analysis.json": {"feature": "Storefront"},
            "test-scope.json": {"inScope": {"total": 9}},
            "generated-test-cases.json": {"count": 9},
            "test-review.json": {"status": "PASS"},
            "script-generation-manifest.json": {"proposalFile": "artifacts/script-generation-proposal.ts"},
            "static-validation-summary.json": {"status": "REVIEW_REQUIRED"},
        }
        for filename, payload in artifacts.items():
            (self.root / "artifacts" / filename).write_text(json.dumps(payload), encoding="utf-8")
        (self.root / "artifacts" / "script-generation-proposal.ts").write_text("// draft", encoding="utf-8")
        run = self.manager.begin_run(self.workflow_id, REQUIREMENT_TEXT, "inline")
        (self.root / "artifacts" / "pipeline-summary.json").write_text(json.dumps({
            "workflowId": self.workflow_id,
            "workflowRunId": run["currentRunId"],
        }), encoding="utf-8")
        synced = self.manager.sync_from_artifacts(self.workflow_id)
        self.assertEqual(synced["stages"]["REQUIREMENT_ANALYSIS"]["status"], "COMPLETED")
        self.assertEqual(synced["stages"]["TEST_REVIEW"]["status"], "COMPLETED")
        self.assertEqual(synced["stages"]["STATIC_VALIDATION"]["status"], "REVIEW_REQUIRED")
        self.assertEqual(synced["status"], "REVIEW_REQUIRED")

    def test_successful_validation_artifact_clears_review_required_workflow_status(self):
        validation = self.root / "artifacts" / "script-validation" / "ui001-validation.json"
        validation.parent.mkdir(parents=True)
        for stage in STAGE_ORDER[:6]:
            self.manager.finish_stage(self.workflow_id, stage, "COMPLETED")
        self.manager.finish_stage(self.workflow_id, "EXECUTION", "NOT_RUN")
        self.manager.finish_stage(self.workflow_id, "FAILURE_ANALYSIS", "SKIPPED")
        self.manager.finish_stage(self.workflow_id, "REPORTING", "SKIPPED")
        validation.write_text(json.dumps({"status": "REVIEW_REQUIRED"}), encoding="utf-8")
        self.manager.record_artifact(
            self.workflow_id, "STATIC_VALIDATION", "artifacts/script-validation/ui001-validation.json",
            status="REVIEW_REQUIRED",
        )
        self.assertEqual(self.manager.get(self.workflow_id)["status"], "REVIEW_REQUIRED")
        validation.write_text(json.dumps({"status": "STATIC_CHECKS_PASSED"}), encoding="utf-8")
        self.manager.record_artifact(
            self.workflow_id, "STATIC_VALIDATION", "artifacts/script-validation/ui001-validation.json",
            status="COMPLETED",
        )
        updated = self.manager.get(self.workflow_id)
        self.assertEqual(updated["status"], "READY_FOR_EXECUTION")
        self.assertEqual(updated["nextActions"][0]["stage"], "EXECUTION")

    def test_no_execute_stage_does_not_invalidate_requirement_traceability(self):
        trace = self.manager.build_traceability(self.workflow_id)
        self.assertIsNotNone(trace)
        self.manager.finish_stage(self.workflow_id, "EXECUTION", "NOT_RUN")
        current = self.manager.get(self.workflow_id)
        self.assertIsNotNone(current["traceability"])
        self.assertEqual(current["traceability"]["summary"]["requirementCount"], len(
            current["requirementSnapshot"]["requirements"]
        ))

    def test_next_actions_are_persisted_in_workflow_json(self):
        workflow_path = self.root / "artifacts" / "workflows" / f"{self.workflow_id}.json"
        self.manager.start_stage(self.workflow_id, "REQUIREMENT_ANALYSIS")
        persisted = json.loads(workflow_path.read_text(encoding="utf-8"))
        self.assertEqual(persisted["nextActions"][0]["stage"], "REQUIREMENT_ANALYSIS")

    def test_sync_rejects_stale_run_for_same_workflow_id(self):
        (self.root / "artifacts" / "requirement-analysis.json").write_text('{}', encoding="utf-8")
        first_run = self.manager.begin_run(self.workflow_id, REQUIREMENT_TEXT, "inline")
        stale_run_id = first_run["currentRunId"]
        second_run = self.manager.begin_run(self.workflow_id, REQUIREMENT_TEXT, "inline")
        (self.root / "artifacts" / "pipeline-summary.json").write_text(json.dumps({
            "workflowId": self.workflow_id,
            "workflowRunId": stale_run_id,
        }), encoding="utf-8")
        synced = self.manager.sync_from_artifacts(self.workflow_id)
        self.assertNotEqual(stale_run_id, second_run["currentRunId"])
        self.assertEqual(synced["stages"]["REQUIREMENT_ANALYSIS"]["status"], "NOT_STARTED")
        self.assertEqual(synced["artifacts"], [])

    def test_list_workflows_returns_latest_metadata_and_checks_limit(self):
        items = self.manager.list_workflows(10)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["workflowId"], self.workflow_id)
        with self.assertRaisesRegex(ValueError, "between 1 and 100"):
            self.manager.list_workflows(0)

    def test_pipeline_no_execute_can_be_ready_for_execution(self):
        for stage in STAGE_ORDER[:6]:
            self.manager.finish_stage(self.workflow_id, stage, "COMPLETED")
        self.manager.finish_stage(self.workflow_id, "EXECUTION", "NOT_RUN")
        self.manager.finish_stage(self.workflow_id, "FAILURE_ANALYSIS", "SKIPPED")
        self.manager.finish_stage(self.workflow_id, "REPORTING", "SKIPPED")
        current = self.manager.get(self.workflow_id)
        self.assertEqual(current["status"], "READY_FOR_EXECUTION")
        self.assertEqual(current["nextActions"][0]["stage"], "EXECUTION")
        self.assertIn("approved execution path", current["nextActions"][0]["action"])

    def test_unknown_workflow_is_rejected(self):
        with self.assertRaises(FileNotFoundError):
            self.manager.get("QA-WF-20261224-FFFFFF")


if __name__ == "__main__":
    unittest.main(verbosity=2)
