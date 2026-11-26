# Implementation roadmap (a PLAN; each phase starts only when the owner authorizes it)

No durations are given: nothing yet shows how fast the work will go. Every phase ends with the report in PROJECT_MASTER.md rule 2, tests, updated documents, and a stop.

## Recommended way through the phases
Take **three typologies first (structuring, layering, money mules)** and **small data** through Phases 2 to 7, so one path works from raw data to alerts. Then add the other nine and increase the volume step by step (for example 1%, 10%, then 100% of target, only while Free Edition allows). All 12 typologies and the full targets stay the goal. This is a recommendation, not a decision.

## Blockers and carried-over work
| Item | Needed by |
|---|---|
| (Done 2026-11-26) New Databricks token and read-only inventory | - |
| Decide what to do about the two failing jobs of the existing version, including the weekly canary that is still scheduled (P-12) | Any time; separate from Phase 1 |
| Check the Free Edition quota shared with the other projects in the workspace (P-13) | Before Phase 2 generates data in Databricks |
| Decide D-037 (keep the new version apart from the live one) and give the new platform its own schemas | Before anything is written online (Phase 2 or 3) |
| Pin library versions for any new job, after the version clash that broke the canary | Phase 3 |
| Fix "failed search looks all clear" (D-038) | Before any new monitoring uses that logic (Phase 6 at the latest) |
| Remove the answer clues | Designed in Phase 1, built in Phase 2 |

## Phases
| Phase | Goal and main deliverables | Decide first | Done when | Main risk |
|---|---|---|---|---|
| 1 Data architecture and Salesforce planning (**design delivered 2026-11-26, awaiting approval**) | Documents only: data model (14 datasets), keys and relationships, neutral id scheme, leakage rules, ground-truth isolation, schema names, size and time-period settings, old-to-new field map, who owns historical and live cases | See DECISION_LOG.md | Owner approves the design; every dataset has keys, owner and data-quality rules | Designing more than a first slice needs |
| 2 Synthetic data | Repeatable generator (same seed, same data), in the repository; linked entities; typology event sequences; innocent look-alikes; bad records on purpose; answer key written separately | Tool (Python or PySpark), where it runs, how patterns are kept independent of detector thresholds | Checks pass: keys, links, volumes, and a leakage test showing no single non-behaviour field predicts the answer | Data too easy, so results look unrealistically good (today's data already is: IMPLEMENTATION_STATUS.md 7.4). Normal accounts need cash deposits, transfers to counterparties and other innocent look-alikes |
| 3 Bronze | Raw tables with batch id, ingestion time, source, bad-record capture | Loading method; new tables only | Row counts reconcile with the generator; rerun does not duplicate | Free Edition quota |
| 4 Silver | Cleaning, de-duplication, standard types, link checks, currency and time normalization, quarantine, PII protection | Masking method; quality rules | Quality report; quarantined rows counted and explained | Quietly dropping rows |
| 5 Gold and features | Customer, account and transaction features and risk inputs; network edges | Feature list and time windows | Features tested on small hand-checked cases; no answer key reachable | Using future information or the answer |
| 6 Detection | Rules first for the first three typologies, then the rest; explainable scores; optional ML compared fairly | Scoring method; whether ML is used | Precision and recall on held-out cases, reported as synthetic regression results; D-038 fixed | Rules and data designed to match each other. Hawala and similar are only partly visible in transaction data. A sanctions list must be made up, not real names |
| 7 Multi-customer monitoring | Scheduled batch, risk at three levels, alert priority, duplicate handling, queue | Alert volume limit and priority rules | Measured throughput and run time at each size | Too many alerts to investigate |
| 8 Near real time | Small frequent batches with `AvailableNow`, measured delay | How "near" real time must be | Delay measured from arrival to alert | Free Edition may not allow what is needed |
| 9 Multi-agent investigation | Nine defined agents with typed inputs and outputs, routing, state; guards kept | Which agents call a model; spending cap | Tests with fake models; evaluation on data without clues; cost and time per case measured | Cost and delay; hostile text in data reaching a model |
| 10 MCP | Databricks read-only tools; Supabase tools; authorization, validation, audit | Which tools, which identity | Tests show forbidden requests are refused; no free-form SQL | Giving a model too much access |
| 11 Supabase case management | Cases, assignments, status, comments, review history, approval rules, row security | New project or same one (Free allows 2 active); audit trail home | Role tests; append-only history; the existing table untouched | Weakening the current audit protection |
| 12 Dashboards | Investigator and supervisor views on real connected data | Web technology and hosting | Every number traced to a query; "Not measured yet" where unknown | Free Edition app limit (3, up to 24 hours) |
| 13 Git, CI/CD, containers, deployment | Checks on the branch, separate targets, containers where useful, monitoring, secrets | Whether Kubernetes is justified; hosting and budget | A repeatable deployment and rollback shown | Paid services needed |
| 14 Testing, security, optimization | End-to-end tests, threat review, performance tuning from measurements | Targets to meet | Report of measured results and remaining limits | Claiming more than was tested |

Section 14 of the master prompt (professional practice) is not left to the end: tests, secrets handling, logging and access rules apply in every phase.

## How the earlier approved plan fits (if the owner agrees)
| Earlier item | Where it would go |
|---|---|
| Step 1 cut-off money trail (D-038) | Before or in Phase 6 |
| Steps 2-4: Claude timeout, approval hash, version and cost records | Phases 9, 11 and 13 |
| Steps 5-8: case PDF, summary PDF, timed trial (D-031, D-033, D-034) | **Not in the new prompt. The owner must say whether to keep them** (natural home: Phase 12) |
| Steps 9-12: quality gate, privacy, operations, scale | Phases 6, 4 and 14, 13, 7 and 14 |
| Step 13: outdated documentation | As each area is replaced |
