"""Safe automation-side services used by the Smart AI SDET MCP server.

These helpers expose framework inspection, draft proposal generation and static
validation. They never modify maintained Playwright sources or execute generated
scripts. All generated material stays under the project's artifacts directory.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from typing import Any
from urllib.parse import urlparse

from agents.core import (
    LLM, ROOT, ScriptGenerationAgent, TestGenerationAgent,
    read_json, ui_case_requires_cart_setup, ui_case_requires_login_helper, write_json,
)

PROPOSALS_DIR = ROOT / "artifacts" / "script-proposals"
VALIDATION_DIR = ROOT / "artifacts" / "script-validation"
TEST_CASE_PROPOSALS_DIR = ROOT / "artifacts" / "test-case-proposals"

FRAMEWORK_FILES: tuple[tuple[str, str], ...] = (
    ("ui-tests/ui.spec.ts", "Maintained UI test cases and shared test registration."),
    ("ui-tests/fixtures.ts", "Shared UI fixtures and login helper."),
    ("api-tests/api.spec.ts", "Maintained API test cases using Playwright request contexts."),
    ("playwright.config.ts", "Playwright test discovery, target configuration, reporters and artifacts."),
    ("tsconfig.json", "TypeScript compiler settings and included source files."),
    ("package.json", "Node scripts and Playwright/TypeScript development dependencies."),
    ("test-data/test-catalog.json", "Reviewed test IDs, titles, layers and executable metadata."),
)

_NODE_TYPESCRIPT_CHECK = r"""
const ts = require('typescript');
let source = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => source += chunk);
process.stdin.on('end', () => {
  const result = ts.transpileModule(source, {
    reportDiagnostics: true,
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
      strict: true
    }
  });
  const diagnostics = (result.diagnostics || [])
    .filter(item => item.category === ts.DiagnosticCategory.Error)
    .map(item => ts.flattenDiagnosticMessageText(item.messageText, '\n'));
  process.stdout.write(JSON.stringify({ available: true, passed: diagnostics.length === 0, diagnostics }));
});
"""


def _safe_test_id(test_id: str) -> str:
    if not isinstance(test_id, str):
        raise ValueError("test_id must be a string such as UI001 or API001.")
    value = test_id.strip().upper()
    if not re.fullmatch(r"(?:UI|API)\d{3}", value):
        raise ValueError("test_id must be a catalog ID such as UI001 or API001.")
    return value


def proposal_path_for(test_id: str, project_root: Path = ROOT) -> Path:
    safe_id = _safe_test_id(test_id).lower()
    return project_root / "artifacts" / "script-proposals" / f"{safe_id}-proposal.ts"


def validation_path_for(test_id: str, project_root: Path = ROOT) -> Path:
    safe_id = _safe_test_id(test_id).lower()
    return project_root / "artifacts" / "script-validation" / f"{safe_id}-validation.json"


def _read_catalog(project_root: Path = ROOT) -> dict[str, list[dict[str, Any]]]:
    data = read_json(project_root / "test-data" / "test-catalog.json", {}) or {}
    return {"ui": data.get("ui", []) or [], "api": data.get("api", []) or []}


def _find_test_case(test_id: str, project_root: Path = ROOT) -> dict[str, Any] | None:
    safe_id = _safe_test_id(test_id)
    catalog = _read_catalog(project_root)
    for layer in ("ui", "api"):
        for case in catalog.get(layer, []):
            if str(case.get("id", "")).upper() == safe_id:
                return case
    return None


def get_automation_framework_structure(project_root: Path = ROOT) -> str:
    """Return a bounded inventory of the current Playwright framework."""
    catalog = _read_catalog(project_root)
    files = []
    for relative_path, purpose in FRAMEWORK_FILES:
        path = project_root / relative_path
        files.append(
            {
                "path": relative_path,
                "purpose": purpose,
                "exists": path.is_file(),
                "sizeBytes": path.stat().st_size if path.is_file() else None,
            }
        )

    package = read_json(project_root / "package.json", {}) or {}
    result = {
        "automationFramework": "Playwright Test with TypeScript",
        "testRunner": "@playwright/test",
        "testCatalog": {
            "uiCases": len(catalog["ui"]),
            "apiCases": len(catalog["api"]),
            "totalCases": len(catalog["ui"]) + len(catalog["api"]),
        },
        "maintainedTestFiles": {
            "ui": "ui-tests/ui.spec.ts",
            "api": "api-tests/api.spec.ts",
            "uiFixtures": "ui-tests/fixtures.ts",
            "playwrightConfig": "playwright.config.ts",
        },
        "availablePackageScripts": package.get("scripts", {}),
        "files": files,
        "safetyBoundary": (
            "Framework inspection is read-only. Generated proposals are stored under "
            "artifacts/script-proposals and do not modify maintained test source files."
        ),
    }
    return json.dumps(result, indent=2, ensure_ascii=False)


def generate_test_script_proposal(test_id: str, project_root: Path = ROOT) -> str:
    """Generate a human-reviewable proposal for one known catalog test case."""
    case = _find_test_case(test_id, project_root)
    if case is None:
        return json.dumps({"found": False, "testId": _safe_test_id(test_id)})

    if case.get("executable") is not True:
        raise PermissionError("Script proposals are limited to catalog cases marked executable.")

    destination = proposal_path_for(test_id, project_root)
    generator = ScriptGenerationAgent(LLM())
    result = generator.generate_for_test_case(case, destination)
    return json.dumps(result, indent=2, ensure_ascii=False)


def get_generated_script_proposal(test_id: str, project_root: Path = ROOT) -> str:
    """Read a previously generated proposal from the fixed artifacts location."""
    case_id = _safe_test_id(test_id)
    path = proposal_path_for(case_id, project_root)
    if not path.is_file():
        return json.dumps({"available": False, "testId": case_id, "message": "No proposal has been generated for this test case."})

    if path.stat().st_size > 100_000:
        raise ValueError("Proposal exceeds the 100 KB retrieval limit.")
    content = path.read_text(encoding="utf-8")
    metadata_path = path.with_suffix(".json")
    metadata = read_json(metadata_path, {}) or {}
    return json.dumps(
        {
            "available": True,
            "testId": case_id,
            "proposalFile": path.relative_to(project_root).as_posix(),
            "metadata": metadata,
            "sourceCode": content,
            "executionPerformed": False,
        },
        indent=2,
        ensure_ascii=False,
    )


def _allowed_target_hosts(project_root: Path) -> set[str]:
    hosts: set[str] = set()
    config_path = project_root / "config" / "environments.json"
    configs = read_json(config_path, {}) or {}
    for environment in configs.values():
        if not isinstance(environment, dict):
            continue
        for field in ("uiBaseUrl", "apiBaseUrl"):
            host = (urlparse(str(environment.get(field, ""))).hostname or "").lower()
            if host:
                hosts.add(host)
    for variable in ("UI_BASE_URL", "API_BASE_URL"):
        host = (urlparse(os.getenv(variable, "")).hostname or "").lower()
        if host:
            hosts.add(host)
    return hosts


def _typescript_syntax_check(source: str, project_root: Path) -> dict[str, Any]:
    """Use the repository's installed TypeScript compiler without executing source."""
    try:
        completed = subprocess.run(
            ["node", "-e", _NODE_TYPESCRIPT_CHECK],
            cwd=project_root,
            input=source,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "passed": None, "diagnostics": [str(exc)]}

    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or "TypeScript check could not run."
        return {"available": False, "passed": None, "diagnostics": [message[:1000]]}

    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {
            "available": False,
            "passed": None,
            "diagnostics": ["TypeScript compiler returned an unreadable result."],
        }
    return result


