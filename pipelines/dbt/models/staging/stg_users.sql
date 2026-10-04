-- One row per cardholder. Staging keeps the raw name and email (restricted
-- schema) and adds masked versions. Only the masked versions flow to marts.
select
    user_id,
    trim(full_name) as full_name,
    lower(email) as email,
    {{ mask_name('trim(full_name)') }} as full_name_masked,
    {{ mask_email('lower(email)') }} as email_masked,
    upper(home_country) as home_country,
    signup_date,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'users') }}
