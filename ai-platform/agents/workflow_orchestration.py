"""Persistent, deterministic QA workflow orchestration for Smart AI SDET.

This module records workflow state and artifact provenance. It does not call an
LLM, execute tests, approve generated code, or modify maintained test sources.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

WORKFLOW_DIR = Path("artifacts/workflows")
WORKFLOW_ID_PATTERN = re.compile(r"^QA-WF-\d{8}-[A-F0-9]{6}$")

STAGE_ORDER = (
    "REQUIREMENT_ANALYSIS",
    "SCOPE_IDENTIFICATION",
    "TEST_CASE_GENERATION",
    "TEST_REVIEW",
    "SCRIPT_GENERATION",
    "STATIC_VALIDATION",
    "EXECUTION",
    "FAILURE_ANALYSIS",
    "REPORTING",
)

STAGE_LABELS = {
    "REQUIREMENT_ANALYSIS": "Requirement analysis",
    "SCOPE_IDENTIFICATION": "Scope identification",
    "TEST_CASE_GENERATION": "Test-case generation",
    "TEST_REVIEW": "Test review",
    "SCRIPT_GENERATION": "Script generation",
    "STATIC_VALIDATION": "Static validation",
    "EXECUTION": "Maintained-suite execution",
    "FAILURE_ANALYSIS": "Failure analysis",
    "REPORTING": "Reporting",
}

STAGE_STATUSES = {
    "NOT_STARTED", "IN_PROGRESS", "COMPLETED", "REVIEW_REQUIRED",
    "BLOCKED", "SKIPPED", "NOT_RUN", "NOT_AVAILABLE",
}

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "complete",
    "displays", "for", "from", "has", "have", "in", "is", "it", "of", "on",
    "or", "see", "so", "that", "the", "their", "then", "this", "to", "user",
    "users", "valid", "with", "will", "when", "which", "with", "you",
}

SYNONYMS = {
    "sign": "login", "signin": "login", "signing": "login", "sign-in": "login",
    "authenticate": "login", "authentication": "login", "authenticated": "login",
    "basket": "cart", "shopping": "cart", "items": "product", "item": "product",
    "goods": "product", "sort": "sorting", "sorted": "sorting", "order": "checkout",
    "purchase": "checkout", "buy": "checkout", "logout": "logout", "logoff": "logout",
    "postal": "zip", "postcode": "zip", "confirmation": "confirm", "confirmed": "confirm",
    "image": "images", "picture": "images", "pictures": "images", "price": "prices",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_safe_path(raw_path: str) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("A non-empty project-relative path is required.")
    candidate = Path(raw_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("Absolute paths and parent-directory traversal are not allowed.")
    return candidate


def _extract_requirement_units(requirement_text: str) -> list[dict[str, Any]]:
    """Extract requirement statements from common Markdown sections without LLM inference."""
    if not isinstance(requirement_text, str) or not requirement_text.strip():
        return []

    units: list[dict[str, Any]] = []
    active_section = "General requirements"
    active = False
    capture_paragraph = False
    paragraph_lines: list[str] = []

    def add(text: str, section: str, line_number: int) -> None:
        normalized = re.sub(r"\s+", " ", text).strip(" -*\t")
        if not normalized:
            return
        if any(item["text"].casefold() == normalized.casefold() for item in units):
            return
        units.append({
            "requirementId": f"REQ-{len(units) + 1:03d}",
            "section": section,
            "text": normalized[:1200],
            "sourceLine": line_number,
        })

    lines = requirement_text.splitlines()
    for index, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            if paragraph_lines:
                add(" ".join(paragraph_lines), active_section, index - len(paragraph_lines))
                paragraph_lines = []
            active_section = heading.group(1).strip()
            lowered = active_section.casefold()
            active = any(key in lowered for key in (
                "user story", "acceptance", "requirement", "business rule",
                "api test scope", "non-functional", "functional scope",
            ))
            capture_paragraph = any(key in lowered for key in ("user story", "api test scope"))
            continue

        if not line:
            if paragraph_lines:
                add(" ".join(paragraph_lines), active_section, index - len(paragraph_lines))
                paragraph_lines = []
            continue

        bullet = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)(.+)$", line)
        if active and bullet:
            if paragraph_lines:
                add(" ".join(paragraph_lines), active_section, index - len(paragraph_lines))
                paragraph_lines = []
            add(bullet.group(1), active_section, index)
        elif active and capture_paragraph:
            paragraph_lines.append(line)
        elif active and not bullet and line.lower().startswith(("feature:", "as a ")):
            add(line, active_section, index)

    if paragraph_lines:
        add(" ".join(paragraph_lines), active_section, len(lines) - len(paragraph_lines) + 1)

    if not units:
        # Conservative fallback: retain up to 20 non-heading statements as traceable
        # source units, explicitly without claiming semantic completeness.
        for index, raw_line in enumerate(lines, start=1):
            line = raw_line.strip()
            if line and not line.startswith("#"):
                add(line, "Unclassified requirement text", index)
                if len(units) >= 20:
                    break
    return units[:100]


def _tokens(text: str) -> set[str]:
    raw = re.findall(r"[a-z0-9]+", str(text).casefold())
    normalized = {SYNONYMS.get(token, token) for token in raw}
    return {token for token in normalized if len(token) > 2 and token not in STOP_WORDS}


def _build_traceability(
    requirement_units: list[dict[str, Any]],
    catalog: dict[str, list[dict[str, Any]]],
    project_root: Path,
    workflow_artifacts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create transparent heuristic candidate links; never mark links verified."""
    tests: list[dict[str, Any]] = []
    linked_paths = {item.get("path") for item in (workflow_artifacts or []) if item.get("path")}
    execution_results: dict[str, dict[str, Any]] = {}
    execution_report = project_root / "reports" / "results.json"
    execution_report_relative = execution_report.relative_to(project_root).as_posix()
    if execution_report.is_file() and execution_report_relative in linked_paths:
        try:
            report_data = json.loads(execution_report.read_text(encoding="utf-8"))
            def walk_suites(suites: list[dict[str, Any]]) -> None:
                for suite in suites or []:
                    for spec in suite.get("specs", []) or []:
                        for reported_test in spec.get("tests", []) or []:
                            title = str(reported_test.get("title", ""))
                            id_match = re.search(r"\b(?:UI|API)\d{3}\b", title.upper())
                            if not id_match:
                                continue
                            attempts = reported_test.get("results", []) or []
                            final_attempt = attempts[-1] if attempts else {}
                            execution_results[id_match.group(0)] = {
                                "title": title,
                                "status": final_attempt.get("status", reported_test.get("status", "UNKNOWN")).upper(),
                                "attemptCount": len(attempts),
                                "evidencePath": execution_report_relative,
                                "verifiedByExecution": bool(attempts),
                            }
                    walk_suites(suite.get("suites", []) or [])
            walk_suites(report_data.get("suites", []) or [])
        except (OSError, json.JSONDecodeError, TypeError):
            execution_results = {}
    for layer in ("ui", "api"):
        for case in catalog.get(layer, []) or []:
            test_id = str(case.get("id", "")).upper()
            title = str(case.get("title", ""))
            test_tokens = _tokens(f"{test_id} {title}")
            requirement_links: list[dict[str, Any]] = []
            for requirement in requirement_units:
                req_tokens = _tokens(requirement.get("text", ""))
                overlap = sorted(req_tokens & test_tokens)
                if len(overlap) >= 2:
                    denominator = max(1, min(len(req_tokens), len(test_tokens)))
                    confidence = round(min(1.0, len(overlap) / denominator), 2)
                    requirement_links.append({
                        "requirementId": requirement["requirementId"],
                        "matchType": "HEURISTIC_KEYWORD_CANDIDATE",
                        "confidence": confidence,
                        "matchedTerms": overlap,
                        "verified": False,
                    })
            lower_id = test_id.lower()
            script_path = project_root / "artifacts" / "script-proposals" / f"{lower_id}-proposal.ts"
            validation_path = project_root / "artifacts" / "script-validation" / f"{lower_id}-validation.json"
            proposal = None
            if script_path.is_file() and script_path.relative_to(project_root).as_posix() in linked_paths:
                proposal = {
                    "path": script_path.relative_to(project_root).as_posix(),
                    "sha256": _file_hash(script_path),
                    "status": "DRAFT_REVIEW_REQUIRED",
                }
            # The pipeline's current manifest emits one generic representative UI
            # draft. Associate it only with the first UI catalog case, never all cases.
            pipeline_draft = project_root / "artifacts" / "script-generation-proposal.ts"
            first_ui_id = str((catalog.get("ui") or [{}])[0].get("id", "")).upper()
            pipeline_draft_relative = pipeline_draft.relative_to(project_root).as_posix()
            if not proposal and layer == "ui" and test_id == first_ui_id and pipeline_draft.is_file() and pipeline_draft_relative in linked_paths:
                proposal = {
                    "path": pipeline_draft_relative,
                    "sha256": _file_hash(pipeline_draft),
                    "status": "DRAFT_REVIEW_REQUIRED",
                    "mappingNote": "Pipeline representative UI draft; mapped only to the first UI catalog case.",
                }
            validation = None
            if validation_path.is_file() and validation_path.relative_to(project_root).as_posix() in linked_paths:
                try:
                    validation_data = json.loads(validation_path.read_text(encoding="utf-8"))
                    validation = {
                        "path": validation_path.relative_to(project_root).as_posix(),
                        "status": validation_data.get("status", "UNKNOWN"),
                        "sha256": _file_hash(validation_path),
                    }
                except (OSError, json.JSONDecodeError):
                    validation = {"path": validation_path.relative_to(project_root).as_posix(), "status": "UNREADABLE"}

            tests.append({
                "testId": test_id,
                "title": title,
                "layer": layer,
                "requirementLinks": requirement_links,
                "candidateRequirementIds": [item["requirementId"] for item in requirement_links],
                "verifiedRequirementIds": [],
                "scriptProposal": proposal,
                "staticValidation": validation,
                "executionResult": execution_results.get(test_id),
            })

    requirements = []
    for unit in requirement_units:
        matching_tests = [
            test["testId"] for test in tests
            if unit["requirementId"] in test["candidateRequirementIds"]
        ]
        requirements.append({
            **unit,
            "candidateTestIds": matching_tests,
            "verifiedTestIds": [],
            "coverageAssessment": "CANDIDATE_MATCHES_REQUIRE_HUMAN_REVIEW" if matching_tests else "NO_HEURISTIC_MATCH_REVIEW_REQUIRED",
            "matchingMethod": "normalized keyword and synonym overlap; not semantic or verified coverage",
        })

    return {
        "generatedAt": _now(),
        "matchingMethod": "deterministic keyword/synonym candidate matching",
        "importantLimitation": (
            "Candidate links are suggestions for human review, not verified requirement coverage. "
            "Catalog titles and limited metadata are insufficient to certify coverage."
        ),
        "requirements": requirements,
        "tests": tests,
        "summary": {
            "requirementCount": len(requirements),
            "testCount": len(tests),
            "requirementsWithCandidateMatches": sum(bool(item["candidateTestIds"]) for item in requirements),
            "requirementsWithoutCandidateMatches": sum(not item["candidateTestIds"] for item in requirements),
            "verifiedLinks": 0,
            "candidateLinks": sum(len(item["candidateTestIds"]) for item in requirements),
            "testsWithExecutionEvidence": len(execution_results),
        },
    }


