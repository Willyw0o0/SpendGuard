# 026: The analyst portal: Vite, one origin, and GraphQL for the queue

**Status:** Accepted, 2026-12-01

## Problem

Analysts need one place to log in, search transactions, work the fraud review queue, see why the model scored a purchase, and ask the assistant. The brief asks for React and TypeScript, at least one page on GraphQL, and Jest tests. The API (port 8000) and the assistant (port 8200) are separate services.

## Options

1. **Build tool:** Create React App (deprecated), Next.js (server rendering we do not need), or Vite (static build, fast dev server).
2. **Reaching two services:** call both ports from the browser with CORS rules on each, or serve the app behind one proxy that forwards `/api` and `/assistant-api`.
3. **Where to keep the token:** localStorage (survives restarts, readable by any script on the page), an httpOnly cookie (not readable by scripts, but needs CSRF protection and API changes), or sessionStorage (cleared when the tab closes).
4. **Which page uses GraphQL:** any page could. The review queue needs pending rows plus each row's merchant name and card, which REST returns as three calls per row.

## Decision

- **Vite** with React 18 and React Router 7. The build is plain static files.
- **One origin.** In Docker, nginx serves the build and forwards `/api/*` to `api:8000` and `/assistant-api/*` to `assistant:8200`. In development the Vite proxy does the same. The prefix is not `/assistant` because that is the chat page's own route: a reload there must return the app. No CORS rules, and the token is only ever sent to our own origin. nginx also sets a strict Content Security Policy.
- **sessionStorage** for the JWT, behind `auth/session.ts`. A 401 from any call clears it and shows the login page. The token lasts `JWT_EXPIRES_MINUTES`.
- **GraphQL for the review queue.** One query returns 20 pending transactions sorted by model score with `merchant { name }` and `card { cardLast4 }`. The `reviewTransaction` mutation records approve or flag with a note. The explorer and score details use REST, so the portal shows both styles.
- **New API pieces** the pages needed: `sort` (newest, oldest, score) and a `model_alert` filter on both REST and GraphQL, score columns on the transaction type, and `GET /transactions/{id}/score`. That endpoint returns the stored score, then asks the scorer to recompute the reasons with their values. It uses the scorer answer only if the model version matches the stored one, and falls back to stored reason names if the scorer is down.
- **Tests:** Jest, ts-jest, jsdom, and React Testing Library. Tests render the real routes with a fake `fetch`, so they check the requests each page sends as well as what it shows. `make check-web` checks the built container through nginx.

## Tradeoffs

- sessionStorage is readable by any script on the page, so an XSS bug could steal a token. React escapes output, the CSP blocks inline and foreign scripts, and tokens expire. An httpOnly cookie is the stronger choice for production (Phase 9 note).
- The GraphQL `merchant` and `card` fields run one query each per row (N+1). For 20 rows that is 40 small primary key lookups. A DataLoader would batch them if the page grew.
- Score details call the scorer on every page view. That is cheap (about 50 ms) and keeps the stored row small, but the page depends on the scorer for full details.
- No component library. Plain CSS keeps the bundle small (about 67 KB gzipped) and every style easy to explain, at the cost of building tables and forms by hand.
