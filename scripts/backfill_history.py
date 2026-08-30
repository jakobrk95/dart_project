"""Populate DB from Sportradar historical data.

Usage:
    python main.py backfill
    python main.py backfill --season-id sr:season:12345
"""

from __future__ import annotations

import argparse

import structlog

log = structlog.get_logger()


def run(session, season_id: str | None = None) -> None:
    from dart.pipeline.stats_pipeline import StatsPipeline
    from dart.features.player_features import recalculate_rolling_stats
    from dart.features.h2h_features import update_h2h
    from dart.db.models import Fixture, Player
    from sqlalchemy import select

    pipeline = StatsPipeline(session)
    counts = pipeline.run_sportradar(season_id=season_id)
    log.info("backfill ingestion complete", **counts)

    # Recompute rolling stats for all players
    log.info("recalculating rolling stats for all players")
    players = session.execute(select(Player)).scalars().all()
    for player in players:
        try:
            recalculate_rolling_stats(session, player.id)
        except Exception as exc:
            log.warning("rolling stats failed for player", player_id=player.id, error=str(exc))

    # Recompute H2H for all player pairs that have played each other
    log.info("recalculating H2H records")
    pairs_seen = set()
    fixtures = session.execute(select(Fixture)).scalars().all()
    for fixture in fixtures:
        pair = (min(fixture.player1_id, fixture.player2_id), max(fixture.player1_id, fixture.player2_id))
        if pair in pairs_seen:
            continue
        pairs_seen.add(pair)
        try:
            update_h2h(session, fixture.player1_id, fixture.player2_id)
        except Exception as exc:
            log.warning("h2h update failed", pair=pair, error=str(exc))

    session.commit()
    log.info("backfill complete", players=len(players), pairs=len(pairs_seen))
