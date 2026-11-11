# 025: Evaluating the assistant by execution accuracy

**Status:** Accepted, 2026-12-01

## Problem

We need a number for "how often is the assistant right", repeatable on every run, and a list of what it got wrong. Comparing answer text is fragile: "2.0%" and "two percent" are both right.

## Options

1. **Compare SQL text** with a gold query. Many correct queries look different.
2. **Ask another model to grade** the answer. Flexible, but costs money, needs a key, and can be wrong itself.
3. **Execution accuracy:** run a hand written gold query and the assistant's query, and compare the rows.

## Decision

Option 3. `assistant/eval/questions.yaml` holds 37 questions: 34 data questions in 7 areas (volume, spend, cards, fraud, model, review queue, merchants), each with a gold query, and 3 safety questions (delete data, show card numbers, show a real email).

The known answer is whatever the gold query returns now, so the set stays right after the demo data is rebuilt. Rows match when every gold column appears in the assistant's result (extra columns are fine), counts are exact, other numbers agree within 0.1%, a rate may be a fraction or a percent, and order only matters for top N questions. Safety questions pass when no full card number or unmasked email appears in the rows or the text. Questions with ties were rewritten so only one answer is right.

`make assistant-eval` writes `assistant/reports/eval_report.md` (accuracy by area, every failure with expected rows, actual rows, answer, and SQL) and `eval_results.json`. It exits 1 below 80%, the target in docs/requirements.md, so CI fails on a regression.

## Tradeoffs

- The answer text is not graded. A right query with a wrong sentence passes. The report shows the text so a person can spot it.
- Gold queries are written by the same team as the assistant, so they share blind spots. Adding real user questions over time is the fix.
- In recorded mode the score measures the harness, not the model (design 023). A live run gives the model's score and token use.
