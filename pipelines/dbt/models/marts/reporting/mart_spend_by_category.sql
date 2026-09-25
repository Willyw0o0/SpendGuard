{#
  Daily spend per merchant category.

  Incremental at day grain: find the days that have new or changed facts
  since this mart was last built, then rebuild those whole days. A late
  refund on an old day therefore updates that old day correctly.
#}
{{
    config(
        materialized='incremental',
        unique_key=['date_day', 'category'],
        incremental_strategy='delete+insert'
    )
}}

with facts as (
    select * from {{ ref('fct_transactions') }}
),

{% if is_incremental() %}
changed_days as (
    select distinct date_day
    from facts
    where fct_built_at > (select max(built_at) from {{ this }})
),
{% endif %}

daily as (
    select
        f.date_day,
        f.category,
        count(*) as txn_count,
        sum(case when f.txn_type = 'purchase' then 1 else 0 end) as purchase_count,
        sum(case when f.txn_type = 'refund' then 1 else 0 end) as refund_count,
        sum(case when f.txn_type = 'purchase' then f.amount else 0 end) as gross_spend,
        sum(case when f.txn_type = 'refund' then f.amount else 0 end) as refund_amount,
        sum(f.signed_amount) as net_spend,
        count(distinct f.card_id) as active_cards,
        sum(case when f.is_fraud then 1 else 0 end) as fraud_count,
        sum(case when f.is_fraud then f.amount else 0 end) as fraud_amount
    from facts as f
    {% if is_incremental() %}
    where f.date_day in (select date_day from changed_days)
    {% endif %}
    group by f.date_day, f.category
)

select
    date_day,
    category,
    txn_count,
    purchase_count,
    refund_count,
    gross_spend,
    refund_amount,
    net_spend,
    round(gross_spend / nullif(purchase_count, 0), 2) as avg_ticket,
    active_cards,
    fraud_count,
    fraud_amount,
    {{ dbt.current_timestamp() }} as built_at
from daily
