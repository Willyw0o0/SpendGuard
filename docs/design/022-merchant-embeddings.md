# 022: Categorizing merchant descriptions with sentence embeddings

**Status:** Accepted, 2026-12-01

## Problem

Card statements show messy text like `SQ *GREEN BASKET #4821 AUSTIN TX`. Finance wants each merchant in a spend category. New merchants appear all the time, so a hand made lookup table falls behind.

## Options

1. **Keyword rules** ("PHARMACY" means health). Clear, but breaks on every new name.
2. **TF-IDF plus a classifier.** Needs labeled data and only matches exact words.
3. **Sentence embeddings** (sentence-transformers `all-MiniLM-L6-v2`, 384 numbers per text) with clustering, zero-shot matching, and nearest neighbors.
4. **An LLM call per merchant.** Strong, but needs an API key and costs money per call.

## Decision

Option 3. `ml/spendguard_ml/merchants.py` first strips processor prefixes and store numbers, then embeds the text and runs three methods: k-means (no labels), zero-shot against one short phrase per category (no labels), and 5 nearest labeled merchants with whole brands held out. Each merchant in the warehouse has a known category, so the report (`ml/reports/merchant_categories.md`) gives accuracy for each method on raw and cleaned text.

## Tradeoffs

- The model downloads about 90 MB on first use and needs PyTorch, so `make merchants` is not part of CI. Its code is tested with a fake embedder.
- Names that do not say what they sell (`SHOPNOW`) stay hard for every method. Low similarity cases should go to a person.
- Zero-shot quality depends on the category phrases. They are plain words in one dict, easy to review.
- An LLM would likely score higher on odd names. That is a Phase 7 option once the assistant exists.
