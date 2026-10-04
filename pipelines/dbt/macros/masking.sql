{#
  PII masking helpers. Each returns a SQL expression, so they work in any model.
    mask_email: jane.doe@example.com -> j****@example.com
    mask_name:  Jane Doe             -> J***
  Masked values keep just enough for a human to tell records apart.
#}
{% macro mask_email(column) -%}
    left({{ column }}, 1) || '****@' || {{ dbt.split_part(column, "'@'", 2) }}
{%- endmacro %}

{% macro mask_name(column) -%}
    left({{ column }}, 1) || '***'
{%- endmacro %}
