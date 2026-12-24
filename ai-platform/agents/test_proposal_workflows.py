"""Offline tests for separate test-case and batch script proposal workflows."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.core import TestGenerationAgent
from agents.automation_tools import (
    generate_test_case_proposals,
    generate_test_script_proposals,
    get_test_case_proposal,
)


class FakeLLM:
    enabled = True

    def __init__(self, answer: str):
        self.answer = answer
        self.calls = 0

    def ask(self, _system: str, _user: str) -> str:
        self.calls += 1
        return self.answer


class TestCaseProposalAgentTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {
            "ui": [
                {"id": "UI012", "title": "Product inventory displays products", "layer": "ui"},
                {"id": "UI013", "title": "Products can be sorted by name", "layer": "ui"},
            ],
            "api": [
                {"id": "API001", "title": "List products returns 200", "layer": "api"},
            ],
        }
        self.valid_response = {
            "scopeAlignment": "aligned",
            "scopeExplanation": "Product sorting is described in the product requirements.",
            "coverageSummary": "Existing catalog has sorting coverage; additional edge cases are proposed.",
            "assumptions": [],
            "proposedTestCases": [
                {
                    "title": "Product sorting handles products with identical names",
                    "layer": "ui",
                    "testType": "boundary",
                    "priority": "P2",
                    "objective": "Verify deterministic ordering when product names match.",
                    "preconditions": ["User is authenticated", "Inventory contains duplicate product names"],
                    "testData": ["Two products with the same name"],
                    "steps": [
                        {"action": "Open inventory", "expectedResult": "Product inventory is visible"},
                        {"action": "Sort products by name", "expectedResult": "Products are ordered consistently"},
                    ],
                    "expectedResult": "Equal-name products remain in a stable order.",
                    "rationale": "Covers a boundary condition not explicit in the current titles.",
                    "relatedExistingTestIds": ["UI013", "UI999"],
                    "requiresClarification": False,
                }
            ],
        }

    def test_feature_proposals_are_structured_and_existing_ids_are_verified(self):
        llm = FakeLLM(json.dumps(self.valid_response))
        agent = TestGenerationAgent(llm)
        result = agent.generate_feature_proposals(
            feature="Product sorting",
            layer="ui",
            count=1,
            requirements_text="Users can sort products by name and price.",
            existing_catalog=self.catalog,
        )
        self.assertEqual(result["generatedCount"], 1)
        self.assertEqual(result["proposedTestCases"][0]["relatedExistingTestIds"], ["UI013"])
        self.assertEqual(result["proposedTestCases"][0]["layer"], "ui")
        self.assertNotIn("id", result["proposedTestCases"][0])
        self.assertEqual(llm.calls, 1)

    def test_feature_proposal_rejects_empty_feature(self):
        agent = TestGenerationAgent(FakeLLM(json.dumps(self.valid_response)))
        with self.assertRaisesRegex(ValueError, "feature must not be empty"):
            agent.generate_feature_proposals(" ", "ui", 1, "", self.catalog)

    def test_feature_proposal_rejects_invalid_count(self):
        agent = TestGenerationAgent(FakeLLM(json.dumps(self.valid_response)))
        with self.assertRaisesRegex(ValueError, "count must be an integer"):
            agent.generate_feature_proposals("Sorting", "ui", 0, "", self.catalog)

    def test_no_artifact_is_generated_when_gemini_is_unavailable(self):
        agent = TestGenerationAgent(FakeLLM(""))
        with self.assertRaisesRegex(RuntimeError, "No proposal artifact was created"):
            agent.generate_feature_proposals("Sorting", "ui", 1, "", self.catalog)


class ProposalServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "test-data").mkdir(parents=True)
        (self.root / "requirements").mkdir()
        (self.root / "ui-tests").mkdir()
        (self.root / "api-tests").mkdir()
        (self.root / "config").mkdir()
        (self.root / "requirements" / "ecommerce-requirement.md").write_text(
            "Users can browse products and sort them by price.", encoding="utf-8"
        )
        self.catalog_path = self.root / "test-data" / "test-catalog.json"
        self.catalog_path.write_text(json.dumps({
            "ui": [
                {"id": "UI012", "title": "Product inventory displays products", "layer": "ui", "automation": "Playwright", "executable": True},
                {"id": "UI013", "title": "Products can be sorted by name", "layer": "ui", "automation": "Playwright", "executable": True},
            ],
            "api": [
                {"id": "API001", "title": "List products returns 200", "layer": "api", "automation": "Playwright", "executable": True},
            ],
        }), encoding="utf-8")
        self.catalog_before = self.catalog_path.read_bytes()
        (self.root / "ui-tests" / "ui.spec.ts").write_text("// unchanged UI tests", encoding="utf-8")
        (self.root / "api-tests" / "api.spec.ts").write_text("// unchanged API tests", encoding="utf-8")
        self.ui_before = (self.root / "ui-tests" / "ui.spec.ts").read_bytes()
        self.api_before = (self.root / "api-tests" / "api.spec.ts").read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def test_test_case_proposal_is_saved_outside_executable_catalog(self):
        draft = {
            "generatedCount": 1,
            "proposedTestCases": [{"draftNumber": 1, "title": "Sorting handles duplicate product prices", "layer": "ui"}],
            "scopeAlignment": "aligned",
            "scopeExplanation": "Sorting is in requirements.",
            "coverageSummary": "New edge scenario.",
            "assumptions": [],
            "sourceRequirement": "requirements/ecommerce-requirement.md",
            "sourceCatalog": "test-data/test-catalog.json",
        }

        class FakeAgent:
            def __init__(self, _llm):
                pass

            def generate_feature_proposals(self, **_kwargs):
                return draft

        with patch("agents.automation_tools.LLM", return_value=object()), patch(
            "agents.automation_tools.TestGenerationAgent", FakeAgent
        ):
            result = json.loads(generate_test_case_proposals("Product sorting", "ui", 1, self.root))

        self.assertEqual(result["status"], "DRAFT_REVIEW_REQUIRED")
        self.assertFalse(result["addedToExecutableCatalog"])
        self.assertFalse(result["executable"])
        self.assertFalse(result["maintainedSourcesModified"])
        proposal_path = self.root / result["proposalFile"]
        self.assertTrue(proposal_path.is_file())
        self.assertEqual(self.catalog_path.read_bytes(), self.catalog_before)
        self.assertEqual((self.root / "ui-tests" / "ui.spec.ts").read_bytes(), self.ui_before)
        self.assertEqual((self.root / "api-tests" / "api.spec.ts").read_bytes(), self.api_before)

    def test_test_case_proposal_can_be_retrieved_by_generated_id(self):
        proposals_dir = self.root / "artifacts" / "test-case-proposals"
        proposals_dir.mkdir(parents=True)
        (proposals_dir / "tcp-a1b2c3d4.json").write_text(
            json.dumps({"proposalId": "TCP-A1B2C3D4", "status": "DRAFT_REVIEW_REQUIRED"}),
            encoding="utf-8",
        )
        result = json.loads(get_test_case_proposal("TCP-A1B2C3D4", self.root))
        self.assertTrue(result["available"])
        self.assertEqual(result["proposalId"], "TCP-A1B2C3D4")

    def test_proposal_retrieval_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            get_test_case_proposal("../../UI001", self.root)

    def test_batch_script_generation_uses_one_generator_and_preserves_sources(self):
        calls = []

        class FakeGenerator:
            def __init__(self, _llm):
                calls.append("init")

            def generate_for_test_case(self, case, destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(f"// proposal for {case['id']}", encoding="utf-8")
                metadata = {
                    "testId": case["id"],
                    "proposalFile": destination.relative_to(self_root).as_posix(),
                    "status": "DRAFT_REVIEW_REQUIRED",
                    "maintainedSourcesModified": False,
                    "executionPerformed": False,
                }
                destination.with_suffix(".json").write_text(json.dumps(metadata), encoding="utf-8")
                calls.append(case["id"])
                return metadata

        self_root = self.root
        with patch("agents.automation_tools.LLM", return_value=object()), patch(
            "agents.automation_tools.ScriptGenerationAgent", FakeGenerator
        ):
            result = json.loads(generate_test_script_proposals(["UI012", "UI013", "API001"], self.root))

        self.assertEqual(result["createdCount"], 3)
        self.assertEqual(result["requestedTestIds"], ["UI012", "UI013", "API001"])
        self.assertEqual(calls.count("init"), 1)
        self.assertTrue((self.root / "artifacts" / "script-proposals" / "ui012-proposal.ts").is_file())
        self.assertTrue((self.root / "artifacts" / "script-proposals" / "api001-proposal.ts").is_file())
        self.assertEqual(self.catalog_path.read_bytes(), self.catalog_before)
        self.assertEqual((self.root / "ui-tests" / "ui.spec.ts").read_bytes(), self.ui_before)
        self.assertEqual((self.root / "api-tests" / "api.spec.ts").read_bytes(), self.api_before)

    def test_batch_reports_unknown_id_without_blocking_valid_ids(self):
        class FakeGenerator:
            def __init__(self, _llm):
                pass

            def generate_for_test_case(self, case, destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text("// draft", encoding="utf-8")
                return {"testId": case["id"], "status": "TEMPLATE_ONLY"}

        with patch("agents.automation_tools.LLM", return_value=object()), patch(
            "agents.automation_tools.ScriptGenerationAgent", FakeGenerator
        ):
            result = json.loads(generate_test_script_proposals(["UI012", "UI999"], self.root))

        self.assertEqual(result["createdCount"], 1)
        by_id = {item["testId"]: item for item in result["results"]}
        self.assertEqual(by_id["UI999"]["status"], "NOT_FOUND")

    def test_batch_rejects_more_than_five_ids(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            generate_test_script_proposals(["UI012"] * 6, self.root)

    def test_batch_rejects_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            generate_test_script_proposals(["UI012", "UI012"], self.root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
