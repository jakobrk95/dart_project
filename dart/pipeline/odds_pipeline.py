"""Odds pipeline — validate and upsert fixtures, players, and odds snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy.orm import Session

from dart.db.models import Fixture, OddsSnapshot, Player, Tournament
from dart.scrapers.odds.kambi_client import KambiClient, parse_kambi_event, parse_kambi_markets

log = structlog.get_logger()


class OddsPipeline:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Entry points
    # ------------------------------------------------------------------

    def run(self) -> dict[str, int]:
        """Scrape odds and upsert all data. Returns counts."""
        client = KambiClient()
        raw = client.scrape()
        return self.process(raw)

    def process(self, raw_records: list[dict[str, Any]]) -> dict[str, int]:
        counts = {"fixtures": 0, "players": 0, "snapshots": 0}
        now = datetime.now(tz=timezone.utc)

        for record in raw_records:
            raw_event = record["event"]
            raw_markets = record["markets"]

            event_data = parse_kambi_event(raw_event)
            kambi_id = event_data["kambi_event_id"]

            # Resolve or create players
            p1 = self._get_or_create_player(event_data.get("home_name"))
            p2 = self._get_or_create_player(event_data.get("away_name"))
            if p1 is None or p2 is None:
                log.warning("skipping event — missing player names", kambi_event_id=kambi_id)
                continue
            if p1.id != p1.id:  # force flush so IDs are set
                pass
            self.session.flush()

            # Resolve or create tournament
            tournament = self._get_or_create_tournament(event_data.get("tournament_name", "Unknown"))
            self.session.flush()

            # Upsert fixture
            fixture, created = self._upsert_fixture(event_data, p1, p2, tournament)
            if created:
                counts["fixtures"] += 1
            self.session.flush()

            # Upsert odds snapshots
            snapshot_dicts = parse_kambi_markets(raw_markets, kambi_id, scraped_at=now)
            for sd in snapshot_dicts:
                snap = OddsSnapshot(
                    fixture_id=fixture.id,
                    scraped_at=sd["scraped_at"],
                    market_type=sd["market_type"],
                    selection=sd["selection"],
                    decimal_odds=sd["decimal_odds"],
                    implied_prob=sd["implied_prob"],
                    overround=sd.get("overround"),
                    fair_prob=sd.get("fair_prob"),
                )
                self.session.add(snap)
                counts["snapshots"] += 1

        self.session.commit()
        log.info("odds pipeline complete", **counts)
        return counts

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_or_create_player(self, name: str | None) -> Player | None:
        if not name:
            return None
        player = self.session.query(Player).filter_by(name=name).first()
        if player is None:
            player = Player(name=name)
            self.session.add(player)
            log.info("new player", name=name)
        return player

    def _get_or_create_tournament(self, name: str) -> Tournament:
        tournament = self.session.query(Tournament).filter_by(name=name, organizer="PDC").first()
        if tournament is None:
            tournament = Tournament(name=name, organizer="PDC")
            self.session.add(tournament)
            log.info("new tournament", name=name)
        return tournament

    def _upsert_fixture(
        self,
        event_data: dict,
        p1: Player,
        p2: Player,
        tournament: Tournament,
    ) -> tuple[Fixture, bool]:
        kambi_id = event_data["kambi_event_id"]
        fixture = self.session.query(Fixture).filter_by(kambi_event_id=kambi_id).first()
        created = False
        if fixture is None:
            fixture = Fixture(
                kambi_event_id=kambi_id,
                tournament_id=tournament.id,
                round=event_data.get("round"),
                player1_id=p1.id,
                player2_id=p2.id,
                scheduled_at=event_data.get("scheduled_at"),
                status=event_data.get("status", "UPCOMING"),
            )
            self.session.add(fixture)
            created = True
            log.info("new fixture", kambi_event_id=kambi_id, p1=p1.name, p2=p2.name)
        else:
            # Update mutable fields
            fixture.status = event_data.get("status", fixture.status)
            if event_data.get("scheduled_at"):
                fixture.scheduled_at = event_data["scheduled_at"]
        return fixture, created
