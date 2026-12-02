# Phase 3 plan: the Bronze layer

**Status: Bronze ran in Databricks, was independently reviewed, and the value check passed there on 2026-11-29 UTC (section 12), which closes finding F1. **The owner accepted Phase 3 on 2026-12-01** (findings F2 to F7 stay open). Silver is Phase 4: see docs/platform/PHASE4_SILVER_PLAN.md.** The owner accepted step A and approved both runs of step B on 2026-11-28.

## 1. What Bronze is, and how Silver differs
A **table** is a grid of rows. **Ingest** means load into tables. **Metadata** is information about a row, such as which file it came from.

| | Bronze (this phase) | Silver (later, not started) |
|---|---|---|
| Question it answers | What exactly arrived, from where, and when? | What can we trust and use? |
| Values | As received, all text | Converted to numbers, dates and times |
| Bad rows | Kept and labelled | Set aside with the reason |
| Repeated rows in the source | Kept | Removed |
| The same file loaded twice | Prevented | Not applicable |
| Links between tables | Counted and reported | Enforced |
| Personal data | As received (restricted) | Protected: moved or replaced by tokens |

## 2. What was found in Databricks (read-only, 2026-11-29 03:40 UTC; no compute used)
| Item | Found |
|---|---|
| Catalog | `aml_platform_dev3_normal`: managed, owned by the signed-in owner, has this project's mark |
| Schemas | `default`, `eval`, `landing`, `monitoring`. **No `bronze`, no `audit`** |
| Permissions | No grants beyond ownership. The owner can create schemas by owning the catalog (not yet tried for `bronze`). 2 software identities exist in the workspace |
| Storage | Managed volume `landing.files`: 65 data files, 12,208,586 bytes with 195 small Spark marker files, which the loader must ignore |
| Input check | All 25 of 25 feeds, **240,363 rows**, every file has exactly the contract's columns, all text |
| Activity | 11 saved jobs, no active run |
| Metadata names | No source column is named like any metadata column below |

## 3. Choices that need approval
| # | Choice | Recommended | Why, and what we give up |
|---|---|---|---|
| A | Metadata column names. The Phase 1 design says `_batch_id`, `_source_system`, `_source_file`, `_ingested_at`, `_record_hash`, `_rescued_data` | **The owner's names:** `batch_id`, `source_system`, `source_file`, `ingestion_timestamp`, `ingestion_status`; plus `record_hash` and `rescued_data` from the design. Defined in the Bronze code | Follows the newest instruction. **`docs/design/model_spec.py` is NOT edited:** editing it would stop the 6,000-customer data from accepting new parts. Give up: the generated dictionary keeps the old names, with a note |
| B | How Bronze learns which files passed the checks | **A release list:** a small publishing step, on the data-maker's side, reads the private approval records and writes each approved part's input file names, row counts and fingerprints to a new volume, `landing.releases`. It holds nothing about answers | Bronze never reads `eval`. Gives an expected row count and exposes changed files. Give up: one more step |
| C | Loading method | **Our own small loader:** for each table, one `INSERT` of the released files that are not in the table yet | Every step is visible and testable on a laptop. Give up: not Databricks' built-in Auto Loader or `COPY INTO`, which are widely known and also skip loaded files. Two loads running at the same moment could load twice, so only one may run (the start script enforces its own runs only) |
| D | Proving bad-data handling in real Databricks (the real input is clean) | **A separate practice area**, `bronze_test`: tiny deliberately broken files loaded by the same code into practice tables | Proves failures are caught without touching real data or changing the generator. Give up: extra objects that are kept |

