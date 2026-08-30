"""Per-stat XGBoost regressors — predict 3-dart avg and checkout % pre-match."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import structlog
from sklearn.impute import SimpleImputer
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from dart.db.models import ModelArtifact

log = structlog.get_logger()

ARTIFACT_DIR = Path("data/models")

# One model per target stat
STAT_TARGETS = ["three_dart_avg", "checkout_pct"]


class PlayerStatsModel:
    """Wraps a per-stat regressor."""

    def __init__(
        self, stat_name: str, pipeline: Pipeline, version: str, feature_names: list[str]
    ) -> None:
        self.stat_name = stat_name
        self.pipeline = pipeline
        self.version = version
        self.feature_names = feature_names

    @property
    def model_name(self) -> str:
        return f"player_stats_{self.stat_name}"

    def predict_single(self, features: dict[str, Any]) -> float:
        df = pd.DataFrame([features])
        X = df.reindex(columns=self.feature_names)
        return float(self.pipeline.predict(X)[0])

    def save(self, session: Session, metrics: dict[str, float] | None = None) -> Path:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        path = ARTIFACT_DIR / f"{self.model_name}_{self.version}.joblib"
        joblib.dump({"pipeline": self.pipeline, "feature_names": self.feature_names}, path)

        session.query(ModelArtifact).filter_by(model_name=self.model_name, is_active=True).update(
            {"is_active": False}
        )
        artifact = ModelArtifact(
            model_name=self.model_name,
            version=self.version,
            trained_at=datetime.now(tz=timezone.utc),
            artifact_path=str(path),
            feature_names=json.dumps(self.feature_names),
            is_active=True,
            notes=json.dumps(metrics) if metrics else None,
        )
        session.add(artifact)
        session.commit()
        return path

    @classmethod
    def load_active(cls, session: Session, stat_name: str) -> "PlayerStatsModel | None":
        model_name = f"player_stats_{stat_name}"
        artifact = (
            session.query(ModelArtifact)
            .filter_by(model_name=model_name, is_active=True)
            .order_by(ModelArtifact.trained_at.desc())
            .first()
        )
        if artifact is None:
            return None
        payload = joblib.load(artifact.artifact_path)
        return cls(
            stat_name=stat_name,
            pipeline=payload["pipeline"],
            version=artifact.version,
            feature_names=payload["feature_names"],
        )


def build_and_train_all(
    X_train: pd.DataFrame,
    y_train_dict: dict[str, pd.Series],
    X_val: pd.DataFrame,
    y_val_dict: dict[str, pd.Series],
) -> dict[str, tuple["PlayerStatsModel", dict[str, float]]]:
    """Train one model per stat target. Returns {stat_name: (model, metrics)}."""
    results = {}
    for stat in STAT_TARGETS:
        if stat not in y_train_dict:
            continue
        model, metrics = _train_single(stat, X_train, y_train_dict[stat], X_val, y_val_dict[stat])
        results[stat] = (model, metrics)
    return results


def _train_single(
    stat_name: str,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
) -> tuple["PlayerStatsModel", dict[str, float]]:
    feature_names = list(X_train.columns)
    pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("regressor", XGBRegressor(
                n_estimators=200,
                max_depth=4,
                learning_rate=0.05,
                subsample=0.8,
                random_state=42,
                n_jobs=-1,
            )),
        ]
    )
    pipeline.fit(X_train, y_train)
    preds = pipeline.predict(X_val)
    metrics = {"mae": float(mean_absolute_error(y_val, preds))}
    log.info(f"player_stats/{stat_name} trained", **metrics)

    version = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    return PlayerStatsModel(stat_name, pipeline, version, feature_names), metrics
