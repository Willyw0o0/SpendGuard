-- Integrity: a label without a transaction means a broken load.
select l.transaction_id
from {{ ref('stg_fraud_labels') }} as l
left join {{ ref('stg_transactions') }} as t on l.transaction_id = t.transaction_id
where t.transaction_id is null
