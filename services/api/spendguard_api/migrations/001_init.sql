-- 001_init.sql: operational schema for the SpendGuard app database.
--
-- Conventions
-- * Every table has created_at and updated_at. A trigger keeps updated_at
--   current on every UPDATE. Phase 2 uses updated_at as the change data
--   capture watermark, so it must never be stale.
-- * Money is numeric(12,2). Floats cannot store cents exactly.
-- * Timestamps are timestamptz (stored in UTC).

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Login accounts for the API (people and services), separate from cardholders.
CREATE TABLE api_accounts (
    username      text PRIMARY KEY,
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('analyst', 'admin')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
    user_id      text PRIMARY KEY,
    full_name    text NOT NULL,
    email        text NOT NULL UNIQUE,
    home_country char(2) NOT NULL,
    signup_date  date NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE cards (
    card_id     text PRIMARY KEY,
    user_id     text NOT NULL REFERENCES users (user_id),
    -- Synthetic numbers only (test BIN 400000). The API never returns this
    -- column, and Phase 3 masks it in the warehouse.
    card_number char(16) NOT NULL UNIQUE,
    card_type   text NOT NULL CHECK (card_type IN ('credit', 'debit')),
    status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'blocked')),
    issued_at   date NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE merchants (
    merchant_id text PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL,
    category    text NOT NULL,
    mcc         char(4) NOT NULL,
    country     char(2) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE transactions (
    transaction_id          uuid PRIMARY KEY,
    card_id                 text NOT NULL REFERENCES cards (card_id),
    user_id                 text NOT NULL REFERENCES users (user_id),
    merchant_id             text NOT NULL REFERENCES merchants (merchant_id),
    amount                  numeric(12, 2) NOT NULL CHECK (amount > 0),
    currency                char(3) NOT NULL DEFAULT 'USD',
    category                text NOT NULL,
    country                 char(2) NOT NULL,
    device                  text NOT NULL,
    txn_type                text NOT NULL DEFAULT 'purchase' CHECK (txn_type IN ('purchase', 'refund')),
    -- No foreign key on purpose: in a stream a refund can arrive before its
    -- purchase. The warehouse tests (Phase 3) check that every refund links up.
    original_transaction_id uuid,
    occurred_at             timestamptz NOT NULL,
    -- Fraud review workflow. Rules set 'pending'. Analysts approve or flag.
    review_status           text NOT NULL DEFAULT 'none'
                            CHECK (review_status IN ('none', 'pending', 'approved', 'flagged')),
    review_reasons          text[] NOT NULL DEFAULT '{}',
    queued_at               timestamptz,
    reviewed_at             timestamptz,
    reviewed_by             text,
    review_note             text,
    fraud_score             numeric(5, 4),  -- filled by the scorer in Phase 6
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT refund_has_original CHECK (
        (txn_type = 'refund') = (original_transaction_id IS NOT NULL)
    )
);

-- Ground truth labels. Real issuers learn these later from chargebacks.
-- Kept in their own table so the API and model never see them by accident.
CREATE TABLE fraud_labels (
    transaction_id uuid PRIMARY KEY REFERENCES transactions (transaction_id),
    is_fraud       boolean NOT NULL,
    fraud_pattern  text,
    labeled_at     timestamptz NOT NULL DEFAULT now(),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Indexes for the API filters and for incremental loads (updated_at watermarks).
CREATE INDEX transactions_card_time_idx ON transactions (card_id, occurred_at);
CREATE INDEX transactions_user_time_idx ON transactions (user_id, occurred_at);
CREATE INDEX transactions_occurred_idx ON transactions (occurred_at);
CREATE INDEX transactions_updated_idx ON transactions (updated_at);
-- Partial index: the review queue only ever reads pending rows.
CREATE INDEX transactions_pending_idx ON transactions (queued_at) WHERE review_status = 'pending';
CREATE INDEX users_updated_idx ON users (updated_at);
CREATE INDEX cards_updated_idx ON cards (updated_at);
CREATE INDEX merchants_updated_idx ON merchants (updated_at);
CREATE INDEX fraud_labels_updated_idx ON fraud_labels (updated_at);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['api_accounts', 'users', 'cards', 'merchants', 'transactions', 'fraud_labels']
    LOOP
        EXECUTE format(
            'CREATE TRIGGER %I_set_updated_at BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at()',
            t, t
        );
    END LOOP;
END $$;
