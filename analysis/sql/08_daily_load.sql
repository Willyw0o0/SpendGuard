-- Measure: daily arrivals, decisions, and backlog, from the program health mart.
-- Shows whether the queue grows (not enough people) or just waits (a timing problem).
select
    round(avg(added), 1) as mean_added_per_day,
    round(avg(resolved) filter (where extract(isodow from date_day) <= 5), 1)
        as mean_resolved_per_weekday,
    max(backlog_end_of_day) as max_backlog,
    round(avg(backlog_end_of_day), 1) as mean_backlog
from marts.ph_review_backlog_daily
