"""Policy checks and audit logging for MCP tool execution."""
from __future__ import annotations

import json
import hmac
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def load_policy(project_root: Path) -> dict[str, Any]:
    path = project_root / "config" / "ai-policy.json"
    if not path.exists():
        raise RuntimeError(f"AI policy file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_tool_allowed(project_root: Path, tool_name: str) -> dict[str, Any]:
    policy = load_policy(project_root)
    allowed = set(policy.get("allowedTools", []))
    if tool_name not in allowed:
        raise PermissionError(f"MCP tool '{tool_name}' is not allowed by config/ai-policy.json")
    return policy


def ensure_execution_approved(project_root: Path, approval: str) -> dict[str, Any]:
    policy = load_policy(project_root)
    if policy.get("requireHumanApprovalForExecution", True):
        expected = os.getenv("MCP_EXECUTION_APPROVAL_TOKEN", "")
        if not expected:
            raise PermissionError(
                "Test execution is disabled: configure MCP_EXECUTION_APPROVAL_TOKEN "
                "in the MCP server environment before enabling execution."
            )
        if not approval or not hmac.compare_digest(approval, expected):
            raise PermissionError(
                "Test execution requires the approval token supplied by the human/MCP host."
            )
    return policy


def ensure_demo_targets(project_root: Path, policy: dict[str, Any], suite: str = "all") -> None:
    """Block unknown/production hosts unless policy explicitly permits them."""
    env_file = project_root / ".env"
    # The MCP server loads .env before calling this function. Values are read
    # from the process environment to match the actual Playwright target.
    import os
    env_name = os.getenv("TEST_ENV", "local")
    configs_path = project_root / "config" / "environments.json"
    configs = json.loads(configs_path.read_text(encoding="utf-8"))
    target = configs.get(env_name)
    if not target:
        raise PermissionError(f"Unknown TEST_ENV '{env_name}'. Execution blocked.")

    urls = [
        os.getenv("UI_BASE_URL") or target.get("uiBaseUrl", ""),
        os.getenv("API_BASE_URL") or target.get("apiBaseUrl", ""),
    ]
    allowed_hosts = {h.lower() for h in policy.get("allowedTargetHosts", [])}
    for url in urls:
        host = (urlparse(url).hostname or "").lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            continue
        if host not in allowed_hosts and not policy.get("allowProductionTargets", False):
            raise PermissionError(
                f"Target host '{host or 'missing'}' is not allowlisted. "
                "Execution blocked by AI policy."
            )


def audit_tool_call(project_root: Path, tool_name: str, arguments: dict[str, Any],
                    status: str, detail: str = "") -> None:
    """Append a minimal audit event; never persist API keys or environment values."""
    path = project_root / "artifacts" / "mcp-audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_args = {
        key: value for key, value in arguments.items()
        if key.lower() not in {"api_key", "token", "password", "secret", "authorization"}
    }
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool": tool_name,
        "arguments": safe_args,
        "status": status,
        "detail": detail[:500],
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