Also proposed: **`bronze` and `audit` schemas in `aml_platform_dev3_normal`** (the design's catalog name, `aml_platform_dev`, is retired), and one new table `monitoring.ingest_error` (file, reason, time), which the design does not have.

## 4. How loading works
- **25 tables**, `bronze.<feed>_raw`: the feed's columns as text, plus the seven metadata columns.
- `batch_id` names one load of one feed; `record_hash` is a fingerprint of the source values.
- `ingestion_status` per row: `OK`, `MISSING_REQUIRED` (a value the design requires is empty) or `SCHEMA_MISMATCH` (a column was missing or unexpected; unexpected values are kept in `rescued_data`). **No readable row is dropped.**
- A file that cannot be read, or whose size, fingerprint or row count differs from the release list, is **not loaded**. It is recorded in `monitoring.ingest_batch` as `FAILED` and in `monitoring.ingest_error`. A failed or missing file can never be reported as success.
- **Repeat safety:** a file already in the table is skipped. If a load stops part way, running it again finishes it. Tables are append-only: nothing is updated, deleted or overwritten.
- **Records:** `monitoring.ingest_batch` (rows received and loaded per feed), `monitoring.pipeline_run` (layer `BRONZE`), `monitoring.data_quality_result` (the checks below), `audit.platform_event` (append-only, each event linked to the one before).
- Code goes in a new folder, `aml_platform/bronze/`. The loader never names or reads `eval`; a test enforces this.

## 5. Checks
| Asked for | Check | A pass means |
|---|---|---|
| Row counts | Each table against the release list | Equal, 240,363 in all, 120,000 payments |
| Schema | Each table's columns against the feed contract | Exact names, source columns all text |
| Duplicates | Same file loaded twice; same source id twice | None; a second load adds 0 rows |
| Missing required fields | Rows marked `MISSING_REQUIRED`, per table and column | Counted and reported (expected 0) |
| Failed records | Files and rows not loaded or not `OK` | All listed with a reason (expected 0 in real data) |
| Links between tables | For each design link between two feeds, rows whose target is absent | Counted and reported, not removed (expected 0) |
| The checks can fail | Broken practice files (choice D) | Every planted fault is caught with the exact count |

"Expected" values are not results. Nothing is measured yet.

## 6. Steps
**Step A: build on this computer only.** Loader, release list, checks, start-script steps; tests with the pretend Databricks, including broken files, a stop part way and a second load; rehearse on `local_data/normal_6000`; full test suite; update `DECISIONS.md`, `FLOW.md`, `ARCHITECTURE_DIAGRAM.md` and the status documents. Stop for review.

**Step B: two one-time Databricks runs, only after separate approval.**
| Run | Does | Must show |
|---|---|---|
| bronze1 | Creates the new objects; practice area; releases and loads parts 1 and 2; loads again | 160,363 rows; the second load adds 0 |
| bronze2 | Releases part 3 and loads | Only part 3's 80,000 rows are added (240,363 in all); earlier rows unchanged |

This uses real, already approved data to show incremental loading. It uses the daily allowance shared with the old app (its job runs at 07:00 UTC). Compute is not measured in advance.

**Then: independent review of Phase 3, report, wait.** Silver is not started.

## 7. Not in this phase, and open points
- No new accounts or permission changes. So **keeping other identities out of the raw personal data and the answers stays untested**; the loader runs under the owner's sign-in, which can see everything. Doing this needs its own approval.
- No change to the generator, the data or the 6,000-customer dataset's input and answer files. Bronze adds rows to the existing `monitoring` tables and removes none.
- Phase 2 is only partly done: 10 million payments are not made, the generator makes no deliberately broken records, and the suspicious share and warning-test rule are undecided. None of these blocks Bronze at this size.

## 8. Step A result (on this computer only; nothing was created or run in Databricks)

### What was built
`aml_platform/bronze/`: `contract.py` (rules from the design), `release.py`, `tables.py`, `loader.py`, `audit.py`, `checks.py`, `practice.py`, `job.py` (runs inside Databricks), `launch.py` (starts it), `local.py` (the laptop stand-in). One change to existing code: the two launchers now share `submit_and_judge` (D-094).

### Rehearsal on a copy of the 6,000-customer data (stand-in, NOT Databricks)
| | bronze1 | bronze2 |
|---|---|---|
| Rows before / loaded / loaded again | 0 / 160,363 / 0 | 160,363 / 80,000 / 0 |
| Rows and payments after | 160,363 / 80,000 | 240,363 / 120,000 |
| Tables checked, checks run, checks failed | 25, 327, 0 | 25, 327, 0 |
| Practice with broken files | exactly the planted faults | not run |
| Audit events after | 29 | 53 |

The laptop copy holds the same rows in more, smaller files than Databricks does (65 data files there).

### Tests
**1,101 passed in one full run** (12 min 35 s), 123 new in `tests/test_platform_bronze.py`, none removed; `ruff check .` clean. An earlier full run the same evening had 1 failure (8 functions without a description, a project rule; added) and took 30 min; why it was slower is not known.

**Planted bugs:** the code was broken on purpose in a copy. First round: 15 of 16 caught. The missed one (a row fingerprint that ignores value lengths) showed a weak test; the test was strengthened, and a second, sharper bug (records written only when a load succeeds) was added with a test. Both are now caught.

### Found and fixed while building
| Found by | Problem | Fix |
|---|---|---|
| Stand-in | The first audit event had no previous fingerprint, which the design requires | A fixed starting value |
| Rehearsal | Files with no rows looked never loaded | Verified, nothing to load (C-046) |
| Code review | **A Databricks step that stopped part way could not be finished:** run 2 refused to start again, and run 1 would have been judged failed | Only the earlier parts are required; the pass mark counts rows already there plus rows loaded (C-047) |
| Code review | If writing the records failed, the load could be left recorded as a success | It is recorded as failed |
| Review before real use | Many separate questions per run | State of all tables in one question; records written once; the practice area creates only its 2 data tables |
| Review before real use | Two check queries used a form never run on real Spark here | Rewritten in the form that has run there |

### Differences from the plan
- The practice also tries to change a loaded practice row, which must be refused. This is the only `UPDATE` in the code, on a practice table.
- A file with a column that is not text is refused (the plan only described missing or unexpected columns).
- `monitoring` gains the table `ingest_batch` as well as `ingest_error`: it is in the design but did not exist yet.

### Not proven, and rough estimate for step B
- **The stand-in is not Databricks.** `UNION ALL` loading from single files, `to_json`, `sha2`, append-only refusal and the table rules are first seen on real Spark in step B.
- Counted on small data: **bronze1 sends about 361 statements, bronze2 about 219.** At 2 to 3 seconds each (an assumption based on earlier runs) that is about 12 to 18 and 7 to 11 minutes of running, within the 30-minute limit. **Not measured**; creating tables and inserting may take longer.
- If a run stops part way, running the same step again finishes it. The start script allows 2 failed runs, then stops; a run that hits the usage quota blocks further runs until looked at.

**2026-11-28: the owner accepted step A and approved both runs of step B** ("I accept step A. Commit it without pushing. Approve step B: both runs."). This does not start Silver or a push.

## 9. Step B result (in Databricks, 2026-11-29 UTC)
Two one-time serverless runs, one try each, **0 failures**. Python 3.11.10, Spark 4.2.0. Code: commit `5796b97`.

| | bronze1 (run 541279811308571) | bronze2 (run 270163344277154) |
|---|---|---|
| Waiting to start / running | 135 s / 444 s | 235 s / 223 s |
| Rows before / loaded / loaded again | 0 / 160,363 / 0 | 160,363 / 80,000 / 0 |
| New input files loaded | 45 | 20 |
| Rows and payments after | 160,363 / 80,000 | **240,363 / 120,000** |
| Checks run / failed | 327 / 0 | 327 / 0 |
| Refused files in real data | 0 | 0 |
| Earlier rows unchanged | (none yet) | yes, 45 earlier batches |
| Input files unchanged | 65 of 65 | 65 of 65 |
| Audit events after (chain intact) | 29 | 53 |
| Objects: creating / loading / checks | 108 s (+30 s practice area) / 99 s / 86 s | 13 s / 70 s / 82 s |

**Practice with broken files, on real Spark and Delta:** exactly the planted faults: 6 files refused for 6 different reasons, 4 rows `OK`, 2 `MISSING_REQUIRED`, 2 `SCHEMA_MISMATCH`, the unexpected value kept in `rescued_data`, the 7 expected failed checks, 0 rows added by loading again, and **a change to a loaded row was refused**.

**Checked afterwards, read-only, without Bronze's own checks (no compute):** the only new schemas are `audit`, `bronze` and `bronze_test`; the other catalogs, old-app tables, retired-catalog tables, 11 jobs, input files, private files and answer tables are as before; the 25 Bronze tables have exactly the planned columns and types, are append-only and have their status rule; the audit table is append-only; the 65 released files, downloaded again, match their row counts and fingerprints and add up to 240,363; the release lists hold no word about the answers; each table's row count (as reported by the run) equals a separate count of the same feed on this computer. **Not checked this way:** the rows inside the Bronze tables, because reading them needs compute.

**Time:** running was much shorter than the estimate (7.4 and 3.7 min against 12 to 18 and 7 to 11). **Compute units used: not measured.**

## 10. Independent review of Phase 3 (after the runs)
### The requirements
| Requirement | Verdict |
|---|---|
| 1, 2 Inspect; confirm catalog, schema, storage, permissions | Met (section 2). Permissions: ownership only |
| 3 Create only after checking what exists | Met; nothing replaced |
| 4 Ingest all approved sources | Met: 25 of 25 feeds, 240,363 rows |
| 5 Preserve raw values and source information | Source information met. **Raw values: shown on this computer only** (finding F1) |
| 6 Five metadata columns | Met, plus `record_hash` and `rescued_data` |
| 7 Track malformed records and failures | Met; shown on real Spark with broken files |
| 8 Repeatable and incremental | Met: loading again added 0; run 2 added part 3 only |
| 9 Avoid duplicate ingestion | Met for one load at a time (finding F3) |
| 10 Metrics and audit | Met, with limits F2 and F4 |
| Validation: row counts, schema, duplicates, required, failed records, links | All run in Databricks: 327 checks, 0 failed; 49 links, none broken |

### Findings (new probes on this computer)
| # | Finding | Severity | State |
|---|---|---|---|
| F1 (**closed, section 12**) | **No check compares stored values with the source files.** Probe: one stored value was changed in the stand-in and no blocking check noticed. In Databricks, counts, shape, status and refusal of changes were shown, but not that every value equals its source | **High** | **Not fixed.** Needs a new blocking check, tests, and a read-only Databricks run the owner has not approved |
| F2 | Removing the **last** audit events is not noticed (probe: 3 of 5 removed, chain still "intact"); the code's description claimed removal was noticed | Medium | Description corrected. The append-only setting is the protection; recording the latest fingerprint elsewhere would detect it and is not built |
| F3 | Two loads at the same moment load rows twice (probe: 6 rows instead of 3). The checks report it; nothing prevents it. The start script blocks a second run of its own | Medium | Accepted limit (D-091) |
| F4 | A run killed outright writes no `pipeline_run` row; only its `LOAD_STARTED` audit event and, on the next load, rebuilt batch records | Low | Documented |
| F5 | Every load re-fingerprints every released file and reads every Bronze table's state; this grows with all data, not only new data | Low now, matters toward 10 million | Documented; not measured at larger sizes |
| F6 | Nothing shows that other identities are kept out of the raw personal data or the answers; the load runs as the owner | Open from Phase 1 | Needs identities and grants, not approved |
| F7 | `data_quality_result` holds the checks of each step's first load only | Low | Documented |

Probe that passed: 14 kinds of unusual values (blank, "NULL" as text, quotes, line breaks, other alphabets, emoji, 20,000 letters, text that looks like SQL) were stored exactly, **in the stand-in**.

**Verdict:** Bronze works and its load is shown in Databricks. It should not be called complete on "raw values are preserved" until F1 is closed. Silver is not started.

**The owner accepted the run results and asked for the missing value check on this computer only** ("Accept the Bronze run results. Commit them without pushing. Add the missing value check on my computer only"). Phase 3 is not yet accepted as complete, finding F1 stays open until the check has run in Databricks, and Silver is not started.

## 11. The missing value check (finding F1): built on this computer, NOT yet run in Databricks
**What it does (D-095):** for each of the 25 tables it reads the released source files directly and compares whole rows with the stored rows, in both directions: every source column, the unexpected values kept aside, and the file each row names. A row is right only when an identical one is on the other side, and repeats are counted. It is a **blocking** check, `values_match_source`. It does not reuse the loader's expressions for source columns. Rows from a file that can no longer be verified count as unconfirmed, never as correct.

**Check-only step `verify`:** loads nothing. First it shows, where it runs, that the comparison counts exactly planted differences (made-up rows: 3 missing, 2 extra); if not, it stops without judging the real data. Then it runs all checks (352, of which 101 blocking) and adds only its own records: the results, one `pipeline_run` and one audit event. The start script accepts it only if every row was compared (240,363), every check passed and Bronze and the input files were unchanged. The two loading steps now require every row to be compared too.

| Evidence (on this computer) | Result |
|---|---|
| Review probe D (one stored value changed) | Now caught: 1 of 3 |
| Silent changes the tests make, with no count changing | A value changed, a space added, capitals, emptied, removed, a number's text, an invented kept-aside value, two rows swapping a value, one row lost while another is repeated, a row naming the wrong file: all caught |
| A loader that stores a wrong value | Caught, because the check reads the files itself |
| A comparison that cannot fail | Caught by the made-up rows |
| Rehearsal on a copy of the 6,000-customer data, all three steps | No problems; `verify` compared all 240,363 rows, 0 differences |
| Tests | **1,140 passed in one full run** (22 min 52 s), 39 more than before, none removed; `ruff check .` clean |

One full run before this had 1 failure (a new function without a description, a project rule; added) and 1,139 passes. No new round of planted-bug testing was run for this change.

**Not proven:** the comparison's SQL has not run on real Spark. How long `verify` takes there is not measured; the stand-in's times say nothing about it. Until `verify` has run and passed in Databricks, **F1 stays open** for the real data.

**2026-11-29: the owner accepted the value check and approved one `verify` run** ("I accept the value check. Commit it without pushing. Approve one verify run."). This does not start Silver or another run.

## 12. The verify run (in Databricks, 2026-11-29 UTC): finding F1 closed
One one-time serverless run (398829467565427), one try, **succeeded**. Python 3.11.10, Spark 4.2.0. Code: commit `f4d2bc2`.

| | Result |
|---|---|
| Waiting to start / running | 235 s / 237 s |
| Proof on made-up rows, on real Spark | exactly the planted differences: 3 missing, 2 extra |
| **Rows compared with their source files** | **240,363 of 240,363, in 25 tables: no differences** |
| Checks run / blocking / failed | 352 / 101 / 0 |
| Rows loaded | none (the step loads nothing) |
| Bronze rows and input files unchanged | yes (65 earlier batches; 65 input files) |
| Records added | its check results, one `pipeline_run`, one audit event (54 events, chain intact) |
| Stage times | checks 164 s, snapshots 20 s, input fingerprints 10 s, records 9 s, proof 2 s |

Compared read-only before and after (no compute): catalogs, old-app tables, retired-catalog tables, 11 jobs, schemas, input files, private files, answer tables and the Bronze and practice tables' listing are unchanged. **Compute units used: not measured.**

**What this shows:** at the time of the run, every source column value, kept-aside value and source-file name stored in Bronze matched the released input files, as whole rows with repeats counted. **What it does not show:** that later loads will match (the loading steps now run the same check), or anything about the metadata columns `batch_id`, `source_system`, `ingestion_timestamp` and `record_hash`, which the sources do not have. The other open findings (F2 to F7) are unchanged.
