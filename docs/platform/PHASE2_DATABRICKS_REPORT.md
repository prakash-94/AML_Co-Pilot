# Phase 2 - the pilot in Databricks

**Run on 2026-11-26, approved by the owner ("Nothing is urgent. Run part B without committing", then "Fix it and run part B again.").** Pilot only: 1,000 customers, 2,000 accounts, 10,000 payments. No larger data, no Bronze tables. Code: branch `production-hardening`, commit `b177643` plus work not yet committed at the time (saved in a local commit on 2026-11-27, not pushed).
Numbers below come from the job's own summary and run log, and from read-only checks made from the laptop afterwards. **Estimates are marked.**

## 1. Runs
| # | Step | Result | Time to start | Time running |
|---|---|---|---|---|
| 1 | first | **Failed:** Spark refused the setting name `errorifexists` (C-038). Nothing but empty objects, run settings and a run record had been written | 245 s | 71 s |
| 2 | first, after a one-setting fix | Succeeded: batches 0 and 1, 8,221 rows, stopped on purpose | 255 s | 72 s |
| 3 | resume | Succeeded | 135 s | 968 s |

Databricks made one try for each run (no automatic retry). One of the 3 allowed failures was used. `STANDARD` performance mode was accepted. Serverless environment version 2: Python 3.11.10, Spark 4.2.0. No saved or scheduled job was added.

