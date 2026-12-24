"""Regression tests for pipeline-level TypeScript proposal generation."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.core import ScriptGenerationAgent, normalize_typescript_proposal
from agents.automation_tools import validate_proposal_source


VALID_UI001 = """import { test, expect, login } from './fixtures';

test('UI001 - Login with valid standard user', async ({ page }) => {
  await login(page);
  await expect(page).toHaveURL(/inventory\\.html/);
});"""


class PipelineScriptGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "artifacts").mkdir()
        (self.root / "ui-tests").mkdir()
        (self.root / "ui-tests" / "fixtures.ts").write_text(
            "export const login = async (page: unknown) => {};\n",
            encoding="utf-8",
        )
        (self.root / "ui-tests" / "ui.spec.ts").write_text(
            "import { test, expect, login } from './fixtures';\n"
            "test('UI001 - Login with valid standard user', async ({ page }) => {\n"
            "  await login(page);\n"
            "  await expect(page).toHaveURL(/inventory\\.html/);\n"
            "});\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_normalizer_extracts_one_typescript_fence(self):
        response = f"Here is the proposal:\n```typescript\n{VALID_UI001}\n```\n"
        source, removed = normalize_typescript_proposal(response)
        self.assertTrue(removed)
        self.assertEqual(source, VALID_UI001)
        self.assertFalse(source.startswith("```"))
        self.assertNotIn("```", source)

    def test_normalizer_rejects_ambiguous_multiple_code_blocks(self):
        response = "```typescript\nconst a = 1;\n```\n```typescript\nconst b = 2;\n```"
        with self.assertRaisesRegex(ValueError, "multiple Markdown code blocks"):
            normalize_typescript_proposal(response)

    def test_pipeline_generator_uses_framework_context_and_persists_clean_source(self):
        class CaptureLLM:
            def ask(self, system, user):
                self.system = system
                self.payload = json.loads(user)
                return f"```typescript\n{VALID_UI001}\n```"

        llm = CaptureLLM()
        cases = {
            "ui": [{
                "id": "UI001",
                "title": "Login with valid standard user",
                "layer": "ui",
            }],
            "api": [],
        }
        with patch("agents.core.ROOT", self.root):
            manifest = ScriptGenerationAgent(llm).run(cases)

        proposal_path = self.root / "artifacts" / "script-generation-proposal.ts"
        source = proposal_path.read_text(encoding="utf-8")
        saved_manifest = json.loads(
            (self.root / "artifacts" / "script-generation-manifest.json").read_text(encoding="utf-8")
        )

        self.assertEqual(source, VALID_UI001 + "\n")
        self.assertNotIn("```", source)
        self.assertTrue(manifest["markdownFencesRemoved"])
        self.assertEqual(manifest["proposalFormat"], "typescript_source")
        self.assertEqual(saved_manifest["testId"], "UI001")
        self.assertIn("ui-tests/fixtures.ts", llm.payload["frameworkContext"])
        self.assertIn("ui-tests/ui.spec.ts", llm.payload["frameworkContext"])
        self.assertIn("exactly one flat test() declaration", llm.system)
        self.assertIn("await login(page)", llm.system)
        self.assertTrue(manifest["humanReviewRequired"])
        self.assertFalse(manifest["executable"])
        self.assertFalse(manifest["maintainedSourcesModified"])
        self.assertFalse(manifest["executionPerformed"])
        # The maintained framework files are input context only; they are unchanged.
        self.assertEqual(
            (self.root / "ui-tests" / "ui.spec.ts").read_text(encoding="utf-8").count("test('UI001"),
            1,
        )

    def test_mcp_per_case_generator_also_normalizes_markdown_fences(self):
        class FencedLLM:
            def ask(self, _system, _user):
                return f"```typescript\n{VALID_UI001}\n```"

        destination = self.root / "artifacts" / "script-proposals" / "ui001-proposal.ts"
        with patch("agents.core.ROOT", self.root):
            result = ScriptGenerationAgent(FencedLLM()).generate_for_test_case(
                {
                    "id": "UI001",
                    "title": "Login with valid standard user",
                    "layer": "ui",
                    "executable": True,
                },
                destination,
            )

        saved_source = destination.read_text(encoding="utf-8")
        self.assertNotIn("```", saved_source)
        self.assertTrue(result["markdownFencesRemoved"])
        self.assertEqual(result["proposalFormat"], "typescript_source")

    def test_pipeline_no_llm_response_does_not_invent_executable_test(self):
        class EmptyLLM:
            def ask(self, _system, _user):
                return None

        cases = {"ui": [{"id": "UI001", "title": "Login with valid standard user"}], "api": []}
        with patch("agents.core.ROOT", self.root):
            manifest = ScriptGenerationAgent(EmptyLLM()).run(cases)

        source = (self.root / "artifacts" / "script-generation-proposal.ts").read_text(encoding="utf-8")
        self.assertIn("No Gemini proposal was generated", source)
        self.assertFalse(manifest["llmGeneratedProposal"])
        self.assertFalse(manifest["executable"])

    def test_static_validator_explicitly_blocks_markdown_fences(self):
        fenced = f"```typescript\n{VALID_UI001}\n```"
        result = validate_proposal_source(
            fenced,
            "UI001",
            self.root,
            run_typescript_check=False,
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["checks"]["no_markdown_code_fences"])
        self.assertTrue(any("Markdown code fences" in reason for reason in result["blockingReasons"]))


if __name__ == "__main__":
    unittest.main()
