"""Real Chrome against the local mock portal. The test plays the part of the user."""
import time

import pytest

from browser import BrowserSession
from companion import Companion
from config import Selectors, Settings
from controls import ConsoleInput
from mock_portal import Handler, serve
from models import PageState
from solver import Solution
from storage import Storage


@pytest.fixture
def portal():
    server = serve()
    yield f"http://127.0.0.1:{server.server_port}/login"
    server.shutdown()
    server.server_close()


def settings_for(url, tmp_path, **extra):
    extra.setdefault("thinking_delay_seconds", 0)
    return Settings(start_url=url, headless=True, profile_dir=tmp_path / "profile", data_dir=tmp_path,
                    selectors_path=tmp_path / "selectors.json", **extra)


def login(page):
    page.fill("#id", "test")
    page.select_option("#courseId", "1")
    page.click("input[name=OK]")
    page.wait_for_url("**/q1")


def ticks(app, until):
    end = time.monotonic() + 10
    while not until():
        assert time.monotonic() < end, "timed out"
        app.tick()
        app.browser.page.wait_for_timeout(50)


def test_full_flow(portal, tmp_path):
    calls = []

    def solver(question, options):
        calls.append((question, [o.text for o in options]))
        return Solution("A", "because", 0.9)

    settings = settings_for(portal, tmp_path)
    storage, console = Storage(settings.database_path), ConsoleInput()
    with BrowserSession(settings) as browser:
        browser.open_portal()
        app = Companion(settings, Selectors(), browser, storage, solver, console)
        page = browser.page
        app.tick()
        assert app.snapshot.state is PageState.LOGIN
        app.handle("start")
        assert app.controller.state.value == "idle"  # refused before inspection

        login(page)
        for reply in ("", "", "0"):  # options, question, "next" button not on this page
            console.push(reply)
        app.handle("inspect")
        app.handle("start")
        app.tick()
        question = app.snapshot.question
        assert question.text == "Which protocol does SOAP usually run over?\nPick one."
        assert [o.text for o in question.options] == ["HTTP", "ARP", "ICMP"]

        app.handle("next")
        assert page.url.endswith("/q1")            # will not skip an unanswered question
        page.check("input[value='12']")
        app.tick()
        assert calls == [] and Handler.answers == []  # chosen but not submitted: nothing sent

        app.handle("pause")
        page.click("text=Submit Your Answer")
        page.wait_for_url("**/result")
        app.tick()
        assert app.answered == 0
        app.handle("resume")
        ticks(app, lambda: storage.history()[0:1] and storage.history()[0]["status"] == "solved")
        row = storage.history()[0]
        assert (row["chosen"], row["ai_answer"]) == ("B", "A")
        assert Handler.answers == [{"ans": ["12"]}]  # exactly what the user picked
        assert len(calls) == 1

        for reply in ("0", "1"):  # submit button not here; feedback text is entry 1
            console.push(reply)
        app.handle("inspect")
        assert app.selectors.feedback == "#result"

        app.handle("next")
        page.wait_for_url("**/q2*")
        for reply in ("", "", "0"):
            console.push(reply)
        app.handle("inspect")
        app.tick()
        assert app.snapshot.question.text == "What does WSDL describe?"
        assert [o.key for o in app.snapshot.question.options] == ["A", "B", "C"]
        assert app.snapshot.question.options[1].text == "B) A database schema"
        page.select_option("select", "A")
        page.click("text=Submit Your Answer")
        ticks(app, lambda: app.answered == 2 and storage.history()[0]["feedback"])
        assert storage.history()[0]["feedback"] == "Correct! Well done."

        browser.context.clear_cookies()
        page.goto(portal)
        app.tick()
        assert app.snapshot.state is PageState.LOGIN and not app._logged_in
    storage.close()


def test_session_survives_restart(portal, tmp_path):
    settings = settings_for(portal, tmp_path)
    with BrowserSession(settings) as browser:
        browser.open_portal()
        login(browser.page)
    with BrowserSession(settings) as browser:
        browser.open_portal()
        assert browser.page.url.endswith("/q1")
        assert browser.page.locator("input[type=radio]").count() == 3


def test_question_limit_stops(portal, tmp_path):
    settings = settings_for(portal, tmp_path, min_questions=1, max_questions=1)
    storage = Storage(settings.database_path)
    selectors = Selectors(question="form", options="input[type=radio]")
    with BrowserSession(settings) as browser:
        browser.open_portal()
        login(browser.page)
        app = Companion(settings, selectors, browser, storage, None, ConsoleInput())
        app.handle("start")
        app.tick()
        browser.page.check("input[value='11']")
        browser.page.click("text=Submit Your Answer")
        ticks(app, lambda: app.controller.state.value == "stopped")
        app.run()  # already stopped: only closes the session
    assert storage.history()[0]["status"] == "pending"
    assert app.stats.end_reason == "question limit reached" and app.stats.remaining == 0
    storage.close()
