"""Flashscore scraper — uses Playwright with XHR interception.

Strategy:
  1. Navigate to the match detail page
  2. Intercept XHR/fetch responses that contain match statistics JSON
  3. Parse the intercepted payload
  4. Fall back to DOM parsing if XHR interception misses data

Run `playwright install chromium` before first use.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import contextmanager
from typing import Any

import structlog

from dart.config import settings
from dart.scrapers.base import BaseScraper

log = structlog.get_logger()

# Flashscore internal API patterns to intercept
_STAT_URL_PATTERN = re.compile(r"match-statistics|matchstats|summary", re.IGNORECASE)


class FlashscoreScraper(BaseScraper):
    """Scrapes match statistics from Flashscore after a match completes."""

    def __init__(self) -> None:
        self.base_url = settings.flashscore_base_url.rstrip("/")

    def scrape(self, flashscore_id: str, **kwargs) -> list[dict[str, Any]]:
        """Return parsed stats for both players given a Flashscore match ID."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError("playwright not installed — run: playwright install chromium")

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            )
            page = context.new_page()

            captured: list[dict] = []

            def _on_response(response):
                if _STAT_URL_PATTERN.search(response.url):
                    try:
                        body = response.body()
                        data = json.loads(body)
                        captured.append(data)
                    except Exception:
                        pass

            page.on("response", _on_response)

            url = f"{self.base_url}/darts/match/{flashscore_id}/#/match-summary/statistics"
            self._log("navigating", url=url)
            page.goto(url, timeout=30000, wait_until="networkidle")
            time.sleep(2)  # allow late XHR

            # Attempt DOM fallback if no XHR captured
            if not captured:
                captured = self._dom_fallback(page, flashscore_id)

            browser.close()

        if not captured:
            self._warn("no stats captured", flashscore_id=flashscore_id)
            return []

        return self._parse_captured(captured, flashscore_id)

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _parse_captured(
        self, captured: list[dict], flashscore_id: str
    ) -> list[dict[str, Any]]:
        """Convert captured XHR payloads to normalised stat dicts."""
        results = []
        for payload in captured:
            # Flashscore wraps stats in various structures; try common paths
            stats_data = (
                payload.get("statistics")
                or payload.get("matchStatistics")
                or payload.get("data", {}).get("statistics")
                or {}
            )
            if not stats_data:
                continue

            for player_key in ("home", "away"):
                pdata = stats_data.get(player_key, {})
                if not pdata:
                    continue
                results.append(
                    {
                        "flashscore_id": flashscore_id,
                        "player_role": player_key,
                        "three_dart_avg": _safe_float(
                            pdata.get("3DartAvg") or pdata.get("threeDartAverage")
                        ),
                        "first_nine_avg": _safe_float(pdata.get("firstNineAvg")),
                        "checkout_pct": _safe_float(
                            pdata.get("checkoutPct") or pdata.get("checkoutPercentage")
                        ),
                        "max_180s": _safe_int(pdata.get("180s") or pdata.get("hundredAndEighties")),
                        "legs_won": _safe_int(pdata.get("legsWon")),
                        "sets_won": _safe_int(pdata.get("setsWon")),
                    }
                )
        return results

    def _dom_fallback(self, page, flashscore_id: str) -> list[dict]:
        """Attempt to read stat values directly from the DOM."""
        self._warn("falling back to DOM parsing", flashscore_id=flashscore_id)
        try:
            # Generic row extraction — adapt selectors as Flashscore updates
            rows = page.query_selector_all(".statRow")
            stats: dict[str, dict] = {"home": {}, "away": {}}
            for row in rows:
                label_el = row.query_selector(".statCategory")
                home_el = row.query_selector(".statHome")
                away_el = row.query_selector(".statAway")
                if not label_el:
                    continue
                label = label_el.inner_text().strip().lower()
                if home_el:
                    stats["home"][label] = home_el.inner_text().strip()
                if away_el:
                    stats["away"][label] = away_el.inner_text().strip()
            if stats["home"] or stats["away"]:
                return [{"statistics": stats, "_source": "dom"}]
        except Exception as exc:
            self._error("DOM fallback failed", error=str(exc))
        return []


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _safe_float(val) -> float | None:
    try:
        return float(str(val).replace("%", "").replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def _safe_int(val) -> int | None:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None
