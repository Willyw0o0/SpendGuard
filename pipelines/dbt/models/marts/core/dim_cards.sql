-- One row per card. Only the last 4 digits reach the marts.
select
    card_id,
    user_id,
    card_last4,
    card_type,
    card_status,
    issued_at,
    updated_at
from {{ ref('stg_cards') }}
