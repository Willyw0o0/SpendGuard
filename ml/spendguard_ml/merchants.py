"""Categorize messy merchant descriptions with sentence embeddings. Run: make merchants

Card statements show text like "SQ *GREEN BASKET #4821 AUSTIN TX". Finance
wants each one in a spend category. Each merchant in the warehouse has a known
category, so we can measure how well text alone recovers it.

An embedding model (sentence-transformers, all-MiniLM-L6-v2) turns each
description into 384 numbers. Similar meanings get similar numbers. Then:

1. Clustering: k-means groups the embeddings with no labels. We check how
   well the groups line up with real categories (purity, adjusted Rand index).
2. Zero-shot: embed a short phrase per category ("gas station fuel") and give
   each merchant the nearest phrase. No training data at all.
3. Nearest neighbors: label a merchant by its 5 most similar labeled
   merchants. Cross-validation holds out whole brands, so a store is never
   matched to another store of its own chain (that would be too easy).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import accuracy_score, adjusted_rand_score, normalized_mutual_info_score
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.neighbors import KNeighborsClassifier

ML_DIR = Path(__file__).resolve().parents[1]
REPORT_PATH = ML_DIR / "reports" / "merchant_categories.md"
PREDICTIONS_PATH = ML_DIR / "reports" / "merchant_predictions.csv"
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEED = 42

# One short phrase per category for zero-shot matching. Plain words a person would use.
CATEGORY_PHRASES = {
    "grocery": "grocery store, supermarket, food market",
    "restaurants": "restaurant, cafe, diner, food and drink",
    "gas": "gas station, fuel",
    "online_retail": "online shopping, internet retailer, marketplace",
    "travel": "airline, hotel, train, ride, travel booking",
    "electronics": "electronics, computers and gadgets store",
    "entertainment": "movies, cinema, streaming, games, concerts",
    "utilities": "utility bill: electricity, water, internet, phone",
    "health": "pharmacy, drugstore, health clinic",
    "gift_cards": "gift card shop",
    "crypto": "cryptocurrency exchange, bitcoin",
    "wire_transfer": "money transfer, remittance, wire service",
    "gambling": "casino, betting, gambling",
}

Embedder = Callable[[list[str]], np.ndarray]

# Card statement noise: payment processor prefixes, then "#<store number> <location>".
PROCESSOR_PREFIX = re.compile(r"^(SQ \*|TST\* ?|PAYPAL \*|POS |DEBIT )", re.IGNORECASE)
STORE_AND_LOCATION = re.compile(r"\s*#\d+.*$")


def clean_description(text: str) -> str:
    """'SQ *GREEN BASKET #4821 AUSTIN TX' -> 'GREEN BASKET'. Keeps the words that carry meaning."""
    return STORE_AND_LOCATION.sub("", PROCESSOR_PREFIX.sub("", text.strip())).strip()


def sentence_transformer(model_name: str | None = None) -> Embedder:
    """Load the embedding model. EMBEDDING_MODEL may point at a local copy."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(
        model_name or os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL), device="cpu"
    )

    def embed(texts: list[str]) -> np.ndarray:
        # Unit length vectors, so a dot product is the cosine similarity.
        return model.encode(
            texts, normalize_embeddings=True, batch_size=64, show_progress_bar=False
        )

    return embed


def evaluate(
    merchants: pd.DataFrame, embed: Embedder, clean: bool = True
) -> tuple[dict, pd.DataFrame]:
    """Run all three methods. Return (metrics, one prediction row per merchant)."""
    texts = merchants["merchant_description"].tolist()
    if clean:
        texts = [clean_description(t) for t in texts]
    truth = merchants["merchant_category"].to_numpy()
    categories = sorted(set(truth))
    X = embed(texts)

    # 1. Clustering, one cluster per category. Each cluster is then named after
    #    its most common real category, which gives an accuracy ("purity").
    clusters = KMeans(n_clusters=len(categories), n_init=10, random_state=SEED).fit_predict(X)
    cluster_label = pd.Series(truth).groupby(clusters).agg(lambda s: s.value_counts().index[0])
    cluster_pred = cluster_label.reindex(clusters).to_numpy()

    # 2. Zero-shot: nearest category phrase.
    phrases = embed([CATEGORY_PHRASES[c] for c in categories])
    zero_shot = np.array(categories)[np.argmax(X @ phrases.T, axis=1)]

    # 3. Nearest neighbors, holding out whole brands in each fold.
    knn = KNeighborsClassifier(n_neighbors=5, metric="cosine")
    groups = merchants["merchant_name"].to_numpy()
    knn_pred = cross_val_predict(knn, X, truth, groups=groups, cv=GroupKFold(n_splits=5))

    preds = merchants[["merchant_id", "merchant_description", "merchant_category"]].assign(
        text=texts,
        cluster=clusters,
        cluster_category=cluster_pred,
        zero_shot=zero_shot,
        knn=knn_pred,
    )
    per_category = (
        preds.assign(
            zero_shot_ok=preds["zero_shot"] == preds["merchant_category"],
            knn_ok=preds["knn"] == preds["merchant_category"],
        )
        .groupby("merchant_category")[["zero_shot_ok", "knn_ok"]]
        .mean()
    )
    metrics = {
        "merchants": len(merchants),
        "brands": int(merchants["merchant_name"].nunique()),
        "categories": len(categories),
        "embedding_dim": int(X.shape[1]),
        "cluster_purity": float(accuracy_score(truth, cluster_pred)),
        "cluster_ari": float(adjusted_rand_score(truth, clusters)),
        "cluster_nmi": float(normalized_mutual_info_score(truth, clusters)),
        "zero_shot_accuracy": float(accuracy_score(truth, zero_shot)),
        "knn_accuracy": float(accuracy_score(truth, knn_pred)),
        "per_category": {
            c: {"zero_shot": float(r["zero_shot_ok"]), "knn": float(r["knn_ok"])}
            for c, r in per_category.iterrows()
        },
    }
    return metrics, preds


