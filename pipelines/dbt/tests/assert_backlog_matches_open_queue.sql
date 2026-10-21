-- The backlog on the last day must equal the items still pending.
-- If not, added or resolved counts are wrong somewhere.
with last_day as (
    select backlog_end_of_day
    from {{ ref('ph_review_backlog_daily') }}
    order by date_day desc
    limit 1
),

open_now as (
    select count(*) as n from {{ ref('fct_transactions') }} where review_status = 'pending'
)

select l.backlog_end_of_day, o.n
from last_day as l
cross join open_now as o
where l.backlog_end_of_day <> o.n
