-- One row per merchant.
select
    merchant_id,
    merchant_name,
    merchant_description,
    merchant_category,
    mcc,
    merchant_country,
    is_high_risk_category,
    updated_at
from {{ ref('stg_merchants') }}
