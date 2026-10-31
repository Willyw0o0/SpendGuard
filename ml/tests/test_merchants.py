"""Tests for merchant categorization, with a fake embedder (no model download)."""

import hashlib

import numpy as np
import pandas as pd
import pytest
from spendguard_ml.merchants import CATEGORY_PHRASES, clean_description, evaluate, render


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("SQ *GREEN BASKET #4821 AUSTIN TX", "GREEN BASKET"),
        ("TST* TACO HOUSE #77 BOSTON MA", "TACO HOUSE"),
        ("PAYPAL *SHOPNOW #1 JP", "SHOPNOW"),
        ("DEBIT FUEL STOP #9871 BROOKLYN NY", "FUEL STOP"),
        ("WELL PHARMACY", "WELL PHARMACY"),
    ],
)
def test_clean_description(raw, clean):
    assert clean_description(raw) == clean


def word_embed(texts):
    """Fake embedder: a bag of hashed words, unit length. Shared words = similar."""
    out = np.zeros((len(texts), 64))
    for i, t in enumerate(texts):
        for w in t.lower().replace(",", " ").split():
            out[i, int(hashlib.sha256(w.encode()).hexdigest(), 16) % 64] += 1
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


@pytest.fixture
def merchants():
    rows = []
    brands = {
        "gas": ["FUEL STOP", "QUICK GAS", "GAS AND GO"],
        "health": ["WELL PHARMACY", "VITAL PHARMACY", "CARE CLINIC"],
        "gambling": ["ACE CASINO", "LUCKY CASINO", "BETTING HALL"],
    }
    n = 0
    for cat, names in brands.items():
        for name in names:
            for store in range(3):
                n += 1
                rows.append({"merchant_id": f"m{n}", "merchant_name": name.title(),
                             "merchant_description": f"SQ *{name} #{100 + store} AUSTIN TX",
                             "merchant_category": cat})  # fmt: skip
    return pd.DataFrame(rows)


def test_evaluate_runs_all_three_methods(merchants):
    metrics, preds = evaluate(merchants, word_embed)
    for key in ("cluster_purity", "zero_shot_accuracy", "knn_accuracy", "cluster_ari"):
        assert 0 <= metrics[key] <= 1 or key == "cluster_ari"
    assert len(preds) == len(merchants)
    assert set(preds["zero_shot"]) <= set(CATEGORY_PHRASES)
    assert metrics["zero_shot_accuracy"] > 0.5  # "gas", "pharmacy", "casino" match the phrases


def test_cleaning_helps(merchants):
    raw, _ = evaluate(merchants, word_embed, clean=False)
    clean, _ = evaluate(merchants, word_embed, clean=True)
    assert clean["zero_shot_accuracy"] >= raw["zero_shot_accuracy"]


def test_report_renders(merchants):
    metrics, preds = evaluate(merchants, word_embed)
    raw, _ = evaluate(merchants, word_embed, clean=False)
    text = render(metrics, raw, preds, "fake-model")
    assert "Zero-shot" in text and "fake-model" in text
