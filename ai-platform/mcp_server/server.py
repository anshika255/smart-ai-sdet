"""Policy-enforced MCP server exposing Smart AI SDET capabilities."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-platform"))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from mcp.server.fastmcp import FastMCP
from agents.core import read_json, RAGAgent
from agents.automation_tools import (
    get_automation_framework_structure as _get_automation_framework_structure,
    generate_test_script_proposal as _generate_test_script_proposal,
    get_generated_script_proposal as _get_generated_script_proposal,
    validate_generated_script as _validate_generated_script,
    get_script_validation_result as _get_script_validation_result,
    generate_test_case_proposals as _generate_test_case_proposals,
    get_test_case_proposal as _get_test_case_proposal,
    generate_test_script_proposals as _generate_test_script_proposals,
)
from pipeline import run_pipeline
from agents.workflow_orchestration import WorkflowManager
from mcp_server.policy import (
    audit_tool_call,
    ensure_demo_targets,
    ensure_execution_approved,
    ensure_tool_allowed,
)

mcp = FastMCP("smart-ai-sdet")


def _run_tool(name: str, arguments: dict[str, Any], operation):
    """Apply the configured allowlist and audit both success and failure."""
    try:
        ensure_tool_allowed(ROOT, name)
        result = operation()
        audit_tool_call(ROOT, name, arguments, "success")
        return result
    except Exception as exc:
        audit_tool_call(ROOT, name, arguments, "blocked_or_failed", str(exc))
        raise


@mcp.tool()
def read_requirements() -> str:
    """Read the bundled e-commerce demo requirement document."""
    return _run_tool(
        "read_requirements", {},
        lambda: (ROOT / "requirements" / "ecommerce-requirement.md").read_text(encoding="utf-8"),
    )


@mcp.tool()
def read_test_catalog(layer: str = "all") -> str:
    """Read the reviewed executable test catalog. layer: all, ui or api."""
    def operation():
        if layer not in ("all", "ui", "api"):
            raise ValueError("Invalid layer. Use all, ui or api.")
        data = read_json(ROOT / "test-data" / "test-catalog.json", {})
        selected = data if layer == "all" else {layer: data.get(layer, [])}
        return json.dumps(selected, indent=2)
    return _run_tool("read_test_catalog", {"layer": layer}, operation)


@mcp.tool()
def search_framework_knowledge(query: str, top_k: int = 3) -> str:
    """Search local framework knowledge notes using lightweight retrieval."""
    def operation():
        if not query.strip():
            raise ValueError("query must not be empty")
        if not 1 <= top_k <= 10:
            raise ValueError("top_k must be between 1 and 10")
        return json.dumps(RAGAgent().search(query, top_k=top_k), indent=2)
    return _run_tool("search_framework_knowledge", {"query": query, "top_k": top_k}, operation)


@mcp.tool()
def get_test_case(test_id: str) -> str:
    """Retrieve one test case by ID, such as UI001 or API001."""
    def operation():
        if not test_id or len(test_id) > 20:
            raise ValueError("A valid test_id is required")
        catalog = read_json(ROOT / "test-data" / "test-catalog.json", {})
        for layer in ("ui", "api"):
            for case in catalog.get(layer, []):
                if case.get("id", "").upper() == test_id.upper():
                    return json.dumps(case, indent=2)
        return json.dumps({"found": False, "testId": test_id})
    return _run_tool("get_test_case", {"test_id": test_id}, operation)


@mcp.tool()
def get_pipeline_summary() -> str:
    """Read the latest pipeline summary JSON, if one exists."""
    def operation():
        path = ROOT / "artifacts" / "pipeline-summary.json"
        if not path.exists():
            return json.dumps({"available": False, "message": "Run the pipeline first."})
        return path.read_text(encoding="utf-8")
    return _run_tool("get_pipeline_summary", {}, operation)


@mcp.tool()
def get_execution_result() -> str:
    """Read the latest Playwright execution-agent result."""
    def operation():
        path = ROOT / "artifacts" / "execution-agent-result.json"
        if not path.exists():
            return json.dumps({"available": False, "message": "No execution result is available."})
        return path.read_text(encoding="utf-8")
    return _run_tool("get_execution_result", {}, operation)


@mcp.tool()
def read_execution_report() -> str:
    """Read the latest human-readable execution report, if available."""
    def operation():
        path = ROOT / "reports" / "smart-ai-report.md"
        return path.read_text(encoding="utf-8") if path.exists() else "No report yet. Run a test suite first."
    return _run_tool("read_execution_report", {}, operation)


@mcp.tool()
def get_automation_framework_structure() -> str:
    """Inspect the existing Playwright/TypeScript framework structure (read-only)."""
    return _run_tool(
        "get_automation_framework_structure", {},
        lambda: _get_automation_framework_structure(ROOT),
    )


@mcp.tool()
def generate_test_script_proposal(test_id: str, workflow_id: str = "") -> str:
    """Generate a review-only Playwright TypeScript proposal for a catalog test ID.

    Writes only under artifacts/script-proposals. It never edits maintained test
    files, validates execution permission, or runs the generated proposal.
    """
    def operation():
        manager = WorkflowManager(ROOT) if workflow_id else None
        if manager and workflow_id:
            manager.get(workflow_id)
        raw = _generate_test_script_proposal(test_id, ROOT)
        result = json.loads(raw)
        if workflow_id and result.get("proposalFile"):
            manager.record_artifact(
                workflow_id, "SCRIPT_GENERATION", result["proposalFile"],
                status="COMPLETED", summary=f"Script proposal generated for {test_id}.",
                metadata={"testId": test_id.upper(), "artifactType": "script_proposal"},
            )
            result["workflowId"] = workflow_id.upper()
        return json.dumps(result, indent=2, ensure_ascii=False)
    return _run_tool(
        "generate_test_script_proposal", {"test_id": test_id, "workflow_id": workflow_id or None},
        operation,
    )


@mcp.tool()
def get_generated_script_proposal(test_id: str) -> str:
    """Read a generated draft proposal for a known UI/API catalog test ID."""
    return _run_tool(
        "get_generated_script_proposal", {"test_id": test_id},
        lambda: _get_generated_script_proposal(test_id, ROOT),
    )


@mcp.tool()
def validate_generated_script(test_id: str, workflow_id: str = "") -> str:
    """Run static checks on a generated proposal; optionally attach evidence to a workflow."""
    def operation():
        manager = WorkflowManager(ROOT) if workflow_id else None
        if manager and workflow_id:
            manager.get(workflow_id)
        result = json.loads(_validate_generated_script(test_id, ROOT))
        if workflow_id and result.get("validationResultFile"):
            status = {
                "STATIC_CHECKS_PASSED": "COMPLETED",
                "REVIEW_REQUIRED": "REVIEW_REQUIRED",
                "BLOCKED": "BLOCKED",
            }.get(result.get("status"), "NOT_AVAILABLE")
            manager.record_artifact(
                workflow_id, "STATIC_VALIDATION", result["validationResultFile"],
                status=status, summary=f"Static validation for {test_id}: {result.get('status', 'UNKNOWN')}.",
                metadata={"testId": test_id.upper(), "artifactType": "script_validation"},
            )
            result["workflowId"] = workflow_id.upper()
        return json.dumps(result, indent=2, ensure_ascii=False)
    return _run_tool(
        "validate_generated_script", {"test_id": test_id, "workflow_id": workflow_id or None},
        operation,
    )


@mcp.tool()
def get_script_validation_result(test_id: str) -> str:
    """Read the latest static validation result for a generated proposal."""
    return _run_tool(
        "get_script_validation_result", {"test_id": test_id},
        lambda: _get_script_validation_result(test_id, ROOT),
    )




@mcp.tool()
def generate_test_case_proposals(feature: str, layer: str = "both", count: int = 3, workflow_id: str = "") -> str:
    """Generate new review-only test-case drafts from a feature request.

    This creates business/QA test-case proposals, not automation scripts. Drafts
    are saved under artifacts/test-case-proposals and are never added to the
    executable test catalog automatically.
    """
    audit_arguments = {
        # Avoid copying free-form requirement text into the MCP audit log.
        "featureCharacters": len(feature) if isinstance(feature, str) else None,
        "layer": layer,
        "count": count,
        "workflow_id": workflow_id or None,
    }
    def operation():
        manager = WorkflowManager(ROOT) if workflow_id else None
        if manager and workflow_id:
            manager.get(workflow_id)
        result = json.loads(_generate_test_case_proposals(feature, layer, count, ROOT))
        if workflow_id and result.get("proposalFile"):
            manager.record_artifact(
                workflow_id, "TEST_CASE_GENERATION", result["proposalFile"],
                status="REVIEW_REQUIRED", summary="New test-case proposal saved for human review; executable catalog unchanged.",
                metadata={"proposalId": result.get("proposalId"), "artifactType": "test_case_proposal"},
            )
            result["workflowId"] = workflow_id.upper()
        return json.dumps(result, indent=2, ensure_ascii=False)
    return _run_tool(
        "generate_test_case_proposals",
        audit_arguments,
        operation,
    )


@mcp.tool()
def get_test_case_proposal(proposal_id: str) -> str:
    """Retrieve a draft test-case proposal using its generated proposal ID."""
    return _run_tool(
        "get_test_case_proposal", {"proposal_id": proposal_id},
        lambda: _get_test_case_proposal(proposal_id, ROOT),
    )


@mcp.tool()
def generate_test_script_proposals(test_ids: list[str], workflow_id: str = "") -> str:
    """Generate 1–5 review-only Playwright script proposals in one batch.

    Every ID must already exist in the reviewed test catalog. This is for
    automation scripts, not for generating new test-case scenarios.
    """
    def operation():
        manager = WorkflowManager(ROOT) if workflow_id else None
        if manager and workflow_id:
            manager.get(workflow_id)
        result = json.loads(_generate_test_script_proposals(test_ids, ROOT))
        if workflow_id and manager:
            for item in result.get("results", []):
                if item.get("proposalCreated") and item.get("proposalFile"):
                    manager.record_artifact(
                        workflow_id, "SCRIPT_GENERATION", item["proposalFile"],
                        status="COMPLETED", summary=f"Script proposal generated for {item.get('testId')}.",
                        metadata={"testId": str(item.get("testId", "")).upper(), "artifactType": "script_proposal"},
                    )
            result["workflowId"] = workflow_id.upper()
        return json.dumps(result, indent=2, ensure_ascii=False)
    return _run_tool(
        "generate_test_script_proposals", {"test_ids": test_ids, "workflow_id": workflow_id or None},
        operation,
    )


@mcp.tool()
def run_test_suite(suite: str = "all", approval: str = "", workflow_id: str = "") -> str:
    """Run the reviewed Playwright suite. Requires explicit human approval."""
    def operation():
        if suite not in ("all", "ui", "api"):
            raise ValueError("Invalid suite. Use all, ui or api.")
        policy = ensure_execution_approved(ROOT, approval)
        ensure_demo_targets(ROOT, policy, suite=suite)
        result = run_pipeline(suite=suite, execute=True, workflow_id=workflow_id or None)
        return json.dumps({
            "workflowId": result.get("workflowId"),
            "workflowStatus": result.get("workflowStatus"),
            "execution": result.get("execution"),
            "reporting": result.get("reporting"),
        }, indent=2)
    # The approval phrase is intentionally not copied into the audit log.
    return _run_tool("run_test_suite", {"suite": suite, "approvalProvided": bool(approval), "workflow_id": workflow_id or None}, operation)


@mcp.tool()
def create_qa_workflow(name: str, requirement_file: str = "requirements/ecommerce-requirement.md") -> str:
    """Create a persistent QA workflow from a requirement file under requirements/.

    This creates workflow metadata and candidate traceability only. It does not run
    the pipeline, create scripts, approve code, or execute tests.
    """
    def operation():
        manager = WorkflowManager(ROOT)
        result = manager.create_from_file(name, requirement_file)
        traceability = manager.build_traceability(result["workflowId"])
        return json.dumps({
            "workflowId": result["workflowId"],
            "name": result["name"],
            "status": result["status"],
            "requirementCount": len(result["requirementSnapshot"]["requirements"]),
            "traceabilitySummary": traceability.get("summary"),
            "nextActions": manager.next_actions(result),
            "executionPerformed": False,
        }, indent=2, ensure_ascii=False)
    return _run_tool("create_qa_workflow", {"name": name, "requirement_file": requirement_file}, operation)


@mcp.tool()
def get_qa_workflow(workflow_id: str) -> str:
    """Retrieve persistent QA workflow status, stage progress, artifacts and next actions."""
    return _run_tool(
        "get_qa_workflow", {"workflow_id": workflow_id},
        lambda: json.dumps(WorkflowManager(ROOT).get(workflow_id), indent=2, ensure_ascii=False),
    )


@mcp.tool()
def list_qa_workflows(limit: int = 20) -> str:
    """List recent persistent QA workflows, newest updated first."""
    return _run_tool(
        "list_qa_workflows", {"limit": limit},
        lambda: json.dumps(WorkflowManager(ROOT).list_workflows(limit), indent=2, ensure_ascii=False),
    )


@mcp.tool()
def get_qa_workflow_traceability(workflow_id: str) -> str:
    """Retrieve requirement-to-test-to-script candidate traceability for a workflow.

    Candidate links are heuristic suggestions and are never represented as verified
    coverage without human review.
    """
    return _run_tool(
        "get_qa_workflow_traceability", {"workflow_id": workflow_id},
        lambda: json.dumps(WorkflowManager(ROOT).traceability(workflow_id), indent=2, ensure_ascii=False),
    )


@mcp.tool()
def sync_qa_workflow(workflow_id: str) -> str:
    """Refresh workflow progress only from known, existing artifacts under artifacts/ or reports/.

    This operation does not run tests, approve proposals, or advance execution permissions.
    """
    return _run_tool(
        "sync_qa_workflow", {"workflow_id": workflow_id},
        lambda: json.dumps(WorkflowManager(ROOT).sync_from_artifacts(workflow_id), indent=2, ensure_ascii=False),
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
