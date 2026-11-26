# Phase 2 - inspection results and build plan

**Status (2026-11-26): changes C1 to C3 and plan steps 1 to 3 were approved and done on the owner's computer ("build it on my computer only. Stop before using Databricks"). Steps 4 to 7, in Databricks, are NOT done and need approval. Results: [PHASE2_REPORT.md](PHASE2_REPORT.md).**

Words used: a **catalog** is the top-level container in Databricks, a **schema** is a group of tables inside it, a **volume** is a folder for files, a **Delta table** is Databricks' table format, **Parquet** is a compact data file format.

## 1. What the workspace has (checked with read-only requests, 2026-11-26)
| Item | Found | What it means |
|---|---|---|
| Compute | Serverless only: no classic clusters. One 2X-Small SQL warehouse (stopped when idle after 10 minutes) | Only serverless jobs, notebooks and the warehouse can be used |
| Data platform version | Databricks SQL 2026.46; session time zone UTC | Dates are derived in UTC |
| New platform catalog | No `aml_platform_*` catalog exists | Nothing to overwrite |
| Designed tables | None exist. The `workspace` catalog holds only the existing version (10 tables and views) and an empty schema | Nothing to overwrite |
| Volumes | None in `workspace`; 8 managed volumes exist in other catalogs | Volumes work in this workspace |
| Right to create a catalog | The signed-in user is a workspace admin and created the existing catalogs. The permission listing did not show `CREATE CATALOG` | **Likely, not proven.** Only trying it proves it |
| System tables | Billing, compute, job-run and storage tables are readable | Compute use can be measured afterwards. Billing rows may arrive late (delay not measured) |
| Existing data size | `transactions`: 99,502 rows in 773,925 bytes (about 7.8 bytes per row) | Not a guide for the new, wider tables |
| Scheduled jobs of the existing version | The weekly canary and the daily report refresh are both still scheduled | They use the same daily quota. Not changed |
| Shared use, last 60 days | Job compute: 7.3 DBU for this project, 191.5 DBU for other work in the same workspace. Busiest day: 59.4 DBU | The quota is shared. A DBU is Databricks' unit of compute use |
| This computer | Drive E: 9.4 GB free. Drive C: about 1.2 TB free | Local generation is a possible fallback |

