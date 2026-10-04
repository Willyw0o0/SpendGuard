-- One row per card. The loader already replaced the card number with a salted
-- hash and the last 4 digits, so no full card number exists in the warehouse.
select
    card_id,
    user_id,
    card_number_hash,
    card_last4,
    card_type,
    status as card_status,
    issued_at,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'cards') }}