def validate_proposal_source(
    source: str,
    test_id: str,
    project_root: Path = ROOT,
    run_typescript_check: bool = True,
) -> dict[str, Any]:
    """Perform bounded static checks; never execute the proposed TypeScript."""
    case_id = _safe_test_id(test_id)
    layer = "ui" if case_id.startswith("UI") else "api"
    catalog_case = _find_test_case(case_id, project_root)
    if layer == "ui":
        ui_import = re.search(
            r"import\s*\{([^}]+)\}\s*from\s*['\"]\./fixtures['\"]", source
        )
        imported_names = (
            {part.strip().split(" as ", 1)[0].strip() for part in ui_import.group(1).split(",")}
            if ui_import
            else set()
        )
        expected_import = {"test", "expect", "login"}.issubset(imported_names)
    else:
        expected_import = bool(
            re.search(r"from\s*['\"]@playwright/test['\"]", source)
            and re.search(r"request\s+as\s+playwrightRequest", source)
        )
    test_titles = re.findall(r"\btest\s*\(\s*(['\"])(.*?)\1\s*,", source, re.DOTALL)
    has_test = bool(test_titles)
    has_markdown_fences = "```" in source
    has_assertion = bool(re.search(r"\bexpect\s*\(", source))
    contains_case_id = case_id in source.upper()
    has_focused_test = bool(re.search(r"\btest\.only\s*\(", source))
    has_placeholder = bool(re.search(r"\bTODO\b|test\.skip\s*\(", source, re.IGNORECASE))
    has_fixed_sleep = bool(re.search(r"waitForTimeout\s*\(", source))
    api_timeout_convention = (
        layer != "api"
        or bool(re.search(r"API_TIMEOUT_MS\s*\|\|\s*15000", source))
    )
    api_accept_header = (
        layer != "api"
        or bool(re.search(r"Accept\s*:\s*['\"]application/json['\"]", source))
    )
    api_tag_present = layer != "api" or bool(re.search(r"@api\b", source))

    # UI proposals are intentionally one standalone test. The title must match the
    # catalog so that a human can port it without losing the traceable test ID.
    ui_flat_test_structure = True
    ui_title_matches_catalog = True
    ui_requires_login_helper = False
    ui_login_setup_present = True
    ui_requires_cart_setup = False
    ui_cart_setup_present = True
    ui_uses_test_scoped_page = True
    ui_avoids_shared_state_hooks = True
    ui_has_unnecessary_login = False
    if layer == "ui":
        has_describe_wrapper = bool(re.search(r"\btest\.describe(?:\.serial)?\s*\(", source))
        ui_flat_test_structure = len(test_titles) == 1 and not has_describe_wrapper
        if catalog_case:
            expected_title = f"{case_id} - {catalog_case.get('title', '')}".strip()
            ui_title_matches_catalog = (
                len(test_titles) == 1 and test_titles[0][1].strip() == expected_title
            )
            ui_requires_login_helper = ui_case_requires_login_helper(catalog_case)
            ui_requires_cart_setup = ui_case_requires_cart_setup(catalog_case)
        else:
            ui_title_matches_catalog = bool(
                len(test_titles) == 1
                and re.match(rf"^{re.escape(case_id)}\s+-\s+.+$", test_titles[0][1].strip())
            )
        first_test_call = re.search(r"\btest\s*\(", source)
        test_source = source[first_test_call.start():] if first_test_call else ""
        login_call_present = bool(
            re.search(r"\bawait\s+login\s*\(\s*page\b", test_source)
        )
        ui_login_setup_present = not ui_requires_login_helper or login_call_present
        ui_has_unnecessary_login = not ui_requires_login_helper and login_call_present
        cart_add_action_present = bool(
            re.search(r"Add to cart[\s\S]{0,160}\.click\s*\(", test_source, re.IGNORECASE)
        )
        ui_cart_setup_present = not ui_requires_cart_setup or cart_add_action_present
        ui_uses_test_scoped_page = bool(
            re.search(r"\btest\s*\(.*?async\s*\(\s*\{\s*page\s*\}", source, re.DOTALL)
        )
        ui_avoids_shared_state_hooks = not bool(
            re.search(
                r"\btest\.(?:beforeAll|afterAll|beforeEach|afterEach|describe\.serial|use)\s*\(",
                source,
            )
        )

    dangerous_patterns = {
        "process_execution": r"(?:child_process|node:child_process|exec\s*\(|execSync|execFileSync|spawnSync|\bspawn\s*\()",
        "dynamic_code_execution": r"\beval\s*\(|new\s+Function\s*\(",
        "filesystem_access": r"(?:from\s+['\"](?:node:)?fs(?:/promises)?['\"]|require\s*\(\s*['\"](?:node:)?fs(?:/promises)?['\"]|(?:writeFile|appendFile|unlink|rm|rename|mkdir|createWriteStream)(?:Sync)?\s*\()",
    }
    unsafe_findings = [
        name for name, pattern in dangerous_patterns.items()
        if re.search(pattern, source, re.IGNORECASE)
    ]

    allowed_hosts = _allowed_target_hosts(project_root)
    unexpected_hosts: list[str] = []
    for raw_url in re.findall(r"https?://[^\s'\"`)>]+", source, flags=re.IGNORECASE):
        host = (urlparse(raw_url).hostname or "").lower()
        if host and host not in allowed_hosts and host not in {"localhost", "127.0.0.1", "::1"}:
            unexpected_hosts.append(host)

    syntax_result = (
        _typescript_syntax_check(source, project_root)
        if run_typescript_check
        else {"available": False, "passed": None, "diagnostics": ["Not requested."]}
    )

    checks = {
        "expected_playwright_import": expected_import,
        "test_declaration_present": has_test,
        "assertion_present": has_assertion,
        "catalog_test_id_present": contains_case_id,
        "no_markdown_code_fences": not has_markdown_fences,
        "no_focused_test": not has_focused_test,
        "no_disallowed_process_or_filesystem_operations": not unsafe_findings,
        "no_unapproved_absolute_target_hosts": not unexpected_hosts,
        "typescript_syntax_check": syntax_result.get("passed"),
        "api_timeout_matches_framework_default": api_timeout_convention,
        "api_accept_header_matches_framework": api_accept_header,
        "api_test_tag_present": api_tag_present,
        "ui_flat_single_test_structure": ui_flat_test_structure if layer == "ui" else None,
        "ui_test_title_matches_catalog_convention": ui_title_matches_catalog if layer == "ui" else None,
        "ui_login_helper_requirement_satisfied": ui_login_setup_present if layer == "ui" else None,
        "ui_login_helper_called_inside_test": login_call_present if layer == "ui" else None,
        "ui_unauthenticated_scenario_does_not_call_login": not ui_has_unnecessary_login if layer == "ui" else None,
        "ui_required_cart_setup_is_performed_inside_test": ui_cart_setup_present if layer == "ui" else None,
        "ui_uses_test_scoped_page_fixture": ui_uses_test_scoped_page if layer == "ui" else None,
        "ui_avoids_shared_state_hooks": ui_avoids_shared_state_hooks if layer == "ui" else None,
        "no_todo_or_test_skip_placeholders": not has_placeholder,
        "no_fixed_sleep": not has_fixed_sleep,
    }

    blocking_reasons = []
    if has_markdown_fences:
        blocking_reasons.append(
            "Proposal contains Markdown code fences. Store only raw TypeScript source in .ts proposal files."
        )
    if unsafe_findings:
        blocking_reasons.append(f"Disallowed code patterns found: {', '.join(unsafe_findings)}")
    if has_focused_test:
        blocking_reasons.append("Focused test declarations (test.only) are not allowed in a proposal.")
    if unexpected_hosts:
        blocking_reasons.append(f"Unapproved absolute target host(s): {', '.join(sorted(set(unexpected_hosts)))}")
    if syntax_result.get("passed") is False:
        blocking_reasons.append("TypeScript syntax check failed.")

    review_reasons = []
    if not expected_import:
        review_reasons.append("Expected Playwright import for this test layer was not detected.")
    if not has_test:
        review_reasons.append("No Playwright test declaration was detected.")
    if not has_assertion:
        review_reasons.append("No Playwright expect assertion was detected.")
    if not contains_case_id:
        review_reasons.append("The proposal does not contain the requested catalog test ID.")
    if has_placeholder:
        review_reasons.append("The proposal contains TODO or test.skip placeholders.")
    if has_fixed_sleep:
        review_reasons.append("The proposal uses waitForTimeout; prefer condition-based waiting.")
    if layer == "ui":
        if not ui_flat_test_structure:
            review_reasons.append("UI proposals must contain exactly one flat test() declaration and no test.describe wrapper.")
        if not ui_title_matches_catalog:
            review_reasons.append("UI test title must follow '<TEST_ID> - <exact catalog title>'.")
        if not ui_login_setup_present:
            review_reasons.append("This UI scenario requires its own login/helper setup inside the test body.")
        if ui_has_unnecessary_login:
            review_reasons.append("This login-page or unauthenticated scenario should not call login(page).")
        if not ui_cart_setup_present:
            review_reasons.append("This UI scenario requires cart contents; add the needed item(s) within this test before asserting cart/checkout state.")
        if not ui_uses_test_scoped_page:
            review_reasons.append("UI test should use the test-scoped page fixture: async ({ page }) => ... .")
        if not ui_avoids_shared_state_hooks:
            review_reasons.append("Avoid suite-level hooks, serial suites or test.use state that can couple tests.")
    if layer == "api" and not api_timeout_convention:
        review_reasons.append("API_TIMEOUT_MS should use the existing 15000 ms framework fallback.")
    if layer == "api" and not api_accept_header:
        review_reasons.append("API request context should preserve the existing Accept: application/json header.")
    if layer == "api" and not api_tag_present:
        review_reasons.append("API test title should include the existing @api tag convention.")
    if syntax_result.get("passed") is None:
        review_reasons.append("TypeScript syntax check was unavailable; install project npm dependencies to enable it.")

    if blocking_reasons:
        status = "BLOCKED"
    elif review_reasons:
        status = "REVIEW_REQUIRED"
    else:
        status = "STATIC_CHECKS_PASSED"

    return {
        "testId": case_id,
        "status": status,
        "checks": checks,
        "blockingReasons": blocking_reasons,
        "reviewReasons": review_reasons,
        "typescriptSyntax": syntax_result,
        "unsafePatterns": unsafe_findings,
        "unexpectedTargetHosts": sorted(set(unexpected_hosts)),
        "scope": "Static inspection only. UI isolation checks inspect the standalone proposal's login/cart setup, page fixture and hooks; they cannot prove full runtime isolation or application state. The proposal was not executed, type-checked against the full project, or sandboxed.",
        "humanReviewRequired": True,
        "executionPerformed": False,
        "validatedAt": datetime.now(timezone.utc).isoformat(),
    }


