# Smart AI SDET Platform — End-to-End Working Project

A hybrid UI + API automation framework with a Python agentic orchestration layer, optional LLM integration, a local retrieval layer, and an MCP server. It includes **50 executable UI tests + 50 executable API tests**.

> **Important honesty note:** this is a complete runnable reference project against public demo systems, not a claim of production certification. The browser target is SauceDemo and the API target is DummyJSON. Public demo systems can be unavailable, rate-limited or changed. DummyJSON write operations are simulated. Use your own controlled environment before adopting it for business-critical regression.

## 1. What is included?

| Lifecycle stage | Implementation | Output |
|---|---|---|
| Requirement gathering | Requirement Analysis Agent | `artifacts/requirement-analysis.json` |
| Scope identification | Scope Agent maps scope and exclusions | `artifacts/test-scope.json` |
| Test case generation | Existing pipeline uses the versioned 100-case executable catalog; a separate MCP capability creates new review-only feature test-case drafts | `artifacts/generated-test-cases.json` and `artifacts/test-case-proposals/` |
| Test review | Duplicate IDs, counts and catalog checks | `artifacts/test-review.json` |
| Script generation | Pipeline emits its reviewed-case manifest; MCP supports one-at-a-time and bounded batch proposals for existing catalog IDs | `artifacts/script-generation-manifest.json` and `artifacts/script-proposals/` |
| Static validation | Checks the generated draft, framework conventions and unsafe patterns; TypeScript Compiler API checks the maintained project plus an in-memory proposal when installed | `artifacts/static-validation-summary.json` |
| Intelligent QA workflow orchestration | Persistent workflow state, evidence-backed stage progress, requirement-to-test candidate traceability, artifact hashes and next actions | `artifacts/workflows/` |
| Configuration | `.env` + `config/environments.json` | Target, browser, workers, timeouts |
| UI execution | Playwright + TypeScript | 50 tests in `ui-tests/ui.spec.ts` |
| API execution | Playwright APIRequestContext + TypeScript | 50 tests in `api-tests/api.spec.ts` |
| Failure analysis | Collects Playwright JSON failures; optional LLM classification | `artifacts/failure-analysis.json` |
| Reporting | Stats + Markdown report + optional LLM summary | `reports/smart-ai-report.md` |
| RAG | Local keyword retrieval over framework notes | CLI `--rag` |
| MCP | Python MCP server exposes bounded retrieval and automation-proposal tools | `ai-platform/mcp_server/server.py` |

### Architecture

```text
Requirement (Markdown/Jira source)
          |
          v
 Requirement Agent ---- optional LLM
          |
          v
 Scope Agent -> Test Generation Agent -> Test Review Agent
          |                 |                     |
          +-----------------+---------------------+
                            |
                            v
               Script Generation Manifest
                            |
                            v
                  Static Validation
                 /                \
       Proposal checks       Project typecheck
                 \                /
                            |
                            v
               Persistent QA Workflow Manager
               /          |           \
        Stage state   Traceability   Artifact hashes
               \          |           /
                            |
                            v
                 Playwright Test Runner
                  /                 \
           50 UI tests           50 API tests
                  \                 /
                   Execution JSON + traces
                            |
                 Failure Analysis Agent
                            |
                    Reporting Agent
                            |
                 Markdown / AI summary

AI application <-> MCP Client <-> MCP Server
                                  |-- read requirements
                                  |-- read test catalog
                                  |-- search framework knowledge
                                  |-- run reviewed test suite
                                  |-- read execution report
```

## 2. Technology choices

- **Playwright Test + TypeScript:** deterministic browser and API automation.
- **Python:** agent orchestration and optional LLM adapter.
- **Google Gemini:** optional LLM provider through the Google Gen AI Python SDK. Configure `GEMINI_API_KEY` and `GEMINI_MODEL` in the project `.env`.
- **MCP Python SDK:** exposes framework capabilities to compatible AI hosts.
- **Local retrieval:** simple keyword-based RAG-style retrieval, intentionally dependency-light. This is not a vector database or embedding implementation.
- **SauceDemo:** public training storefront for UI tests.
- **DummyJSON:** public demo API for API tests.

