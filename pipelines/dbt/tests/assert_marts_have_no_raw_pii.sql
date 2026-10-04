-- Governance rule: unmasked name and email columns exist only in staging and pii.
select table_schema, table_name, column_name
from information_schema.columns
where lower(column_name) in ('email', 'full_name')
  and lower(table_schema) in ('marts', 'reports', 'intermediate')