def validate_generated_script(test_id: str, project_root: Path = ROOT) -> str:
    """Validate the generated proposal using static checks only."""
    case_id = _safe_test_id(test_id)
    proposal_path = proposal_path_for(case_id, project_root)
    if not proposal_path.is_file():
        return json.dumps(
            {"available": False, "testId": case_id, "message": "Generate or provide a proposal before validation."},
            indent=2,
        )

    source = proposal_path.read_text(encoding="utf-8")
    if len(source) > 100_000:
        raise ValueError("Proposal exceeds the 100 KB validation limit.")

    result = validate_proposal_source(source, case_id, project_root)
    result["proposalFile"] = proposal_path.relative_to(project_root).as_posix()
    output_path = validation_path_for(case_id, project_root)
    write_json(output_path, result)
    result["validationResultFile"] = output_path.relative_to(project_root).as_posix()
    return json.dumps(result, indent=2, ensure_ascii=False)


def get_script_validation_result(test_id: str, project_root: Path = ROOT) -> str:
    """Retrieve the latest static validation result for a test proposal."""
    case_id = _safe_test_id(test_id)
    path = validation_path_for(case_id, project_root)
    if not path.is_file():
        return json.dumps(
            {"available": False, "testId": case_id, "message": "No validation result is available."},
            indent=2,
        )
    return path.read_text(encoding="utf-8")


