"""Train the match-winner model.

Time-based split: oldest 80% of matches → train, newest 20% → validation.
This preserves temporal integrity and prevents leakage.

Usage:
    python main.py train --model winner
"""

from __future__ import annotations

import structlog

log = structlog.get_logger()


def run(session) -> None:
    from dart.features.feature_store import FeatureStore
    from dart.models.match_winner import build_and_train

    import pandas as pd

    log.info("building training matrix")
    store = FeatureStore(session)
    df = store.build_training_matrix()

    if len(df) < 50:
        log.warning("insufficient data for training", rows=len(df))
        return

    # Time-based split
    df = df.sort_values("scheduled_at").reset_index(drop=True)
    split_idx = int(len(df) * 0.8)
    train_df = df.iloc[:split_idx].copy()
    val_df = df.iloc[split_idx:].copy()

    # Feature columns: everything except metadata and label
    exclude = {"fixture_id", "scheduled_at", "label_p1_win", "market_fair_prob_p1"}
    feature_cols = [c for c in df.columns if c not in exclude and "label" not in c]

    X_train = train_df[feature_cols].astype(float)
    y_train = train_df["label_p1_win"].astype(int)
    X_val = val_df[feature_cols].astype(float)
    y_val = val_df["label_p1_win"].astype(int)

    log.info("split", train=len(X_train), val=len(X_val))

    model, metrics = build_and_train(X_train, y_train, X_val, y_val)
    model.save(session, metrics)

    log.info("training complete", **metrics)

    # Simulate ROI on validation set using market fair prob
    _simulate_roi(val_df, model, feature_cols)


def _simulate_roi(val_df, model, feature_cols) -> None:
    """Log simulated flat-stake ROI on the validation set."""
    from dart.models.value_detector import _expected_value

    import numpy as np

    bets = 0
    profit = 0.0

    for _, row in val_df.iterrows():
        feat = {c: row.get(c) for c in feature_cols}
        prob_p1 = model.predict_proba_single(feat)

        market_fp = row.get("market_fair_prob_p1")
        if market_fp is None or market_fp <= 0:
            continue

        # Implied decimal odds from market
        decimal_odds = 1 / market_fp
        ev = _expected_value(prob_p1, decimal_odds)

        if ev > 0:
            bets += 1
            actual_win = int(row.get("label_p1_win", 0))
            profit += (decimal_odds - 1) if actual_win else -1

    roi = profit / bets if bets > 0 else 0
    log.info("simulated ROI on val set", bets=bets, profit=round(profit, 2), roi_pct=round(roi * 100, 2))
