{#
  Custom generic tests. Use them in .yml files like built-in tests.
  A test passes when its query returns zero rows.
#}

{# Every value is greater than zero (nulls are checked separately by not_null). #}
{% test positive_value(model, column_name) %}
select {{ column_name }}
from {{ model }}
where {{ column_name }} <= 0
{% endtest %}

{# Every value is between min_value and max_value, inclusive. #}
{% test value_between(model, column_name, min_value, max_value) %}
select {{ column_name }}
from {{ model }}
where {{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }}
{% endtest %}

{# Text matches a fixed length of hex characters, for example a SHA-256 hash (64). #}
{% test is_hex_of_length(model, column_name, length) %}
select {{ column_name }}
from {{ model }}
where {{ dbt.length(column_name) }} <> {{ length }}
   or lower({{ column_name }}) <> translate(lower({{ column_name }}), 'ghijklmnopqrstuvwxyz', '')
{% endtest %}
