-- Unmasked cardholder contact details, for the few roles that need them
-- (for example fraud operations calling a customer). Lives in the pii schema,
-- which only wh_pii_reader can read. See docs/governance.md.
select
    user_id,
    full_name,
    email,
    home_country,
    updated_at
from {{ ref('stg_users') }}
