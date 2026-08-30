"""Stats pipeline — upsert match results and per-player stats."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy.orm import Session

from dart.db.models import Fixture, MatchResult, MatchStats, Player
from dart.scrapers.stats.flashscore_scraper import FlashscoreScraper
from dart.scrapers.stats.sportradar_client import SportradarClient, parse_sportradar_summary

log = structlog.get_logger()


class StatsPipeline:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Flashscore path (post-match)
    # ------------------------------------------------------------------

    def run_flashscore(self, fixture_id: int) -> bool:
        """Scrape Flashscore for a finished fixture and persist stats."""
        fixture = self.session.get(Fixture, fixture_id)
        if fixture is None:
            log.error("fixture not found", fixture_id=fixture_id)
            return False

        if not fixture.flashscore_id:
            log.warning("fixture has no flashscore_id", fixture_id=fixture_id)
            return False

        scraper = FlashscoreScraper()
        raw = scraper.scrape(flashscore_id=fixture.flashscore_id)

        if not raw:
            log.warning("no stats returned", fixture_id=fixture_id)
            return False

        self._upsert_stats_from_flashscore(fixture, raw)
        self.session.commit()
        log.info("flashscore stats saved", fixture_id=fixture_id)
        return True

    # ------------------------------------------------------------------
    # Sportradar path (backfill)
    # ------------------------------------------------------------------

    def run_sportradar(self, season_id: str | None = None) -> dict[str, int]:
        """Backfill historical results from Sportradar."""
        client = SportradarClient()
        raw = client.scrape(season_id=season_id)
        counts = {"fixtures": 0, "results": 0, "stats": 0}

        for summary in raw:
            parsed = parse_sportradar_summary(summary)
            if not parsed:
                continue
            self._upsert_from_sportradar(parsed, counts)

        self.session.commit()
        log.info("sportradar backfill complete", **counts)
        return counts

    # ------------------------------------------------------------------
    # Internal — Flashscore
    # ------------------------------------------------------------------

    def _upsert_stats_from_flashscore(
        self, fixture: Fixture, raw_stats: list[dict]
    ) -> None:
        players = {
            "home": self.session.get(Player, fixture.player1_id),
            "away": self.session.get(Player, fixture.player2_id),
        }

        for stat_row in raw_stats:
            role = stat_row.get("player_role")
            player = players.get(role)
            if player is None:
                continue

            existing = (
                self.session.query(MatchStats)
                .filter_by(fixture_id=fixture.id, player_id=player.id)
                .first()
            )
            if existing:
                ms = existing
            else:
                ms = MatchStats(fixture_id=fixture.id, player_id=player.id)
                self.session.add(ms)

            ms.three_dart_avg = stat_row.get("three_dart_avg") or ms.three_dart_avg
            ms.first_nine_avg = stat_row.get("first_nine_avg") or ms.first_nine_avg
            ms.checkout_pct = stat_row.get("checkout_pct") or ms.checkout_pct
            ms.max_180s = stat_row.get("max_180s") if stat_row.get("max_180s") is not None else ms.max_180s
            ms.legs_won = stat_row.get("legs_won") if stat_row.get("legs_won") is not None else ms.legs_won

        # Mark fixture complete
        fixture.status = "FINISHED"

    # ------------------------------------------------------------------
    # Internal — Sportradar
    # ------------------------------------------------------------------

    def _upsert_from_sportradar(self, parsed: dict, counts: dict) -> None:
        # Resolve players
        p1 = self._get_or_create_player(
            parsed["home_name"], sportradar_id=parsed.get("home_sportradar_id")
        )
        p2 = self._get_or_create_player(
            parsed["away_name"], sportradar_id=parsed.get("away_sportradar_id")
        )
        self.session.flush()

        # Resolve fixture by sportradar event id or name+date match
        event_id = str(parsed.get("sportradar_event_id", ""))
        fixture = self._find_or_create_fixture_sportradar(parsed, p1, p2)
        self.session.flush()

        counts["fixtures"] += 1

        # Upsert result
        winner = (
            p1
            if parsed.get("winner_name") == parsed.get("home_name")
            else p2
            if parsed.get("winner_name") == parsed.get("away_name")
            else None
        )

        existing_result = (
            self.session.query(MatchResult).filter_by(fixture_id=fixture.id).first()
        )
        if not existing_result:
            result = MatchResult(
                fixture_id=fixture.id,
                winner_id=winner.id if winner else None,
                player1_sets=parsed.get("home_sets"),
                player2_sets=parsed.get("away_sets"),
                completed_at=_parse_dt(parsed.get("scheduled_at")),
            )
            self.session.add(result)
            counts["results"] += 1

        # Upsert stats
        for role, player, stat_key in [
            ("home", p1, "home_stats"),
            ("away", p2, "away_stats"),
        ]:
            raw_stat = parsed.get(stat_key, {})
            if not raw_stat:
                continue
            existing_stat = (
                self.session.query(MatchStats)
                .filter_by(fixture_id=fixture.id, player_id=player.id)
                .first()
            )
            if not existing_stat:
                ms = MatchStats(
                    fixture_id=fixture.id,
                    player_id=player.id,
                    three_dart_avg=_safe_float(raw_stat.get("three_dart_average")),
                    first_nine_avg=_safe_float(raw_stat.get("first_nine_average")),
                    checkout_pct=_safe_float(raw_stat.get("checkout_percentage")),
                    max_180s=_safe_int(raw_stat.get("180s")),
                    legs_won=_safe_int(raw_stat.get("legs_won")),
                )
                self.session.add(ms)
                counts["stats"] += 1

    def _get_or_create_player(self, name: str | None, sportradar_id: str | None = None) -> Player:
        if not name:
            name = "Unknown"
        player = self.session.query(Player).filter_by(name=name).first()
        if player is None:
            player = Player(name=name, sportradar_id=sportradar_id)
            self.session.add(player)
        elif sportradar_id and not player.sportradar_id:
            player.sportradar_id = sportradar_id
        return player

    def _find_or_create_fixture_sportradar(
        self, parsed: dict, p1: Player, p2: Player
    ) -> Fixture:
        # Try to match on Kambi or Flashscore ID — may not exist for historical
        # Fall back to player pair + scheduled date
        scheduled_at = _parse_dt(parsed.get("scheduled_at"))
        if scheduled_at:
            fixture = (
                self.session.query(Fixture)
                .filter(
                    Fixture.player1_id == p1.id,
                    Fixture.player2_id == p2.id,
                    Fixture.scheduled_at == scheduled_at,
                )
                .first()
            )
            if fixture:
                return fixture

        fixture = Fixture(
            player1_id=p1.id,
            player2_id=p2.id,
            scheduled_at=scheduled_at,
            status="FINISHED",
        )
        self.session.add(fixture)
        return fixture


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.rstrip("Z")).replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        return None


def _safe_float(val) -> float | None:
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _safe_int(val) -> int | None:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None
