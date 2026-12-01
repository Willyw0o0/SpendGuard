# 030: Measuring review queue changes with a replay simulation

**Status:** Accepted, 2026-12-01

## Problem

Phase 10 asks for a DMAIC study of fraud review queue time: measure it, find the causes, propose a score based queue, and estimate the effect before anyone changes the process. We cannot run an experiment with real analysts. The estimate must be fair between designs, out of sample for the model, and rebuilt from the warehouse with one command.

## Options

1. **Spreadsheet math.** Remove the export wait from each recorded item and call that the new time. Fast, but it ignores queueing: when analysts see items sooner they also compete for the same people, and ranking by score changes who waits.
2. **Queueing theory (M/M/c formulas).** Clean, but assumes steady arrivals and round the clock service. Our wait is driven by shifts, weekends, and a daily batch, which those formulas leave out.
3. **Discrete event replay.** Replay the real queued items, in time order, through analysts who follow each design's rules, with the same working hours and review times as the simulation that wrote the history.

## Decision

Option 3, in `analysis/spendguard_dmaic`.

- `queue_sim.py` holds the engine. Analysts are events in a heap. Each picks the next visible item by the design's rule (oldest first or highest score first). It imports `Process`, `next_export`, `next_work_time`, and `handle_minutes` from `review_sim.py`, so design A is today's process by construction.
- **Common random numbers.** Each item's review minutes and the analyst's decision come from a random stream seeded by its transaction id. Every design sees the same draws, so a difference between designs comes from the design.
- **Out of sample.** Results count only items queued from October 23 (the model's test days and the live days). The auto approve line is chosen on the validation days (October 15 to 22).
- **One score source.** The study scores the history with the saved model and `features.py`, the code the scorer service runs. A check confirms the batch scores equal the stored live scores.
- **SQL first.** Measure and Analyze are plain SQL files in `analysis/sql`, run as `bi_reader`. Python runs them, simulates, and writes `docs/reports/dmaic_results.json`.
- **Generated tables.** `docs/dmaic.md` holds marked blocks that `make dmaic` rewrites. A test renders the blocks from the committed JSON and fails if the doc differs.

## Tradeoffs

- The result is only as good as the process assumptions in docs/design/018. Every design shares them, so the ranking of designs is more trustworthy than any one number.
- The simulator checks itself: design A reproduces the recorded median and P90 for the same window. A gap there would mean the engine and the history disagree.
- Items still pending when the data ends count with the hours they waited so far. This understates the wait of slow designs, so it can only make today's process look better, not worse.
- The window is about 12 days. Fraud counts that differ by one or two items are noise. Speed differences of hours are not.
- A replay keeps arrivals fixed. It cannot show behavior changes, such as fraudsters adapting to a faster queue.
