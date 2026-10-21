{#
  Program health: how long reviews take, by the day items entered the queue.
  Only finished reviews count. Hours run from queued_at to reviewed_at.
  percentile_cont ... within group works on Postgres and Snowflake.
#}
with reviewed as (
    select
        cast(queued_at as date) as queued_date,
        review_status,
        is_fraud,
        review_minutes / 60.0 as hours
    from {{ ref('fct_transactions') }}
    where reviewed_at is not null and queued_at is not null
)

select
    queued_date,
    count(*) as reviewed_count,
    sum(case when review_status = 'flagged' then 1 else 0 end) as flagged_count,
    sum(case when review_status = 'flagged' and is_fraud then 1 else 0 end) as flagged_true_fraud,
    round(cast(avg(hours) as numeric), 2) as avg_hours,
    round(cast(percentile_cont(0.5) within group (order by hours) as numeric), 2) as median_hours,
    round(cast(percentile_cont(0.9) within group (order by hours) as numeric), 2) as p90_hours,
    round(cast(max(hours) as numeric), 2) as max_hours,
    round(
        cast(sum(case when hours <= 24 then 1 else 0 end) as numeric) / count(*), 4
    ) as within_24h_share
from reviewed
group by queued_date
