# 018: Simulating the current review process

**Status:** Accepted, 2026-12-01

## Problem

Program health reports (queue age, time to decision, backlog trend) need a review history. The demo streams 2,000 transactions in about a minute, and nobody reviews them, so every flagged item looks pending, and any real review the API records happens seconds later. Phase 10 also needs a baseline of today's process to compare an improved process against.

## Options

1. **Random review times** drawn from a distribution. Easy, but ignores the real constraint: people work shifts and see the queue once a day.
2. **Call the review API from a bot** with sleeps. Real code path, but takes real hours.
3. **A small discrete event simulation of the documented process,** written straight to the app database.

## Decision

Option 3. `services/generator/spendguard_generator/review_sim.py` replays the process. docs/requirements.md says analysts work from a day old spreadsheet export. The rest are stated assumptions:

- The queue is exported to a spreadsheet at 06:00 Eastern every day. Analysts only see items in that export.
- Two analysts work 09:00 to 17:00 Eastern, Monday to Friday, oldest item first.
- A review takes about 9 minutes (lognormal), 50% longer for $1,000 or more. A review that does not fit in the shift starts next morning.
- Analysts flag 90% of real fraud and 4% of legitimate items.

`simulate()` is a pure function with a seed, so tests check exact schedules. `apply()` updates only pending rows, so a rerun never rewrites a finished review. The simulation clock ends at the newest transaction, the same "data clock" the program health models use. `make demo` runs it after the stream.

## Tradeoffs

- The numbers are only as good as the assumptions. They are knobs in one `Process` dataclass, which is the point: Phase 10 changes them (risk ordering, live queue, a third analyst) and measures the effect.
- Simulated rows are marked `review_note = 'simulated review'` and `reviewed_by = sim_analyst_N`, so they can be told apart from API reviews.
- Since Phase 6 the demo holds 61 days of history plus 3 live days, so the simulation replays about 9 weeks of reviews.
