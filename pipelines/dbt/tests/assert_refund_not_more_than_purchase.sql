-- Business rule: the refunds for a purchase never add up to more than the purchase.
select p.transaction_id, p.amount as purchase_amount, sum(r.amount) as refunded
from {{ ref('stg_transactions') }} as r
inner join {{ ref('stg_transactions') }} as p
    on r.original_transaction_id = p.transaction_id
where r.txn_type = 'refund'
group by p.transaction_id, p.amount
having sum(r.amount) > p.amount
