# Stage 6C-3 rehearsal report (2026-12-09)

Status: **gate G3 NOT met.** Dataset A passed every rehearsal check. Dataset B passed every check except one Gold past-day proof (C-090). Nothing was changed to force a pass. The datasets are not marked fully accepted: the payment-count mean and median failures (and several inconclusive figures) from the statistics step are unchanged.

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
