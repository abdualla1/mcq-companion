import pytest

from config import ConfigError, load_settings
from controls import Controller, RunState
from logger import redact
from models import Option, Question, Submission
from question_extractor import parse_question
from solver import Solution, SolverError, explain
from storage import Storage


def raw(text, *options, checked=0):
    return {"text": text, "multiple": False, "options": [
        {"text": t, "value": str(i), "checked": i == checked} for i, t in enumerate(options)]}


def submission(chosen=("A",), id="s1"):
    q = Question("Q?", (Option("A", "one", "1"), Option("B", "two", "2")))
    return Submission(id, q, chosen)


def test_printed_letters_are_kept():
    question, chosen = parse_question(raw("Q?", "b) two", "a) one"))
    assert [o.key for o in question.options] == ["B", "A"] and chosen == ("B",)
    assert question.options[0].text == "b) two"


def test_letters_assigned_when_missing():
    question, _ = parse_question(raw("س؟", "نعم", "لا"))
    assert [o.key for o in question.options] == ["A", "B"]


def test_unreadable_option_rejected():
    assert parse_question(raw("Q?", "one", "")) is None


def test_fingerprint_ignores_order_and_spacing():
    a, _ = parse_question(raw("Q  one?", "x", "y"))
    b, _ = parse_question(raw("q one?", "y", "x"))
    assert a.fingerprint == b.fingerprint


@pytest.mark.parametrize("result", [
    Solution("Z", "", .5), Solution("A,B", "", .5), Solution("A", "", 2), Solution("", "", .5), {"answer": "A"}])
def test_bad_solver_results_rejected(result):
    with pytest.raises(SolverError):
        explain(lambda q, o: result, submission())


def test_unanswered_question_never_reaches_solver():
    with pytest.raises(SolverError):
        explain(lambda q, o: pytest.fail("called"), submission(chosen=()))


def test_solver_crash_is_wrapped():
    with pytest.raises(SolverError, match="ZeroDivisionError"):
        explain(lambda q, o: 1 / 0, submission())


def test_storage_duplicates_and_pending(tmp_path):
    db = Storage(tmp_path / "x.db")
    first, repeated = db.record(submission())
    assert not repeated and db.record(submission()) is None
    assert db.record(submission(id="s2"))[1] is True
    db.save_solution(first, Solution("A", "why", .9))
    assert [s.id for _, s in db.unsolved()] == ["s2"]
    assert db.unsolved()[0][1] == submission(id="s2")
    db.close()


def test_controls():
    c = Controller()
    assert not c.apply("pause") and c.apply("start") and c.apply("pause")
    assert c.apply("resume") and c.apply("stop") and not c.apply("start")
    assert c.state is RunState.STOPPED


def test_shipped_config_and_redaction(tmp_path):
    assert load_settings().start_url.startswith("https://pgbot.cu.edu.eg/")
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "none.toml")
    assert "ABC" not in redact("x;jsessionid=ABC?y")
