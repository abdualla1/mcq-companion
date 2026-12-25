# MCQ Companion

Opens the Cairo University MCQ Training System in Chrome, reads each question, and
records the answers **you** submit. After you submit, it can pass the question to a
solver module that explains the answer.

It never selects an option or submits an answer. The only thing it clicks is
"Get Next Question", when you type `next`.

## Install

Needs Python 3.11+ and Google Chrome. In PowerShell, from this folder:

    py -3.13 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt

No Chrome? Set `channel = ""` in `config.toml` and run
`.venv\Scripts\python -m playwright install chromium`.

## First run

    .venv\Scripts\python main.py

1. Log in yourself in the Chrome window. Your ID and password are never read or stored.
2. Open a question, then type `inspect` in the terminal. It lists the option groups and
   question texts found on the live page. Pick the right ones and check the extraction it prints.
3. Type `start`, then answer and submit questions on the portal as usual.
4. Optional: after submitting, type `inspect` on the result page to pick the portal's
   right/wrong message, so it is saved too.

The choices are saved in `selectors.json`; later runs only need `start`. Run `inspect`
again if the site changes.

| Command | Effect |
|---|---|
| `start` | Begin recording |
| `pause` / `resume` | Stop and continue. Answers given while paused are processed on resume, if the tab stays open |
| `next` | Click "Get Next Question" (refused while the current question is unanswered) |
| `inspect` | Choose selectors from the current page |
| `status` | State, page type, session limit, progress and questions remaining |
| `stop` | Save the session and exit |

Other commands:

    .venv\Scripts\python main.py history --limit 20
    .venv\Scripts\python main.py solve-pending

## Study sessions

Each run picks a question limit at random and keeps it for the whole session. It is shown
at launch, and the session is saved once you type `start`.

Settings in `config.toml`, under `[companion]`:

| Setting | Default | Meaning |
|---|---|---|
| `min_questions` | 30 | Lowest possible limit (at least 1) |
| `max_questions` | 40 | Highest possible limit. Set both to the same number for a fixed limit |
| `thinking_delay_seconds` | 10 | Shortest wait between submitting your answer and seeing the AI's view (0 to 600) |

- Progress and questions remaining are printed after every answer.
- Only different questions count. Answering the same one again is saved but not counted,
  even if its choices are in another order. The count starts fresh each session.
- The solver works during the delay, so a slow one does not add to it unless it takes longer.
- At the limit, recording stops, remaining explanations are shown, and the program exits
  with a summary. `stop`, closing the browser and Ctrl+C also print the summary.
- `max_questions = 0` no longer means unlimited; use a high number instead.

Limits, start and end times, end reasons and every answer are saved in SQLite as you go, in
the `sessions` and `attempts` tables. Databases from earlier versions are upgraded
automatically. A session cut off by a crash is marked `interrupted` at the next `start`.

## Solver interface

The browser layer knows only one function:

```python
# my_solver.py
from models import Option
from solver import Solution, SolverError

def solve_question(question: str, options: list[Option]) -> Solution:
    ...
    return Solution(answer="B", explanation="Brief explanation", confidence=0.95)
```

Enable it in `config.toml`:

    [solver]
    entry_point = "my_solver:solve_question"

**Input**
- `question`: the original text. Line breaks are kept.
- `options`: each has `key` ("A", "B", ...), `text` (original wording) and `value` (DOM value).

**Output**
- `answer`: one of the option keys. For checkbox questions, join keys with commas: `"A,C"`.
- `explanation`: text shown to the user.
- `confidence`: a number from 0 to 1.

**Rules**
- It is called only after the user has submitted an answer. `solver.explain()` takes a
  `Submission`, which includes the user's choice, so unanswered questions cannot be sent.
- Calls run on background threads and may overlap, so the function must be thread-safe.
  It must not use Playwright.
- Raise `SolverError` for expected failures. Any other exception is caught too, and the
  attempt is marked `failed`.
- Invalid results (unknown key, several answers to a single-choice question, confidence
  out of range) are rejected and marked `failed`.
- After `timeout_seconds` the attempt is marked `failed`. The thread is not killed, so set
  a shorter timeout in your own API client.
- `solve-pending` retries `pending` and `failed` attempts one at a time.
- Read API keys from the environment. `.env` is in `.gitignore`, but this project does not load it.

## Modules

| File | Role |
|---|---|
| `main.py` | Commands and wiring |
| `companion.py` | Main loop |
| `browser.py` | Chrome profile, session save/restore, navigation |
| `portal_inspector.py`, `inspector.js` | Derive selectors from the live page |
| `question_extractor.py`, `page_probe.js` | Read questions, page state and submitted answers |
| `solver.py` | Solver contract, loading, validation |
| `session.py` | Question limit, progress and summary |
| `storage.py` | SQLite history (`data/companion.db`) |
| `controls.py` | Run states and console input |
| `config.py`, `models.py`, `logger.py` | Settings, shared types, logging |

## Private files

`browser_profile/` holds your logged-in session, including `portal_session.json`. Don't
share it; delete it to sign out completely. Git ignores it along with `data/`. If the
project is in a synced folder such as OneDrive, both are uploaded unless you exclude them.

## Limits

- An answer counts as submitted when you click the submit button with an option selected. If
  the portal then rejects it, it is still recorded.
- Questions shown only as images cannot be read.
- If the portal ends the session on its server, you need to log in again.

## Tests

    .venv\Scripts\python -m pytest

Browser tests use headless Chrome and a local mock site, not the real portal.
