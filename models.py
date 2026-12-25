"""Data types shared by every module."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import Enum


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


@dataclass(frozen=True)
class Option:
    key: str    # "A", "B", ... unique within the question
    text: str   # original wording
    value: str  # the DOM value attribute


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple[Option, ...]
    multiple: bool = False

    @property
    def fingerprint(self) -> str:
        """Same wording and choices give the same id, even if choices are shuffled."""
        parts = [normalize(self.text), *sorted(normalize(o.text) for o in self.options)]
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


@dataclass(frozen=True)
class Submission:
    """An answer the user submitted on the portal."""
    id: str
    question: Question
    chosen: tuple[str, ...]


class PageState(str, Enum):
    LOGIN = "login"
    EXPIRED = "expired"
    QUESTION = "question"
    BETWEEN = "between_questions"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PageSnapshot:
    state: PageState
    question: Question | None = None
    chosen: tuple[str, ...] = ()
    feedback: str = ""
    has_next: bool = False
    submissions: tuple[Submission, ...] = ()
