# web: SpendGuard analyst portal

React 18 and TypeScript, built with Vite. Served by nginx in Docker.

## Run it

```bash
make demo            # stack with data; the portal is part of the core stack
open http://localhost:8090
```

Log in with `ANALYST_USERNAME` / `ANALYST_PASSWORD` (or the admin pair) from `.env`.

For development with hot reload (needs Node 22 and the stack from `make up`):

```bash
make web-install     # npm ci, exact versions from package-lock.json
make web-dev         # http://localhost:5173
make web-test        # typecheck plus Jest and React Testing Library
```

## Pages

| Route | Page | Talks to |
| --- | --- | --- |
| `/login` | Login form, stores the JWT for this tab | `POST /api/auth/login` |
| `/transactions` | Explorer: 10 filters, sort by time or score, 25 per page. Filters live in the URL | REST `GET /api/transactions` |
| `/review` | Review queue: pending rows by model score, approve or flag with a note | **GraphQL** `transactions` query and `reviewTransaction` mutation |
| `/transactions/:id` | Score details: score bar with the alert threshold, reasons with value, typical value, and impact | REST `GET /api/transactions/{id}` and `/score` |
| `/assistant` | Chat with the SQL assistant: answer, SQL, first rows, saved questions | `GET /assistant-api/questions`, `POST /assistant-api/ask` |

## How requests reach the services

The browser only calls its own origin. nginx (`nginx.conf`) and the Vite dev server (`vite.config.ts`) both forward:

- `/api/*` to the API on port 8000 (with `/api` removed)
- `/assistant-api/*` to the assistant on port 8200 (not `/assistant`, which is the chat page)

So neither service needs CORS rules. See [docs/design/026-web-portal.md](../docs/design/026-web-portal.md).

## Files

| Path | Purpose |
| --- | --- |
| `src/api/client.ts` | fetch wrapper: token header, error format, GraphQL errors, 401 logout |
| `src/api/queries.ts` | GraphQL documents for the review queue |
| `src/api/types.ts` | JSON shapes from the API and assistant |
| `src/auth/` | Session storage and the auth context that hands pages an API client |
| `src/components/` | Layout, login guard, score badge, loading and error messages |
| `src/pages/` | One file per page |
| `src/format.ts` | Money, UTC times, percents |
| `tests/` | One test file per page, plus the client. `helpers.tsx` fakes fetch and renders the real routes |
| `Dockerfile`, `nginx.conf` | Build with Node, serve with nginx |

## Tests

`npm test` runs Jest in jsdom. Each test renders the whole app at a URL with a fake `fetch` that answers by `METHOD /path`. Tests check both what the page shows and the request it sent (query string, GraphQL variables, token header). An unexpected request fails the test.

`make check-web` checks the running container: the app loads, client side routes work, and login, REST, GraphQL, score details, and the assistant all answer through the proxy.
