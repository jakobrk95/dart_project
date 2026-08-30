"""Train the set-margin regressor.

Target: player1_sets - player2_sets (signed margin).
"""

from __future__ import annotations

import structlog

log = structlog.get_logger()


def run(session) -> None:
    from dart.db.models import MatchResult, Fixture
    from dart.features.feature_store import FeatureStore
    from dart.models.set_margin import build_and_train

    import pandas as pd

    store = FeatureStore(session)
    df = store.build_training_matrix()

    if len(df) < 50:
        log.warning("insufficient data", rows=len(df))
        return

    # Add margin label
    rows_with_margin = []
    for _, row in df.iterrows():
        fixture = session.get(Fixture, int(row["fixture_id"]))
        if fixture is None or fixture.result is None:
            continue
        p1_sets = fixture.result.player1_sets
        p2_sets = fixture.result.player2_sets
        if p1_sets is None or p2_sets is None:
            continue
        r = row.to_dict()
        r["set_margin"] = p1_sets - p2_sets
        rows_with_margin.append(r)

    df2 = pd.DataFrame(rows_with_margin)
    if len(df2) < 30:
        log.warning("too few rows with set margin", rows=len(df2))
        return

    df2 = df2.sort_values("scheduled_at").reset_index(drop=True)
    split_idx = int(len(df2) * 0.8)
    train_df = df2.iloc[:split_idx]
    val_df = df2.iloc[split_idx:]

    exclude = {"fixture_id", "scheduled_at", "label_p1_win", "market_fair_prob_p1", "set_margin"}
    feature_cols = [c for c in df2.columns if c not in exclude]

    X_train = train_df[feature_cols].astype(float)
    y_train = train_df["set_margin"].astype(float)
    X_val = val_df[feature_cols].astype(float)
    y_val = val_df["set_margin"].astype(float)

    model, metrics = build_and_train(X_train, y_train, X_val, y_val)
    model.save(session, metrics)
    log.info("set margin training complete", **metrics)
