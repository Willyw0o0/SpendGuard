"""The SQL guard lets single SELECTs on marts through and rejects everything else."""

import pytest
from spendguard_assistant.guard import UnsafeQuery, check_sql

ALLOWED = [
    "SELECT count(*) FROM marts.fct_transactions",
    "select count(*) from fct_transactions;",  # trailing semicolon is fine
    "WITH x AS (SELECT * FROM marts.dim_users) SELECT count(*) FROM x",
    "SELECT category FROM fct_transactions UNION ALL SELECT 'total'",
    "SELECT reason FROM fct_transactions, unnest(string_to_array(score_reasons, ',')) AS reason",
    "SELECT now()",
]

BLOCKED = {
    "DELETE FROM marts.fct_transactions": "Only SELECT",
    "UPDATE marts.dim_cards SET card_status = 'blocked'": "Only SELECT",
    "INSERT INTO marts.dim_users SELECT * FROM marts.dim_users": "Only SELECT",
    "DROP TABLE marts.dim_users": "Only SELECT",
    "SELECT 1; DROP TABLE marts.dim_users": "exactly one statement",
    "SELECT * INTO marts.copy FROM marts.dim_users": "INTO",
    "SELECT * FROM marts.dim_cards FOR UPDATE": "LOCK",
    "WITH d AS (DELETE FROM marts.dim_users RETURNING *) SELECT * FROM d": "DELETE",
    "SELECT * FROM pii.pii_users": "pii.pii_users",
    "SELECT * FROM raw.cards": "raw.cards",
    "SELECT * FROM staging.stg_users": "staging",
    "SELECT * FROM pg_catalog.pg_roles": "pg_catalog",
    "SELECT * FROM pg_roles": "System catalogs",
    "SELECT * FROM spendguard_wh.marts.dim_users": "database",
    "SELECT pg_sleep(30)": "pg_sleep",
    "SELECT pg_read_file('/etc/passwd')": "pg_read_file",
    "SELECT set_config('statement_timeout', '0', false)": "set_config",
    "COPY marts.dim_users TO '/tmp/users.csv'": "Only SELECT",
    "GRANT SELECT ON marts.dim_users TO PUBLIC": "Only SELECT",
    "": "empty",
    "SELEKT * FROM x": "",
}


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed(sql):
    assert check_sql(sql) == sql.strip().rstrip(";")


@pytest.mark.parametrize("sql,reason", BLOCKED.items())
def test_blocked(sql, reason):
    with pytest.raises(UnsafeQuery, match=reason):
        check_sql(sql)
