# 006: API stack: Flask, raw SQL, pydantic, JWT, strawberry

**Status:** Accepted, 2026-12-01

## Problem

The API must serve REST and GraphQL, validate input with clear errors, and enforce two roles. The owner must explain every layer in an interview, so the stack should be small and explicit.

## Options

| Concern | Options considered |
| --- | --- |
| Web framework | Flask, FastAPI, Django REST |
| Data access | SQLAlchemy ORM, raw SQL with psycopg 3 |
| Validation | Marshmallow, pydantic |
| Auth | Server sessions, JWT |
| GraphQL | Graphene, strawberry |

## Decision

- **Flask** (required by the brief). Blueprints keep REST routes in one file.
- **Raw SQL with psycopg 3**, all in `repository.py`. Schema changes are numbered `.sql` migrations applied by `migrate.py`. SQL stays visible, which suits a data role, and the same DDL defines triggers and constraints an ORM would hide. Values always go through query parameters.
- **pydantic v2** for every request body and query string. `extra="forbid"` rejects unknown fields. One error handler returns `{error, message, details[{field, message}]}` with HTTP 400.
- **JWT (HS256)** with `sub` and `role` claims, short expiry, scrypt password hashes. A `require_role` decorator guards each route. Analysts read and review. Admins also write. Analysts see masked emails.
- **strawberry** for GraphQL, reusing the same repository and pydantic filter, so both APIs enforce the same rules.

## Tradeoffs

- **Gain:** Few layers. Each request is decorator, validate, SQL, JSON.
- **Gain:** Real database constraints (CHECK, foreign keys, `updated_at` trigger) back up the Python validation.
- **Cost:** Raw SQL means writing column lists by hand. An ORM would save some typing.
- **Cost:** JWTs cannot be revoked before expiry. Mitigated by a 60 minute expiry. A deny list would fix it if needed.
- **Cost:** GraphQL nested fields run one query per parent row (N+1). Fine at page sizes up to 500. A DataLoader is the fix if it shows up in latency metrics.
- **Revisit when:** the API needs async I/O or OpenAPI docs generated from code. FastAPI would then be a better fit.
