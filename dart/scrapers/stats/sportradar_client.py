"""Sportradar Darts API client — used for historical backfill.

Docs: https://developer.sportradar.com/darts/reference
Endpoints used:
  GET /seasons.json                → list seasons
  GET /seasons/{id}/summaries.json → match summaries with stats
  GET /sport_events/{id}/timeline.json → throw-level data (optional)
"""

from __future__ import annotations

from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from dart.config import settings
from dart.scrapers.base import BaseScraper


class SportradarClient(BaseScraper):
    """Fetches historical dart match data from Sportradar."""

    def __init__(self) -> None:
        self.base = settings.sportradar_base_url.rstrip("/")
        self.api_key = settings.sportradar_api_key
        self.session = requests.Session()
        self.session.params = {"api_key": self.api_key}  # type: ignore[assignment]
        self.session.headers["Accept"] = "application/json"

    def scrape(self, season_id: str | None = None, **kwargs) -> list[dict[str, Any]]:
        """Fetch summaries for a given season (or all seasons if None)."""
        if not self.api_key:
            self._warn("SPORTRADAR_API_KEY not set — skipping historical backfill")
            return []

        if season_id:
            return self._fetch_season_summaries(season_id)

        seasons = self.get_seasons()
        all_records = []
        for s in seasons:
            sid = s.get("id", "")
            if not sid:
                continue
            self._log("fetching season", season_id=sid, name=s.get("name"))
            records = self._fetch_season_summaries(sid)
            all_records.extend(records)
        return all_records

    def get_seasons(self) -> list[dict[str, Any]]:
        data = self._get("/seasons.json")
        return data.get("seasons", [])

    def get_sport_event_timeline(self, sport_event_id: str) -> dict[str, Any]:
        """Return throw-level timeline for a single match."""
        return self._get(f"/sport_events/{sport_event_id}/timeline.json")

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=5, max=60))
    def _fetch_season_summaries(self, season_id: str) -> list[dict[str, Any]]:
        data = self._get(f"/seasons/{season_id}/summaries.json")
        return data.get("summaries", [])

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=5, max=60))
    def _get(self, path: str, params: dict | None = None) -> dict[str, Any]:
        url = f"{self.base}{path}"
        resp = self.session.get(url, params=params, timeout=20)
        resp.raise_for_status()
        return resp.json()


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def parse_sportradar_summary(summary: dict) -> dict[str, Any] | None:
    """Convert a Sportradar summary record to our normalised format."""
    sport_event = summary.get("sport_event", {})
    status = summary.get("sport_event_status", {})
    statistics = summary.get("statistics", {})

    competitors = sport_event.get("competitors", [])
    if len(competitors) < 2:
        return None

    home = competitors[0]
    away = competitors[1]

    home_stats = _find_competitor_stats(statistics, home.get("id", ""))
    away_stats = _find_competitor_stats(statistics, away.get("id", ""))

    return {
        "sportradar_event_id": sport_event.get("id"),
        "scheduled_at": sport_event.get("scheduled"),
        "home_name": home.get("name"),
        "away_name": away.get("name"),
        "home_sportradar_id": home.get("id"),
        "away_sportradar_id": away.get("id"),
        "winner_name": _resolve_winner(status, home, away),
        "home_sets": _safe_int(status.get("home_score")),
        "away_sets": _safe_int(status.get("away_score")),
        "home_stats": home_stats,
        "away_stats": away_stats,
        "tournament_name": _extract_tournament(sport_event),
        "round": sport_event.get("round", {}).get("name"),
    }


def _find_competitor_stats(statistics: dict, competitor_id: str) -> dict:
    for comp in statistics.get("competitors", []):
        if comp.get("id") == competitor_id:
            return comp.get("statistics", {})
    return {}


def _resolve_winner(status: dict, home: dict, away: dict) -> str | None:
    winner_id = status.get("winner_id")
    if winner_id == home.get("id"):
        return home.get("name")
    if winner_id == away.get("id"):
        return away.get("name")
    return None


def _extract_tournament(sport_event: dict) -> str:
    competition = sport_event.get("competition", {})
    return competition.get("name", "Unknown")


def _safe_int(val) -> int | None:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None
