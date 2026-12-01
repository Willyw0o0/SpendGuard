-- Analyze: does the day an item enters the queue drive its wait?
-- Days are Eastern time, where the analysts work. 1 = Monday, 7 = Sunday.
select
    extract(isodow from queued_at at time zone 'America/New_York')::int as entry_isodow,
    to_char(queued_at at time zone 'America/New_York', 'Dy') as entry_day,
    count(*) as items,
    round((percentile_cont(0.5) within group (
        order by extract(epoch from (reviewed_at - queued_at)) / 3600.0))::numeric, 1)
        as median_hours,
    round((percentile_cont(0.9) within group (
        order by extract(epoch from (reviewed_at - queued_at)) / 3600.0))::numeric, 1)
        as p90_hours
from marts.fct_transactions
where queued_at is not null and reviewed_at is not null
group by 1, 2
order by 1
