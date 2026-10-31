"""Top reasons behind one fraud score.

Method (works for any model): for each feature, replace the purchase's value
with the typical value from training (the median) and score again. The
features whose typical value lowers the score the most are the reasons.
"Speed from previous purchase: 4,800 km/h (typical 0)" tells an analyst
why a purchase was flagged, without knowing how the model works inside.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .features import FEATURES


def top_reasons(model, row: pd.DataFrame, medians: dict[str, float], k: int = 3) -> list[dict]:
    """Return up to k reasons that push this one row's score up."""
    names = list(row.columns)
    # Row 0 is the purchase as it is. Row i+1 has feature i set to its median.
    trials = pd.concat([row] * (len(names) + 1), ignore_index=True)
    for i, name in enumerate(names, start=1):
        trials.loc[i, name] = medians[name]
    scores = model.predict_proba(trials)[:, 1]
    base = scores[0]
    drops = base - scores[1:]
    reasons = []
    for i in np.argsort(-drops)[:k]:
        if drops[i] <= 0.01:  # makes no real difference to the score
            break
        name = names[i]
        reasons.append(
            {
                "feature": name,
                "description": FEATURES[name],
                "value": round(float(row.iloc[0][name]), 2),
                "typical": round(float(medians[name]), 2),
                "impact": round(float(drops[i]), 4),
            }
        )
    return reasons
