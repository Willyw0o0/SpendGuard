{#
  Generic test: the combination of columns is unique.
  Same idea as dbt_utils.unique_combination_of_columns, written here so the
  project needs no package downloads.
#}
{% test unique_combination(model, columns) %}
select {{ columns | join(', ') }}, count(*) as n
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1
{% endtest %}
