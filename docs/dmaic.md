# DMAIC: fraud review queue time

A Six Sigma style study of how long flagged transactions wait for a fraud analyst, and what a score based queue would change. Every number in the tables below comes from SQL on the warehouse (`analysis/sql`) or from the queue simulator (`analysis/spendguard_dmaic`). Run `make dmaic` after `make demo` to rebuild them. The tables sit between `dmaic` markers and are rewritten on every run. A test checks they match `docs/reports/dmaic_results.json`.

## Summary

<!-- dmaic:headline -->
- Median hours to decision for items people review: 27.1 today, 5.9 with score based routing (E, 78% lower), 2.6 with F (90% lower). Target: 30% lower.
- Fraud median hours to decision: 25.1 today, 3.0 with design F.
- Fraud P90 hours: 58.4 today, 13.8 with F.
- Fraud decided within 24 hours: 46% today, 100% with F.
- Fraud caught: 100 today, 166 with F (fraud missed 85 to 26).
- Paid analyst shift hours per week: 80 today, 56 with F.
<!-- /dmaic:headline -->

Recommendation: adopt design F. Make the review queue live, rank it by model score, auto approve rule flagged items the model scores very low, add model alerts to the queue, and move one of the two weekday analysts to a weekend shift.

## 1. Define

**Problem.** Fraud analysts work from a spreadsheet exported once a day at 06:00 Eastern (docs/requirements.md, section 1). They review oldest first, Monday to Friday. A fraudulent purchase queued on a Friday morning waits until Monday for a decision. While it waits, the card keeps working.

**Customer.** The fraud operations manager owns queue time. Cardholders feel it: a stolen card stays open longer, and a legitimate purchase flagged by mistake stays in doubt longer.

**Metric (CTQ).** Hours from entering the queue to an analyst decision, wall clock, nights and weekends included. Fraud keeps running at night, so working hours would hide the problem. We report the median and the P90, for all items and for real fraud.

**Target.** docs/requirements.md, section 6: median review time 30% lower after score based routing (simulated). Goal 1 also asks for a queue that is current within 5 minutes and sorted by risk.

**Scope.** Purchases flagged by today's rules (`services/api/spendguard_api/rules.py`), from September 1 to the end of the live stream. Out of scope: the rules themselves, the model (Phase 6), and chargeback handling.

## 2. Measure

Source: `marts.fct_transactions` read as `bi_reader`. Review history comes from the simulation of today's process (docs/design/018). Queries: `analysis/sql/01_baseline.sql`, `02_wait_parts.sql`, `08_daily_load.sql`.

<!-- dmaic:baseline -->
| Population | Items | Decided | Pending | Median h | P90 h | Max h | Within 24h |
| --- | --- | --- | --- | --- | --- | --- | --- |
| all queued items | 2243 | 2199 | 44 | 24.9 | 64.2 | 75.2 | 44% |
| fraud only | 609 | 600 | 9 | 24.3 | 63.0 | 74.1 | 48% |
<!-- /dmaic:baseline -->

Where the time goes, and whether the queue is overloaded:

<!-- dmaic:wait_parts -->
| Measure | Value |
| --- | --- |
| Mean hours waiting for the 06:00 export | 14.3 |
| Mean hours from export to decision | 16.9 |
| Mean hours in total | 31.3 |
| Share of wait spent before the export | 46% |
| Items added per day (mean) | 35.0 |
| Items resolved per weekday (mean) | 47.8 |
| Largest end of day backlog | 106 |
<!-- /dmaic:wait_parts -->

Read it this way: almost half the wait happens before an analyst can even see the item. Two analysts resolve more per weekday than arrive per day, so the queue does not grow without limit. The wait is a timing problem, not a volume problem.

## 3. Analyze

**Cause 1: the weekly calendar.** Items that enter on Friday, Saturday, or Sunday wait for Monday. Query: `03_by_entry_day.sql`.

<!-- dmaic:by_day -->
| Entry day (Eastern) | Items | Median h | P90 h |
| --- | --- | --- | --- |
| Mon | 319 | 23.1 | 30.0 |
| Tue | 296 | 20.8 | 25.8 |
| Wed | 338 | 20.6 | 25.7 |
| Thu | 335 | 20.6 | 25.7 |
| Fri | 296 | 68.5 | 73.5 |
| Sat | 316 | 49.3 | 54.9 |
| Sun | 299 | 32.4 | 42.3 |
<!-- /dmaic:by_day -->

**Cause 2: the daily export.** An item queued at 06:01 misses the export by a minute and waits a full day for the next one. Query: `04_by_entry_hour.sql`.

<!-- dmaic:by_hour -->
| Entry time (Eastern) | Items | Median h |
| --- | --- | --- |
| 00:00-05:59 | 394 | 10.6 |
| 06:00-11:59 | 805 | 26.7 |
| 12:00-17:59 | 749 | 21.8 |
| 18:00-23:59 | 251 | 17.6 |
<!-- /dmaic:by_hour -->

**Cause 3: the queue is mostly not fraud, and it is not ranked.** Analysts spend their time in arrival order on items that are mostly legitimate. Queries: `05_rule_precision.sql`, `06_fraud_coverage.sql`.

