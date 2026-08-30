"""Compute rolling player statistics and ELO ratings.

Critical temporal rule: all lookups use as_of_date < fixture.scheduled_at
to prevent target leakage.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

import structlog
from sqlalchemy import func
from sqlalchemy.orm import Session

from dart.db.models import Fixture, MatchResult, MatchStats, Player, PlayerRollingStats

log = structlog.get_logger()

WINDOWS = [5, 10, 20]
ELO_K = 32
ELO_DEFAULT = 1500.0


def recalculate_rolling_stats(session: Session, player_id: int) -> None:
    """Recompute rolling stats for all windows after a new match result is added."""
    as_of = datetime.now(tz=timezone.utc)
    for window in WINDOWS:
        _compute_and_upsert(session, player_id, as_of, window)
    log.info("rolling stats updated", player_id=player_id)


def get_player_features(
    session: Session, player_id: int, as_of_date: datetime, window: int = 10
) -> dict[str, float | None]:
    """Return the most recent rolling stats for a player as of a given date."""
    row = (
        session.query(PlayerRollingStats)
        .filter(
            PlayerRollingStats.player_id == player_id,
            PlayerRollingStats.window_matches == window,
            PlayerRollingStats.as_of_date <= as_of_date,
        )
        .order_by(PlayerRollingStats.as_of_date.desc())
        .first()
    )
    if row is None:
        return _empty_features(window)
    return {
        f"avg_three_dart_w{window}": row.avg_three_dart,
        f"avg_first_nine_w{window}": row.avg_first_nine,
        f"avg_checkout_pct_w{window}": row.avg_checkout_pct,
        f"avg_180s_w{window}": row.avg_180s,
        f"elo_w{window}": row.elo_rating,
        f"win_rate_w{window}": row.win_rate,
        f"matches_played_w{window}": row.matches_played,
    }


def _empty_features(window: int) -> dict[str, float | None]:
    return {
        f"avg_three_dart_w{window}": None,
        f"avg_first_nine_w{window}": None,
        f"avg_checkout_pct_w{window}": None,
        f"avg_180s_w{window}": None,
        f"elo_w{window}": ELO_DEFAULT,
        f"win_rate_w{window}": None,
        f"matches_played_w{window}": 0,
    }


def _compute_and_upsert(
    session: Session, player_id: int, as_of: datetime, window: int
) -> None:
    """Compute rolling stats for `window` most recent matches and upsert."""
    # Fetch last `window` completed fixtures for this player
    matches = _get_recent_matches(session, player_id, as_of, window)
    if not matches:
        return

    fixture_ids = [m.fixture_id for m in matches]

    # Aggregate stats
    avgs = (
        session.query(
            func.avg(MatchStats.three_dart_avg).label("avg_three_dart"),
            func.avg(MatchStats.first_nine_avg).label("avg_first_nine"),
            func.avg(MatchStats.checkout_pct).label("avg_checkout_pct"),
            func.avg(MatchStats.max_180s).label("avg_180s"),
        )
        .filter(
            MatchStats.player_id == player_id,
            MatchStats.fixture_id.in_(fixture_ids),
        )
        .one()
    )

    # Win rate
    wins = sum(
        1
        for m in matches
        if _is_winner(session, m.fixture_id, player_id)
    )
    win_rate = wins / len(matches) if matches else None

    # ELO
    elo = _compute_elo(session, player_id, as_of)

    existing = (
        session.query(PlayerRollingStats)
        .filter_by(player_id=player_id, window_matches=window, as_of_date=as_of)
        .first()
    )
    if existing:
        row = existing
    else:
        row = PlayerRollingStats(
            player_id=player_id,
            as_of_date=as_of,
            window_matches=window,
        )
        session.add(row)

    row.avg_three_dart = avgs.avg_three_dart
    row.avg_first_nine = avgs.avg_first_nine
    row.avg_checkout_pct = avgs.avg_checkout_pct
    row.avg_180s = avgs.avg_180s
    row.elo_rating = elo
    row.win_rate = win_rate
    row.matches_played = len(matches)


def _get_recent_matches(
    session: Session, player_id: int, as_of: datetime, window: int
) -> list[MatchResult]:
    return (
        session.query(MatchResult)
        .join(Fixture, MatchResult.fixture_id == Fixture.id)
        .filter(
            (Fixture.player1_id == player_id) | (Fixture.player2_id == player_id),
            Fixture.scheduled_at < as_of,
            MatchResult.completed_at.isnot(None),
        )
        .order_by(Fixture.scheduled_at.desc())
        .limit(window)
        .all()
    )


def _is_winner(session: Session, fixture_id: int, player_id: int) -> bool:
    result = session.query(MatchResult).filter_by(fixture_id=fixture_id).first()
    return result is not None and result.winner_id == player_id


def _compute_elo(session: Session, player_id: int, as_of: datetime) -> float:
    """Replay ELO history for the player up to as_of_date."""
    # Chronological matches
    matches = (
        session.query(MatchResult)
        .join(Fixture, MatchResult.fixture_id == Fixture.id)
        .filter(
            (Fixture.player1_id == player_id) | (Fixture.player2_id == player_id),
            Fixture.scheduled_at < as_of,
            MatchResult.completed_at.isnot(None),
        )
        .order_by(Fixture.scheduled_at.asc())
        .all()
    )

    elo = ELO_DEFAULT
    for result in matches:
        opponent_id = _get_opponent(session, result.fixture_id, player_id)
        if opponent_id is None:
            continue
        opponent_elo = _get_elo_at(session, opponent_id, result.completed_at or datetime.min)
        expected = 1 / (1 + 10 ** ((opponent_elo - elo) / 400))
        actual = 1.0 if result.winner_id == player_id else 0.0
        elo += ELO_K * (actual - expected)

    return round(elo, 2)


def _get_opponent(session: Session, fixture_id: int, player_id: int) -> int | None:
    fixture = session.get(Fixture, fixture_id)
    if fixture is None:
        return None
    if fixture.player1_id == player_id:
        return fixture.player2_id
    return fixture.player1_id


def _get_elo_at(session: Session, player_id: int, as_of: datetime) -> float:
    """Best available ELO for a player at a point in time (approximation)."""
    row = (
        session.query(PlayerRollingStats)
        .filter(
            PlayerRollingStats.player_id == player_id,
            PlayerRollingStats.window_matches == 10,
            PlayerRollingStats.as_of_date <= as_of,
        )
        .order_by(PlayerRollingStats.as_of_date.desc())
        .first()
    )
    return row.elo_rating if row else ELO_DEFAULT


def days_since_last_match(session: Session, player_id: int, as_of: datetime) -> float | None:
    """Return days since the player last played (before as_of)."""
    last = (
        session.query(Fixture.scheduled_at)
        .join(MatchResult, MatchResult.fixture_id == Fixture.id)
        .filter(
            (Fixture.player1_id == player_id) | (Fixture.player2_id == player_id),
            Fixture.scheduled_at < as_of,
        )
        .order_by(Fixture.scheduled_at.desc())
        .first()
    )
    if last and last[0]:
        last_dt = last[0].replace(tzinfo=timezone.utc) if last[0].tzinfo is None else last[0]
        return (as_of - last_dt).total_seconds() / 86400
    return None
