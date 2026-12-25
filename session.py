"""Study-session rules: the question limit, progress line and closing summary."""
from __future__ import annotations

import random
from dataclasses import dataclass


def choose_limit(minimum: int, maximum: int) -> int:
    """Pick the session's question limit, both ends included. Called once per session."""
    return random.randint(minimum, maximum)


@dataclass(frozen=True)
class SessionStats:
    limit: int
    unique: int       # different questions answered in this session
    attempts: int     # every submitted answer, repeats included
    agreed: int       # solver gave the same answer as the user
    solved: int
    pending: int
    failed: int
    started_at: str
    ended_at: str | None
    end_reason: str | None

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.unique)

    def progress(self) -> str:
        return f"Progress: {self.unique}/{self.limit} questions, {self.remaining} remaining"

    def summary(self) -> str:
        return "\n".join([
            "\n=== Session summary ===",
            f"Ended:            {self.end_reason or 'still open'}",
            f"Time (UTC):       {self.started_at} to {self.ended_at or '-'}",
            f"Session limit:    {self.limit}",
            f"Questions done:   {self.unique}",
            f"Remaining:        {self.remaining}",
            f"Repeated answers: {self.attempts - self.unique} (not counted)",
            f"Solver:           agreed on {self.agreed} of {self.solved}; "
            f"{self.pending} pending, {self.failed} failed",
        ])
