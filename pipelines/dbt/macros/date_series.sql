{#
  One row per day between two dates (inclusive), as a column named date_day.
  Each warehouse has its own way to generate rows, so adapter.dispatch picks
  the right version: generate_series in Postgres, GENERATOR in Snowflake.
#}
{% macro date_series(start_date, end_date) %}
    {{ return(adapter.dispatch('date_series')(start_date, end_date)) }}
{% endmacro %}

{% macro postgres__date_series(start_date, end_date) %}
    select cast(d as date) as date_day
    from generate_series(cast({{ start_date }} as date), cast({{ end_date }} as date), interval '1 day') as d
{% endmacro %}

{% macro snowflake__date_series(start_date, end_date) %}
    -- seq4() can skip numbers, so number rows with row_number() instead.
    select dateadd(day, row_number() over (order by seq4()) - 1, cast({{ start_date }} as date)) as date_day
    from table(generator(rowcount => 3660))
    qualify date_day <= cast({{ end_date }} as date)
{% endmacro %}
