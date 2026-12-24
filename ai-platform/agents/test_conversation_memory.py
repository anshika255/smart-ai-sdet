"""Offline tests for session memory and Gemini/MCP multi-turn history."""
from __future__ import annotations

import asyncio
import sys
import types as py_types
import unittest
from pathlib import Path
from unittest.mock import patch

AI_PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_PLATFORM))

from agents.conversation_memory import ConversationSession

# The Supervisor imports the project's existing LLM class for type/runtime setup.
# Stub that dependency in this isolated offline test so the add-on can be tested
# without copying or replacing the user's real core.py.
if "agents.core" not in sys.modules:
    core_stub = py_types.ModuleType("agents.core")
    core_stub.LLM = type("LLM", (), {})
    sys.modules["agents.core"] = core_stub

from agents.supervisor import GeminiMCPsupervisor


class FakePart:
    def __init__(self, kind: str, **values):
        self.kind = kind
        self.values = values

    @classmethod
    def from_text(cls, text: str):
        return cls("text", text=text)

    @classmethod
    def from_function_response(cls, name: str, response: dict):
        return cls("function_response", name=name, response=response)


class FakeContent:
    def __init__(self, role: str, parts: list[FakePart]):
        self.role = role
        self.parts = parts


class FakeFunctionDeclaration:
    def __init__(self, **values):
        self.values = values


class FakeGeminiTool:
    def __init__(self, **values):
        self.values = values


class FakeFunctionCall:
    def __init__(self, name: str, args: dict):
        self.name = name
        self.args = args


class FakeCandidate:
    def __init__(self, content):
        self.content = content


class FakeResponse:
    def __init__(self, text=None, function_calls=None, content=None):
        self.text = text
        self.function_calls = function_calls or []
        self.candidates = [FakeCandidate(content)] if content is not None else []


class FakeLLM:
    enabled = True
    model = "offline-test-model"
    client = object()


class FakeMCPClient:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return '{"id":"UI001","title":"Login with valid standard user","framework":"Playwright"}'


class ConversationSessionTests(unittest.TestCase):
    def test_new_session_starts_empty(self):
        session = ConversationSession()
        self.assertEqual(session.turn_count, 0)
        self.assertEqual(session.get_history_contents(), [])
        self.assertTrue(session.session_id)

    def test_complete_turns_are_returned_in_chronological_order(self):
        session = ConversationSession()
        first = ["user: show login cases", "model: found UI001"]
        second = ["user: explain the first one", "model: UI001 checks login"]
        session.add_turn(first)
        session.add_turn(second)
        self.assertEqual(session.get_history_contents(), first + second)
        self.assertEqual(session.turn_count, 2)

    def test_oldest_turn_is_removed_when_turn_limit_is_reached(self):
        session = ConversationSession(max_history_turns=2)
        session.add_turn(["turn one"])
        session.add_turn(["turn two"])
        session.add_turn(["turn three"])
        self.assertEqual(session.turn_count, 2)
        self.assertEqual(session.get_history_contents(), ["turn two", "turn three"])

    def test_oldest_complete_turn_is_removed_when_character_limit_is_reached(self):
        session = ConversationSession(max_history_turns=10, max_history_chars=30)
        session.add_turn(["A" * 15])
        session.add_turn(["B" * 15])
        session.add_turn(["C" * 15])
        self.assertEqual(session.turn_count, 2)
        self.assertEqual(session.get_history_contents(), ["B" * 15, "C" * 15])

    def test_newest_turn_is_preserved_even_if_it_exceeds_budget(self):
        session = ConversationSession(max_history_chars=5)
        newest_turn = ["this latest turn is longer than five characters"]
        session.add_turn(newest_turn)
        self.assertEqual(session.get_history_contents(), newest_turn)
        self.assertEqual(session.turn_count, 1)

    def test_reset_clears_history_and_rotates_session_id(self):
        session = ConversationSession()
        old_session_id = session.session_id
        session.add_turn(["user question", "assistant answer"])
        session.reset()
        self.assertEqual(session.turn_count, 0)
        self.assertEqual(session.estimated_chars, 0)
        self.assertNotEqual(session.session_id, old_session_id)

    def test_sessions_do_not_share_memory(self):
        first = ConversationSession()
        second = ConversationSession()
        first.add_turn(["private to first session"])
        self.assertEqual(second.get_history_contents(), [])

    def test_invalid_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            ConversationSession(max_history_turns=0)
        with self.assertRaises(ValueError):
            ConversationSession(max_history_chars=0)


class SupervisorMultiTurnTests(unittest.IsolatedAsyncioTestCase):
    async def test_function_call_and_result_are_preserved_for_follow_up(self):
        fake_types = py_types.SimpleNamespace(
            Content=FakeContent,
            Part=FakePart,
            FunctionDeclaration=FakeFunctionDeclaration,
            Tool=FakeGeminiTool,
        )
        fake_google = py_types.ModuleType("google")
        fake_google.__path__ = []
        fake_genai = py_types.ModuleType("google.genai")
        fake_genai.types = fake_types

        tool_model_content = FakeContent(
            role="model",
            parts=[FakePart("function_call", name="get_test_case", args={"test_id": "UI001"})],
        )
        tool_response = FakeResponse(
            function_calls=[FakeFunctionCall("get_test_case", {"test_id": "UI001"})],
            content=tool_model_content,
        )
        first_final_content = FakeContent("model", [FakePart.from_text("UI001 checks valid login.")])
        first_final = FakeResponse("UI001 checks valid login.", content=first_final_content)
        follow_up_content = FakeContent("model", [FakePart.from_text("The framework is Playwright.")])
        follow_up_final = FakeResponse("The framework is Playwright.", content=follow_up_content)
        responses = [tool_response, first_final, follow_up_final]
        captured_contents = []

        supervisor = GeminiMCPsupervisor(FakeLLM(), debug=False)

        async def fake_generate(contents, gemini_tool):
            captured_contents.append(list(contents))
            return responses.pop(0)

        supervisor._generate = fake_generate
        mcp_client = FakeMCPClient()
        tools = [
            {
                "name": "get_test_case",
                "description": "Retrieve a test case by ID",
                "inputSchema": {
                    "type": "object",
                    "properties": {"test_id": {"type": "string"}},
                    "required": ["test_id"],
                },
            }
        ]
        session = ConversationSession()

        with patch.dict(sys.modules, {"google": fake_google, "google.genai": fake_genai}):
            first_answer = await supervisor.answer(
                "Explain UI001.", mcp_client, tools, session=session
            )
            self.assertIn("valid login", first_answer)

            follow_up_answer = await supervisor.answer(
                "What automation framework does it use?",
                mcp_client,
                tools,
                session=session,
            )

        self.assertIn("Playwright", follow_up_answer)
        self.assertEqual(mcp_client.calls, [("get_test_case", {"test_id": "UI001"})])
        self.assertEqual(session.turn_count, 2)

        # The follow-up request included the previous user/model/tool-response/model
        # sequence, followed by the new user message.
        follow_up_request_contents = captured_contents[-1]
        self.assertEqual(
            [content.role for content in follow_up_request_contents],
            ["user", "model", "user", "model", "user"],
        )
        previous_function_response = follow_up_request_contents[2].parts[0]
        self.assertEqual(previous_function_response.kind, "function_response")
        self.assertIn("Playwright", previous_function_response.values["response"]["result"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
