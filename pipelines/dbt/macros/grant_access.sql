{#
  Access control, run after every dbt invocation (on-run-end in dbt_project.yml).

  Roles (no login, people and services get them via GRANT):
    wh_analyst     read marts and reports. Masked PII only.
    wh_pii_reader  everything wh_analyst has, plus the pii schema.
  raw, staging, and intermediate stay private to the pipeline user, because
  staging still holds unmasked names and emails.

  Postgres has no column masking, so masking happens in the models and access
  is controlled per schema. Snowflake has masking policies, so on Snowflake we
  also attach a policy to the email column (see the snowflake branch).
#}
{% macro grant_access() %}
  {% if target.type == 'postgres' %}
    {% set sql %}
      DO $$
      BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_analyst') THEN
          CREATE ROLE wh_analyst NOLOGIN;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_pii_reader') THEN
          CREATE ROLE wh_pii_reader NOLOGIN;
        END IF;
      END $$;
      GRANT wh_analyst TO wh_pii_reader;
      {% for schema in ['raw', 'staging', 'intermediate', 'marts', 'reports', 'pii'] %}
      CREATE SCHEMA IF NOT EXISTS {{ schema }};
      REVOKE ALL ON SCHEMA {{ schema }} FROM PUBLIC;
      {% endfor %}
      {% for schema in ['marts', 'reports'] %}
      GRANT USAGE ON SCHEMA {{ schema }} TO wh_analyst;
      GRANT SELECT ON ALL TABLES IN SCHEMA {{ schema }} TO wh_analyst;
      {% endfor %}
      GRANT USAGE ON SCHEMA pii TO wh_pii_reader;
      GRANT SELECT ON ALL TABLES IN SCHEMA pii TO wh_pii_reader;
    {% endset %}
    {% do run_query(sql) %}
  {% elif target.type == 'snowflake' %}
    {% set sql %}
      CREATE ROLE IF NOT EXISTS WH_ANALYST;
      CREATE ROLE IF NOT EXISTS WH_PII_READER;
      GRANT ROLE WH_ANALYST TO ROLE WH_PII_READER;
      GRANT USAGE ON SCHEMA MARTS TO ROLE WH_ANALYST;
      GRANT SELECT ON ALL TABLES IN SCHEMA MARTS TO ROLE WH_ANALYST;
      GRANT USAGE ON SCHEMA REPORTS TO ROLE WH_ANALYST;
      GRANT SELECT ON ALL TABLES IN SCHEMA REPORTS TO ROLE WH_ANALYST;
      GRANT USAGE ON SCHEMA PII TO ROLE WH_PII_READER;
      GRANT SELECT ON ALL TABLES IN SCHEMA PII TO ROLE WH_PII_READER;
      CREATE MASKING POLICY IF NOT EXISTS PII.EMAIL_MASK AS (val STRING) RETURNS STRING ->
        CASE WHEN IS_ROLE_IN_SESSION('WH_PII_READER') THEN val
             ELSE REGEXP_REPLACE(val, '^(.).*@', '\\1****@') END;
      ALTER TABLE PII.PII_USERS MODIFY COLUMN EMAIL SET MASKING POLICY PII.EMAIL_MASK FORCE;
    {% endset %}
    {% do run_query(sql) %}
  {% endif %}
{% endmacro %}
