"""Password hashing, JWT tokens, and role checks.

Flow
1. POST /auth/login with username and password.
2. The API checks the password hash and returns a signed JWT that holds the
   username (sub) and role, and expires after JWT_EXPIRES_MINUTES.
3. The client sends "Authorization: Bearer <token>" on every request.
4. require_role() verifies the signature and expiry, then checks the role.

JWTs are stateless: the server does not store sessions. The tradeoff is that a
token stays valid until it expires, so expiry is kept short.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import wraps

import jwt
from flask import current_app, g, request
from werkzeug.security import check_password_hash, generate_password_hash

from .errors import ApiError
from .jsonlog import bind

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    # Werkzeug uses scrypt with a random salt. The salt is stored in the hash.
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


# Compared against when the username does not exist, so a failed login takes
# the same time either way. Otherwise response time leaks which usernames exist.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def check_login(account: dict | None, password: str) -> bool:
    if account is None:
        verify_password(_DUMMY_HASH, password)
        return False
    return verify_password(account["password_hash"], password)


def create_token(username: str, role: str, secret: str, expires_minutes: int) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": username,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def decode_token(token: str, secret: str) -> dict:
    """Return the token claims. Raise ApiError 401 if invalid or expired."""
    try:
        # Passing algorithms explicitly blocks the "alg: none" attack.
        return jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
        )
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(401, "token_expired", "Token has expired. Log in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise ApiError(401, "invalid_token", "Token is invalid.") from exc


def current_user_from_header(header: str | None, secret: str) -> dict:
    if not header or not header.startswith("Bearer "):
        raise ApiError(401, "unauthorized", "Missing Authorization: Bearer <token> header.")
    return decode_token(header.removeprefix("Bearer ").strip(), secret)


def require_role(*roles: str):
    """Decorator: allow the request only for a valid token with one of `roles`."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            claims = current_user_from_header(
                request.headers.get("Authorization"), current_app.config["SETTINGS"].jwt_secret
            )
            if claims.get("role") not in roles:
                raise ApiError(403, "forbidden", f"This action needs role: {' or '.join(roles)}.")
            g.user = claims
            bind(user=claims.get("sub"))  # every log line in this request names the user
            return view(*args, **kwargs)

        return wrapper

    return decorator


ANY_ROLE = ("analyst", "admin")
