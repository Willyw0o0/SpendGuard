-- Lifetime and recent spend per cardholder, with a spend rank.
-- "Recent" is the last 30 days before the newest transaction in the data,
-- so the mart works for synthetic data dated in the future too.
with facts as (
    select * from {{ ref('fct_transactions') }}
),

as_of as (
    select max(date_day) as as_of_day from facts
),

per_user as (
    select
        f.user_id,
        count(*) as txn_count,
        sum(f.signed_amount) as net_spend,
        sum(case when f.date_day > {{ dbt.dateadd('day', -30, '(select as_of_day from as_of)') }}
                 then f.signed_amount else 0 end) as net_spend_30d,
        round(avg(case when f.txn_type = 'purchase' then f.amount end), 2) as avg_ticket,
        count(distinct f.merchant_id) as distinct_merchants,
        count(distinct f.txn_country) as distinct_countries,
        sum(case when f.is_foreign then 1 else 0 end) as foreign_txn_count,
        sum(case when f.is_fraud then 1 else 0 end) as fraud_txn_count,
        min(f.occurred_at) as first_txn_at,
        max(f.occurred_at) as last_txn_at
    from facts as f
    group by f.user_id
)

select
    u.user_id,
    u.home_country,
    u.card_count,
    p.txn_count,
    p.net_spend,
    p.net_spend_30d,
    p.avg_ticket,
    p.distinct_merchants,
    p.distinct_countries,
    p.foreign_txn_count,
    p.fraud_txn_count,
    p.first_txn_at,
    p.last_txn_at,
    rank() over (order by p.net_spend desc) as spend_rank
from per_user as p
inner join {{ ref('dim_users') }} as u on p.user_id = u.user_id
