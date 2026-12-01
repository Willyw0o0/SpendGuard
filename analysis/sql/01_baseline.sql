-- Measure: time from entering the review queue to a decision, today.
-- One row for all queued items and one for real fraud only.
-- Hours are wall clock hours, nights and weekends included, because fraud
-- keeps running while the queue waits.
with queued as (
    select
        is_fraud,
        amount,
        review_status,
        extract(epoch from (reviewed_at - queued_at)) / 3600.0 as hours
    from marts.fct_transactions
    where queued_at is not null
),

groups as (
    select 'all queued items' as population, * from queued
    union all
    select 'fraud only', * from queued where is_fraud
)

select
    population,
    count(*) as items,
    count(hours) as decided,
    count(*) - count(hours) as still_pending,
    round(avg(hours)::numeric, 1) as mean_hours,
    round((percentile_cont(0.5) within group (order by hours))::numeric, 1) as median_hours,
    round((percentile_cont(0.9) within group (order by hours))::numeric, 1) as p90_hours,
    round(max(hours)::numeric, 1) as max_hours,
    round(avg(case when hours <= 24 then 1.0 else 0.0 end) filter (where hours is not null), 3)
        as share_within_24h
from groups
group by population
order by population
