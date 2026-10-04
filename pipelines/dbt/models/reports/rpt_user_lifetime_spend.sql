-- Rewrite of legacy q04.
select
    user_id,
    count(*) as txn_count,
    sum(signed_amount) as net_spend
from {{ ref('fct_transactions') }}
group by user_id
