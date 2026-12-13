# IMPLEMENTATION_STATUS.md - what really exists

**Current status (2026-12-12):** the status table in section 1 (rows 2 to 6, including the row for stages 6C-3 and 6C-4) is the current record. As of 2026-12-12, after the S3 commit and before this note was committed, 7 commits on branch `production-hardening` (`7e931af` to `fbde5e2`) had not been pushed (local view, without fetching). The text from "Last update" onward, and sections 2 to 9, record earlier moments and were not rewritten: where they say "not pushed" or "Missing", section 1 gives the current state.

Last update: **review of the Databricks part of Phase 2, 2026-11-27**, branch `production-hardening`. Phases 0 to 2 work after commit `1cbd113` is in **local commits, not pushed** (the local pilot, then the Databricks work and its review). **The owner accepted the Databricks review on 2026-11-27.** Sections 2 to 9 describe the **existing system** as assessed in Phase 0 on 2026-11-26 (live Databricks included, after the owner replaced the access token). Update this file at the end of every phase.
All live checks were read-only. No data, table or setting in a connected system has been changed. The existing application (`aml_copilot/`) is unchanged; new platform code is in `aml_platform/`.

**Status words:** **Verified today** = checked live or by running it on 2026-11-26. **Tests only** = automatic tests with fake systems pass. **Broken** = the most recent real runs failed. **Partly** = some of it exists. **Missing** = not found. **Unverified** = could not be checked.

