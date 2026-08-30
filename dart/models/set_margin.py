"""XGBoost set-margin regressor — predicts expected set margin for handicap markets."""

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
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from dart.db.models import ModelArtifact

log = structlog.get_logger()

MODEL_NAME = "set_margin"
ARTIFACT_DIR = Path("data/models")


class SetMarginModel:
    def __init__(self, pipeline: Pipeline, version: str, feature_names: list[str]) -> None:
        self.pipeline = pipeline
        self.version = version
        self.feature_names = feature_names

    def predict_single(self, features: dict[str, Any]) -> float:
        df = pd.DataFrame([features])
        X = df.reindex(columns=self.feature_names)
        return float(self.pipeline.predict(X)[0])

    def predict_batch(self, features_df: pd.DataFrame) -> np.ndarray:
        X = features_df.reindex(columns=self.feature_names)
        return self.pipeline.predict(X)

    def save(self, session: Session, metrics: dict[str, float] | None = None) -> Path:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        path = ARTIFACT_DIR / f"{MODEL_NAME}_{self.version}.joblib"
        joblib.dump({"pipeline": self.pipeline, "feature_names": self.feature_names}, path)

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
            notes=json.dumps(metrics) if metrics else None,
        )
        session.add(artifact)
        session.commit()
        return path

    @classmethod
    def load_active(cls, session: Session) -> "SetMarginModel | None":
        artifact = (
            session.query(ModelArtifact)
            .filter_by(model_name=MODEL_NAME, is_active=True)
            .order_by(ModelArtifact.trained_at.desc())
            .first()
        )
        if artifact is None:
            return None
        payload = joblib.load(artifact.artifact_path)
        return cls(pipeline=payload["pipeline"], version=artifact.version, feature_names=payload["feature_names"])


def build_and_train(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    hyperparams: dict | None = None,
) -> tuple["SetMarginModel", dict[str, float]]:
    hp = hyperparams or {}
    xgb = XGBRegressor(
        n_estimators=hp.get("n_estimators", 300),
        max_depth=hp.get("max_depth", 4),
        learning_rate=hp.get("learning_rate", 0.05),
        subsample=hp.get("subsample", 0.8),
        colsample_bytree=hp.get("colsample_bytree", 0.8),
        random_state=42,
        n_jobs=-1,
    )

    feature_names = list(X_train.columns)
    pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("regressor", xgb),
        ]
    )

    log.info("training set margin model", train_rows=len(X_train))
    pipeline.fit(X_train, y_train)

    preds = pipeline.predict(X_val)
    metrics = {
        "mae": float(mean_absolute_error(y_val, preds)),
        "rmse": float(np.sqrt(mean_squared_error(y_val, preds))),
    }
    log.info("set margin validation metrics", **metrics)

    version = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    return SetMarginModel(pipeline=pipeline, version=version, feature_names=feature_names), metrics