<!-- dmaic:rules -->
| Rule | Items | Fraud | Precision | Fraud $ |
| --- | --- | --- | --- | --- |
| foreign_country | 1238 | 243 | 19.6% | 97,005 |
| large_amount | 793 | 132 | 16.6% | 231,405 |
| high_risk_category | 445 | 445 | 100.0% | 226,581 |
<!-- /dmaic:rules -->

<!-- dmaic:coverage -->
| Measure | Value |
| --- | --- |
| Fraud purchases | 1003 |
| Fraud the rules queue | 609 |
| Fraud never queued | 394 |
| Fraud $ never queued | 35,649 of 362,389 |
| Queue precision (share of queued items that are fraud) | 27.2% |
| Fraud dollar hours waiting | 9,363,026 |
<!-- /dmaic:coverage -->

Fraud dollar hours multiply each fraud dollar by the hours it waited. It puts amount and delay on one scale: $500 waiting 10 hours counts the same as $50 waiting 100 hours.

**Cause 4 is fixable with data we already have.** The model score separates fraud inside the queue. Live purchases carry a stored score (`07_live_score_bands.sql`):

<!-- dmaic:score_bands -->
| Score band (live queue) | Queued items | Fraud | Fraud rate |
| --- | --- | --- | --- |
| below 0.05 | 61 | 0 | 0.0% |
| 0.20-alert line | 1 | 0 | 0.0% |
| at or above alert line | 31 | 27 | 87.1% |
<!-- /dmaic:score_bands -->

**Not a cause: special events.** The control chart in section 5 shows no day outside the limits. The process is stable and predictable. It is slow by design, so fixing one bad day will not help. The design must change.

## 4. Improve

### Designs compared

Each design adds one change to the one before, so the tables show what each change buys.

| Design | Change |
| --- | --- |
| A | Today: 06:00 export, two weekday analysts, oldest first |
| B | Live queue: analysts see an item as soon as it is queued |
| C | Rank the live queue by model score, highest first |
| D | Auto approve rule flagged items the model scores below a low line |
| E | Also queue purchases the model alerts on (score at or above 0.4368) that no rule flags. This is full score based routing. |
| F | E, with one weekday analyst and one weekend analyst instead of two weekday analysts |

### How the simulation works

`analysis/spendguard_dmaic/queue_sim.py` replays the queue as a discrete event simulation. It reuses the working hours, review times, and analyst accuracy from `review_sim.py`, so A is the same process that wrote the history. Three rules keep the comparison fair:

1. **Same draws.** Each item gets its review time and the analyst's decision from a random stream seeded by its transaction id. Every design sees the same item take the same minutes and get the same decision. Differences come from the design, not from luck.
2. **Out of sample.** Results count only items queued from October 23, the model's test days plus the live days. The model never trained on them. Earlier days run too, so the queue starts each design in a realistic state.
3. **Same scores as production.** The history was loaded without scores (backfill skips the scorer), so the study scores every purchase with the saved model and the shared feature code. Those scores match the scorer service on every live purchase (check below).

### Choosing the auto approve line

The line is picked on the validation days (October 15 to 22), never on the days we report. Rule: the highest line that skips at most 2% of queued fraud. Analysts already miss 10% of the fraud they see, so 2% is small next to human error.

<!-- dmaic:auto_line -->
| Line | Queue auto approved | Queued fraud skipped | Share of queued fraud |
| --- | --- | --- | --- |
| 0.005 | 45.4% | 0 | 0.0% |
| 0.01 | 55.3% | 0 | 0.0% |
| 0.02 | 58.8% | 0 | 0.0% |
| 0.03 | 61.5% | 0 | 0.0% |
| 0.05 | 62.2% | 1 | 1.1% |
| 0.075 | 62.9% | 1 | 1.1% |
| 0.1 | 62.9% | 1 | 1.1% |
| 0.15 | 63.2% | 1 | 1.1% |
| 0.2 | 63.2% | 1 | 1.1% |

Validation days 2026-10-15 to 2026-10-22: 291 queued purchases, 88 of them fraud. Chosen line: **0.2** (the highest that skips at most 2% of queued fraud).
<!-- /dmaic:auto_line -->

### Results

Speed:

<!-- dmaic:policies_speed -->
| Design | Queued | Auto approved | People median h | Fraud median h | Fraud P90 h | Fraud decided within 24h | Pending at end |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A. Today: 06:00 export, oldest first | 426 | 0 | 27.1 | 25.1 | 58.4 | 46% | 35 |
| B. Live queue, oldest first | 426 | 0 | 11.7 | 9.5 | 42.4 | 78% | 16 |
| C. Live queue, highest score first | 426 | 0 | 7.8 | 7.3 | 40.2 | 79% | 14 |
| D. C plus auto approve low scores | 426 | 293 | 6.4 | 6.7 | 40.2 | 79% | 0 |
| E. D plus model alerts (score based routing) | 498 | 293 | 5.9 | 5.9 | 52.6 | 78% | 0 |
| F. E with one weekday and one weekend analyst | 498 | 293 | 2.6 | 3.0 | 13.8 | 100% | 0 |
<!-- /dmaic:policies_speed -->

