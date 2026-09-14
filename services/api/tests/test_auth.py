"""Unit tests for JWT auth and roles. No database needed."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from spendguard_api import create_app
from spendguard_api.auth import (
    check_login,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from spendguard_api.config import Settings
from spendguard_api.errors import ApiError
from spendguard_api.routes import mask_email

from .conftest import SECRET, auth, make_token


def test_password_hash_roundtrip():
    h = hash_password("s3cret!")
    assert h != "s3cret!"  # never stored in plain text
    assert verify_password(h, "s3cret!")
    assert not verify_password(h, "wrong")


def test_same_password_hashes_differently():
    # A random salt per hash means equal passwords do not reveal each other.
    assert hash_password("same") != hash_password("same")


def test_check_login_handles_unknown_user():
    assert check_login(None, "anything") is False
    assert check_login({"password_hash": hash_password("pw")}, "pw") is True


def test_token_roundtrip():
    claims = decode_token(create_token("ann", "analyst", SECRET, 5), SECRET)
    assert claims["sub"] == "ann"
    assert claims["role"] == "analyst"


def test_expired_token_is_rejected():
    past = datetime.now(UTC) - timedelta(minutes=10)
    token = jwt.encode({"sub": "ann", "role": "analyst", "exp": past}, SECRET, algorithm="HS256")
    with pytest.raises(ApiError) as info:
        decode_token(token, SECRET)
    assert (info.value.status, info.value.code) == (401, "token_expired")


def test_token_signed_with_other_secret_is_rejected():
    token = create_token("ann", "admin", "some-other-secret-value", 5)
    with pytest.raises(ApiError) as info:
        decode_token(token, SECRET)
    assert info.value.code == "invalid_token"


def test_unsigned_token_is_rejected():
    # The classic "alg: none" attack: a token with no signature at all.
    token = jwt.encode({"sub": "x", "role": "admin", "exp": 9999999999}, None, algorithm="none")
    with pytest.raises(ApiError):
        decode_token(token, SECRET)


def test_app_refuses_weak_secret():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app(Settings(jwt_secret="short"), publisher=object())


# ---------- endpoints ----------


@pytest.mark.parametrize("path", ["/transactions", "/users", "/cards", "/merchants", "/auth/me"])
def test_endpoints_require_a_token(unit_client, path):
    resp = unit_client.get(path)
    assert resp.status_code == 401
    assert resp.get_json()["error"] == "unauthorized"


def test_garbage_token_is_401(unit_client):
    resp = unit_client.get("/users", headers={"Authorization": "Bearer not.a.token"})
    assert resp.status_code == 401
    assert resp.get_json()["error"] == "invalid_token"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/users"),
        ("patch", "/users/usr_1"),
        ("post", "/cards"),
        ("patch", "/cards/crd_1"),
        ("post", "/merchants"),
        ("post", "/transactions"),
    ],
)
def test_analyst_cannot_write(unit_client, method, path):
    resp = getattr(unit_client, method)(path, json={}, headers=auth("analyst"))
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "forbidden"


def test_unknown_role_is_forbidden(unit_client):
    token = make_token("intern")
    resp = unit_client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403


def test_me_returns_identity(unit_client):
    resp = unit_client.get("/auth/me", headers=auth("analyst"))
    assert resp.get_json() == {"username": "analyst", "role": "analyst"}


def test_health_is_public(unit_client):
    assert unit_client.get("/health").status_code == 200


def test_graphql_requires_token(unit_client):
    resp = unit_client.post("/graphql", json={"query": "{ merchants { merchantId } }"})
    body = resp.get_json()
    assert body["data"] is None
    assert "Unauthorized" in body["errors"][0]["message"]


def test_mask_email():
    assert mask_email("jane.doe@example.com") == "j****@example.com"
