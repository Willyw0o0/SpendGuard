-- Analyze: does the model score separate fraud inside the queue?
-- Only live purchases (streamed through the scorer) have a stored score. The
-- study scores the history with the same saved model in Python (study.py).
select
    case
        when fraud_score < 0.05 then '1. below 0.05'
        when fraud_score < 0.20 then '2. 0.05-0.20'
        when fraud_score < 0.4368 then '3. 0.20-alert line'
        else '4. at or above alert line'
    end as score_band,
    count(*) as queued_items,
    sum(case when is_fraud then 1 else 0 end) as fraud,
    round(avg(case when is_fraud then 1.0 else 0.0 end), 3) as fraud_rate
from marts.fct_transactions
where queued_at is not null and fraud_score is not null
group by 1
order by 1
