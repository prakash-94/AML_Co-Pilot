# FLOW.md - how the system works, start to finish

How to read this file
- Every file and function name below was checked against the code on 2026-11-19, and the call order was re-checked line by line on 2026-11-23 (see "Corrections made on 2026-11-23" at the end). "D-0xx" points to DECISIONS.md (the choice and why), "C-0xx" to its challenge log.
- UNKNOWN means the repository does not say. Nothing is guessed.
- Plain-English words used: a "job" is one run of a program on Databricks; a "model" is the AI that reads and writes text; "RAG" means look up relevant written passages first and let the model use them; a "hash" is a fingerprint of some data that changes if the data changes.

## 1. Purpose (one sentence)
Turn one flagged bank account number into a fact-checked draft of a Suspicious Activity Report (SAR) narrative, for a person to approve, reject or escalate, without ever filing anything itself.

## 2. Whiteboard diagram (boxes and arrows, text only)

```
[Reviewer types an account id]
            |
            v
[Web page (Databricks App)] --Run now--> [Databricks job: aml-investigate]
            |  (the notebook or terminal tool are other ways to review)
            v
   0  CHECK AND CLAIM: valid id? under the daily limit (30)? already open? claim it once; audit log starts
            |
            v     (the four steps run ONE AFTER THE OTHER; any error skips straight to step 5)
   1 EVIDENCE ---> 2 TYPOLOGY (RAG) ---> 3 NARRATIVE ---> 4 FACT CHECK
            |
   1 EVIDENCE: 3 data sources (Databricks, Salesforce, Supabase, queried at the same time),
               follow linked accounts, rule score 0-100 (no ML)
   2 TYPOLOGY: search typology documents in ChromaDB; model judges; code drops matches
               citing evidence it never saw
   3 NARRATIVE: model drafts the SAR text; code drops sentences with figures not in the
               evidence (skipped if the risk is low and nothing matched)
   4 FACT CHECK: a second model call must quote proof for every sentence; code verifies
               the quote really exists (only if a draft was written)
            |
            v
   5  CONCLUDE: status = draft_ready | no_action | not_found | incomplete | failed
               (anything not searched or assessed is listed; then never no_action, never "low")
            |
            v
[Delta tables: result (no raw rows, with a hash) + hash-chained audit log]
            |
            v
   6  HUMAN REVIEW: approve / reject / escalate (only a supervisor can approve; nothing is ever filed)
            |
   7  REPORTING and the weekly CANARY (run separately, not part of one investigation)
```

## 3. Step by step

