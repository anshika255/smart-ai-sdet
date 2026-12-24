"""Offline tests for safe automation-side MCP services."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.core import ScriptGenerationAgent
from agents.automation_tools import (
    generate_test_script_proposal,
    get_automation_framework_structure,
    get_generated_script_proposal,
    get_script_validation_result,
    proposal_path_for,
    validate_generated_script,
    validate_proposal_source,
)


class AutomationToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "test-data").mkdir(parents=True)
        (self.root / "config").mkdir()
        (self.root / "ui-tests").mkdir()
        (self.root / "api-tests").mkdir()
        (self.root / "test-data" / "test-catalog.json").write_text(
            json.dumps({
                "ui": [
                    {"id": "UI001", "title": "Login with valid standard user", "layer": "ui", "automation": "Playwright", "executable": True},
                    {"id": "UI008", "title": "Login page displays username field", "layer": "ui", "automation": "Playwright", "executable": True},
                    {"id": "UI012", "title": "Inventory displays six products", "layer": "ui", "automation": "Playwright", "executable": True},
                    {"id": "UI025", "title": "Cart item can be removed", "layer": "ui", "automation": "Playwright", "executable": True},
                ],
                "api": [{"id": "API001", "title": "List products returns 200", "layer": "api", "automation": "Playwright", "executable": True}],
            }),
            encoding="utf-8",
        )
        (self.root / "config" / "environments.json").write_text(
            json.dumps({"local": {"uiBaseUrl": "https://www.saucedemo.com", "apiBaseUrl": "https://dummyjson.com"}}),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_test_id_is_restricted_to_catalog_id_shape(self):
        with self.assertRaises(ValueError):
            proposal_path_for("../UI001", self.root)

    def test_framework_structure_lists_existing_framework(self):
        data = json.loads(get_automation_framework_structure(self.root))
        self.assertEqual(data["automationFramework"], "Playwright Test with TypeScript")
        self.assertEqual(data["testCatalog"]["totalCases"], 5)
        self.assertTrue(any(item["path"] == "playwright.config.ts" for item in data["files"]))

    def test_static_validator_accepts_basic_playwright_shape_for_review(self):
        source = """import { test, expect, login } from './fixtures';

test('UI001 - Login with valid standard user', async ({ page }) => {
  await login(page);
  await expect(page).toHaveURL(/inventory.html/);
});
"""
        result = validate_proposal_source(
            source, "UI001", self.root, run_typescript_check=False
        )
        self.assertNotEqual(result["status"], "BLOCKED")
        self.assertTrue(result["checks"]["expected_playwright_import"])
        self.assertTrue(result["checks"]["test_declaration_present"])
        self.assertTrue(result["checks"]["assertion_present"])
        self.assertTrue(result["humanReviewRequired"])
        self.assertFalse(result["executionPerformed"])


    def test_ui_validator_accepts_flat_catalog_naming_and_independent_login(self):
        source = """import { test, expect, login } from './fixtures';

test('UI012 - Inventory displays six products', async ({ page }) => {
  await login(page);
  const items = page.locator('.inventory_item');
  await expect(items).toHaveCount(6);
});
"""
        result = validate_proposal_source(
            source, "UI012", self.root, run_typescript_check=False
        )
        self.assertTrue(result["checks"]["ui_flat_single_test_structure"])
        self.assertTrue(result["checks"]["ui_test_title_matches_catalog_convention"])
        self.assertTrue(result["checks"]["ui_login_helper_requirement_satisfied"])
        self.assertTrue(result["checks"]["ui_login_helper_called_inside_test"])
        self.assertTrue(result["checks"]["ui_uses_test_scoped_page_fixture"])
        self.assertTrue(result["checks"]["ui_avoids_shared_state_hooks"])
        self.assertTrue(result["checks"]["no_todo_or_test_skip_placeholders"])

    def test_ui_validator_flags_nested_describe_todo_and_non_catalog_title(self):
        source = """import { test, expect, login } from './fixtures';

test.describe('UI012: Inventory displays six products', () => {
  test('should display products', async ({ page }) => {
    await login(page);
    // TODO: add remaining checks
    await expect(page.locator('.inventory_item')).toHaveCount(6);
  });
});
"""
        result = validate_proposal_source(
            source, "UI012", self.root, run_typescript_check=False
        )
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertFalse(result["checks"]["ui_flat_single_test_structure"])
        self.assertFalse(result["checks"]["ui_test_title_matches_catalog_convention"])
        self.assertFalse(result["checks"]["no_todo_or_test_skip_placeholders"])

    def test_ui_validator_requires_login_setup_for_authenticated_scenario(self):
        source = """import { test, expect, login } from './fixtures';

