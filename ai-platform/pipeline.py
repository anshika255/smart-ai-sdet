from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
from dotenv import load_dotenv
from agents.core import (ROOT, LLM, RequirementAgent, ScopeAgent, TestGenerationAgent,
                         TestReviewAgent, ScriptGenerationAgent, ExecutionAgent,
                         FailureAnalysisAgent, ReportingAgent, RAGAgent, write_json)

load_dotenv(ROOT/".env")
DEFAULT_REQUIREMENT = """Feature: E-commerce customer journey\nAs a customer, I can sign in, browse products, manage my cart and complete checkout.\nAcceptance criteria: valid users can sign in; invalid or locked users are rejected; products can be browsed and sorted; cart items can be added and removed; checkout validates mandatory customer information; a completed order shows confirmation.\nAPI scope: product, user, post, comment, todo, cart, recipe and quote resources support read operations; selected demo endpoints simulate create, update and delete responses.\n"""

def run_pipeline(suite="all", requirement=None, execute=True):
    llm=LLM(); requirement=requirement or (ROOT/"requirements"/"ecommerce-requirement.md").read_text(encoding="utf-8")
    print(f"\n[1/8] Requirement analysis | LLM enabled: {llm.enabled}")
    analysis=RequirementAgent(llm).run(requirement)
    print("[2/8] Scope identification")
    scope=ScopeAgent(llm).run(analysis)
    print("[3/8] Test case generation (100 executable catalog cases)")
    cases=TestGenerationAgent(llm).run(analysis)
    print("[4/8] Test review")
    review=TestReviewAgent(llm).run(cases)
    if review["status"]!="PASS": raise RuntimeError(f"Test review failed: {review}")
    print("[5/8] Script generation manifest / framework mapping")
    scripts=ScriptGenerationAgent(llm).run(cases)
    execution={"status":"NOT_RUN","exitCode":None,"suite":suite}
    failures={"failureCount":0,"failures":[]}
    reporting={}
    if execute:
        print(f"[6/8] Executing Playwright suite: {suite}")
        execution=ExecutionAgent().run(suite)
        print("[7/8] Failure analysis")
        failures=FailureAnalysisAgent(llm).run(execution)
        print("[8/8] Reporting")
        reporting=ReportingAgent(llm).run(execution,failures)
    result={"llmEnabled":llm.enabled,"requirement":analysis,"scope":scope,"testReview":review,
            "scriptManifest":scripts,"execution":{k:v for k,v in execution.items() if k!="output"},
            "failureAnalysis":failures,"reporting":reporting}
    write_json(ROOT/"artifacts"/"pipeline-summary.json",result)
    if execution.get("output"):
        (ROOT/"artifacts"/"playwright-console.log").write_text(execution["output"],encoding="utf-8")
    print("\nPipeline summary: artifacts/pipeline-summary.json")
    if execute: print("Human-readable report: reports/smart-ai-report.md")
    return result

def main():
    parser=argparse.ArgumentParser(description="Smart AI SDET agentic testing pipeline")
    parser.add_argument("--suite",choices=["all","ui","api"],default="all")
    parser.add_argument("--requirement",type=Path)
    parser.add_argument("--no-execute",action="store_true",help="Run analysis/generation/review only")
    parser.add_argument("--rag",help="Search local framework knowledge")
    args=parser.parse_args()
    if args.rag:
        print(json.dumps(RAGAgent().search(args.rag),indent=2)); return
    req=args.requirement.read_text(encoding="utf-8") if args.requirement else None
    result=run_pipeline(args.suite,req,not args.no_execute)
    if result["execution"].get("exitCode") not in (None,0): sys.exit(1)

if __name__=="__main__": main()
