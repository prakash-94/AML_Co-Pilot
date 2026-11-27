# Phase 2, step 2 - plan for running the pilot in Databricks

**Status (2026-11-26): DONE for the pilot. Attempt 1 failed (below); after a one-setting fix the owner approved, both steps succeeded. Results: [PHASE2_DATABRICKS_REPORT.md](PHASE2_DATABRICKS_REPORT.md).** It refines steps 4 to 8 of [PHASE2_PLAN.md](PHASE2_PLAN.md). Facts about the workspace come from the read-only inspection earlier that day (PHASE2_PLAN.md sections 1 and 2) and must be checked again before the run.

## Goal
Run the **same** pilot (1,000 customers, 2,000 accounts, 10,000 payments, same seed) in Databricks, check it, measure it, and stop. No larger data. No Bronze tables (Phase 3).

## Flow
```mermaid
flowchart LR
    PC["1 This computer: upload code, start one run"] --> JOB["2 Serverless job: one batch of 250 customers at a time"]
    JOB --> LAND[("3a volume aml_platform_dev.landing.files: 25 feeds")]
    JOB --> ANS[("3b volume in eval: answer files, receipts, run settings")]
    ANS --> TAB[("eval Delta tables: answer key")]
    LAND --> CHK["4 Checks: Spark SQL plus the current checker"]
    TAB --> CHK
    ANS --> CHK
    CHK --> RES[("5 monitoring tables and eval leak results")]
    RES --> REP["6 Report on this computer"]
    REP --> STOP["7 Stop for review"]
```

## Two approvals
| Gate | You approve | Uses Databricks? |
|---|---|---|
| A | This plan: write and test the Databricks code on this computer | **No** |
| B | The run, after seeing the Gate A results and confirming that nothing urgent shares the daily limit | **Yes** |

## Part A - on this computer (after Gate A)
| # | Work | Why |
|---|---|---|
| A1 | Write batches with **PySpark DataFrames** (the same Python builds each batch; Spark saves it as Parquet, one folder per feed and batch) | Required by the Phase 2 instruction |
| A2 | Give the generator **two output places**: input files, and a separate place for answer files and receipts | Receipts list how many answer rows each batch has. Under the approved permissions, detection may write to `monitoring`, so receipts belong in `eval`, which it cannot reach |
| A3 | Write core checks in **Spark SQL**: row counts, unique ids, links, required values and every CHECK rule from the model | Required by the instruction. The other checks run with the current checker, which is enough at pilot size only |
| A4 | A start script: uploads the code to its own workspace folder and submits **one-time** serverless runs. It reads the token from `.env` without printing it | No saved job, no schedule. The existing `databricks.yml` is not deployed |
| A5 | Tests with a stand-in for Spark, and all existing tests | This computer has no Spark, so **the Spark code is first truly tested in Databricks.** Expect that a first run may fail |

### Part A results
| Item | Result |
|---|---|
| A1 Spark writer | `aml_platform/cloud/spark_sink.py` |
| A2 Two storage places | `Layout` in `aml_platform/generator/storage.py`. Private files go to volume `aml_platform_dev.eval.generator_files` |
| A3 Spark SQL checks | `aml_platform/cloud/spark_checks.py`; the table-rule queries are the same text this computer runs (`quality/sql_rules.py`) |
| A4 Start script | `aml_platform/cloud/launch.py` and `job.py`. Does nothing in Databricks without `--yes-use-databricks` |
| A5 Tests | 41 new tests with a pretend Spark and a pretend Databricks; 784 in all pass. Of 12 safety bugs planted in a copy, the first tests caught 10; after fixing them, all 12 |
| Same data as before | Yes, after the changes: `bd91b055ffd131c7` |

