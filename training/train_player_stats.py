"""Train per-stat regressors (3-dart avg, checkout %)."""

from __future__ import annotations

import structlog

log = structlog.get_logger()


def run(session) -> None:
    from dart.db.models import Fixture, MatchStats
    from dart.features.feature_store import FeatureStore
    from dart.models.player_stats import build_and_train_all, STAT_TARGETS

    import pandas as pd

    store = FeatureStore(session)
    df = store.build_training_matrix()

    if len(df) < 50:
        log.warning("insufficient data", rows=len(df))
        return

    # For each fixture row, pull player1's post-match stats as targets
    rows_with_stats = []
    for _, row in df.iterrows():
        fixture = session.get(Fixture, int(row["fixture_id"]))
        if fixture is None:
            continue
        p1_stats = (
            session.query(MatchStats)
            .filter_by(fixture_id=fixture.id, player_id=fixture.player1_id)
            .first()
        )
        if p1_stats is None:
            continue
        r = row.to_dict()
        r["three_dart_avg"] = p1_stats.three_dart_avg
        r["checkout_pct"] = p1_stats.checkout_pct
        rows_with_stats.append(r)

    df2 = pd.DataFrame(rows_with_stats).dropna(subset=STAT_TARGETS, how="all")

    if len(df2) < 30:
        log.warning("too few rows with stats", rows=len(df2))
        return

    df2 = df2.sort_values("scheduled_at").reset_index(drop=True)
    split_idx = int(len(df2) * 0.8)
    train_df = df2.iloc[:split_idx]
    val_df = df2.iloc[split_idx:]

    exclude = {"fixture_id", "scheduled_at", "label_p1_win", "market_fair_prob_p1"} | set(STAT_TARGETS)
    feature_cols = [c for c in df2.columns if c not in exclude]

    X_train = train_df[feature_cols].astype(float)
    X_val = val_df[feature_cols].astype(float)

    y_train_dict = {t: train_df[t].astype(float) for t in STAT_TARGETS if t in train_df}
    y_val_dict = {t: val_df[t].astype(float) for t in STAT_TARGETS if t in val_df}

    results = build_and_train_all(X_train, y_train_dict, X_val, y_val_dict)
    for stat, (model, metrics) in results.items():
        model.save(session, metrics)
        log.info(f"player_stats/{stat} saved", **metrics)
