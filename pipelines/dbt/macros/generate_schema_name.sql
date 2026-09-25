{#
  By default dbt names custom schemas "<target schema>_<custom>", for example
  analytics_staging. We want plain names (staging, intermediate, marts), so
  this override uses the custom schema as is.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
