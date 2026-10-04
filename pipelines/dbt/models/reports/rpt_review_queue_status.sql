-- Rewrite of legacy q06.
select
    review_status,
    count(*) as txn_count,
    sum(amount) as total_amount
from {{ ref('fct_transactions') }}
group by review_status
