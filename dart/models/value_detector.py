"""Value bet detector.

EV  = (model_prob * decimal_odds) - 1
Kelly fraction = (model_prob * odds - 1) / (odds - 1)
A bet is a "value bet" when EV > 0.
"""

from __future__ import annotations

from datetime import datetime, timezone

import structlog
from sqlalchemy.orm import Session

from dart.db.models import Fixture, OddsSnapshot, Prediction

log = structlog.get_logger()

EV_THRESHOLD = 0.0   # positive expected value
KELLY_CAP = 0.25     # never bet more than 25% of bankroll


class ValueDetector:
    def __init__(self, session: Session) -> None:
        self.session = session

    def evaluate_and_save(
        self,
        fixture_id: int,
        prob_p1: float,
        model_version: str,
    ) -> list[Prediction]:
        """Compute EV/Kelly for both sides of a MATCH_WINNER market and persist."""
        fixture = self.session.get(Fixture, fixture_id)
        if fixture is None:
            return []

        # Latest snapshot for MATCH_WINNER market
        snaps = (
            self.session.query(OddsSnapshot)
            .filter_by(fixture_id=fixture_id, market_type="MATCH_WINNER")
            .order_by(OddsSnapshot.scraped_at.desc())
            .all()
        )

        if not snaps:
            log.warning("no odds snapshot for fixture", fixture_id=fixture_id)
            return []

        predictions = []

        # Build selection → odds mapping from latest scrape time
        latest_scrape = snaps[0].scraped_at
        latest_snaps = [s for s in snaps if s.scraped_at == latest_scrape]

        # Map selection name to odds
        odds_map: dict[str, OddsSnapshot] = {s.selection: s for s in latest_snaps}

        player1 = fixture.player1
        player2 = fixture.player2

        pairs = [
            (player1.name if player1 else "Player 1", prob_p1),
            (player2.name if player2 else "Player 2", 1 - prob_p1),
        ]

        for selection_name, model_prob in pairs:
            snap = odds_map.get(selection_name)
            if snap is None:
                # Try partial match
                for key, val in odds_map.items():
                    if selection_name.lower() in key.lower() or key.lower() in selection_name.lower():
                        snap = val
                        break
            if snap is None:
                continue

            decimal_odds = snap.decimal_odds
            fair_prob = snap.fair_prob

            ev = _expected_value(model_prob, decimal_odds)
            kelly = _kelly_fraction(model_prob, decimal_odds)

            pred = Prediction(
                fixture_id=fixture_id,
                model_version=model_version,
                market_type="MATCH_WINNER",
                selection=selection_name,
                model_prob=model_prob,
                fair_prob_market=fair_prob,
                decimal_odds=decimal_odds,
                expected_value=ev,
                is_value_bet=(ev > EV_THRESHOLD),
                kelly_fraction=min(kelly, KELLY_CAP) if kelly and kelly > 0 else 0.0,
            )
            self.session.add(pred)
            predictions.append(pred)

            if ev > EV_THRESHOLD:
                log.info(
                    "VALUE BET FOUND",
                    fixture_id=fixture_id,
                    selection=selection_name,
                    model_prob=round(model_prob, 3),
                    decimal_odds=decimal_odds,
                    ev=round(ev, 3),
                    kelly=round(kelly or 0, 3),
                )

        self.session.commit()
        return predictions


def _expected_value(model_prob: float, decimal_odds: float) -> float:
    return (model_prob * decimal_odds) - 1


def _kelly_fraction(model_prob: float, decimal_odds: float) -> float | None:
    if decimal_odds <= 1:
        return None
    b = decimal_odds - 1
    return (model_prob * b - (1 - model_prob)) / b