### Step 0 - Start, check and claim the run
- What happens: A reviewer enters an account id and picks a model family (Gemini or Claude) on the web page. The page asks Databricks to run the investigate job. The job loads its settings and secrets, builds the document index, checks the request, and claims the run so it can only run once.
- Files / functions:
  - `dbx/static/app.js` -> `startInvestigation` -> `api` (adds the header `X-Requested-With: aml-copilot`) -> `POST /api/investigations`. Choosing "Both" sends two requests (Gemini, then Claude); the job runs them one after the other. Then `watch` asks `GET /api/runs/{run_id}` every 5 seconds until the run ends, finds the new investigation in `GET /api/investigations` (same account, same model family, created after the click), and opens it (or compares the two).
  - `dbx/webapp.py` -> `create_app` -> route `POST /api/investigations` -> `start` (checks sign-in via `current_person`, the header via `require_same_origin`, and the account id and `provider` via `StartBody`), then `run_status` for `GET /api/runs/{run_id}`.
  - `dbx/jobs_api.py` -> `JobsApiLauncher.start` calls the Databricks Jobs API `run-now` with `account_id`, `requested_by`, `provider`.
  - `databricks/jobs/investigate.py` -> `dbx/jobs.py` -> `investigate_main`.
  - Inside `investigate_main`, in this order: `provider_settings` (`dbx/providers.py`; adds the Claude settings for a Claude run); `_prepare` -> `apply_config`, `load_secrets` (`dbx/runtime.py`), `Settings` (`config.py`), `configure_logging`; the DDL from `create_tables_sql` (`service/delta.py`); `spark_services` (`dbx/runtime.py`); the requester (the `--requested-by` value, or the job's own `current_user()` if blank); `build_index` (`retrieval/store.py`); then `make_run_fn` and `make_provenance` (`service/pipeline.py`) are created and handed to `investigate` (`dbx/investigate.py`).
  - `investigate` -> `validate_account_id` (`ids.py`) -> `new_job` and `JobStore.submit` (`service/jobs.py`) -> `AuditLog.append("JOB_SUBMITTED")` (`service/audit.py`) -> `process_job` (`service/worker.py`) -> `JobStore.claim` -> `AuditLog.append("RUN_STARTED")` -> the `run` function made by `make_run_fn`, which calls `run_investigation` (`agents/investigation.py`).
- Called when: A person presses Investigate (or "Run now" on the job).
- Why it exists: The page never runs the expensive pipeline itself (D-018); the rules stop double runs and runaway spending (D-014); the one-run-at-a-time job setting protects the Delta stores (D-019); the job signs in with a service principal (D-020); Supabase is reached by its IPv4 address (D-024).
- Other options: Running the pipeline inside the web server - UNKNOWN whether considered (D-018).
- If it fails: An invalid id is refused before any job record or audit event is written (the page answers 422; the job raises `InvalidAccountIdError`). Note the job has already created its tables if missing and built the document index by then, because `investigate` validates the id after those set-up steps. A duplicate open run for the same account returns the open job (outcome "duplicate", counted as fine). Past 30 runs in a UTC day the job fails visibly ("quota_exceeded", exit code 1). A request that is not from our page gets 403; no sign-in gets 401; an unlisted person gets 403; a Databricks Jobs API error becomes a 502. (See C-010 for the job settings that once broke here.)
- Hands to next step: A claimed job record (status RUNNING) and the account id.

### Step 1 - Evidence gathering
- What happens: Pulls transactions (Databricks), the customer profile (Salesforce) and earlier cases (Supabase) for the account at the same time. Merges and cleans them, confirms every record belongs to this account, follows wire-transfer links to other accounts (max 4 hops, 30 accounts, 500 rows), runs the two rule detectors, and asks a model for a factual, cited summary.
- Files / functions:
  - `agents/investigation.py` -> `run_investigation` -> `_evidence_node` -> `agents/evidence.py` -> `investigate` -> `build_evidence_graph` (nodes `ingest`, `score`, `summarize`).
  - `ingest`: `ingestion/pipeline.py` -> `ingest` -> `run_ingestion`: first `validate_account_id` again (a second check of the same id); then a `ThreadPoolExecutor` runs `_safe_fetch` on `DatabricksSource.fetch`, `SalesforceSource.fetch`, `SupabaseSource.fetch` (`ingestion/sources.py`, each wrapped by `call_with_retry` in `ingestion/retry.py`); then `merge_sources`; `normalize_transactions`, `normalize_profile`, `normalize_cases`, `resolve_entity` (`ingestion/normalize.py`); then `expand_network` (`ingestion/expansion.py`) using `DatabricksSource.fetch_around`.
  - `score`: `detection/risk_score.py` -> `run_detection` -> `detect_structuring` (`detection/structuring.py`), `detect_layering` (`detection/layering.py`), `score_account`.
  - `summarize`: `build_evidence_prompt`, then the model (client from `make_chat_model` in `agents/llm.py`; the function is still named `make_anthropic_summarizer`) with `invoke_structured`, then `with_derived_citations`. An account with no data skips the model (`_is_empty`, `_empty_summary`).
- Called when: First, after the claim in Step 0.
- Why it exists: The model may only see evidence the system gathered itself, so every claim can be traced to a source. Rules produce the score (D-001), the answer column is never read (D-005), linked accounts reveal layering (D-004, D-003), an outage is recorded and never read as all-clear (D-006), and temporary errors are retried (C-017).
- Other options: Query only the one account - rejected, layering chains are invisible to a one-account query (D-004). A model-based score - see D-001 (ML rejected for now). Other options for sources: UNKNOWN.
- If it fails: A source that cannot be queried becomes an entry in `missing_sources` (not an error). A record that belongs to another account, or two Salesforce profiles for one account, raises `EntityResolutionError`; a missing data-source setting raises `ConfigError`; a model answer that does not fit its shape (after one retry) raises `ModelOutputError`. These end the run as `failed` at the evidence step. A missing model setting (for example a missing API key) raises `ConfigError` before the graph starts, so `process_job` records the whole job as FAILED instead. A linked-account search that fails, cannot run or hits a limit (`Expansion.complete = False` in `ingestion/expansion.py`), or the account's own rows being cut off (`FetchResult.complete = False`), is listed in `EvidenceBundle.unfinished` (D-038). The rule detectors then report "not assessed" instead of "not flagged" and a would-be "low" tier becomes "unknown" (`run_detection`); the model is told "UNKNOWN" and code overwrites those summary sections (`_unknown_sections`, `_with_gaps` in `agents/evidence.py`).
- Hands on: `bundle` (raw evidence, kept in memory only), `summary` (`EvidenceSummary` with citations) and `risk_score`.

### Step 2 - Typology match (RAG)
- What happens: Builds up to three search queries from the summary, finds the closest passages in the typology documents, and asks a model which documented patterns the evidence resembles. Code then checks the answer.
- Files / functions: `agents/investigation.py` -> `_typology_node` -> `agents/typology.py` -> `match_typology` -> `build_typology_graph` (nodes `retrieve`, `match`). `retrieve`: `build_queries` (detection, network and transaction summaries), `retrieval/store.py` -> `search` (`doc_type="typology"`, 5 per query), `merge_passages` (distance at most 0.75, best 8). `match`: `build_typology_prompt` -> the judge from `make_anthropic_judge` -> `finalize_assessment` (uses `clean_ids`, `rule_engine_ids`, `verdict_words` in `agents/checks.py`). The index itself was built in Step 0 by `build_index` from `typology_docs/` (`retrieval/chunking.py`).
- Called when: After Step 1 for every account unless Step 1 failed. (Correction to the template: it does not wait for a "needs more than no action" test. That test is in Step 3.) It skips the model when the summary has no citations ("No evidence available to match.") or no passage is close enough ("No typology passage was similar enough to the evidence.").
- Why it exists: Ground the judgement in real guidance instead of the model's memory (D-007). Only knowledge passages are searched (D-008). Distance cannot decide a match, so it is a noise filter and the model decides (D-009). A stronger model judges (D-010). Code removes matches that cite a document that was not retrieved, evidence ids that do not exist, or no supported red flag (D-002, C-006), and sets `detector_corroborated` itself.
- Other options: UNKNOWN - ask the owner (for example all documents in the prompt, or a hosted vector database; D-007).
- If it fails: A search or model error ends the run as `failed` at the typology step. Dropped matches are listed in the assessment's `warnings`, never silently.
- Hands on: `assessment` (`TypologyAssessment`: matches, passages shown, warnings).

### Step 3 - Narrative draft
- What happens: Decides in plain code whether a draft is worth writing; if so, loads the investigator questions from the matched typology files and asks a model for the three parts FinCEN recommends (introduction, facts, conclusion) as cited sentences. Code then checks every sentence.
- Files / functions: `agents/investigation.py` -> `_narrative_node` -> `agents/narrative.py` -> `write_narrative` -> `build_narrative_graph` (nodes `prepare`, `write`). `prepare`: `should_draft`, then `retrieval/questions.py` -> `questions_for_sources`. `write`: `build_narrative_prompt`, the writer from `make_anthropic_writer`, `finalize_narrative` (`_unsupported_details`, `clean_ids`, `verdict_words`). Writing rules mirror `typology_docs/sar_narrative_standards.md`.
- Called when: After Step 2. A draft is written only if a typology matched or the risk tier is medium or high. Otherwise the narrative has status `not_drafted` and the model is not called.
- Why it exists: To save an investigator the slow writing. Sentences with a dollar amount, date or id that appears nowhere in the evidence are dropped (D-002); an amount with no id, verdict-like wording ("suspicious", "should file", and so on) and rule-engine transactions no sentence cites raise warnings. Investigator questions are copied word for word from the documents, never written by the model.
- Other options: UNKNOWN.
- If it fails: A model or schema error ends the run as `failed` at the narrative step. If every sentence of a section fails validation, a warning says so.
- Hands on: `narrative` (`SarNarrative`: status, sentences with ids, questions, warnings).

### Step 4 - Fact check
- What happens: A second model call rules on every sentence (supported, unsupported or contradicted) and must quote the evidence. Plain code verifies that each quote appears in the evidence; a "supported" verdict without a real quote becomes "unverified". Free exact checks also compare the score, tier, prior-case count and typology names with the facts.
- Files / functions: `agents/investigation.py` (`_faithfulness_node`, chains the step) -> `guardrails/faithfulness.py` -> `run_faithfulness` -> `check_faithfulness` -> `build_faithfulness_prompt`, the judge, `finalize_faithfulness` (`quote_in_evidence`) and `guardrails/consistency.py` -> `check_consistency`.
- Called when: After Step 3, only if a draft was written. It is on by default (`check_faithfulness=True`; the command line has `--no-faithfulness`).
- Why it exists: A model must not be the only judge of its own output (D-011). Flagged sentences go to a human and are never edited automatically (D-012).
- Other options: Plain code checks only (cannot judge meaning); no check at all. A third-party evaluation library: UNKNOWN (D-011).
- If it fails: An error raised while checking (for example a model answer that does not fit its shape, `ModelOutputError`) is recorded as `faithfulness_error`, the draft is still delivered, and the status text says the draft "has not been fact-checked". A missing model setting is different: `run_faithfulness` builds the judge before its `try` block, so that `ConfigError` is not recorded as `faithfulness_error` and would crash the job (FAILED). In practice an earlier step would already have failed for the same missing setting.
- Hands on: `faithfulness` (`FaithfulnessReport`: counts, flagged sentences, consistency issues, pass or fail).

### Step 5 - Conclude and store
- What happens: Works out what the run means, turns the result into the stored form (without raw rows), fingerprints it, saves it and writes the audit event.
- Files / functions: `agents/investigation.py` -> `_conclude_node` -> `decide_outcome` and `collect_warnings`. Back in `service/worker.py` -> `process_job`: `service/models.py` -> `to_api_result` (reads only named keys, never `bundle`; it also records which models were used, from `make_provenance`, and each step's seconds, which `run_investigation` measures through its `observer`) and `compute_result_hash` (SHA-256); `JobStore.complete` (`service/jobs.py`) -> `DeltaDocuments.transact` (`service/delta.py`, one versioned `MERGE`); `AuditLog.append("RUN_FINISHED")` (`service/audit.py`, `DeltaObjects.put_if_absent`). Then `dbx/investigate.py` returns an `InvestigationReport` and `dbx/jobs.py` -> `investigate_main` prints `RESULT ...` and returns 0 (ran or duplicate) or 1.
- Called when: After Step 4 (or straight after the first failure).
- Why it exists: The status rules (D-006, D-038), in `decide_outcome`: `failed` if a step errored or there is no evidence or narrative to decide from; `draft_ready` if a narrative was drafted (noting anything not checked, and then saying it cannot be approved, and any fact-check flags); `incomplete` if nothing was drafted and anything was not checked (`evidence_gaps`); `not_found` if every search completed and no record of the account exists; otherwise `no_action`. For an `incomplete`, `not_found` or `failed` run `_not_an_all_clear` removes any "low" tier or "nothing to report" wording. Everything not checked is saved in `missing_sources`. Every screen reads a saved result through `service/completeness.py` (`not_checked`, `as_shown`), which also recognises results saved before this rule from their warnings, without editing them. The result has no field for raw rows (hard rule). The audit trail is hash-chained and append-only (D-013). A draft ready for review gets review status PENDING_REVIEW.
- Other options: UNKNOWN.
- If it fails: A crash inside the pipeline is caught by `process_job`: the job is marked FAILED with a short error (at most 500 characters), `RUN_FAILED` is audited, the account's open marker is released, and it is never retried because a retry would be a second paid run. If two writers collide, `DeltaDocuments.transact` retries up to 3 times; a write that lands only partly raises `PartialWriteError`, which needs a human look.
- Hands on: A stored job (`documents` table) and audit events (`audit_objects` table).

### Step 6 - Human review
- What happens: A reviewer lists investigations, opens one (draft, fact check, warnings, audit trail, check that the audit chain is intact), and approves, rejects or escalates with a comment. Two drafts can be opened side by side.
- Files / functions: `dbx/webapp.py` routes `GET /api/me`, `GET /api/investigations`, `GET /api/investigations/{job_id}`, `GET .../audit` (`AuditLog.verify_chain`), `POST .../decision` -> `dbx/review.py` -> `decide` -> `JobStore.decide` -> `AuditLog.append("DECISION")`. The same logic serves `databricks/notebooks/review.py` and `scripts/dbx_review.py` through `run_action`. Roles come from `reviewer_roles` (`dbx/runtime.py`; the page caches them for 30 seconds in `dbx/appmain.py`). The page itself: `dbx/static/index.html` and `app.js`. The app starts from `databricks/app/main.py` -> `build_from_environment`.
- Called when: After a run ends as `draft_ready`.
- Why it exists: A person must decide, never the system (D-015). The reviewer is the real signed-in Databricks login. A decision is final and bound to the draft's hash. Three ways to review exist because the Databricks web login was unreliable (C-015, D-025).
- Other options: UNKNOWN (D-015).
- If it fails: Not listed in `reviewers` gives 403; an investigator trying to approve gives 403; a second decision, or a job that is not decidable, gives 409; a draft whose hash does not match (web page only) gives 409; an empty comment gives 422; an unknown job gives 404.
- Hands to next step: The decision record and the `DECISION` audit event. Nothing is filed with any regulator.

### Step 7 - Reporting and the weekly canary (outside one investigation)
- What happens: The `aml-canary` job (Mondays 06:00 UTC) runs the pipeline on a small set of accounts with known right answers, writes one row per account to the table `eval_runs`, refreshes the reports, and fails if quality dropped. The canary calls `run_investigation` directly: it does not go through Steps 0 and 5, so it creates no job record, no daily-limit count and no audit events. The `aml-refresh-reports` job (daily 07:00 UTC) refreshes the `aml-reporting` pipeline.
- Files / functions: `databricks/jobs/canary.py` -> `dbx/jobs.py` -> `canary_main` (loads settings and secrets like Step 0, builds the index, then calls `evaluation_main(["canary", ...])`) -> `evaluation/__main__.py` -> `cmd_canary` -> `evaluation/dataset.py` `sample_cases` (a fixed, seeded choice of accounts) -> `evaluation/runner.py` `evaluate` -> `live_run_fn` -> `run_investigation` -> `evaluation/metrics.py` `score_case`; then `make_sink("spark", ...)` -> `evaluation/sinks.py` `DeltaSink` writes the rows (`result_row`); finally `regressions` (`MIN_SUPPORTED_RATE = 0.90`) decides the exit code. A spending cap (`BudgetMeter`) stops the run early if exceeded. Reports: `databricks/pipelines/reporting.sql` (`investigations_flat`, `investigations_daily`, `canary_trend`, `audit_chain_links`).
- Called when: On the schedules in `databricks.yml`.
- Why it exists: See D-027 and D-028.
- Other options: UNKNOWN.
- If it fails: The canary job fails (exit code 1) if any account's run failed, ended `incomplete`, got the wrong risk tier or typologies, or was drafted when it should not have been (or the reverse); if fewer than 90% of all checked draft sentences are supported; or if fewer accounts were evaluated than planned (for example the spending cap stopped it). A flagged draft on its own does not fail it. A problem storing the rows only prints a warning. The reports are refreshed anyway (`run_if: ALL_DONE`).
- Hands to next step: Rows in `eval_runs` and the four report views. No dashboard displays them yet.

## 4. How the files connect (who calls whom)

```
databricks/jobs/investigate.py
 └─ dbx/jobs.py: investigate_main
     ├─ dbx/providers.py: provider_settings          (Claude overrides the model settings)
     ├─ dbx/jobs.py: _prepare -> dbx/runtime.py: apply_config, load_secrets; config.py: Settings
     ├─ service/delta.py: create_tables_sql          (documents, audit_objects, reviewers)
     ├─ dbx/runtime.py: spark_services               (JobStore, AuditLog, role lookup on Delta)
     ├─ retrieval/store.py: build_index              (ChromaDB from typology_docs/)
     ├─ service/pipeline.py: make_run_fn, make_provenance   (creates the function that will run the pipeline)
     └─ dbx/investigate.py: investigate
         ├─ ids.py: validate_account_id
         ├─ service/jobs.py: JobStore.submit
         ├─ service/audit.py: AuditLog.append        (JOB_SUBMITTED)
         └─ service/worker.py: process_job
             ├─ service/jobs.py: JobStore.claim / complete / fail
             ├─ service/audit.py: RUN_STARTED, RUN_FINISHED or RUN_FAILED
             ├─ service/models.py: to_api_result, compute_result_hash
             └─ the function from make_run_fn -> agents/investigation.py: run_investigation
                 ├─ evidence.py: investigate
                 │    ├─ ingestion/pipeline.py: ingest -> run_ingestion
                 │    │    ├─ ingestion/sources.py (3 sources) + ingestion/retry.py
                 │    │    ├─ ingestion/normalize.py
                 │    │    └─ ingestion/expansion.py: expand_network
                 │    ├─ detection/risk_score.py: run_detection (structuring.py, layering.py)
                 │    └─ agents/llm.py: make_chat_model, invoke_structured
                 ├─ typology.py: match_typology -> retrieval/store.py: search
                 ├─ narrative.py: write_narrative -> retrieval/questions.py
                 ├─ guardrails/faithfulness.py: run_faithfulness (+ consistency.py)
                 └─ decide_outcome (inside the conclude step)

agents/llm.py -> agents/gcp_auth.py (keyless Google login) -> ingestion/databricks_auth.py

Web page: dbx/static/app.js -> dbx/webapp.py -> dbx/jobs_api.py (start the job) and dbx/review.py (decisions)
          built by dbx/appmain.py; launched by databricks/app/main.py
Other review tools: databricks/notebooks/review.py, scripts/dbx_review.py -> dbx/review.py
Weekly check: databricks/jobs/canary.py -> dbx/jobs.py: canary_main -> evaluation/__main__.py: cmd_canary
              -> runner.evaluate -> live_run_fn -> agents/investigation.py: run_investigation (no job record, no audit)
              -> metrics.score_case, sinks.DeltaSink, metrics.regressions
```

## 5. What can go wrong -> what the system does

| What goes wrong | What the system does |
|---|---|
| Bad or hostile account id | Refused by `validate_account_id` before any query or write |
| Same account asked for twice | Returns the already-open run (outcome "duplicate") |
| More than 30 runs in a UTC day | Run refused and the job fails visibly |
| A data source is down | Recorded in `missing_sources`; the run ends `incomplete`, or its draft says the evidence is incomplete and cannot be approved (D-038) |
| Warehouse waking, or a brief network error | Retried with growing waits (Databricks 4 tries, Salesforce 3, Supabase 3); Salesforce login failures are never retried |
| Records of another account in the results | `EntityResolutionError`; run ends `failed` at evidence |
| The linked-account search fails, cannot run or hits a limit, or the account's own history is cut off | Listed as not checked: `incomplete` with tier "unknown", or a draft that can only be rejected or escalated (D-038) |
| A proposed typology match cites a document or record that was never shown, and no match is left | The assessment is "unverified": same as above |
| No system has any record of the account, and every search completed | `not_found`, tier "unknown"; never `no_action` |
| Approving a draft that rests on unfinished evidence | Refused by `JobStore.decide` (409 on the page); reject and escalate still work |
| Model answer has the wrong shape | One retry, then `ModelOutputError`; run ends `failed` at that step |
| A model call hangs | Gemini calls stop after 300 seconds and retry up to 2 times (C-014). Claude calls have no deadline set in the code |
| Missing setting or key (for example `ANTHROPIC_API_KEY` for a Claude run) | `ConfigError` "Missing required settings"; the job is marked FAILED; Gemini runs are unaffected |
| Model invents a figure, date or id in the draft | The sentence is dropped and a warning explains |
| Model cites evidence that was never retrieved | The match is dropped and a warning explains |
| Fact check cannot run | Draft still delivered, flagged as not fact-checked |
| Fact-check quote is not in the evidence | The verdict becomes "unverified" and goes to a human |
| Crash in the pipeline | Job marked FAILED, `RUN_FAILED` audited, no retry |
| Two writers change the same record | Versioned write refuses; up to 3 attempts; a partly written change raises `PartialWriteError` |
| Someone edits the audit log | `verify_chain` reports the first broken event; Delta refuses UPDATE and DELETE on the table |
| Approving a changed draft (web page) | 409; nothing changes |
| Unlisted person, or an investigator approving | 403 |
| App stopped by Free Edition (about 24 hours) | Page unavailable; restart with `python scripts/dbx_deploy.py run copilot` (docs) |

## 6. Numbers to remember

| Item | Value | Where it is set |
|---|---|---|
| Data (synthetic) | about 100K transactions, 2,100 customer profiles, 47K case records (the README states these; exact live counts are not recorded in the repository) | `README.md` |
| Structuring rule | at least 3 cash deposits from $7,000 up to (not including) $10,000 within 90 days | `detection/structuring.py` |
| Layering rule | a chain of at least 2 transfers completed within 72 hours; shrinking amounts and crossing borders are reported, not required | `detection/layering.py` |
| Risk score | 50 points per signal; high from 70, medium from 30 | `detection/risk_score.py` |
| Network expansion | 4 hops, 30 accounts, 500 rows, wire transfers only | `ingestion/expansion.py` |
| Retrieval | 5 passages per query, at most 8 shown, distance at most 0.75; chunks of 220 words with 40 overlap | `agents/typology.py`, `retrieval/chunking.py` |
| Daily limit; duplicate lock | 30 runs per UTC day; 10 minutes | `service/jobs.py`, `databricks.yml` |
| Model calls | Gemini 300 s deadline, 2 retries; answer budget 4,096 tokens plus 8,192 for hidden thinking | `agents/llm.py` |
| Tests | 577 passing (2026-11-19) | `pytest -q` |
| Evaluation (21 synthetic accounts, same sample, README and reports) | tier 100% correct; typology precision and recall 100%; 0% false alarms on normal accounts; sentences supported 99% of 236 (Claude) and 97% of 203 (Gemini); drafts passing the fact check outright 80% (Claude) and 67% (Gemini) | `evaluation_results/*.md`, `README.md` |
| Pipeline cost on the 21 accounts | Claude $0.88; Gemini $3.36 (the README's Claude figure of $2.63 also includes judge testing) | `evaluation_results/*.md` |
| Time per account | Gemini about 153 s (report); Claude about 30 s (README only) | `evaluation_results/gemini_report.md`, `README.md` |
| Weekly canary | Mondays 06:00 UTC; default 7 accounts (N 2, S 2, L 2, H 1); fails below 90% sentences supported; cost cap 1.6 dollars in the bundle | `databricks.yml`, `dbx/jobs.py`, `evaluation/metrics.py` |
| Secret lifetime | the service principal's secret expires after 90 days | `docs/databricks.md` |

## 7. Known limits (say these before the interviewer finds them)
- Only two typologies (structuring, layering) have detectors. The other five are retrieved by similarity only and marked "no detector yet"; they need data the project does not collect (`typology_docs/README.md`).
- All data is synthetic. How the transactions and case records were generated is UNKNOWN (only the Salesforce profile generator and the high-risk seed script are in the repository). Right answers for testing come from the account id prefix, so a detector "miss" may reflect how an account was generated.
- The evaluation is 21 accounts and one seed: enough to find problems, not for confidence figures. Not measured: behaviour on real bank data, agreement with human investigators, load, how long 5,000 customers would take, and time saved against a manual investigation.
- The fact check judges a draft against the evidence summary, not the raw rows. If the summary is wrong, a faithful draft inherits the error. The judge can contradict its own reasoning, which is why flagged sentences go to a human (D-012).
- A layering flag needs only a chain of 2 or more transfers within 72 hours. Jurisdiction risk is described in the evidence but not scored.
- A linked-account search that hits a limit (4 hops, 30 accounts, 500 rows) makes the run `incomplete` and its draft unapprovable (D-038). How often busy accounts hit a limit is not measured.
- An `incomplete` result with no draft needs no review, so it cannot be marked escalated in the app.
- In the notebook and terminal tool, the "decision is tied to the draft hash" check cannot catch a draft that changed after it was displayed; only the web page sends and compares the hash it showed (D-015).
- The duplicate lock lasts 10 minutes; one run at a time (D-019) is the second guard. Throughput is not measured.
- Each job installs its libraries first, so a run takes minutes before the first query. Databricks Free Edition: serverless only, restricted outbound internet, at most 3 apps, an app stops after about 24 hours, an inactive workspace may be deleted.
- Gemini 3.1 Pro is a preview model. The service principal's secret needs rotating every 90 days.
- Claude runs need `ANTHROPIC_API_KEY` in the Databricks secret scope. Whether it is there now: UNKNOWN from the repository (the owner can check by starting a Claude run).
- The reporting tables exist but no dashboard displays them. The audit trail is tamper-evident, not tamper-proof (D-013).
- **The "failed search looks all clear" fault (C-021) is fixed in the code on `production-hardening` only (D-038, 2026-12-08). It is not deployed**, so the deployed app and `main` still have it.
- **The test answers show through the data**: the transactions themselves, the id letter, KYC review date, risk rating and past cases (C-022). Do not present any earlier accuracy score, including 100% risk tier, as proof of accuracy.
- **The deployed jobs are failing** (checked 2026-11-26): the weekly canary since 2026-10-26 (library version clash, C-024) and the last two investigate runs (Spark start-up error, C-025). The steps above describe the code, not a working deployment.
- The 577 tests use fakes for every outside system, so the real systems are checked only by manual runs (`sample_runs/`) and the weekly canary.
- Documentation that no longer matches the code (C-020):
  - `README.md` says 550 tests (actual 577); its results table compares unlike costs (see DECISIONS.md question 15).
  - `docs/phase0-checklist.md` is the Google Cloud setup checklist, kept in the repository after that runtime was removed.
  - Docstrings still mention Cloud Run, Cloud Tasks, Firestore or Cloud Storage: `service/jobs.py`, `service/audit.py`, `dbx/investigate.py`. Several agent docstrings say "Claude" although Gemini is the default.
  - `retrieval/store.py` says the documents live in a Unity Catalog Volume, but `databricks.yml` points the job at the workspace files folder.
  - `agents/gcp_auth.py` says "Two modes" and lists four; `errors.py` still says the id format is `[S|L|N]` (the code also accepts `H`).
  - The CI workflow lints `aml_copilot`, `tests` and one script, while the deploy workflow lints the whole repository (`ruff check .`).

## 8. Target: what "done" means (PLANNED, not built yet)
The work toward production-level practice (D-030) on the branch `production-hardening` (D-035) is done when all of these are true. Nothing in this section describes how the system works today.
- [ ] A cut-off money chain is visible on the draft and the report (whether it also changes the run status is not decided yet).
- [ ] Claude calls have a deadline.
- [ ] Every way of approving refuses a draft that changed after it was shown.
- [ ] Every run records the code version, token use and an estimated cost.
- [ ] A PDF can be downloaded for each case, marked as a draft and not a regulatory filing, with no raw transaction rows (D-031, D-034).
- [ ] A manager summary PDF exists, showing time saved from a timed trial or "Not measured yet" (D-033).
- [ ] A quality check with more accounts, including bad data, runs before release.
- [ ] Customer names are protected before model calls, hostile text in data fields is tested, and a threat list is written.
- [ ] Job failures raise alerts, there is a separate test target if Free Edition allows it, library versions are fixed, and a runbook exists.
- [ ] A small batch has been timed and the one-run-at-a-time rule (D-019) has been reviewed.
- [ ] The outdated text listed in section 7 is fixed.
- [ ] The full test suite and lint pass, with no fewer than 577 tests. (A first-app figure from November; the whole suite has had 1,688 tests since 2026-12-06.)

## 9. New platform: making the synthetic data (BUILT, runs on a laptop only)
This is separate from the app in sections 1 to 7 (D-036, D-056). This section is the run on this computer; the Databricks run is section 10.

```
recipe of ONE part (seed, sizes) + how many parts are wanted
   -> protect finished parts (refuse before writing if one would change)
   -> batch 0: reference data (countries, places, exchange rates, goods, made-up list)
   -> part 1 = batches 1..4, part 2 = batches 5..8, ... one group of 250 customers at a time:
        people and accounts  ->  planted patterns  ->  normal activity  ->  past cases and alerts
                                      |
                                      +--> answer key (kept in eval/, never in landing/)
   -> Parquet files + one receipt per batch (written last)
check (all parts together): load into SQLite -> quality rules -> answer-key separation -> pattern evidence -> leak tests -> report
   -> if usable: each new part is recorded as accepted
```

A "batch" is one group of customers with everything they did. A "receipt" is a small file listing what the batch wrote. A "part" is a pack of batches made with the same recipe; a dataset grows by adding parts (D-074). A part is "saved" when all its batches have receipts and "accepted" when it has also passed the checks (D-075). With the pilot recipe a part is 4 batches; the half-size recipe has 2.

| Step | Where | What and why |
|---|---|---|
| Start | `aml_platform/generator/__main__.py`, `generate` in `writer.py` | `GeneratorConfig.validate` checks the sizes. `prepare_folder` refuses a folder it did not make, or one made with other settings or code |
| Skip finished work | `valid_receipt` | A batch is skipped only if its receipt matches this code and every file is present and unchanged |
| Protect finished parts | `protect_finished_parts` in `writer.py` | Refuses, before writing anything, if parts would be removed or a finished part is missing files or changed (D-075) |
| The "normal" recipe | `NORMAL`, `NORMAL_HALF` in `config.py` | The planned mix, 4,000 customers per part (D-080, D-084): exact number of companies per batch, a lean list of outside parties, transfers with the part just before in both directions (`neighbour_partner`, D-082), small sharing companies placed in pairs (`paired_offices`, D-086). Older recipes keep their data |
| Hint tests | `ranking_checks` in `quality/leakage.py` | Monthly volume is measured among individuals and among companies; joining date without money mule launderers; a group that cannot be measured counts as not passed (D-085) |
| Build one batch | `build_batch` in `batches.py` | Needs only the recipe, the code and the batch number, never the number of parts (D-074). Money may go to this or an earlier part |
| 1. People and things | `build_cell` in `population.py` | Customers, KYC, accounts, companies, outside parties, devices, wallets. Facts are fixed before any pattern exists (D-045) |
| 2. Planted patterns | `plant` in `scenarios/__init__.py`; `flows.py`, `firms.py`, `assets.py`; `plan` and `Context` in `scenarios/base.py` | 12 typologies. Laundering and look-alike customers come from the same eligible group (D-061). `Context` also fills the answer key |
| 3. Normal activity | `add_background` in `background.py` | Fills the batch to its exact number of payments. It does not look at the answer key |
| 4. History | `add_history` in `history.py` | Past cases and old alerts, dated before any planted pattern (D-053) |
| Record money | `Ledger` in `activity.py` | One place for every payment, so normal and planted ones follow the same rules and daily rhythm |
| Write | `write_batch` | Shuffled rows, exact columns from the approved model, atomic files, then the receipt (D-059) |
| Record the run | `_record_run` | One `GENERATION` row per run (D-054) |
| Check | `run_checks` in `quality/report.py` | First `verify_dataset` (also refuses an unfinished part or a changed accepted part); then `loader.load` (a local stand-in for the future Silver step), `checks.run_all`, `leakage.separation`, `evidence.examine`, `leakage.shortcuts` (D-060), with the sizes of the whole dataset (`whole_dataset`). `whole_account_view` judges each story again on every payment of its accounts (D-064) |
| Accept | `save_results`, `accept_parts` | If usable, writes one record per new part, with fingerprints of its rows and files. Never rewritten. In Databricks the Spark checks must pass too |

### What can go wrong -> what happens
| Problem | What the program does |
|---|---|
| Stopped or crashed part way | Run the same command again: finished batches are skipped, the unfinished one is rebuilt |
| A data file changed or deleted in the newest, unchecked part | That batch is rebuilt |
| The same in a finished part (accepted, earlier, or being added onto) | Refused; nothing is written |
| Asking for fewer parts than exist, or another recipe | Refused |
| Checking while a part is unfinished, or after an accepted part changed or disappeared | Refused with a message |
| Output folder has other files, or other settings or code, or is a file; settings file unreadable | Refuses with a message and writes nothing |
| Data files edited, added or removed after writing, then checked | `verify_dataset` in `writer.py` refuses and names the files (D-062) |
| Too few payments for the planted patterns | Stops with a message asking for more |
| Two copies writing one folder | The second normally stops with a message. Not prevented |
| Too few eligible customers for a pattern | Stops with `GenerationError` naming the typology |
| A quality rule, separation check or pattern check fails | The check command reports it and ends with exit code 1 |
| A shortcut (leak) test outside its limit | Reported; blocks only from 10,000 customers upward |

## 10. Running the data test in Databricks (RAN: normal data up to 6,000 customers, 2026-11-28)
The automatic tests use a pretend Spark and a pretend Databricks (`tests/test_platform_cloud.py`). Earlier real runs used earlier code: the first pilot (docs/platform/PHASE2_DATABRICKS_REPORT.md) and the speed test (docs/platform/SPEED_AND_PARTS_PLAN.md section 9). What follows is the current code, for the normal data (docs/platform/NORMAL_DATABRICKS_PLAN.md).

```
step normal1:  new catalog -> bad-row proof -> make part 1 (2,000 customers) -> check -> accept
step normal2:  first confirm this code may add to the data -> bad-row proof -> fingerprint old files
               -> add part 2 (2,000 more) -> old files unchanged? -> check new rows -> accept
step normal3:  the same as normal2, adding part 3 (6,000 customers in all, D-088)
```
Each stage writes its time and the program's peak memory to the run's log as it ends (D-087).

| Step | Where | What and why |
|---|---|---|
| Show | `launch.py` `show` | Prints the upload list and the run request. No network |
| Start | `main`, `start` in `aml_platform/cloud/launch.py` | Needs `--yes-use-databricks`. `check_allowed` enforces order, limits and blocking outcomes; `expected_fingerprint` makes the step's data in a temporary folder; `upload` sends only code and the model; the run is recorded, then one `runs/submit` with retries off (D-069, D-071, D-078) |
| Wait | `wait`, `outcome_of` | Only reads. Never submits again |
| Judge | `run_output`, `summary_from`, `problems` | The log is read; a failed or missing result is not a success (D-071) |
| Prepare | `objects.provision` in the job | Creates or confirms only this dataset's own catalog. The three retired catalogs can never be used (D-073, D-078, D-087) |
| Prove the checks can fail | `canary.self_test` | Four bad rows must be counted exactly (D-077) |
| Write | `writer.generate` with `save_by="part"` and `SparkSink` | One save per table per part, then one receipt (D-076). `SparkSink` reads each file back and compares it (D-072) |
| Prove nothing old changed | `frozen_files` before and after | Data files, receipts and acceptance records |
| Check and accept | `check_and_report` | `load_answers` (new rows only), `spark_checks.run` (one pass per table; row rules on new parts only), `run_checks`, `save_results` (answer results stay private, D-070; accepts only if every check passed), `load_results`, sizes, timings, report in the private volume |

| Problem | What the code does |
|---|---|
| A catalog that is not the test catalog, or that catalog without this code's mark | `ProvisionError`; nothing changed |
| A table left without its CHECK rules | The missing rules are added |
| Spark writes a different number of rows or a different value | `OutputError`; no receipt is written |
| The bad rows are not counted exactly | Reported; nothing is accepted |
| `normal2` or `normal3` while an earlier part is not accepted | Stops before writing |
| Data differs from the laptop's | Reported in the summary; the run still finishes |
| A failed run | Recorded; not retried. After 2, or one quota error, the launcher refuses to start more |
| The run cannot be followed, or the answer to the start request is lost | Recorded as `unknown` or `submitted`; all further runs refused until looked at |
| The job ends normally but a check failed or no results came back | Recorded as `checks_failed` or `unverified`, exit code 1; all further runs refused |

## 11. Loading into Bronze (RAN in Databricks 2026-11-29 UTC: 240,363 rows in 25 tables)
**Bronze** keeps the input as it arrived and records where each row came from. Cleaning is Silver's job (built later: see the Silver section).

```
step bronze1:  create bronze, audit and bronze_test objects -> practice on broken files (stop if wrong)
               -> release parts 1 and 2 -> load -> load again (must add 0) -> check -> record
step bronze2:  confirm bronze1's rows are there -> release part 3 -> load (only part 3)
               -> load again -> check -> earlier rows unchanged?
step verify:   load nothing -> show the value comparison can fail -> all checks -> record
```

| Step | Where | What and why |
|---|---|---|
| Start | `main`, `start` in `aml_platform/bronze/launch.py` | Needs `--yes-use-databricks`; same limits as the data test, through the shared `submit_and_judge` (D-094) |
| Judge | `problems` | Expected row counts are written in `STEPS`, not taken from the run |
| Create | `tables.provision` | Only in this project's own catalog; Bronze and audit tables are append-only |
| Practice | `practice.self_test` | Broken files in `bronze_test`; must report exactly the planted faults, and a change to a loaded row must be refused (D-093) |
| Release | `release.publish` | Data-maker's side: only accepted, unchanged parts; input file names, row counts, fingerprints. Never rewritten (D-090) |
| Verify | `loader.verify_file` | There, same size and fingerprint, readable, right row count, safe column names, all text |
| Load | `loader.load`, `file_select`, `insert_statement` | One INSERT per table of the files not there yet: all or nothing (D-091) |
| Record | `Load.flush` | `ingest_batch`, `ingest_error`, `audit.platform_event` written at the end, also after a failure; `pipeline_run` always |
| Check | `checks.run` | BLOCK: row count, each file once, every value equal to its file (D-095), table shape, audit chain. WARN: rows not OK, repeats, empty required values, broken links (D-092) |

| Problem | What the code does |
|---|---|
| Nothing released | `LoadError`: never a success |
| A released file missing, changed, unreadable, with the wrong row count, unsafe names or non-text columns | Not loaded; recorded; the load is `PARTIAL` or `FAILED` |
| A column missing or unexpected | Rows kept as `SCHEMA_MISMATCH`; unexpected values in `rescued_data` |
| A required value empty | Row kept as `MISSING_REQUIRED` |
| The load stops part way | Running again loads only what is missing; a lost batch record is rebuilt from the table |
| The same load run again | Adds nothing |
| Two loads at the same moment | **Not prevented** by the tables: only one run may be started at a time |
| An empty input file | Verified, nothing to load |
| The latest audit events removed | **Not noticed** by the chain check; the append-only setting is what refuses removal |
| A stored value differing from its source file | `values_match_source` fails (D-095). Ran in Databricks 2026-11-29 UTC: all 240,363 rows matched |

To rehearse on this computer: `python -m aml_platform.bronze.local --data <dataset folder> --out <new folder>`. It runs the loader's SQL in SQLite (`local.py`); it is not Databricks.

## 12. Building Silver (RAN in Databricks 2026-12-03 UTC: 249,387 rows in 27 tables)
**Silver** turns Bronze's text into typed, clean, linked rows, hides personal data and quarantines what cannot be trusted. Approved 2026-12-01; the plan is in docs/platform/PHASE4_SILVER_PLAN.md.

```
step silver:   read the token key from the Databricks secret (stop before writing anything if missing)
               -> send the typing and token functions whole to the workers, and try two there
               -> create silver, silver_restricted and silver_test objects
               -> practice on made-up broken rows (stop if the answer is not exactly right)
               -> build every unit, parents first -> build again (must add 0)
               -> checks -> record (results, pipeline run, audit event)
```

| Step | Where | What and why |
|---|---|---|
| Start | `main`, `start` in `aml_platform/silver/launch.py` | Needs `--yes-use-databricks`; shared `submit_and_judge` (D-094); first lists the secret NAMES (never values) and the Bronze check run must have passed |
| Judge | `problems` | Wanted totals are in `STEPS`; the real input is known to be clean, so any rejected or repeated row is a problem |
| Key | `job.read_secret`, `transform.make_token` | Keyed fingerprint (HMAC-SHA256); never printed or stored (D-098) |
| Create | `tables.provision` | Silver tables from the design plus five lineage columns (D-099) |
| Practice | `practice.self_test` | Made-up broken rows in `silver_test`; must give exactly `practice.expected()`, a third build adds nothing, a changed Silver row is caught (D-100) |
| Order | `contract.units` | Feeds in parent-first order from the foreign keys; a loop is refused |
| Type | `transform.typed`, `load.stage_one` | Text to date, number, time in UTC, boolean; a value that does not fit is flagged, never changed (D-097) |
| Work out | `transform.derived`, `load.stage_two`, `load.exchange_views` | Dates, dollar amount from the day's rate or the latest within 7 days, tokens, repeat detection |
| Judge a row | `rules.local_rules`, `linked_rules` | First failed rule: Bronze status, type, required, rate, design CHECK rules, conflicting repeat, then links |
| Write | `load.insert_sql`, `quarantine_sql`, `fixed_sql` | Good rows once each; rejected rows to the restricted quarantine with a reason; waiting rows retried and marked FIXED (D-101) |
| Check | `checks.run` | BLOCK: every Bronze row in Silver or the quarantine, every Silver row traces to Bronze, keys, links, rules, tokens are not raw values, audit chain. WARN: held rows, repeated unique values, account without holder |
| Record | `job.record_run` | `pipeline_run`, `data_quality_result` and an audit event on their own chain `silver_build`, also after a failure |

| Problem | What the code does |
|---|---|
| The secret is missing | Status `SECRET_MISSING`; nothing is created or written |
| The practice answer is not exact | `PRACTICE_FAILED`; the real build does not start |
| A value is not a valid type, or a time has no zone | Row quarantined with its rule and reason; nothing is guessed |
| No exchange rate for the payment's day or the 7 days before | The payment waits and is looked at again each run; loaded and marked FIXED when a rate arrives |
| The same row arrives twice | Kept once, counted |
| Two rows with one key but different values | Both quarantined |
| A row's parent is not there yet | Quarantined as waiting, looked at again next run, loaded and marked FIXED when the parent arrives |
| The build stops part way | Running again handles only rows not yet handled; a failed run is recorded as FAILED |
| Building again | Adds nothing |
| Free text (`reference_text`, notes) | **Not masked** in this phase (redaction is Phase 9) |

```
step verify:   load nothing, no secret -> show the value comparison counts exactly planted wrong values
               -> no false alarm on the practice rows -> every Silver value against its Bronze text
               -> every other check -> record (stop at the first step that is not trustworthy)
```
The value comparison (`values.run`, D-104) uses only the database's own functions; tokens are checked for matching, never recreated. Ran in Databricks 2026-12-03 UTC: all 249,387 rows matched.

To rehearse on this computer: `python -m aml_platform.silver.local --data <dataset folder> --out <new folder>` (Bronze, Silver, Bronze, Silver, check). It runs the SQL in SQLite; it is not Databricks.

## 13. Building Gold (stage 5A RAN in Databricks 2026-12-04; stage 5B built and rehearsed on this computer: 1,576,016 rows in 18 tables; RAN and passed in Databricks 2026-12-05, third run: 1,576,016 rows in 18 tables)
**Gold** is facts calculated from Silver for AML analysis. A **feature** is one such fact. The rule that matters most: a fact for day D uses only what the bank had **recorded** by the end of D (D-106). Gold holds facts and flags: no scores and no findings (Phase 6). Approved 2026-12-03; the plan is in docs/platform/PHASE5_GOLD_PLAN.md.

```
step gold2:  create gold, gold_sensitive and gold_test objects
             -> practice on a made-up world with hand-worked values, recalculated a second way too
                (stop if anything differs)
             -> stop if the latest Silver build failed, held rows back, or left no record
             -> build a new numbered version of all 18 tables -> build again (must add nothing)
             -> checks -> second calculator on a sample -> rebuild one day without its future
             -> record (results, pipeline run, audit event); Silver must be unchanged
```

| Step | Where | What and why |
|---|---|---|
| Start | `main`, `start` in `aml_platform/gold/launch.py` | Needs `--yes-use-databricks`; shared `submit_and_judge` (D-094); the Silver check run must have passed |
| Judge | `problems` | Wanted totals are in `STEPS`; a missing result counts as failed (D-006) |
| Create | `tables.provision` | Tables from `schema.py`; a build log; never drops, replaces or creates a catalog (D-105) |
| Practice | `practice.self_test`, `job.try_practice` | Traps: a payment recorded a day late, one reversed later, a KYC fact that changes later (D-109) |
| Silver gate | `job.held_back` | Reads Silver's own record of its checks (D-111) |
| Choose the build | `load.input_fingerprint`, `code_fingerprint`, `choose_build` | Same Silver and code: nothing added; a stopped build is finished; any change: new number (D-107) |
| 1. Activity | `activity.views` → `account_activity` | One row per side of a payment; "looks back" values are worked out once, from what was known then |
| 2. Links | `network.views` → `network_edge_daily` | Payments, shared devices, shared addresses, ownership, wallet transfers |
| 3. Totals | `features.account_window_views`, `customer_window_views` → `*_window` | 1, 7, 30 and 90 day totals for each day with recorded activity and each month end; `features.usable` is the time rule |
| 4. Features | `features.*_features_views`, `*_behaviour_views` → `*_features_daily`, `*_behaviour_daily` | The approved columns, then ratios, peers, circles, devices, geography |
| 5. Payment signs (5B) | `indicators.transaction_indicator_views` → `transaction_indicator` | One row per payment side that went through, as known the day it was recorded (D-113) |
| 6. Profiles (5B) | `profiles.*_profile_views` → `account_profile`, `customer_profile`, `counterparty_profile`, `business_profile` | One row per subject and month end; an alert or case result only from its closing date (D-112) |
| 7. Pattern values (5B) | `indicators.typology_indicator_views` → `typology_indicator` | One row per customer and month end, values for the 12 patterns, no verdict |
| 8. Past alerts and cases (5B) | `analytics.*_analytics_views` → `alert_analytics`, `investigation_analytics` | Counts per month end and kind, as they stood then |
| 9. Sensitive facts (5B) | `sensitive.customer_sensitive_views` → `gold_sensitive.customer_sensitive_profile` | The only reader of the sensitive KYC facts (D-114) |
| 10. Catalog | `load.fill_catalog` → `feature_catalog` | Meaning, window, sources, time rule, sensitivity and patterns of every column |
| Check | `checks.run` | Activity and payment signs equal Silver; totals and other parties' money recalculated straight from Silver; customers equal their accounts; every day and every month-end subject has its row; past alerts and cases add up; keys, rules, only listed columns, audit chain |
| Second calculator | `job.recalculate`: `reference.run`, `reference_b.run` | Plain Python works out the same values from Silver for a sample, every link, and all alert and case numbers |
| Rebuild without the future | `checks.cut_off`, `cut_view`, `proof_day` | Silver is cut after one day and results not yet known are blanked; activity is rebuilt into `proof_activity`; that day's totals and every 5B table must be identical |
| Record | `job.record_run` | `pipeline_run`, `data_quality_result` and an audit event on their own chain `gold_build`, also after a failure |

| Problem | What the code does |
|---|---|
| The practice answer differs | `PRACTICE_FAILED`; the real build does not start |
| Silver held rows back, failed, or left no record | `SILVER_INCOMPLETE`; no real data is written |
| Fewer than 90 days of data before a day | The row says so (`window_complete`, `complete_30d`, `complete_90d`) |
| A payment is recorded days late | Earlier days never see it; a later payment keeps what was known when it was recorded (D-115) |
| An alert or case closes after the month end | It counts as open at that month end |
| A fact has no history (address, residence, country rating) | Today's value, labelled in the catalog |
| A payment is reversed | Counted until the day the reversal was recorded, not after |
| A build stops part way | Running again finishes the same number, table by table |
| A check, the second calculator or the rebuild disagrees | `CHECKS_FAILED`; the build stays, the run is recorded as failed |
| Silver changes during the run | `CHECKS_FAILED` |

**What the values are for:** docs/platform/PHASE5_HOW_GOLD_SUPPORTS_AML.md.

**What Gold may read** is the fixed list `SILVER_READ` (22 tables); never the answer key, the raw layers, the restricted names or the watch list (D-108, D-112). The sensitive KYC facts are kept in `gold_sensitive`; who may read it is not yet restricted (stage 5S).

To rehearse on this computer: `python -m aml_platform.gold.local --data <dataset folder> --out <new folder>` (Bronze, Silver, Gold in SQLite; it is not Databricks). Add `--silver <earlier folder>` instead of `--data` to start from a saved Silver. To try the practice on real Spark: `local_data/spark_env/Scripts/python.exe -m aml_platform.gold.spark_local`.

## 14. Detection (Phase 6, stage 6A: built, runs on this computer only)
**Detection** is fixed program code that looks at **every** customer and records a **finding**: "this looks like this pattern, because of these facts, in these payments". A **rule** is a list of conditions, each worth points. 6A covers three patterns: structuring, layering and money mules. Plan: docs/platform/PHASE6_DETECTION_PLAN.md.

**How it differs from the investigation agents** (sections 1 to 6):
| | Detection engine | Investigation agents |
|---|---|---|
| Question | Which customers and payments look suspicious? | What can be said about this one flagged account? |
| Looks at | Everyone | One account |
| Uses an AI language model | No (D-126) | Yes |
| Same input, same answer | Yes | Not guaranteed |
| Produces | Findings, evidence, scores, an allow or hold answer for a payment | A checked draft report for a person |

```
slow path (all of Gold):  rules/ + batch.detect -> findings.findings -> batch.evidence
                          -> typology_result, typology_evidence, risk_score -> pipeline run + audit
fast path (one payment):  stream.engine.Engine.decide -> state.Book (facts in memory) -> same rules/
                          -> ALLOW / HOLD / BLOCK, with reasons and the time taken
proof the two agree:      stream.replay.Parity compares memory with Gold at the end of every day
scoring (separate):       evaluation/program.py  <- the only reader of the answer key
```

| Step | Where | What and why |
|---|---|---|
| Rules (the three of stage 6A; the nine of stage 6B are under Stage 6B below) | `rules/structuring.py`, `rules/layering.py`, `rules/money_mule.py` | One declaration each; every condition says where its limit comes from (D-126) and what kind of evidence it is; since detector D2 (D-130, D-131) layering and money mule need a second kind of evidence before any finding, a person's 10,000 and a business's 100,000 are the "material" sums, and a money mule is a person's account |
| Facts | `batch.account_days`, `batch.customer_days` | Gold's row for a day, so nothing later is used |
| Judge | `batch.judge`, `rules.evaluate` | A missing fact means "could not judge" and is counted, never "clear" (D-006) |
| Findings | `findings.episodes`, `findings.finding` | Days up to 30 apart are one finding; it keeps the day it was first seen |
| Payments behind it | `batch.evidence` | Inside the window, known by its end, not reversed by then, of the kind the rule looks for |
| Scores | `batch.score_rows`, `findings.combined` | Strongest pattern in full, 10 points for each further one, at most 100; 70 or more is HIGH; reasons are stored |
| Save | `batch.run`, `record.append` | Same code on the same Gold build adds nothing; a half-finished run is completed without doubles (D-127) |
| Fast decision | `Engine.decide` | BLOCK only an authoritative identifier match from the `BlockList` (policy SBP-1, D-143, since detector D5; the current data has no identifier columns, so the list is empty and nothing is blocked yet); HOLD a payment that is evidence of a HIGH rule, or when facts are missing; else ALLOW (D-124, D-128). The fast path judges only the three original patterns; the nine of stage 6B run on the slow path only |
| Replay | `replay.replay` | Feeds recorded payments in the order the bank recorded them, times each decision |
| Score | `evaluation/program.py`, `evaluation/metrics.py` | Refuses unless the deciding code is committed, pushed and is the code that made the findings; prints totals only (D-123); shows any finding, findings at HIGH only, and customers whose combined risk score is HIGH |

| Problem | What happens |
|---|---|
| A fact cannot be worked out | The slow path counts the day as not judged; the fast path holds the payment |
| The search for loops gets too large | Loop facts are left out; rules needing them cannot be judged |
| Data covers less than the rule's window | The finding is marked incomplete, with the reason |
| A subject has no finding | It has no score row. That is not a statement that it is clean |
| The memory and Gold differ | The local run ends with an error code and lists examples |
| Someone changes a limit after seeing scores | The version changes; scoring needs a new commit and push, so history shows it |

**Run on the 6,000-customer data (this computer):** 1,504 findings on 957 customers; 119,383 payment decisions, 1,015 held, middle time 0.31 ms, slowest 412 ms (Python's memory clean-up); 2,007,688 facts compared between the two paths, none different. Scores against the answer key: all 9 planted laundering stories were seen, but 989 customers were false alarms (precision 0.019, recall 0.905); 25 of 72 laundering payments were held, and 0.8% of other payments (see the plan).

**Detector D2 (2026-12-06), label-free effect on the first dataset:** customers with any finding 957 (16.0%) to 139 (2.3%), at HIGH 219 (3.6%) to 65 (1.1%), payments held 1,015 to 232; 2,243,126 facts compared with Gold, 0 different. Scores of D2 against the answer key: false alarms 989 to 141 and recall 0.905 to 0.381 on the first dataset; dataset B behaved the same (see the plan). The two sealed datasets C and D were then scored once each (D-132): precision 0.085 and 0.097 for any finding, recall 0.50 and 0.63, in the same range.

**Detector D3 (2026-12-06, D-133):** after a root-cause analysis on the development datasets only (`detection/evaluation/diagnose.py`, which refuses every other dataset), money mule needs at most 2 payees and more than half passed on; layering needs money out of at most 1.5 times money in; structuring judges persons only (the customer's kind is now a fact of the customer rule on both paths). Findings on the first dataset 164 to 76; payments held 232 to 36; the two paths still agree. On the sealed datasets E and F the combined HIGH queue had precision 0.381 and recall 0.364 together (E 0.522 and 0.545, F 0.210 and 0.182; D-134).

**Stage 6B (2026-12-06, D-135 to D-137, detector D4):** the nine other patterns. Gold gains the near-limit cash count over 30 and 7 days (tables made earlier get the new columns added, nothing else changes). Before detection runs, `detection/screening.py` (the one step that reads names) compares people, companies and outside companies with the made-up list and saves only ids and scores. The slow path then also reads each customer's pattern values at every month end (`gold.typology_indicator`) and judges the nine pattern rules (`rules/funnel.py`, `shell.py`, `trade.py`, `cash_business.py`, `crypto.py`, `assets.py`, `hawala.py`, `sanctions.py`) with the same frame; sanctions findings cite the list entries. The fast path still judges only the three old patterns, and (in detector D4) blocked only a customer whose own name is a confirmed match. [Superseded: detector D5 removed that name-based block; see stage 6C step 6C-1 below and D-143.]

**Result of stage 6B:** the nine patterns on the sealed datasets C and D: hawala and trade-based are usable leads (precision 0.2 to 0.3), shell, real estate, luxury and sanctions flag many ordinary customers, funnel and crypto miss most stories; the combined HIGH queue of all twelve patterns has precision 0.13 to 0.15 and recall 0.43 to 0.46 (D-138). No pattern is called validated.

**Stage 6C (2026-12-06, D-139): design only.** The owner approved the direction with additions; the design package (PHASE6C_DESIGN.md, PHASE6C_DATASET_SPEC.md, PHASE6C_GOLD_DATA_DICTIONARY.md, PHASE6C_ROADMAP.md) proposes a temporal relationship graph, cross-customer and multi-account sequence detection, historical baselines, findings that name their customers, accounts, transactions, relationships, timestamps and reasons, case candidates, evidence-completeness and data-quality scores, incremental daily processing with late-data handling, and three separate scores. Nothing is built; no dataset is generated.

**Stage 6C step 6C-1 (2026-12-06, D-140 to D-143, detector D5):** the foundations. `aml_platform/migrations/` applies additive changes in order with checksums and a history; M001 adds the finding-contract tables and nullable columns on `typology_result`, M002 the processing, late-arrival, backfill and data-quality tables. `detection/contract.py` refuses a finding that lacks subjects, cited records, reasons or timestamps. `detection/processing.py` keeps a watermark that moves only when a run succeeds and sorts payments into on time, late or backfill. The fast path now takes only a `BlockList` of authoritative identifier matches (`detection/blocking.py`, policy SBP-1): a name never blocks. `aml_platform/vault.py` keeps the sealed seeds outside the repository. Nothing is generated and nothing ran in Databricks; see docs/platform/PHASE6C_G1_REPORT.md.

**What 6C-1 has and has not been tested on:** its tests (1,688 in the whole suite; full run on commit `f8e57df`) ran on the local SQLite stand-in with the small practice Gold. They were not run on Databricks (Delta) and not on a full-size Gold. The migrations, the finding contract and the processing state are tested but **not yet used by any detection run**. The blocking rule is **not operational**: the current data has no identifier columns, so the block list is empty and no automatic block can happen until step 6C-2 adds them. Rolling a migration back drops only its own tables and leaves the seven added columns in place. Detector D5 has **not been scored**: it changed fast-path verdicts only (29 on dataset A, 12 on B), and the slow-path findings on A and B are identical to the recorded runs.

**Dataset status (2026-12-06):** A and B are development datasets. C and D were used up (D2 in D-132, the twelve patterns in D-138). E and F were scored once, for the three original patterns (D3, D-134). None of A to F may be reused as fresh sealed data for stage 6C; the sealed sets 6C-C and 6C-D do not exist yet.

**Stage 6C step 6C-2 (2026-12-06, D-144 to D-147): approved, carried out one step at a time.** Step 0A (done): the baseline commit `5b1440e` was verified, the full suite run once on a clean copy (1,688 passed, 0 skipped), and the annotated tag `gen-v0.1.0-pilot` created and pushed; its message holds the fingerprints, the DM1 hashes and the environment. Step 0B (done, documents and board only): GENERATOR_VERSIONS.md, TEST_BASELINE.md with the sorted test ids, PHASE6C_ACCESS_CONTROL.md, and the withdrawal of the development author's drafts of templates 5 and 6 and families 6 and 7. Nothing in the code changed: no template vocabulary, no agent and no 6C dataset exist yet (steps 4 to 10). **Step 1 (done, design only):** `docs/design/model_spec.py` gained a DM2 section (8 optional columns on 3 existing tables and 4 new tables; DM1 untouched) and `aml_platform/model.py` takes a version that defaults to DM1; every existing reader still gets DM1, and nothing reads DM2 yet. `DM2_ADDITIONS.md` lists exactly what DM2 adds. **Step 2 (done):** `generator/config.py` has the profile `c6` (data model DM2, reports generator version 0.2.0 through `version_for`; the default profile still reports 0.1.0 and keeps every hash), the recipes `c6-dev` and `c6-dry` (provisional sizes), `generator/batches.py` writes the empty DM2 columns and tables for `c6` only, and `generator/manifest.py` with the `lock` and `verify` commands writes a reproducible manifest (per-file SHA-256) and locks a finished dataset, which `generator/writer.py` then refuses to write to, resume or extend. **Step 3 (done, local stand-in only):** Bronze and Silver take the data model from their `Places` (default DM1, so every existing call is unchanged): `bronze/contract.py`, `tables.py`, `release.py` (a DM2 list is marked `data_model: DM2` and refused by a DM1 load), `loader.py`, `checks.py`, and `silver/contract.py`, `tables.py`, `load.py`, `checks.py`, `values.py`. A listed identifier is tokenised in the domain of its type (`national_id` or `registration_identifier`, the same as customers and companies) so list and customer tokens match; a missing or unknown type goes to the quarantine (`TOKEN_DOMAIN`). The raw identifier stays in Bronze; see `docs/platform/IDENTIFIER_PRIVACY.md`. **Step 4 (done, this computer only, D-149):** `aml_platform/generator/c6/` reads a declarative template (`templates_dev/*.json`, 108 files: templates T1 to T4 and families L1 to L5 for each of the 12 typologies) and checks it against the controlled vocabulary (`vocabulary.py`, described in `docs/platform/C6_TEMPLATE_VOCABULARY.md`; typology definitions are in `typologies.json`); `interpreter.py` chooses the customers (`choose_people`), plays the steps payment by payment through the existing `Context` and `Ledger` with the scenario's seeded random numbers, then checks the template's promises (`check`); `signature.py` makes the evaluation-only signature; `capacity.py` works out how many customers 720 scenarios need and places them in the development populations (`PHASE6C_CAPACITY_WORKSHEET.md`). **Step 5 (done, this computer only, D-150):** for the `c6` profile `generator/batches.py` calls `c6/plant.py` instead of the first generator's planting. `c6/plan.py` (`plan_part`) fixes, for each part, which 240 scenarios there are, which batch and customers each gets, its start day and the planned links, from the recipe and that part's own populations; `plant` plays each template through `c6/interpreter.py` (specialised parties claimed by one typology, `c6/sharing.py`), checks its promises and writes the answer key with `scenario_template` and `scenario_link`; `background.py` then fills the batch. `reference.py` gives companies registration numbers and list entries programmes, identifiers and aliases. The checker (`quality/report.py`) loads c6 data under DM2 and adds `quality/c6.py` and `quality/sharing.py`. Both complete development datasets were written to `local_data/step5_final_c6_a` and `_b` to be checked (D-151); connected customers play one typology only (`c6/sharing.relatives`), and the pooled payment margin is an open failure. **Step 6 (done, this computer only, D-152):** for c6, `generator/posting.py` decides when each payment is recorded (`posted_ts`: mostly the same day, some 1 to 15 days later, slower for two outside feeds); `split_late` puts what is not recorded by the period's last day, a late-connected feed's 60-day catch-up and the crypto records pointing at them into `late-0000.parquet` files; `bronze/release.publish(..., late=True)` releases them after the parts, changing no earlier release. **Step 7 (done, this computer only, D-153):** for c6, `generator/rhythm.py` decides when payments happen (pay at month end, bills early, transfers on working days, cash 9-17, some evenings), used by `background.pay` and by `c6/interpreter.in_rhythm` for stories; `generator/prices.py` writes `commodity_price_history` in batch 0 and prices trade invoices from their own day; about 10% of stories are cut off at the end of the data (`c6/plan.py`, marked only in the answer key). `python -m aml_platform.quality.validation --data <folder>` (separate from the data checker) prints the D-146 statistics: the pooled payment margin **fails**, the clue tests pass (PHASE6C_STEP7_REPORT.md). Gold and detection do not yet handle c6, and reassessment after late data is designed, not built (PHASE6C_C6_PIPELINE_ASSESSMENT.md). **Step 8 (done, this computer only, D-154):** `aml_platform/heldout/` prepares the held-out work without doing it. `python -m aml_platform.heldout build writer|reviewer` (`workspace.build`) writes the two folders next to the project from an allow-list; `probe` (`probe.probe`) tests the installed program's restrictions with a stand-in and no AI, `preflight` is the owner's tiny signed-in check, and `command` prints the line the owner runs to start a restricted session; later `check` (`check.check`, vocabulary and trial runs), `seal` (`seal.seal`, into the vault with a manifest), `build reviewer --with-heldout`, `collect` (`review.collect`, counts only) and `audit` (`audit.audit`, the session record). No session has been started and no held-out template exists. **Step 9 (done, this computer only, D-156):** `python -m aml_platform.dryrun` (`dryrun.run`) takes the dry-run data through generate, check, statistics, Bronze and Silver (before and after the late release), Gold with its own checks, second calculator and past-day proof, and both detection paths (not scored); `dryrun.compare` checks two runs. Gold and detection code is unchanged; Gold ignores the dated prices, its past-day proof fails on a day with no payment, and the job steps made for DM1 refuse c6 (PHASE6C_STEP9_REPORT.md). **Step 10 (D-157):** no code; the state of the whole project is in `docs/platform/READINESS_REPORT.md`. **Stage 6C-3 (this computer only, D-158):** the development datasets are made with `generator run --recipe c6-dev --parts 3` into `local_data/c6_a` and `c6_b`, checked (`quality/report.run_checks`), measured (`quality/validation.py`), accepted for story counts and fairness (`python -m aml_platform.quality.acceptance`, `quality/acceptance.examine`), then locked (`generator lock`). `python -m aml_platform.rehearsal --data <locked folder> --out <new folder>` (`rehearsal.run`: `admit`, then `chain`) loads each through Bronze, Silver and Gold with their checks, second calculator and past-day proof; it runs no detection and stops itself on low disk or after four hours (`Watch`). The independent writer and reviewer will be separated procedurally, not technically; see PHASE6C_ACCESS_CONTROL.md. **Gold fix (D-159, C-090, 2026-12-09):** a payment behind an alert is counted by `counterparty_profile` (`gold/profiles.py`) and `alert_analytics` (`gold/analytics.py`) only from the day it was recorded, and the independent calculator (`gold/reference_b.py`) follows the same rule; `python -m aml_platform.rehearsal --data <dataset> --gold-from <earlier rehearsal> --out <new folder>` builds Gold again from a saved Silver without running Bronze or Silver again. **Stage 6C-4 pre-work and group 4a (D-160, D-161, C-091, 2026-12-09):** the past-day proof now rebuilds as of its own day (`gold/checks.py` `CutPlaces.through`, C-088 fixed), runs on every month end in a fresh session (`python -m aml_platform.proofmatrix --data <dataset> --from <rehearsal> --out <folder> --shard i/n`), the Silver tables it cannot rebuild by date are listed in `checks.NOT_CUT` with reasons, and `gold/pricing.py` fixes the dollar-invoice and dated-price rules F2 will use. Gold F2 group 4a (`aml_platform/gold/f2/`: `source.py` reads F1's `account_activity` and a few allowed Silver tables; `flows.py` matches money out to money in (FIFO_168H) and finds paths; `signals.py` and `baselines.py` work out the daily values; `build.py` writes the seven F2 tables beside F1's under its own numbered build; `checks.py` and `reference.py` hold the ordinary checks, the independent second calculation and the past-day proof) is built and proved by `python -m aml_platform.f2rehearsal --data <dataset> --from <rehearsal> --out <folder>`, which also proves that every Silver and F1 table is exactly as it was. **Stand-in index (D-163, C-092, 2026-12-10):** `gold/local.py` also indexes `digital_session(session_id)`, so that the past-day proof's session match starts from the payments, as the normal build does, instead of reading every payment out once for each session; it changes how fast the local stand-in runs, not what any query returns.

**Stage 6C-4 steps S1 and S2 (2026-12-10, D-164, D-165, C-093, C-094; accepted by the owner; local stand-in only).** Two safety fixes. Neither accepts stage 6C-4 or gate G4a.

```
F2 build (S1):    gold/f2/build.py build -> choose_build -> _fill, for each table and the catalog:
                    compute -> write if it holds nothing -> read back and compare (_stored_as_computed)
                    -> only when all match: SUCCEEDED
migrations (S2):  apply_all / apply_next -> check definitions -> catalog is ours -> schema -> check registry
                    -> no table of a not-started migration is already there (added in S3)
                    -> APPLY_STARTED -> create -> verify -> APPLIED
                  roll_back -> check definitions -> catalog is ours -> check registry
                    -> same definition as APPLY_STARTED -> check owned tables
                    -> ROLLBACK_STARTED -> drop -> ROLLED_BACK
                  events / history / status -> check registry -> read only
```

| What can go wrong | What happens |
|---|---|
| An F2 build stopped part way | The next run keeps tables that match and fills empty ones; if any holds other rows, even part of the right ones, that build is rolled back as abandoned and a new number is built (D-166) |
| Rows just written do not read back as computed | The build stops with `StoredContentError` and is rolled back as abandoned (D-166) |
| An apply or roll-back stopped part way | Calling it again finishes it; nothing else starts meanwhile |
| A later migration is asked for before an earlier one | Refused; nothing is created |
| A migration was applied and then rolled back | It is not applied again |
| A table already exists under a migration's name | Refused; the table is left as it is |
| The registry is in the earlier format, or its protections changed | All six operations refuse; nothing in it is changed |
| Two runs at once | Not supported: there is no lock |

Changed by step S3 (below): the F2 tables are now made by migration M003, and `f2rehearsal` applies the migrations.

**Stage 6C-4 step S3 (2026-12-11, D-166, C-095; accepted by the owner; local stand-in only; not committed when written).** The F2 tables are in the migration registry, and an F2 build has a life: `STARTED`, `SUCCEEDED`, and `ROLLED_BACK`, which is final. It does not accept stage 6C-4 or gate G4a.

```
F2 build:       f2/build.py build -> lifecycle.writer (one writer) -> require_same_session
                  -> require_registry (M004 applied since D-167) -> input check against F1's fingerprint
                  -> choose_build -> STARTED (new number) -> _fill (as above)
                  -> input check again -> SUCCEEDED
                  rows differ / do not read back / Silver changed -> ROLLED_BACK "abandoned: ..."
rollback:       lifecycle.roll_back -> writer -> same session -> registry -> one ROLLED_BACK line
to use values:  lifecycle.serving_build  (succeeded, not rolled back, input fingerprint and code current)
to prove them:  lifecycle.proof_build    (succeeded, not rolled back, any code) <- proofmatrix --f2
rehearsal:      f2rehearsal -> restore saved Gold -> apply_all (M001 to M004) -> build -> checks
```

| What can go wrong | What happens |
|---|---|
| F2 tables made the earlier way are there before M003 | Apply refuses before applying any migration; nothing changes |
| M003 is not applied | The F2 build and rollback refuse; the build makes no table (since D-167 the build and serving need M004; withdrawing a build needs M003) |
| A second writer in the same process, or a session that is not the stand-in | Refused |
| The SQL runner belongs to another session | Refused before anything is read or written |
| A log line's status or build number is not the one asked for | Not written |
| Silver's row count or load time changed before the build | Refused; nothing is written |
| It changes during the build | The build is rolled back as abandoned |
| The abandoning line cannot be written | The build stays `STARTED`; it can succeed later only after every table is compared again |
| A build is rolled back | In that database it is never resumed or chosen again; its rows stay. A copy saved earlier is not changed and can still serve it. A rollback withdraws that build number, not the calculation: neither the number nor the log takes part in it. Rebuilding from the same F1 and Silver data, with the same code (including shared constants outside the F2 fingerprint) and the same Python version, gives the same feature values under a new build number, which can then be served. Matching fingerprints alone do not guarantee this. |
| M003 is rolled back | The ten F2 tables are dropped; no other table or row changes apart from the two migration-history entries; M003 is never applied again; building, serving and rolling back an F2 build are refused; historical proof fails with a raw "no such table" error. Tested on practice data only (`tests/test_platform_f2_rollback.py`). |
| No build qualifies for serving | Refused; no falling back to older code |
| A reader has chosen a build that is then rolled back | It may finish; the next choice does not get it |

Limits (D-166): the writer guard covers one process; Databricks is not covered; the input fingerprint sees only row counts and load times; a succeeded build is not compared again.

**Peer comparisons (2026-12-12, D-167, C-096; approved by the owner; invented practice data only; not committed when written).**

```
month end:   build.baseline_rows -> baselines.peer_chain (narrowest to widest group)
               -> baselines.compare_peers -> assign_peers (narrowest with 20 others, else widest)
               -> whole category -> baseline_peer_daily (description, customer included)
               -> median_without -> peer_count, peer_median, peer_mad, peer_z (customer left out)
checking:    checks.peer_rules (count = category - 1; figures only at 20 or more)
             reference.peer_groups + compared_with_others (brute force, own code)
migrations:  M004 adds the three peer columns; its roll-back removes exactly those
               (no other migration may remove columns: migrations._check_definitions)
old builds:  checks.cut_off -> has_peer_figures -> no: compare the rest,
               report not_comparable_made_before_M004 -> proofmatrix status NOT_COMPARABLE
```

| What can go wrong | What happens |
|---|---|
| Fewer than 20 others even in the widest group | The count is stored; median, spread and score stay empty. Not judged, not "normal" |
| A proof of a build made before M004 | Everything else is compared; the peer figures are reported as not comparable and the proof does not pass |
| M004 is rolled back | Exactly the three columns are removed; M004 is not applied again; building and serving F2 are refused |
| Another migration asks to remove columns | Refused before anything is read or written |
| A newer build has lost all its peer counts | Reported as made before M004 (a known limitation); it never passes |
| M003 is asked to roll back while M004 is applied | Refused: only the last migration may be rolled back |

**Reversed payments in flow links and paths (2026-12-13, D-168, C-097; approved by the owner; invented practice data only; not committed when written).** A payment counts as reversed from the day its reversal was recorded.

```
links:    build -> flows.build_links -> links_of_account (no link if the money in or the payment out
            has a reversal recorded by the link day, the day the payment out was recorded)
paths:    build.flow_rows -> flows.reversal_days -> path_rows -> enumerate_paths
            (leave out a path, and every longer one, holding a payment whose reversal was recorded
             by the path day, the day its last payment was recorded)
type:     path_rows -> standing: SPLIT and MERGE count eligible links only, those known on the path
            day whose own two payments have no reversal recorded by then
signals:  unchanged: signals.forwarded_links already leaves out payments reversed by the signal's day
checking: checks.reversal_rules (every stored link and path)
          reference.Second.links / paths (its own code, from Silver)
```

| What can go wrong | What happens |
|---|---|
| A reversal is recorded after the link was made | The link stays; signals for later days stop counting that payment |
| A payment on a chain is reversed before a later payment on it is recorded | The longer path is not written; the links stay, and only eligible ones count toward split or merge |
| A stored link or path holds a payment reversed by its own day | An ordinary check fails |
| A payment further up the chain was reversed | The later link still stands: each link is judged on its own two payments |

**The limit of 50 paths from one starting payment (2026-12-13, D-169, C-098; approved by the owner; invented data only; not committed when written).**

```
build:     flows.path_rows -> enumerate_paths -> _paths_from: take paths earliest path day first,
             then by payment ids; stop at 50; mark those dated the day the 50th place was filled
checking:  reference.Second.paths (its own code: list every path, sort, take 50, mark)
report:    checks.depth_cut_report / depth_cut_counts (read-only, D-170); f2rehearsal records the counts
```

| What can go wrong | What happens |
|---|---|
| A later day adds paths to a start | Nothing earlier changes; once the 50 places are taken, nothing more is written for that start |
| `truncated` is true | The limit was reached and the list may be incomplete, even if no further path exists |
| A path holds a reversed payment | It takes no place |
| The newest day's data is still arriving | That day's paths and marks can change; nothing checks that a day is complete |
| Records dated to an earlier day are loaded late | A new build can give that day and later ones different results; nothing keeps past results fixed |
| A chain is longer than four payments | The rest may be in no path and no path row is marked. The report names a link one payment further; it does not show that the paths are complete. Accepted for now (D-170) |

Above, "a later day" means recorded later. A payment that happened earlier but is recorded now changes only days from its recorded day on (D-106).

**Speed limit:** a decision's time grows with how busy the account is; a very busy account takes tens of milliseconds, not under one (D-129).

**Not built:** anomaly, graph and trained models (6C), Databricks (6D), alerts and work queues (Phase 7). (The other nine patterns and name screening were built in stage 6B, on the slow path.) No real payment system is connected.

To run: `python -m aml_platform.detection.local --silver <saved Silver folder> --gold <Gold folder> --out <new folder>`. To score afterwards: `python -m aml_platform.detection.evaluation.program --run <that folder> --data <dataset folder>`.

## Corrections made on 2026-11-23 (FLOW.md checked against the code)
Every backticked file and function name was checked to exist, and each step's call order was read in the code. All names exist. These statements were wrong or incomplete and are now fixed:
1. Section 5 (and Step 1) said a network-expansion limit "marks the evidence incomplete". It does not: only a warning is added; the `complete` flag inside `Expansion` is never read (`ingestion/pipeline.py` uses only `net.warnings`). Also added to Section 7. DECISIONS.md D-004 had the same wrong wording and was corrected on 2026-11-23.
2. The Section 2 diagram drew Steps 1 to 4 side by side as if parallel. They run one after the other.
3. Step 7 (canary) listed only some failure causes and implied it follows the normal job path. It calls `run_investigation` directly (no job record, no audit) and fails on any failed or incomplete run, wrong tier or typology, wrong draft decision, fewer than 90% sentences supported, or fewer accounts evaluated than planned. The full function chain is now listed.
4. Section 4 showed `make_run_fn` being called by `process_job`. It is created in `investigate_main` and handed to `investigate`; `process_job` only calls the function it returns. `_prepare` and `make_provenance` were missing and are added.
5. Step 0 said an invalid id is refused "before anything is written". The tables are created and the index is built first; only job records and audit events are not written.
6. Step 0 cited C-014 (a model-call hang) as a start-up failure. Removed; it is now cited in Section 5 where model calls are discussed.
7. Step 0 now includes how the page follows a run (`api`, `watch`, polling `GET /api/runs/{run_id}` every 5 seconds, and the "Both" option that sends two requests).
8. Step 1 now notes that `run_ingestion` validates the account id a second time.
9. Step 4's failure text said any failure is recorded as `faithfulness_error`. A missing model setting is raised before the `try` block and would crash the job instead.
10. Step 5 now includes provenance (models used) and step timings. Section 5 notes that Claude calls have no deadline set.
