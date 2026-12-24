
"""Extended functional and negative tests for Smart AI SDET MCP."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from mcp_client.client import MCPToolClient


passed = 0
failed = 0


def check(name: str, condition: bool, details: str = ""):
    global passed, failed

    if condition:
        passed += 1
        print(f"PASS: {name}")
    else:
        failed += 1
        print(f"FAIL: {name} - {details}")


async def expect_error(name, operation):
    try:
        await operation()
        check(name, False, "Expected an error but the call succeeded")
    except Exception as exc:
        check(name, True, str(exc))


async def main():
    global passed, failed

    async with MCPToolClient() as client:

        print("\n========== MCP TOOL DISCOVERY ==========")

        tools = await client.list_tools()
        names = {tool["name"] for tool in tools}

        expected = {
            "read_requirements",
            "read_test_catalog",
            "search_framework_knowledge",
            "get_test_case",
            "get_pipeline_summary",
            "get_execution_result",
            "read_execution_report",
            "run_test_suite",
            "get_automation_framework_structure",
            "generate_test_script_proposal",
            "get_generated_script_proposal",
            "validate_generated_script",
            "get_script_validation_result",
            "generate_test_case_proposals",
            "get_test_case_proposal",
            "generate_test_script_proposals",
        }

        check("All sixteen MCP tools discovered", expected.issubset(names))

        print("\n========== READ-ONLY FUNCTIONAL TESTS ==========")

        requirements = await client.call_tool("read_requirements")
        check("Read requirements", bool(requirements.strip()))

        catalog = await client.call_tool(
            "read_test_catalog", {"layer": "all"}
        )
        catalog_data = json.loads(catalog)

        check("Read complete test catalog", isinstance(catalog_data, dict))
        check("Catalog contains UI tests", "ui" in catalog_data)
        check("Catalog contains API tests", "api" in catalog_data)

        ui_catalog = await client.call_tool(
            "read_test_catalog", {"layer": "ui"}
        )
        check("Read UI-only catalog", "ui" in json.loads(ui_catalog))

        api_catalog = await client.call_tool(
            "read_test_catalog", {"layer": "api"}
        )
        check("Read API-only catalog", "api" in json.loads(api_catalog))

        test_case = await client.call_tool(
            "get_test_case", {"test_id": "UI001"}
        )
        case_data = json.loads(test_case)

        check(
            "Retrieve UI001",
            case_data.get("id", "").upper() == "UI001"
        )

        unknown_case = await client.call_tool(
            "get_test_case", {"test_id": "UNKNOWN999"}
        )
        unknown_data = json.loads(unknown_case)

        check(
            "Unknown test ID handled",
            unknown_data.get("found") is False
        )

        knowledge = await client.call_tool(
            "search_framework_knowledge",
            {"query": "Playwright automation", "top_k": 3}
        )

        knowledge_data = json.loads(knowledge)

        check(
            "Knowledge search returns valid JSON",
            isinstance(knowledge_data, list)
        )

        pipeline = await client.call_tool("get_pipeline_summary")
        check("Pipeline summary responds", bool(pipeline.strip()))

        execution = await client.call_tool("get_execution_result")
        check("Execution result responds", bool(execution.strip()))

        report = await client.call_tool("read_execution_report")
        check("Execution report responds", bool(report.strip()))

        print("\n========== AUTOMATION ASSISTANCE TESTS ========== ")

        framework = await client.call_tool("get_automation_framework_structure")
        framework_data = json.loads(framework)
        check(
            "Automation framework structure is available",
            framework_data.get("automationFramework") == "Playwright Test with TypeScript",
        )

        unknown_proposal = json.loads(await client.call_tool(
            "generate_test_script_proposal", {"test_id": "UI999"}
        ))
        check("Unknown test ID does not start code generation", unknown_proposal.get("found") is False)

        proposal = json.loads(await client.call_tool(
            "get_generated_script_proposal", {"test_id": "UI001"}
        ))
        check("Proposal retrieval returns structured availability", "available" in proposal)

        validation = json.loads(await client.call_tool(
            "validate_generated_script", {"test_id": "UI001"}
        ))
        check(
            "Proposal validator responds without execution",
            validation.get("available") is False or "status" in validation,
        )

        validation_result = json.loads(await client.call_tool(
            "get_script_validation_result", {"test_id": "UI001"}
        ))
        check(
            "Validation result retrieval responds",
            validation_result.get("available") is False or "status" in validation_result,
        )

        print("\n========== INPUT VALIDATION TESTS ==========")

        await expect_error(
            "Invalid catalog layer rejected",
            lambda: client.call_tool(
                "read_test_catalog", {"layer": "invalid"}
            )
        )

        await expect_error(
            "Empty knowledge query rejected",
            lambda: client.call_tool(
                "search_framework_knowledge",
                {"query": "", "top_k": 3}
            )
        )

        await expect_error(
            "Invalid top_k rejected",
            lambda: client.call_tool(
                "search_framework_knowledge",
                {"query": "Playwright", "top_k": 0}
            )
        )

        await expect_error(
            "Invalid execution suite rejected",
            lambda: client.call_tool(
                "run_test_suite",
                {"suite": "invalid", "approval": ""}
            )
        )

        print("\n========== EXECUTION SECURITY TESTS ==========")

        # This request intentionally has no approval token.
        # It must be rejected before pipeline execution.
        await expect_error(
            "Execution without approval rejected",
            lambda: client.call_tool(
                "run_test_suite",
                {"suite": "all", "approval": ""}
            )
        )

        await expect_error(
            "Unsafe test ID rejected by automation proposal lookup",
            lambda: client.call_tool(
                "get_generated_script_proposal", {"test_id": "../UI001"}
            )
        )

        print("\n========== FINAL RESULTS ==========")
        print(f"Passed: {passed}")
        print(f"Failed: {failed}")
        print(f"Total:  {passed + failed}")

        if failed:
            raise AssertionError(
                f"{failed} MCP validation checks failed."
            )

        print("\nMCP VALIDATION: ALL CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
