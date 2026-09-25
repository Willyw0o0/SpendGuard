-- One row per calendar day covering all transaction dates, with calendar attributes.
with bounds as (
    select min(date_day) as first_day, max(date_day) as last_day
    from {{ ref('stg_transactions') }}
),

days as (
    {{ date_series("(select coalesce(first_day, current_date) from bounds)",
                   "(select coalesce(last_day, current_date) from bounds)") }}
)

select
    date_day,
    extract(year from date_day) as year,
    extract(quarter from date_day) as quarter,
    extract(month from date_day) as month,
    extract(day from date_day) as day_of_month,
    -- isodow: Monday = 1 ... Sunday = 7, the same in Postgres and Snowflake (dayofweekiso).
    {% if target.type == 'snowflake' %}dayofweekiso(date_day){% else %}extract(isodow from date_day){% endif %} as day_of_week,
    cast({{ dbt.date_trunc('week', 'date_day') }} as date) as week_start,
    cast({{ dbt.date_trunc('month', 'date_day') }} as date) as month_start
from days
