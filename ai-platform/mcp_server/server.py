"""MCP server exposing safe, auditable Smart AI SDET platform tools."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'ai-platform'))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env')
from mcp.server.fastmcp import FastMCP
from agents.core import read_json, ROOT, RAGAgent
from pipeline import run_pipeline

mcp=FastMCP("smart-ai-sdet")

@mcp.tool()
def read_requirements() -> str:
    """Read the bundled e-commerce demo requirement document."""
    return (ROOT/'requirements'/'ecommerce-requirement.md').read_text(encoding='utf-8')

@mcp.tool()
def read_test_catalog(layer: str = 'all') -> str:
    """Read the versioned executable test catalog. layer must be all, ui or api."""
    if layer not in ('all','ui','api'): return 'Invalid layer. Use all, ui or api.'
    data=read_json(ROOT/'test-data'/'test-catalog.json',{})
    return __import__('json').dumps(data if layer=='all' else {layer:data[layer]},indent=2)

@mcp.tool()
def search_framework_knowledge(query: str) -> str:
    """Retrieve relevant local framework notes (lightweight local RAG)."""
    return __import__('json').dumps(RAGAgent().search(query),indent=2)

@mcp.tool()
def run_test_suite(suite: str = 'all') -> str:
    """Run the UI/API/all Playwright suite. Demo targets only; execution is an external side effect."""
    if suite not in ('all','ui','api'): return 'Invalid suite. Use all, ui or api.'
    # The agent tool executes only the pre-reviewed fixed test catalog, never generated shell text.
    result=run_pipeline(suite=suite,execute=True)
    return __import__('json').dumps({"execution":result.get('execution'),"reporting":result.get('reporting')},indent=2)

@mcp.tool()
def read_execution_report() -> str:
    """Read the latest generated Markdown execution report, if available."""
    p=ROOT/'reports'/'smart-ai-report.md'
    return p.read_text(encoding='utf-8') if p.exists() else 'No report yet. Run a test suite first.'

if __name__=='__main__':
    mcp.run(transport='stdio')
