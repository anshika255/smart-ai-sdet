"""Bounded, in-process conversation memory for the Smart AI SDET Supervisor.

The session stores complete Gemini content turns, including model function-call
messages and MCP function-response messages. It intentionally does not persist
across process restarts in this first version.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4
from typing import Any


def _new_session_id() -> str:
    return uuid4().hex[:12]


@dataclass
class ConversationSession:
    """Retain a bounded number of complete conversation turns for one chat."""

    max_history_turns: int = 8
    max_history_chars: int = 40_000
    session_id: str = field(default_factory=_new_session_id)
    _turns: list[list[Any]] = field(default_factory=list, repr=False)
    _estimated_chars: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.max_history_turns < 1:
            raise ValueError("max_history_turns must be at least 1")
        if self.max_history_chars < 1:
            raise ValueError("max_history_chars must be at least 1")

    @property
    def turn_count(self) -> int:
        return len(self._turns)

    @property
    def estimated_chars(self) -> int:
        """Approximate retained history size; this is not a token count."""
        return self._estimated_chars

    def get_history_contents(self) -> list[Any]:
        """Flatten retained turns in chronological order for Gemini's contents."""
        return [content for turn in self._turns for content in turn]

    @staticmethod
    def _measure_turn(turn: list[Any]) -> int:
        # SDK Content objects are kept intact. Their string representation gives
        # a conservative size estimate that also accounts for tool-call payloads.
        return sum(len(str(content)) for content in turn)

    def add_turn(self, contents: list[Any]) -> None:
        """Append a complete turn and evict oldest complete turns when necessary."""
        if not contents:
            return

        turn = list(contents)
        turn_size = self._measure_turn(turn)
        self._turns.append(turn)
        self._estimated_chars += turn_size

        # Always preserve the newest turn, even when it alone exceeds the budget.
        while len(self._turns) > 1 and (
            len(self._turns) > self.max_history_turns
            or self._estimated_chars > self.max_history_chars
        ):
            removed = self._turns.pop(0)
            self._estimated_chars -= self._measure_turn(removed)

    def reset(self) -> None:
        """Clear history and start a new logical conversation session."""
        self._turns.clear()
        self._estimated_chars = 0
        self.session_id = _new_session_id()
