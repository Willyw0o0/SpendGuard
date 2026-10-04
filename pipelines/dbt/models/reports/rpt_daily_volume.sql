-- Rewrite of legacy q01. Days are UTC dates, like every other warehouse model.
select
    date_day,
    count(*) as txn_count,
    sum(amount) as total_amount
from {{ ref('fct_transactions') }}
group by date_day
