"""Typed settings (config.toml) and page selectors (selectors.json)."""
from __future__ import annotations

import json
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class ConfigError(Exception):
    """Settings are missing or invalid."""


@dataclass(frozen=True)
class Settings:
    start_url: str
    channel: str = "chrome"
    profile_dir: Path = ROOT / "browser_profile"
    navigation_timeout_ms: int = 30_000
    navigation_retries: int = 3
    poll_ms: int = 400
    min_questions: int = 30
    max_questions: int = 40
    thinking_delay_seconds: float = 10.0
    feedback_wait_seconds: float = 5.0
    solver_entry_point: str = ""
    solver_timeout_seconds: float = 60.0
    headless: bool = False
    data_dir: Path = ROOT / "data"
    selectors_path: Path = ROOT / "selectors.json"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "companion.db"


def load_settings(path: Path = ROOT / "config.toml") -> Settings:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        browser = raw.get("browser", {})
        companion = raw.get("companion", {})
        solver = raw.get("solver", {})
        settings = Settings(
            start_url=raw["portal"]["start_url"],
            channel=browser.get("channel", "chrome"),
            profile_dir=path.parent / browser.get("profile_dir", "browser_profile"),
            navigation_timeout_ms=int(browser.get("navigation_timeout_ms", 30_000)),
            navigation_retries=int(browser.get("navigation_retries", 3)),
            poll_ms=int(companion.get("poll_ms", 400)),
            min_questions=int(companion.get("min_questions", 30)),
            max_questions=int(companion.get("max_questions", 40)),
            thinking_delay_seconds=float(companion.get("thinking_delay_seconds", 10)),
            feedback_wait_seconds=float(companion.get("feedback_wait_seconds", 5)),
            solver_entry_point=solver.get("entry_point", ""),
            solver_timeout_seconds=float(solver.get("timeout_seconds", 60)),
            data_dir=path.parent / "data",
            selectors_path=path.parent / "selectors.json",
        )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"Cannot load {path}: {exc}") from exc
    if settings.poll_ms < 50 or settings.navigation_retries < 1:
        raise ConfigError("poll_ms must be >= 50 and navigation_retries >= 1")
    if not 1 <= settings.min_questions <= settings.max_questions:
        raise ConfigError("min_questions must be at least 1 and no larger than max_questions")
    if not 0 <= settings.thinking_delay_seconds <= 600:
        raise ConfigError("thinking_delay_seconds must be from 0 to 600")
    return settings


@dataclass
class Selectors:
    """Login selectors come from the public Login.jsp. The question, option and
    feedback selectors stay empty until `inspect` derives them from the live page."""

    login_password: str = "#password"
    login_course: str = "#courseId"
    question: str = ""
    options: str = ""
    feedback: str = ""
    submit_css: str = ""
    submit_text: str = "Submit Your Answer"
    next_css: str = ""
    next_text: str = "Get Next Question"
    expired_text: list[str] = field(
        default_factory=lambda: ["session expired", "session has expired", "session timed out"]
    )

    @property
    def ready(self) -> bool:
        return bool(self.question and self.options)

    @classmethod
    def load(cls, path: Path) -> "Selectors":
        if not path.exists():
            return cls()
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as exc:
            raise ConfigError(f"Cannot load {path}: {exc}") from exc

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
