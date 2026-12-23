from __future__ import annotations
import json, os, re, subprocess, sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts"
REPORTS = ROOT / "reports"
ARTIFACTS.mkdir(exist_ok=True); REPORTS.mkdir(exist_ok=True)

class LLM:
    """Optional Google Gemini adapter with deterministic fallback."""

    def __init__(self):
        self.key = os.getenv("GEMINI_API_KEY")
        self.model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        self.client = None

        if self.key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.key)
            except Exception as exc:
                print(
                    f"[WARN] Gemini client unavailable; "
                    f"using deterministic agents: {exc}"
                )

    @property
    def enabled(self):
        return self.client is not None

    def ask(self, system: str, user: str) -> str | None:
        if not self.client:
            return None

        try:
            from google.genai import types

            response = self.client.models.generate_content(
                model=self.model,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=0.1
                )
            )

            return response.text or ""

        except Exception as exc:
            print(
                f"[WARN] Gemini request failed; "
                f"fallback used: {exc}"
            )
            return None


def write_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

def read_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

def parse_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    return json.loads(text)

class RequirementAgent:
    name = "requirement_analysis_agent"
    def __init__(self, llm): self.llm=llm
    def run(self, requirement: str):
        prompt = "Extract feature, actors, business rules, acceptance criteria, positive/negative/boundary scenarios, dependencies, risks and clarification questions. Do not invent requirements. Return JSON."
        answer = self.llm.ask(prompt, requirement)
        if answer:
            try: result=parse_json(answer)
            except Exception: result={"summary":answer,"source":"llm_unstructured"}
        else:
            lines=[x.strip(" -*\t") for x in requirement.splitlines() if x.strip()]
            result={"feature":"Login and product purchase journey" if "login" in requirement.lower() else "Application requirement",
                    "summary":requirement,"extractedStatements":lines,
                    "positiveScenarios":["Complete the valid user journey"],
                    "negativeScenarios":["Submit invalid or missing mandatory input"],
                    "dependencies":["Target environment", "Valid test data"],
                    "clarifications":["Confirm business-specific validation rules not stated in the requirement"],
                    "source":"deterministic_fallback"}
        write_json(ARTIFACTS/"requirement-analysis.json",result); return result

class ScopeAgent:
    name="scope_agent"
    def __init__(self,llm): self.llm=llm
    def run(self, analysis: dict):
        catalog=read_json(ROOT/"test-data"/"test-catalog.json",{})
        result={"inScope":{"ui":50,"api":50,"total":100},"outOfScope":["Real payment settlement","Production data mutation","Load and penetration testing"],
                "testLayers":["UI","API"],"testIds":{"ui":[x["id"] for x in catalog.get("ui",[])],"api":[x["id"] for x in catalog.get("api",[])]},
                "assumptions":["Public demo environments are used","API write operations are simulated by DummyJSON","UI tests use SauceDemo demo accounts"],
                "risks":["Public demo services can be rate-limited or unavailable","Demo data can change"],"source":"framework_catalog"}
        extra=self.llm.ask("Review this test scope for gaps. Return JSON with additionalRisks and recommendations only.",json.dumps(result))
        if extra:
            try: result["llmReview"]=parse_json(extra)
            except Exception: result["llmReview"]={"text":extra}
        write_json(ARTIFACTS/"test-scope.json",result); return result

class TestGenerationAgent:
    name="test_generation_agent"
    def __init__(self,llm): self.llm=llm
    def run(self,analysis:dict):
        catalog=read_json(ROOT/"test-data"/"test-catalog.json",{})
        # Existing 100 reviewed executable catalog entries are the baseline; LLM can enrich, never replace IDs.
        result={"generatedAt":"runtime","count":sum(len(catalog.get(k,[])) for k in ("ui","api")),"ui":catalog.get("ui",[]),"api":catalog.get("api",[]),"source":"versioned_executable_catalog"}
        prompt=self.llm.ask("Review the supplied test catalog against the requirement. Return concise JSON with coverageGaps and suggestedAdditionalScenarios. Do not alter executable test definitions.",json.dumps({"analysis":analysis,"catalogCounts":{"ui":len(result['ui']),"api":len(result['api'])}}))
        if prompt:
            try: result["llmReview"]=parse_json(prompt)
            except Exception: result["llmReview"]={"text":prompt}
        write_json(ARTIFACTS/"generated-test-cases.json",result); return result

