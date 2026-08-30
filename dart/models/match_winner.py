"""XGBoost match-winner classifier with Platt calibration.

Pipeline:
  XGBClassifier → CalibratedClassifierCV(method='sigmoid')

Calibration is essential: without it, XGBoost probabilities are not
reliable enough for expected-value calculations.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import structlog
from sklearn.calibration import CalibratedClassifierCV
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session
from xgboost import XGBClassifier

from dart.db.models import ModelArtifact

log = structlog.get_logger()

MODEL_NAME = "match_winner"
ARTIFACT_DIR = Path("data/models")

FEATURE_COLS_PATTERN = [
    "p1_avg_three_dart_w",
    "p1_avg_first_nine_w",
    "p1_avg_checkout_pct_w",
    "p1_elo_w",
    "p1_win_rate_w",
    "p2_avg_three_dart_w",
    "p2_avg_first_nine_w",
    "p2_avg_checkout_pct_w",
    "p2_elo_w",
    "p2_win_rate_w",
    "diff_avg_three_dart_w",
    "diff_elo_w",
    "diff_win_rate_w",
    "h2h_total_matches",
    "h2h_p1_win_rate",
    "h2h_avg_set_margin",
    "p1_days_since_last",
    "p2_days_since_last",
    "tournament_format",
    "sets_to_win",
    "round_encoded",
]


class MatchWinnerModel:
    """Wrapper around the trained calibrated classifier."""

    def __init__(self, pipeline: Pipeline, version: str, feature_names: list[str]) -> None:
        self.pipeline = pipeline
        self.version = version
        self.feature_names = feature_names

    def predict_proba_single(self, features: dict[str, Any]) -> float:
        """Return P(player1 wins) for a single feature dict."""
        df = pd.DataFrame([features])
        X = self._extract_features(df)
        prob = self.pipeline.predict_proba(X)[0, 1]
        return float(prob)

    def predict_proba_batch(self, features_df: pd.DataFrame) -> np.ndarray:
        X = self._extract_features(features_df)
        return self.pipeline.predict_proba(X)[:, 1]

    def _extract_features(self, df: pd.DataFrame) -> pd.DataFrame:
        # Keep only known feature columns; fill missing with NaN
        return df.reindex(columns=self.feature_names)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, session: Session, metrics: dict[str, float] | None = None) -> Path:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        path = ARTIFACT_DIR / f"{MODEL_NAME}_{self.version}.joblib"
        joblib.dump(
            {"pipeline": self.pipeline, "feature_names": self.feature_names},
            path,
        )

        # Deactivate previous active models
        session.query(ModelArtifact).filter_by(model_name=MODEL_NAME, is_active=True).update(
            {"is_active": False}
        )

        artifact = ModelArtifact(
            model_name=MODEL_NAME,
            version=self.version,
            trained_at=datetime.now(tz=timezone.utc),
            artifact_path=str(path),
            feature_names=json.dumps(self.feature_names),
            is_active=True,
            val_brier_score=metrics.get("brier_score") if metrics else None,
            val_log_loss=metrics.get("log_loss") if metrics else None,
            val_accuracy=metrics.get("accuracy") if metrics else None,
        )
        session.add(artifact)
        session.commit()
        log.info("model saved", path=str(path), version=self.version)
        return path

    @classmethod
    def load_active(cls, session: Session) -> "MatchWinnerModel | None":
        artifact = (
            session.query(ModelArtifact)
            .filter_by(model_name=MODEL_NAME, is_active=True)
            .order_by(ModelArtifact.trained_at.desc())
            .first()
        )
        if artifact is None:
            return None
        return cls.load_from_path(artifact.artifact_path, artifact.version)

    @classmethod
    def load_from_path(cls, path: str, version: str) -> "MatchWinnerModel":
        payload = joblib.load(path)
        return cls(
            pipeline=payload["pipeline"],
            version=version,
            feature_names=payload["feature_names"],
        )


# ---------------------------------------------------------------------------
# Training factory
# ---------------------------------------------------------------------------

def build_and_train(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    hyperparams: dict | None = None,
) -> tuple["MatchWinnerModel", dict[str, float]]:
    """Train a calibrated XGBoost match-winner model."""
    from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

    hp = hyperparams or {}
    xgb = XGBClassifier(
        n_estimators=hp.get("n_estimators", 300),
        max_depth=hp.get("max_depth", 4),
        learning_rate=hp.get("learning_rate", 0.05),
        subsample=hp.get("subsample", 0.8),
        colsample_bytree=hp.get("colsample_bytree", 0.8),
        use_label_encoder=False,
        eval_metric="logloss",
        random_state=42,
        n_jobs=-1,
    )

    feature_names = list(X_train.columns)

    pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("classifier", CalibratedClassifierCV(xgb, method="sigmoid", cv=5)),
        ]
    )

    log.info("training match winner model", train_rows=len(X_train), features=len(feature_names))
    pipeline.fit(X_train, y_train)

    probs = pipeline.predict_proba(X_val)[:, 1]
    preds = (probs >= 0.5).astype(int)

    metrics = {
        "brier_score": float(brier_score_loss(y_val, probs)),
        "log_loss": float(log_loss(y_val, probs)),
        "accuracy": float(accuracy_score(y_val, preds)),
    }
    log.info("validation metrics", **metrics)

    version = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    model = MatchWinnerModel(pipeline=pipeline, version=version, feature_names=feature_names)
    return model, metrics
