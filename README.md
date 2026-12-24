# Smart AI SDET Platform — End-to-End Working Project

A hybrid UI + API automation framework with a Python agentic orchestration layer, optional LLM integration, a local retrieval layer, and an MCP server. It includes **50 executable UI tests + 50 executable API tests**.

> **Important honesty note:** this is a complete runnable reference project against public demo systems, not a claim of production certification. The browser target is SauceDemo and the API target is DummyJSON. Public demo systems can be unavailable, rate-limited or changed. DummyJSON write operations are simulated. Use your own controlled environment before adopting it for business-critical regression.

## 1. What is included?

| Lifecycle stage | Implementation | Output |
|---|---|---|
| Requirement gathering | Requirement Analysis Agent | `artifacts/requirement-analysis.json` |
| Scope identification | Scope Agent maps scope and exclusions | `artifacts/test-scope.json` |
| Test case generation | Test Generation Agent uses a versioned 100-case executable catalog; optional LLM reviews gaps | `artifacts/generated-test-cases.json` |
| Test review | Duplicate IDs, counts and catalog checks | `artifacts/test-review.json` |
| Script generation | Pipeline keeps its reviewed-case manifest; an explicit MCP tool can create a separate review-only proposal for one catalog ID | `artifacts/script-generation-manifest.json` and `artifacts/script-proposals/` |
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
- **OpenAI-compatible API:** optional LLM provider; configure model and base URL via environment variables. The default configured model is `gpt-4.1-mini`.
- **MCP Python SDK:** exposes framework capabilities to compatible AI hosts.
- **Local retrieval:** simple keyword-based RAG-style retrieval, intentionally dependency-light. This is not a vector database or embedding implementation.
- **SauceDemo:** public training storefront for UI tests.
- **DummyJSON:** public demo API for API tests.

## 3. Prerequisites

- Node.js 20 or newer (Node 18.18+ may work with current dependencies).
- npm.
- Python 3.10 or newer.
- Internet access to install packages and reach demo targets.
- Optional: an API key for an OpenAI-compatible LLM endpoint.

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

```bash
cp .env.example .env
```

Windows:

```powershell
Copy-Item .env.example .env
```

The default `.env.example` works without an LLM key. Add `OPENAI_API_KEY` to enable optional model-backed reviews and analysis. Never commit `.env`.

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
5. Script-to-catalog mapping.
6. Playwright execution of all tests.
7. Failure analysis.
8. Reporting.

Run only one layer:

```bash
python ai-platform/pipeline.py --suite ui
python ai-platform/pipeline.py --suite api
```

Run the AI planning/review stages without executing tests:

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

### Optional LLM mode

Set in `.env`:

```dotenv
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-4.1-mini
# Optional for a compatible endpoint:
# OPENAI_BASE_URL=https://your-provider.example/v1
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
| `run_test_suite` | Run the pre-reviewed all/UI/API test suite; requires server-side approval |

The Gemini Supervisor receives the seven read-only tools plus the five bounded automation-assistance tools. It does **not** receive `run_test_suite`. Proposal files are written only beneath `artifacts/script-proposals/`; maintained files under `ui-tests/` and `api-tests/` are not modified. Static proposal validation is not a full project typecheck, sandbox, or Playwright execution. Human review remains mandatory.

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
| `OPENAI_API_KEY` | empty | Optional LLM key |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Optional LLM model |
| `OPENAI_BASE_URL` | empty | Optional compatible endpoint |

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
| Test Generation | Requirement + catalog | Selects executable cases and optionally reviews coverage |
| Test Review | Generated catalog | ID uniqueness and expected test-count validation |
| Script Generation | Reviewed catalog / requested test ID | Pipeline emits its existing manifest; MCP can create a separate review-only proposal under artifacts |
| Execution | Suite selector | Invokes fixed Playwright command and captures output |
| Failure Analysis | Playwright JSON results | Failure evidence and cautious root-cause hypotheses |
| Reporting | Execution + failure analysis | Stats and Markdown report; optional AI summary |
| MCP tool server | AI host tool calls | Exposes bounded framework operations |

**Important implementation boundary:** the pipeline's existing Script Generation Agent continues to produce its original script manifest. A separate MCP-assisted method can now create a draft proposal for one existing catalog test ID. Drafts are stored under `artifacts/script-proposals/` and never overwrite `ui-tests/` or `api-tests/`. The validation tool performs bounded static checks only; it does not provide a sandbox, full project typecheck, or execution guarantee. Human review and the existing approval boundary remain mandatory before any proposal is adopted or tests are run.

## 10. Test design and extension

### Add a UI test

1. Add a case function to `ui-tests/ui.spec.ts`.
2. Assign a unique `UI051`-style ID.
3. Add its metadata to `test-data/test-catalog.json`.
4. Use accessible locators (`getByRole`, `getByLabel`, `getByTestId`) and web-first assertions.
5. Avoid fixed sleeps. Prefer Playwright auto-waiting and assertions.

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

Check that `.env` exists, `OPENAI_API_KEY` is populated and Python dependencies are installed. The deterministic fallback should still run.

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
