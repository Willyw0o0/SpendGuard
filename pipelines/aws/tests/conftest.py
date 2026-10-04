import pytest


@pytest.fixture(autouse=True)
def pii_salt(monkeypatch):
    monkeypatch.setenv("PII_HASH_SALT", "test-salt-value")
