-- Phase 6: the fraud model scores each live purchase.
-- fraud_score already exists (001). These columns record which model scored
-- the purchase, whether it crossed the alert threshold, and why.
ALTER TABLE transactions
    ADD COLUMN model_version text,
    ADD COLUMN model_alert   boolean,
    ADD COLUMN score_reasons text[],
    ADD COLUMN scored_at     timestamptz;
