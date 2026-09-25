{#
  Fact table: one row per transaction, the grain every mart builds on.

  Incremental: on each run, only rows loaded since the last build are
  processed. delete+insert on transaction_id replaces any changed rows (for
  example a review decision), so reruns never create duplicates.

  We filter on _loaded_at (when the loader wrote the row) rather than
  updated_at, so a row that reaches the warehouse late is still picked up.
#}
{{
    config(
        materialized='incremental',
        unique_key='transaction_id',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns'
    )
}}

select
    *,
    {{ dbt.current_timestamp() }} as fct_built_at
from {{ ref('int_transactions_enriched') }}

{% if is_incremental() %}
where txn_loaded_at > (select max(txn_loaded_at) from {{ this }})
   or label_loaded_at > (select coalesce(max(label_loaded_at), cast('1970-01-01' as timestamp)) from {{ this }})
{% endif %}
