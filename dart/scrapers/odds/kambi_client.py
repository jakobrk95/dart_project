"""Kambi REST API client for Unibet pre-match dart odds.

Kambi exposes a public JSON REST API — no browser required.
Key endpoints:
  /offering/v2018/{offering}/sport/darting/event.json   → event list
  /offering/v2018/{offering}/betoffer/event/{event_id}.json → markets per event
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from dart.config import settings
from dart.scrapers.base import BaseScraper

# Kambi sport group for darts
DART_GROUP_ID = "sport/darting"

# Market criterion IDs used by Kambi for darts
MARKET_MATCH_WINNER = "MATCH_WINNER"


class KambiClient(BaseScraper):
    """Fetches dart fixtures and odds from the Kambi platform."""

    def __init__(self) -> None:
        self.base = settings.kambi_base_url.rstrip("/")
        self.offering = settings.kambi_offering
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (compatible; DartAnalytics/1.0)",
                "Accept": "application/json",
            }
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scrape(self, **kwargs) -> list[dict[str, Any]]:
        """Return a list of upcoming dart events with odds."""
        events = self._fetch_events()
        self._log("fetched events", count=len(events))

        results = []
        for event in events:
            event_id = event.get("id")
            if not event_id:
                continue
            markets = self._fetch_markets(event_id)
            results.append({"event": event, "markets": markets})

        self._log("scrape complete", fixtures=len(results))
        return results

    def get_event_status(self, kambi_event_id: str) -> str:
        """Return current status string for a single event."""
        try:
            data = self._get(f"/event/{kambi_event_id}.json")
            events = data.get("event", [])
            if events:
                return events[0].get("state", "UNKNOWN")
        except Exception as exc:
            self._warn("status check failed", event_id=kambi_event_id, error=str(exc))
        return "UNKNOWN"

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=30))
    def _fetch_events(self) -> list[dict[str, Any]]:
        data = self._get(f"/sport/darting/event.json", params={"lang": "en_GB", "market": "GB"})
        return data.get("event", [])

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=30))
    def _fetch_markets(self, event_id: str | int) -> list[dict[str, Any]]:
        data = self._get(f"/betoffer/event/{event_id}.json")
        return data.get("betOffer", [])

    def _get(self, path: str, params: dict | None = None) -> dict[str, Any]:
        url = f"{self.base}/{self.offering}{path}"
        resp = self.session.get(url, params=params, timeout=15)
        resp.raise_for_status()
        return resp.json()


# ---------------------------------------------------------------------------
# Parsing helpers — convert raw Kambi JSON to normalised dicts
# ---------------------------------------------------------------------------

def parse_kambi_event(raw_event: dict) -> dict[str, Any]:
    """Extract fixture-level fields from a Kambi event object."""
    start_ts = raw_event.get("start")
    scheduled_at = None
    if start_ts:
        try:
            # Kambi uses millisecond timestamps
            scheduled_at = datetime.fromtimestamp(start_ts / 1000, tz=timezone.utc)
        except (TypeError, ValueError):
            pass

    return {
        "kambi_event_id": str(raw_event.get("id", "")),
        "name": raw_event.get("name", ""),
        "tournament_name": _extract_tournament(raw_event),
        "round": raw_event.get("group", {}).get("name") if isinstance(raw_event.get("group"), dict) else None,
        "status": raw_event.get("state", "UPCOMING"),
        "scheduled_at": scheduled_at,
        "home_name": _participant_name(raw_event, 0),
        "away_name": _participant_name(raw_event, 1),
    }


def parse_kambi_markets(
    raw_markets: list[dict], event_id: str, scraped_at: datetime | None = None
) -> list[dict[str, Any]]:
    """Convert raw betOffer list to normalised odds snapshot dicts."""
    if scraped_at is None:
        scraped_at = datetime.now(tz=timezone.utc)

    snapshots = []
    for market in raw_markets:
        market_type = _resolve_market_type(market)
        if market_type is None:
            continue

        outcomes = market.get("outcome", [])
        implied_probs = [1 / o["oddsAmerican"] if o.get("oddsAmerican") else None for o in outcomes]
        decimal_odds_list = [o.get("odds", 0) / 1000 for o in outcomes]  # Kambi stores in milliodds

        total_implied = sum(p for p in implied_probs if p) if implied_probs else None
        overround = total_implied if total_implied else None

        for outcome, decimal_odds in zip(outcomes, decimal_odds_list):
            if decimal_odds <= 1:
                continue
            implied = 1 / decimal_odds
            fair_prob = implied / overround if overround and overround > 0 else None
            snapshots.append(
                {
                    "kambi_event_id": event_id,
                    "scraped_at": scraped_at,
                    "market_type": market_type,
                    "selection": outcome.get("label", ""),
                    "decimal_odds": decimal_odds,
                    "implied_prob": implied,
                    "overround": overround,
                    "fair_prob": fair_prob,
                }
            )
    return snapshots


def _participant_name(event: dict, index: int) -> str | None:
    participants = event.get("participants", [])
    if len(participants) > index:
        return participants[index].get("name")
    return None


def _extract_tournament(event: dict) -> str:
    path = event.get("path", [])
    if path:
        return path[-1].get("name", "Unknown")
    return "Unknown"


def _resolve_market_type(market: dict) -> str | None:
    criterion = market.get("betOfferType", {})
    crit_id = criterion.get("id")
    label = criterion.get("label", "").upper()
    if "MATCH" in label and "WINNER" in label:
        return "MATCH_WINNER"
    if "HANDICAP" in label or "SET" in label:
        return "HANDICAP"
    # Only return None for markets we truly don't care about
    return None
