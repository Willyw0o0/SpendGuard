{#
  Program health: the review backlog over time.

  For each day: items added to the queue, items resolved, and the backlog at
  the end of the day. backlog = running total of (added - resolved).
  Days come from dim_date so a day with no activity still shows up.
#}
with added as (
    select cast(queued_at as date) as date_day, count(*) as added
    from {{ ref('fct_transactions') }}
    where queued_at is not null
    group by 1
),

resolved as (
    select cast(reviewed_at as date) as date_day, count(*) as resolved
    from {{ ref('fct_transactions') }}
    where reviewed_at is not null
    group by 1
),

days as (
    select d.date_day
    from {{ ref('dim_date') }} as d
    where d.date_day >= (select min(date_day) from added)
      and d.date_day <= (
          select max(date_day) from (
              select date_day from added union all select date_day from resolved
          ) as all_days
      )
),

daily as (
    select
        days.date_day,
        coalesce(a.added, 0) as added,
        coalesce(r.resolved, 0) as resolved
    from days
    left join added as a on days.date_day = a.date_day
    left join resolved as r on days.date_day = r.date_day
)

select
    date_day,
    added,
    resolved,
    sum(added - resolved) over (order by date_day rows between unbounded preceding and current row)
        as backlog_end_of_day
from daily
