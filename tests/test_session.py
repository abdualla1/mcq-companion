import sqlite3
from concurrent.futures import Future

import pytest

import companion as companion_module
from companion import Companion
from config import ConfigError, Selectors, Settings, load_settings
from controls import ConsoleInput
from models import Option, PageSnapshot, PageState, Question, Submission
from session import choose_limit
from solver import Solution, SolverError
from storage import Storage


class Clock:
    now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakePage:
    def wait_for_timeout(self, ms):
        pass


class FakeBrowser:
    page = FakePage()

    def save_session(self):
        pass


def answer(number, id=None, shuffled=False):
    options = (Option("A", "one", "1"), Option("B", "two", "2"))
    question = Question(f"Question {number}?", options[::-1] if shuffled else options)
    return Submission(id or f"s{number}", question, ("A",))


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(companion_module, "time", clock)
    return clock


@pytest.fixture
def make(tmp_path, monkeypatch, clock):
    stores = []

    def build(solver=None, queue=(), **settings):
        settings = Settings(start_url="http://localhost", data_dir=tmp_path, **settings)
        stores.append(Storage(settings.database_path))
        app = Companion(settings, Selectors(question="q", options="o"), FakeBrowser(), stores[-1],
                        solver, ConsoleInput())
        pending = list(queue)

        def read(page, selectors, ack):
            batch = (pending.pop(0),) if pending else ()
            return PageSnapshot(PageState.BETWEEN, submissions=batch)

        monkeypatch.setattr(companion_module, "read_page", read)
        return app

    yield build
    for store in stores:
        store.close()


# --- random limit ---------------------------------------------------------------

def test_limit_covers_whole_range_inclusive():
    assert {choose_limit(30, 40) for _ in range(5000)} == set(range(30, 41))


def test_default_limit_is_chosen_once_and_fixed(make, monkeypatch):
    calls = []
    monkeypatch.setattr(companion_module, "choose_limit", lambda a, b: calls.append((a, b)) or 33)
    app = make(queue=[answer(i) for i in range(5)])
    app.handle("start")
    for _ in range(5):
        app.tick()
    app.handle("pause")
    app.handle("resume")
    assert calls == [(30, 40)] and app.limit == app.stats.limit == 33


@pytest.mark.parametrize("line", [
    "min_questions = 41", "min_questions = 0", "max_questions = 0",
    "thinking_delay_seconds = -1", "thinking_delay_seconds = nan"])
