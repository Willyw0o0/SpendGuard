-- One row per card. The full number stays in staging only. Marts get the last 4.
select
    card_id,
    user_id,
    card_number,
    right(card_number, 4) as card_last4,
    card_type,
    status as card_status,
    issued_at,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'cards') }}
