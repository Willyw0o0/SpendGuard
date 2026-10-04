-- Business rule: every refund points at an existing purchase.
-- Returns the refunds that break the rule.
select r.transaction_id, r.original_transaction_id
from {{ ref('stg_transactions') }} as r
left join {{ ref('stg_transactions') }} as p
    on r.original_transaction_id = p.transaction_id
where r.txn_type = 'refund'
  and (p.transaction_id is null or p.txn_type <> 'purchase')
