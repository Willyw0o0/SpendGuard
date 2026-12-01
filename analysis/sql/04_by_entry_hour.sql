-- Analyze: does the time of day an item enters the queue drive its wait?
-- Items queued just after the 06:00 export wait almost a full day for the next one.
select
    case
        when extract(hour from queued_at at time zone 'America/New_York') < 6 then '1. 00:00-05:59'
        when extract(hour from queued_at at time zone 'America/New_York') < 12 then '2. 06:00-11:59'
        when extract(hour from queued_at at time zone 'America/New_York') < 18 then '3. 12:00-17:59'
        else '4. 18:00-23:59'
    end as entry_hours_eastern,
    count(*) as items,
    round((percentile_cont(0.5) within group (
        order by extract(epoch from (reviewed_at - queued_at)) / 3600.0))::numeric, 1)
        as median_hours
from marts.fct_transactions
where queued_at is not null and reviewed_at is not null
group by 1
order by 1
