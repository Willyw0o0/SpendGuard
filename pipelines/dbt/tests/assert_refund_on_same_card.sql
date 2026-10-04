-- Business rule: money goes back to the card that paid.
select r.transaction_id
from {{ ref('stg_transactions') }} as r
inner join {{ ref('stg_transactions') }} as p
    on r.original_transaction_id = p.transaction_id
where r.txn_type = 'refund' and r.card_id <> p.card_id
