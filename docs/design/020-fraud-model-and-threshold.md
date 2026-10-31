# 020: Choosing the fraud model and its alert threshold

**Status:** Accepted, 2026-12-01

## Problem

About 2% of purchases are fraud. Analysts review every alert by hand. The model must catch more fraud than the current rules without sending more work to the queue. We also need a way to pick the model and threshold that a reviewer can check.

## Options

Models: logistic regression, random forest, gradient boosting (all in scikit-learn). Deep learning is out of scope for tabular data this size.

Class imbalance: class weights, oversampling (SMOTE), or doing nothing and moving the threshold.

Threshold: 0.5 by default, the best F1, a fixed recall target, or the most value within review capacity.

## Decision

- **Split by time, never shuffle.** Train Sept 15 to Oct 14, validate Oct 15 to 22, test Oct 23 to 31. The first 14 days only build feature history. A random split would let the model learn from the future.
- **Imbalance: class weights** for all three models. One unweighted gradient boosting model is kept as a check, and the report shows both. SMOTE invents synthetic fraud rows, which is hard to explain and rarely beats weights on trees.
- **Pick the model by PR AUC on validation.** Accuracy is useless at 2% fraud.
- **Threshold: highest net value within capacity.** Net value = fraud dollars caught minus $6.75 per review (9 minutes at $45 an hour). Capacity = the alerts per day the rules produce today, so the team never gets more work than now.
- **Report once on the test days** against the rules and an isolation forest given the same number of alerts.
- **Explanations:** for each alert, set each feature to its training median and see how much the score drops. The top 3 drops are the reasons. It works for any model and is easy to explain.

Numbers are in `ml/reports/evaluation.md` and `ml/MODEL_CARD.md`.

## Tradeoffs

- The review cost is an estimate. The threshold table in the report shows how alerts, precision, and recall move if the cost changes.
- Validation is 8 days, so the threshold has some noise. More history would help.
- Perturbation reasons ignore feature interactions. SHAP would handle them but adds a dependency and is harder to explain.
- The generator's fraud patterns are cleaner than real fraud. Real numbers will be lower.
