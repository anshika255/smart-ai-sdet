
"""Reusable stdio MCP client for Smart AI SDET."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
SERVER_PATH = ROOT / "ai-platform" / "mcp_server" / "server.py"


class MCPToolClient:

    def __init__(self, server_path: Path = SERVER_PATH):
        self.server_path = server_path
        self._exit_stack = None
        self.session = None

    async def __aenter__(self):
        self._exit_stack = AsyncExitStack()

        try:
            env = os.environ.copy()

            params = StdioServerParameters(
                command=sys.executable,
                args=[str(self.server_path)],
                env=env
            )

            read_stream, write_stream = (
                await self._exit_stack.enter_async_context(
                    stdio_client(params)
                )
            )

            self.session = await self._exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )

            await self.session.initialize()

            return self

        except BaseException:
            await self._exit_stack.aclose()
            self._exit_stack = None
            raise

    async def __aexit__(self, exc_type, exc, traceback):
        if self._exit_stack:
            await self._exit_stack.__aexit__(
                exc_type, exc, traceback
            )
            self._exit_stack = None
            self.session = None

    async def list_tools(self) -> list[dict[str, Any]]:
        if not self.session:
            raise RuntimeError("MCP client is not connected")

        result = await self.session.list_tools()

        return [
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.inputSchema
            }
            for tool in result.tools
        ]

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None
    ) -> str:

        if not self.session:
            raise RuntimeError("MCP client is not connected")

        result = await self.session.call_tool(
            name,
            arguments or {}
        )

        text_parts = [
            item.text
            for item in result.content
            if hasattr(item, "text")
        ]

        text = "\n".join(text_parts)

        if getattr(result, "isError", False):
            raise RuntimeError(
                text or f"MCP tool '{name}' failed"
            )

        return text
