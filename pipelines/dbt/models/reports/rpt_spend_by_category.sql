-- Rewrite of legacy q02. Net spend subtracts refunds (signed_amount).
select
    category,
    count(*) as txn_count,
    sum(signed_amount) as net_spend
from {{ ref('fct_transactions') }}
group by category
