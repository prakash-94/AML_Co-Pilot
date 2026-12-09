# Stage 6C-3 rehearsal report (2026-12-09)

Status (updated after the C-090 fix, same day): the first rehearsal of B failed one Gold past-day proof (C-090); the fix (D-159) is in and **Gold was rebuilt for A and B from their saved Silver; both pass every Gold check and proof.** The rehearsals below are the first run (code `00c7b94`); the rebuild is the section at the end. The datasets are **not marked fully accepted**: the payment-count mean and median failures (and several inconclusive figures) from the statistics step are unchanged and still recorded. Nothing was changed to force a pass.

Code: commit `00c7b94`, run from a clean copy. Both rehearsals used `python -m aml_platform.rehearsal` on this computer (a stand-in, not Databricks).

| Stage | A (seconds) | B (seconds) |
|---|---|---|
| Copy input | 0.8 | 0.8 |
| Release | 8.4 | 5.9 |
| Bronze load / load again | 73.7 / 2.5 | 21.1 / 0.9 |
| Bronze checks | 1,135.8 | 807.6 |
| Silver build | 8,884.8 | 4,634.9 |
| Silver checks | 610.8 | 603.6 |
| Silver value checks | 1,861.1 | 1,856.8 |
| Silver build again | 9.5 | 9.6 |
| Gold build / again | 1,142.8 / 0.5 | 1,138.2 / 0.5 |
| Gold proofs (checks, second calculator, past-day cut-off) | 272.3 (94.7, 51.5, 124.7) | 275.5 (94.8, 55.1, 124.2) |
| Table hashes / save Gold | 141.3 / 3.3 | 140.8 / 2.6 |
| **Total** | **14,160.9 (3 h 56 min)** | **9,499.3 (2 h 38 min)** |
| Result | PASSED | FAILED (cut-off proof) |

Rows. A: Bronze 571,805, Silver 581,799, Gold 4,604,537. B: Bronze 569,368, Silver 579,362, Gold 4,615,307. Both: 27 Bronze tables, 30 Silver tables, 18 Gold tables; 0 rows in quarantine; loading or building again added nothing; every Bronze row compared with its source file; 381 Bronze, 424 Silver, 264 Silver value and 410 Gold checks passed (B: all 410 Gold checks and the second calculator passed; only the cut-off proof failed). Dataset fingerprints: A `3b5794b5a8dfc8bf1809652e00064c239f637ba530e184d9658ee95ef6434023`, B `cbc9479d3877b420829d4c5ad272f53d26d0afbf3e8c62a4a219f7bae2a34752`; both locks still verified after the run.

Resources. One CPU core at full use (the stand-in is single-threaded); peak memory 4,015 MB (A) and 4,073 MB (B), reached while hashing the tables; lowest free disk 31.5 GB (floor 10 GB); each output folder about 1.3 GB.

Silver time. Silver build is the largest stage (62% of A). It took 8,884.8 s on A and 4,634.9 s on B for data of nearly the same size, so the difference is not explained by the data; its cause was not measured (machine load during each run was not recorded). No per-unit Silver timing was recorded: **the specific Silver bottleneck is not identified.** The 4-hour limit was not hit; A finished 239 s under it, a narrow margin.

The failure on B (C-090): see DECISIONS.md C-090. A late-recorded payment linked to an earlier alert is counted in `alerted_payments_to_date` and `payments_behind_to_date` before it was recorded. The same five-link pattern exists in A but does not straddle its proof day.

## Gold rebuilt after the C-090 fix (D-159, code `2e9498e`, 2026-12-09)

What changed: a payment behind an alert is counted only from the day it was recorded, in `counterparty_profile.alerted_payments_to_date`, `alert_analytics.payments_behind_to_date` and `amount_behind_usd_to_date`, and in the independent calculator. Nothing else: no data, Bronze, Silver, limit or check. Command: `python -m aml_platform.rehearsal --data <dataset> --gold-from <first rehearsal> --out <new folder>` (run from a clean copy of `2e9498e`). The first rehearsal folders were only read.

| | A | B |
|---|---|---|
| Result | PASSED | PASSED |
| Silver tables hashing exactly as in the first run (before and after, 30 of 30) | yes | yes |
| Dataset lock still verifies | yes | yes |
| Gold tables / rows | 18 / 4,604,537 | 18 / 4,615,307 |
| Gold checks (all blocking) | 410, none failed | 410, none failed |
| Second calculator | 16 tables, 378,209 rows, none failed | 16 tables, 379,560 rows, none failed |
| Building Gold again adds nothing | yes | yes |
| Past-day proof 31 May 2026 | 42,650 rows, none failed | 43,000 rows, none failed (was 2 failures) |
| Other month ends proved (read-only) | 30 Apr 42,431; 31 Jul 44,965 rows: none failed | 30 Jun 44,499; 31 Aug 46,136 rows: none failed |
| Gold build / proofs / total (seconds) | 1,131.5 / 271.5 / 1,689.5 | 1,140.8 / 442.0 / 2,111.4 |
| Peak memory / lowest free disk | 4.0 GB / 30.2 GB | 4.0 GB / 28.9 GB |

Timings were taken while the full test suite ran on the same computer (B's proofs ran slower, 442 s against 275 s).

Why the Gold hashes changed. A: only `gold.build_log` (it records each run, so it differs on every build); every other Gold table hashes as before (`counterparty_profile` bb60b916ad14b8d3, `alert_analytics` 5c39ec8c96af20e4). B: `gold.counterparty_profile` 1da2237c30537cd2 -> 9a37c5a92aaaf4ff and `gold.alert_analytics` a4c35c40f4654ecd -> 6dc85a4344f5b275 changed (the one late-recorded payment no longer counts on 31 May), plus `gold.build_log` 4d423b9157cce213 -> 40e2eb0e693dc36d. The five late-recorded alert links of each dataset lie between a month end and no other, except B's 25 May / 2 June one, so the 31 May proof is the only month end where the old and new rules differ in these data. Fingerprints are unchanged: A `3b5794b5...6434023`, B `cbc9479d...ae2a34752`.

Tests: 2,270 passed, 0 failed, 1 third-party warning, full run on a clean copy of `2e9498e` (32 min 27 s; 2,261 before, 9 new: 3 for the fault in `test_platform_gold.py`, 6 for the Gold-again mode in `test_platform_rehearsal.py`). Ruff clean (`ruff check .` and the project command). Both of the first two new Gold tests fail on the old code.

Limitations that remain. The payment-count mean and median failures (pooled and individuals' median) and the inconclusive figures are unchanged. The past-day proof still examines one month end per build; 15 of the 18 month ends of each dataset were not proved (3 per dataset were: A 30 Apr, 31 May, 31 Jul; B 31 May, 30 Jun, 31 Aug; the earlier text said 14, which was wrong; they are proved in D-160). Gold was rebuilt by the stand-in on this computer, not Databricks; nothing here shows how Databricks behaves. Detection, scoring and the held-out evaluation were not run. The synthetic results do not show real-world performance.