def _test_case_proposal_path(proposal_id: str, project_root: Path = ROOT) -> Path:
    if not isinstance(proposal_id, str):
        raise ValueError("proposal_id must be a string such as TCP-A1B2C3D4.")
    value = proposal_id.strip().upper()
    if not re.fullmatch(r"TCP-[0-9A-F]{8}", value):
        raise ValueError("proposal_id must be a generated ID such as TCP-A1B2C3D4.")
    return project_root / "artifacts" / "test-case-proposals" / f"{value.lower()}.json"


def generate_test_case_proposals(
    feature: str,
    layer: str = "both",
    count: int = 3,
    project_root: Path = ROOT,
) -> str:
    """Create new review-only test-case drafts; never modifies the executable catalog."""
    if not isinstance(feature, str):
        raise ValueError("feature must be a string")
    feature = feature.strip()
    if not feature:
        raise ValueError("feature must not be empty")
    if len(feature) > 2_000:
        raise ValueError("feature must be 2,000 characters or fewer")
    if not isinstance(layer, str) or layer not in {"ui", "api", "both"}:
        raise ValueError("layer must be 'ui', 'api', or 'both'")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 10:
        raise ValueError("count must be an integer between 1 and 10")

    catalog = _read_catalog(project_root)
    requirement_path = project_root / "requirements" / "ecommerce-requirement.md"
    requirements_text = (
        requirement_path.read_text(encoding="utf-8")
        if requirement_path.is_file()
        else ""
    )
    agent = TestGenerationAgent(LLM())
    draft = agent.generate_feature_proposals(
        feature=feature,
        layer=layer,
        count=count,
        requirements_text=requirements_text,
        existing_catalog=catalog,
    )

    proposal_id = f"TCP-{uuid4().hex[:8].upper()}"
    result = {
        "proposalId": proposal_id,
        "status": "DRAFT_REVIEW_REQUIRED",
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "humanReviewRequired": True,
        "addedToExecutableCatalog": False,
        "executable": False,
        "maintainedSourcesModified": False,
        "executionPerformed": False,
        **draft,
    }
    output_path = _test_case_proposal_path(proposal_id, project_root)
    result["proposalFile"] = output_path.relative_to(project_root).as_posix()
    write_json(output_path, result)
    return json.dumps(result, indent=2, ensure_ascii=False)