test('UI012 - Inventory displays six products', async ({ page }) => {
  await expect(page.locator('.inventory_item')).toHaveCount(6);
});
"""
        result = validate_proposal_source(
            source, "UI012", self.root, run_typescript_check=False
        )
        self.assertFalse(result["checks"]["ui_login_helper_requirement_satisfied"])
        self.assertIn(
            "This UI scenario requires its own login/helper setup inside the test body.",
            result["reviewReasons"],
        )

    def test_ui_validator_keeps_login_page_scenario_unauthenticated(self):
        source = """import { test, expect, login } from './fixtures';

test('UI008 - Login page displays username field', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByLabel('username')).toBeVisible();
});
"""
        result = validate_proposal_source(
            source, "UI008", self.root, run_typescript_check=False
        )
        self.assertTrue(result["checks"]["ui_login_helper_requirement_satisfied"])
        self.assertFalse(result["checks"]["ui_login_helper_called_inside_test"])
        self.assertTrue(result["checks"]["ui_unauthenticated_scenario_does_not_call_login"])

    def test_ui_validator_requires_cart_items_to_be_added_inside_dependent_test(self):
        source = """import { test, expect, login } from './fixtures';

test('UI025 - Cart item can be removed', async ({ page }) => {
  await login(page);
  await expect(page.locator('.cart_item')).toHaveCount(0);
});
"""
        result = validate_proposal_source(
            source, "UI025", self.root, run_typescript_check=False
        )
        self.assertFalse(result["checks"]["ui_required_cart_setup_is_performed_inside_test"])
        self.assertTrue(any("requires cart contents" in item for item in result["reviewReasons"]))

    def test_ui_validator_flags_suite_level_shared_state_hooks(self):
        source = """import { test, expect, login } from './fixtures';

test.beforeAll(async () => {});
test('UI012 - Inventory displays six products', async ({ page }) => {
  await login(page);
  await expect(page.locator('.inventory_item')).toHaveCount(6);
});
"""
        result = validate_proposal_source(
            source, "UI012", self.root, run_typescript_check=False
        )
        self.assertFalse(result["checks"]["ui_avoids_shared_state_hooks"])
        self.assertTrue(any("suite-level hooks" in item for item in result["reviewReasons"]))

    def test_validator_blocks_process_execution_and_filesystem_access(self):
        source = """import { test, expect, login } from './fixtures';
import { execSync } from 'node:child_process';

test('UI001 unsafe', async ({ page }) => {
  execSync('echo unsafe');
  await login(page);
  await expect(page).toHaveURL(/inventory.html/);
});
"""
        result = validate_proposal_source(
            source, "UI001", self.root, run_typescript_check=False
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("process_execution", result["unsafePatterns"])

    def test_validator_blocks_focused_tests(self):
        source = """import { test, expect, login } from './fixtures';
test.only('UI001', async ({ page }) => { await login(page); await expect(page).toHaveURL(/inventory/); });
"""
        result = validate_proposal_source(
            source, "UI001", self.root, run_typescript_check=False
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertTrue(any("test.only" in item for item in result["blockingReasons"]))

    def test_api_validator_flags_framework_convention_mismatches(self):
        source = """import { test, expect, request as playwrightRequest } from '@playwright/test';

test('API001 List products returns 200', async ({ request }) => {
  const api = await playwrightRequest.newContext({
    baseURL: process.env.API_BASE_URL || 'https://dummyjson.com',
    timeout: Number(process.env.API_TIMEOUT_MS || 30000),
  });
  try {
    const response = await api.get('/products');
    expect(response.status()).toBe(200);
  } finally {
    await api.dispose();
  }
});
"""
        result = validate_proposal_source(
            source, "API001", self.root, run_typescript_check=False
        )
        self.assertNotEqual(result["status"], "STATIC_CHECKS_PASSED")
        self.assertFalse(result["checks"]["api_timeout_matches_framework_default"])
        self.assertFalse(result["checks"]["api_accept_header_matches_framework"])
        self.assertFalse(result["checks"]["api_test_tag_present"])

    def test_validator_blocks_unapproved_absolute_host(self):
        source = """import { test, expect, login } from './fixtures';
