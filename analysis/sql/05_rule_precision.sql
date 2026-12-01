-- Analyze: what fills the queue? For each rule, how many items it sends and
-- how many of them are real fraud. An item can trip more than one rule, so
-- the rows add up to more than the queue.
with reasons as (
    select
        unnest(string_to_array(review_reasons, ',')) as rule,
        is_fraud,
        amount
    from marts.fct_transactions
    where queued_at is not null
)

select
    trim(rule) as rule,
    count(*) as items,
    sum(case when is_fraud then 1 else 0 end) as fraud,
    round(avg(case when is_fraud then 1.0 else 0.0 end), 3) as precision,
    round(sum(case when is_fraud then amount else 0 end), 2) as fraud_amount
from reasons
group by trim(rule)
order by items desc
