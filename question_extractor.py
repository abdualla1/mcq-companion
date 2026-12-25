"""Turns the raw page reading into typed questions and page states."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from config import Selectors
from models import Option, PageSnapshot, PageState, Question, Submission

PROBE_JS = (Path(__file__).with_name("page_probe.js")).read_text(encoding="utf-8")
_PREFIX = re.compile(r"^\(?([A-Za-z]|\d{1,2})\s*[).:\-]\s*(?=\S)")
_BARE = re.compile(r"^\(?([A-Za-z]|\d{1,2})[).:]?$")


def _split_embedded_choices(text: str, labels: list[str]) -> tuple[str, dict[str, str]]:
    """For dropdowns that list only A/B/C/D, take the wording from lines in the question."""
    wanted = {m.group(1).upper() for label in labels if (m := _BARE.match(label))}
    stem: list[str] = []
    found: dict[str, str] = {}
    current: str | None = None
    for line in text.splitlines():
        match = _PREFIX.match(line)
        key = match.group(1).upper() if match else None
        if key in wanted and key not in found:
            found[key], current = line, key
        elif current:
            found[current] += "\n" + line
        else:
            stem.append(line)
    if set(found) != wanted or not stem:
        return text, {}
    return "\n".join(stem), found


def parse_question(raw: dict[str, Any] | None) -> tuple[Question, tuple[str, ...]] | None:
    """Return the question and the keys currently chosen, or None if unusable."""
    if not raw or not raw["text"] or len(raw["options"]) < 2:
        return None
    text = raw["text"]
    labels = [o["text"] for o in raw["options"]]
    keys = [m.group(1).upper() if (m := _PREFIX.match(t) or _BARE.match(t)) else "" for t in labels]
    if all(_BARE.match(label) for label in labels):
        text, wording = _split_embedded_choices(text, labels)
        labels = [wording.get(key, label) for key, label in zip(keys, labels)]
    if not all(keys) or len(set(keys)) != len(keys):
        keys = [chr(65 + i) if i < 26 else str(i + 1) for i in range(len(labels))]
    if not all(labels):
        return None
    options = tuple(
        Option(key, label, o["value"]) for key, label, o in zip(keys, labels, raw["options"])
    )
    chosen = tuple(key for key, o in zip(keys, raw["options"]) if o["checked"])
    return Question(text, options, bool(raw["multiple"])), chosen


def _classify(raw: dict[str, Any], has_question: bool) -> PageState:
    if raw["login"]:
        return PageState.LOGIN
    if has_question:
        return PageState.QUESTION
    if raw["expired"]:
        return PageState.EXPIRED
    return PageState.BETWEEN if raw["hasNext"] else PageState.UNKNOWN


_PRIORITY = [PageState.LOGIN, PageState.QUESTION, PageState.EXPIRED, PageState.BETWEEN, PageState.UNKNOWN]


def read_page(page: Page, selectors: Selectors, ack: Iterable[str] = ()) -> PageSnapshot:
    """Read every frame. Frames that are mid-navigation are skipped until the next poll."""
    args = {"cfg": asdict(selectors), "ack": list(ack)}
    state = PageState.UNKNOWN
    question: Question | None = None
    chosen: tuple[str, ...] = ()
    feedback: list[str] = []
    has_next = False
    submissions: dict[str, Submission] = {}
    for frame in page.frames:
        try:
            raw = frame.evaluate(PROBE_JS, args)
        except PlaywrightError:
            continue
        parsed = parse_question(raw["question"])
        frame_state = _classify(raw, parsed is not None)
        if _PRIORITY.index(frame_state) < _PRIORITY.index(state):
            state = frame_state
        if parsed and question is None:
            question, chosen = parsed
        if raw["feedback"]:
            feedback.append(raw["feedback"])
        has_next = has_next or raw["hasNext"]
        for item in raw["submissions"]:
            answered = parse_question(item)
            if answered and answered[1]:
                submissions[item["id"]] = Submission(item["id"], *answered)
    return PageSnapshot(
        state, question, chosen, "\n".join(feedback), has_next, tuple(submissions.values())
    )
