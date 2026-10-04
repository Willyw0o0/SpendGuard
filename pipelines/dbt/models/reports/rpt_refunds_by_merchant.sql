-- Rewrite of legacy q08.
select
    merchant_id,
    count(*) as refund_count,
    sum(amount) as refund_amount
from {{ ref('fct_transactions') }}
where txn_type = 'refund'
group by merchant_id