def render(m: dict, raw: dict, preds: pd.DataFrame, model_name: str) -> str:
    """m: results on cleaned text. raw: the same methods on the original text."""
    pct = lambda x: f"{100 * x:.1f}%"  # noqa: E731
    lines = [
        "# Merchant categories from descriptions",
        "",
        f"Generated by `make merchants`. Model: `{model_name}` ({m['embedding_dim']} dimensions). "
        f"{m['merchants']} merchants ({m['brands']} brands) from `marts.dim_merchants`, {m['categories']} categories. "
        f"Chance level is about {pct(1 / m['categories'])}.",
        "",
        "Cleaning removes payment processor prefixes (`SQ *`, `TST*`, `PAYPAL *`, `POS`, `DEBIT`) and the "
        "store number and location: `SQ *GREEN BASKET #4821 AUSTIN TX` becomes `GREEN BASKET`.",
        "",
        "| Method | Uses labels? | Raw text | Cleaned text |",
        "| --- | --- | --- | --- |",
        f"| k-means clusters, each named after its most common category (purity) | only to name clusters | {pct(raw['cluster_purity'])} | {pct(m['cluster_purity'])} |",
        f"| Zero-shot: nearest category phrase | no | {pct(raw['zero_shot_accuracy'])} | {pct(m['zero_shot_accuracy'])} |",
        f"| 5 nearest labeled merchants, whole brands held out | yes | {pct(raw['knn_accuracy'])} | {pct(m['knn_accuracy'])} |",
        "",
        f"Cluster agreement with true categories on cleaned text: adjusted Rand index {m['cluster_ari']:.3f} "
        f"(raw: {raw['cluster_ari']:.3f}), normalized mutual information {m['cluster_nmi']:.3f} "
        f"(raw: {raw['cluster_nmi']:.3f}). 1.0 means identical groups, 0 means random.",
        "",
        "Results below use cleaned text.",
        "",
        "## Accuracy by category",
        "",
        "| Category | Zero-shot | Nearest neighbors |",
        "| --- | --- | --- |",
    ]
    for c, r in m["per_category"].items():
        lines.append(f"| {c} | {pct(r['zero_shot'])} | {pct(r['knn'])} |")
    lines += [
        "",
        "## Clusters",
        "",
        "| Cluster | Size | Named | Purity | Example names |",
        "| --- | --- | --- | --- | --- |",
    ]
    for cid, g in preds.groupby("cluster"):
        named = g["cluster_category"].iloc[0]
        purity = (g["merchant_category"] == named).mean()
        examples = "; ".join(g["text"].drop_duplicates().head(3))
        lines.append(f"| {cid} | {len(g)} | {named} | {pct(purity)} | {examples} |")
    wrong = preds[preds["zero_shot"] != preds["merchant_category"]]
    wrong = wrong.drop_duplicates("text")
    lines += [
        "",
        "## Zero-shot mistakes (one per brand)",
        "",
        "| Cleaned text | True | Predicted |",
        "| --- | --- | --- |",
    ]
    for _, r in wrong.iterrows():
        lines.append(f"| {r['text']} | {r['merchant_category']} | {r['zero_shot']} |")
    lines += [
        "",
        "## Reading the results",
        "",
        "- On raw text, the model groups merchants by noise: all `DEBIT ...` or `PAYPAL *...` lines land "
        "together. Cleaning first is the biggest single improvement.",
        '- Brand words carry the meaning ("PHARMACY", "AIRLINES", "CASINO").',
        '- Names that do not say what they sell ("SHOPNOW", "BOXDROP") are the hardest. Zero-shot cannot '
        "guess them, and nearest neighbors only help when a brand with similar words is labeled. With only "
        "3 to 6 brands per category and whole brands held out, nearest neighbors has little to go on.",
        "- Use in production: suggest a category for new merchants, and send low similarity cases to a person.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    from .data import load_merchants

    model_name = os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL)
    merchants = load_merchants()
    embed = sentence_transformer(model_name)
    raw, _ = evaluate(merchants, embed, clean=False)
    metrics, preds = evaluate(merchants, embed, clean=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Report the public model name, not a local path someone used for a copy of it.
    shown = DEFAULT_MODEL if Path(model_name).exists() else model_name
    REPORT_PATH.write_text(render(metrics, raw, preds, shown))
    preds.to_csv(PREDICTIONS_PATH, index=False)
    print(
        f"cleaned text: zero-shot {metrics['zero_shot_accuracy']:.3f}, knn {metrics['knn_accuracy']:.3f}, "
        f"cluster purity {metrics['cluster_purity']:.3f}; wrote {REPORT_PATH}"
    )
