-- Rewrite of legacy q09.
select
    card_id,
    count(*) as txn_count,
    sum(amount) as total_amount,
    max(occurred_at) as last_txn_at
from {{ ref('fct_transactions') }}
group by card_id
