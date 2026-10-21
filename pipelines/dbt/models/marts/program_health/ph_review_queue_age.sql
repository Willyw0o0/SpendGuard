{#
  Program health: how old are the items still waiting for review?

  "Now" is the newest transaction time in the data (as_of_at), not the wall
  clock. The data is synthetic, so the wall clock would make every item look
  weeks old. In production, replace it with current_timestamp.
  Every bucket appears, even with zero items, so charts keep a stable shape.
#}
with as_of as (
    select max(occurred_at) as as_of_at from {{ ref('fct_transactions') }}
),

buckets as (
    -- Zero padded so the labels also sort in age order in BI tools.
    select 1 as bucket_order, '00-04h' as age_bucket, 0 as min_hours, 4 as max_hours
    union all select 2, '04-24h', 4, 24
    union all select 3, '1-3d', 24, 72
    union all select 4, '3d+', 72, 1000000
),

open_items as (
    select
        f.amount,
        {{ dbt.datediff('f.queued_at', 'a.as_of_at', 'minute') }} / 60.0 as age_hours
    from {{ ref('fct_transactions') }} as f
    cross join as_of as a
    where f.review_status = 'pending'
)

select
    b.bucket_order,
    b.age_bucket,
    count(o.age_hours) as open_items,
    coalesce(sum(o.amount), 0) as open_amount,
    max(o.age_hours) as oldest_hours,
    (select as_of_at from as_of) as as_of_at
from buckets as b
left join open_items as o
    on o.age_hours >= b.min_hours and o.age_hours < b.max_hours
group by b.bucket_order, b.age_bucket
