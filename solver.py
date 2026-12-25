"""The boundary between the browser layer and an AI solver.

A solver is any callable: solve_question(question: str, options: list[Option]) -> Solution
Set its "module:function" in config.toml. See README.md for the full contract.
"""
from __future__ import annotations

import importlib
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Thread

from models import Option, Submission


class SolverError(Exception):
    """Raise this from a solver for an expected failure such as an API error."""


@dataclass(frozen=True)
class Solution:
    answer: str        # an Option.key; for multi-select, keys joined by commas: "A,C"
    explanation: str
    confidence: float  # 0.0 to 1.0


Solver = Callable[[str, list[Option]], Solution]


def load_solver(entry_point: str) -> Solver | None:
    if not entry_point:
        return None
    module_name, _, function_name = entry_point.partition(":")
    try:
        solver = getattr(importlib.import_module(module_name), function_name)
    except (ImportError, AttributeError, ValueError) as exc:
        raise SolverError(f'Cannot load solver "{entry_point}": {exc}') from exc
    if not callable(solver):
        raise SolverError(f'Solver "{entry_point}" is not callable')
    return solver


def answer_keys(answer: str) -> tuple[str, ...]:
    return tuple(sorted({part.strip().upper() for part in answer.split(",") if part.strip()}))


def explain(solver: Solver, submission: Submission) -> Solution:
    """Call the solver for an answered question and validate what it returns.

    Taking a Submission, not a Question, is deliberate: a question the user has
    not answered yet cannot be sent to the solver.
    """
    if not submission.chosen:
        raise SolverError("The question has not been answered yet")
    question = submission.question
    try:
        solution = solver(question.text, list(question.options))
    except SolverError:
        raise
    except Exception as exc:  # third-party module: anything can be raised
        raise SolverError(f"{type(exc).__name__}: {exc}") from exc
    if not isinstance(solution, Solution):
        raise SolverError("The solver must return a Solution")
    keys = answer_keys(str(solution.answer))
    if not keys or not set(keys) <= {o.key for o in question.options}:
        raise SolverError(f"Answer {solution.answer!r} is not one of the options")
    if len(keys) > 1 and not question.multiple:
        raise SolverError("Several answers were returned for a single-choice question")
    if (isinstance(solution.confidence, bool) or not isinstance(solution.confidence, (int, float))
            or not 0 <= solution.confidence <= 1):
        raise SolverError("Confidence must be a number from 0 to 1")
    return Solution(",".join(keys), str(solution.explanation), float(solution.confidence))


def explain_async(solver: Solver, submission: Submission) -> Future[Solution]:
    """Run in a daemon thread so a slow solver never blocks the browser or exit."""
    future: Future[Solution] = Future()

    def work() -> None:
        try:
            future.set_result(explain(solver, submission))
        except SolverError as exc:
            future.set_exception(exc)

    Thread(target=work, daemon=True, name="solver").start()
    return future
