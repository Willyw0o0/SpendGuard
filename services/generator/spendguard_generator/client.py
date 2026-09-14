"""Small HTTP client for the SpendGuard API, used by the generator."""

from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)


class ApiError(RuntimeError):
    pass


class ApiClient:
    """Logs in once, then sends JSON with retries on transient failures."""

    def __init__(self, base_url: str, username: str, password: str, max_retries: int = 5) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.max_retries = max_retries
        token = self._request("POST", "/auth/login", {"username": username, "password": password})
        self.session.headers["Authorization"] = f"Bearer {token['access_token']}"

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        """Send a request. Retry connection errors and 5xx with exponential backoff.

        4xx errors are the caller's fault, so they are not retried. 409 Conflict
        means the record already exists, which makes seeding safe to rerun.
        """
        delay = 0.5
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.request(method, self.base_url + path, json=body, timeout=10)
            except requests.ConnectionError as exc:
                if attempt == self.max_retries:
                    raise ApiError(f"{method} {path}: cannot connect") from exc
                log.warning("connection failed, retry %s in %.1fs", attempt, delay)
            else:
                if resp.status_code == 409:
                    return {"status": "exists"}
                if resp.status_code < 500:
                    if not resp.ok:
                        raise ApiError(f"{method} {path}: {resp.status_code} {resp.text}")
                    return resp.json()
                if attempt == self.max_retries:
                    raise ApiError(f"{method} {path}: {resp.status_code} {resp.text}")
                log.warning("server error %s, retry %s in %.1fs", resp.status_code, attempt, delay)
            time.sleep(delay)
            delay *= 2
        raise ApiError("unreachable")

    def post(self, path: str, body: dict) -> dict:
        return self._request("POST", path, body)