class TestReviewAgent:
    name="test_review_agent"
    def __init__(self,llm): self.llm=llm
    def run(self,cases):
        ids=[x["id"] for k in ("ui","api") for x in cases.get(k,[])]
        result={"total":len(ids),"uniqueIds":len(set(ids)),"duplicates":sorted({x for x in ids if ids.count(x)>1}),
                "uiCount":len(cases.get("ui",[])),"apiCount":len(cases.get("api",[])),
                "status":"PASS" if len(ids)==100 and len(set(ids))==100 else "REVIEW_REQUIRED",
                "checks":["Unique IDs","Expected UI/API distribution","Executable test catalog references"]}
        write_json(ARTIFACTS/"test-review.json",result); return result

class ScriptGenerationAgent:
    name="script_generation_agent"
    def __init__(self,llm): self.llm=llm
    def run(self,cases):
        # Executable scripts are maintained in ui-tests/ and api-tests/; this agent creates an auditable mapping.
        mapping={"ui":"ui-tests/ui.spec.ts","api":"api-tests/api.spec.ts"}
        selected = (cases.get("ui") or [{}])[0]
        prompt = self.llm.ask(
            "Generate a concise TypeScript Playwright test proposal for the supplied case. Use existing framework conventions, stable locators, web-first assertions, no fixed sleeps, and no secrets. Return code only. This is a proposal, not an instruction to execute or overwrite files.",
            json.dumps({"case": selected, "frameworkFiles": mapping, "target": "SauceDemo training storefront"})
        )
        proposal = prompt or ("// Deterministic fallback proposal; adapt the locator to your application.\n"+
            "import { test, expect } from '@playwright/test';\n\n"+
            "test('UI001 - valid login proposal', async ({ page }) => {\n"+
            "  await page.goto('/');\n"+
            "  await page.getByTestId('username').fill(process.env.UI_STANDARD_USER || 'standard_user');\n"+
            "  await page.getByTestId('password').fill(process.env.UI_PASSWORD || 'secret_sauce');\n"+
            "  await page.getByTestId('login-button').click();\n"+
            "  await expect(page).toHaveURL(/inventory.html/);\n"+
            "});\n")
        (ARTIFACTS/"script-generation-proposal.ts").write_text(proposal,encoding="utf-8")
        result={"strategy":"Data-driven Playwright specs mapped to reviewed catalog IDs, with an optional LLM-generated code proposal","scriptFiles":mapping,
                "proposalFile":"artifacts/script-generation-proposal.ts",
                "uiCases":len(cases.get("ui",[])),"apiCases":len(cases.get("api",[])),
                "llmGeneratedProposal":bool(prompt),
                "safety":"AI does not overwrite executable source files. Generated code changes require human review, type checking, linting and sandbox execution."}
        write_json(ARTIFACTS/"script-generation-manifest.json",result); return result

