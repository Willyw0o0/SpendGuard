-- One row per merchant.
select
    merchant_id,
    name as merchant_name,
    description as merchant_description,
    category as merchant_category,
    mcc,
    upper(country) as merchant_country,
    category in {{ high_risk_list() }} as is_high_risk_category,
    created_at,
    updated_at,
    _loaded_at
from {{ source('raw', 'merchants') }}
