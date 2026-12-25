"""Derives selectors from the live page after login; the user confirms each choice."""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from config import Selectors
from question_extractor import read_page

log = logging.getLogger("mcq")
SURVEY_JS = Path(__file__).with_name("inspector.js").read_text(encoding="utf-8")
Ask = Callable[[str], str]


def survey(page: Page) -> dict[str, list[dict[str, Any]]]:
    merged: dict[str, list[dict[str, Any]]] = {"groups": [], "buttons": [], "feedback": []}
    for frame in page.frames:
        try:
            found = frame.evaluate(SURVEY_JS)
        except PlaywrightError as exc:
            log.warning("A frame could not be inspected: %s", exc.message.splitlines()[0])
            continue
        for key, items in merged.items():
            items.extend(found[key])
    return merged


def _choose(ask: Ask, title: str, items: list[dict[str, Any]], show: Callable[[dict], str],
            optional: bool = False) -> dict[str, Any] | None:
    if not items:
        return None
    print(f"\n{title}")
    for number, item in enumerate(items, 1):
        print(f"  {number}. {show(item)}")
    default = "0" if optional else "1"
    while True:
        reply = ask(f"Number (0 = none) [{default}]: ").strip() or default
        if reply.isdigit() and int(reply) <= len(items):
            return items[int(reply) - 1] if int(reply) else None
        print("Please type one of the numbers above.")


def inspect_page(page: Page, selectors: Selectors, ask: Ask, report_path: Path,
                 selectors_path: Path) -> bool:
    """Update and save `selectors`. Works on question pages and on feedback pages."""
    current = read_page(page, selectors)
    if current.state.value == "login":
        print("This is the login page. Log in and open a question first.")
        return False
    report = survey(page)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    changed = False

    group = _choose(ask, "Which group holds the answer choices?", report["groups"],
                    lambda g: f"{g['kind']}, {g['count']} entries  ({g['css']})")
    if group:
        question = _choose(ask, "Which text is the question?", group["questions"],
                           lambda q: f"{q['text'][:140]}  ({q['css']})")
        if question:
            selectors.options, selectors.question = group["css"], question["css"]
            changed = True

    for name in ("submit", "next"):
        wanted = getattr(selectors, f"{name}_text").casefold()
        if report["buttons"] and not any(wanted in b["text"].casefold() for b in report["buttons"]):
            button = _choose(ask, f'No "{getattr(selectors, name + "_text")}" button here. Which one is it?',
                             report["buttons"], lambda b: b["text"][:80], optional=True)
            if button:
                setattr(selectors, f"{name}_text", button["text"])
                changed = True

    feedback = _choose(ask, "Which text is the portal's right/wrong feedback, if shown?",
                       report["feedback"], lambda f: f"{f['text'][:140]}  ({f['css']})", optional=True)
    if feedback:
        selectors.feedback = feedback["css"]
        changed = True

    if not changed:
        print("Nothing selected, so the selectors were not changed.")
        return False
    selectors.save(selectors_path)
    result = read_page(page, selectors)
    if result.question:
        print(f"\nExtraction check:\n{result.question.text}")
        for option in result.question.options:
            print(f"  [{option.key}] {option.text}")
        print("If this looks wrong, run `inspect` again and pick another entry.")
    elif group:
        print("The selectors were saved, but no question could be read. Run `inspect` again.")
    return True