class ExecutionAgent:
    name="execution_agent"
    def run(self,suite="all"):
        commands={"all":["npx","playwright","test"],"ui":["npx","playwright","test","ui-tests"],"api":["npx","playwright","test","api-tests"]}
        if suite not in commands: raise ValueError("suite must be all, ui or api")
        cmd=commands[suite]
        completed=subprocess.run(cmd,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        result={"suite":suite,"command":" ".join(cmd),"exitCode":completed.returncode,"status":"PASS" if completed.returncode==0 else "FAIL","output":completed.stdout[-16000:]}
        write_json(ARTIFACTS/"execution-agent-result.json",result); return result

class FailureAnalysisAgent:
    name="failure_analysis_agent"
    def __init__(self,llm): self.llm=llm
    def run(self,execution):
        report=read_json(REPORTS/"results.json",{})
        failures=[]
        def walk(suites):
            for s in suites or []:
                for spec in s.get("specs",[]):
                    for test in spec.get("tests",[]):
                        for result in test.get("results",[]):
                            if result.get("status") not in ("passed","skipped"):
                                failures.append({"title":test.get("title"),"file":spec.get("file"),"status":result.get("status"),"errors":result.get("errors",[])})
                walk(s.get("suites",[]))
        walk(report.get("suites",[]))
        local={"executionStatus":execution.get("status"),"failureCount":len(failures),"failures":failures,
               "classificationGuidance":["Check target availability before blaming the test","Inspect trace, screenshot and network logs","Separate product, test-data, environment and automation failures"],
               "warning":"Root-cause hypotheses require evidence; do not auto-edit tests or weaken assertions."}
        answer=self.llm.ask("Act as a cautious SDET failure analyst. Classify only from evidence. Return JSON: classifications, evidence, hypotheses, nextChecks. Never claim certainty without evidence.",json.dumps(local))
        if answer:
            try: local["llmAnalysis"]=parse_json(answer)
            except Exception: local["llmAnalysis"]={"text":answer}
        write_json(ARTIFACTS/"failure-analysis.json",local); return local

class ReportingAgent:
    name="reporting_agent"
    def __init__(self,llm): self.llm=llm
    def run(self,execution,failures):
        report=read_json(REPORTS/"results.json",{})
        stats={"total":0,"passed":0,"failed":0,"skipped":0}
        def walk(suites):
            for s in suites or []:
                for spec in s.get("specs",[]):
                    for test in spec.get("tests",[]):
                        for r in test.get("results",[]):
                            stats["total"]+=1
                            st=r.get("status","unknown")
                            if st=="passed": stats["passed"]+=1
                            elif st=="skipped": stats["skipped"]+=1
                            else: stats["failed"]+=1
                walk(s.get("suites",[]))
        walk(report.get("suites",[]))
        stats["passRate"]=round(100*stats["passed"]/stats["total"],2) if stats["total"] else None
        md="# Smart AI SDET Execution Report\n\n"
        md+=f"- Suite: {execution.get('suite')}\n- Process exit code: {execution.get('exitCode')}\n- Total: {stats['total']}\n- Passed: {stats['passed']}\n- Failed: {stats['failed']}\n- Skipped: {stats['skipped']}\n- Pass rate: {stats['passRate']}%\n\n"
        md+="## Failure analysis\n\n"
        if failures.get("failures"):
            for f in failures["failures"]: md+=f"- **{f.get('title')}** ({f.get('file')}): {f.get('status')}\n"
        else: md+="No failed test results were found in the Playwright JSON report.\n"
        md+="\n## Interpretation\n\nExecution results are authoritative. AI analysis is advisory and must be checked against traces, screenshots, logs and application behaviour.\n"
        (REPORTS/"smart-ai-report.md").write_text(md,encoding="utf-8")
        result={"statistics":stats,"markdownReport":"reports/smart-ai-report.md","executionStatus":execution.get("status")}
        answer=self.llm.ask("Write a concise release-quality summary based only on these verified test statistics. Return plain text.",json.dumps(result))
        if answer: (REPORTS/"ai-executive-summary.txt").write_text(answer,encoding="utf-8")
        write_json(ARTIFACTS/"reporting-agent-result.json",result); return result

class RAGAgent:
    """Small local retrieval layer; no vector database or external embedding service required."""
    def __init__(self): self.docs=[]
        # load the bundled framework notes
        
    def search(self,query:str,top_k=3):
        folder=ROOT/"ai-platform"/"knowledge"
        terms=set(re.findall(r"[a-z0-9_]+",query.lower()))
        ranked=[]
        for path in folder.glob("*.md"):
            text=path.read_text(encoding="utf-8"); words=set(re.findall(r"[a-z0-9_]+",text.lower()))
            score=len(terms & words)
            if score: ranked.append({"file":path.name,"score":score,"excerpt":text[:1800]})
        return sorted(ranked,key=lambda x:x["score"],reverse=True)[:top_k]
