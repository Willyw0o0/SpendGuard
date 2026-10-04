-- Rewrite of legacy q05. Casts to numeric before dividing, so the rate is a real fraction.
select
    category,
    count(*) as txn_count,
    sum(case when is_fraud then 1 else 0 end) as fraud_count,
    round(cast(sum(case when is_fraud then 1 else 0 end) as numeric) / count(*), 4) as fraud_rate
from {{ ref('fct_transactions') }}
group by category
