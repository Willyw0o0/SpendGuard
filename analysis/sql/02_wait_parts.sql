-- Measure: where does the time go? Split each decided item's wait into
--   export_wait:  queue entry until the next 06:00 Eastern spreadsheet export
--   analyst_wait: export until the decision (waiting for a free analyst in
--                 working hours, plus the review itself)
-- The 06:00 export is the documented current process (docs/requirements.md).
with decided as (
    select
        queued_at,
        reviewed_at,
        queued_at at time zone 'America/New_York' as queued_local
    from marts.fct_transactions
    where queued_at is not null and reviewed_at is not null
),

with_export as (
    select
        queued_at,
        reviewed_at,
        (
            date_trunc('day', queued_local) + interval '6 hours'
            + case when queued_local > date_trunc('day', queued_local) + interval '6 hours'
                   then interval '1 day' else interval '0 days' end
        ) at time zone 'America/New_York' as export_at
    from decided
)

select
    count(*) as decided_items,
    round(avg(extract(epoch from (export_at - queued_at)) / 3600.0)::numeric, 1)
        as mean_export_wait_hours,
    round(avg(extract(epoch from (reviewed_at - export_at)) / 3600.0)::numeric, 1)
        as mean_analyst_wait_hours,
    round(avg(extract(epoch from (reviewed_at - queued_at)) / 3600.0)::numeric, 1)
        as mean_total_hours,
    round(
        (sum(extract(epoch from (export_at - queued_at)))
         / sum(extract(epoch from (reviewed_at - queued_at))))::numeric,
        3
    ) as export_share_of_wait
from with_export