def get_test_case_proposal(proposal_id: str, project_root: Path = ROOT) -> str:
    """Retrieve a previously generated test-case proposal by its generated ID."""
    path = _test_case_proposal_path(proposal_id, project_root)
    if not path.is_file():
        return json.dumps({
            "available": False,
            "proposalId": proposal_id.strip().upper(),
            "message": "No test-case proposal exists for this proposal ID.",
        }, indent=2)
    if path.stat().st_size > 200_000:
        raise ValueError("Test-case proposal exceeds the 200 KB retrieval limit.")
    result = read_json(path, {}) or {}
    result["available"] = True
    result["proposalFile"] = path.relative_to(project_root).as_posix()
    return json.dumps(result, indent=2, ensure_ascii=False)


def generate_test_script_proposals(
    test_ids: list[str],
    project_root: Path = ROOT,
) -> str:
    """Generate a bounded batch of review-only scripts for existing catalog IDs."""
    if not isinstance(test_ids, list) or not 1 <= len(test_ids) <= 5:
        raise ValueError("test_ids must contain between 1 and 5 catalog IDs.")
    if any(not isinstance(value, str) for value in test_ids):
        raise ValueError("Every item in test_ids must be a string catalog ID.")

    normalized_ids = [_safe_test_id(value) for value in test_ids]
    if len(set(normalized_ids)) != len(normalized_ids):
        raise ValueError("test_ids must not contain duplicate IDs.")

    catalog = _read_catalog(project_root)
    cases_by_id = {
        str(case.get("id", "")).upper(): case
        for layer_cases in catalog.values()
        for case in layer_cases
        if case.get("id")
    }

    results: list[dict[str, Any]] = []
    eligible_cases: list[tuple[str, dict[str, Any]]] = []
    for case_id in normalized_ids:
        case = cases_by_id.get(case_id)
        if case is None:
            results.append({
                "testId": case_id,
                "status": "NOT_FOUND",
                "proposalCreated": False,
                "message": "Test ID was not found in the reviewed test catalog.",
            })
        elif case.get("executable") is not True:
            results.append({
                "testId": case_id,
                "status": "NOT_EXECUTABLE",
                "proposalCreated": False,
                "message": "Script proposals are limited to catalog cases marked executable.",
            })
        else:
            eligible_cases.append((case_id, case))

    if eligible_cases:
        # One Gemini client and one existing ScriptGenerationAgent are reused for
        # the entire batch. Each case still gets its own isolated proposal file.
        generator = ScriptGenerationAgent(LLM())
        for case_id, case in eligible_cases:
            destination = proposal_path_for(case_id, project_root)
            try:
                result = generator.generate_for_test_case(case, destination)
                results.append({
                    **result,
                    "status": result.get("status", "DRAFT_REVIEW_REQUIRED"),
                    "proposalCreated": True,
                })
            except Exception as exc:
                results.append({
                    "testId": case_id,
                    "status": "GENERATION_FAILED",
                    "proposalCreated": False,
                    "error": str(exc)[:1000],
                })

    # Preserve the user's input order even where a mix of known/unknown IDs exists.
    order = {case_id: index for index, case_id in enumerate(normalized_ids)}
    results.sort(key=lambda item: order.get(str(item.get("testId", "")).upper(), len(order)))
    created = sum(1 for item in results if item.get("proposalCreated"))
    return json.dumps({
        "requestedTestIds": normalized_ids,
        "requestedCount": len(normalized_ids),
        "createdCount": created,
        "notCreatedCount": len(normalized_ids) - created,
        "results": results,
        "maintainedSourcesModified": False,
        "executionPerformed": False,
        "humanReviewRequired": True,
        "message": "Batch proposal generation completed. Review each draft before adoption; no maintained test source was modified and no test was executed.",
    }, indent=2, ensure_ascii=False)

