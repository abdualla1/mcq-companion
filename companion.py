"""Main loop: watches the portal, stores the user's answers, then asks the solver."""
from __future__ import annotations

import logging
import time
from concurrent.futures import Future
from dataclasses import dataclass, field

from playwright.sync_api import Error as PlaywrightError

from browser import BrowserSession
from config import Selectors, Settings
from controls import ConsoleInput, Controller, RunState
from models import PageSnapshot, PageState, Submission
from portal_inspector import inspect_page
from question_extractor import read_page
from solver import Solution, Solver, SolverError, answer_keys, explain_async
from storage import Storage

log = logging.getLogger("mcq")
HELP = "Commands: start, pause, resume, next, inspect, status, help, stop"


@dataclass
class _Job:
    attempt_id: int
    submission: Submission
    future: Future[Solution]
    started: float = field(default_factory=time.monotonic)


class Companion:
    def __init__(self, settings: Settings, selectors: Selectors, browser: BrowserSession,
                 storage: Storage, solver: Solver | None, console: ConsoleInput) -> None:
        self.settings, self.selectors = settings, selectors
        self.browser, self.storage, self.solver, self.console = browser, storage, solver, console
        self.controller = Controller()
        self.answered = 0
        self.snapshot = PageSnapshot(PageState.UNKNOWN)
        self._ack: list[str] = []
        self._jobs: list[_Job] = []
        self._shown: str | None = None
        self._last_answered: str | None = None
        self._feedback: tuple[int, float] | None = None
        self._logged_in = False
        self._last_save = 0.0

    def run(self) -> None:
        print(HELP)
        print("Log in in the browser window, open a question, then type: "
              + ("start" if self.selectors.ready else "inspect"))
        while self.controller.state is not RunState.STOPPED:
            page = self.browser.page
            if page is None:
                log.info("The browser window was closed")
                break
            try:
                self.tick()
                page.wait_for_timeout(self.settings.poll_ms)
            except PlaywrightError as exc:
                log.warning("Browser hiccup, retrying: %s", exc.message.splitlines()[0])
                time.sleep(self.settings.poll_ms / 1000)
        self._finish_jobs()
        print(f"Stopped. {self.answered} question(s) recorded this session.")

    def tick(self) -> None:
        """One polling step."""
        while (command := self.console.poll()) is not None:
            self.handle(command)
        page = self.browser.page
        if page is None or self.controller.state is RunState.STOPPED:
            return
        ack, self._ack = self._ack, []
        self.snapshot = read_page(page, self.selectors, ack)
        self._watch_session()
        self._collect_solutions()
        if self.controller.state is not RunState.RUNNING:
            return  # answers given while paused stay queued in the tab until resume
        for submission in self.snapshot.submissions:
            if self.settings.max_questions and self.answered >= self.settings.max_questions:
                break
            self._record(submission)
        self._capture_feedback()
        self._announce_question()
        if self.settings.max_questions and self.answered >= self.settings.max_questions and not self._feedback:
            log.info("Question limit reached (%d)", self.settings.max_questions)
            self.controller.apply("stop")

    def handle(self, line: str) -> None:
        command = line.strip().lower()
        if command in {"start", "pause", "resume", "stop"}:
            if command == "start" and not self.selectors.ready:
                print("No selectors yet. Open a question and type: inspect")
            elif self.controller.apply(command):
                log.info("State: %s", self.controller.state.value)
            else:
                print(f"Cannot {command} while {self.controller.state.value}.")
        elif command == "next":
            self._next()
        elif command == "inspect":
            if page := self.browser.page:
                inspect_page(page, self.selectors, self.console.ask,
                             self.settings.data_dir / "inspection.json", self.settings.selectors_path)
        elif command == "status":
            limit = self.settings.max_questions or "no limit"
            print(f"State: {self.controller.state.value} | page: {self.snapshot.state.value} | "
                  f"recorded: {self.answered} (limit: {limit}) | waiting for solver: {len(self._jobs)}")
        elif command:
            print(HELP)

    def _next(self) -> None:
        if self.controller.state is not RunState.RUNNING:
            print("Type start or resume first.")
            return
        question = self.snapshot.question
        if question and question.fingerprint != self._last_answered:
            print("Answer and submit this question first.")
        elif not self.browser.click_next(self.selectors):
            print(f'No "{self.selectors.next_text}" button is visible.')

    def _watch_session(self) -> None:
        state = self.snapshot.state
        if state in {PageState.LOGIN, PageState.EXPIRED}:
            if self._logged_in:
                log.warning("The portal session ended. Log in again in the browser to continue.")
            self._logged_in, self._shown = False, None
        elif state in {PageState.QUESTION, PageState.BETWEEN}:
            if not self._logged_in:
                log.info("Logged in")
            self._logged_in = True
            if time.monotonic() - self._last_save > 30:
                self.browser.save_session()
                self._last_save = time.monotonic()

    def _announce_question(self) -> None:
        question = self.snapshot.question
        if question and question.fingerprint not in {self._shown, self._last_answered}:
            self._shown = question.fingerprint
            log.info("Question open: %s", question.text.splitlines()[0][:100])

    def _record(self, submission: Submission) -> None:
        saved = self.storage.record(submission)
        self._ack.append(submission.id)  # removed from the tab only after it is stored
        if saved is None:
            return
        attempt_id, repeated = saved
        self.answered += 1
        self._last_answered = submission.question.fingerprint
        self._feedback = (attempt_id, time.monotonic() + self.settings.feedback_wait_seconds) \
            if self.selectors.feedback else None
        log.info("Recorded answer %s%s", ",".join(submission.chosen),
                 " (you have answered this question before)" if repeated else "")
        if self.solver:
            self._jobs.append(_Job(attempt_id, submission, explain_async(self.solver, submission)))

    def _capture_feedback(self) -> None:
        if not self._feedback:
            return
        attempt_id, deadline = self._feedback
        if self.snapshot.feedback:
            self.storage.save_feedback(attempt_id, self.snapshot.feedback)
            print(f"Portal feedback: {self.snapshot.feedback}")
            self._feedback = None
        elif time.monotonic() > deadline:
            self._feedback = None

    def _collect_solutions(self) -> None:
        waiting: list[_Job] = []
        for job in self._jobs:
            if job.future.done():
                try:
                    solution = job.future.result()
                except SolverError as exc:
                    self._fail(job, str(exc))
                else:
                    self.storage.save_solution(job.attempt_id, solution)
                    self._show(job.submission, solution)
            elif time.monotonic() - job.started > self.settings.solver_timeout_seconds:
                self._fail(job, "The solver timed out")
            else:
                waiting.append(job)
        self._jobs = waiting

    def _fail(self, job: _Job, error: str) -> None:
        self.storage.save_failure(job.attempt_id, error)
        log.error("Solver failed: %s (retry later with: python main.py solve-pending)", error)

    def _finish_jobs(self) -> None:
        if self._jobs:
            print("Waiting for the solver to finish...")
        while self._jobs:
            self._collect_solutions()
            time.sleep(0.1)

    @staticmethod
    def _show(submission: Submission, solution: Solution) -> None:
        agrees = answer_keys(solution.answer) == tuple(sorted(submission.chosen))
        print(f"\nYou chose {','.join(submission.chosen)}; the solver "
              f"{'agrees' if agrees else 'suggests ' + solution.answer} "
              f"({solution.confidence:.0%} confident)\n{solution.explanation}\n")
