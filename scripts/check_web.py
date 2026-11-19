"""Check the portal container end to end: make check-web

Talks only to the web container (nginx), the same way a browser does:
1. / and the client side routes (/review, /assistant) return the React app,
   also on a reload, so nginx never sends a page route to a service.
2. Security headers are set.
3. /api/auth/login works through the proxy and returns a token.
4. REST, GraphQL (the review queue query), and the score endpoint answer.
5. /assistant-api/questions answers with the same token.

Exit code 1 on the first failed check.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = f"http://localhost:{os.environ.get('WEB_PORT', '8090')}"


def fail(msg: str) -> None:
    print(f"FAIL {msg}")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"OK   {msg}")


def call(path: str, body: dict | None = None, token: str | None = None):
    """Return (status, headers, text). Never raises for HTTP errors."""
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers)  # noqa: S310 (local URL)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed local URL)
            return resp.status, resp.headers, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read().decode()
    except urllib.error.URLError as exc:
        fail(f"{BASE}{path} unreachable ({exc.reason}). Is the stack up? Run make up.")
        raise


def main() -> None:
    for path in (
        "/",
        "/review",
        "/assistant",
        "/transactions/00000000-0000-4000-8000-000000000000",
    ):
        status, headers, text = call(path)
        if status != 200 or '<div id="root">' not in text:
            fail(f"{path} did not return the app (status {status})")
    ok("/, /review, /assistant, and a details URL serve the React app")
    if headers.get("X-Frame-Options") != "DENY" or "default-src 'self'" not in (
        headers.get("Content-Security-Policy") or ""
    ):
        fail("security headers missing on a page")
    ok("security headers set")

    status, _, text = call(
        "/api/auth/login",
        {"username": os.environ["ANALYST_USERNAME"], "password": os.environ["ANALYST_PASSWORD"]},
    )
    if status != 200:
        fail(f"login through the proxy returned {status}: {text[:200]}")
    token = json.loads(text)["access_token"]
    ok("login through /api")

    status, _, text = call("/api/transactions?limit=1&sort=score", token=token)
    if status != 200 or not json.loads(text)["items"]:
        fail(f"GET /api/transactions returned {status} or no rows (run make demo)")
    top = json.loads(text)["items"][0]
    ok(f"REST explorer: top score {top['fraud_score']}")

    query = '{ transactions(filter: {reviewStatus: "pending", sort: "score"}, limit: 1) { total items { transactionId merchant { name } } } }'
    status, _, text = call("/api/graphql", {"query": query}, token=token)
    body = json.loads(text)
    if status != 200 or body.get("errors"):
        fail(f"GraphQL review queue query failed: {text[:300]}")
    ok(f"GraphQL review queue: {body['data']['transactions']['total']} pending")

    status, _, text = call(f"/api/transactions/{top['transaction_id']}/score", token=token)
    if status != 200:
        fail(f"score details returned {status}: {text[:200]}")
    details = json.loads(text)
    ok(f"score details from {details['details_from']}, {len(details['reasons'])} reasons")

    status, _, text = call("/assistant-api/questions", token=token)
    if status != 200:
        fail(f"/assistant-api/questions returned {status}: {text[:200]}")
    saved = json.loads(text)
    ok(
        f"assistant through /assistant-api: mode {saved['mode']}, {len(saved['questions'])} saved questions"
    )
    print("Portal checks passed.")


if __name__ == "__main__":
    main()