## 1. Phase status
| Phase | Status |
|---|---|
| 0 Assessment | Done, including live Databricks |
| 1 Data architecture and data model | **Approved** with the Phase 2 instruction (D-039 to D-052), then extended by D-053 to D-055. Design only; no table exists in a connected system |
| 2 Synthetic data | **Partly done.** The generator, its checks and the pilot work on this computer ([docs/platform/PHASE2_REPORT.md](docs/platform/PHASE2_REPORT.md)). **The pilot ran in Databricks** on 2026-11-26 (one failed attempt, then both steps succeeded): same data as the laptop, restart shown, 358 Spark SQL checks passed. **Both parts independently reviewed**; the Databricks review (2026-11-27) found 11 problems, all fixed in code or documents, **812 tests pass** ([docs/platform/PHASE2_DATABRICKS_REPORT.md](docs/platform/PHASE2_DATABRICKS_REPORT.md) section 7). **Open:** the fixed code has not run in Databricks; the live `monitoring` tables still hold facts about the answer key; **as built, too slow for 20 million**; only the pilot size exists; deliberately broken records not built. **2026-11-27, step A of the speed-and-parts plan:** data can now be added in parts on this computer without changing existing files (D-074, D-075; **859 tests pass**). Accepted by the owner and committed locally, not pushed; not run in Databricks. **Step B built:** one save per table per part, one-pass Spark checks, bad-row proof, timers, new test places; tested with a pretend Spark (904 tests). **Speed not measured**. Accepted and committed locally, not pushed; step C approved, not yet run. **Step C ran:** 3 of 3 runs succeeded; adding a part proven in Databricks; writing target met, checking target narrowly missed; accepted by the owner. **Normal data built and tested on a laptop** (4,000 customers, 80,000 payments per part; 966 tests pass); **accepted by the owner** and committed locally, not pushed; not run in Databricks. **Normal-data Databricks steps prepared** (step A; 967 tests); accepted and committed locally, not pushed; both runs approved. **Step B ran:** both runs passed in Databricks (4,000 customers, 80,000 payments); **accepted by the owner** and committed locally, not pushed. Phase 3 not started. **Third part (to 1.2%):** step A built and checked on a laptop (6,000 customers, 120,000 payments); waiting for the owner. Not run in Databricks. **Part 3 ran in Databricks** (2026-11-28): passed; 6,000 customers, 120,000 payments (1.2%); **accepted by the owner**, committed locally, not pushed (all of this was pushed later; Phase 3 to 6 follow in the rows below) |
| 3 Bronze | **Started.** Step A: loader, release list, checks and practice area built, rehearsed on a laptop copy of the 6,000-customer data and **accepted by the owner**; **both Databricks runs passed** (240,363 rows, 327 checks). Independently reviewed. The high finding (stored values not compared with the source files) is **closed**: the `verify` run compared all 240,363 rows with their source files, no differences. **Accepted by the owner on 2026-12-01.** [docs/platform/PHASE3_BRONZE_PLAN.md](docs/platform/PHASE3_BRONZE_PLAN.md) |
| 4 Silver | **Approved 2026-12-01. Ran in Databricks 2026-12-03 and passed** (after one failed run: the workers lacked our code): 240,363 Bronze rows became 249,387 Silver rows, 0 rejected, 388 checks passed, Bronze unchanged; practice on broken rows exact. Reviewed on a laptop. **Accepted by the owner on 2026-12-03.** The value check then ran in Databricks: all 249,387 rows match their Bronze text. Gold was not yet authorized at that time (it was approved and built afterwards: row 5). [docs/platform/PHASE4_SILVER_PLAN.md](docs/platform/PHASE4_SILVER_PLAN.md) |
| 5 Gold | **Approved 2026-12-03** with security stages, in two stages (5A, 5B). 5A is built and rehearsed on this computer (2026-12-04): 1,246,520 Gold rows from the 6,000-customer data, 206 blocking checks and a second calculator with no differences. **Ran in Databricks 2026-12-04** (run 138648525454723, about 16 minutes): same rows and results as the rehearsal. **5A accepted by the owner on 2026-12-04**; **5B built and rehearsed on this computer 2026-12-04** (all 18 Gold tables, 1,576,016 rows), saved to GitHub; **its first Databricks run on 2026-12-05 failed** in the practice step (C-062), fixed. **The second run built all 18 tables** (1,576,016 rows, 404 checks passed) but one proof differed in 2 rows (C-063); fixed. **The third run passed** (2026-12-05): build 3, 1,576,016 rows in 18 tables, 404 checks, second calculator and rebuild without differences. **5B accepted by the owner on 2026-12-05.** The read-only look at access (stage 5S) is done; the owner accepted changing nothing now, with a rule for future accounts (D-120). The explanation of how Gold supports detection and the end-of-phase review are written; **The owner accepted Phase 5 as complete on 2026-12-05.** A flaw in 5A's late-payment handling was found and fixed (C-059). [docs/platform/PHASE5_GOLD_PLAN.md](docs/platform/PHASE5_GOLD_PLAN.md) |
| 6 Detection | **Plan approved 2026-12-06.** Stage 6A built and run on this computer only (not Databricks): rules for structuring, layering and money mules; findings and scores; a fast path whose facts matched Gold (2,007,688 compared, 0 different). Scored (valid scoring after a scoring bug, C-068): detector D1 saw all 9 planted stories but flagged 989 false-alarm customers of 6,000; detector D2 (after the owner asked for fewer false alarms) flags 141 customers (any finding, first dataset), with precision 0.054 and recall 0.381 (combined HIGH queue: 0.123 and 0.381); checked on a second made-up dataset with the same result; two further datasets (C and D, now used up) then scored once each with the same rules: precision 0.085 and 0.097, recall 0.50 and 0.63 (D-132). After a root-cause analysis on the development data the rules were refined (detector D3, D-133); checked once on two new datasets (E and F: scored once for D3, so not untouched and not reusable as fresh sealed data): HIGH queue precision 0.381 and recall 0.364 together, with a wide gap between the two (D-134). Stage 6B (2026-12-06): Gold gained the near-limit count over 30 and 7 days (D-135); the nine other patterns and name screening were built and refined on the development data, then scored once on C and D (D-136 to D-138; C and D are now used up): hawala and trade-based are usable leads, shell, real estate, luxury and sanctions are noisy, funnel and crypto miss most stories; no pattern is called validated; nothing ran in Databricks. The fast path judges only the three original patterns; the nine others run on the slow path only. Stage 6C (design only, 2026-12-06): the enhanced design, dataset specification, Gold data dictionary and roadmap are written and wait for the owner's approval; nothing is generated. Step 6C-1 (foundations) is built and waits for the owner's review at gate G1 (docs/platform/PHASE6C_G1_REPORT.md): versioned migrations, the finding contract, processing state, a hand-worked practice world, the seed vault, and identifier-only blocking (a name never blocks; detector D5, **not scored**). **What 6C-1 was tested on:** the local SQLite stand-in with the small practice Gold only (1,688 tests in the whole suite, full run on commit `f8e57df`); not Databricks (Delta), not a full-size Gold. The migrations, finding contract and processing state are tested but **not yet used by any detection run**, and the blocking rule is **not operational**: the current data has no identifier columns, so no automatic block can happen until step 6C-2 adds them. Rolling a migration back leaves its added columns in place. Gate G1 was accepted and step 6C-2 approved one step at a time (D-144 to D-147): step 0A (baseline verified, 1,688 passed and 0 skipped on a clean copy of `5b1440e`, tag `gen-v0.1.0-pilot` pushed) and step 0B (documents only: version register, test baseline, access-control record, withdrawn drafts of the held-out templates) are done; step 1 (the DM2 data-model design, with DM1 pinned byte for byte) and step 2 (generator 0.2.0, the `c6` profile and recipes, dataset manifests and locks; the default profile unchanged) and step 3 (Bronze and Silver under DM2 with identifier tokens by type, on the local stand-in only; no Databricks, no migration) and step 4 (a controlled vocabulary, an interpreter, 108 development templates and look-alike families for all 12 typologies, evaluation-only signatures and the capacity worksheet, in `aml_platform/generator/c6/`; not wired into any dataset; the worksheet finds that 5% companies leaves 27 to 29 of 720 scenarios without a suitable customer) and step 5 (the approved gate G2 decisions: the templates generate inside the c6 data on this computer, with continuous onboarding, identifiers, aliases, planned links and a sharing audit; D-150) are built and remediated (D-151: scenario amounts look like ordinary ones, related customers play one typology, both complete development datasets pass the checker), accepted by the owner; step 6 (late-arriving transactions, a later release and a feed catch-up, D-152) is accepted; step 7 (statistical validation and leakage checks, bank calendar, unfinished stories, commodity price history, D-153) is accepted; step 8 (folders, instructions and tools for the held-out writer and reviewer, D-154, D-155) is accepted, with **no writer or reviewer session started and no held-out template**; step 9 (practice run, measurements, Gold compatibility, D-156) is accepted: the chain runs and is reproducible, Gold's checks agree on c6 data, and Gold still ignores the dated prices; the pooled payments-per-customer margin of D-146 is **not met** (+34% and +30% mean), the p90 and p99 margins are inconclusive, the clue tests pass; Gold and detection do not yet handle c6 data and reassessment after late data is **not implemented**. Step 10 (readiness report, `docs/platform/READINESS_REPORT.md`, D-157) is written and awaiting approval; **the project is not production-ready**; every DM1 dataset and fingerprint is unchanged. Anomaly, graph and trained models: **Missing**. [docs/platform/PHASE6_DETECTION_PLAN.md](docs/platform/PHASE6_DETECTION_PLAN.md) |
| 6, stages 6C-3 and 6C-4 | **6C-3** (D-158 to D-160): datasets 6C-A and 6C-B built and accepted for development use with recorded exceptions, not fully accepted. **6C-4 group 4a** (D-161): seven F2 feature tables, with a build log, a catalog and a proof scratch table, built and proved on A and B. F1 past-day proof: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af`. F2: 36 of 36. Month ends only. **Gate G4a has not been accepted**; open requirements include those in [docs/platform/PHASE6C_G4A_REPORT.md](docs/platform/PHASE6C_G4A_REPORT.md) section 11. Groups 4b and 4c are not started. **Steps S1 and S2** (D-164, D-165): implementations accepted, committed 2026-12-11, not pushed as of 2026-12-12; a clean copy of `4159606` gave 2,549 passed, 0 failed, 0 skipped, with both Ruff checks passing. This is not acceptance of group 4a or 6C-4. **Step S3** (D-166): accepted by the owner; recorded here before the S3 commit; the F2 tables are in the migration registry (M003) and an F2 build can be rolled back; on the working copy the 19-file regression set gave 1,398 passed, 0 failed, 0 skipped; a full-suite run of the S3 files as an uncommitted patch over `9c63b77` gave 2,636 passed, 0 failed, 0 skipped; at that time no clean-copy run of a commit included S3. **M003 rollback test** (2026-12-12, before the S3 commit): 21 passed, a 480-test regression subset passed, both Ruff checks passed; practice data only. **Full regression run before the commit** (2026-12-12; the S3 files and the rollback test as an uncommitted patch over `9c63b77`, not a clean committed tree): 2,657 passed, 0 failed, 0 skipped, 1 third-party warning; both Ruff checks passed. After that run, comment and description text changed in `aml_platform/migrations/versions.py` and `tests/test_platform_f2_migration.py`; no implementation logic changed, based on the reviewed diffs. The 2,657 result remains an uncommitted-patch validation, not a clean committed-tree validation. **S3 committed as `fbde5e2` and validated from a clean copy** (2026-12-12): 2,657 passed, 0 failed, 0 skipped, 1 third-party warning; both Ruff checks passed and three Gitleaks 8.30.1 scans found nothing; 81 min elapsed, including about 48 min of computer sleep or standby; existing Windows `.venv`, Python 3.11.9. Not acceptance of group 4a or 6C-4. Local stand-in only: nothing ran in Databricks. **Peer-group correction (D-167, C-096), 2026-12-12 to 2026-12-13:** a widened peer group is now compared with everyone else in the wider category, at least 20 others; migration M004 adds three columns. Committed as `0ebb0c7226dc75c2e1de5be424afc496c71350fd` and validated from a new clean clone of that commit (2026-12-13): 2,710 passed, 0 failed, 0 skipped, 1 third-party warning; both Ruff checks passed; the clone stayed clean. Earlier runs of 2,697 and 2,710 tests were of the change before it was committed. The commit had not been pushed when this was written. Invented practice data only; A and B not rebuilt, so their peer figures are still those of the old rule. Not covered: datasets A and B, Databricks, installation in a fresh environment and GitHub's automated checks. Not acceptance of group 4a or 6C-4: gate G4a has not been accepted **Reversal rule, 50-path rule and cut report (D-168 to D-170), 2026-12-13:** committed as `5970defa373691c17fad24c389977d9f660e1daf`; before the commit, identical content gave 2,797 passed, 0 failed, 0 errors, 0 skipped, both Ruff checks passed and Gitleaks found nothing (coverage in TEST_BASELINE.md). Pushed to `production-hardening` on 2026-12-13. The G4a acceptance run has not started; gate G4a is not accepted. |
| 7 to 14 | Not started. Each needs the owner's authorization |

**Phase 2 inspection (2026-11-26):** serverless compute only; no platform catalog, designed table or `workspace` volume exists; the right to create a catalog is likely but unproven; the daily quota is shared with other work and has no published number. Corrected: drive C: has about 1.2 TB free, so local generation is a possible fallback.

### Phase 2 local pilot: validation after the independent review (2026-11-26, on this computer)
| Check | Result |
|---|---|
| Pilot sizes | 1,000 customers, 2,000 accounts, 10,000 payments (exact); 30,318 rows in all; about 1.9 MB |
| Time and memory | 1.9 s writing batches; 5.9 s checking; peak 105 MB and 134 MB |
| Quality rules / separation | 399 of 399 / 4 of 4 |
| Planted stories, judged on the listed payments only | 144 of 144 |
| Planted stories, judged on all payments of their accounts | Pilot: 22 of 24 laundering (21 with 7 extra days). 40 new seeds: average 92% and 83% |
| Answer-leak tests (informational at this size) | 34 of 35 within limits (outside: expected monthly volume 0.624) |
| Restart | Resumed run gives identical data (fingerprint `bd91b055ffd131c7`) |
| New seeds | 40 never used before (201-240): no crash; quality, separation and listed-payment story checks all pass |
| Edited, added or removed data files | Refused by the check |
| Network | Generating and checking work with all connections blocked |
| Planted bugs | Tests first caught 11 of 15; after the review 3 of the 4 missed are caught, the 4th has no effect |
| Full test suite | 743 passed, 1 warning (a library deprecation notice): 628 earlier plus 115 for the new platform; none removed |
| Lint | `ruff check .` and CI's command pass. Many new lines still exceed the 100-character project rule |
| New tests on GitHub | **Not run** (no pull request) |
| Databricks, Supabase, Salesforce | **Not connected to during the build or this review.** Nothing measured in Databricks |

### Phase 2 Databricks part: validation after the independent review (2026-11-27)
| Check | Result |
|---|---|
| Live files against the laptop's (read only) | 30,318 rows identical, same order; 98 files match their receipts |
| Safety probes with a pretend Databricks and Spark | 8 of 8 unsafe before the fixes, 8 of 8 safe after |
| Answer-key facts under `monitoring` | Found on the laptop and live. Fixed in code; **live tables unchanged** |
| Planted bugs in the fixes | 17 of 17 caught (16 of 17 before one test was strengthened) |
| Full test suite / lint | 812 passed, 1 warning; 786 before, 26 new, none removed / `ruff check .` passes |
| New Databricks run | **None.** The fixed code has never run there |
| Compute used by the three pilot runs (one query after acceptance) | 0.93 DBU of job compute |

**Model now:** 53 tables, 429 columns, 84 foreign keys, 126 CHECK rules, 25 Bronze feeds.

### Phase 1 design: validation after the independent review (2026-11-26)
| Check | Result |
|---|---|
| Review probes | 12 defects found and fixed, plus 1 stale diagram count found after the report (design document section 12) |
| `tests/test_data_model.py` (new) | 51 tests pass: consistency, each function defined once, generated files match the definition, every foreign key drawn, 14 deliberately damaged designs caught, bronze feed contract, CHECK syntax, 24 payment examples, incomplete-alert rule, numbers in the design document |
| Do the payment examples really test the rules? | Each of the 17 rules was removed in turn: all 17 removals were noticed (a one-off check, not part of the suite) |
| Full test suite | 628 passed, 1 warning (a library deprecation notice): 577 earlier tests unchanged plus 51 new |
| Lint | Passes: CI's command and `ruff check .` (the deployment workflow's command) |
| New tests on GitHub | **Not run**: the branch has no pull request. They import only the standard library and pytest |
| Diagrams | All 9 render without errors in Mermaid 11.4.1 on this computer. Layout not visually checked; GitHub may use another version |
| Connected systems unchanged | Read-only check: no new catalog or schema; the same 10 objects in `workspace.aml_copilot`; same row counts for the 5 tables counted; Supabase one table with 47,475 rows; Salesforce one custom object with 2,103 records, none modified after 2026-10-06. The first Salesforce sign-in timed out (504); one retry worked |
| On Databricks | **The design is not tested there**: no table exists. CHECK syntax was verified with SQLite only |

**Model at that time:** 51 tables, 419 columns, 79 foreign keys, 120 CHECK rules, 23 Bronze feeds.
**Phase 1 requirements:** Steps 1 to 6 delivered as design documents; D-039 to D-052 approved later that day.
**Known incomplete (by design, later phases):** grouping window in `alert_key`; retention periods; leakage limits; which subjects get daily features (changes the storage estimate); Supabase case tables (names only, Phase 11); permissions, catalog creation, clustering and streaming not tested on Free Edition.

## 2. Access results
| System | Result |
|---|---|
| Repository | Fully readable. 577 tests pass; lint passes (`ruff check .` too) |
| Databricks | Verified today with the new token. The first token was rejected ("Invalid access token"; why is unknown). The token belongs to a **workspace admin** |
| Salesforce | Verified today (login, structure, counts, limits, permissions) |
| Supabase | Verified today. First unreachable while the service reported the project as "hibernating"; it answered a few minutes later |
| GitHub | Latest check on `main` (`1de6991`) succeeded. The branch has no pull request, so GitHub has not checked it |
| Google Cloud (Gemini) | Not inspected (not in the Phase 0 list). No investigation was run and no model was called by this assessment |

## 3. Existing capabilities
| Capability | Status | Notes |
|---|---|---|
| Investigate job on Databricks | **Broken** | Last success 2026-10-20. Both later runs (10-26, 10-27) failed at start-up (7.2). Not re-run today |
| Weekly canary (quality check) | **Broken** | Every scheduled run from 10-26 to 11-16 failed (7.2). Last stored results: 2026-10-12. No run dated 11-23 was listed; why is unknown |
| Daily report refresh | Verified today (history) | Latest run succeeded 11-25. No runs are listed for some dates (for example 11-21 to 11-23); why is unknown |
| Web page (Databricks App) | Stopped | Compute is stopped; last updated 10-28. Code: tests only |
| Pipeline code on a laptop (evidence, typology, narrative, fact check) | Tests only | Not run live today: it costs money |
| Rule detectors | Partly | 2 of 12 typologies |
| Typology documents | Partly | 7 documents cover 8 of the 12. **No document** for money mule, funnel accounts, trade-based, sanctions evasion |
| RAG index | Verified today (chunking only) | 230 pieces: 194 typology, 21 supporting, 8 standard, 7 investigation questions; 173 come from one hawala PDF. Embeddings and search not run today |
| LangGraph agents | Partly | Evidence, Typology, Narrative plus a fact-check step; the orchestrator is code without a model |
| Job rules and audit trail | Verified today (stored records) | 13 jobs, 39 audit events, 0 broken links, 0 sequence errors |
| Human approval | Not exercised on live data | **0 decision events.** 6 drafts are waiting for review |
| Claude runs on Databricks | Cannot work now | `ANTHROPIC_API_KEY` is not in the secret scope |
| Batch or near-real-time monitoring, alerts, queue | Missing | |
| Customer id, several accounts per customer, customer-level risk | Missing | |
| Bronze, Silver, Gold for AML | Missing | Other catalogs in the workspace have layers with these names; they belong to other projects and were not opened |
| Machine learning, graph analytics, MCP | Missing | |
| Case management in Supabase | Missing | Supabase holds past cases only |
| Dashboards for this project | Missing | The four AML report views exist. The workspace lists two dashboards whose contents were not opened |
| Docker, Kubernetes | Missing | A Dockerfile existed in the first commit and was removed (D-017) |

## 4. Synthetic data generation
| Data | Generator in the repository? |
|---|---|
| 100 customer profiles | Yes: `generate_salesforce_customers.py` |
| 2,000 more profiles (`customer_profiles_batch2.csv`) | **No**, only the CSV file |
| 3 high-risk demo accounts in all three systems | Yes: `seed_high_risk_accounts.py` (dry run by default) |
| Bulk transactions and case history | **No** |

The current data cannot be rebuilt from the repository.

## 5. Connected systems

### 5.1 Databricks (verified today)
**The workspace is shared with other projects.**
- Catalogs: `workspace` (this project, schemas `aml_copilot`, `default`), several catalogs that belong to other work, plus `samples` and `system`. Only `workspace.aml_copilot` was inspected; for the others only names were listed (names left out here because the repository is public).
- Jobs: this project's three, plus several jobs of another project. Some of their runs lasted about 3 to 6 hours, recently (11-24, 11-25). They draw on the same Free Edition workspace.

**Compute:** one serverless 2X-Small SQL warehouse (auto-stops after 10 minutes), no classic clusters. 1 user. Service principals: `aml-copilot-app` and the app's own identity.

**Tables in `workspace.aml_copilot`** (no volumes):
| Object | Type | Rows today |
|---|---|---|
| `transactions` | Delta table, 9 files, about 0.8 MB | 99,502 |
| `transactions_safe` | view without the answer column | 99,502 |
| `documents` | table (13 jobs, 4 account locks, 2 daily counts) | 19 |
| `audit_objects` | table | 39 |
| `reviewers` | table (1 supervisor) | 1 |
| `eval_runs` | table (5 canary runs, all 10-11 to 10-12) | 35 |
| `investigations_flat`, `investigations_daily`, `canary_trend`, `audit_chain_links` | materialized views | 13, 7, 5, 39 |

**Transactions data:** 99,502 unique ids; 21,469 accounts; 2026-06-18 to 2026-08-20 (63 days); amounts 48.15 to 59,997.78; no missing key fields; 4 countries, 5 branches. All columns including `timestamp` are stored with basic types; **`timestamp` is stored as text**. No currency column; no partitioning or clustering. Types: wire 32,018, card 31,506, ACH 27,098, cash deposit 8,880. Only 4,449 rows have a counterparty. Of 4,449 distinct counterparties, 1,483 are not accounts in the table (ends of chains). Rows per account: median 5, maximum 8.

**Job records:** 6 completed drafts pending review, 4 failed jobs, 2 completed with outcome `failed`, 1 `no_action`.

**Pipeline:** `aml-reporting`, last update completed 11-25.
**Secrets** (names only): `DATABRICKS_CLIENT_SECRET`, `SF_PASSWORD`, `SF_SECURITY_TOKEN`, `SUPABASE_DB_URL`.
**Permissions** (explicit grants seen): the job's service principal can use the schema, `SELECT` the safe view and read and write `eval_runs`; **no grant on the base `transactions` table was listed**. The app's identity can read and write `documents` and `audit_objects` and read `reviewers`. All workspace users have `USE CATALOG` on `workspace`. Admin rights and inherited permissions give the owner more than these grants show.
**Other:** the workspace lists hosted open-weight and embedding model endpoints (not tested; no Claude or Gemini among them); no vector search endpoint. The owner's folder also holds a few other notebooks; their contents were not opened. The deployed bundle folder was not listed.
**Not verified:** the daily compute quota and how much of it is used.

### 5.2 Supabase (verified today)
Project `aml-copilot`, region us-east-2, Postgres 17, 23 MB. One project visible to the connector.
- **One application table:** `case_history` (47,475 rows, 13 MB): `case_id` (key), `account_id`, `case_type`, `opened_date`, `closed_date`, `status`, `disposition`, `investigator_notes`; one extra index on `account_id`.
- **No relationships** (no foreign keys), no tables for live cases, assignments, comments or review history; no app functions or triggers; 0 sign-in users; 0 storage buckets.
- 4,469 accounts, 8 case types, opened 2024-01-01 to 2025-11-30; 40,464 closed, 7,011 open; no case closes before it opens. Only **8 different note texts** in 47,472 notes.
- Dispositions: 20,702 false positive; 6,780 SAR filed; 6,521 escalated; 6,461 insufficient evidence; 7,011 none.
- **Existing workflow:** none; the code only reads this table.
- **Permissions:** row-level security is on with **no rules**, which blocks the public web roles from rows ([explanation](https://supabase.com/docs/guides/database/database-linter?lint=0008_rls_enabled_no_policy), information level). Those roles still hold broad table permissions including delete and truncate, so that setting is the main barrier; row rules do not cover truncate. The app connects as `postgres`, which **bypasses row security** and can create roles and databases.
- The direct address in `.env` works when the database is awake; it is IPv6-only, so Databricks uses the IPv4 pooler.

### 5.3 Salesforce (verified today)
Developer Edition, API 59.0. **Data storage 5 MB, 1 MB remaining** (reported in whole MB); file storage 20 MB unused; 15,000 API requests a day.
- **One custom object:** `Customer_Profile__c`, 2,103 records (840 S, 630 L, 630 N, 3 H); 2,100 created 2026-09-17, 3 on 2026-10-05.
- Fields: `Name`, `Account_Id__c`, `Occupation__c`, `Risk_Rating__c`, `Is_PEP__c`, `KYC_Last_Reviewed__c`, plus system fields. No missing values; 2,103 unique account ids, 399 different names.
- Gaps: `Account_Id__c` not marked unique or external id; `Risk_Rating__c` is multi-select; one record per account, so no customer with several accounts.
- **Relationships:** only standard owner and created-by links. Built-in child links (notes, files, history) were not checked for content.
- Standard objects: 13 accounts, 20 contacts, 22 leads, 26 cases, 31 opportunities; not read by the code.
- 0 Apex triggers, 0 validation rules on the object, 0 reports with "Customer" in the name; one flow definition in the org, not checked.
- **Permissions:** the code signs in as **System Administrator** (can modify all data).
- Chat connector not tested; the code uses `simple-salesforce`.

### 5.4 How the account ids match across systems (verified today)
| Check | Result |
|---|---|
| Accounts in transactions | 21,469 |
| With a Salesforce profile / without | 2,103 / **19,366** |
| With past cases | 4,469 |
| With both a profile and past cases | 1,505 |
| Profiles or case accounts missing from transactions | 0 and 0 |

## 6. Platform limits (public documentation, searched 2026-11-26; recheck before relying on them)
- **Databricks Free Edition:** serverless only; one 2X-Small SQL warehouse (matches what was seen); up to 5 concurrent job tasks; **one active pipeline per pipeline type**; up to 3 apps, each stopping after up to 24 hours; no support or service guarantee; **not for commercial use** ([limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations); app limit from the [Azure version](https://learn.microsoft.com/en-us/azure/databricks/getting-started/free-edition-limitations) in the search summary).
- **Serverless streaming:** only `AvailableNow` triggers (plus deprecated `Once`). Whether Free Edition allows continuous Lakeflow pipelines is **unverified** ([limitations](https://docs.databricks.com/aws/en/compute/serverless/limitations)).
- **Supabase Free:** 500 MB per project; pauses after about a week of low activity; 2 active projects ([pricing](https://supabase.com/pricing), [pausing](https://supabase.com/docs/guides/platform/free-project-pausing)).
- **Salesforce:** Developer Edition data storage 5 MB ([limits](https://resources.docs.salesforce.com/204/latest/en-us/sfdc/pdf/limits_limitations.pdf)); one synchronous query response returns at most 2,000 records ([query results](https://developer.salesforce.com/docs/platform/api-rest/guide/resources-query-more-results.html)).
- **This computer:** Docker installed, engine not running; `kubectl` with no cluster selected; `gcloud`, `terraform`, Java, Databricks CLI 1.20.0; no GitHub CLI; **9.4 GB free** on drive E (generate large data in Databricks).
- **Not verified:** whether 10 million transactions (the target since D-083) or the new pipelines fit the Free Edition quota, especially with other projects in the same workspace.

## 7. Findings that matter

### 7.1 The "2,000-customer limit" - cause
**There is no 2,000-customer limit.** Salesforce holds 2,103.
| Cause | Type | Evidence |
|---|---|---|
| One query response returns at most 2,000 rows | API behaviour | Measured: total 2,103, first response 2,000, `done=False`; `LIMIT 5000` still 2,000; "get all pages" returns 2,103 |
| 2,000 profiles came from one 2,000-row file (plus 100 from the script and 3 demo records) | How the data was made | CSV files, creation dates |
| Developer Edition storage 5 MB, 1 MB left | Account limit: the real ceiling on growth | Measured. A figure of about 2 KB per record is commonly cited; my search did not confirm it |

The application is not affected by paging: it asks for one account at a time. The chat connector was not tested. Where the owner saw "2,000" is unknown. In Databricks there are 21,469 accounts, so about 9 in 10 have no profile.

### 7.2 The deployed jobs are failing (verified today from job logs; not fixed)
| Job | Error | What the trace shows | Cause |
|---|---|---|---|
| `aml-canary` (4 scheduled dates, 10-26 to 11-16) | `ImportError: cannot import name 'ComplexWarning' from 'numpy.core.numeric'` | Loading the embedding library imports Databricks' built-in `sklearn`, which cannot use the `numpy` version installed for the job | A library version clash. **Likely** trigger: versions are ranges, not fixed, so a newer `numpy` was installed (not proven) |
| `aml-investigate` (10-26, 10-27) | `SystemError: Internal error: spark should be initialized with the first notebook command` | Fails in `service/delta.py` `spark_sql` at the first statement, called from `investigate_main` | **Unknown** why it began (last success 10-20). It is in how the job obtains Spark |

Effects: no quality check results since 10-12; the investigate job failed on its last two attempts, so the web page could not be expected to produce new drafts. Whether the daily "success" of the report refresh hid this is a monitoring gap: no job alerts are configured.

### 7.3 Safety: a failed linked-account search can look "all clear" (fixed in code on 2026-12-08, not deployed)
Found on 2026-11-26: with fake sources, a search failure after the first query gave `missing_sources` empty, risk 0 and final status `no_action`. Fixed on `production-hardening` (D-038): anything not searched or assessed now gives `incomplete` or an unapprovable draft, never a "low" tier. **The deployed app and `main` still have the fault.** The report views were checked in local Spark only, not in Databricks.

### 7.4 The synthetic data gives away the answers (verified today)
**A. The transactions themselves.** Measured on the safe view (no answer column):
| Account group | Rows | Cash deposits (all $7,000 to $10,000) | Rows with a counterparty |
|---|---|---|---|
| ACC-N | 81,764 | **0** | **0** |
| ACC-S | 13,277 | 8,871 | 0 |
| ACC-L and ACC-LC | 4,440 | 0 | 4,440 (every row) |
| ACC-H and ACC-HC | 21 | 9 | 9 |

- Every cash deposit in the whole table is between $7,000 and $10,000, and only S and H accounts have any. All 2,220 S and 3 H accounts have at least three.
- Only layering-chain accounts have counterparties. Each ACC-L account has exactly one transaction on average and in total (1,480 rows for 1,480 accounts).
- Normal accounts never deposit cash and never send money to a named counterparty, so **there is no innocent activity that looks like either pattern**.
- The data covers 63 days, so the 90-day structuring window never excludes anything in it.

So a trivial rule ("any cash deposit", "any counterparty") would separate the groups. **The 100% risk-tier accuracy is therefore not evidence that the detectors work.** This corrects the first Phase 0 report, which said the risk-tier result was not affected by clues.

**B. Fields shown to the models.**
| Clue | Measured | Reaches the model? |
|---|---|---|
| Account id letter | by design (`evaluation/dataset.py` grades from it) | All four model prompts |
| KYC review date | One date for all S profiles, another for all L, another for all N | Evidence prompt |
| Risk rating | All L = High; all N = Low; S = High or Medium | Evidence prompt |
| Past cases | N: 766 cases for 766 accounts, never "SAR Filed". L: 9 per account on average (1,092 of 1,480 with a filed SAR). S: 15 (1,990 of 2,220) | Evidence prompt lists cases |

Whether the models used these clues is not tested. **No earlier accuracy figure (risk tier, typology precision and recall, draft support) should be presented as proof of real accuracy.** The sentence-support figures measure agreement with the evidence, not correct detection.

### 7.5 Other findings
- The layering detector times all nearby rows as one chain (ARCHITECTURE_DIAGRAM.md section 5).
- Seen during the Phase 1 review: a Salesforce sign-in that timed out (504) is reported by the library as an authentication failure, which the code never retries (`ingestion/retry.py`). Not changed: outside Phase 1.
- CI's lint command does not cover `docs/`, while the deployment workflow lints the whole repository. Not changed: outside Phase 1.

### Security and performance concerns for the design (open)
| Concern | Where it is handled |
|---|---|
| Free text can carry personal names or instructions aimed at a model | Held back from models until redaction and hostile-text tests exist (Phase 9) |
| Append-only depends on a table setting; identities that write audit rows must not own the tables; a workspace admin can still change anything | Phase 3 permission tests |
| Tokens depend on a secret key; losing or rotating it breaks matching | Key storage and rotation to be decided in Phase 3 |
| The repository is public and the documents describe current weaknesses | Owner decides before any push |
| Random ids give no ordering, so lookups by id alone may scan many files; the whole-table uniqueness test grows with the table | Measure at S1 and S2 |
| Daily features for quiet days could reach about 180 million rows if every account were scored daily | Phase 7 chooses which subjects are evaluated |
| Network search around very busy parties can grow very fast | Hop and node limits that are recorded; measure in Phase 6 and 7 |
| Free Edition quota, shared with other projects and the old app's daily 07:00 UTC job | The three pilot runs used 0.93 DBU of job compute; the quota's size is unpublished. Confirm before every run (P-13) |
| The pilot's answer key sits in a local folder next to the input files | Ignored by git; access rules can only be tested once Databricks identities exist (Phase 3) |
| The full checker's protected values are plain fingerprints and it holds all data in memory | A stand-in only. Core checks also run in Spark SQL; keyed tokens and the other checks are still needed |
| The pilot's live `monitoring` tables hold facts about the answer key (D-070) | Decided (D-073): that catalog is left unused and never given to detection or agent identities |
| Synthetic data still carries clues: payment counts, share of companies, no planted story in the first 90 days | Reported in every validation report; decide before measuring any detector |
- The current data cannot be rebuilt from the repository.
- Least privilege is not met: Salesforce System Administrator, Supabase `postgres`, and a Databricks admin token on this computer.
- Still open from earlier: no code version or cost recorded on real runs, no job alerts, one deploy target, unpinned libraries, no Claude timeout, notebook and terminal approval cannot detect a changed draft.

## 8. Scale: today against the target
10 million transactions (the target since D-083) is about **101 times** today's 99,502; 1 million accounts is about **47 times** today's 21,469. Today's data spans 63 days with a median of 5 rows per account. Nothing about performance at target size has been measured. The saved Gemini report shows about 153 seconds and $0.16 per account on 21 accounts; that does not describe the new design.

## 9. Open issues
1. Both main Databricks jobs are failing (7.2). The weekly canary is still scheduled and will likely keep failing.
2. Findings 7.3 and 7.4 are not fixed.
3. The workspace is shared with other projects; their effect on the daily quota is unknown.
4. The existing version and the new platform would share Databricks, Supabase and Salesforce. Separation is not decided (D-037).
5. 6 drafts wait for review; no decision has ever been recorded on the live tables.
