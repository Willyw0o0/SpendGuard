{# Render the high_risk_categories var as a SQL list: ('gift_cards', 'crypto', ...) #}
{% macro high_risk_list() -%}
    ({% for c in var('high_risk_categories') %}'{{ c }}'{% if not loop.last %}, {% endif %}{% endfor %})
{%- endmacro %}