## 2. Free Edition limits that matter here
From [Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) (updated 2026-11-16) and [serverless limitations](https://docs.databricks.com/aws/en/compute/serverless/limitations) (updated 2026-11-23):
- Serverless compute only, of limited size; one 2X-Small SQL warehouse; at most 5 job tasks at once.
- Going over the fair-use quota **shuts down compute for the rest of the day** (in extreme cases the month) for the whole workspace, so other work stops too. Data is kept. **No numeric quota is published.**
- No guaranteed reliability; internet access from compute is restricted to trusted domains.
- No RDD APIs; only Spark Connect APIs; no `df.cache()` on the environment versions below 5; no Spark UI or Spark logs; streaming only in "process what is there, then stop" mode.
- DBFS access is limited: files go in volumes or workspace files.
- A serverless workspace can create a catalog with default storage using plain `CREATE CATALOG`, given the privilege ([default storage](https://docs.databricks.com/aws/en/storage/default-storage)). Deleted data keeps using storage during a 7-day recovery window.

## 3. Changes to the approved Phase 1 design (need approval)
### C1 - Where do the requested AML alerts go?
Phase 2 asks for generated alerts. In the approved design `gold.alert` is **output of detection** (Phase 7), and none of the 23 data feeds carries alerts.

| Option | Good | Bad |
|---|---|---|
| 1. Add **historical alerts from a pretend older monitoring system**: `silver.alert_history` and `silver.alert_history_transaction`, with two feeds. Made by their own noisy process, mostly false positives, dated before the activity being tested **(recommended)** | Meets the requirement; gives investigators realistic history; `gold.alert` stays honest | 51 tables become 53 and 23 feeds become 25 |
| 2. Fill `gold.alert` from the generator | No new table | Pretends detection ran, and would copy the answers into detection output |
| 3. No alerts until Phase 7 | No change | Does not meet the Phase 2 requirement |

### C2 - Recording generator runs
`monitoring.pipeline_run.layer` allows only BRONZE, SILVER, GOLD, DETECTION and ALERTING. **Proposed:** add `GENERATION`. The alternative is a separate run table, which duplicates the same facts.

### C3 - Two lists Phase 1 left open
The generator needs both now.
- **Reason an alert or case was opened** (`case_type`, and the alert reason in C1): CASH_ACTIVITY, FUNDS_MOVEMENT, KYC_REVIEW, SCREENING_REVIEW, TRADE_DOCUMENT_REVIEW, DIGITAL_ASSET_ACTIVITY, LARGE_PURCHASE, EXTERNAL_REFERRAL. Deliberately not typology names, so history cannot name the answer.
- **Role in a test scenario** (`eval.scenario_entity.entity_role`, ground truth only): SUBJECT, CONTROLLER, SOURCE, CONDUCTOR, PASS_THROUGH, COLLECTOR, DESTINATION, FACILITATOR, SHARED_RESOURCE, SCREENED_PARTY.

Both would get a CHECK rule.

## 4. Choices inside the approved design (no change needed)
- **Output:** Parquet files of text columns in a volume, one folder per feed and batch. This is the "partitioned Parquet output" you asked for; Phase 1 left the file format to Phase 2. Tables stay unpartitioned (D-049).
- **Batches and safe restart:** each batch is rebuilt exactly from the seed and batch number. A small receipt file (row counts and fingerprints) is written **last**. On restart, a batch with a matching receipt is skipped; one without it is regenerated. A run refuses to write over output made with different settings.
- **Pilot size:** 1,000 customers, 2,000 accounts, 10,000 payments, as you asked. It is smaller than the S0 step in D-052 (20,000 payments), so it is recorded as an extra first step, "P0". Sessions, crypto events and other records are extra to the 10,000.
- **Scenario mix:** for each of the 12 typologies, 2 laundering scenarios (different variants: one for development, one held back) and at least 5 innocent look-alikes for each, so 24 and 120. This is far more planted activity than is realistic.
- **Leakage tests:** run and reported at pilot size, but too small to prove anything (Phase 1 counts them from S1).
- **Not testable yet:** refusing other software identities access to `eval`. Those identities come in Phase 3. The pilot runs as the admin.
- **Obviously fake personal data:** invented names, `example.com` e-mails, ID numbers in a made-up format, and network addresses from the ranges reserved for documentation.

## 5. Build plan (after approval)
| Step | What happens | Where |
|---|---|---|
| 1 | Record the approvals; apply C1-C3 to `model_spec.py` and its tests | This computer |
| 2 | Write the generator in a **new folder `aml_platform/`**, kept apart from the existing `aml_copilot/`; update the "edit code only in aml_copilot/" rule in CLAUDE.md | This computer |
| 3 | Tests, then the whole pilot locally: same seed gives same data, restart works, checks catch deliberately broken data, no answer words outside the answer key | This computer |
| 4 | **Proof step:** create catalog `aml_platform_dev`. If refused, stop and ask (the fallback is D-046 option 2) | Databricks |
| 5 | Create schemas `landing`, `eval`, `monitoring`, one volume, and only these tables: `eval.scenario`, `eval.scenario_entity`, `eval.scenario_record`, `eval.leakage_check`, `monitoring.pipeline_run`, `monitoring.data_quality_result` | Databricks |
| 6 | Run the pilot **once**, as a one-time serverless run submitted directly | Databricks |
| 7 | Check the files with Spark SQL; measure time, bytes, rows and compute use; run the restart test once | Databricks |
| 8 | Validation report and scaling assessment; update documents; **stop** | This computer |

**Not touched:** the existing `workspace` catalog, its jobs, schedules and app, Supabase and Salesforce. The existing `databricks.yml` is **not** deployed, because that would redeploy the existing jobs. No Bronze, Silver or Gold tables are created (Phase 3 and later).

## 6. Risks
| Risk | Handling |
|---|---|
| The quota is shared and has no published number | One small run; stop at the first quota error; do not retry in a loop |
| Catalog creation is refused | Stop and ask |
| Compute-use figures arrive late | Report run time and bytes immediately; say "not available yet" for anything missing |
| A small pilot does not predict the full run well | State estimates as estimates; recommend measuring again at 200,000 payments before anything larger |