Effect and cost:

<!-- dmaic:policies_effect -->
| Design | Fraud caught | Fraud missed | Fraud $ caught | Fraud dollar hours | False flags | Review hours | Shift hours per week | Utilization |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 100 | 85 | 82% | 2,269,968 | 10 | 68.3 | 80 | 51% |
| B | 100 | 85 | 82% | 1,090,367 | 10 | 71.8 | 80 | 54% |
| C | 107 | 85 | 86% | 938,201 | 9 | 72.3 | 80 | 54% |
| D | 106 | 86 | 86% | 937,132 | 0 | 21.7 | 80 | 16% |
| E | 166 | 26 | 93% | 1,029,599 | 0 | 32.3 | 80 | 24% |
| F | 166 | 26 | 93% | 310,781 | 0 | 32.3 | 56 | 35% |
<!-- /dmaic:policies_effect -->

How to read the columns. "People median h" covers items a person reviewed (auto approvals take 0 hours and would flatter the median). "Fraud missed" counts fraud an analyst approved plus fraud that never entered the queue. "Fraud $ caught" is the share of all fraud dollars in the window that an analyst flagged. Items still pending at the end count with the hours they waited so far, so no design gains by leaving work undone. "Utilization" is review hours over paid shift hours.

What each change buys:

- **B, the live queue,** removes the export wait. It is the largest single cut and needs no model.
- **C, ranking by score,** moves fraud to the front. Fraud waits less, and slightly more fraud is decided before the data ends.
- **D, auto approve,** removes about two thirds of the queue and all 10 false flags (legitimate customers wrongly flagged). It costs one missed fraud in this window, the risk we accepted when picking the line.
- **E, model alerts,** catches 60 more fraud that no rule flags, for 10 more review hours. Its fraud P90 rises because those extra items also arrive on weekends.
- **F, a weekend shift,** fixes the weekend gap that drives the P90. The review work fits in one weekday analyst, so F pays for the weekend shift by moving a person, and still needs 24 fewer paid hours a week.

### Simulation check

<!-- dmaic:check -->
Window: 2026-10-23 to 2026-11-03. Recorded history for the same window: 426 queued, median 27.1 h, P90 67.5 h. Design A (the simulator replaying today's process) gives median 27.1 h and P90 67.6 h. Batch scores match the scorer service on 100.0% of 1998 live purchases. Model random_forest-20261031, alert line 0.4368.
<!-- /dmaic:check -->

## 5. Control

A gain that nobody watches fades. These controls hold it:

1. **Control chart.** `analysis/sql/09_control_chart.sql` is an individuals chart of the daily P90 hours to decision. Limits come from the data (center plus or minus 2.66 times the mean moving range). Today's process:

<!-- dmaic:control_chart -->
| Measure | Value |
| --- | --- |
| Days charted | 63 (2026-08-31 to 2026-11-01) |
| Center line, daily P90 hours | 38.6 |
| Upper control limit | 76.6 |
| Lower control limit | 0.7 |
| Days above the upper limit | 0 |
<!-- /dmaic:control_chart -->

   After the change, recompute the limits from the first 20 days of the new process. A day above the new upper limit means something broke, such as an analyst out or the scorer down.

2. **Live alert.** Prometheus rule `ReviewQueueOldestOver24h` (`dashboards/prometheus/alerts.yml`, tested in `alerts_test.yml`) warns when the oldest pending item has waited more than 24 hours. Under design F no fraud waited that long in the simulation. The metric comes from the Go collector (`spendguard_review_queue_oldest_seconds`), and the Grafana pipeline health dashboard already charts it. In the local demo it fires, because the synthetic items are weeks old.
3. **Program health marts.** `ph_review_queue_age`, `ph_review_resolution_daily`, and `ph_review_backlog_daily` feed the Superset operations dashboard and the weekly Excel report. The manager reviews them each week.
4. **Audit sample of auto approvals.** Send a random 2% of auto approved items to an analyst anyway. Their fraud rate measures what auto approve misses. If it rises above the validation rate, lower the line or retrain the model.
5. **Model drift.** `mart_model_monitoring` tracks daily score, alerts, and recall. Auto approve and routing depend on the score, so a drifting model is a queue risk too. Rerun `make train` and `make dmaic` after each retrain and compare.
6. **Rerun the study.** `make dmaic` rebuilds every table here in about 5 seconds. A test fails if this document and the results file disagree.

## Limitations

- The data is synthetic. The generator only uses high risk categories for fraud, so that rule shows 100% precision. Real data would be noisier.
- Review times and analyst accuracy are assumptions (docs/design/018). The comparison between designs is more reliable than any single number, because every design shares those assumptions.
- Labels arrive with the data here. A real issuer learns about fraud weeks later from chargebacks, so the auto approve audit and drift checks would lag.
- The window holds about 12 days and 426 queued items. Small changes in the fraud counts (one or two items) are within noise.
- Analysts in the simulation never get faster or slower with a shorter queue, and nobody is out sick.