def test_invalid_settings_rejected(tmp_path, line):
    path = tmp_path / "config.toml"
    path.write_text(f'[portal]\nstart_url = "http://x"\n[companion]\n{line}\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)


def test_shipped_defaults():
    s = load_settings()
    assert (s.min_questions, s.max_questions, s.thinking_delay_seconds) == (30, 40, 10)


# --- duplicates -----------------------------------------------------------------

def test_duplicates_are_saved_but_not_counted(make, capsys):
    app = make(queue=[answer(1), answer(1, "again", shuffled=True), answer(1), answer(2)])
    app.handle("start")
    for _ in range(4):
        app.tick()
    assert (app.answered, app.stats.attempts) == (2, 3)  # the re-sent "s1" is ignored entirely
    assert "repeat, not counted" in capsys.readouterr().out


def test_question_from_earlier_session_counts_again(make):
    first = make(queue=[answer(1)])
    first.handle("start")
    first.tick()
    second = make(queue=[answer(1, "later")])
    second.handle("start")
    second.tick()
    assert second.answered == 1
    assert first.stats.end_reason == "interrupted"  # it was never closed


# --- thinking delay -------------------------------------------------------------

def ready(monkeypatch, result):
    future = Future()
    if isinstance(result, Exception):
        future.set_exception(result)
    elif result:
        future.set_result(result)
    monkeypatch.setattr(companion_module, "explain_async", lambda *_: future)
    return future


def test_recommendation_waits_for_delay_but_is_saved_at_once(make, clock, monkeypatch, capsys):
    ready(monkeypatch, Solution("B", "because", .9))
    app = make(solver=print, queue=[answer(1)])
    app.handle("start")
    app.tick()
    clock.now += 9.9
    app.tick()
    assert "because" not in capsys.readouterr().out
    assert app.stats.solved == 1
    clock.now += 0.2
    app.tick()
    app.tick()
    assert capsys.readouterr().out.count("because") == 1


def test_slow_solver_shows_once_ready(make, clock, monkeypatch, capsys):
    future = ready(monkeypatch, None)
    app = make(solver=print, queue=[answer(1)])
    app.handle("start")
    app.tick()
    clock.now += 20
    app.tick()
    future.set_result(Solution("A", "because", .9))
    app.tick()
    assert "because" in capsys.readouterr().out


@pytest.mark.parametrize("result, wait", [(SolverError("no"), 0), (None, 61)])
def test_failure_and_timeout_are_saved(make, clock, monkeypatch, result, wait):
    ready(monkeypatch, result)
    app = make(solver=print, queue=[answer(1)])
    app.handle("start")
    app.tick()
    app._jobs[0].started = clock.now  # the dataclass default uses the real clock
    clock.now += wait
    app.tick()
    assert app.stats.failed == 1


# --- stopping -------------------------------------------------------------------

def test_stops_at_limit_and_prints_summary(make, monkeypatch, capsys):
    ready(monkeypatch, Solution("A", "because", .9))
    app = make(solver=print, min_questions=3, max_questions=3,
               queue=[answer(1), answer(1, "again"), answer(2), answer(3), answer(4)])
    app.console.push("start")
    app.run()
    out = capsys.readouterr().out
    assert (app.stats.unique, app.stats.attempts, app.stats.remaining) == (3, 4, 0)
    assert app.stats.end_reason == "question limit reached" and app.stats.ended_at
    assert out.count("because") == 4  # pending explanations are still shown before exit
    assert "Progress: 1/3 questions, 2 remaining" in out
    assert "=== Session summary ===" in out and "Repeated answers: 1" in out


def test_user_stop_and_closed_browser(make, monkeypatch):
    app = make(queue=[answer(1)])
    app.handle("start")
    app.tick()
    app.console.push("stop")
    app.run()
    assert app.stats.end_reason == "stopped by user" and app.stats.remaining == app.limit - 1
    closed = make()
    closed.handle("start")
    monkeypatch.setattr(FakeBrowser, "page", None)
    closed.run()
    assert closed.stats.end_reason == "browser closed"


def test_ctrl_c_still_saves_summary(make, monkeypatch, capsys):
    app = make()
    app.handle("start")

    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr(app, "tick", interrupt)
    with pytest.raises(KeyboardInterrupt):
        app.run()
    assert app.stats.end_reason == "interrupted" and "Session summary" in capsys.readouterr().out


def test_stop_before_start_saves_no_session(make, capsys):
    app = make()
    app.console.push("stop")
    app.run()
    assert app.stats is None and "No session was started" in capsys.readouterr().out


# --- database upgrade -----------------------------------------------------------

# The attempts and questions tables exactly as the first release created them.
FIRST_RELEASE = """
CREATE TABLE questions (fingerprint TEXT PRIMARY KEY, text TEXT NOT NULL, options TEXT NOT NULL,
    multiple INTEGER NOT NULL, first_seen TEXT NOT NULL);
CREATE TABLE attempts (id INTEGER PRIMARY KEY, submission_id TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL REFERENCES questions(fingerprint), question TEXT NOT NULL,
    options TEXT NOT NULL, chosen TEXT NOT NULL, answered_at TEXT NOT NULL,
    feedback TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','solved','failed')),
    ai_answer TEXT, explanation TEXT, confidence REAL, error TEXT);
INSERT INTO questions VALUES ('f', 'Old?', '[]', 0, '2026-01-01');
INSERT INTO attempts (submission_id, fingerprint, question, options, chosen, answered_at)
    VALUES ('old', 'f', 'Old?', '[]', 'A', '2026-01-01');
"""


def test_old_database_is_upgraded_without_losing_answers(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(FIRST_RELEASE)
    db.close()
    store = Storage(path)
    session = store.start_session(30)
    store.record(answer(2), session)
    assert [row["question"] for row in store.history()] == ["Question 2?", "Old?"]
    assert store.session_stats(session).unique == 1
    store.close()
