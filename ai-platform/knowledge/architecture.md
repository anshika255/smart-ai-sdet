# Framework architecture knowledge

The platform is hybrid. Playwright Test is the deterministic execution engine for UI and API checks. Python agents orchestrate requirements, scope, test catalog review, script mapping, execution, failure analysis and reporting. The LLM is optional and advisory. Deterministic fallbacks keep the workflow usable without a model key.

MCP host/client/server are separate roles: an AI host owns MCP clients; clients connect to servers; servers expose tools, resources and prompts. MCP does not itself reason or replace REST APIs. The demo MCP server exposes a limited, auditable set of tools.

Use deterministic assertions for expected results. AI may explain failures but must not silently remove assertions, skip tests or change expected outcomes. Require human review for generated code changes and destructive operations.
