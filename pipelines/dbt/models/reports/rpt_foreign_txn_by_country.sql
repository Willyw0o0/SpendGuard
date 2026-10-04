-- Rewrite of legacy q07. Uses the is_foreign flag computed once in the intermediate layer.
select
    txn_country,
    count(*) as txn_count,
    sum(amount) as total_amount
from {{ ref('fct_transactions') }}
where is_foreign
group by txn_country
