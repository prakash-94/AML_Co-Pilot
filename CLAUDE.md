# CLAUDE.md - AML Investigation Copilot

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Facts in this file and in DECISIONS.md and FLOW.md were checked against the code, tests, docs, README and git history on 2026-11-19. Where the repository does not say why something was chosen, the text says UNKNOWN. Never replace UNKNOWN with a guess; ask the owner.

## What this project is (plain English)
A tool for bank investigators. Someone gives it one flagged account number, and it gathers the facts about that account, checks them against written descriptions of known money-laundering patterns, and drafts the text of a Suspicious Activity Report (SAR) for a person to review. A SAR is the report a bank files with the regulator when it sees suspicious activity.

It never files a report and never decides anything: a person reads the draft and approves, rejects or escalates it, and only a supervisor can approve. All data is synthetic, and this is a portfolio project, not a compliance product.

## One-line architecture
Account id -> Evidence (3 data systems + rule-based risk score) -> Typology match (RAG: look up red flags in documents, then a model judges) -> Narrative (model drafts, code checks) -> Fact check (model must quote proof, code verifies) -> Human reviewer (approve / reject / escalate)

## Tech stack (one line of why each)
- Python 3.11: the project requires 3.11 or newer (`pyproject.toml`). Why 3.11 and not newer: UNKNOWN.
- LangGraph: each agent, and the chain of agents, is a graph of steps that can stop early on an error (`agents/investigation.py`). Why LangGraph rather than another tool: UNKNOWN.
- Pydantic: describes and checks the shape of every model answer and every stored record (`agents/models.py`, `service/models.py`). Why Pydantic: UNKNOWN.
- ChromaDB + sentence-transformers (`all-MiniLM-L6-v2`): stores and searches the typology documents on the job's own machine with no API key and no per-call cost (D-007).
- Google Gemini on Vertex AI (3.5 Flash summarizes, 3.1 Pro judges, writes and fact-checks) and Anthropic Claude (Haiku 4.5, Sonnet 5), chosen per run (D-010, D-021, D-026).
- Databricks (Delta tables, jobs, Lakeflow pipeline, Asset Bundle, Apps): where everything runs (D-017).
- Salesforce (`simple-salesforce`), Supabase Postgres (`psycopg2`), Databricks SQL (`databricks-sql-connector`): the three data sources. Why these three systems: UNKNOWN.
- FastAPI: serves the review web page (`dbx/webapp.py`). Why FastAPI: UNKNOWN.
- tenacity: retries only errors known to be temporary (`ingestion/retry.py`).
- structlog: structured logging (`logging_config.py`).
- pytest, ruff, gitleaks, GitHub Actions: tests, linting, secret scan, automated checks on every push (`.github/workflows/ci.yml`).

