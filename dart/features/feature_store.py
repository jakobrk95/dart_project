"""Feature store — assembles feature vectors for ML models.

Critical temporal rule: as_of_date = fixture.scheduled_at - 1 day
to prevent any future information leaking into training data.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import structlog
from sqlalchemy.orm import Session

from dart.db.models import Fixture, MatchResult, OddsSnapshot, Tournament
from dart.features.h2h_features import get_h2h_features
from dart.features.player_features import days_since_last_match, get_player_features

log = structlog.get_logger()

FEATURE_WINDOWS = [5, 10, 20]

TOURNAMENT_FORMAT_MAP = {
    "sets": 0,
    "legs": 1,
}


class FeatureStore:
    def __init__(self, session: Session) -> None:
        self.session = session

    def build_training_matrix(self) -> pd.DataFrame:
        """Build feature matrix from all completed fixtures (for training)."""
        results = (
            self.session.query(MatchResult)
            .join(Fixture, MatchResult.fixture_id == Fixture.id)
            .filter(
                MatchResult.completed_at.isnot(None),
                MatchResult.winner_id.isnot(None),
            )
            .all()
        )

        rows = []
        for result in results:
            fixture = self.session.get(Fixture, result.fixture_id)
            if fixture is None or fixture.scheduled_at is None:
                continue
            row = self._build_row(fixture, label=result.winner_id)
            if row is not None:
                rows.append(row)

        df = pd.DataFrame(rows)
        log.info("training matrix built", rows=len(df))
        return df

    def build_fixture_features(self, fixture_id: int) -> dict[str, Any] | None:
        """Build feature vector for a single upcoming fixture (for inference)."""
        fixture = self.session.get(Fixture, fixture_id)
        if fixture is None:
            return None
        row = self._build_row(fixture, label=None)
        return row

    # ------------------------------------------------------------------
    # Core row builder
    # ------------------------------------------------------------------

    def _build_row(
        self, fixture: Fixture, label: int | None
    ) -> dict[str, Any] | None:
        scheduled = fixture.scheduled_at
        if scheduled is None:
            return None

        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)

        # Temporal cutoff: one day before scheduled kickoff
        as_of = scheduled - timedelta(days=1)

        p1_id = fixture.player1_id
        p2_id = fixture.player2_id

        row: dict[str, Any] = {
            "fixture_id": fixture.id,
            "scheduled_at": scheduled,
        }

        # Per-player features across all windows
        for window in FEATURE_WINDOWS:
            p1_feats = get_player_features(self.session, p1_id, as_of, window)
            p2_feats = get_player_features(self.session, p2_id, as_of, window)

            for key, val in p1_feats.items():
                row[f"p1_{key}"] = val
            for key, val in p2_feats.items():
                row[f"p2_{key}"] = val

            # Differential features (p1 - p2)
            for feat in [
                f"avg_three_dart_w{window}",
                f"avg_first_nine_w{window}",
                f"avg_checkout_pct_w{window}",
                f"elo_w{window}",
                f"win_rate_w{window}",
            ]:
                v1 = p1_feats.get(feat)
                v2 = p2_feats.get(feat)
                row[f"diff_{feat}"] = (v1 - v2) if (v1 is not None and v2 is not None) else None

        # H2H features
        h2h = get_h2h_features(self.session, p1_id, p2_id, as_of)
        row.update(h2h)

        # Days since last match
        row["p1_days_since_last"] = days_since_last_match(self.session, p1_id, as_of)
        row["p2_days_since_last"] = days_since_last_match(self.session, p2_id, as_of)

        # Tournament / format features
        if fixture.tournament_id:
            tournament = self.session.get(Tournament, fixture.tournament_id)
            if tournament:
                row["tournament_format"] = TOURNAMENT_FORMAT_MAP.get(
                    (tournament.format or "").lower(), -1
                )
                row["sets_to_win"] = tournament.sets_to_win
                row["legs_per_set"] = tournament.legs_per_set
            else:
                row["tournament_format"] = -1
                row["sets_to_win"] = None
                row["legs_per_set"] = None
        else:
            row["tournament_format"] = -1
            row["sets_to_win"] = None
            row["legs_per_set"] = None

        # Round encoding
        row["round_encoded"] = _encode_round(fixture.round)

        # Market odds at closest snapshot (for EV calculation during training)
        odds_snap = self._get_latest_odds(fixture.id, as_of, "MATCH_WINNER")
        row["market_fair_prob_p1"] = odds_snap

        # Label: 1 if player1 won, 0 if player2 won
        if label is not None:
            row["label_p1_win"] = 1 if label == p1_id else 0

        return row

    def _get_latest_odds(
        self, fixture_id: int, as_of: datetime, market_type: str
    ) -> float | None:
        snap = (
            self.session.query(OddsSnapshot)
            .filter(
                OddsSnapshot.fixture_id == fixture_id,
                OddsSnapshot.market_type == market_type,
                OddsSnapshot.scraped_at <= as_of,
            )
            .order_by(OddsSnapshot.scraped_at.desc())
            .first()
        )
        if snap and snap.fair_prob is not None:
            return snap.fair_prob
        return None


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

_ROUND_MAP = {
    "final": 10,
    "semi-final": 9,
    "semi final": 9,
    "quarter-final": 8,
    "quarter final": 8,
    "round of 16": 7,
    "last 16": 7,
    "round of 32": 6,
    "last 32": 6,
    "round of 64": 5,
    "preliminary": 4,
    "qualifying": 3,
    "group": 2,
}


def _encode_round(round_str: str | None) -> int:
    if round_str is None:
        return -1
    return _ROUND_MAP.get(round_str.lower().strip(), -1)
