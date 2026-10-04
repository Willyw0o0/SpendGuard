-- Rewrite of legacy q03. Ranks individual merchants (by merchant_id), not names,
-- so each store of a chain is its own row.
with per_merchant as (
    select
        f.merchant_id,
        m.merchant_name,
        count(*) as txn_count,
        sum(f.amount) as total_amount
    from {{ ref('fct_transactions') }} as f
    inner join {{ ref('dim_merchants') }} as m on f.merchant_id = m.merchant_id
    where f.txn_type = 'purchase'
    group by f.merchant_id, m.merchant_name
),

ranked as (
    select *, row_number() over (order by total_amount desc, merchant_id) as spend_rank
    from per_merchant
)

select merchant_id, merchant_name, txn_count, total_amount, spend_rank
from ranked
where spend_rank <= 20
