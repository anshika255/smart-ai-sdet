from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from agents.core import (
    ROOT,
    LLM,
    RequirementAgent,
    ScopeAgent,
    TestGenerationAgent,
    TestReviewAgent,
    ScriptGenerationAgent,
    ExecutionAgent,
    FailureAnalysisAgent,
    ReportingAgent,
    RAGAgent,
    write_json,
)
from agents.static_validation import run_static_validation
from agents.workflow_orchestration import WorkflowManager

load_dotenv(ROOT / ".env")

DEFAULT_REQUIREMENT = """Feature: E-commerce customer journey
As a customer, I can sign in, browse products, manage my cart and complete checkout.
Acceptance criteria: valid users can sign in; invalid or locked users are rejected; products can be browsed and sorted; cart items can be added and removed; checkout validates mandatory customer information; a completed order shows confirmation.
API scope: product, user, post, comment, todo, cart, recipe and quote resources support read operations; selected demo endpoints simulate create, update and delete responses.
"""


def _artifact_paths(*paths: str) -> list[str]:
    return [path for path in paths if path]


def run_pipeline(
    suite: str = "all",
    requirement: str | None = None,
    execute: bool = True,
    workflow_id: str | None = None,
    requirement_source: str = "provided_requirement",
):
    """Run the existing QA pipeline and persist its progress in a QA workflow.

    Workflow orchestration is additive: existing agents and artifact paths remain
    unchanged. A workflow is created automatically unless an existing workflow ID
    is supplied. The Supervisor still cannot execute tests.
    """
    llm = LLM()
    manager = WorkflowManager(ROOT)
    if requirement is None:
        if workflow_id:
            # Resume from the exact requirements file captured by this workflow.
            # If the source changed or was inline, require an explicit replacement
            # rather than silently swapping the workflow's source of truth.
            requirement, requirement_source = manager.load_requirement_source(workflow_id)
        else:
            default_requirement_path = ROOT / "requirements" / "ecommerce-requirement.md"
            requirement = default_requirement_path.read_text(encoding="utf-8")
            requirement_source = "requirements/ecommerce-requirement.md"
    if workflow_id:
        workflow = manager.begin_run(workflow_id, requirement, requirement_source)
    else:
        workflow = manager.create(
            name="Smart AI SDET pipeline run",
            requirement_text=requirement,
            requirement_source=requirement_source,
        )
        workflow = manager.begin_run(workflow["workflowId"], requirement, requirement_source)
    current_stage: str | None = None

    def start(stage: str) -> None:
        nonlocal current_stage
        current_stage = stage
        manager.start_stage(workflow["workflowId"], stage)

    def finish(
        stage: str,
        status: str = "COMPLETED",
        artifacts: list[str] | None = None,
        summary: str | None = None,
        blockers: list[str] | None = None,
    ) -> None:
        nonlocal current_stage
        manager.finish_stage(
            workflow["workflowId"], stage, status,
            artifact_paths=artifacts or [], summary=summary, blockers=blockers,
        )
        current_stage = None

    try:
        print(f"\n[1/9] Requirement analysis | LLM enabled: {llm.enabled}")
        start("REQUIREMENT_ANALYSIS")
        analysis = RequirementAgent(llm).run(requirement)
        finish("REQUIREMENT_ANALYSIS", artifacts=["artifacts/requirement-analysis.json"])

        print("[2/9] Scope identification")
        start("SCOPE_IDENTIFICATION")
        scope = ScopeAgent(llm).run(analysis)
        finish("SCOPE_IDENTIFICATION", artifacts=["artifacts/test-scope.json"])

        print("[3/9] Test case generation (100 executable catalog cases)")
        start("TEST_CASE_GENERATION")
        cases = TestGenerationAgent(llm).run(analysis)
        finish("TEST_CASE_GENERATION", artifacts=["artifacts/generated-test-cases.json"])

        # Traceability links are deterministic candidates and are explicitly not
        # treated as verified coverage until a human reviews them.
        manager.build_traceability(workflow["workflowId"])

        print("[4/9] Test review")
        start("TEST_REVIEW")
        review = TestReviewAgent(llm).run(cases)
        if review["status"] != "PASS":
            finish(
                "TEST_REVIEW", "BLOCKED", ["artifacts/test-review.json"],
                summary="Test review did not pass.",
                blockers=["Test review failed; later pipeline stages were not started."],
            )
            raise RuntimeError(f"Test review failed: {review}")
        finish("TEST_REVIEW", artifacts=["artifacts/test-review.json"])

        print("[5/9] Script generation manifest / framework mapping")
        start("SCRIPT_GENERATION")
        scripts = ScriptGenerationAgent(llm).run(cases)
        finish("SCRIPT_GENERATION", artifacts=[
            "artifacts/script-generation-manifest.json",
            "artifacts/script-generation-proposal.ts",
        ])
        manager.build_traceability(workflow["workflowId"])

        print("[6/9] Static validation of generated proposal")
        start("STATIC_VALIDATION")
        static_validation = run_static_validation(cases, scripts, ROOT)
        static_status = {
            "STATIC_CHECKS_PASSED": "COMPLETED",
            "REVIEW_REQUIRED": "REVIEW_REQUIRED",
            "BLOCKED": "BLOCKED",
            "NOT_AVAILABLE": "NOT_AVAILABLE",
        }.get(static_validation.get("status"), "REVIEW_REQUIRED")
        finish(
            "STATIC_VALIDATION",
            static_status,
            ["artifacts/static-validation-summary.json"],
            summary=f"Static validation status: {static_validation.get('status', 'UNKNOWN')}. This validates a draft proposal only.",
            blockers=static_validation.get("blockingReasons", []),
        )
        manager.build_traceability(workflow["workflowId"])
        print(f"Static validation status: {static_validation.get('status', 'UNKNOWN')}")
        print("Note: proposal validation does not execute or approve the generated script.")

        execution = {"status": "NOT_RUN", "exitCode": None, "suite": suite}
        failures = {"failureCount": 0, "failures": []}
        reporting = {}
        if execute:
            print(f"[7/9] Executing maintained Playwright suite: {suite}")
            start("EXECUTION")
            execution = ExecutionAgent().run(suite)
            # A non-zero Playwright exit code can mean tests ran and assertions failed.
            # That is an execution result to analyze, not a workflow-engine failure.
            execution_stage_status = "COMPLETED" if execution.get("status") in {"PASS", "FAIL"} else "BLOCKED"
            finish(
                "EXECUTION", execution_stage_status,
                ["artifacts/execution-agent-result.json", "reports/results.json"],
                summary=f"Maintained suite execution status: {execution.get('status', 'UNKNOWN')}.",
                blockers=[] if execution_stage_status == "COMPLETED" else [str(execution.get("error") or execution.get("status") or "Execution did not complete successfully.")],
            )

            print("[8/9] Failure analysis")
            start("FAILURE_ANALYSIS")
            failures = FailureAnalysisAgent(llm).run(execution)
            finish("FAILURE_ANALYSIS", artifacts=["artifacts/failure-analysis.json"])
            manager.build_traceability(workflow["workflowId"])

            print("[9/9] Reporting")
            start("REPORTING")
            reporting = ReportingAgent(llm).run(execution, failures)
            finish("REPORTING", artifacts=[
                "artifacts/reporting-agent-result.json",
                "reports/smart-ai-report.md",
                "reports/ai-executive-summary.txt",
            ])
        else:
            finish("EXECUTION", "NOT_RUN", summary="Playwright execution was disabled by --no-execute.")
            finish("FAILURE_ANALYSIS", "SKIPPED", summary="Skipped because no test execution was performed.")
            finish("REPORTING", "SKIPPED", summary="Skipped because no test execution was performed.")

        result = {
            "workflowId": workflow["workflowId"],
            "workflowRunId": workflow.get("currentRunId"),
            "llmEnabled": llm.enabled,
            "requirement": analysis,
            "scope": scope,
            "testReview": review,
            "scriptManifest": scripts,
            "staticValidation": static_validation,
            "execution": {k: v for k, v in execution.items() if k != "output"},
            "failureAnalysis": failures,
            "reporting": reporting,
        }
        refreshed = manager.get(workflow["workflowId"])
        result["workflowStatus"] = refreshed["status"]
        result["workflowNextActions"] = refreshed["nextActions"]
        write_json(ROOT / "artifacts" / "pipeline-summary.json", result)
        manager.finish_stage(
            workflow["workflowId"],
            "REPORTING",
            manager.get(workflow["workflowId"])["stages"]["REPORTING"]["status"],
            artifact_paths=["artifacts/pipeline-summary.json"],
            summary="Pipeline summary persisted with workflow ID.",
        )

        print("\nPipeline summary: artifacts/pipeline-summary.json")
        print("Static validation summary: artifacts/static-validation-summary.json")
        print(f"Workflow state: artifacts/workflows/{workflow['workflowId']}.json")
        print(f"Workflow ID: {workflow['workflowId']} | Status: {refreshed['status']}")
        if execute:
            print("Human-readable report: reports/smart-ai-report.md")
        return result
    except Exception as exc:
        if current_stage:
            try:
                manager.finish_stage(
                    workflow["workflowId"], current_stage, "BLOCKED",
                    summary=f"Stage failed: {type(exc).__name__}: {exc}",
                    blockers=[f"{type(exc).__name__}: {exc}"],
                )
            except Exception:
                pass
        raise


def main():
    parser = argparse.ArgumentParser(description="Smart AI SDET agentic testing pipeline")
    parser.add_argument("--suite", choices=["all", "ui", "api"], default="all")
    parser.add_argument("--requirement", type=Path)
    parser.add_argument("--workflow-id", help="Resume/update an existing QA workflow ID.")
    parser.add_argument("--no-execute", action="store_true", help="Run analysis, generation, review, static validation and workflow tracking without Playwright")
    parser.add_argument("--rag", help="Search local framework knowledge")
    args = parser.parse_args()
    if args.rag:
        print(json.dumps(RAGAgent().search(args.rag), indent=2))
        return
    req = args.requirement.read_text(encoding="utf-8") if args.requirement else None
    source = args.requirement.as_posix() if args.requirement else "requirements/ecommerce-requirement.md"
    result = run_pipeline(
        args.suite,
        req,
        not args.no_execute,
        workflow_id=args.workflow_id,
        requirement_source=source,
    )
    if result["execution"].get("exitCode") not in (None, 0):
        sys.exit(1)


if __name__ == "__main__":
    main()
