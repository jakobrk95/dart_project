"""Head-to-head feature computation."""

from __future__ import annotations

from datetime import datetime, timezone

import structlog
from sqlalchemy.orm import Session

from dart.db.models import Fixture, H2HRecord, MatchResult

log = structlog.get_logger()


def get_h2h_features(
    session: Session, player1_id: int, player2_id: int, as_of_date: datetime
) -> dict[str, float | None]:
    """Return H2H stats for player1 vs player2 as of a given date."""
    # Canonical ordering: lower id first to avoid duplicate records
    canonical = _canonical_pair(player1_id, player2_id)
    flipped = canonical != (player1_id, player2_id)

    record = (
        session.query(H2HRecord)
        .filter_by(player1_id=canonical[0], player2_id=canonical[1])
        .first()
    )

    if record is None or record.total_matches == 0:
        return {
            "h2h_total_matches": 0,
            "h2h_p1_win_rate": None,
            "h2h_avg_set_margin": None,
        }

    p1_wins = record.player1_wins if not flipped else (record.total_matches - record.player1_wins)
    win_rate = p1_wins / record.total_matches if record.total_matches > 0 else None
    margin = record.avg_set_margin
    if flipped and margin is not None:
        margin = -margin

    return {
        "h2h_total_matches": record.total_matches,
        "h2h_p1_win_rate": win_rate,
        "h2h_avg_set_margin": margin,
    }


def update_h2h(session: Session, player1_id: int, player2_id: int) -> None:
    """Recompute H2H record from all completed fixtures between these two players."""
    canonical = _canonical_pair(player1_id, player2_id)

    # All completed matches between this pair
    results = (
        session.query(MatchResult)
        .join(Fixture, MatchResult.fixture_id == Fixture.id)
        .filter(
            (
                (Fixture.player1_id == canonical[0]) & (Fixture.player2_id == canonical[1])
            )
            | (
                (Fixture.player1_id == canonical[1]) & (Fixture.player2_id == canonical[0])
            ),
            MatchResult.completed_at.isnot(None),
        )
        .all()
    )

    total = len(results)
    p1_wins = 0
    set_margins = []

    for result in results:
        fixture = session.get(Fixture, result.fixture_id)
        if not fixture:
            continue
        # Canonical player1 win?
        if result.winner_id == canonical[0]:
            p1_wins += 1

        # Set margin from canonical p1's perspective
        if fixture.player1_id == canonical[0]:
            p1s = result.player1_sets
            p2s = result.player2_sets
        else:
            p1s = result.player2_sets
            p2s = result.player1_sets

        if p1s is not None and p2s is not None:
            set_margins.append(p1s - p2s)

    avg_margin = sum(set_margins) / len(set_margins) if set_margins else None

    record = (
        session.query(H2HRecord)
        .filter_by(player1_id=canonical[0], player2_id=canonical[1])
        .first()
    )
    if record is None:
        record = H2HRecord(player1_id=canonical[0], player2_id=canonical[1])
        session.add(record)

    record.total_matches = total
    record.player1_wins = p1_wins
    record.avg_set_margin = avg_margin
    record.last_updated = datetime.now(tz=timezone.utc)
    log.debug("h2h updated", p1=canonical[0], p2=canonical[1], total=total, p1_wins=p1_wins)


def _canonical_pair(a: int, b: int) -> tuple[int, int]:
    return (min(a, b), max(a, b))
