"""Persistent Chrome session. The user logs in by hand; credentials are never read."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from config import Selectors, Settings

log = logging.getLogger("mcq")
_CLICKABLE = "button, input[type=submit], input[type=button], a, [role=button]"


class BrowserError(Exception):
    """The browser could not be started or driven."""


class BrowserSession:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._host = urlsplit(settings.start_url).hostname
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._session_file = settings.profile_dir / "portal_session.json"

    def __enter__(self) -> "BrowserSession":
        self._settings.profile_dir.mkdir(parents=True, exist_ok=True)
        self._playwright = sync_playwright().start()
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                str(self._settings.profile_dir),
                channel=self._settings.channel or None,
                headless=self._settings.headless,
                no_viewport=True,
            )
        except PlaywrightError as exc:
            self._playwright.stop()
            raise BrowserError(
                "Chrome did not start. Close any window already using this profile, or set "
                f'channel = "" and run: python -m playwright install chromium\n{exc}'
            ) from exc
        self._context.set_default_navigation_timeout(self._settings.navigation_timeout_ms)
        return self

    def __exit__(self, *_: object) -> None:
        self.save_session()
        try:
            if self._context:
                self._context.close()
        except PlaywrightError:
            pass  # the user already closed the window
        finally:
            if self._playwright:
                self._playwright.stop()

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise BrowserError("The browser is not running")
        return self._context

    @property
    def page(self) -> Page | None:
        """The newest open tab on the portal, or None when no tab is open."""
        pages = [p for p in self.context.pages if not p.is_closed()]
        portal = [p for p in pages if urlsplit(p.url).hostname == self._host]
        return (portal or pages or [None])[-1]

    def open_portal(self) -> None:
        """Restore the last session if there is one, otherwise open the login page."""
        url = self._restore_session() or self._settings.start_url
        page = self.page or self.context.new_page()
        error: PlaywrightError | None = None
        for attempt in range(1, self._settings.navigation_retries + 1):
            try:
                page.goto(url, wait_until="domcontentloaded")
                return
            except PlaywrightError as exc:
                error = exc
                log.warning("Portal did not load (attempt %d): %s", attempt, exc.message.splitlines()[0])
                page.wait_for_timeout(1000 * attempt)
        raise BrowserError(f"Could not open the portal: {error}")

    def save_session(self) -> None:
        """Chrome drops JSESSIONID-style cookies on exit, so keep the portal's own copy."""
        try:
            page = self.page
            if page is None:
                return
            cookies = [c for c in self.context.cookies() if self._host == c["domain"].lstrip(".")]
            url = re.sub(r";jsessionid=[^?#]*", "", page.url, flags=re.IGNORECASE)
            if urlsplit(url).hostname != self._host or "checklogin" in url.lower():
                url = ""
            self._session_file.write_text(json.dumps({"url": url, "cookies": cookies}), encoding="utf-8")
        except (PlaywrightError, OSError) as exc:
            log.debug("Session not saved: %s", exc)

    def _restore_session(self) -> str:
        if not self._session_file.exists():
            return ""
        try:
            saved = json.loads(self._session_file.read_text(encoding="utf-8"))
            if saved["cookies"]:
                self.context.add_cookies(saved["cookies"])
            return saved["url"]
        except (ValueError, KeyError, OSError, PlaywrightError) as exc:
            log.warning("Saved session ignored: %s", exc)
            return ""

    def click_next(self, selectors: Selectors) -> bool:
        """Click the portal's next-question control. The only click this project makes."""
        page = self.page
        for frame in page.frames if page else []:
            controls = frame.locator(selectors.next_css or _CLICKABLE)
            for i in range(controls.count()):
                item = controls.nth(i)
                label = item.evaluate("e => e.innerText || e.value || e.getAttribute('aria-label') || ''")
                wanted = " ".join(selectors.next_text.split()).casefold()
                if item.is_visible() and wanted in " ".join(label.split()).casefold():
                    item.click()
                    return True
        return False