**Found while preparing (from public documentation, not from the workspace):**
- Serverless jobs [retry failed tasks by default](https://docs.databricks.com/aws/en/jobs/run-serverless-jobs). The run request turns this off (`disable_auto_optimization`, `max_retries` 0).
- The cheaper `STANDARD` performance mode is listed for one-time runs on the [performance-mode page](https://docs.databricks.com/gcp/en/compute/serverless/performance-modes), while release notes say it is not supported. The script asks for it; if Databricks refuses the request, use `--performance optimized`.
- Volumes are not documented as supporting an atomic rename, so the code does not rely on it there.

**Not proven, and first tested by the run:** that real Spark accepts the writer and the typed views; the SQL that creates objects; whether the job can import the uploaded code; whether the run's log returns the summary; whether volumes allow the file operations used; whether this account may create a catalog. The cause of the old job's Spark start-up failure is still unknown; the new job gets Spark a different way.

## Run attempt 1 (step `first`): failed
| Item | Result |
|---|---|
| Failure | `[UNSUPPORTED_OPERATION] errorifexists is not supported.` at the first Spark write (`cloud/spark_sink.py`) |
| Cause | The serverless Spark (Spark Connect) in this workspace refuses the mode name `errorifexists`. Databricks' documentation lists both `error` and `errorifexists` as names for "never replace" |
| Why tests missed it | The pretend Spark was written to accept, and then to require, exactly the word real Spark refuses |
| Time | About 245 s to start, 71 s running. One attempt: no automatic retry. `STANDARD` mode was accepted. Compute units: not looked up yet |
| **Shown to work** | Pre-check; upload of 34 files; the job imports the uploaded code; catalog creation (so D-046 option 1 holds); 3 schemas; 2 volumes; 6 tables with their CHECK rules; writing ordinary files into a volume; the run record; the log and error are returned to the laptop |
| Created and kept | Catalog `aml_platform_dev` (with this code's label), schemas `landing`, `eval`, `monitoring` (and Databricks' own `default`), volumes `landing.files` (empty) and `eval.generator_files` (run settings and one FAILED run record), 6 empty tables, the uploaded code folder |
| Existing setup | A read-only before/after comparison shows the same other catalogs, the same 10 tables and views of the old project (unchanged update times), the same 11 jobs and the same settings for the 3 old jobs |
| Attempts used | 1 failed of 3 allowed |
| Fix, applied after approval | Use the mode name `error` (same meaning), make the pretend Spark refuse any other name, rerun the tests, then repeat step `first`. The stored run settings stay valid because the cloud code is not part of the data's code fingerprint |

## Part B - in Databricks (after Gate B)
| # | Step | Stop if |
|---|---|---|
| B1 | Read-only recheck: nothing named `aml_platform_*` exists | Something exists: ask, never overwrite |
| B2 | **Proof step:** create catalog `aml_platform_dev` | Refused: stop and ask (fallback is D-046 option 2, a changed design) |
| B3 | Create schemas `landing`, `eval`, `monitoring`; volume `landing.files`; one volume in `eval`; tables `eval.scenario`, `eval.scenario_entity`, `eval.scenario_record`, `eval.leakage_check`, `monitoring.pipeline_run`, `monitoring.data_quality_result` | An error: stop |
| B4 | Run 1: stop on purpose after 2 batches | Quota error: stop |
| B5 | Run 2: resume. This is the restart test and completes the pilot | Quota error: stop |
| B6 | Compare the data fingerprint with this computer's (now `bd91b055ffd131c7`; the script reads it from the local sample) | Different: report it and find why before trusting the data. Another Python version is an untested possibility |
| B7 | Checks; measure run time, file and table bytes, and compute use | |

**Limit:** at most **3 failed run attempts**, then stop and report. No automatic retries.

**Created in Databricks:** the objects in B2 and B3, the uploaded code folder and the run records. Nothing is deleted. If a run fails part way, what it made stays until the owner approves removing it.

**Not touched:** the `workspace` catalog, existing jobs, schedules and app, Supabase, Salesforce, GitHub.

## What the report will say
Rows and checks; whether the data matches this computer's; restart result; measured run time and storage; compute use if the billing table has it yet (it can arrive late; memory may not be available); errors; a revised full-size estimate; and what is still unproven.

## What this step will NOT prove
- That 20 million payments fit within Free Edition. One tiny run cannot show that.
- That other software identities are kept out of `eval`: those identities come in Phase 3, and this run uses the owner's admin sign-in.
- That the full checker works at full size.

## Risks
| Risk | Handling |
|---|---|
| The daily quota is shared with other work, has no published number, and compute stops when it is exceeded | Gate B asks first; two short runs; attempt limit |
| Catalog creation refused | Stop and ask |
| File operations the writer relies on may behave differently on volumes | First seen in B4; fix on this computer, within the attempt limit |
| Different data than on this computer | Reported, not hidden |
