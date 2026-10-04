-- Governance rule: no warehouse column may be called card_number. The loader
-- replaces it with card_number_hash and card_last4 before data lands.
select table_schema, table_name, column_name
from information_schema.columns
where lower(column_name) = 'card_number'
  and lower(table_schema) in ('raw', 'staging', 'intermediate', 'marts', 'reports', 'pii')
