-- Rewrite of legacy q10. occurred_at is stored in UTC.
select
    cast(extract(hour from occurred_at) as integer) as hour_of_day,
    count(*) as txn_count,
    sum(amount) as total_amount
from {{ ref('fct_transactions') }}
group by 1