test('UI001', async ({ page }) => { await page.goto('https://example.org'); await expect(page).toHaveURL(/example/); });
"""
        result = validate_proposal_source(
            source, "UI001", self.root, run_typescript_check=False
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["unexpectedTargetHosts"], ["example.org"])

    def test_core_script_agent_writes_review_proposal_only_under_artifacts(self):
        class FakeLLM:
            def ask(self, _system, _user):
                return (
                    "import { test, expect, login } from './fixtures';\n"
                    "test('UI001', async ({ page }) => { await login(page); "
                    "await expect(page).toHaveURL(/inventory.html/); });"
                )

        destination = self.root / "artifacts" / "script-proposals" / "ui001-proposal.ts"
        with patch("agents.core.ROOT", self.root):
            result = ScriptGenerationAgent(FakeLLM()).generate_for_test_case(
                {"id": "UI001", "title": "Login", "layer": "ui", "executable": True},
                destination,
            )

        self.assertTrue(result["llmGeneratedProposal"])
        self.assertFalse(result["maintainedSourcesModified"])
        self.assertTrue(destination.is_file())
        self.assertFalse((self.root / "ui-tests" / "ui.spec.ts").exists())

    def test_script_generator_prompt_requires_flat_naming_and_isolation(self):
        class CaptureLLM:
            def ask(self, system, user):
                self.system = system
                self.payload = json.loads(user)
                return (
                    "import { test, expect, login } from './fixtures';\n"
                    "test('UI012 - Inventory displays six products', async ({ page }) => {\n"
                    "  await login(page);\n"
                    "  await expect(page.locator('.inventory_item')).toHaveCount(6);\n"
                    "});"
                )

        llm = CaptureLLM()
        destination = self.root / "artifacts" / "script-proposals" / "ui012-proposal.ts"
        with patch("agents.core.ROOT", self.root):
            ScriptGenerationAgent(llm).generate_for_test_case(
                {"id": "UI012", "title": "Inventory displays six products", "layer": "ui"},
                destination,
            )

        self.assertIn("exactly one flat test declaration", llm.system)
        self.assertIn("never assume another test has logged in", llm.system)
        self.assertIn("Do not include TODO comments", llm.system)
        self.assertTrue(llm.payload["constraints"]["uiRequiresLoginHelper"])
        self.assertEqual(
            llm.payload["constraints"]["uiTestNaming"],
            "one flat test('UI### - Exact catalog title', async ({ page }) => { ... })",
        )
        self.assertTrue(llm.payload["constraints"]["noTodoOrTestSkipPlaceholders"])

    def test_proposal_generation_writes_only_to_artifacts(self):
        class FakeGenerator:
            def __init__(self, _llm):
                pass

            def generate_for_test_case(self, case, destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text("// generated draft", encoding="utf-8")
                metadata = {
                    "testId": case["id"],
                    "proposalFile": destination.relative_to(self_root).as_posix(),
                    "maintainedSourcesModified": False,
                    "executionPerformed": False,
                }
                destination.with_suffix(".json").write_text(json.dumps(metadata), encoding="utf-8")
                return metadata

        self_root = self.root
        with patch("agents.automation_tools.LLM", return_value=object()), patch(
            "agents.automation_tools.ScriptGenerationAgent", FakeGenerator
        ):
            result = json.loads(generate_test_script_proposal("UI001", self.root))

        self.assertEqual(result["testId"], "UI001")
        self.assertFalse(result["maintainedSourcesModified"])
        self.assertTrue((self.root / "artifacts" / "script-proposals" / "ui001-proposal.ts").is_file())
        self.assertFalse((self.root / "ui-tests" / "ui.spec.ts").exists())

    def test_unknown_catalog_test_does_not_generate_a_proposal(self):
        with patch("agents.automation_tools.LLM") as llm_class:
            result = json.loads(generate_test_script_proposal("UI099", self.root))
        self.assertFalse(result["found"])
        llm_class.assert_not_called()

    def test_missing_proposal_and_validation_are_reported_without_error(self):
        proposal = json.loads(get_generated_script_proposal("UI001", self.root))
        validation = json.loads(validate_generated_script("UI001", self.root))
        saved = json.loads(get_script_validation_result("UI001", self.root))
        self.assertFalse(proposal["available"])
        self.assertFalse(validation["available"])
        self.assertFalse(saved["available"])

    def test_validation_result_is_persisted(self):
        path = proposal_path_for("UI001", self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "import { test, expect, login } from './fixtures';\n"
            "test('UI001', async ({page}) => { await login(page); await expect(page).toHaveURL(/inventory/); });\n",
            encoding="utf-8",
        )
        result = json.loads(validate_generated_script("UI001", self.root))
        saved = json.loads(get_script_validation_result("UI001", self.root))
        self.assertEqual(result["testId"], "UI001")
        self.assertEqual(saved["testId"], "UI001")
        self.assertFalse(saved["executionPerformed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