## 3. Prerequisites

- Node.js 20 or newer (Node 18.18+ may work with current dependencies).
- npm.
- Python 3.10 or newer.
- Internet access to install packages and reach demo targets.
- Optional: a Google Gemini API key for LLM-assisted agent workflows.

## 4. Installation

### 4.1 Install Node dependencies and Chromium

From the project root:

```bash
npm install
npx playwright install chromium
```

On Linux CI containers you may need:

```bash
npx playwright install --with-deps chromium
```

### 4.2 Set up Python agent environment

Linux/macOS:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r ai-platform/requirements.txt
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r ai-platform/requirements.txt
```

### 4.3 Configure environment

Create a project-root `.env` file (do not commit it) with your Gemini configuration:

```dotenv
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=your_enabled_gemini_model
```

`GEMINI_MODEL` may be omitted to use the code default. Never commit `.env` or share its contents.

## 5. Run the 100 tests directly

```bash
# All 100 tests
npm test

# 50 UI tests
npm run test:ui

# 50 API tests
npm run test:api

# Smoke-tagged tests (if tags are added to selected cases)
npm run test:smoke

# TypeScript type check
npm run typecheck
```

The framework writes:

- HTML report: `reports/playwright-html/index.html`
- JSON results: `reports/results.json`
- Screenshots, videos and traces for failed tests: `artifacts/test-results/`

Open the HTML report:

```bash
npm run report
```

### Test inventory

- `test-data/test-catalog.json` contains exactly 50 UI + 50 API case records.
- `ui-tests/ui.spec.ts` defines 50 independent UI tests with IDs `UI001`–`UI050`.
- `api-tests/api.spec.ts` defines 50 independent API tests with IDs `API001`–`API050`.

The test cases are data-driven at the spec-definition level: a catalog entry is mapped to a test ID and executable test function. They are real assertions against the selected public demo targets, not 100 placeholder `expect(true)` checks.

## 6. Run the AI agentic pipeline

Activate the Python virtual environment, then from the project root:

```bash
python ai-platform/pipeline.py
```

The default pipeline performs:

1. Requirement analysis.
2. Scope identification.
3. Test catalog generation/selection (100 executable tests).
4. Test review.
5. Script-to-catalog mapping and proposal generation.
6. Static validation of the pipeline-generated proposal, including in-memory TypeScript project/proposal typechecking when local npm dependencies are installed.
7. Playwright execution of the maintained suite (not the generated proposal).
8. Failure analysis.
9. Reporting.

Static validation writes `artifacts/static-validation-summary.json` and adds a `staticValidation` object to `artifacts/pipeline-summary.json`. Possible statuses are `STATIC_CHECKS_PASSED`, `REVIEW_REQUIRED`, `BLOCKED` and `NOT_AVAILABLE`. A missing local TypeScript package produces `REVIEW_REQUIRED`; the stage does not install packages or access the network.

The generated proposal receives bounded syntax/convention/safety checks. When local TypeScript is installed, the TypeScript Compiler API type-checks all files included by `tsconfig.json` plus an in-memory copy of the proposal at its intended `ui-tests/` or `api-tests/` location. This lets relative imports resolve correctly without writing the draft into maintained source folders. Static validation never runs generated code, never modifies maintained test sources and does not itself grant execution approval. The pipeline's existing Playwright run continues to execute only the maintained `ui-tests/` and `api-tests/` suites.

Run only one layer:

```bash
python ai-platform/pipeline.py --suite ui
python ai-platform/pipeline.py --suite api
```

Run the planning, review and static-validation stages without executing Playwright:

```bash
python ai-platform/pipeline.py --no-execute
```

Use a different requirement file:

```bash
python ai-platform/pipeline.py --requirement requirements/ecommerce-requirement.md --no-execute
```

Search local framework knowledge (RAG-style retrieval):

```bash
python ai-platform/pipeline.py --rag "How should an agent analyse Playwright failures?"
```

### Intelligent QA workflow orchestration (Phase 4)

The workflow manager is a deterministic JSON-backed service. It persists workflow state under `artifacts/workflows/`, records stage status and artifact SHA-256 hashes, preserves a bounded event history, stores the current run ID, and computes next actions. Pipeline progress is attached to a workflow, and a synchronization call will only accept a pipeline summary whose workflow ID and current run ID both match. The manager does not call Gemini, execute generated code, approve proposals, or modify maintained UI/API test sources.

Create a workflow through the Supervisor, or from Python/MCP, then run the pipeline against that workflow ID:

```text
Create a QA workflow named "Storefront regression" using the bundled requirement.
```

The Supervisor returns a `QA-WF-YYYYMMDD-XXXXXX` identifier. Run the pipeline with:

```bash
python ai-platform/pipeline.py --no-execute --workflow-id QA-WF-YYYYMMDD-XXXXXX
```

Without `--workflow-id`, each pipeline run creates a new workflow automatically. When resuming an existing workflow without an explicit `--requirement`, the pipeline reloads the exact requirements file captured in that workflow snapshot and checks its SHA-256 hash. If that source has changed or the workflow was created from inline text, the caller must explicitly provide a requirement input rather than silently replacing the source of truth. The pipeline records requirement analysis, scope, test generation, review, script manifest, static validation and—when selected—maintained-suite execution, failure analysis and reporting. With `--no-execute`, execution is recorded as `NOT_RUN` and downstream execution-dependent stages are `SKIPPED`; the workflow can be `READY_FOR_EXECUTION` when earlier checks are complete.

The Supervisor can use these MCP tools:

- `create_qa_workflow`: create a workflow from a file under `requirements/` only.
- `get_qa_workflow` / `list_qa_workflows`: inspect persisted stage state, artifacts and suggested next actions.
- `sync_qa_workflow`: refresh progress only when both the workflow ID and current pipeline run ID match; stale artifacts from an earlier run are ignored.
- `get_qa_workflow_traceability`: inspect requirement-to-test-to-script/validation/execution evidence.

When generating test-case or script proposals, the Supervisor can pass the active `workflow_id`; the MCP wrappers then associate the generated artifact with that workflow. The existing proposal tools remain backward-compatible when `workflow_id` is omitted.

**Traceability limitation:** requirement-to-test links are generated by deterministic keyword/synonym overlap and are marked `HEURISTIC_KEYWORD_CANDIDATE`. They are not verified coverage. `verifiedTestIds` and verified link counts remain empty/zero until a future explicit human review workflow is implemented. Script proposal, validation and execution evidence are associated only when linked to the selected workflow; the system will not pull unrelated files from another workflow into traceability.

**Execution boundary:** `run_test_suite` remains excluded from the Gemini Supervisor tool list and retains the existing server-side approval token and target-host checks. Workflow creation, synchronization and stage reporting do not approve or execute tests.

### Optional LLM mode

Set in `.env`:

```dotenv
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=your_enabled_gemini_model
```

The LLM is used for requirement interpretation, scope review, test coverage review, failure classification and executive-summary assistance. The executable test catalog and assertions remain controlled by the checked-in framework. If the key is missing, the provider is unavailable, or an LLM call fails, the pipeline falls back to deterministic local logic.

**LLM costs:** model calls may incur charges with your provider. Use `--no-execute` while developing prompts and review the output before running tests.

## 7. MCP server setup

The MCP server is implemented in `ai-platform/mcp_server/server.py`. It exposes these tools:

| MCP tool | Purpose |
|---|---|
| `read_requirements` | Read the bundled requirement |
| `read_test_catalog` | Read all/UI/API executable case catalog |
| `search_framework_knowledge` | Search local framework notes |
| `get_test_case` | Retrieve one catalog case by ID |
| `get_pipeline_summary` | Read the latest pipeline summary |
| `get_execution_result` | Read the latest execution-agent result |
| `read_execution_report` | Read the latest Markdown report |
| `get_automation_framework_structure` | Inspect the known Playwright/TypeScript project files |
| `generate_test_script_proposal` | Generate a review-only proposal for an existing catalog ID |
| `get_generated_script_proposal` | Read a previously generated proposal |
| `validate_generated_script` | Run bounded static checks on a proposal; does not execute it |
| `get_script_validation_result` | Read the latest saved static-check result |
| `generate_test_case_proposals` | Generate new structured, review-only test-case scenarios from a feature request; does not assign executable IDs or edit the catalog |
| `get_test_case_proposal` | Retrieve a saved test-case proposal by its `TCP-XXXXXXXX` proposal ID |
| `generate_test_script_proposals` | Generate a bounded batch of 1–5 automation proposals for existing catalog IDs in one MCP call |
| `create_qa_workflow` | Create a persisted QA workflow from a requirements file |
| `get_qa_workflow` | Retrieve workflow stage states, artifacts, blockers, and next actions |
| `list_qa_workflows` | List recent QA workflows |
| `get_qa_workflow_traceability` | Retrieve requirement-to-test/script/validation/execution candidate traceability |
| `sync_qa_workflow` | Synchronize from artifacts only when workflow ID and current run ID match |
| `run_test_suite` | Run the pre-reviewed all/UI/API test suite; requires server-side approval |

The Gemini Supervisor receives seven read-only tools, six automation-assistance tools, two test-case proposal tools, and five QA workflow tools. It does **not** receive `run_test_suite`. New test-case drafts are stored under `artifacts/test-case-proposals/`; script drafts are stored under `artifacts/script-proposals/`. Neither workflow edits the executable test catalog or maintained files under `ui-tests/` and `api-tests/`. Static proposal validation is not a sandbox or Playwright execution. Human review remains mandatory.

UI script proposals are also checked against the current framework conventions: one flat test declaration with the catalog ID/title, the shared `./fixtures` imports, the test-scoped `page` fixture, required in-test login setup (except login-page/unauthenticated cases), required cart-item setup for cart-dependent cases, no suite-level shared-state hooks, and no `TODO`/`test.skip` placeholders. These are bounded source checks, not proof of runtime isolation or correct application behavior.

### Test-case proposals vs automation-script proposals

These are separate operations:

```bash
# Create four new review-only test-case scenarios for product sorting
python ai-platform/agents/supervisor.py --question "Generate four UI test-case proposals for product sorting. Do not generate automation scripts."

