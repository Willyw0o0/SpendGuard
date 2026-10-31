"""Load the trained fraud model and score one purchase.

The model file comes from `make train` (ml/models/fraud_model.joblib). It holds
the fitted model, the feature list, the alert threshold, and the training
medians used to explain a score. Features come from spendguard_ml.features,
the same code the model was trained with.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import joblib
import pandas as pd
from spendguard_ml.explain import top_reasons
from spendguard_ml.features import compute_features

DEFAULT_MODEL_PATH = Path(os.environ.get("MODEL_PATH", "/app/models/fraud_model.joblib"))


@dataclass
class FraudModel:
    model: object
    features: list[str]
    threshold: float
    medians: dict[str, float]
    version: str

    @classmethod
    def load(cls, path: Path = DEFAULT_MODEL_PATH) -> FraudModel:
        a = joblib.load(path)
        model = a["model"]
        if hasattr(model, "n_jobs"):
            model.n_jobs = 1  # one purchase at a time: extra threads only add overhead
        return cls(model, a["features"], a["threshold"], a["medians"], a["version"])

    def score(self, purchase: dict, history: pd.DataFrame) -> dict:
        """Score one purchase given the same user's purchases from the last 90 days.

        Returns score (0 to 1, 4 decimals), is_alert, threshold, model_version, reasons.
        """
        new = pd.DataFrame([purchase])
        frame = pd.concat([history, new], ignore_index=True) if len(history) else new
        feats = compute_features(frame)
        row = feats.loc[[str(purchase["transaction_id"])], self.features]
        score = round(float(self.model.predict_proba(row)[0, 1]), 4)
        return {
            "transaction_id": str(purchase["transaction_id"]),
            "score": score,
            "is_alert": score >= self.threshold,
            "threshold": self.threshold,
            "model_version": self.version,
            "reasons": top_reasons(self.model, row, self.medians) if score >= 0.1 else [],
        }
