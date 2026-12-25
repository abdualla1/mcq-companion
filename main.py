"""Command line entry point."""
from __future__ import annotations

import argparse
import sys

from browser import BrowserError, BrowserSession
from companion import Companion
from config import ConfigError, Selectors, Settings, load_settings
from controls import ConsoleInput
from logger import setup_logging
from solver import SolverError, explain, load_solver
from storage import Storage


def run(settings: Settings, storage: Storage) -> None:
    selectors = Selectors.load(settings.selectors_path)
    solver = load_solver(settings.solver_entry_point)
    if solver is None:
        print("No solver configured: answers will be stored as pending.")
    console = ConsoleInput()
    with BrowserSession(settings) as browser:
        browser.open_portal()
        console.start()
        Companion(settings, selectors, browser, storage, solver, console).run()


def solve_pending(settings: Settings, storage: Storage) -> None:
    solver = load_solver(settings.solver_entry_point)
    if solver is None:
        raise ConfigError("Set [solver] entry_point in config.toml first")
    pending = storage.unsolved()
    print(f"{len(pending)} question(s) to solve")
    for attempt_id, submission in pending:
        try:
            solution = explain(solver, submission)
        except SolverError as exc:
            storage.save_failure(attempt_id, str(exc))
            print(f"#{attempt_id}: failed: {exc}")
        else:
            storage.save_solution(attempt_id, solution)
            print(f"#{attempt_id}: you {','.join(submission.chosen)}, solver {solution.answer}")


def history(storage: Storage, limit: int) -> None:
    for row in storage.history(limit):
        print(f"#{row['id']} {row['answered_at']} [{row['status']}] you: {row['chosen']}"
              f" | solver: {row['ai_answer'] or '-'}\n   {row['question']}")
        for label in ("feedback", "explanation", "error"):
            if row[label]:
                print(f"   {label}: {row[label]}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="MCQ Companion")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="open the portal (default)")
    commands.add_parser("solve-pending", help="send stored, unsolved answers to the solver")
    commands.add_parser("history", help="show recorded questions").add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    storage: Storage | None = None
    try:
        settings = load_settings()
        setup_logging(settings.data_dir)
        storage = Storage(settings.database_path)
        if args.command == "history":
            history(storage, args.limit)
        elif args.command == "solve-pending":
            solve_pending(settings, storage)
        else:
            run(settings, storage)
    except (ConfigError, BrowserError, SolverError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
    finally:
        if storage:
            storage.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