## Folder map
- `aml_copilot/ingestion/` fetches the three data sources, merges and cleans them, and follows money to linked accounts.
- `aml_copilot/detection/` the two rule detectors (structuring, layering) and the 0-100 risk score. No model is used here.
- `aml_copilot/agents/` the evidence, typology and narrative agents, the chain that runs them (`investigation.py`), and the model-client factory (`llm.py`).
- `aml_copilot/retrieval/` cuts the typology documents into pieces, stores them in ChromaDB and searches them.
- `aml_copilot/guardrails/` the fact check (`faithfulness.py`) and free exact checks (`consistency.py`).
- `aml_copilot/evaluation/` measures the pipeline against known right answers and runs the weekly health check (the "canary").
- `aml_copilot/service/` the rules around a job (run once, daily limit, final decisions), the audit log, and the Delta table storage.
- `aml_copilot/dbx/` the Databricks glue: job entry points, review logic, the web page's server and page files (`static/`).
- `aml_platform/` the NEW platform, kept apart from the existing app (D-056). So far: `generator/` makes the synthetic data, `quality/` checks it, `bronze/` loads it as it arrived (Phase 3; ran in Databricks: 240,363 rows in 25 tables; all 240,363 stored rows matched their source files, see docs/platform/PHASE3_BRONZE_PLAN.md section 12), and `cloud/` runs the pilot in Databricks (the normal data ran there up to 6,000 customers, 120,000 payments, and passed, see docs/platform/NORMAL_DATABRICKS_PLAN.md sections 11 and 12; the full checker holds all data in memory, which blocks much larger sizes). Its output goes to `local_data/` (ignored by git, because it includes the answer key). `silver/` (Phase 4) turns Bronze into clean, typed, linked Silver tables, hides personal data behind keyed tokens and quarantines rows it cannot trust: ran in Databricks on 2026-12-03 (240,363 Bronze rows became 249,387 Silver rows, 0 rejected, 388 checks passed, and every value matched its Bronze text; see docs/platform/PHASE4_SILVER_PLAN.md). `gold/` (Phase 5) calculates facts for AML analysis from Silver, using for each day only what had been recorded by then: stage 5A ran in Databricks on 2026-12-04 (1,246,520 rows in 9 tables; same as the rehearsal); stage 5B (profiles, pattern values, past alert and case numbers, a separate sensitive area) ran and passed in Databricks on 2026-12-05 on the third run (build 3: 18 tables, 1,576,016 rows; build 2 is marked failed, C-063); Phase 5 was accepted on 2026-12-05; see docs/platform/PHASE5_GOLD_PLAN.md, and docs/platform/PHASE5_HOW_GOLD_SUPPORTS_AML.md for what the values are for. `detection/` (Phase 6) finds suspicious patterns with fixed rules, no AI language model: a slow path over Gold records findings, evidence and scores; a fast path decides each payment from facts in memory; only `detection/evaluation/` reads the answer key. Stage 6A (structuring, layering, money mules) runs on this computer only; see docs/platform/PHASE6_DETECTION_PLAN.md and FLOW.md section 14. Stage 6C-4 group 4a (2026-12-09, D-160, D-161) added `gold/f2/` (F2 tables: rolling and burst signals, baselines, flow links and paths, built in Python beside F1's, with their own checks and independent calculation), `proofmatrix.py` and `f2rehearsal.py`; evidence in docs/platform/PHASE6C_G4A_REPORT.md (F1 past-day proof: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af`; F2 past-day proof: 36 of 36; month ends only). Gate G4a has not been accepted: open requirements include those in section 11 of that report.
- `typology_docs/` the written knowledge base: 7 laundering patterns and the SAR writing standard.
- `databricks/` the job scripts, review notebook, reporting SQL and web-app launcher; `databricks.yml` defines everything deployed.
- `scripts/` helper commands: deploy, copy secrets, review from a terminal, run the page locally.
- `tests/` one test file per area, using fakes instead of real systems.
- `docs/` `databricks.md` (set-up and operation). `phase0-checklist.md` is a leftover from the Google Cloud setup.
- `evaluation_results/`, `sample_runs/` saved measurement reports and example run outputs.
- Root: `README.md`, `seed_high_risk_accounts.py`, `generate_salesforce_customers.py`, `customer_profiles*.csv`, `.env.example`.

## How to run it
- Install: `py -3.11 -m venv .venv`, activate it, then `pip install -r requirements.txt`. Copy `.env.example` to `.env` and fill it in.
- Run one investigation: `python -m aml_copilot.agents.investigation ACC-H-00000` (needs `.env`).
- Test: `pytest -q` (no network, no keys needed).
- Lint: `ruff check aml_copilot tests seed_high_risk_accounts.py` (the same command the CI uses).
- New platform, make the pilot data (safe to run again after a stop): `python -m aml_platform.generator run --out local_data/pilot_p0`.
- New platform, add data in parts (D-074): `python -m aml_platform.generator run --out <folder> --recipe half --parts 1`, then the same with `--parts 2`. Two half-size parts are the size of the pilot.
- New platform, make "normal" data (D-080, D-084): `python -m aml_platform.generator run --out <new folder> --recipe normal` (4,000 customers; `normal-half` is half). The owner approved testing it up to 6,000 customers on a laptop (D-088). From 10,000 customers the hint tests block: read docs/platform/NORMAL_DATABRICKS_PLAN.md section 12 first.
- New platform, check that data and write a report: `python -m aml_platform.generator check --out local_data/pilot_p0`. After any change to the generator or the data model, use a new output folder.
- Making data larger than the pilot (1,000 customers, 2,000 accounts, 10,000 payments) needs the owner's approval.
- Databricks (new platform): `python -m aml_platform.cloud.launch show` is safe (no network). `... run --step normal1|normal2|normal3 --yes-use-databricks` uses a daily quota shared with other work: only after the owner approves that run. See docs/platform/NORMAL_DATABRICKS_PLAN.md.
- Bronze, rehearse on this computer (stand-in, not Databricks): `python -m aml_platform.bronze.local --data local_data/normal_6000 --out <new folder>`.
- Bronze in Databricks: `python -m aml_platform.bronze.launch show` is safe; `... run --step bronze1|bronze2|verify --yes-use-databricks` only after the owner approves that run. See docs/platform/PHASE3_BRONZE_PLAN.md.
- Silver, rehearse on this computer (stand-in, not Databricks): `python -m aml_platform.silver.local --data local_data/normal_6000 --out <new folder>` (about 15 to 25 minutes). Silver in Databricks: `python -m aml_platform.silver.launch show` is safe; `... run --step silver|verify --yes-use-databricks` only after the owner approves that run. It needs the Databricks secret `aml_platform` / `token_key` (it exists; never overwrite it, that would change every token). See docs/platform/PHASE4_SILVER_PLAN.md.
- Gold, rehearse on this computer (stand-in, not Databricks): `python -m aml_platform.gold.local --data local_data/normal_6000 --out <new folder>`; it saves its Silver, so a later try can use `--silver <that folder>`. Real Spark practice (needs `local_data/spark_env` and Java 17, with JAVA_HOME and PYTHONPATH set): `local_data/spark_env/Scripts/python.exe -m aml_platform.gold.spark_local`.
- Gold in Databricks: `python -m aml_platform.gold.launch show` is safe; `... run --step gold2 --yes-use-databricks` (builds all 18 tables, 5A and 5B, under a new number) only after the owner approves that run. Steps `gold` and `gold2` have both succeeded, so neither runs again.
- Detection, on this computer: `python -m aml_platform.detection.local --silver <saved Silver folder> --gold <Gold folder> --out <new folder>` (builds Gold once, then reuses it). Scoring, only after the deciding code is committed and pushed: `python -m aml_platform.detection.evaluation.program --run <that folder> --data local_data/normal_6000`. Never change a limit after seeing scores without saying so (D-123, D-126). Find the cause of false alarms on the development datasets only: `python -m aml_platform.detection.evaluation.diagnose --gold <Gold folder> --data <dataset folder>` refuses every other dataset (D-133).
- Stage 6C (local only): `python -m aml_platform.vault verify` prints the sealed-seed commitments (never a seed); migrations are in `aml_platform/migrations` (apply, roll back the last, history; strict order; an applied migration that was rolled back is never applied again; a registry in the earlier format is refused, D-165; M003 owns the ten F2 tables, and apply refuses before anything when a not-started migration's tables already exist, D-166); the sanctions blocking policy is docs/platform/SANCTIONS_BLOCKING_POLICY.md (D-143: a name never blocks).
- Stage 6C data (D-144, D-150; 545 days, 121,120 payments per part, so a three-part development dataset is far above the pilot size and needs the owner's approval before it is written): `python -m aml_platform.generator run --out <new folder> --recipe c6-dev --parts 3` (6C-A; add `--seed 62000001` for 6C-B). A finished dataset is locked with `... lock --out <folder>` (clean, committed tree only) and checked with `... verify --out <folder>`; a locked dataset is read-only. Never make sealed datasets from here (their seeds are in the vault). Scenarios are described as data in `aml_platform/generator/c6/` (vocabulary in `docs/platform/C6_TEMPLATE_VOCABULARY.md`; 108 development templates; `plan.py` decides who plays what and when, `plant.py` writes it, D-149 to D-151; customers connected by family or business ties only play one typology; c6 payments can be recorded late and what is not recorded by the period's end is in separate `late-0000.parquet` files, D-152); the capacity worksheet is `python -m aml_platform.generator.c6.capacity` (development seeds only; it refuses any other). the c6 statistics and leakage figures are `python -m aml_platform.quality.validation --data <folder>` (separate from the checker; the pooled payment margin fails and is reported as failed, D-153). Bronze and Silver read DM2 only when their `Places` say `data_model="DM2"` (default DM1); listed identifiers are tokenised by type (`docs/platform/IDENTIFIER_PRIVACY.md`).
- Stage 6C-3 (D-158): after making and checking `local_data/c6_a` and `c6_b`, run `python -m aml_platform.quality.acceptance --data <folder>` (story counts and fairness), lock, then `python -m aml_platform.rehearsal --data <locked folder> --out <new folder>` (Bronze, Silver and Gold on this computer; stops itself below 10 GB free disk or after four hours). Gold again from a saved Silver, without Bronze or Silver (D-159): add `--gold-from <earlier rehearsal folder>`.
- Stage 6C-4 group 4a (D-160, D-161): month-end proofs, one fresh session each: `python -m aml_platform.proofmatrix --data <locked dataset> --from <earlier rehearsal> --out <new folder> --shard 1/2`; Gold F2 built and proved from a saved Gold: `python -m aml_platform.f2rehearsal --data <locked dataset> --from <earlier rehearsal> --out <new folder> [--days 2026-06-30,...]`. F2 is built only on c6 datasets A and B; DM1 data is used only to test that nothing old changed. A new F2 build is marked succeeded only when every table and the catalog read back as computed (D-164). Since D-166 the F2 tables come from migration M003; a build goes STARTED, SUCCEEDED, and may be ROLLED_BACK (final in the database where it is done, not in copies saved earlier; no row is deleted); `gold/f2/lifecycle.py` holds `serving_build` (current F1 and F2 code, and F1's input fingerprint still matching: each Silver table's row count and latest load time, not its content) and `proof_build` (history); one writer per process and database, on the local stand-in only.
- Held-out templates (D-154): `python -m aml_platform.heldout build writer|reviewer`, `probe` (tests the program's restrictions, no AI; rerun after any app update), `preflight` (owner only, signed in), `command`, `check`, `seal`, `verify`, `collect`, `audit`. Only the owner starts a writer or reviewer session, with the printed command, never as a helper of the development session. As the development session, never open `AML_heldout_writer/out`, its check report, the reviewer's `heldout/` or `report/`, or the vault.
- Stage 6C practice run (D-156, local stand-in, at most 10,000 payments): `python -m aml_platform.dryrun --out <new folder> [--payments N] [--lock]`; `... compare <folder> <folder>`. The fast path blocks on identifier matches in c6 data; the findings use no identifiers (C-087).
- Rebuild the document index: `python -m aml_copilot.retrieval build`.
- Measure quality (spends money unless you omit `--yes`): `python -m aml_copilot.evaluation run --yes --cap 3`.
- Deploy to Databricks: `python scripts/dbx_deploy.py validate` then `deploy`; start the page with `run copilot`; run one account with `run investigate --params account_id=ACC-H-00000`.
- Try the page on your own machine: `python scripts/run_local_app.py`, then open http://localhost:8000.
- Review without the browser: `python scripts/dbx_review.py list | show <id> | approve <id> --comment "..."`.
- Accounts to try: `ACC-H-00000` (both patterns, high), `ACC-L-*` (layering), `ACC-S-*` (structuring), `ACC-N-*` (normal, ends as no action).

## Hard rules (never break)
- Do all new work on the branch `production-hardening`. Never commit, merge or push to `main` unless the owner gives permission for it. Check the current branch before every commit (D-036).
- Never put passwords, keys or tokens in any file or chat. Never print or open the values in `.env`.
- Never read or show the hidden `ground_truth_label` column to any agent (D-005).
- Never let a missing data source look like "all clear": it must end as `incomplete` (D-006).
- Never trust a model's output on its own: code must check it, and a person reviews every draft (D-002).
- Never store or return raw transaction rows in a result; `InvestigationResult` has no field for them (`service/models.py`).
- Never file or send anything to a regulator; an approval only means "approved as a draft for manual filing".
- A new account or service on the new platform gets only what it needs from `gold`: nothing from `gold_sensitive`, `silver_restricted`, `bronze`, `landing` or `eval`, and never `silver.kyc_profile` itself. Each grant needs the owner's approval and a test that a forbidden read is refused (D-120).
- Validate every account id with `validate_account_id` before it reaches SQL or SOQL (`ids.py`).
- Edit the existing app's code only in `aml_copilot/` and the new platform's code only in `aml_platform/` (D-056). `databricks/app/aml_copilot/` is a build copy, ignored by git (`scripts/build_app.py`).
- In the new platform, nothing that detection reads may name or point to the answer key (D-045); this includes monitoring results and row counts (D-070). Never make generated payments depend on whether they are planted, except through the behaviour of the pattern itself (D-061).
- In the new platform, a part's data must never depend on how many parts exist, and a finished part is never rewritten (D-074, D-075). The pilot's fingerprint test changes only with a decision.
- Never move or delete the Git tag `gen-v0.1.0-pilot`. Generator `0.1.0` with data model DM1 stays reproducible and its pinned fingerprints and column lists stay unchanged; stage 6C adds generator `0.2.0`, DM2 and profile `c6` beside it, never over it (`docs/platform/GENERATOR_VERSIONS.md`, D-144).
- Databricks job scripts must not call `sys.exit(0)`: Databricks reports it as a failure (C-010).
- Do not state a measured number you did not measure. Write "Not measured yet".

The state of the whole project, what works, what fails and what is not built: `docs/platform/READINESS_REPORT.md` (2026-12-08). It is not production-ready.

## Testing rules
- Every new feature or bug fix comes with tests, written in the same task.
- Before any git push, run the FULL test suite. If anything fails, fix it first. Never push with failing tests.
- After each run, tell me the total number of tests and how many are new. The count only goes up. If a test is removed, explain why in DECISIONS.md.
- Tests must not need the internet, real keys or real data. Use fakes.
- Test command: `pytest -q`
- **Authoritative baseline (measured 2026-12-06, stage 6C-2 step 0A):** 1,688 passed, 0 failed, 0 skipped, 1 warning (from a third-party package) in one full run on a clean copy of commit `5b1440e` (tag `gen-v0.1.0-pilot`), 28 min 10 s. The sorted test ids are `docs/platform/TEST_BASELINE_IDS.txt`; each step is compared by id, not by count alone (`docs/platform/TEST_BASELINE.md`).
- **Earlier clean-commit full run (2026-12-11):** a clean copy of commit `4159606d1b428e1e5aa7f849d83c130eed3d1451` (holds S1 and S2): 2,549 passed, 0 failed, 0 skipped, 1 warning (third-party `starlette` deprecation), 35 min 12 s; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed; none of the 1,688 baseline ids missing (`docs/platform/TEST_BASELINE.md`).
- **Since then (stage 6C-4 step S3, D-166, and the M003 rollback test; not committed when written):** a full run of the 12 S3 files as an uncommitted patch over `9c63b77` gave 2,636 passed, 0 failed, 0 skipped, with both Ruff commands clean (87 cases added). The rollback test adds 21 cases; it passed within a seven-file subset (480 passed). **Full regression run before the commit (2026-12-12), with both:** the 12 S3 files and `tests/test_platform_f2_rollback.py` as an uncommitted patch in the validation copy `E:\AML_s3rb_check` (detached at `9c63b77`, using the existing `E:\AML\.venv`): 2,657 passed, 0 failed, 0 skipped, 1 third-party Starlette deprecation warning, 35 min 59 s; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed. After that run, comment and description text changed in `aml_platform/migrations/versions.py` and `tests/test_platform_f2_migration.py`; no implementation logic changed, based on the reviewed diffs. The 2,657 result remains an uncommitted-patch validation, not a clean committed-tree validation. Test ids: `9c63b77` 2,549, patch 2,657, 108 added, 0 removed; against the 1,688 baseline, 969 added, 0 removed. This validated an uncommitted patch, not a clean committed tree: at that time no clean-copy run included S3 or the rollback test. Not covered: datasets A and B, Databricks, a fresh environment, GitHub's automated checks, a secret scan; the documentation edits and the uncommitted Spark work (files, tests and decision text) were not in the validation copy. It does not accept group 4a or Phase 6C-4.
- **Latest clean-commit full run (2026-12-12):** commit `fbde5e29fe226e672e458fcf0dfdc6372659d56a` (tree `20cca258b20f1836c2f1968b4aebcd9685287114`; S3 and the M003 rollback test) in a clean clone, with the existing Windows `.venv` (Python 3.11.9, not a fresh installation): 2,657 passed, 0 failed, 0 skipped, 1 third-party `starlette` deprecation warning; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed; no test ids added or removed against the 2,657 run before the commit, and none of the 1,688 baseline ids missing; Gitleaks 8.30.1 found nothing in the seven commits `7e931af` to `fbde5e2`, the 124-commit branch history or the 403 committed files. Elapsed 81 min, about 48 of them in computer sleep or standby, so not active test time. Not covered: Databricks, datasets A and B, GitHub's automated checks. It does not accept group 4a or Phase 6C-4 (`docs/platform/TEST_BASELINE.md`).
- Earlier record: baseline on 2026-12-06 (stage 6C step 6C-1 with detector D5): 1,688 tests, all passed in one full run on a clean copy of commit `f8e57df` (20 min 45 s; 57 new). Earlier the same day (stage 6B with detector D4, commit `912443f`): 1,631 tests, all passed in one full run on a clean copy (20 min 42 s); `ruff check .` clean. This is the number the count must not go below. (Earlier the same day: 1,609 at D3; Phase 6 stage 6A with detector D2, branch `production-hardening`: 1,603 tests, all passed in one full run on a clean copy of commit `99aa5e9` (28 min 14 s; full runs have taken 12 to 57 min); `ruff check .` clean. This is the number the count must not go below. (2026-12-05: 1,515 at Phase 5; stage 6A added 84, detector D2 4.) (2026-11-19: 577; then 51 in `tests/test_data_model.py`; then 512 in `tests/test_platform_*.py`, 162 of them Bronze; 2026-11-29: 1,140; Silver added 155, its value check 49; Gold 5A added 100; 1,444 on 2026-12-04; Gold 5B added 54, the practice-area fix 3, the rounding fix and one-run unlock 11, the Phase 5 review 3.)
- The data design is defined in `docs/design/model_spec.py`; after changing it run `python docs/design/model_spec.py` (it also writes `DM2_ADDITIONS.md`). DM1, the original data model, is frozen: pinned by `tests/test_platform_versions.py` and `tests/dm1_baseline.json`, and every change goes into the DM2 section only (D-144), then the tests. This design file lives outside `aml_copilot/` on purpose: it is not application code.
- A test that touches settings must not leak into the real environment: `tests/test_dbx.py` has an automatic fixture, `private_environment`, for that.
- To run one test: `pytest tests/test_webapp.py::test_a_request_with_no_identity_is_401 -q`.

## Code style rules
- Comments explain WHY, not what. No comment that repeats the code.
- Every function has a short docstring: purpose, inputs, output, errors.
- Link non-obvious choices to the decision, for example "# See D-004".
- No commented-out code, no stray prints, no unexplained magic numbers.
- Small functions with clear names. Run the linter before every commit (`ruff check ...`, above). Whether a code formatter is also meant to be run: UNKNOWN (none is configured).
- Line length is 100 characters (`pyproject.toml`).

## Memory files
- DECISIONS.md = every choice, the options rejected, and the challenges
- FLOW.md = the whole flow, which file/function runs when, and why
- README.md = the public summary; docs/databricks.md = how to deploy and operate

## Rules for Claude
1. For anything non-trivial, show a short plan first and wait for my approval.
2. After every feature or fix, update DECISIONS.md and FLOW.md in the same task.
3. Add a DECISIONS.md entry whenever a choice is made: options considered, what we picked, why, and the trade-off. Add a Challenge entry for every bug or blocker that took real effort.
4. Keep FLOW.md in sync with the code: steps, file names, diagram.
5. Explain in plain English. I am not a programmer. Define any technical word the first time you use it.
6. If you do not know why a past choice was made, write UNKNOWN. Never invent a reason.
