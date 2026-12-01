-- Control: an individuals (I-MR) control chart of daily P90 hours to decision,
-- by the Eastern day items entered the queue. The center line and limits come
-- from the data itself:
--   center = mean of the daily values
--   limits = center +/- 2.66 x mean moving range (the standard I-MR constant)
-- A day above the upper limit means the process changed (a missed export, an
-- analyst out sick) and someone should look. After the new process goes live,
-- recompute the limits from its first 20 days so they describe the new process.
-- Days whose items are not all decided yet are left out (their P90 is unknown).
with items as (
    select
        cast(queued_at at time zone 'America/New_York' as date) as entry_day,
        extract(epoch from (reviewed_at - queued_at)) / 3600.0 as hours,
        reviewed_at is null as is_pending
    from marts.fct_transactions
    where queued_at is not null
),

daily as (
    select
        entry_day,
        count(*) as items,
        percentile_cont(0.9) within group (order by hours) as p90_hours
    from items
    group by entry_day
    having bool_and(not is_pending)
),

with_range as (
    select
        *,
        abs(p90_hours - lag(p90_hours) over (order by entry_day)) as moving_range
    from daily
),

limits as (
    select
        avg(p90_hours) as center,
        avg(p90_hours) + 2.66 * avg(moving_range) as upper_limit,
        greatest(avg(p90_hours) - 2.66 * avg(moving_range), 0) as lower_limit
    from with_range
)

select
    w.entry_day,
    w.items,
    round(w.p90_hours::numeric, 1) as p90_hours,
    round(l.center::numeric, 1) as center,
    round(l.upper_limit::numeric, 1) as upper_limit,
    round(l.lower_limit::numeric, 1) as lower_limit,
    w.p90_hours > l.upper_limit as above_upper_limit
from with_range as w
cross join limits as l
order by w.entry_day
