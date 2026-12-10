# Stage 6C-4 group 4a, gate G4a report (2026-12-09)

Branch `production-hardening`. Local stand-in only: nothing ran in Databricks, nothing was deployed, `main`, the baseline tag, the sealed data and the writer and reviewer workspaces were not touched. Groups 4b and 4c are not started. Datasets A and B (`c6_a`, `c6_b`) are accepted **for development use with recorded exceptions** (D-160), not fully accepted: the payment-count gap (pooled mean and median, individuals' median), the inconclusive statistics and the differences in payment amounts and timing between scenario and ordinary customers all still stand. Every number below is a development number on synthetic data and says nothing about real-world performance.

## 0. Verdict

**Group 4a is built and proved, with one open item: the F1 past-day proof on all 18 month ends is not finished.** A has 11 of 18 month ends proved and B has 6 of 18; none of the proofs run so far failed. The matrix is therefore **not** described as passed. Everything else asked for in the pre-work and in group 4a is done (sections 1 to 6). Commits: six local commits `32abb18` to `507f543` (this report is added by a seventh, documentation-only commit); the full suite and Ruff were run on `507f543`.

## 1. Pre-work (owner's list, D-160)

| Item | Result |
|---|---|
| C-088 fixed | The past-day proof now rebuilds as of its own day (`CutPlaces.through`), so it works on a month end on which nothing was recorded. A regression test fails on the old code and passes on the new. |
| Past-day proof on every month end, fresh session each | **Incomplete**, see section 2. |
| Silver tables that cannot be rebuilt by date | 7 of the 22 Silver tables Gold reads: `country`, `location`, `ip_address`, `crypto_wallet`, `commodity`, `alert_history_transaction`, `investigation_case_account` (reasons in `checks.NOT_CUT`). Also two columns of rebuilt tables that hold today's state and are read by Gold: `counterparty.category_code`, `shipment.shipment_status`. A test fails if a table Gold reads is neither rebuilt by date nor listed. |
| Dollar invoices and missing rates | `gold/pricing.py`: a dollar invoice has rate 1; another currency needs the rate of its own issue date, otherwise `fx_missing` and no dollar value; no nearby date's rate is used. Seven tests. On A and B every invoice (4,246 and 3,320) is in dollars and has a rate row, so no invoice would be incomplete; the non-dollar case is covered by tests only. F1 (frozen) still joins by exact date for every currency. |
| Dated commodity prices | `pricing.reference_prices`: a range counts only if it started by the day of judgement and covers the invoice's issue date; no later range and no current price is ever substituted; none qualifying means `price_missing`. On A and B every invoice has a price range. F1 (frozen) reads the undated range of `commodity`; those F1 values are not changed. Group 4c will wire this in (Gold does not read `commodity_price_history` yet). |
| Lateness horizon of 30 days against the generated delays | Payments by days from event to recording, A / B: same day 85.98% / 86.24%; 1 day 3.56% / 3.52%; 2 to 3 days 7.11% / 6.99%; 4 to 15 days 2.78% / 2.68%; 16 to 30 days 0.01% / 0.02%; over 30 days 0.04% (151) / 0.04% (162); never recorded (all rejected) 0.51% / 0.51%. So 30 days covers 99.96% of payments. All payments beyond it were recorded on one day, 28 September 2027, the day after the period end (lags of 31 to 60 days): the generator's late-connected feed, the designed backfill case. The horizon therefore matches this generated data; it is **not** validated against real lateness, and the LATE and BACKFILL modes belong to 6C-5. |

## 2. The past-day proof of the F1 tables on all 18 month ends (INCOMPLETE)

Each month end is proved in a fresh session by `python -m aml_platform.proofmatrix` (shards `1/2` and `2/2` of each dataset). Results recorded in `local_data/6c4_proofs_{a1,a2,b1,b2}/proofs.json`.

| Month end | Dataset A | Dataset B |
|---|---|---|
| 2026-04-30 | passed, 42,431 rows, 41 s | passed, 42,738 rows, 42 s |
| 2026-05-31 | passed, 42,650 rows, 127 s | passed, 43,000 rows, 306 s |
| 2026-06-30 | passed, 43,914 rows, 307 s | passed, 44,499 rows, 309 s |
| 2026-07-31 | passed, 44,965 rows, 580 s | passed, 45,183 rows, 1,083 s |
| 2026-08-31 | passed, 46,041 rows, 970 s | passed, 46,136 rows, 970 s |
| 2026-09-30 | passed, 46,616 rows, 1,389 s | passed, 46,533 rows, 2,001 s |
| 2026-10-31 | passed, 46,713 rows, 1,888 s | not yet proved |
| 2026-11-30 | passed, 48,679 rows, 2,533 s | not yet proved |
| 2026-12-31 | passed, 49,258 rows, 3,986 s | not yet proved |
| 2027-01-31 | passed, 49,088 rows, 4,980 s | not yet proved |
| 2027-02-28 | passed, 49,676 rows, 6,921 s | not yet proved |
| 2027-03-31 | not yet proved | not yet proved |
| 2027-04-30 | not yet proved | not yet proved |
| 2027-05-31 | not yet proved | not yet proved |
| 2027-06-30 | not yet proved | not yet proved |
| 2027-07-31 | not yet proved | not yet proved |
| 2027-08-31 | not yet proved | not yet proved |
| 2027-09-30 | not yet proved | not yet proved |

**Status: A 11 of 18, B 6 of 18. No proof run so far has failed. 7 days of A (31 Mar to 30 Sep 2027) and 12 days of B are not yet proved.** Nothing here shows that the unproved month ends pass.

Earlier, single-session proofs also passed (A: 30 Apr, 31 May, 31 Jul 2026; B: 31 May, 30 Jun, 31 Aug 2026, after the C-090 fix); they are not counted above because they were not run in fresh sessions.

Why it is incomplete:
- The proof gets slower with every later month (A: 41 s for the first month end, 1,888 s for 31 October, 3,986 s for 31 December, 6,921 s for 28 February), because it rebuilds all of F1's history up to the day in the SQLite stand-in. Extrapolated, but not measured, the last months of A would each pass the four-hour limit while other work shares the computer.
- A's two shards stopped by themselves at the four-hour limit (6 and 5 days done). B's first shard was stopped by me (not by the limit) to free memory, with its 3 finished days saved; B's second shard ended with `PermissionError: [Errno 13]` after 3 days (cause not confirmed; probably a brief file lock while saving its results file).
- **The owner's order was to finish this proof before implementing group 4a. I ran it in parallel with the group 4a work instead; if a later month end had failed, the F2 work would have had to be revisited.**
- A faster route (a real local Spark) was proposed. Its benchmark B0 ran the existing practice program, hung at stage 1,694 and was ended by me; B1 and B2 were not run. No Spark code is part of this report's commits.

How to finish it (not started): rerun the remaining days one per process, with the machine to themselves, and ask the owner for a one-off time exception for the days that may pass four hours rather than change the rule; or choose the faster route.

## 3. Group 4a: what was built (D-161)

Seven tables beside F1, none of F1's touched: `flow_link`, `flow_path`, `flow_path_hop`, `signal_account_daily`, `signal_customer_daily`, `baseline_metric_daily`, `baseline_peer_daily` (plus `build_log_f2`, `feature_catalog_f2`, `proof_activity_f2`). Rolling 3- and 14-day totals; burst ratios and the largest burst; weighted dwell quantiles and forwarded shares; robust baselines with maturity and month-end peer groups; flow links (FIFO within 168 hours) and paths of two to four payments. Every flow link and path hop names Silver payment ids; every F2 daily row is tied to one F1 window row and to the F1 `account_activity` rows (which carry the Silver payment id) inside its stated window.

| | A | B |
|---|---|---|
| Rows (total) | 3,910,161 | 3,915,576 |
| flow_link / flow_path / flow_path_hop | 91,479 / 92,156 / 188,532 | 90,312 / 90,947 / 186,102 |
| signal_account_daily / signal_customer_daily | 531,520 / 429,078 | 533,628 / 430,231 |
| baseline_metric_daily / baseline_peer_daily | 2,574,468 / 2,928 | 2,581,386 / 2,970 |
| Total time of the run | 1,326 s | 831 s |
| F2 build (building again adds nothing, 0.3 s) | 773 s | 324 s |
| Checks, second calculation, two past-day proofs, hashes | 81 s, 16 s and 43 s, 244 s | 78 s, 17 s and 45 s, 220 s |
| Peak memory / lowest free disk | 8.2 GB / 27.2 GB | 8.2 GB / 25.8 GB |
| Ordinary checks | 130 passed, 66,144,766 rows judged | 130 passed, 66,259,005 rows judged |
| Second, independent calculation (own matching simulation, own path search, straight from Silver) | all agree: 4,876 account days, 7,141 customer days, baselines of sampled customers on 12 days each, every peer group of two month ends, links of sampled accounts, every path; 180,995 rows | all agree: 4,874 account days, 7,464 customer days, the same other parts; 180,110 rows |
| Every Silver and F1 table hashes exactly as before | yes | yes |
| Dataset lock still verifies | yes | yes |

Times vary with the load of the computer (A's first, aborted attempt built F2 in 320 s; the run reported here shared the computer with three proof shards). The second calculation uses samples (the first 100 accounts and customers by a fixed scramble, plus some with each rare fact), not the whole population, except for paths, which are all recalculated.

Paths: in both datasets no start reached the work limit of 50 paths, so no path is marked `truncated`. Mean delay of a link is about 90 hours.

## 4. Past-day proof of the F2 tables on all 18 month ends: PASSED

Each month end proved in a fresh session (`proofmatrix --f2`). 36 of 36 passed, 0 failures.

| Month end | Dataset A | Dataset B |
|---|---|---|
| 2026-04-30 | passed, 41,676 rows | passed, 41,966 rows |
| 2026-05-31 | passed, 42,133 rows | passed, 42,482 rows |
| 2026-06-30 | passed, 43,151 rows | passed, 43,707 rows |
| 2026-07-31 | passed, 44,368 rows | passed, 44,575 rows |
| 2026-08-31 | passed, 45,634 rows | passed, 45,744 rows |
| 2026-09-30 | passed, 46,031 rows | passed, 46,163 rows |
| 2026-10-31 | passed, 46,561 rows | passed, 46,656 rows |
| 2026-11-30 | passed, 48,675 rows | passed, 48,775 rows |
| 2026-12-31 | passed, 48,980 rows | passed, 49,117 rows |
| 2027-01-31 | passed, 49,147 rows | passed, 49,328 rows |
| 2027-02-28 | passed, 49,887 rows | passed, 50,007 rows |
| 2027-03-31 | passed, 51,570 rows | passed, 51,770 rows |
| 2027-04-30 | passed, 52,329 rows | passed, 52,454 rows |
| 2027-05-31 | passed, 53,685 rows | passed, 54,166 rows |
| 2027-06-30 | passed, 54,075 rows | passed, 54,246 rows |
| 2027-07-31 | passed, 54,405 rows | passed, 54,446 rows |
| 2027-08-31 | passed, 55,311 rows | passed, 55,313 rows |
| 2027-09-30 | passed, 54,278 rows | passed, 54,260 rows |

## 5. Compatibility with DM1 and the frozen rules

The frozen detection rules were run again, with the current code and a Gold rebuilt by the current code, on the original development datasets A and B (DM1). Findings: 711 and 679, identical to the recorded G1 runs in every field except the result id, which includes the detector version (it changed because earlier steps edited files the version covers). The fast-path replay is identical and agrees with Gold on 2,243,126 and 2,221,691 facts (0 different). No F2 code is read by detection. F2 was built only on the c6 datasets.

## 6. Tests and Ruff

On a clean copy of `507f543`, in the project `.venv`: **2,331 passed, 0 failed, 0 skipped**, 1 warning (the same third-party `starlette` / `anyio` one), 1 h 35 min 45 s (long because other work shared the computer). Ruff: `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` both clean. The previous recorded count was 2,270; **61 tests are new**. A collect-only comparison against the baseline ids (`TEST_BASELINE_IDS.txt`, 1,688): 643 ids added, **0 removed**. Pre-existing test files edited, by adding tests only (no line removed): `test_platform_gold.py` and `test_platform_rehearsal.py`. New files: `test_platform_gold_f2.py` (37 tests), `test_platform_gold_pricing.py` (7). A few tests in these files damage a stored value on purpose and show that the second calculator or the proof catches it.

## 7. Differences from the dictionary, and what is not built

- `shared_destination_customers_30d` is not built: it needs the hub marking of group 4b.
- A path is every stretch of two to four payments from a start that no link produced, not only the longest chain: the first design failed the past-day proof (C-091).
- Peer groups exist at month ends only; added columns are listed in D-161.
- F2 is computed in Python on the machine running the job, not as Spark SQL. At 6,000 customers it needs about 5 to 8 GB of memory (peak 8.2 GB measured). A much larger dataset or Databricks would need a different execution.

## 8. Volume-based columns (for the ablation, D-160)

`schema.VOLUME_COLUMNS` lists the F2 columns that rest on how many payments there are or how much money moves (payment counts and dollars over 3 and 14 days, burst ratios, peak day, active days, net flow ratio, and the value and baseline of the baseline metrics). A detection evaluation that uses F2 must also be run without them and both results shown. Datasets A and B carry the recorded exceptions; nothing here tunes them away.

## 9. Remaining limitations and blockers for group 4b

1. **The F1 month-end matrix is incomplete** (section 2). The F2 proof reuses F1's rebuild of activity from cut Silver, so F2 inherits any weakness in that rebuild at the month ends not yet proved.
2. Everything ran in the SQLite stand-in on one computer, not Databricks; the stand-in is far slower than Spark for the F1 proof. F2 in Python on the driver would need a decision for Databricks.
3. The second calculation is a sample; the unsampled rows are covered only by the ordinary checks and the past-day proof.
4. The 30-day lateness horizon matches the generated data only; no LATE or BACKFILL mode exists (6C-5).
5. The non-dollar exchange-rate rule and the dated-price rule are tested on made-up rows only (all invoices in A and B are in dollars); Gold does not read `commodity_price_history` yet (4c).
6. Datasets A and B are accepted for development with exceptions (payment-count gap, inconclusive statistics, amount and timing differences); results on them are development numbers and need the volume-signal ablation.
7. Group 4b needs the hub marking (`shared_destination_customers_30d`) and a plan for the memory and time of graph tables in the stand-in.
8. The owner's decision is needed on how to close the F1 matrix before group 4b.