# Retrieve the draft with the TCP-XXXXXXXX ID returned by the previous command
python ai-platform/agents/supervisor.py --question "Retrieve test-case proposal TCP-XXXXXXXX."

# Generate script proposals for four existing catalog IDs in one MCP batch call
python ai-platform/agents/supervisor.py --question "Generate automation script proposals for UI012 through UI015 in one batch. Do not execute them."
```

Test-case drafts are stored under `artifacts/test-case-proposals/` and are not added to the executable catalog. Batch script proposals are limited to five existing IDs and are stored separately under `artifacts/script-proposals/`.

Run it manually over stdio:

```bash
python ai-platform/mcp_server/server.py
```

For an MCP host that supports a JSON configuration, configure the server with the absolute path to your Python executable and script. Example shape (replace paths for your machine):

```json
{
  "mcpServers": {
    "smart-ai-sdet": {
      "command": "/absolute/path/to/project/.venv/bin/python",
      "args": ["/absolute/path/to/project/ai-platform/mcp_server/server.py"]
    }
  }
}
```

On Windows, use the venv Python path such as `C:\\path\\to\\project\\.venv\\Scripts\\python.exe` and the absolute server script path.

MCP `run_test_suite` executes tests and is therefore an external side effect. Only connect it in an environment where running the demo suite is permitted. The tool accepts a fixed suite selector; it does not execute arbitrary shell commands supplied by an LLM.

## 8. Configuration reference

### `.env`

| Variable | Default | Meaning |
|---|---|---|
| `UI_BASE_URL` | SauceDemo | UI base URL |
| `API_BASE_URL` | DummyJSON | API base URL |
| `UI_STANDARD_USER` | `standard_user` | Demo login |
| `UI_PASSWORD` | `secret_sauce` | Demo password |
| `UI_LOCKED_USER` | `locked_out_user` | Locked demo user |
| `BROWSER` | `chromium` | Browser project label |
| `HEADLESS` | `true` | Headless browser mode |
| `WORKERS` | `4` | Parallel workers |
| `RETRIES` | `1` | Retry count |
| `TIMEOUT_MS` | `30000` | Test timeout |
| `API_TIMEOUT_MS` | `15000` | API request timeout |
| `GEMINI_API_KEY` | empty | Optional Gemini API key |
| `GEMINI_MODEL` | Code default | Gemini model enabled for the API project |

### `config/environments.json`

Add environment profiles (for example `qa`, `staging`) and run with:

```bash
TEST_ENV=qa npm test
```

On PowerShell:

```powershell
$env:TEST_ENV="qa"; npm test
```

Set `UI_BASE_URL` and `API_BASE_URL` to override the selected profile. Do not point this public demo catalog at a production system without adapting test data, permissions, cleanup and safety controls.

## 9. AI agents and responsibility boundaries

| Agent | Input | Output / responsibility |
|---|---|---|
| Requirement Analysis | Requirement text | Structured requirement summary; highlights unknowns |
| Scope | Requirement analysis + catalog | In-scope layers, exclusions, assumptions and risks |
| Test Generation | Requirement + catalog | Existing pipeline selects executable cases; additive feature-proposal method creates separate draft scenarios |
| Test Review | Generated catalog | ID uniqueness and expected test-count validation |
| Script Generation | Reviewed catalog / requested test IDs | Pipeline emits its manifest; MCP creates single or batched review-only script proposals under artifacts |
| Static Validation | Pipeline-generated script proposal + maintained TypeScript project | Bounded proposal checks and in-memory TypeScript typecheck; no execution |
| Execution | Suite selector | Invokes fixed Playwright command against maintained test files and captures output |
| Failure Analysis | Playwright JSON results | Failure evidence and cautious root-cause hypotheses |
| Reporting | Execution + failure analysis | Stats and Markdown report; optional AI summary |
| MCP tool server | AI host tool calls | Exposes bounded framework operations |

**Important implementation boundary:** the pipeline's existing `TestGenerationAgent.run(...)` and `ScriptGenerationAgent.run(...)` methods keep their original behavior. The new MCP test-case proposal method creates draft scenarios under `artifacts/test-case-proposals/` without assigning executable catalog IDs or changing `test-data/test-catalog.json`. The batch script tool accepts 1–5 existing catalog IDs and reuses one `ScriptGenerationAgent` instance; each result is isolated under `artifacts/script-proposals/`. Neither capability modifies `ui-tests/` or `api-tests/`. The pipeline Static Validation stage validates the single draft emitted by the pipeline manifest and separately checks maintained TypeScript files when the local compiler is installed. Per-ID MCP proposals continue to use `validate_generated_script(test_id)`. Neither check provides a sandbox or runtime guarantee. Human review and the existing approval boundary remain mandatory before any proposal is adopted or tests are run.

## 10. Test design and extension

### Add a UI test

1. Generate or review the standalone proposal under `artifacts/script-proposals/`; resolve any `TODO`/placeholder comments before adoption.
2. The maintained `ui-tests/ui.spec.ts` currently uses a data-driven `cases[]` registry and a single registration loop. When adopting a standalone proposal, port its test logic as a new `cases[]` entry and preserve the existing registration loop; do not add a nested `test.describe` wrapper or duplicate the shared imports.
3. Assign a unique `UI051`-style ID and add its metadata to `test-data/test-catalog.json`.
4. Use the test-scoped `page` fixture. Each authenticated scenario must establish its own login state inside the case; login-page and unauthenticated-access scenarios must remain logged out. Add any required cart items inside that same case.
5. Use accessible locators (`getByRole`, `getByLabel`, `getByTestId`) and web-first assertions. Avoid fixed sleeps and dependencies on test order or prior cart/session state.

### Add an API test

1. Add a case function to `api-tests/api.spec.ts`.
2. Assign a unique `API051`-style ID.
3. Add its metadata to the catalog.
4. Validate status, schema/shape, business fields and error conditions.
5. Keep each test independent; do not assume another test's write has persisted.

### Replace public demo targets

- UI: set `UI_BASE_URL`, then update locators and test data for your application.
- API: set `API_BASE_URL`, then update paths, schemas, auth and expected responses.
- Add authentication through Playwright `storageState` or a secure API fixture.
- Use seeded test data and explicit cleanup for systems where writes persist.

## 11. CI/CD example

A basic GitHub Actions workflow is provided in `.github/workflows/playwright.yml`. It installs Node, dependencies and Chromium, runs type checks and the test suite, and uploads reports as artifacts. Add Python agent execution as a separate job only after storing provider secrets securely and deciding whether LLM calls are permitted in CI.

## 12. Troubleshooting

**Browser not installed**

```bash
npx playwright install chromium
```

**SauceDemo or DummyJSON unavailable**

Check network access and the public service status. These are external demo dependencies. Re-run when available; do not classify a public-service outage as an application regression.

**API tests fail on response shape**

The public API may have changed. Inspect the response and update the contract only after confirming the expected behaviour.

**LLM not enabled**

Check that `.env` exists, `GEMINI_API_KEY` is populated, `GEMINI_MODEL` is valid for your API project, and Python dependencies are installed. The deterministic fallback should still run.

**Python cannot import MCP**

Activate the virtual environment and run `pip install -r ai-platform/requirements.txt`.

**TypeScript type check reports errors**

Run `npm install` and verify Node/npm versions. Fix types rather than suppressing compiler errors.

## 13. Production hardening checklist

Before using this pattern for a real product:

- Use private QA/staging environments and synthetic test accounts.
- Add OAuth/JWT authentication and secret management.
- Add OpenAPI schema validation and contract testing.
- Add database fixtures and isolated test data per worker.
- Add cleanup for persistent create/update/delete operations.
- Add test selection based on code/service dependency mapping.
- Add queue/event testing for Kafka and asynchronous workflows.
- Add trace retention and centralised logs.
- Add LLM evaluation datasets, output schema validation and prompt versioning.
- Add MCP tool allowlists, authentication, audit logs and approval gates.
- Sandbox generated code; never execute raw model output in the CI runner.
- Monitor model latency, token usage, cost and failure rates.

## 14. Directory map

```text
smart-ai-sdet/
├── ai-platform/
│   ├── agents/core.py
│   ├── mcp_server/server.py
│   ├── knowledge/
│   ├── pipeline.py
│   └── requirements.txt
├── api-tests/api.spec.ts
├── ui-tests/ui.spec.ts
├── ui-tests/fixtures.ts
├── config/
├── requirements/
├── test-data/test-catalog.json
├── artifacts/                 # generated runtime artifacts
├── reports/                   # generated reports
├── playwright.config.ts
├── package.json
└── README.md
```

---

**Start here:** install prerequisites, run `npm install`, install Chromium, create `.env`, then run `npm test`. After the deterministic tests are running, install Python dependencies and run `python ai-platform/pipeline.py` to execute the full agentic lifecycle.


## Script proposal source normalization

Pipeline-level and MCP-generated TypeScript proposals are normalized before they are saved. If Gemini returns one Markdown-fenced TypeScript code block, the fences are removed and only its source is persisted. Ambiguous multiple/malformed code blocks are rejected. The static validator independently blocks Markdown fences if any are present in a `.ts` proposal. Pipeline prompts include the current UI fixture/spec context and require the project's exact flat test naming and per-test login/cart setup conventions. See `SCRIPT_GENERATION_NORMALIZATION_FIX_NOTES.md`.