## 2. Results
| Check | Result |
|---|---|
| Same data as the laptop | **Yes**: fingerprint `bd91b055ffd131c7...` in both places. That fingerprint is made from the rows **before** Spark saves them, so by itself it did not prove what the files hold. The review of 2026-11-27 compared the files: all 30,318 rows are identical, in the same order (section 7) |
| Restart | The second run skipped finished batches 0 and 1 and wrote 2, 3 and 4 (22,097 rows); 30,318 rows in all |
| Core checks in Spark SQL (types, required values, unique ids, links, CHECK rules, row counts) | **358 run, 0 failed** |
| Spark SQL against the SQLite checker, same rules | **No disagreement** |
| Full checker (run inside the job) | 399 of 399 rules; separation 4 of 4; 144 of 144 stories on listed payments; 1 shortcut test outside its limit (same as the laptop; informational at this size) |
| Answer-key rows loaded | scenario 144, scenario_entity 569, scenario_record 1,715 |
| Result tables | pipeline_run 4, data_quality_result 403, leakage_check 35 |
| Input volume (checked from the laptop) | Exactly the 25 feed folders; 86 data files; no answer-like or private file among 344 files (the rest are Spark's own marker files) |
| Private volume | 5 receipts, run settings, report, 12 answer files |
| Access | No grants listed on the new catalog or its `eval` and `landing` schemas beyond ownership. **Whether other identities are refused is still untested** (none exist yet) |
| Existing setup (before and after) | Same other catalogs; the old project's 10 tables and views with unchanged update times; the same 11 jobs; the 3 old jobs' settings unchanged. Supabase and Salesforce: not connected to |

The job also wrote a full validation report to `aml_platform_dev.eval.generator_files/reports/databricks_report.md`. It has not been downloaded.

## 3. Storage, time and compute
| Measure | Value |
|---|---|
| Input files | 1,690,852 bytes in the job's count; 1,680,197 bytes of data files (laptop: 1,762,025) |
| Answer files / receipts | 91,494 / 26,014 bytes |
| Six tables, current data | 52,687 bytes |
| Writing one batch of 250 customers | **28.6 to 31.7 s** (reference batch: 14.1 s). The laptop took 0.7 to 0.8 s per batch in its latest run |
| Writing all batches | 46.4 s in run 2 plus 91.8 s in run 3 |
| Rest of run 3 (loading tables, 358 Spark checks, full checker, measuring) | about 14 minutes (968 s minus 92 s); not timed separately |
| **Compute units used** (usage table, read 2026-11-27 with one query) | **0.93 DBU** for the three runs: failed 0.07, first 0.10, resume 0.76. Job compute only, as recorded then; Databricks can add records later |
| Memory in Databricks | Not measured |

SQL warehouse use in the same days belongs to the whole workspace and cannot be tied to the pilot by this query. The daily quota's size is not published, so the share of it is unknown.

## 4. What this means for 20 million payments
**As built, the Databricks generator is too slow to reach the full size.** Estimate: 4,000 batches at about 30 s each is about **33 hours** of writing, before any checking. A single run is also limited to 30 minutes by the start script, the daily quota is shared and unpublished, and full-size batches hold twice the payments. The estimate assumes the time per batch stays the same; it was not measured at any larger size.

Likely cause, **not measured:** each batch makes about 20 separate small Spark writes. The same code writes a batch on the laptop in under a second.

Checking has the same problem: about 14 minutes for the pilot, and the full checker holds all data in memory.

Storage is not the obstacle: input files at full size remain an estimated 2.5 to 2.8 GB.

### Options to measure before any larger size (none built; the owner chooses)
| Option | Idea | Main doubt |
|---|---|---|
| A | Collect many customer batches into fewer, larger Spark writes | Restart then works in bigger pieces; speed-up unmeasured |
| B | Let Spark run batches in parallel (`mapInPandas`) | Untested on Free Edition; more complex |
| C | In the job, write files directly with the Python library, without Spark | Weakens "use PySpark DataFrames"; volume speed unmeasured |
| D | Generate on the laptop (drive C:) and upload the input files | Upload speed and storage limits untested |

Recommendation: measure A first at the pilot size (it changes the least), compare the time per row, and only then plan S0 and S1. Every size above the pilot needs approval.

## 5. Phase 2 requirements now
| Requirement | State |
|---|---|
| PySpark DataFrame APIs and Spark SQL; no RDD | Done for writing, core checks and loading. Pipeline, story and leak checks still use SQLite |
| Supported workspace storage; do not overwrite | Done: Unity Catalog volumes and Delta tables; nothing replaced |
| Configurable sizes, seeds, batches, checkpoints, safe restart | Done; restart shown in Databricks |
| Do not load all records into memory | Done for generation; **not** for the full checker |
| Pilot in Databricks, with validation | Done |
| Execution time and storage | Measured |
| Resource utilization | Job compute units measured (section 3); memory not measured |
| Scaling assessment | Updated above; the full-size approach **needs a change** |
| Independent review of the Databricks part | **Done 2026-11-27** (section 7). **Accepted by the owner** |

## 6. Left in Databricks
Catalog `aml_platform_dev` with schemas `landing`, `eval`, `monitoring` (and Databricks' `default`), two volumes with the pilot's files, six tables, the uploaded code folders under the owner's workspace folder, and three run records. Nothing was deleted. Removing any of it needs the owner's approval.

## 7. Independent review (2026-11-27)
No Databricks run was started and nothing in Databricks was changed. Live checks only read (lists, file contents, settings); they used no compute.

### Confirmed on the real workspace
| Check | Result |
|---|---|
| File contents | 98 data files, 30,318 rows: **every value equals the laptop's, same row order** |
| Files since writing | All 98 match the fingerprints in the 5 receipts; none missing or unlisted |
| Input volume | Exactly the 25 feed folders; no answer-like or private file |
| Objects and access | 6 tables, no Bronze, Silver or Gold; no grants listed beyond ownership; no saved job added; no run active |
| Old setup | One change since the snapshot: 4 reporting views have newer update times. Cause: the old app's **own daily job** `aml-refresh-reports` (07:00 UTC, about 6 hours after the pilot; 24 hours after the previous update) |

### Findings
| # | Severity | Finding (reproduced before the fix) | Now |
|---|---|---|---|
| 1 | High | A run that could not be followed, so might still be running, did not stop a second run. Both could write the same folders | Fixed: it blocks (D-071) |
| 2 | High | A finished job whose checks **all failed** was recorded as `succeeded`, exit code 0 | Fixed: `checks_failed` |
| 3 | High | A finished job that returned **no results** was recorded as `succeeded` | Fixed: `unverified` |
| 4 | Medium | If the answer to the start request was lost, the launcher crashed and recorded nothing, although a run might exist | Fixed: recorded before asking |
| 5 | Low | If the log could not be read after a run, the launcher stopped with an error and lost the result | Fixed |
| 6 | Medium | A quota error named only in the task's error text was recorded as an ordinary failure, which allows more runs | Fixed |
| 7 | Low | A failed run could print the user's e-mail address from Databricks' error text | Fixed: addresses are hidden |
| 8 | Medium | Spark saving a **different value** went unnoticed: only row counts were compared | Fixed: files are read back and compared (D-072) |
| 9 | High (breaks a hard rule) | `monitoring`, which detection may read, received 37 results about the answer tables (with their row counts) and 4 tests that search for answers | Fixed in code (D-070). **The live table still holds them** |
| 10 | High (breaks a hard rule) | The run records in `monitoring` counted all rows: minus the input rows, that is exactly the **2,428** answer-key rows | Fixed in code (D-070). **The live table still holds them** |
| 11 | Low | Documents still said the Databricks parts were not built or not run (architecture diagram, status file, D-066 to D-069) | Fixed |

Findings 1 to 6 and 8 did not happen in the three real runs. Whether the failed run's printed error included an address (finding 7) was not checked. Findings 9 and 10 did happen: no detection software or identity exists yet, so nothing has read those rows.

### Validation
| Check | Result |
|---|---|
| Full test suite | **812 passed**, 1 warning (a library deprecation notice): 786 before, 26 new, none removed |
| Lint | `ruff check .` passes |
| Planted bugs (each fix removed in a throwaway copy) | First 16 of 17 caught; after strengthening one test, **17 of 17** |
| Stricter success rules on the real run records | Both successful runs are accepted (no false alarm) |
| Crash during writing, pretend Spark, 8 points | Restart gave the same data and clean files in 8 of 8 |
| Half-written receipt / run settings | Batch rewritten / run stops, nothing written |
| Crash after loading tables, then resume | Answer rows not loaded twice |
| Core check count | 325 table rules + 30 type checks + 3 row counts = 358 |
| New local sample (the old folder is kept as `local_data/pilot_p0_before_review`) | Same fingerprint; 399 of 399 rules; 362 results under `monitoring`, 41 private; run record 27,890 input rows |
| Secrets and personal details | A text-pattern search of the new platform's code, tests and documents found no match. Values from `.env` were **not** compared (`.env` is never opened by a check) |

### Not fixed or not proven
| # | Open point | Needed |
|---|---|---|
| O1 | The Spark SQL checks have only ever been seen **passing** in real Spark. The tests use a pretend Spark, so no real Spark check has been seen to fail | In the next approved run, feed them a deliberately bad row and require a failure |
| O2 | The three answer-key tables are compared with their files by row count only | A content comparison query (uses compute) |
| O3 | The live `monitoring` tables hold the rows of findings 9 and 10 | **Decided 2026-11-27:** this data is kept and **left unused**; nothing is deleted. The next run must start in a new, separate place (D-073) |
| O4 | Compute units used by the runs | **Closed 2026-11-27:** measured (section 3) |
| O5 | Speed (section 4) | A measured design change |
| O6 | **The fixed code has never run in Databricks.** The read-back adds file reads to every write; its effect on time is unmeasured | The next approved run |
| O7 | The next run needs a new place: this catalog's data records the older generator code, so the generator refuses to continue it, and the launcher's record says both steps are done. Both refusals are safe | Decide the place in the next plan |
| O8 | Access rules are untested: no other identities exist | Phase 3 |
| O9 | The run record is a local file; deleting it resets the limits | Accepted for the pilot (D-069) |
| O10 | The old app's daily 07:00 UTC job shares the daily quota | Keep in mind when planning runs |

**2026-11-27: the owner accepted this review** ("I accept the review. Keep the old data unused, check the computing use, and commit without pushing."), with the open points above still open. This does not start a new run, a larger size or Phase 3.
