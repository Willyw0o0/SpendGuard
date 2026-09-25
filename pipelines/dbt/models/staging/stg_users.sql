-- One row per cardholder. Light cleanup only: trim and standardize case.
select
    user_id,
    trim(full_name) as full_name,
    lower(email) as email,
    upper(home_country) as home_country,
    signup_date,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'users') }}