class WorkflowManager:
    """Atomic JSON-backed workflow state manager rooted in the project directory."""

    _thread_lock = threading.RLock()

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root).resolve()
        self.workflow_root = (self.project_root / WORKFLOW_DIR).resolve()
        if self.project_root not in self.workflow_root.parents:
            raise ValueError("Workflow directory must remain inside the project root.")
        self.workflow_root.mkdir(parents=True, exist_ok=True)

    def _workflow_path(self, workflow_id: str) -> Path:
        if not isinstance(workflow_id, str) or not WORKFLOW_ID_PATTERN.fullmatch(workflow_id.strip().upper()):
            raise ValueError("workflow_id must look like QA-WF-20261224-A1B2C3.")
        path = self.workflow_root / f"{workflow_id.strip().upper()}.json"
        if self.workflow_root not in path.resolve().parents:
            raise ValueError("Invalid workflow path.")
        return path

    def _write(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._thread_lock:
            fd, temporary_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, indent=2, ensure_ascii=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary_name, path)
            except Exception:
                try:
                    os.unlink(temporary_name)
                except OSError:
                    pass
                raise

    def _read(self, workflow_id: str) -> dict[str, Any]:
        path = self._workflow_path(workflow_id)
        if not path.is_file():
            raise FileNotFoundError(f"QA workflow '{workflow_id}' was not found.")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Workflow '{workflow_id}' contains unreadable state: {exc}") from exc
        if not isinstance(data, dict) or data.get("workflowId") != workflow_id.upper():
            raise ValueError("Workflow state file failed identity validation.")
        return data

    def _save(self, workflow: dict[str, Any], event_type: str, detail: dict[str, Any] | None = None) -> dict[str, Any]:
        workflow["updatedAt"] = _now()
        workflow["revision"] = int(workflow.get("revision", 0)) + 1
        workflow["nextActions"] = self.next_actions(workflow)
        events = workflow.setdefault("events", [])
        events.append({"timestamp": workflow["updatedAt"], "event": event_type, "detail": detail or {}})
        workflow["events"] = events[-250:]
        self._write(self._workflow_path(workflow["workflowId"]), workflow)
        return workflow

    def create(
        self,
        name: str,
        requirement_text: str,
        requirement_source: str = "provided_requirement",
    ) -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("Workflow name must contain 1–120 characters.")
        if not isinstance(requirement_text, str) or not requirement_text.strip() or len(requirement_text) > 200_000:
            raise ValueError("Requirement text must contain 1–200,000 characters.")
        safe_source = str(requirement_source or "provided_requirement")[:300]
        now = datetime.now(timezone.utc)
        workflow_id = f"QA-WF-{now.strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
        requirement_units = _extract_requirement_units(requirement_text)
        workflow = {
            "schemaVersion": 1,
            "workflowId": workflow_id,
            "name": name.strip(),
            "status": "ACTIVE",
            "createdAt": now.isoformat(),
            "updatedAt": now.isoformat(),
            "revision": 1,
            "requirementSnapshot": {
                "source": safe_source,
                "sha256": hashlib.sha256(requirement_text.encode("utf-8")).hexdigest(),
                "characterCount": len(requirement_text),
                "requirements": requirement_units,
            },
            "stages": {
                stage: {
                    "label": STAGE_LABELS[stage],
                    "status": "NOT_STARTED",
                    "startedAt": None,
                    "completedAt": None,
                    "artifactRefs": [],
                    "summary": None,
                    "blockers": [],
                }
                for stage in STAGE_ORDER
            },
            "artifacts": [],
            "traceability": None,
            "events": [{"timestamp": now.isoformat(), "event": "WORKFLOW_CREATED", "detail": {"requirementCount": len(requirement_units)}}],
            "safety": {
                "generatedCodeExecutionPerformed": False,
                "maintainedSourcesModifiedByWorkflowManager": False,
                "humanApprovalRequiredForExecution": True,
                "supervisorExecutionToolExposed": False,
            },
        }
        workflow["nextActions"] = self.next_actions(workflow)
        self._write(self._workflow_path(workflow_id), workflow)
        return workflow

    def create_from_file(self, name: str, requirement_file: str = "requirements/ecommerce-requirement.md") -> dict[str, Any]:
        relative = _relative_safe_path(requirement_file)
        if relative.parts[0] != "requirements":
            raise ValueError("requirement_file must refer to a file inside requirements/.")
        source = (self.project_root / relative).resolve()
        requirements_root = (self.project_root / "requirements").resolve()
        if requirements_root not in source.parents or not source.is_file():
            raise ValueError("Requirement file was not found under requirements/.")
        if source.stat().st_size > 200_000:
            raise ValueError("Requirement file exceeds the 200 KB limit.")
        return self.create(name, source.read_text(encoding="utf-8"), relative.as_posix())

    def load_requirement_source(self, workflow_id: str) -> tuple[str, str]:
        """Reload the exact requirements file captured by a workflow snapshot.

        A changed source file or a workflow created from inline text requires the
        caller to provide an explicit replacement requirement; this avoids silently
        changing the workflow's source of truth on resume.
        """
        workflow = self._read(workflow_id)
        snapshot = workflow.get("requirementSnapshot", {})
        source = snapshot.get("source")
        try:
            relative = _relative_safe_path(source)
        except ValueError as exc:
            raise ValueError(
                "This workflow does not reference a reloadable requirements file. "
                "Supply an explicit requirement file/text when resuming it."
            ) from exc
        if not relative.parts or relative.parts[0] != "requirements":
            raise ValueError(
                "This workflow was not created from a file under requirements/. "
                "Supply an explicit requirement file/text when resuming it."
            )
        source_path = (self.project_root / relative).resolve()
        requirements_root = (self.project_root / "requirements").resolve()
        if requirements_root not in source_path.parents or not source_path.is_file():
            raise FileNotFoundError("The workflow's original requirements file is no longer available.")
        if source_path.stat().st_size > 200_000:
            raise ValueError("The workflow's requirements file exceeds the 200 KB limit.")
        content = source_path.read_text(encoding="utf-8")
        current_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if current_hash != snapshot.get("sha256"):
            raise ValueError(
                "The requirements file has changed since this workflow was created. "
                "Pass the updated file explicitly to start a deliberate new requirement snapshot."
            )
        return content, relative.as_posix()

    def get(self, workflow_id: str) -> dict[str, Any]:
        workflow = self._read(workflow_id)
        workflow["nextActions"] = self.next_actions(workflow)
        return workflow

    def list_workflows(self, limit: int = 20) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100.")
        items = []
        for path in self.workflow_root.glob("QA-WF-*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append({
                    "workflowId": data.get("workflowId"),
                    "name": data.get("name"),
                    "status": data.get("status"),
                    "createdAt": data.get("createdAt"),
                    "updatedAt": data.get("updatedAt"),
                    "revision": data.get("revision"),
                })
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(items, key=lambda item: item.get("updatedAt") or "", reverse=True)[:limit]

    def _artifact_ref(self, relative_path: str, stage: str) -> dict[str, Any] | None:
        relative = _relative_safe_path(relative_path)
        resolved = (self.project_root / relative).resolve()
        allowed_roots = [(self.project_root / "artifacts").resolve(), (self.project_root / "reports").resolve()]
        if not any(root == resolved or root in resolved.parents for root in allowed_roots):
            raise ValueError("Workflow artifacts must be stored under artifacts/ or reports/.")
        if not resolved.is_file():
            return None
        return {
            "path": resolved.relative_to(self.project_root).as_posix(),
            "stage": stage,
            "sha256": _file_hash(resolved),
            "sizeBytes": resolved.stat().st_size,
            "recordedAt": _now(),
        }

    def begin_run(
        self,
        workflow_id: str,
        requirement_text: str,
        requirement_source: str = "provided_requirement",
    ) -> dict[str, Any]:
        """Start a fresh pipeline run within an existing workflow, preserving history."""
        self.update_requirement_snapshot(workflow_id, requirement_text, requirement_source)
        workflow = self._read(workflow_id)
        workflow["currentRunId"] = f"RUN-{uuid4().hex[:12].upper()}"
        workflow["stages"] = {
            stage: {
                "label": STAGE_LABELS[stage],
                "status": "NOT_STARTED",
                "startedAt": None,
                "completedAt": None,
                "artifactRefs": [],
                "summary": None,
                "blockers": [],
            }
            for stage in STAGE_ORDER
        }
        workflow["artifacts"] = []
        workflow["traceability"] = None
        workflow["status"] = "ACTIVE"
        workflow["blockedBy"] = []
        return self._save(workflow, "PIPELINE_RUN_STARTED", {"runId": workflow["currentRunId"]})

    def start_stage(self, workflow_id: str, stage: str, summary: str | None = None) -> dict[str, Any]:
        stage = str(stage).upper()
        if stage not in STAGE_ORDER:
            raise ValueError(f"Unknown workflow stage: {stage}")
        workflow = self._read(workflow_id)
        item = workflow["stages"][stage]
        item["status"] = "IN_PROGRESS"
        item["startedAt"] = item.get("startedAt") or _now()
        item["summary"] = summary or item.get("summary")
        workflow["status"] = "ACTIVE"
        workflow["blockedBy"] = []
        self._save(workflow, "STAGE_STARTED", {"stage": stage})
        return workflow

    @staticmethod
    def _recalculate_workflow_status(workflow: dict[str, Any]) -> None:
        """Derive the workflow's aggregate status exclusively from stage evidence."""
        statuses = {key: value["status"] for key, value in workflow["stages"].items()}
        blocked = [key for key, value in statuses.items() if value == "BLOCKED"]
        if statuses.get("REPORTING") == "COMPLETED" and blocked:
            workflow["status"] = "COMPLETED_WITH_BLOCKERS"
            workflow["blockedBy"] = blocked
        elif statuses.get("REPORTING") == "COMPLETED" and any(value == "REVIEW_REQUIRED" for value in statuses.values()):
            workflow["status"] = "COMPLETED_WITH_REVIEW"
            workflow["blockedBy"] = []
        elif blocked:
            workflow["status"] = "BLOCKED"
            workflow["blockedBy"] = blocked
        elif any(value == "REVIEW_REQUIRED" for value in statuses.values()):
            workflow["status"] = "REVIEW_REQUIRED"
            workflow["blockedBy"] = []
        elif statuses.get("REPORTING") == "COMPLETED":
            workflow["status"] = "COMPLETED"
            workflow["blockedBy"] = []
        elif statuses.get("EXECUTION") == "NOT_RUN" and all(
            statuses[key] in {"COMPLETED", "SKIPPED", "NOT_AVAILABLE"}
            for key in STAGE_ORDER[:6]
        ):
            workflow["status"] = "READY_FOR_EXECUTION"
            workflow["blockedBy"] = []
        else:
            workflow["status"] = "ACTIVE"
            workflow["blockedBy"] = []

    def finish_stage(
        self,
        workflow_id: str,
        stage: str,
        status: str = "COMPLETED",
        artifact_paths: list[str] | None = None,
        summary: str | None = None,
        blockers: list[str] | None = None,
    ) -> dict[str, Any]:
        stage = str(stage).upper()
        status = str(status).upper()
        if stage not in STAGE_ORDER:
            raise ValueError(f"Unknown workflow stage: {stage}")
        if status not in STAGE_STATUSES or status == "IN_PROGRESS":
            raise ValueError(f"Invalid completed stage status: {status}")
        workflow = self._read(workflow_id)
        stage_state = workflow["stages"][stage]
        stage_state["status"] = status
        stage_state["completedAt"] = _now() if status in {"COMPLETED", "REVIEW_REQUIRED", "BLOCKED", "SKIPPED", "NOT_RUN", "NOT_AVAILABLE"} else None
        stage_state["summary"] = (summary or "")[:2000] if summary else stage_state.get("summary")
        stage_state["blockers"] = [str(item)[:500] for item in (blockers or [])][:20]
        if stage in {"TEST_CASE_GENERATION", "SCRIPT_GENERATION", "STATIC_VALIDATION"} or (
            stage == "EXECUTION" and status not in {"NOT_RUN", "SKIPPED", "NOT_AVAILABLE"}
        ):
            # A skipped execution stage has no new evidence and must not erase the
            # requirement/test traceability built during a --no-execute pipeline run.
            workflow["traceability"] = None
        for raw_path in artifact_paths or []:
            reference = self._artifact_ref(raw_path, stage)
            if reference:
                existing = {item.get("path"): item for item in workflow.setdefault("artifacts", [])}
                existing[reference["path"]] = reference
                workflow["artifacts"] = list(existing.values())
                refs = {item.get("path") for item in stage_state.setdefault("artifactRefs", [])}
                if reference["path"] not in refs:
                    stage_state["artifactRefs"].append(reference)
        self._recalculate_workflow_status(workflow)
        self._save(workflow, "STAGE_FINISHED", {"stage": stage, "status": status})
        return workflow

    def update_requirement_snapshot(
        self, workflow_id: str, requirement_text: str, requirement_source: str = "provided_requirement"
    ) -> dict[str, Any]:
        if not isinstance(requirement_text, str) or not requirement_text.strip() or len(requirement_text) > 200_000:
            raise ValueError("Requirement text must contain 1–200,000 characters.")
        workflow = self._read(workflow_id)
        snapshot = workflow["requirementSnapshot"]
        new_hash = hashlib.sha256(requirement_text.encode("utf-8")).hexdigest()
        changed = snapshot.get("sha256") != new_hash
        if changed:
            snapshot.update({
                "source": str(requirement_source or "provided_requirement")[:300],
                "sha256": new_hash,
                "characterCount": len(requirement_text),
                "requirements": _extract_requirement_units(requirement_text),
            })
            workflow["traceability"] = None
            self._save(workflow, "REQUIREMENT_SNAPSHOT_CHANGED", {"traceabilityInvalidated": True})
        return workflow

    def build_traceability(self, workflow_id: str) -> dict[str, Any]:
        workflow = self._read(workflow_id)
        catalog_path = self.project_root / "test-data" / "test-catalog.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.is_file() else {"ui": [], "api": []}
        traceability = _build_traceability(
            workflow.get("requirementSnapshot", {}).get("requirements", []),
            catalog,
            self.project_root,
            workflow.get("artifacts", []),
        )
        workflow["traceability"] = traceability
        self._save(workflow, "TRACEABILITY_REFRESHED", traceability.get("summary", {}))
        return traceability

    def record_artifact(
        self,
        workflow_id: str,
        stage: str,
        artifact_path: str,
        *,
        status: str = "COMPLETED",
        summary: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Associate an existing artifact with a workflow after validating its path."""
        stage = str(stage).upper()
        status = str(status).upper()
        if stage not in STAGE_ORDER:
            raise ValueError(f"Unknown workflow stage: {stage}")
        if status not in STAGE_STATUSES or status == "IN_PROGRESS":
            raise ValueError(f"Invalid artifact stage status: {status}")
        workflow = self._read(workflow_id)
        reference = self._artifact_ref(artifact_path, stage)
        if reference is None:
            raise FileNotFoundError(f"Workflow artifact does not exist: {artifact_path}")
        if metadata:
            # Metadata is deliberately bounded and does not store source contents.
            reference["metadata"] = {
                str(key)[:80]: value for key, value in list(metadata.items())[:20]
                if isinstance(value, (str, int, float, bool)) or value is None
            }
        workflow["traceability"] = None
        existing = {item.get("path"): item for item in workflow.setdefault("artifacts", [])}
        existing[reference["path"]] = reference
        workflow["artifacts"] = list(existing.values())
        stage_state = workflow["stages"][stage]
        refs = {item.get("path"): item for item in stage_state.setdefault("artifactRefs", [])}
        refs[reference["path"]] = reference
        stage_state["artifactRefs"] = list(refs.values())
        stage_state["status"] = status
        stage_state["completedAt"] = _now()
        if summary:
            stage_state["summary"] = str(summary)[:2000]
        self._recalculate_workflow_status(workflow)
        self._save(workflow, "ARTIFACT_LINKED", {"stage": stage, "path": reference["path"], "status": status})
        return workflow

    def sync_from_artifacts(self, workflow_id: str) -> dict[str, Any]:
        """Refresh workflow stage/artifact evidence from known project output paths only."""
        workflow = self._read(workflow_id)
        pipeline_summary_path = self.project_root / "artifacts" / "pipeline-summary.json"
        pipeline_matches = False
        if pipeline_summary_path.is_file():
            try:
                pipeline_summary = json.loads(pipeline_summary_path.read_text(encoding="utf-8"))
                pipeline_matches = (
                    pipeline_summary.get("workflowId") == workflow_id.upper()
                    and bool(workflow.get("currentRunId"))
                    and pipeline_summary.get("workflowRunId") == workflow.get("currentRunId")
                )
            except (OSError, json.JSONDecodeError):
                pipeline_matches = False
        path_map = ({
            "REQUIREMENT_ANALYSIS": ["artifacts/requirement-analysis.json"],
            "SCOPE_IDENTIFICATION": ["artifacts/test-scope.json"],
            "TEST_CASE_GENERATION": ["artifacts/generated-test-cases.json"],
            "TEST_REVIEW": ["artifacts/test-review.json"],
            "SCRIPT_GENERATION": ["artifacts/script-generation-manifest.json", "artifacts/script-generation-proposal.ts"],
            "STATIC_VALIDATION": ["artifacts/static-validation-summary.json"],
            "EXECUTION": ["artifacts/execution-agent-result.json", "reports/results.json"],
            "FAILURE_ANALYSIS": ["artifacts/failure-analysis.json"],
            "REPORTING": ["artifacts/reporting-agent-result.json", "reports/smart-ai-report.md"],
        } if pipeline_matches else {})
        for stage, candidates in path_map.items():
            refs = []
            for relative in candidates:
                ref = self._artifact_ref(relative, stage)
                if ref:
                    refs.append(ref)
                    existing = {item.get("path"): item for item in workflow.setdefault("artifacts", [])}
                    existing[ref["path"]] = ref
                    workflow["artifacts"] = list(existing.values())
            if refs and workflow["stages"][stage]["status"] in {"NOT_STARTED", "NOT_AVAILABLE"}:
                evidence_status = "COMPLETED"
                evidence_file = next(
                    (self.project_root / relative for relative in candidates if (self.project_root / relative).is_file()),
                    None,
                )
                if stage == "TEST_REVIEW" and evidence_file:
                    data = json.loads(evidence_file.read_text(encoding="utf-8"))
                    evidence_status = "COMPLETED" if data.get("status") == "PASS" else "BLOCKED"
                elif stage == "STATIC_VALIDATION" and evidence_file:
                    data = json.loads(evidence_file.read_text(encoding="utf-8"))
                    evidence_status = {
                        "STATIC_CHECKS_PASSED": "COMPLETED",
                        "REVIEW_REQUIRED": "REVIEW_REQUIRED",
                        "BLOCKED": "BLOCKED",
                    }.get(data.get("status"), "NOT_AVAILABLE")
                elif stage == "EXECUTION" and evidence_file:
                    data = json.loads(evidence_file.read_text(encoding="utf-8"))
                    evidence_status = "COMPLETED" if data.get("status") in {"PASS", "FAIL"} else "BLOCKED"
                workflow["stages"][stage].update({
                    "status": evidence_status,
                    "completedAt": _now(),
                    "artifactRefs": refs,
                })
        traceability = _build_traceability(
            workflow.get("requirementSnapshot", {}).get("requirements", []),
            json.loads((self.project_root / "test-data" / "test-catalog.json").read_text(encoding="utf-8")),
            self.project_root,
            workflow.get("artifacts", []),
        )
        workflow["traceability"] = traceability
        self._recalculate_workflow_status(workflow)
        self._save(workflow, "WORKFLOW_SYNCED_FROM_ARTIFACTS", {"artifactCount": len(workflow.get("artifacts", []))})
        return workflow

    @staticmethod
    def next_actions(workflow: dict[str, Any]) -> list[dict[str, str]]:
        stages = workflow.get("stages", {})
        for stage in STAGE_ORDER:
            status = stages.get(stage, {}).get("status", "NOT_STARTED")
            if status == "BLOCKED":
                return [{"action": "Resolve stage blockers", "stage": stage, "reason": "The stage is blocked; review its recorded blockers before continuing."}]
            if status == "REVIEW_REQUIRED":
                return [{"action": "Complete human review", "stage": stage, "reason": "Static or artifact review is required; the workflow manager does not approve drafts."}]
            if status in {"NOT_STARTED", "IN_PROGRESS", "NOT_AVAILABLE", "NOT_RUN"}:
                if stage == "REQUIREMENT_ANALYSIS":
                    action = "Run the pipeline with this workflow ID"
                elif stage == "EXECUTION":
                    action = "Run the maintained suite only through the existing approved execution path"
                else:
                    action = f"Complete {STAGE_LABELS[stage].lower()}"
                return [{"action": action, "stage": stage, "reason": f"Current stage status is {status}."}]
        return [{"action": "Review the completed workflow and traceability report", "stage": "REPORTING", "reason": "All recorded workflow stages have terminal statuses."}]

    def traceability(self, workflow_id: str) -> dict[str, Any]:
        workflow = self._read(workflow_id)
        if workflow.get("traceability") is None:
            return self.build_traceability(workflow_id)
        return workflow["traceability"]
