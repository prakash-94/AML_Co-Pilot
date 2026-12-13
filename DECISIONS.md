# DECISIONS.md - what we chose, when, and why

How to read this file
- Every fact here was checked against the code, tests, docs, README or git history on 2026-11-19. Each entry has an "Evidence" line saying where.
- Dates come from git. The repository's history starts on 2026-10-11, and its first real commit (`bbdd4c5`) holds everything built before that day. Work from before then cannot be dated, so it says "by 2026-10-11 (exact date UNKNOWN)".
- UNKNOWN means the repository does not say. The owner must answer; nothing here is a guess. All UNKNOWN items are collected at the end.
- "Who decided" is UNKNOWN unless the owner stated the choice (D-001 and D-002 reasons were stated by the owner).
- Test count: 577 passing on 2026-11-19. No test has been removed in the recorded history.

## D-001 - Score risk with plain rules, not a trained ML model
- Date: by 2026-10-11 (exact date UNKNOWN; the 2026-09-28 date in the owner's template cannot be confirmed from git)
- Status: Accepted
- The problem: Give each flagged account a 0-100 risk score.
- Options considered:
1. Plain rules (two detectors, up to 50 points each) - good: explainable to an investigator, needs no training data / bad: fixed thresholds, a new pattern needs a new rule
2. Trained ML model - good: can learn patterns nobody wrote down / bad: needs training data and is harder to explain
- Decision: Plain rules. ML stays a possible later addition.
- Why: The score must be explainable, and no training data exists (both reasons stated by the owner).
- Trade-off we accepted: Only two typologies have detectors. Jurisdiction risk is described in the evidence but not scored.
- Who decided: owner (stated in the project notes)
- Revisit when: real labelled data exists to judge an ML detector fairly.
- Evidence: `detection/risk_score.py` ("Purely mechanical - no LLM here", weights 50 + 50, high from 70, medium from 30); `README.md`; `typology_docs/README.md` (five typologies have no detector).

## D-002 - The model writes, plain code checks
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: Models vary from run to run, even at temperature 0, and can invent facts. A bank draft cannot contain invented amounts or dates.
- Options considered:
1. Trust the model's own self-check - bad: a model policing itself
2. A second model call that must QUOTE proof, then code verifies the quote exists - good: the quote is checkable
3. UNKNOWN - ask the owner whether others were considered
- Decision: Option 2, plus code-side rules after every model call: a typology match citing evidence that was never retrieved is dropped; a narrative sentence with an amount, date or id found nowhere in the evidence is dropped; `detector_corroborated` is set by code and never shown to the model.
- Why: The owner's reason is above. In the code, `finalize_assessment`, `finalize_narrative` and `finalize_faithfulness` all say the model "is allowed to be wrong; this is where that stops mattering".
- Trade-off we accepted: Extra model calls cost extra money and time. The fact check passed 80% of Claude drafts and 67% of Gemini drafts outright, so about 20% (Claude) to 33% (Gemini) go to a human flagged.
- Who decided: owner (stated in the project notes)
- Revisit when: UNKNOWN - ask the owner.
- Evidence: `agents/typology.py`, `agents/narrative.py`, `guardrails/faithfulness.py`; `README.md` results table.

## D-003 - Detect structuring over a 90-day window, not 7 days
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: Structuring means splitting cash deposits to stay under the $10,000 reporting limit. A short detection window missed a real structuring account in the data.
- Options considered:
1. 7-day window - good: UNKNOWN / bad: "missed it entirely" on live data (the account spread its deposits about 52 days apart across three branches)
2. 90-day window (one quarter) - good: catches it, and 90 days is described in the code as a common monitoring lookback / bad: UNKNOWN
- Decision: 90 days. A flag needs at least 3 cash deposits of $7,000 up to (not including) $10,000 inside the window.
- Why: The code comment above. Why the floor is 70% of the limit and the count is 3: UNKNOWN.
- Trade-off we accepted: UNKNOWN - ask the owner.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `detection/structuring.py` (`StructuringConfig`, comment on `window_days`); `typology_docs/structuring.md` (repeats the 52-day story). See C-001.

## D-004 - Follow the money to linked accounts, within limits
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: Layering hides money in a chain of accounts, so one account's own rows show only the first step.
- Options considered:
1. Query only the flagged account - bad: layering chains are invisible (stated in `ingestion/expansion.py`)
2. Walk outward breadth-first over counterparty links in both directions, with limits - good: finds chains; limits keep it bounded
3. UNKNOWN - ask the owner whether an unlimited walk was considered
- Decision: Option 2: up to 4 hops, 30 related accounts and 500 rows, following wire transfers only. Hitting a limit adds a warning to the evidence, so it is never silent. (The code also sets an internal `complete = False` flag, but nothing reads it: the evidence and the run status are not marked incomplete. Corrected 2026-11-23 after a code check.)
- Why: The chain reason above. Why these exact numbers: UNKNOWN.
- Trade-off we accepted: A long chain or a busy account can be cut off, and the only sign is a warning; the run is not marked incomplete.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `ingestion/expansion.py` (`ExpansionConfig`, `expand_network`), `ingestion/pipeline.py`; `tests/test_expansion.py`.

## D-005 - Agents must never see the answer column
- Date: by 2026-10-11 (exact date UNKNOWN); the label-free view was in the first commit's description
- Status: Accepted
- The problem: The transactions table has a hidden `ground_truth_label` (what pattern each synthetic account was built with). If an agent saw it, every measurement would be meaningless.
- Options considered:
1. Rely on code never selecting the column - bad: one slip leaks it
2. Several layers: the code lists only safe columns and strips the label again after reading; jobs read a Unity Catalog view (`transactions_safe`) that does not contain it; the job's login can read only that view
3. UNKNOWN - ask the owner
- Decision: Option 2. Expected answers for testing come from the account id prefix instead (`evaluation/dataset.py`).
- Why: The label is the answer key. The README says the label and the base table were refused to the job's login "tested live".
- Trade-off we accepted: UNKNOWN
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `ingestion/sources.py` (`select_safe_columns`), `ingestion/normalize.py` ("defence in depth"), `databricks.yml` (default table is `transactions_safe`), `docs/databricks.md`, `README.md`. Note: the code probes column names with `SELECT * ... LIMIT 0`, which returns no rows.
- Known gap (found 2026-11-26): hiding the column is not enough. The transactions themselves, the account id letter, KYC review date, risk rating and past cases line up with the expected answers. See C-022.

## D-006 - A source outage means "incomplete", never "all clear"
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: If a data source is down, the evidence is thin, nothing matches, and the result would look exactly like a clean account.
- Options considered:
1. Treat missing data as "no action" - bad: an outage would hide a real case
2. Record the missing source and end as `incomplete` unless the evidence was complete
3. UNKNOWN
- Decision: Option 2 (`decide_outcome`). A draft made from partial evidence is still `draft_ready` but says which source was missing.
- Why: Stated in the module docstring of `agents/investigation.py`.
- Trade-off we accepted: Runs with a source down need a re-run.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `agents/investigation.py`; `ingestion/pipeline.py` (`_safe_fetch`); `tests/test_investigation.py` (`test_an_outage_with_nothing_drafted_is_incomplete_never_an_all_clear`).

## D-007 - Search the typology documents with local embeddings in ChromaDB
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: Ground the typology judgement in written guidance instead of the model's memory.
- Options considered:
1. Local embeddings (`all-MiniLM-L6-v2`) in an embedded ChromaDB - good: no API key, no per-call cost / bad: a roughly 80 MB model to load on each job
2. Put all documents into the prompt - UNKNOWN (not mentioned in the repo)
3. A hosted vector database - UNKNOWN (not mentioned in the repo)
- Decision: Option 1. The index is rebuilt inside each investigate job.
- Why: The "no API key, no per-call cost" reason is in `retrieval/store.py`. Why not the other options: UNKNOWN.
- Trade-off we accepted: Each job rebuilds the index and loads the embedding model (slow start).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `retrieval/store.py`, `retrieval/chunking.py`, `dbx/jobs.py` (`build_index()` call), `databricks/requirements.txt`.

## D-008 - Search only the knowledge parts of each typology document
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: The folder holds more than red flags: detector notes, source lists, investigator questions and a writing standard.
- Options considered:
1. Index and search everything - bad: the detector notes quote this project's own accounts back at the matcher (circular), source lists carry no knowledge, and questions are guidance, not evidence of a match
2. Tag each piece (`typology`, `standard`, `investigation`, `supporting`) and let the typology agent search only `typology`
- Decision: Option 2. The narrative agent reads investigator questions directly from the files (`retrieval/questions.py`) instead of searching for them.
- Why: The reasons above are written in `retrieval/store.py` and `typology_docs/README.md`.
- Trade-off we accepted: UNKNOWN
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `retrieval/store.py`, `retrieval/questions.py`, `typology_docs/README.md`; `tests/test_retrieval_store.py`, `tests/test_questions.py`.

## D-009 - Retrieval distance is only a noise filter
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: Could a distance cut-off decide "match or no match"?
- Options considered:
1. Use distance to decide - bad: measured on live data, the best passage for real matches sat at 0.42 to 0.46, but for a normal account it sat at 0.49
2. Use distance only to drop clearly irrelevant passages (cut-off 0.75, deliberately loose) and let the model decide
- Decision: Option 2 (`TypologyConfig.max_distance = 0.75`).
- Why: The measurement above (code comment).
- Trade-off we accepted: The model decides, so the code-side checks in D-002 matter more.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `agents/typology.py` (`TypologyConfig`).

## D-010 - A stronger model for judging, writing and fact-checking; a cheaper one for summarizing
- Date: Claude split by 2026-10-11 (exact date UNKNOWN); Gemini split 2026-10-12 (commit `7fd21ec`)
- Status: Accepted
- The problem: Which model should do each of the four model jobs?
- Options considered:
1. One cheap model for everything - bad: Claude Haiku 4.5 flagged 35% of true sentences as a fact-checker (80 of 228), and Gemini 3.5 Flash flagged 113 of 227
2. A stronger model for judging, writing and fact-checking, a cheaper one for the evidence summary - good: Claude Sonnet 5 flagged 3% (7 of 228) after its prompt was fixed; Gemini 3.1 Pro 1.3% (README)
- Decision: Option 2. Claude run: Haiku 4.5 summarizes, Sonnet 5 does the rest. Gemini run: 3.5 Flash summarizes, 3.1 Pro does the rest. Each step has its own setting (`LLM_MODEL`, `TYPOLOGY_MODEL`, `NARRATIVE_MODEL`, `FAITHFULNESS_MODEL`).
- Why: The planted-error test results above (`evaluation_results/phase5_report.md` for Claude; the Gemini planted-error numbers appear only in `README.md`).
- Trade-off we accepted: The strong model costs more and Gemini 3.1 Pro is slower. Measured on 21 accounts: Claude pipeline $0.88; Gemini pipeline $3.36 and about 153 seconds per account.
- Who decided: UNKNOWN
- Revisit when: Gemini 3.1 Pro is a preview model (README): Google can change or retire it.
- Evidence: `evaluation_results/phase5_report.md`, `evaluation_results/gemini_report.md`, `README.md`, `config.py`, `dbx/providers.py`, `databricks.yml`.

## D-011 - The fact check must quote proof, and code verifies the quote
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: A draft can use only correct numbers and still add an invented motive or relationship. Code that checks numbers cannot see meaning.
- Options considered:
1. Plain code checks only - bad: cannot judge meaning
2. A second model call that rules on every sentence, with "supported" valid only if its quote really appears in the evidence (otherwise the verdict becomes "unverified")
3. A third-party evaluation library (RAGAS) - UNKNOWN (not mentioned in the repo)
- Decision: Option 2, plus free exact checks (`consistency.py`: score, tier, prior-case count, typology named). Pass thresholds default to zero flagged sentences.
- Why: The judge "can itself be wrong or lazy, so it is not trusted either" (module docstring).
- Trade-off we accepted: One more model call per draft; false alarms (3% on Claude).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `guardrails/faithfulness.py`, `guardrails/consistency.py`; `tests/test_guardrails.py`. See C-007.

## D-012 - Flagged sentences go to a human and are never edited automatically
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: The judge is not perfect: in `sample_runs/9_fact_check_flagged_ACC-L-00095.txt` its reason says "actually supported" while its verdict says contradicted.
- Options considered:
1. Auto-delete or rewrite flagged sentences - bad: nothing in code can catch a verdict that disagrees with its own reasoning
2. List flagged sentences for the investigator; the draft is still delivered
- Decision: Option 2 (a failed fact check is not fatal; `faithfulness_error` is recorded).
- Why: `evaluation_results/phase5_report.md` "Limits".
- Trade-off we accepted: The human has to read the flagged items.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `agents/investigation.py` (`_faithfulness_node`), `evaluation_results/phase5_report.md`.

## D-013 - A hash-chained, append-only audit trail
- Date: by 2026-10-11 (exact date UNKNOWN); moved to Delta tables 2026-10-11 (commit `0f06951`)
- Status: Accepted
- The problem: Show who did what to an investigation, and make later tampering detectable.
- Options considered:
1. A normal editable log - bad: UNKNOWN (not discussed in the repo)
2. Events written once, each carrying the hash of the one before; the Delta table is created with `delta.appendOnly = true` so Delta itself refuses UPDATE and DELETE
- Decision: Option 2. `verify_chain` finds an edit, deletion or reordering. The code says this is tamper-evidence, not tamper-proofing: someone with full control of the storage could rewrite the whole chain.
- Why: Stated in `service/audit.py` and `service/delta.py`.
- Trade-off we accepted: The limit above.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `service/audit.py`, `service/delta.py`, `databricks/pipelines/reporting.sql` (`audit_chain_links` checks the chain in SQL); `tests/test_service_audit.py`.

## D-014 - Job rules: run once, daily limit, one open run per account
- Date: by 2026-10-11 (exact date UNKNOWN); kept on Databricks 2026-10-11
- Status: Accepted
- The problem: Stop one paid run from starting twice, stop runaway spending, and stop double clicks.
- Options considered:
1. Rely on a cloud budget alert - bad: budgets only alert, they do not stop spending (stated in `service/jobs.py`)
2. Rules in plain code, independent of the database: a job moves QUEUED to RUNNING for exactly one caller; at most 30 investigations per UTC day (default); while an account has an open job a new request returns the open one (the lock lasts 10 minutes, or until the job finishes)
- Decision: Option 2.
- Why: The reasons above are in the `service/jobs.py` docstring.
- Trade-off we accepted: A run longer than 10 minutes loses its duplicate lock; the one-run-at-a-time rule (D-019) is the second guard.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `service/jobs.py` (`JobStore.submit`, `claim`), `dbx/jobs.py` (`--daily-limit` default 30), `databricks.yml` (`daily_limit` 30); `tests/test_service_jobs.py` (simultaneous requests create one job).

## D-015 - A decision is final, tied to the draft, and only a supervisor can approve
- Date: by 2026-10-11 (exact date UNKNOWN)
- Status: Accepted
- The problem: A reviewer must approve exactly the draft they read, and not everyone should be able to approve.
- Options considered:
1. Allow changing a decision, any listed person may approve - bad: UNKNOWN (not discussed in the repo)
2. One decision per draft; the decision stores the draft's SHA-256 hash; roles come from the `reviewers` table; only a supervisor approves; the reviewer is the real Databricks login
- Decision: Option 2. Approval means "approved as a draft for manual filing".
- Why: Stated in `service/jobs.py`, `dbx/review.py`, `README.md`. Why only a supervisor may approve: UNKNOWN.
- Trade-off we accepted: In the web page, the page sends the hash it displayed and the server refuses a mismatch. In the notebook and terminal tool the hash is read from the stored draft at decision time, so they do not detect a draft that changed after it was displayed.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `service/jobs.py` (`decide`), `dbx/review.py` (`decide`), `dbx/webapp.py` (decision route); `tests/test_webapp.py`, `tests/test_service_jobs.py`.

## D-016 - First deployment on Google Cloud
- Date: 2026-10-11 (commit `bbdd4c5`)
- Status: Replaced by D-017
- The problem: Run the system somewhere other than a laptop.
- Options considered:
1. Google Cloud: Cloud Run, Cloud Tasks, Firestore, a locked-down Cloud Storage bucket, Firebase Hosting, Terraform - chosen
2. UNKNOWN - the repository does not record which other clouds were compared. (A plan file kept outside the repository, on the owner's computer, may hold the comparison. Ask the owner whether it can be used as a source.)
- Decision: Google Cloud.
- Why: UNKNOWN - ask the owner.
- Trade-off we accepted: UNKNOWN
- Who decided: UNKNOWN
- Revisit when: Already replaced (D-017).
- Evidence: commit `bbdd4c5` message and its `README.md`, `docs/deploy.md`, `infra/`.

## D-017 - Run on Databricks as jobs and a pipeline
- Date: 2026-10-11 (commits `0f06951` and `448b768`)
- Status: Accepted (replaces D-016)
- The problem: UNKNOWN - the commit messages say what changed, not why.
- Options considered:
1. Keep running on Google Cloud - UNKNOWN why not
2. Databricks: one investigate job per account, a weekly canary job, a Lakeflow reporting pipeline, a review notebook, all as one Asset Bundle
- Decision: Option 2. The Cloud Run API and worker, Terraform, web page, Dockerfile and Google Cloud adapters were removed the same day; the shared rules (jobs, audit, `process_job`, Delta storage) were kept.
- Why: UNKNOWN - ask the owner.
- Trade-off we accepted: Databricks Free Edition limits (per README: serverless compute only, restricted outbound internet, at most 3 apps, an app stops after about 24 hours, a workspace may be deleted if inactive).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: commits `0f06951`, `448b768`; `databricks.yml`; `README.md` "Known limits".

## D-018 - One investigation is one job run; the web page only starts it
- Date: jobs 2026-10-11 (`0f06951`); web page 2026-10-20 (`ff622c0`)
- Status: Accepted
- The problem: Where should the long, expensive pipeline run?
- Options considered:
1. Run it inside the web server - UNKNOWN (not discussed)
2. Run it as a Databricks job, and have the page call the Jobs API "run now" (`JobsApiLauncher`)
- Decision: Option 2. The page and the job screen share one code path, one daily limit and one audit trail.
- Why: Stated in the `dbx/webapp.py` docstring.
- Trade-off we accepted: A run takes several minutes before the first query because the job installs its libraries first (README).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `dbx/webapp.py`, `dbx/jobs_api.py`, `databricks.yml`.

## D-019 - Only one investigate run at a time
- Date: 2026-10-11 (commit `0f06951`)
- Status: Accepted
- The problem: The Delta document store is not built for parallel writers.
- Options considered:
1. Allow parallel runs - bad: the store "relies on" one run at a time; a lost race is detected but not designed for
2. `max_concurrent_runs: 1` with queueing enabled
- Decision: Option 2.
- Why: Stated in `service/delta.py` and `databricks.yml`.
- Trade-off we accepted: Throughput. 5,000 customers has not been timed (Not measured yet).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `databricks.yml`, `service/delta.py`, `docs/databricks.md` "Operations".

## D-020 - Jobs sign in as a service principal, not a personal token
- Date: by 2026-10-11 (first commit message mentions "via a service principal")
- Status: Accepted
- The problem: A personal access token "expires on a calendar and belongs to a person".
- Options considered:
1. Personal access token - bad: the reason above (stated in `ingestion/databricks_auth.py`)
2. OAuth machine-to-machine with a service principal: short-lived tokens, renewed automatically; the principal can read only the label-free view
- Decision: Option 2. A personal token is still used for deploying and for the terminal review tool.
- Why: The docstring above. The secret expires after 90 days and must be rotated (`docs/databricks.md`).
- Trade-off we accepted: A secret to rotate every 90 days.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `ingestion/databricks_auth.py`, `docs/databricks.md`; `tests/test_databricks_auth.py`.

## D-021 - Gemini on Vertex AI as the default model family
- Date: 2026-10-12 (commit `7fd21ec`)
- Status: Accepted
- The problem: Which model family should the deployed jobs call?
- Options considered:
1. Claude on Vertex AI - bad: Google had not granted quota to the project (README; `docs/deploy.md` in the first commit says new projects start at zero and Google may deny until the billing account is a paid one)
2. Claude through the Anthropic API - still supported (`LLM_PROVIDER=anthropic`); why it was not the default: UNKNOWN
3. Models hosted by Databricks - README: Free Edition has no frontier models
4. Gemini on Vertex AI - chosen
- Decision: Gemini 3.5 Flash and 3.1 Pro, location `global`.
- Why: Partly verified (options 1 and 3 above). The deciding reason: UNKNOWN - ask the owner.
- Trade-off we accepted: Gemini 3.1 Pro is a preview model, and it was slower and dearer in the 21-account test (D-010).
- Who decided: UNKNOWN
- Revisit when: Gemini 3.1 Pro is retired or changed.
- Evidence: commit `7fd21ec`; `agents/llm.py`; `README.md`; `docs/databricks.md`.

## D-022 - A keyless login to Google
- Date: 2026-10-12 (commit `7fd21ec`)
- Status: Accepted
- The problem: The jobs need to prove who they are to Google without a stored secret.
- Options considered:
1. A service-account key file - bad: the organisation's policy forbids them
2. A Vertex AI API key - bad: not accepted for a normal project
3. Keyless: the job's Databricks token is swapped through Google's Security Token Service (a workload identity pool) for a short-lived Google token that impersonates a service account holding only the Vertex AI User role
- Decision: Option 3 (`GCP_AUTH=databricks`). `gcloud`, `token` and `adc` modes exist for local use.
- Why: Reasons 1 and 2 are written in `docs/databricks.md`.
- Trade-off we accepted: More setup (one-time Google commands in `docs/databricks.md`).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `agents/gcp_auth.py`, `docs/databricks.md`; `tests/test_gemini_provider.py`.

## D-023 - Show the model citations as a list, store them as a dictionary
- Date: 2026-10-12 (commit `7fd21ec`)
- Status: Accepted
- The problem: Gemini's function-calling schema cannot describe a free-form map, so the model saw an empty object and answered `{}`; the typology step then saw no evidence.
- Options considered:
1. Keep the dictionary - bad: it failed on Gemini
2. Show the model a list of `{claim, ids}` and convert it back; if citations still come back empty, derive them from the ids named in each summary section
- Decision: Option 2 (`Citations` type; `with_derived_citations`).
- Why: Stated in `agents/models.py` and the commit message.
- Trade-off we accepted: A conversion step and a fallback to maintain.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `agents/models.py`, `agents/evidence.py`. See C-012.

## D-024 - Reach Supabase through its IPv4 pooler address
- Date: 2026-10-11 (commit `0f06951`)
- Status: Accepted
- The problem: Supabase's direct host is IPv6-only, and Databricks serverless compute has no IPv6 route to it.
- Options considered:
1. The direct host - bad: unreachable from the jobs
2. The pooler address (IPv4); `put_databricks_secrets.py` converts the address and tries both pooler names with the real password
- Decision: Option 2.
- Why: Stated in `scripts/put_databricks_secrets.py` and `docs/databricks.md`.
- Trade-off we accepted: UNKNOWN
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: the files above.

## D-025 - Three ways to review a draft: notebook, terminal tool, web page
- Date: notebook 2026-10-11 (`0f06951`); terminal tool 2026-10-12 (`54cfefa`); web page 2026-10-20 (`ff622c0`)
- Status: Accepted
- The problem: A person must be able to read and decide on a draft.
- Options considered:
1. Review notebook that runs as the signed-in person
2. Terminal tool (`scripts/dbx_review.py`) - added "for when the Databricks web login is unreliable" (commit message)
3. A web page served as a Databricks App - sign-in comes from Databricks, roles from the `reviewers` table
4. The Firebase web page on Google Cloud - built in the first commit, removed 2026-10-11 with D-017
- Decision: Keep 1, 2 and 3. All use the same decision rules (`dbx/review.py`).
- Why: Reason for option 2 is in its commit message. Why a Databricks App rather than other web hosting: UNKNOWN.
- Trade-off we accepted: A Databricks personal token cannot sign in to an App, so the deployed page can only be tried from a signed-in browser; `run_local_app.py` exists for local testing.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `databricks/notebooks/review.py`, `scripts/dbx_review.py`, `dbx/webapp.py`, `scripts/run_local_app.py`; commits above.

## D-026 - Choose Gemini or Claude per run, and compare two drafts
- Date: 2026-10-20 (commit `5cb9162`)
- Status: Accepted
- The problem: UNKNOWN - the commit message says what was built (a `provider` job parameter, a Model drop-down including "Both, then compare", and a side-by-side view), not why.
- Options considered:
1. One global model setting - UNKNOWN whether considered
2. A per-run `provider` (`gemini` or `claude`); a Claude run overrides the model settings (`dbx/providers.py`) and each record notes which family wrote it
- Decision: Option 2.
- Why: UNKNOWN - ask the owner.
- Trade-off we accepted: A Claude run needs `ANTHROPIC_API_KEY` in the Databricks secret scope. If it is missing, the run fails with a clear message and Gemini runs are unaffected (`docs/databricks.md`).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: commit `5cb9162`; `dbx/providers.py`, `dbx/jobs.py`, `dbx/webapp.py`; `tests/test_dbx.py`, `tests/test_webapp.py`.

## D-027 - A weekly quality check (the canary)
- Date: by 2026-10-11 (the first commit mentions a "scheduled canary"); on Databricks 2026-10-11 (`0f06951`)
- Status: Accepted
- The problem: Notice when quality drops after a model or prompt change.
- Options considered:
1. No scheduled check - UNKNOWN whether considered
2. A job every Monday 06:00 UTC on 7 accounts; it stores one row per account in `eval_runs` and fails if a tier or typology is wrong or fewer than 90% of draft sentences are supported
- Decision: Option 2. The 90% bar is explained in code: the baseline was 99% over 236 sentences, and a 7-account canary is small.
- Why: README: it "doubles as a heartbeat" because Free Edition may delete an inactive workspace.
- Trade-off we accepted: A run costs money (a spending cap applies, default 1.6 dollars in the bundle).
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `evaluation/metrics.py` (`MIN_SUPPORTED_RATE`), `evaluation/sinks.py`, `dbx/jobs.py` (`canary_main`), `databricks.yml`.

## D-028 - A reporting pipeline of summary tables
- Date: 2026-10-11 (commit `0f06951`)
- Status: Accepted
- The problem: Turn raw tables into tables people can chart.
- Options considered: UNKNOWN - the repository does not record alternatives.
- Decision: A Lakeflow declarative pipeline of four materialized views: `investigations_flat`, `investigations_daily`, `canary_trend`, `audit_chain_links`, refreshed daily at 07:00 UTC and after each canary.
- Why: The one-line purpose is in `reporting.sql`. No dashboard exists in the repository yet, so nothing displays these tables.
- Trade-off we accepted: UNKNOWN
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `databricks/pipelines/reporting.sql`, `databricks.yml`.

## D-029 - A public repository with a secret scan
- Date: 2026-10-11 (GitHub's "Initial commit" `2dadb89`; secret-scan allowlist commit `091955b`)
- Status: Accepted
- The problem: UNKNOWN
- Options considered: UNKNOWN - public versus private is not discussed in the repository.
- Decision: The repository is public (MIT licence). CI scans the whole history with gitleaks. One exception is allowed: the Firebase web key in `web/config.js`, which the config calls public by design.
- Why: UNKNOWN - ask the owner why the repository is public.
- Trade-off we accepted: That Firebase web key remains in the history of commit `bbdd4c5` although the file was later removed.
- Who decided: UNKNOWN
- Revisit when: UNKNOWN
- Evidence: `LICENSE`, `.gitleaks.toml`, `.github/workflows/ci.yml`, commit `091955b`.

## D-030 - "Production level" means production engineering practices on synthetic data
- Date: 2026-11-25
- Status: Accepted
- The problem: The owner wants the project built the way an AI engineer would in a real implementation. "Production level" needed a definition.
- Options considered:
1. Production practices on synthetic data (safety fixes, tests, quality checks, tracing, alerts) - good: achievable alone, low cost, honest to show / bad: not proven on real bank data
2. Real-company pilot ready (also separate environments, data hiding, real user accounts, monitoring, security review) - good: closest to a real trial / bad: much more work; parts need a client, approvals and likely paid services
3. Demo ready only - good: fastest / bad: below the production level asked for
- Decision: Option 1.
- Why: The owner picked it from the pros and cons shown; no further reason was stated.
- Trade-off we accepted: The result cannot be called ready for a bank.
- Who decided: owner
- Revisit when: real data or a real client is involved.
- Evidence: owner's answer in the planning session on 2026-11-25.

## D-031 - Reports: a PDF per case, a summary, and time saved
- Date: 2026-11-25
- Status: Accepted (not built yet)
- The problem: The system produces no report file.
- Options considered:
1. A PDF per case - good: fixed layout, suits review records / bad: the reader cannot edit it
2. A Word file per case - good: investigators can revise the wording / bad: an edited copy no longer matches the approved draft
3. A case PDF plus a manager summary - good: serves investigators and managers / bad: more work; time saved is not measured
- Decision: In the owner's words, a "PDF along with summary along with how much time we are saving": a PDF per case, a manager summary, and time saved.
- Why: The owner asked for it; no further reason was stated.
- Trade-off we accepted: More work than a case PDF alone. These PDFs are drafts for people to read, not the official filing to a regulator.
- Who decided: owner
- Revisit when: UNKNOWN
- Evidence: owner's answer in the planning session on 2026-11-25. See D-033 and D-034.

## D-032 - Stay on Databricks Free Edition
- Date: 2026-11-25
- Status: Accepted
- The problem: Where should the production-level work run, and what can be spent?
- Options considered:
1. Free Edition, paying only for model calls - good: already working, lowest cost / bad: usage limits, the app stops after about 24 hours, one user
2. A paid Databricks workspace - good: a better basis for separate environments, more users and longer running / bad: ongoing cost (not priced) and setup work
- Decision: Option 1.
- Why: The owner picked it from the pros and cons shown; no further reason was stated.
- Trade-off we accepted: The Free Edition limits (see D-017).
- Who decided: owner
- Revisit when: a Free Edition limit blocks a planned step.
- Evidence: owner's answer in the planning session on 2026-11-25.

## D-033 - "Time saved" comes from a timed trial
- Date: 2026-11-25
- Status: Accepted (trial not run yet)
- The problem: Time saved = time to do a case by hand minus time to review the system's draft. Neither human time has been measured, and the gap between a job's creation and its decision includes waiting.
- Options considered:
1. A timed trial (about 5 cases by hand and 5 reviews of drafts) - good: real measurements that can be defended / bad: takes hours, small sample, testers may not be trained investigators
2. A stated assumption ("a manual case takes X minutes"), labelled as an estimate - good: quick / bad: only as reliable as X
3. An estimate first, replaced by trial results - good: early demo and a path to real figures / bad: most work; the estimate may be remembered as fact
- Decision: Option 1. Until the trial is done, reports say "Not measured yet".
- Why: The owner picked it from the pros and cons shown; no further reason was stated.
- Trade-off we accepted: No time-saved figure until people run the trial.
- Who decided: owner
- Revisit when: real investigators can take part, or the sample is too small to be believed.
- Evidence: owner's answer in the planning session on 2026-11-25; `FLOW.md` section 7 (time saved not measured).

## D-034 - Create the PDFs with ReportLab
- Date: 2026-11-25
- Status: Accepted (not added to the code yet)
- The problem: Which tool should create the PDF reports?
- Options considered:
1. ReportLab - good: long-established, good tables and page layout / bad: more layout code; not yet tested in the Databricks App
2. fpdf2 - good: small and easy to read / bad: fewer layout features
3. A web page converted with WeasyPrint - good: easiest to style / bad: needs extra system software, hard on Windows and may not work in a Databricks App
- Decision: Option 1.
- Why: The owner picked it from the pros and cons shown; no further reason was stated.
- Trade-off we accepted: More layout code.
- Who decided: owner
- Revisit when: ReportLab does not run in the Databricks App.
- Evidence: owner's answer in the planning session on 2026-11-25.

## D-035 - Do the work in the same project, on a new branch
- Date: 2026-11-25
- Status: Accepted
- The problem: Build production-level work in this project or start again?
- Options considered:
1. Same project, new branch - good: the working version stays safe; tests, history and documents are kept / bad: branches and merging have to be learned
2. Same project, directly on `main` - good: simplest / bad: unfinished or broken work lands in the demo version
3. A new project from scratch - good: good for learning every piece / bad: much longer; old problems may need solving again
- Decision: Option 1, branch `production-hardening`, merged into `main` later.
- Why: The owner picked it from the pros and cons shown; no further reason was stated.
- Trade-off we accepted: A branch separates code only. The bundle has one deploy target, so deploying from the branch replaces the live app. CI runs on pushes to `main` and on pull requests, so GitHub checks the branch only once a pull request is open.
- Who decided: owner
- Revisit when: the branch is ready to merge.
- Evidence: owner's answer in the planning session on 2026-11-25; `databricks.yml` (one target, `prod`); `.github/workflows/ci.yml`.

## D-036 - Keep the existing version and the new version separate
- Date: 2026-11-26
- Status: Accepted (replaces the "merged into `main` later" part of D-035)
- The problem: After the new work is tested, should it be merged into `main`?
- Options considered:
1. Merge into `main`, then deploy from `main` - good: `main` records what was released and GitHub checks it first / bad: the existing version is replaced
2. Deploy from the branch, merge after a live check - good: try it live before `main` changes / bad: the live app gets unfinished checks and fixes; `main` is out of date until the merge
3. Deploy from the branch and never merge - good: fewest steps / bad: a later deploy from `main` could replace the new version; the branches drift apart
- Decision: In the owner's words, "keep it separate the existing and building the new". `main` stays as the existing version; the new version is built on `production-hardening`. No merge is planned.
- Why: The owner wants the two kept separate; no further reason was stated.
- Trade-off we accepted: The two versions will drift apart, and a fix needed in both has to be made twice. Separate branches alone do not separate the live app or the data: how to do that is not decided yet.
- Who decided: owner
- Revisit when: the owner wants the new version to replace the existing one.
- Evidence: owner's message on 2026-11-26.
- Added by the owner on 2026-11-26: all work is built on the branch; nothing is added to `main` until the owner gives permission.

## Phase 1 (design) - authorized by the owner on 2026-11-26
The owner approved executing Phase 1 ("I approve Phase 1"). That approval starts the design work; it does not accept the design choices below. D-037 and D-038 are numbers already reserved for open questions (see DECISION_LOG.md).

## D-039 - Neutral identifiers
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Today's account ids reveal the test answer and allow only 100,000 ids per letter.
- Options considered:
1. Opaque ids: a type prefix (CUS, ACC, TXN) plus 16 random-looking characters, created from the seed BEFORE any pattern is assigned - good: says nothing about behaviour; repeatable; practically no collisions / bad: long and hard to read; larger tables
2. Sequential numbers - good: small and readable / bad: creation order can reveal which rows were planted
3. Keep the ACC-letter format - good: no code changes / bad: keeps giving away the answer; too few ids
- Decision: option 1.
- Why: Ids must carry no information about the answer. The type prefix only says what kind of thing it is.
- Trade-off we accept: Harder to type and remember; `ids.py` and the text checks that expect ACC and TXN patterns must change on the new path.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: A uniqueness test ever fails.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-040 - How customers, accounts and outside parties are modelled
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: One customer needs many accounts, accounts can have several holders, and money moves to parties outside the bank.
- Options considered:
1. Separate customer, business and counterparty tables, with an account_holder link table - good: clear keys; many accounts per customer and joint accounts work / bad: a company can appear as business, customer and counterparty, linked by business_id
2. One 'party' table for every person and company, with subtypes - good: one place for any party / bad: more joins and harder to learn; mixes our customers with strangers
3. One customer per account, as today - good: simplest / bad: cannot meet the requirement
- Decision: option 1.
- Why: It meets the requirement with keys a beginner can follow, and keeps our customers apart from outside parties.
- Trade-off we accept: Matching the same real outside party across records is not solved by the model.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Resolving identities across parties becomes a requirement.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-041 - The shape of a transaction
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: How is one movement of money stored?
- Options considered:
1. One row per movement with a payer side and a receiver side, plus a Gold account_activity table with one row per own-account side - good: no double counting; network links are direct; features stay simple / bad: the data is stored twice, in two shapes
2. Two ledger rows per transfer (debit and credit) as the main table - good: easy per-account totals / bad: internal transfers are counted twice by mistake; the two rows can disagree
3. Keep today's account plus optional counterparty shape - good: no change / bad: cannot express who paid whom between two of our accounts
- Decision: option 1.
- Why: The source of truth has exactly one row per payment; the per-account view is derived and can be rebuilt.
- Trade-off we accept: Gold can hold up to twice the rows.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Storage or refresh time of account_activity becomes a problem.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-042 - Money and time types
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Today amounts are floating-point numbers and times are text.
- Options considered:
1. DECIMAL for money (DECIMAL(38,18) for crypto amounts), TIMESTAMP in UTC plus a date column, original amount plus US-dollar amount with the rate date - good: exact sums; correct time windows; conversions can be explained / bad: conversion needs an FX rate for every day and currency
2. Floating-point numbers and text times - good: no conversion work / bad: rounding errors in money; unsafe time comparisons
3. Whole cents as integers - good: exact / bad: currencies differ in decimal places; harder to read
- Decision: option 1.
- Why: Money and time errors would silently break thresholds such as the structuring limit.
- Trade-off we accept: A payment with no matching FX rate goes to quarantine.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: A source needs more decimal places.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-043 - How keys and relationships are enforced
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Databricks does not enforce primary keys, foreign keys or unique rules; it does enforce NOT NULL and CHECK, and a failing CHECK fails the whole write.
- Options considered:
1. Declare the keys, enforce NOT NULL and CHECK as a safety net, and test keys and links in the Silver pipeline BEFORE writing; failing rows go to quarantine; a row whose parent has not arrived yet is retried before quarantine - good: bad rows are visible and counted; one bad row does not stop a batch / bad: quality rules must be written and tested
2. Rely on the declared keys - good: no extra work / bad: duplicates and broken links would pass unnoticed
3. Drop bad rows - good: clean tables / bad: money movements would disappear silently
- Decision: option 1.
- Why: In AML a silently missing or duplicated payment changes the result.
- Trade-off we accept: More pipeline code and one more run step.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: The platform starts enforcing keys.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-044 - Keeping history
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: An investigator needs what was known at the time, and detectors must not use later information.
- Options considered:
1. Versioned rows with valid_from and valid_to for KYC, ownership and account holders; features and scores are stored 'as of' a date - good: point-in-time answers; prevents using the future / bad: joins must filter by date
2. Keep only the latest values - good: simple / bad: rewrites the past and can leak later information into testing
3. Rely on Delta time travel - good: no design work / bad: old versions are removed by clean-up; hard to query by business date
- Decision: option 1.
- Why: Point-in-time correctness is needed both for honest evaluation and for explaining an alert.
- Trade-off we accept: More careful queries.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: A dataset proves to never change.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-045 - Protecting the answer key and testing for leakage
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Phase 0 showed that hiding one column is not enough.
- Options considered:
1. A separate eval schema that detection and agent identities cannot use, no link from other tables into it, design rules for the generator, and automatic leakage tests that must pass before data is used - good: isolation can be tested; shortcuts are caught / bad: more generator work; the thresholds need tuning
2. A hidden column removed by a view, as today - good: little work / bad: did not stop the clues found in Phase 0
3. Keep answers outside Databricks - good: strong separation / bad: evaluation becomes harder to repeat and audit
- Decision: option 1.
- Why: Results are only worth showing if the data cannot give the answer away.
- Trade-off we accept: The owner is a workspace admin and can still see everything: isolation protects the software identities, not the human admin.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: A leakage test is too strict to be realistic, or a new shortcut is found.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-046 - Catalog and schema layout
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Where do the new tables live without touching the existing version?
- Options considered:
1. One new catalog, aml_platform_dev, with schemas landing, bronze, silver, silver_restricted, gold, eval, monitoring, audit - good: fully separate from workspace.aml_copilot; a later environment is another catalog with the same schemas; permissions by schema / bad: needs the right to create a catalog (not tested)
2. New schemas inside the existing workspace catalog, prefixed aml_ - good: no catalog needed / bad: shares a catalog with the old version; every workspace user already has USE CATALOG on it
3. One catalog per layer - good: very strong separation / bad: many catalogs; clumsy with environments
- Decision: option 1.
- Why: Cleanest separation. Other managed catalogs already exist in the workspace, which suggests creating one is possible, but this has not been tested. If it is not allowed, use option 2.
- Trade-off we accept: One more thing to set up in Phase 3.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Catalog creation is refused.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-047 - Protecting personal data
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Pipelines and models should see as little personal data as possible.
- Options considered:
1. Direct personal data only in a separate silver_restricted schema; matching uses keyed tokens; models get a placeholder instead of a name, and code inserts the name afterwards - good: simple, testable permissions; no structured name field is sent to a model / bad: an extra join for people allowed to see names; free text can still contain names, so it is not sent to a model until a tested redaction step exists, and company names of business customers must be left out of model views
2. Column masks on the main tables - good: no table split / bad: more conditions on compute and views; harder to test on Free Edition (not verified)
3. No special protection because the data is synthetic - good: least work / bad: teaches the wrong habit and cannot move to real data
- Decision: option 1.
- Why: Permissions are granted per schema and are inherited by its tables, so restricted tables need their own schema.
- Trade-off we accept: Tokens need a secret key kept in a secret scope. A plain hash is not enough, because phone numbers can be guessed.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Column masks are verified and preferred, or real data is introduced.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-048 - What Bronze looks like
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Bronze must keep the original records, including broken ones.
- Options considered:
1. One table per feed with every source column as text, plus batch, source, time, fingerprint and rescued-data columns - good: nothing is lost or converted at load time; bad values can be studied / bad: more storage; types are applied later
2. Typed Bronze tables - good: smaller; fewer steps / bad: bad values may be dropped or emptied on load
3. Keep only the raw files - good: least storage / bad: hard to query and trace
- Decision: option 1.
- Why: Lineage and malformed-record tracking are requirements.
- Trade-off we accept: Raw personal data sits in Bronze and landing, so only load and transform identities may read them.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Storage use exceeds the plan.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-049 - Table layout and processing at scale
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: How should about 20 million payments be stored and refreshed?
- Options considered:
1. No partitions; liquid clustering on the columns queries filter by; process only new and affected data; hold network links in a daily edge table - good: follows the vendor advice for tables under 1 TB; the layout can change later / bad: clustering support and automatic optimization on Free Edition are not yet verified
2. Partition by date - good: familiar / bad: the vendor advises against partitioning below 1 TB; many small files
3. No layout work and full rebuilds - good: simplest / bad: cost and time grow with every run
- Decision: option 1.
- Why: The estimated data (tens of gigabytes) is far below 1 TB.
- Trade-off we accept: Incremental logic is harder to get right than rebuilding; a full rebuild from Bronze must stay possible.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Measured query or refresh times are poor at 1% or 10%.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-050 - Who owns alerts and cases
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: Databricks detects; people work cases in Supabase; some historical cases are analytical data.
- Options considered:
1. Databricks holds alerts as unchanging detection facts and the synthetic case history; Supabase owns live status, assignments, comments and decisions; closed cases are copied back to Databricks one way - good: one owner per fact; detection results cannot be edited by case work / bad: a copy step to build and monitor
2. Everything about alerts and cases in Supabase - good: one operational store / bad: 500 MB free limit; analytics would need constant copying
3. Everything in Databricks - good: one platform / bad: Databricks tables suit case-by-case editing poorly; contradicts the requested split
- Decision: option 1.
- Why: It matches the requested responsibilities and avoids two places that can change the same fact.
- Trade-off we accept: Dashboards see case status with a delay equal to the copy interval. The existing Supabase table and Delta audit stay untouched.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: The delay is too long, or two-way editing is requested.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-051 - Moving away from Salesforce
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: What is migrated from Salesforce?
- Options considered:
1. Map the structure; generate new KYC data in Databricks; do not copy the 2,103 records; leave Salesforce as is for the existing version - good: no leaked clues; nothing destructive / bad: old test accounts cannot be compared one to one
2. Copy the 2,103 records into the new model - good: reuses data / bad: brings in the answer clues and old ids; only about 1 in 10 accounts has a profile
3. Keep calling Salesforce from the new platform - good: no migration / bad: 5 MB storage cannot hold the target; contradicts the master prompt
- Decision: option 1.
- Why: The records are synthetic and flawed, so their structure is what has value.
- Trade-off we accept: Two customer data sets exist while both versions run.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: The owner needs the old records inside the platform.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-052 - Data period, mix and scale steps
- Date: 2026-11-26
- Status: Accepted (2026-11-26)
- The problem: The targets give an average of only 10 payments per account, and today 31% of accounts belong to a planted pattern or chain.
- Options considered:
1. A 180-day period; very uneven activity (many quiet accounts, some busy); planted patterns a small configurable share, with at least 5 innocent look-alikes for each; grow in steps 0.1%, 1%, 10%, 100% - good: room for 90-day windows and a later test period; more realistic mix / bad: few planted cases at small sizes, so the share must be higher there
2. 90 days - good: denser activity / bad: no history before a 90-day window; no separate test period
3. 365 days - good: room for long patterns / bad: very thin activity: about 10 payments per account in a year
- Decision: option 1.
- Why: 180 days gives 90 days of history plus 90 days to monitor and test. 20 million payments is about 111,000 a day.
- Trade-off we accept: Still sparse on average. All numbers are settings and can change.
- Who decided: owner. Accepted by the owner on 2026-11-26. The Phase 2 instruction said "I approve Phase 2" and "Use the approved Phase 1 architecture"; Claude said it would read this as approving D-039 to D-052, and the owner then approved the build plan without objecting.
- Revisit when: Detectors need longer history, or the mix looks unrealistic.
- Evidence: `docs/design/PHASE1_DATA_ARCHITECTURE.md`; design only, nothing built.

## D-053 - Past alerts come from a pretend older monitoring system
- Date: 2026-11-26
- Status: Accepted
- The problem: Phase 2 asked for generated alerts, but gold.alert is this platform's own detection output and no feed carried alerts.
- Options considered:
1. Two new tables and feeds for alerts raised in the past by a pretend older system, mostly false positives
2. Fill gold.alert from the generator - bad: pretends detection ran and copies the answers into detection output
3. No alerts until Phase 7 - bad: misses the requirement
- Decision: option 1: silver.alert_history and silver.alert_history_transaction. The model is now 53 tables and 25 feeds.
- Why: It meets the requirement and keeps gold.alert honest.
- Trade-off we accept: Two more tables to load and check.
- Who decided: owner ("Yes, add the three items and build it on my computer only. Stop before using Databricks.")
- Revisit when: Phase 7 defines how new alerts relate to old ones.
- Evidence: `docs/design/model_spec.py`, `aml_platform/generator/history.py`

## D-054 - Generator runs are recorded as layer GENERATION
- Date: 2026-11-26
- Status: Accepted
- The problem: monitoring.pipeline_run had no value for the generator.
- Options considered:
1. Add GENERATION to the allowed layer values
2. A separate run table - bad: the same facts twice
- Decision: option 1.
- Why: One place for every run.
- Trade-off we accept: The layer list now covers something that is not a pipeline layer.
- Who decided: owner ("Yes, add the three items and build it on my computer only. Stop before using Databricks.")
- Revisit when: A scheduler needs more detail.
- Evidence: `docs/design/model_spec.py`, `aml_platform/generator/writer.py`

## D-055 - Fixed lists for alert and case reasons and for scenario roles
- Date: 2026-11-26
- Status: Accepted
- The problem: Phase 1 left both lists open and the generator needs them.
- Options considered:
1. Fixed lists with CHECK rules, where reasons are neutral words such as CASH_ACTIVITY and never typology names
2. Free text - bad: cannot be checked
3. Use typology names as reasons - bad: history would name the answer
- Decision: option 1: 8 reasons and 10 roles.
- Why: Checkable, and history cannot give the answer away.
- Trade-off we accept: A new reason or role needs a model change.
- Who decided: owner ("Yes, add the three items and build it on my computer only. Stop before using Databricks.")
- Revisit when: Phase 11 designs live case management.
- Evidence: `ALERT_REASONS` and `ENTITY_ROLES` in `docs/design/model_spec.py`

## D-056 - The new platform lives in aml_platform/
- Date: 2026-11-26
- Status: Accepted
- The problem: Where the new code goes without disturbing the existing version (D-036).
- Options considered:
1. A new top-level folder aml_platform/
2. Inside aml_copilot/ - bad: that package is copied into the existing web app when it is deployed
- Decision: option 1.
- Why: Keeps new and existing separate.
- Trade-off we accept: Two packages in one repository; the CLAUDE.md rule about where to edit now names both.
- Who decided: owner ("Yes, add the three items and build it on my computer only. Stop before using Databricks.")
- Revisit when: The platform replaces the existing version.
- Evidence: `aml_platform/`, `CLAUDE.md`

## D-057 - Build and run the pilot on the laptop first; no Databricks yet
- Date: 2026-11-26
- Status: Accepted
- The problem: Where to build and first run the generator.
- Options considered:
1. Laptop first, then Databricks as a separate approved step
2. Straight in Databricks - bad: uses a daily quota shared with other work while the code is still wrong
- Decision: option 1. Pilot P0: 1,000 customers, 2,000 accounts, 10,000 payments (half the S0 step of D-052, as the owner asked), with 2 laundering scenarios and 10 look-alikes per typology.
- Why: Safest, and mistakes are found without using the shared quota.
- Trade-off we accept: The Phase 2 requirements to use PySpark and Spark SQL, run in Databricks and measure there are NOT met yet.
- Who decided: owner ("Yes, add the three items and build it on my computer only. Stop before using Databricks.")
- Revisit when: The owner approves the Databricks step.
- Evidence: `docs/platform/PHASE2_REPORT.md`

## D-058 - Plain Python, one customer batch at a time
- Date: 2026-11-26
- Status: Accepted
- The problem: How to generate data that is repeatable, bounded in memory and testable.
- Options considered:
1. Plain Python that builds one batch of 250 customers at a time, each batch depending only on settings, code and its number
2. Spark column expressions - good: fast at size / bad: multi-step stories are hard to write; the laptop has no Spark
3. Python inside Spark mapInPandas - possible later because each batch is independent
- Decision: option 1.
- Why: Testable here, memory stays flat, any batch can be rebuilt alone.
- Trade-off we accept: No Spark code exists yet. Planted patterns stay inside one batch, although normal transfers cross batches. Whether option 3 works on Free Edition is untested.
- Who decided: Claude, inside the plan the owner approved. The owner can change it.
- Revisit when: The Databricks step starts, or speed at larger sizes is measured.
- Evidence: `aml_platform/generator/batches.py`

## D-059 - Parquet text files with a receipt per batch
- Date: 2026-11-26
- Status: Accepted
- The problem: Output format and safe restart.
- Options considered:
1. Parquet with every column as text, one folder per feed and batch, and a receipt written last holding row counts and fingerprints
2. JSON lines - good: no extra library / bad: the owner asked for Delta or Parquet
3. One large file per feed - bad: cannot restart part way
- Decision: option 1. A folder made with other settings or other code is refused. pyarrow is the one new library.
- Why: Text keeps values exactly as received (D-048). A batch without a matching receipt is rebuilt.
- Trade-off we accept: Many small files at pilot size. Any code change means a new output folder.
- Who decided: Claude, inside the plan the owner approved. The owner can change it.
- Revisit when: Bronze ingestion is built (Phase 3).
- Evidence: `aml_platform/generator/writer.py`, `aml_platform/requirements.txt`

## D-060 - Checks take their rules from the approved model
- Date: 2026-11-26
- Status: Accepted
- The problem: How to validate the data without writing the rules twice.
- Options considered:
1. Load the files into SQLite and run the model's types, keys, links and CHECK rules as queries, plus pipeline rules written as queries
2. Hand-written Python checks - bad: a second copy of the rules that can drift
3. A data-quality library - bad: a new dependency
- Decision: option 1.
- Why: One source of truth, and the queries can later move to Spark SQL with small changes.
- Trade-off we accept: SQLite is not Databricks SQL, and the in-memory load will not work at full size.
- Who decided: Claude, inside the plan the owner approved. The owner can change it.
- Revisit when: The checks move to Databricks.
- Evidence: `aml_platform/quality/`

## D-061 - How planted patterns are kept from giving themselves away
- Date: 2026-11-26
- Status: Accepted
- The problem: Phase 0 found the old data's answers visible through other data.
- Options considered:
1. Draw laundering and look-alike customers from the same eligible group with the same group size; decide customer facts first; give planted payments the same daily rhythm, cash places and currencies as normal ones
2. Rely on hiding the answer column only - bad: shown not to work in Phase 0
- Decision: option 1. Birth date and personal income are measured among people only, because companies have neither. The skew towards companies is reported, not hidden.
- Why: Facts cannot separate laundering from look-alikes.
- Trade-off we accept: Known remaining clues: number of payments, share of companies, nothing planted in the first 90 days.
- Who decided: Claude, inside the plan the owner approved. The owner can change it.
- Revisit when: Before the S1 size, where the shortcut limits start to block.
- Evidence: `aml_platform/quality/leakage.py`, `docs/platform/PHASE2_VALIDATION_REPORT.md`

## D-062 - The checker verifies files against receipts before checking
- Date: 2026-11-26
- Status: Accepted
- The problem: It accepted edited and added files and still reported the original fingerprint.
- Options considered:
1. Compare every file with its receipt and refuse missing, changed or unlisted files
2. Recompute only the fingerprint - bad: an added file would still be loaded
3. Warn and continue - bad: a report about unknown data
- Decision: option 1.
- Why: A report must describe the data it names.
- Trade-off we accept: Catches mistakes, not someone who edits both the files and the receipts.
- Who decided: Claude, in the review the owner asked for ("fix the mistakes and check it again"). The owner can change it.
- Revisit when: Data lives in Databricks tables.
- Evidence: `verify_dataset` in `aml_platform/generator/writer.py`; `tests/test_platform_generator.py`

## D-063 - Promises about the synthetic data are kept apart from Silver rules
- Date: 2026-11-26
- Status: Accepted
- The problem: The review added rules: customers and owners are adults, no payment on a dormant account, no wages from a company without employees.
- Options considered:
1. A separate synthetic-data group of checks
2. Put them with the future Silver pipeline rules - bad: real data can break them, some cases are warning signs, and quarantining those rows would throw evidence away
3. No rules - bad: the mistakes could return unnoticed
- Decision: option 1.
- Why: A cleaning step must not delete what an investigator needs to see.
- Trade-off we accept: Two groups of rules to understand. All accounts are ACTIVE, so no dormant behaviour is simulated.
- Who decided: Claude, in the review the owner asked for ("fix the mistakes and check it again"). The owner can change it.
- Revisit when: Dormant-account reactivation is wanted as a pattern.
- Evidence: `GENERATOR_QUERIES` in `aml_platform/quality/checks.py`

## D-064 - Stories are also judged on whole accounts, and not tuned to pass
- Date: 2026-11-26
- Status: Accepted
- The problem: '144 of 144' was true only for the payments the answer key lists.
- Options considered:
1. Report both views in every validation report
2. Change stories or indicators until all pass on whole accounts - bad: tunes the data to the author's own checks
3. Report only the listed view - bad: overstates the evidence
- Decision: option 1.
- Why: It states honestly how much the evidence shows.
- Trade-off we accept: Across 40 seeds, on whole accounts 92% of laundering stories still show (83% with 7 extra days), and a few look-alikes match.
- Who decided: Claude, in the review the owner asked for ("fix the mistakes and check it again"). The owner can change it.
- Revisit when: Phase 6 builds real detectors, which must tolerate normal activity.
- Evidence: `WholeAccountFacts` in `aml_platform/quality/evidence.py`; Phase 2 report section 6

## D-065 - The Phase 2 review is accepted with work still open
- Date: 2026-11-26
- Status: Accepted
- The problem: Phase 2 is only partly done, and the review had to be accepted or sent back.
- Options considered:
1. Accept the review and keep the unfinished work listed as open
2. Wait to accept until the Databricks part is finished
- Decision: option 1.
- Why: UNKNOWN (the owner did not say).
- Trade-off we accept: Phase 2 stays incomplete: no PySpark, nothing run or measured in Databricks, no deliberately broken records, and some stories are not recognised when whole accounts are judged.
- Who decided: owner ("I accept the review.")
- Revisit when: The Databricks step is run.
- Evidence: `docs/platform/PHASE2_REPORT.md` sections 8 and 11.

## D-066 - Answers and receipts live in a volume that detection cannot reach
- Date: 2026-11-26
- Status: Accepted (ran in the pilot on 2026-11-26; reviewed 2026-11-27)
- The problem: In Databricks the generator's files need two places.
- Options considered:
1. Input files in volume landing.files; answer files, receipts, run settings, run records and the report in volume eval.generator_files
2. Receipts next to the input files - bad: they give answer row counts
3. Receipts under monitoring - bad: detection may write there
- Decision: option 1.
- Why: Only the generator and evaluation identities can reach eval.
- Trade-off we accept: One more volume. The restriction cannot be tested until separate identities exist.
- Who decided: the owner approved the plan ("Approve A. Prepare it on my computer only."); details by Claude, open to change.
- Revisit when: Phase 3 creates identities.
- Evidence: `Layout` in `aml_platform/generator/storage.py`, `layout_for` in `aml_platform/cloud/job.py`

## D-067 - One text for the table rules, run by SQLite and by Spark SQL
- Date: 2026-11-26
- Status: Accepted (ran in the pilot on 2026-11-26; reviewed 2026-11-27)
- The problem: The Phase 2 instruction asks for Spark SQL, and two copies of the rules could drift apart.
- Options considered:
1. Build each rule query once, with names in backticks, and run it in both; compare the results
2. Rewrite the whole checker in Spark SQL now - bad: much more untested code
3. Only the SQLite checker in Databricks - bad: not Spark SQL
- Decision: option 1 for types, required values, unique ids, links, CHECK rules and row counts. Pipeline, story and leak checks stay in the SQLite checker.
- Why: The rule logic is already proven on this computer.
- Trade-off we accept: The typed views that feed the queries are Spark-only and untested. The full checker cannot run at full size.
- Who decided: the owner approved the plan ("Approve A. Prepare it on my computer only."); details by Claude, open to change.
- Revisit when: Before any size above the pilot.
- Evidence: `aml_platform/quality/sql_rules.py`, `aml_platform/cloud/spark_checks.py`

## D-068 - Python builds a batch, Spark saves it
- Date: 2026-11-26
- Status: Accepted (ran in the pilot on 2026-11-26; reviewed 2026-11-27)
- The problem: The Phase 2 instruction asks for the PySpark DataFrame API; the pattern logic is plain Python.
- Options considered:
1. Build each batch in Python and save it with Spark DataFrames
2. Rewrite generation as Spark column expressions - bad: large and hard to test without Spark
3. mapInPandas across batches - possible later; untested
- Decision: option 1.
- Why: Same logic as the tested laptop version, so the data can be compared exactly.
- Trade-off we accept: Batches are built one after another on one machine.
- Who decided: the owner approved the plan ("Approve A. Prepare it on my computer only."); details by Claude, open to change.
- Revisit when: Speed is measured and larger sizes are planned.
- Evidence: `aml_platform/cloud/spark_sink.py`

## D-069 - The start script is safe unless told otherwise
- Date: 2026-11-26
- Status: Accepted (ran in the pilot on 2026-11-26; reviewed 2026-11-27)
- The problem: A run uses a quota shared with other work.
- Options considered:
1. A one-time run, automatic retries off, a required confirmation flag, order and failure limits kept in a local record
2. Add jobs to databricks.yml and deploy - bad: redeploys the existing jobs
3. A saved scheduled job - bad: could run by itself
- Decision: option 1. It refuses after 3 failed runs, or after one quota error, and never resubmits.
- Why: Nothing runs twice or by surprise.
- Trade-off we accept: The record is a local file: deleting it resets the limits.
- Who decided: the owner approved the plan ("Approve A. Prepare it on my computer only."); details by Claude, open to change.
- Revisit when: A deployment pipeline replaces manual starts (Phase 13).
- Evidence: `aml_platform/cloud/launch.py`, `tests/test_platform_cloud.py`

## D-070 - Facts about the answer key are never saved under monitoring
- Date: 2026-11-27
- Status: Accepted (made during the Databricks review; the owner accepted the review on 2026-11-27, without discussing this one by one; open to change; not yet run in Databricks)
- The problem: Detection and agent identities can read `monitoring` (their write permission includes reading). Check results there named the answer tables and gave their row counts, and the generator's run records gave totals from which the number of answer rows followed exactly.
- Options considered:
1. Save results about the answers as files in the private eval area, and count only input-file rows in the run records - good: no change to the approved data model / bad: those results are not in a table
2. A new table `eval.data_quality_result` - good: queryable / bad: changes the approved model, which needs the owner's approval
3. Leave it and tighten permissions on `monitoring` - bad: detection must be able to write run records there, and writing includes reading
- Decision: option 1.
- Why: It enforces the existing hard rule (D-045) without changing the model.
- Trade-off we accept: `rows_out` of a generator run now means input-file rows only.
- Who decided: Claude, during the review the owner asked for.
- Revisit when: Answer-related results need to be queried as a table (then option 2).
- Evidence: `save_results` in `aml_platform/quality/report.py`, `generate` in `aml_platform/generator/writer.py`, two tests in `tests/test_platform_quality.py`

## D-071 - The start script judges the results, and any doubtful run blocks the next one
- Date: 2026-11-27
- Status: Accepted (made during the Databricks review; the owner accepted the review on 2026-11-27, without discussing this one by one; open to change; not yet run in Databricks)
- The problem: The job ends normally even when its checks fail, so "the run succeeded" was not proof. A run that might still be running did not block another.
- Options considered:
1. The launcher reads the job's summary; a failed or missing result is not a success; `unknown`, `unverified`, `checks_failed`, `submitted` and `quota` stop all further runs - good: missing never means all clear; no two runs at once from this record / bad: a harmless network problem now needs the owner
2. Make the job raise on failed checks - bad: does not cover a lost log or a run that cannot be followed, and still allows two more tries
- Decision: option 1. Extends D-069.
- Why: The same principle as D-006.
- Trade-off we accept: Unblocking means looking in Databricks and then editing the local record.
- Who decided: Claude, during the review the owner asked for.
- Revisit when: A pipeline replaces manual starts (Phase 13).
- Evidence: `problems`, `check_allowed`, `start` in `aml_platform/cloud/launch.py`

## D-072 - The Spark writer reads every file back
- Date: 2026-11-27
- Status: Accepted (made during the Databricks review; the owner accepted the review on 2026-11-27, without discussing this one by one; open to change; not yet run in Databricks)
- The problem: The dataset fingerprint is made from rows before Spark saves them, and only row counts were compared afterwards.
- Options considered:
1. The Spark writer reads each file back and compares every value - good: every run proves it / bad: extra reads; effect on time unmeasured
2. Compare in the generator for every writer - bad: changes code whose local output is already compared by the checker
3. Compare by hand after a run - bad: only when someone remembers (done once on 2026-11-27: identical)
- Decision: option 1.
- Why: A proof that runs by itself.
- Trade-off we accept: Slightly slower writes in a path that is already too slow (C-039).
- Who decided: Claude, during the review the owner asked for.
- Revisit when: The writing design changes for speed.
- Evidence: `SparkSink.write` in `aml_platform/cloud/spark_sink.py`

## D-073 - The first pilot's Databricks data is kept and left unused
- Date: 2026-11-27
- Status: Accepted
- The problem: The `monitoring` tables of the first run hold facts about the answer key (C-042).
- Options considered:
1. Keep catalog `aml_platform_dev` unchanged, use it for nothing more, and start the next run in a new, separate place - good: nothing deleted; the record of the run stays / bad: the old data takes some storage; a new place must be chosen
2. Delete the affected rows or the catalog now - bad: destructive, and nothing can read them yet
- Decision: option 1.
- Why: No detection software or identity exists, so nothing has read the rows.
- Trade-off we accept: The leak stays in that catalog. It must never be given to detection or agent identities.
- Who decided: owner, on Claude's recommendation: "I accept the review. Keep the old data unused, check the computing use, and commit without pushing."
- Revisit when: Before Phase 3 creates identities, or when the owner wants the old data removed.
- Evidence: `docs/platform/PHASE2_DATABRICKS_REPORT.md` section 7. The code still names `aml_platform_dev`; choosing the new place belongs to the next run's plan. Until then the start script refuses (both steps are recorded as done) and the generator refuses to continue data made with older code

## D-074 - A dataset grows in parts, and a part never depends on how many there are
- Date: 2026-11-27
- Status: Accepted (built on a laptop; not run in Databricks)
- The problem: Data could not be added: changing the total size changed 20 of 23 tables in existing batches.
- Options considered:
1. A recipe describes ONE part; a part's rows come from the seed, the recipe and its batch number only. Each part has its own block of account positions, stories, past cases and alerts. Money may go to the same or an earlier part - good: existing files never change; the pilot's data stays identical / bad: earlier customers receive more transfers as parts are added and never send to later ones
2. Money only inside a part - good: every part looks alike / bad: the bank becomes separate islands, which hurts later network detection
3. Generate each larger size from scratch - good: no design change / bad: all work is repeated and nothing can be added
- Decision: option 1. More customers over the same 180 days (not more months), and the same share of stories in every part for now.
- Why: It is what the owner asked for, and the pilot stays valid.
- Trade-off we accept: The realism limit above; the recipe is fixed once a dataset starts, and the generator must not change while it grows (the code fingerprint enforces this).
- Who decided: owner, on Claude's recommendations: "Approve step A with your recommendations." Details by Claude, open to change.
- Revisit when: Before the real large dataset (final recipe: part size, 10 payments per account, share of laundering stories), or when the transfer imbalance matters to a detector.
- Evidence: `docs/platform/SPEED_AND_PARTS_PLAN.md` section 7, `tests/test_platform_parts.py`

## D-075 - A saved part is not yet accepted, and finished parts are never rewritten
- Date: 2026-11-27
- Status: Accepted (built on a laptop; not run in Databricks)
- The problem: Restart rebuilds damaged batches. With parts, that could silently rewrite data that later steps already use, and a part that failed its checks could be read.
- Options considered:
1. A part is SAVED when all its receipts exist and ACCEPTED when the checks of the whole dataset pass; the record keeps fingerprints of its rows and files. Accepted parts, earlier parts and a complete part being added onto are never rewritten; only an unfinished or unchecked newest part may be rebuilt - good: restart still works; changes to accepted data are refused / bad: a damaged accepted part must be restored by a person
2. Never rebuild any complete batch - bad: removes the repair of an unchecked part
3. Keep only receipts - bad: rewritten data with new receipts would pass
- Decision: option 1. In Databricks a part is accepted only if the Spark checks pass too.
- Why: Later steps need data that cannot change under them.
- Trade-off we accept: One more kind of record; how Phase 3 reads it is open.
- Who decided: the approved plan required "saved" and "accepted" to differ; the details are Claude's, open to change.
- Revisit when: Phase 3 creates the ingestion identity.
- Evidence: `protect_finished_parts`, `accept_parts`, `verify_dataset` in `aml_platform/generator/writer.py`

## D-076 - In Databricks one save covers a whole part
- Date: 2026-11-27
- Status: Accepted; ran in Databricks on 2026-11-27 (step C)
- The problem: Each table saved took about 1 to 2 s whatever its size (rough, whole-second file times), with 23 saves per group of 250 customers.
- Options considered:
1. One save per table per part, one receipt per part; the laptop keeps one save per batch; the way of saving is part of the run's identity - good: 28 saves instead of 98 for the pilot; same rows and fingerprint / bad: a whole part is held in memory; restart redoes a whole part; two layouts
2. Part saves everywhere - bad: changes the laptop path and many tests for no gain there
3. Let Spark save in parallel - bad: untested on Free Edition and more complex
- Decision: option 1.
- Why: It changes the least that can reduce the number of saves.
- Trade-off we accept: As listed; the part size limit is unmeasured.
- Who decided: the owner approved the plan and step B; details by Claude, open to change.
- Revisit when: Step C shows the times.
- Evidence: `write_unit`, `save_units`, `receipts_for` in `aml_platform/generator/writer.py`

## D-077 - One pass per table, new rows only when adding, and proof that checks can fail
- Date: 2026-11-27
- Status: Accepted; ran in Databricks on 2026-11-27 (step C)
- The problem: 381 statements read data; no check had ever been seen to fail in real Spark.
- Options considered:
1. One query per table for required values, CHECK rules, types and row count; unique ids and links separate; row rules on new parts only; four bad rows must be counted exactly before a part can be accepted - good: 118 statements; this computer still asks one query per rule, so the two forms check each other / bad: one long query is harder to read
2. Combine unique ids and links too - bad: more complex SQL, unproven
3. Prove failing by damaging real data - bad: touches datasets
- Decision: option 1.
- Why: The biggest reduction for the least new SQL.
- Trade-off we accept: Earlier rows are not judged again; this relies on their files being unchanged (D-075).
- Who decided: the owner approved the plan and step B; details by Claude, open to change.
- Revisit when: Step C shows the times, or a check needs to look across rows.
- Evidence: `aml_platform/cloud/spark_checks.py`, `aml_platform/cloud/canary.py`, `aml_platform/quality/sql_rules.py`

## D-078 - The speed test: two new catalogs, three steps, expected data made fresh
- Date: 2026-11-27
- Status: Accepted; ran in Databricks on 2026-11-27 (step C). The two catalogs differ from the approved plan, which named one; the owner confirmed them: "I accept step B. Commit it without pushing. I approve step C with two new catalogs"
- The problem: The test needs two datasets. Made with the same seed, their ids would collide in shared answer and result tables.
- Options considered:
1. One catalog per dataset, from a fixed list; the old catalog on a retired list the code can never use; steps part1, part2, whole; the start script makes the expected data itself in a temporary folder; at most 2 failed runs - good: no mixing; same layout for both / bad: two catalogs instead of one
2. One catalog with separate volumes and renamed tables - bad: a second layout that differs from the approved design
3. Test only one dataset - bad: loses either the adding proof or the comparable writing time
- Decision: option 1.
- Why: Keeps each dataset's layout as designed.
- Trade-off we accept: Two catalogs to remove later (removal needs approval). Three runs have three start-up waits.
- Who decided: Claude while building step B; open to change.
- Tests replaced: the first pilot's two-step run no longer exists, so five tests in `tests/test_platform_cloud.py` were replaced: `test_the_first_step_stops_on_purpose_after_two_batches` and `test_the_second_step_finishes_proves_restart_and_compares_the_data` (by the three-step job tests and the part-save restart tests); `test_the_job_never_drops_deletes_or_overwrites` (renamed, now also covers the retired catalog); `test_a_failing_spark_check_and_a_disagreement_are_reported` (renamed, now also requires that nothing is accepted); `test_a_local_pilot_made_with_other_code_is_refused` (the start script no longer reads a saved local sample; replaced by a test that it makes the expected data fresh). The total went from 859 to 904.
- Revisit when: A deployment pipeline replaces manual runs.
- Evidence: `aml_platform/cloud/__init__.py`, `job.py`, `launch.py`

## D-083 - The target is 10 million payments, not 20 million
- Date: 2026-11-27
- Status: Accepted
- The problem: 20 million is not proven possible on Databricks Free Edition.
- Options considered:
1. 20 million, as before - bad: the largest cost and risk
2. 10 million, with every other target halved to keep the mix - good: half the data / bad: still not proven to fit
3. 5 million (discussed first) - good: smaller still / bad: not chosen
- Decision: option 2. 500,000 customers, 1 million accounts, 10 million transactions, 250,000 counterparties, 50,000 businesses, 250,000 devices, 25,000 historical cases.
- Why: The owner chose the number; no further reason was given.
- Trade-off we accept: Reports and design sizes worked out for 20 million stay as history; the estimates in `docs/design/model_spec.py` still say 20 million (that file is part of the data's code fingerprint, so it is not edited for this).
- Who decided: the owner: "change it to 10 million in stead of 20". Halving the other targets is Claude's reading of "keep the mix", open to change.
- Revisit when: Measurements show it does not fit, or the owner changes the target.
- Evidence: `PROJECT_MASTER.md` section 2

## D-079 - A 'grow' step takes the two-part test data to about 100,000 rows
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: The owner asked to reach about 100,000 rows; the Databricks steps stopped at two parts.
- Options considered:
1. One step adding five half-size parts, with a check before starting that the code may still add to the data - good: checks run once; no wasted run / bad: one larger run
2. Five separate runs - bad: five start-ups and five check passes
- Decision: option 1. Built; **never run**.
- Why: Cheapest way to the target.
- Trade-off we accept: Because the data-making code changed afterwards (D-080), the safety check would now refuse it; running it needs the earlier code.
- Who decided: the owner: "Build the 100,000-row plan on my computer only"; details by Claude. Claude later recommended skipping the run.
- Revisit when: Before the large dataset is built.
- Evidence: `STEPS` in `aml_platform/cloud/__init__.py`, `check_can_be_added_to` in `launch.py`; on a laptop 104,147 rows, 55 earlier files unchanged

## D-080 - A 'normal' recipe follows the planned mix; old recipes keep their data
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: The test recipes had 5 payments per account, 20% companies and many more businesses and outside parties than planned.
- Options considered:
1. New settings whose defaults keep the old behaviour, plus a 'normal' recipe: 10 payments per account, 5% companies as an exact number per batch, 125 outside parties per batch with company records only for import and export firms - good: old fingerprints unchanged / bad: more settings
2. Change the test recipes - bad: every earlier result becomes unrepeatable
- Decision: option 1.
- Why: The planned mix without losing the proof that old data is unchanged.
- Trade-off we accept: The normal data needs a new dataset; it cannot be added to earlier ones.
- Who decided: the owner: "dont create duplicates make the data as normal ..." and "keep building the data"; details by Claude, open to change.
- Revisit when: Before the large dataset is built.
- Evidence: `config.py`, `PARTY_MIX_LEAN` in `population.py`, `tests/test_platform_normal.py`

## D-081 - Devices stay at about 1.3 per customer
- Date: 2026-11-27
- Status: Accepted (2026-11-27)
- The problem: The target says about 0.5 devices per customer. The patterns and online sessions expect every customer to have a device.
- Options considered:
1. Keep about 1.3 and change the target - good: normal behaviour / bad: differs from the planned figure
2. Give only some customers devices, or share them widely - bad: changes how activity and several patterns behave
- Decision: option 1. The device target becomes about 1.3 per customer: about 650,000 for 500,000 customers, instead of 250,000.
- Why: Normal behaviour of the activity and patterns, on Claude's recommendation.
- Trade-off we accept: More device rows than the first target (2.6 times).
- Who decided: the owner: "I accept the normal data. Keep about 1.3 devices per customer. Commit it without pushing".
- Revisit when: Before the large dataset is built.
- Evidence: measured: 5,236 devices for 4,000 customers

## D-082 - Transfers between parts go to the part just before, in both directions
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: With 'any earlier customer', part 1 of seven received 16.7 times as many transfers from other customers as part 7.
- Options considered:
1. Mostly inside the part; one in five with the part just before, the money going either way; the new part writes both - good: balanced; old files unchanged / bad: a part is linked only to its neighbours
2. Only inside a part - bad: separate islands
3. Keep the old rule - bad: age shows in the data
- Decision: option 1, in the normal recipe only.
- Why: Balance without touching saved files.
- Trade-off we accept: The first and last part still differ a little (measured 1.20 to 1 with two parts); long-distance links between parts do not exist.
- Who decided: Claude, within the owner's request for normal data; open to change.
- Revisit when: Before the large dataset is built.
- Evidence: `neighbour_partner` in `background.py`; tests over seven simulated parts

## D-084 - A normal part is 4,000 customers
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: With 1,000 customers per part, one batch could need all 12 of its companies for the patterns; half of all companies were in a story.
- Options considered:
1. 4,000 per part - good: about 100 businesses per 1,000 kept; suspicious activity rarer; 14% of companies in a story / bad: larger parts
2. 2,000 per part - middle
3. 1,000 with 10% companies - bad: about 155 businesses per 1,000; activity not rarer
- Decision: option 1. Testing up to 4,000 customers (80,000 payments) on a laptop approved with it.
- Why: The owner chose it.
- Trade-off we accept: Memory for one part in Databricks is unmeasured at this size.
- Who decided: the owner, from three options: "4,000 per part (Recommended)".
- Revisit when: Before the large dataset is built.
- Evidence: `NORMAL` in `config.py`

## D-085 - Two hint tests are measured within the right group (a change to the TEST)
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: Monthly volume and joining date scored about 0.61 (limit 0.60) and would block data from 10,000 customers. Companies move more money than people, and several patterns need companies; the money mule pattern uses new accounts.
- Options considered:
1. Measure volume separately among individuals and among companies; measure joining date without the money mule launderers; keep the 'is a business' rule; a group that cannot be measured counts as not passed
2. Change the data until the old measures pass - bad: no guarantee; may make patterns unrealistic
3. Leave it - bad: the large dataset would be blocked
- Decision: option 1.
- Why: Measured over 27 datasets: among individuals volume scored 0.52; without mule launderers joining date scored 0.53.
- Trade-off we accept: **The test is less strict about these two facts.** The 'is a business' rule that watches company status is lenient: it fails only if that fact is right more than half the time while finding more than half the launderers.
- Who decided: the owner, from three options: "Measure fairly (Recommended)".
- Revisit when: Before the large dataset is built.
- Evidence: `ranking_checks` in `quality/leakage.py`; tests in `tests/test_platform_normal.py`

## D-086 - Small companies meant to share an office are placed in pairs
- Date: 2026-11-27
- Status: Accepted (built and tested on a laptop; not run in Databricks)
- The problem: A shell company needs a very small company that is new or shares its address. With 4 offices and about 4 such companies, a batch sometimes had none sharing.
- Options considered:
1. Deal them two to an office (normal recipe only) - good: every batch has candidates / bad: sharing is decided, not random
2. Fewer offices - bad: does not guarantee it
3. Loosen the pattern's rule - bad: changes the pattern
- Decision: option 1.
- Why: It guarantees what chance did not.
- Trade-off we accept: Which small companies share is the same share of companies as before, but placed on purpose.
- Who decided: Claude, as the fix the owner asked for.
- Revisit when: Before the large dataset is built.
- Evidence: `paired_offices` in `population.py`; before: 18 of 60 test datasets would fail, after: 0

## D-087 - The normal-data test gets its own place and steps; earlier test places are retired
- Date: 2026-11-27
- Status: Accepted; both runs passed in Databricks on 2026-11-27 (docs/platform/NORMAL_DATABRICKS_PLAN.md section 11)
- The problem: The normal data cannot be added to the earlier test datasets, and the earlier steps no longer match their data (`grow` would be refused).
- Options considered:
1. New catalog `aml_platform_dev3_normal`; steps `normal1` and `normal2` up to 4,000 customers; the two speed-test catalogs join the first pilot's on the retired list, kept and never written; old steps removed; memory recorded per stage - good: no step that cannot work remains; nothing deleted / bad: the old steps cannot be run again without the earlier code
2. Keep the old steps beside the new ones - bad: they would be refused when run, and need catalogs the code should not touch
3. Upload the laptop's files instead of generating in Databricks - bad: does not show that Databricks can make the data or add a part
- Decision: option 1.
- Why: A clean, honest set of steps.
- Trade-off we accept: Earlier steps need the earlier code (for example commit 74b1231).
- Who decided: the owner: "Approve step A. Retire the old test areas and keep them". Details by Claude.
- Tests removed, and why: `test_growing_passes_every_check_and_matches_the_laptop`, `test_growing_writes_only_the_five_new_parts`, `test_growing_judges_row_rules_on_the_five_new_folders_only`, `test_the_grown_dataset_reaches_the_owners_target` and `test_growing_is_refused_when_only_the_first_part_exists` tested the removed `grow` step (its refusal case is covered by `test_a_second_part_is_refused_when_the_first_was_not_accepted`). Several tests that run once per step now have 2 cases instead of 3 or 4. The count went 966 -> 965 with the first new tests, then 967 after adding `test_a_step_of_an_earlier_test_can_no_longer_be_started` and `test_this_test_keeps_its_own_record_of_runs`, which cover behaviour that had no test.
- Revisit when: Step B has run, or a larger size is proposed.
- Evidence: `docs/platform/NORMAL_DATABRICKS_PLAN.md` section 10, `aml_platform/cloud/`, `tests/test_platform_cloud.py`

## D-088 - A third part takes the data past 1% of the target
- Date: 2026-11-28
- Status: Accepted; step B (one Databricks run) approved on 2026-11-28 ("complete untill loqds to databricks"), ran and passed the same day (docs/platform/NORMAL_DATABRICKS_PLAN.md section 12); accepted by the owner
- The problem: The owner wants more than 1% of the target before thinking about the next phase. The data in Databricks is 0.8%.
- Options considered:
1. Add a third `normal-half` part: 6,000 customers, 120,000 payments (1.2%) - good: keeps the accepted data, one more run / bad: 0.2 points more than asked
2. Reach exactly 5,000 customers with a new part size - bad: parts of two sizes cannot be mixed, so it needs a new dataset made from the start
3. Rebuild the full checker in Spark first - not needed at this size (it took 59 s on a laptop at 6,000 customers); still needed before much larger sizes
- Decision: option 1: a step `normal3`, and the largest approved size goes from 4,000 to 6,000 customers.
- Why: It is the smallest step past 1% that keeps the data already checked.
- Trade-off we accept: Time, memory and compute in Databricks at this size are not measured until the run.
- Who decided: the owner: "make progress to 1 % and then we thonk bronze", then "Approve step A to reach 1.2%." Details by Claude.
- Tests removed, and why: none. Two were renamed because they now cover three steps (`test_the_three_steps_make_exactly_the_planned_data`, `test_the_answers_of_every_part_are_loaded`), and expected numbers changed in tests that share a run which now holds three parts.
- Revisit when: Step B has run, or a size above 6,000 is proposed.
- Evidence: `docs/platform/NORMAL_DATABRICKS_PLAN.md` section 12, `aml_platform/cloud/__init__.py`, `tests/test_platform_cloud.py`

## D-089 - Bronze adds seven columns with the owner's names, defined in the Bronze code
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: The owner's Phase 3 list names the columns without the design's leading underscore and adds `ingestion_status`.
- Options considered:
1. The design's names (`_batch_id` and so on), no status column - bad: does not meet the owner's list
2. The owner's names plus the design's `record_hash` and `rescued_data`, defined in `aml_platform/bronze/` - good: meets the list, and the accepted data can still grow / bad: the generated data dictionary keeps the old names
3. Change `docs/design/model_spec.py` - bad: it is part of the code fingerprint, so the 6,000-customer data could not accept new parts
- Decision: option 2.
- Why: It follows the newest instruction without breaking the accepted data.
- Trade-off we accept: Two places describe Bronze columns; the design document carries a note.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: A new dataset is started, so the model file can be updated.
- Evidence: `aml_platform/bronze/__init__.py`, `tests/test_platform_bronze.py`

## D-090 - A release list tells Bronze which files passed, so Bronze never reads the answers
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: The records of which parts passed the checks are in the private area with the answer key.
- Options considered:
1. The loader reads the acceptance records - bad: the loading side would need the private area
2. Load every file in the input area - bad: would load parts that were not accepted
3. A publishing step on the data-maker's side writes, per accepted part, the input files with row counts and fingerprints; never rewritten - good: no answer facts cross over, row counts can be reconciled, changes show / bad: one more step
- Decision: option 3.
- Why: It keeps the sides apart and gives an independent expected count.
- Trade-off we accept: In this test both steps run in one job under the owner's sign-in; only the code keeps them apart. Access rules are untested.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: Separate software identities are created.
- Evidence: `aml_platform/bronze/release.py`

## D-091 - Our own loader: one INSERT per table of the released files not there yet
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: Loading must be repeatable, add new parts only, never duplicate, and record failures.
- Options considered:
1. Databricks Auto Loader - good: built in, widely known / bad: streaming checkpoints that cannot be tested on this computer; Free Edition support not verified
2. `COPY INTO` - good: built in, skips loaded files / bad: its bookkeeping is hidden and the laptop stand-in could only imitate it
3. Own loader: verify each released file, then one `INSERT` per table of the files not in it; new table `monitoring.ingest_error`; records written once at the end and rebuilt after a stop - good: every step visible and tested / bad: more code of our own
- Decision: option 3.
- Why: The owner can follow it, and its failure cases are tested.
- Trade-off we accept: Two loads at the same moment could load a file twice (the checks would report it, not prevent it). Not the tool interviewers may expect.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: Loads must run on a schedule or at the same time.
- Evidence: `aml_platform/bronze/loader.py`, `tables.py`

## D-092 - Bronze checks: its own promises block, facts about the arriving data warn
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: Bronze keeps imperfect rows, but must be exact about what it loaded.
- Options considered:
1. Reject rows that fail any check - bad: Bronze must keep original records
2. BLOCK for row counts, each file loaded once, table shape and the audit chain; WARN for rows not OK, repeats, empty required values and broken links; readable rows are never dropped - good: clear roles / bad: Silver must act on the warnings
- Decision: option 2.
- Why: It matches the difference between Bronze and Silver.
- Trade-off we accept: The step B pass mark also requires zero warnings, because this input is known to be clean.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: Silver is designed.
- Evidence: `aml_platform/bronze/checks.py`

## D-093 - A practice area with broken files proves the checks can fail where they run
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: The real input is clean, so a blind check would look the same as a working one.
- Options considered:
1. Laptop tests only - bad: says nothing about real Databricks
2. Make the generator produce broken records - bad: changes the data code, so the accepted data could not grow
3. A separate `bronze_test` schema with small broken files, its own records and audit trail, run before any real load; it also tries to change a loaded practice row, which must be refused
- Decision: option 3.
- Why: Real behaviour is shown without touching real data.
- Trade-off we accept: Extra objects that are kept. The attempted change was not named in the plan; it is the only UPDATE, and only on a practice table.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: The generator makes broken records itself.
- Evidence: `aml_platform/bronze/practice.py`

## D-094 - Both launchers share one function for starting, judging and recording a run
- Date: 2026-11-28
- Status: Accepted (the owner: "Approve step A with your recommendations."); ran and passed in Databricks on 2026-11-29 UTC (docs/platform/PHASE3_BRONZE_PLAN.md section 9)
- The problem: The Bronze launcher needs the same safety rules as the data test's launcher.
- Options considered:
1. Copy the code - bad: two copies of safety rules drift apart
2. Move the shared part of `cloud/launch.py` into `submit_and_judge`, used by both
- Decision: option 2.
- Why: One place to fix a safety rule; the existing launcher tests cover it.
- Trade-off we accept: A change there affects both launchers.
- Who decided: the owner, on Claude's recommendation. Details by Claude.
- Revisit when: A third launcher needs something different.
- Evidence: `aml_platform/cloud/launch.py`, `aml_platform/bronze/launch.py`

## D-095 - Bronze compares every stored row with its source file, and can check without loading
- Date: 2026-11-29
- Status: Accepted; built and tested on a laptop; the one approved `verify` run passed on 2026-11-29 UTC: 240,363 rows compared, no differences (docs/platform/PHASE3_BRONZE_PLAN.md section 12)
- The problem: The Phase 3 review found that checks covered counts and shape only: a changed stored value went unnoticed, although keeping raw values is a requirement.
- Options considered:
1. Compare the stored `record_hash` with a hash computed again from the files - good: one column / bad: repeats the loader's own formula, so a wrong formula would agree with itself, and it does not show that the stored columns match
2. Compare whole rows, source files against table, both directions, counting repeats; source columns read plainly, not with the loader's expressions - good: judges what is actually stored / bad: reads all data each time
3. Compare a sample of rows - cheaper / bad: a single wrong payment could be missed
- Decision: option 2, as a blocking check, plus a `verify` step that loads nothing and first shows with made-up rows that the comparison can fail.
- Why: In this subject one wrong amount matters.
- Trade-off we accept: Its cost grows with all the data, not only new data. For unexpected values it uses the same function as the loader (`to_json`).
- Who decided: the owner: "Add the missing value check on my computer only". Details by Claude.
- Revisit when: The data is much larger, or `verify` has been measured in Databricks.
- Evidence: `aml_platform/bronze/checks.py`, `job.py`, `tests/test_platform_bronze.py`, docs/platform/PHASE3_BRONZE_PLAN.md section 11

## D-096 - Silver is built one feed at a time, in four stacked views, parents first
- Date: 2026-12-01
- Status: Accepted (the owner approved Phase 4 and the plan); ran and passed in Databricks on 2026-12-03 UTC (docs/platform/PHASE4_SILVER_PLAN.md section 10)
- The problem: Turn 25 Bronze feeds into the 27 Silver tables of the approved design without losing a row silently.
- Options considered:
1. One hand-written statement per table - good: easy to read / bad: 27 statements to keep in step with the design, and a rule could differ between tables
2. Statements written by code from the design (types, required values, CHECK rules, links), a feed and its Silver tables handled together - good: the design's own CHECK rules are the row rules, one place to change / bad: the generated SQL is harder to read
3. A Python loop over rows - good: simple to test / bad: cannot reach 10 million payments
- Decision: option 2. Each feed gets four views (typed rows, worked-out columns and repeat detection, first rule failed that needs only the row, rules that need other tables). Feeds are loaded parents first, the order worked out from the foreign keys (a loop would be refused). Customers and counterparties also fill a restricted table; the two are written together.
- Why: The design already holds every rule; writing them again would let the two drift apart.
- Trade-off we accept: The generated SQL is long. A table that points at itself (a payment reversal) needs up to 6 passes.
- Who decided: the owner approved the phase; the structure is Claude's.
- Revisit when: A Databricks run shows the statements are too slow or too large.
- Evidence: `aml_platform/silver/contract.py`, `load.py`, `rules.py`, `tests/test_platform_silver.py`

## D-097 - Time, number, currency and repeat rules
- Date: 2026-12-01
- Status: Accepted (plan approved); the 7-day limit is Claude's default and the owner can change it
- The problem: The request names time zones, currencies, types and repeats, but not the exact rules.
- Options considered:
1. Times: guess a zone when missing - bad: a wrong hour silently changes a day. Reject a time with no zone - chosen.
2. Numbers: round extra decimals - bad: money changes silently. Refuse a number with more decimals than the column keeps unless the extra ones are zeros - chosen.
3. Exchange rate missing for the payment's day: reject at once / use the latest earlier day within 7 days and record which day was used (`fx_rate_date`) - chosen / use any earlier day - bad: very old rates. No rate in the window: the payment waits (rule `MISSING_PARENT:fx_rate`) and is looked at again on every run, so a rate that arrives in a later part still prices it (review finding, C-050).
4. Repeats: identical rows are kept once and counted; two rows with the same key but different values are both quarantined (we cannot know which is right); a conflicting row arriving later than the one in Silver is quarantined and the earlier stays.
- Decision: as chosen above. Country and currency codes are trimmed and put in capitals; other text is only trimmed; a blank is a missing value.
- Why: A refused value is visible and countable; a changed value is not.
- Trade-off we accept: Some rows that a person could fix are quarantined. On the real data nothing is quarantined, so none of these paths is exercised there; the practice area exercises them. Why 7 days: UNKNOWN beyond "a short window"; no source says what is right.
- Who decided: Claude, inside the approved plan. The owner can change it.
- Revisit when: Real data has missing rates, or the owner names a rule.
- Evidence: `aml_platform/silver/transform.py`, `load.py`, `rules.py`

## D-098 - Personal data becomes keyed tokens made by one function that runs the same everywhere
- Date: 2026-12-01
- Status: Accepted (the owner chose a Databricks secret for the key); built and tested on a laptop. **On 2026-12-01 the secret was created** (scope `aml_platform`, key `token_key`) by a one-off program that Claude ran after the owner said "Yes, create the secret for me": it signs in with the token in `.env`, makes the key with a secure random generator, sends it to Databricks and drops it. The key was never printed, saved or shown to anyone. This proves the free workspace accepts secrets; that a job can READ it is not yet shown.
- The problem: Open Silver tables must not hold personal values, yet people must still be matchable (same e-mail, same phone, same address).
- Options considered:
1. Drop the columns - good: simplest / bad: no matching on shared contacts later
2. A plain hash - bad: short or guessable values can be found again by trying them
3. A keyed fingerprint (HMAC-SHA256) of the value with a secret key; the field name is part of what is fingerprinted - chosen
4. Spark's own functions for typing and tokens instead of Python functions - good: faster at scale / bad: the stand-in and Databricks could disagree, and no key function is built in
- Decision: option 3, as Python functions registered in the stand-in and in Databricks (the same code, so tests show what Databricks will do). The key is read from the Databricks secret `aml_platform` / `token_key`, which the owner creates; it is never printed, stored or sent. Names, birth dates, street and postal code go only to the restricted schema. The launcher lists secret NAMES, never values.
- Why: Same value gives the same token, but without the key the value cannot be found again.
- Trade-off we accept: Python functions are slower than built-in ones, which matters well before 10 million payments; they can be replaced later. Free text (`reference_text`, `summary_text`) is not masked in this phase (design D-047 puts redaction in Phase 9).
- Who decided: the owner ("Databricks secret you create"). Details by Claude.
- Revisit when: A run measures the cost, or the secret turns out not to work on Free Edition.
- Evidence: `aml_platform/silver/transform.py`, `job.py`, `launch.py`

## D-099 - Silver's own columns and audit chain are defined in Silver's code
- Date: 2026-12-01
- Status: Accepted
- The problem: Each Silver row must trace to its Bronze row, and Silver needs its own audit trail.
- Decision: Five columns are added (`_batch_id`, `_source_file`, `_record_hash`, `_silver_run_id`, `_loaded_at`), defined in `aml_platform/silver/__init__.py`, not in `docs/design/model_spec.py` (editing that file stops Databricks datasets accepting new parts, as for D-089). The design's own lineage list had only two; the extra three let a row name the exact Bronze row. The audit chain gets its own name (`silver_build`) in the same table, using Bronze's audit code with a new optional stream and actor.
- Trade-off we accept: The Silver tables differ from the design by these columns.
- Who decided: Claude, inside the approved plan.
- Evidence: `aml_platform/silver/__init__.py`, `aml_platform/bronze/audit.py`

## D-100 - Silver's rules are proven on made-up broken rows before the real build
- Date: 2026-12-01
- Status: Accepted (the plan was approved with the practice area); built and tested on a laptop; not run in Databricks
- The problem: The real input is clean, so Silver would report 0 rejected and 0 repeated rows and prove nothing about its rules. The owner earlier said yes to broken records "as an option off by default" (DECISION_LOG P2-D), never built.
- Options considered:
1. Add broken records to the generator - bad: editing the generator stops Databricks datasets accepting new parts
2. A practice area of made-up broken Bronze rows in its own schema (`silver_test`), run first - chosen; same idea as D-093
3. Only unit tests - good: no extra objects / bad: shows nothing in Databricks
- Decision: option 2. The practice must give exactly the right answer, written down before it runs; a second and third build must add nothing; changing one Silver row must be caught by the checks. If not, the real build does not start. The practice can be run again after a stopped run.
- Trade-off we accept: The real run shows 0 rejected rows; the evidence of the rules working is the practice's, and the report says so.
- Who decided: the owner approved the plan; details by Claude.
- Evidence: `aml_platform/silver/practice.py`

## D-101 - Quarantine keeps every rejected row, with its raw values, and only grows
- Date: 2026-12-01
- Status: Accepted (plan approved)
- The problem: The request asks for quarantine handling; the design has a table with OPEN, FIXED and DISCARDED.
- Decision: A rejected row goes to `silver_restricted.quarantine_record` with the rule, a reason in words and its raw values (restricted because they can hold personal data). A row waiting for a parent is looked at again each run; when it loads, a new FIXED line is added and the old line stays, so the table is only ever added to. A row rejected for good is not looked at again. The relationship warnings (an account without a holder, a customer without an account) are reported, not quarantined, because quarantining evidence would throw it away (D-063).
- Trade-off we accept: The latest state of a row is the latest line for it. DISCARDED is never written in this phase (no one decides to discard yet).
- Who decided: Claude, inside the approved plan.
- Evidence: `aml_platform/silver/load.py`

## D-103 - Silver gets a longer time limit and asks fewer questions
- Date: 2026-12-03
- Status: Accepted by Claude; a second run needs the owner's approval
- The problem: The first run used 419 s of work before failing, with no table yet filled; a full run's time is not measured, and a run stopped by its time limit would waste quota and count as a failure.
- Decision: A one-hour limit for the Silver run only, watched for 75 minutes (the shared watching code takes the number of looks as an option). A unit with nothing new and nothing waiting now stops after two questions, and a redundant practice step was removed.
- Trade-off we accept: A stuck run could use up to an hour of the shared daily allowance.
- Who decided: Claude. The owner approves each run.
- Evidence: `aml_platform/silver/launch.py`, `load.py`, `aml_platform/cloud/launch.py`

## D-102 - One Databricks run for Silver; adding parts is proven on the laptop
- Date: 2026-12-01
- Status: Accepted (plan approved); no run has been approved yet
- Decision: One step, `silver`, builds from everything Bronze holds, builds again (must add nothing) and checks. Each Databricks run still needs the owner's approval and uses the shared daily quota. Building part by part is tested on this computer only (a test builds from two parts, then three).
- Trade-off we accept: Incremental Silver is not shown in Databricks.
- Who decided: Claude; the owner keeps the right to approve the run.

## D-104 - Silver compares every value with its Bronze text, without Silver's own functions
- Date: 2026-12-03
- Status: Accepted (the owner: "Add the Silver value check first." and "Approve the value check plan."); built, tested and rehearsed on a laptop; ran in Databricks on 2026-12-03 UTC: 249,387 rows compared, no differences (docs/platform/PHASE4_SILVER_PLAN.md section 12)
- The problem: Silver's checks showed that rows arrive, trace back, link and obey the rules, not that each value is what its Bronze text should become. A column filled from the wrong place would pass.
- Options considered:
1. Run Silver's typing functions again and compare - bad: a wrong function would agree with itself
2. Work out the expected value with the database's own functions (trim, capitals, to_date, try_to_timestamp, CAST to a wide decimal, joins to the rate table) and compare every column of every row - chosen
3. Compare a sample - bad: one wrong payment could be missed
- Tokens: recreating them would put the secret key inside a statement, where it could be logged. Option chosen: they are empty exactly when the original is, equal originals give equal tokens and different originals different tokens, across every table using the same field.
- Decision: option 2, as blocking checks, plus a `verify` step that loads nothing: it first shows on made-up values that exactly the planted wrong ones are counted, then that the practice rows (which Silver really changed) raise no false alarm, then compares the real tables and runs every other check. It needs no secret.
- Why: In this subject one wrong amount matters.
- Trade-off we accept: Tokens are not proven to come from the key. Text with tabs or line breaks at its edges would be reported as different (the input has none). Cost grows with all the data. The rate used to recompute dollar amounts is read from `silver.fx_rate`, whose own values are compared with Bronze in the same run.
- Who decided: the owner. Details by Claude.
- Evidence: `aml_platform/silver/values.py`, `job.py` (`verify_step`), `launch.py`, `tests/test_platform_silver.py`

## D-105 - Gold holds facts and flags; its extra tables are defined in Gold code
- Date: 2026-12-03
- Status: Accepted (the owner: "I approve Phase 5.", "Facts and flags", "Yes, in Gold code", "Active days + month ends", then approved plan version 3). Stage 5A built, run in Databricks and accepted by the owner on 2026-12-04; stage 5B run in Databricks and accepted by the owner on 2026-12-05; Phase 5 accepted as complete the same day (docs/platform/PHASE5_GOLD_PLAN.md).
- Options considered:
1. A 0 to 100 risk score in Gold - not chosen: scoring is Phase 6
2. Facts and flags only - chosen
3. Add the new tables to the design file (`docs/design/model_spec.py`) - bad: editing it stops the datasets already made from accepting new parts (as for D-089)
4. Keep the approved designed tables' columns, add Gold's own columns and tables in `aml_platform/gold/schema.py` - chosen
5. A row for every account and every day - bad: many rows saying nothing changed
6. Rows for days with recorded activity, plus every month end - chosen
- Why: The design stays as approved, and the feature catalog is written from the same definitions as the tables.
- Trade-off we accept: The design file no longer describes every Gold table. A quiet day between two month ends has no row.
- Who decided: the owner (1-6); details by Claude.
- Evidence: `aml_platform/gold/schema.py`, `tests/test_platform_gold.py`

## D-106 - A fact for day D uses only what the bank had recorded by the end of D
- Date: 2026-12-03
- Status: Accepted (approved plan)
- The problem: A fact for a past day must not use anything learned later ("future leakage").
- Options considered:
1. Count a payment on the day it happened - bad: 5,902 completed payments (4.9%, measured on the data made on this computer) were recorded a day later
2. Count it from the day the bank recorded (posted) it - chosen
3. Drop reversed payments by their latest status - bad: the status is today's knowledge
4. Count a payment until the day its reversal was recorded - chosen
- Decision: options 2 and 4, for every feature; values that look back at other payments (money in before money out, first dealings, circles) record only what was known when recorded.
- Trade-off we accept: A past day's fact can differ from what, with hindsight, really happened. Facts with no history (address, residence, country rating, business expectation) use today's value and are labelled so.
- Who decided: Claude, approved by the owner.
- Evidence: `features.usable`, `activity.py`, the practice traps, the cut-off proof in `checks.py`

## D-107 - Every build is a new numbered version; nothing is overwritten
- Date: 2026-12-03
- Status: Accepted (approved plan; the code part added in review)
- Options considered:
1. Replace the Gold tables at each build - bad: destroys what was there
2. Fill empty tables once - bad: late or corrected data could never be rebuilt
3. A numbered version tied to the exact Silver read and to the exact code that computes values - chosen
- Decision: Same Silver and same code: nothing added. A stopped build is finished under its number, table by table. Anything changed: a new number.
- Why: Without the code part, a corrected calculation would leave the earlier wrong build standing as "done" (C-056).
- Trade-off we accept: Storage grows with every version; even a comment change in those files makes a new version.
- Who decided: Claude, approved by the owner.
- Evidence: `aml_platform/gold/load.py`, `gold.build_log`

## D-108 - Gold may read only a fixed list of Silver tables and may hold only listed columns
- Date: 2026-12-03
- Status: Accepted (the owner asked for security to be handled; approved plan)
- Decision: `SILVER_READ` (14 tables) is the only way to name a Silver table; the answer key, raw and restricted areas are never read; no names, birth dates, addresses, tokens, company legal names or free text are copied; a table with an unlisted column fails the build; commands are built from fixed text, and an id is checked before it enters one; Gold needs no secret. The sensitive customer facts (politically exposed, income, occupation) are left for a separate area in stage 5B. Access permissions are a later step that needs its own approval.
- Trade-off we accept: These are protections in our code and tests, not Databricks permissions: who may read the tables in Databricks is unchanged. Whether Free Edition can enforce permissions: UNKNOWN.
- Who decided: Claude, approved by the owner.
- Evidence: `aml_platform/gold/__init__.py`, `checks.table_rules`, security tests in `tests/test_platform_gold.py`

## D-109 - Gold's numbers are proven four ways before they are believed
- Date: 2026-12-03
- Status: Accepted (approved plan)
- Options considered: more checks written in the same SQL (bad: agrees with itself); test tools (a new service); a second calculator in plain Python plus a rebuild-without-the-future proof (chosen)
- Decision: (1) a made-up world with values worked out by hand, with traps (late record, later reversal, later KYC change); if wrong, the real build does not start; (2) the same facts recalculated in plain Python for 100 sampled accounts and 100 customers on all their days, plus some with rare facts, and every network link; (3) rebuild a day with everything later removed from Silver: values must be identical; (4) reconciliation with Silver. Tests show each can fail. The SQL is also run on real Spark on this computer; most tests use a SQLite stand-in. The rebuilt activity of proof (3) is saved in `gold.proof_activity`, added to and never changed (C-055).
- Trade-off we accept: The second calculator checks a sample, not every row, and shares the definitions with the SQL, so a wrong definition passes both. The cut-off proof rebuilds a few days, not all. A circle already known stays counted if its return payment is reversed later.
- Who decided: Claude, approved by the owner.
- Evidence: `practice.py`, `reference.py`, `checks.py`, `spark_local.py`

## D-110 - Gold is built by our own SQL jobs, from one row per payment side
- Date: 2026-12-03
- Status: Accepted (the owner: "make a double check with other alternatives before going to build gold phase"; approved plan)
- Options considered:
1. Databricks pipelines, Databricks Feature Engineering or dbt - not chosen: new services, not tested on Free Edition
2. Our own jobs running SQL, as Bronze and Silver - chosen
3. Pre-total each account's days and add them up - bad: in a test on a slice it gave 188.5 million where the right answer was 196.3 million, because late-recorded payments were lost
4. Total each window from one table with one row per payment side, carrying the day happened and the day recorded - chosen
- Trade-off we accept: Every window is recomputed from payment rows; cost in Databricks: Not measured yet.
- Who decided: Claude, approved by the owner.
- Evidence: `aml_platform/gold/activity.py`, `windows.py`, `features.py`

## D-111 - Gold is not built from Silver that is holding rows back
- Date: 2026-12-03
- Status: Accepted (follows D-006)
- Decision: The Gold job reads Silver's own record of its latest build. If that build did not succeed, held any row in quarantine, or left no record, Gold stops before writing real data.
- Why: A missing payment would make an account look quiet.
- Trade-off we accept: One held row blocks all of Gold until it is looked at. The gate trusts Silver's record.
- Who decided: Claude.
- Evidence: `aml_platform/gold/job.py` (`held_back`)

## D-112 - Stage 5B profiles: one row per subject and month end; a result counts only once known
- Date: 2026-12-04
- Status: Accepted in outline (the approved plan, version 3); the column details are Claude's. The owner asked to start 5B ("Accept Gold 5A, commit and push, then start 5B.")
- Options considered:
1. A profile row for every day - bad: about 30 times the rows, mostly unchanged
2. A row at each month end, for every account open then, customer joined, outside party seen and company formed - chosen
3. Use a past alert's or case's outcome as soon as it is stored - bad: at an earlier month end nobody knew it yet
4. Raised or opened from its own date; outcome only from its closing date - chosen
5. Read the made-up watch list for sanctions signs - not chosen now: matching needs names, which Gold may not read; it belongs to screening in Phase 6
- Decision: options 2 and 4. Silver tables Gold may read grew from 14 to 22 (alerts, cases, trade, goods and exchange rates).
- Trade-off we accept: Facts Silver keeps no history of (a party's category, a company's staff and revenue, country ratings, wallet categories) use today's value and are labelled so. Invoices, shipments and crypto movements have no recorded date, so they count from their own date, also labelled. No sanctions-list sign yet.
- Who decided: Claude, within the owner's approved plan.
- Evidence: `aml_platform/gold/profiles.py`, the practice traps in `practice.py`

## D-113 - Pattern values and history numbers are values only, in wide tables
- Date: 2026-12-04
- Status: Accepted in outline (approved plan)
- Options considered: one row per value (bad: about a million rows, my estimate); one row per customer and month end with a column per value (chosen). For history: copying every past alert with its outcome (bad: outcome would be knowledge from later); counts per month end and kind (chosen).
- Decision: `transaction_indicator` (one row per payment side that went through, as known the day it was recorded), `typology_indicator` (12 patterns), `alert_analytics` and `investigation_analytics`. No column is a score or a verdict.
- Trade-off we accept: The history is a made-up older system's; its numbers say nothing about this platform's quality. How well any value separates planted cases: Not measured yet.
- Who decided: Claude, within the approved plan.
- Evidence: `indicators.py`, `analytics.py`

## D-114 - Sensitive customer facts live in their own area, read by one file
- Date: 2026-12-04
- Status: Accepted (approved plan: "Only in a separate `gold_sensitive` area")
- Decision: Public-office flag, occupation, declared income and source of funds are read only by `sensitive.py` and written only to `gold_sensitive.customer_sensitive_profile`. Source of funds was added to the three facts the plan named. Ratios that use income live there too. A test fails if another building file names these facts.
- Trade-off we accept: This is separation, not protection: who may read the area in Databricks is not yet restricted (stage 5S, needs its own approval). The checks and the second calculator also read these facts.
- Who decided: Claude, within the approved plan.
- Evidence: `aml_platform/gold/sensitive.py`, security tests

## D-115 - "Quiet spell" and "new cash place" are judged by what was known when the payment was recorded
- Date: 2026-12-04
- Status: Accepted (found by Claude while building 5B; the owner said "continue" to the proposed fix)
- The problem: Both looked at all earlier days, also ones the bank recorded later (C-059).
- Options considered:
1. Work them out again for every day they are read - more exact, but every window total would need its own look-back
2. Fix each at the moment its payment is recorded, like "hours since money came in" and "first dealing" already are - chosen
- Decision: Option 2, for `quiet_days_before` and `location_idle_days`. The second calculator uses the same rule, also for "new parties".
- Trade-off we accept: If an earlier payment is recorded afterwards, the later one keeps its "after a quiet spell" or "new place" mark, though the bank then knows better. It never uses the future.
- Who decided: Claude; the owner approved continuing with the fix.
- Evidence: `activity.py` (`used_days`, `quiet_spells`, `place_uses`), two late-payment tests

## D-116 - A Gold run may take two hours
- Date: 2026-12-05
- Status: Accepted (the owner: "Raise the limit to 2 hours, commit and push 5B, then run it in Databricks.")
- The problem: Stage 5B builds all 18 tables and its practice is several times larger than 5A's. On real Spark on this computer it took about 60 minutes (5A: 15 to 17). Databricks time for it: Not measured.
- Options considered:
1. Keep the one-hour limit (D-103) - risk: a run stopped by the limit is a failed run, and two failed runs lock the launcher
2. Two hours, watched for two and a quarter - chosen
3. Make the practice smaller - not chosen: it would prove less
- Decision: Option 2, for the Gold launcher only.
- Trade-off we accept: A run that hangs can use up to two hours of the free daily quota, shared with other work.
- Who decided: the owner, on Claude's recommendation.
- Evidence: `aml_platform/gold/launch.py`, `tests/test_platform_gold.py`

## D-117 - Each version of the practice world gets its own practice area
- Date: 2026-12-05
- Status: Accepted; saved in commit `5ebc9d5` and used by run `655013500997512`
- The problem: The practice area is kept after a run, and a filled table is not written again (C-062).
- Options considered:
1. Empty or drop the old practice tables first - not chosen: nothing may be deleted without the owner's approval
2. Add only the missing practice rows - bad: rows that changed would keep their old values
3. Name the area after a fingerprint of the made-up rows and of every table's shape - chosen
- Decision: Option 3 (`gold_test_<8 characters>`). A filled table with another number of rows is refused.
- Trade-off we accept: Old practice areas pile up until the owner approves removing them.
- Who decided: Claude.
- Evidence: `aml_platform/gold/practice.py` (`area`, `places`, `insert_rows`), three tests

## D-118 - Gold adds up exactly before it divides
- Date: 2026-12-05
- Status: Accepted (the owner: "Commit the rounding fix, unlock one run, and run it.")
- The problem: A sum or average of approximate numbers (DOUBLE) depends on the order of adding, and Spark fixes no order (C-063).
- Options considered:
1. Let the rebuild-without-the-future proof allow tiny differences - not chosen: an exact proof is worth keeping, and a stored value should not change between two builds of the same data
2. Add up as exact decimals and divide afterwards - chosen
- Decision: Option 2 for the earlier-payments average, the peer average, shipped quantities, invoice payments and values, and the shipped share. A test refuses any average or sum of DOUBLEs in a Gold statement.
- Trade-off we accept: The shipped share is rounded to 12 decimal places before averaging. Peer ratios may differ from stage 5A's stored values in their last digit.
- Who decided: Claude.
- Evidence: `features.py`, `indicators.py`, `profiles.py`, `tests/test_platform_gold.py`

## D-119 - One more Gold run is allowed past the two failed ones
- Date: 2026-12-05
- Status: Accepted (the owner: "Commit the rounding fix, unlock one run, and run it.")
- Options considered:
1. Delete or edit the failed runs in the record - bad: the record must stay true
2. Raise the failure limit - bad: the failed check blocks on its own, and a raised limit would stay raised
3. Name the two reviewed runs in the Gold launcher; after them one run that does not succeed is the limit - chosen
- Decision: Option 3.
- Trade-off we accept: If this run fails or its end is doubtful, no further run starts without a new decision.
- Who decided: the owner; details by Claude.
- Evidence: `aml_platform/gold/launch.py` (`OWNER_REVIEWED`, `check_allowed`), tests

## D-120 - No permission is changed now; every new account gets only what it needs
- Date: 2026-12-05
- Status: Accepted (the owner: "Accept the access recommendation, save it, and write the Gold explanation.")
- The problem: Stage 5S looked at who can reach the platform: only the owner, who cannot be shut out of their own objects (docs/platform/PHASE5_ACCESS_REVIEW.md).
- Options considered:
1. Create groups and grants now - not chosen: there is nobody to restrict and no limited account to test a refusal with
2. Turn off automatic table statistics for the sensitive and restricted areas - not chosen while all data is made up
3. Change nothing now, and set the rule for every future account - chosen
- Decision: A new account or service (the detection job, AI helpers) gets only what it needs from `gold`; nothing from `gold_sensitive`, `silver_restricted`, `bronze`, `landing` or `eval`; never `silver.kyc_profile` itself, only a view without the four sensitive columns; AI helpers read views, never base tables. Each grant needs the owner's approval and a test that a forbidden read is really refused.
- Trade-off we accept: Separation is not yet enforced by permissions; table statistics keep lowest and highest values of income, the public-office flag and birth date. Whether this edition refuses a limited account: not tested.
- Who decided: the owner, on Claude's recommendation.
- Evidence: docs/platform/PHASE5_ACCESS_REVIEW.md

## D-121 - The detection model learns from past case results, never from the answer key
- Date: 2026-12-05
- Status: Accepted (the owner, answered through the question dialog on 2026-12-05); not built
- Options considered: train on past investigation results (chosen); only models that need no answers; train on the development half of the answer key (would break "use the ground-truth labels only for evaluation")
- Trade-off we accept: Few positive cases (38 of 300), and history barely relates to the planted patterns here, so results are expected to be weak.
- Who decided: the owner.

## D-122 - One screening step may read names
- Date: 2026-12-05
- Status: Accepted (the owner, answered through the question dialog on 2026-12-05); not built
- Options considered: one separate step reading names and saving only ids and match scores (chosen); no name matching
- Trade-off we accept: An exception to "no Gold code reads names" (D-108, D-114), limited to the screening step and enforced by tests.
- Who decided: the owner.

## D-123 - A separate program scores the engine, on the existing data
- Date: 2026-12-05
- Status: Accepted (the owner, answered through the question dialog on 2026-12-05); not built
- Options considered: a separate scoring program run by Claude (chosen) or by the owner; the existing data only (chosen) or four more made-up datasets
- Decision: Detection never reads the answer key. Scoring runs after findings are saved, prints totals only. Detector limits are saved to GitHub before the first scoring.
- Trade-off we accept: 3 laundering stories per pattern make each pattern's scores uncertain.
- Who decided: the owner.

## D-124 - The machine blocks only what a rule makes certain, holds high risk for a person, and files nothing
- Date: 2026-12-06
- Status: Accepted (the owner: "Approve the Phase 6 plan with both recommendations, start 6A")
- Note (added 2026-12-06): the rule "block only a confirmed watch-list match" was narrowed by D-143. Since detector D5 only an authoritative identifier match can block, and a name never does. The current data holds no identifiers, so nothing is blocked yet.
- The problem: The owner asked for suspected laundering to be stopped within milliseconds.
- Options considered:
1. Block every payment above a risk score - not chosen: innocent customers would be stopped on suspicion
2. Block only a confirmed watch-list match; hold high risk for a person; allow the rest and keep watching - chosen
- Trade-off we accept: The first payments of a new pattern pass. Held payments need people. Legal rules differ by country; this is no legal advice.
- Who decided: the owner, on Claude's recommendation.

## D-125 - The fast path is built in stage 6A, not left to Phase 8
- Date: 2026-12-06
- Status: Accepted (the owner: "Approve the Phase 6 plan with both recommendations, start 6A")
- Decision: A fast path in plain Python decides each payment from facts held in memory, replaying recorded payments on this computer; its times are measured. The slow path reads Gold. Both use one set of rule definitions.
- Trade-off we accept: No real payment system is connected, and the Free Edition cannot run it continuously.
- Who decided: the owner.

## D-126 - One declaration of each rule, read by both paths; each limit says where it came from
- Date: 2026-12-06
- Status: Accepted as built in stage 6A
- Options considered:
1. Write each rule twice, as database commands for the slow path and as code for the fast path - not chosen: two copies drift apart
2. One declaration per rule (conditions, points, reason, source of the limit), read by both paths - chosen
- Decision: The limits come from the old application's structuring rule (D-003), the red flags in `typology_docs/`, and Claude's judgement; every condition records which. There is no typology note for money mules, so all its limits are judgement. A rule has no way to read anything but named facts. A fact that was not worked out means the rule cannot be judged, never that it is quiet (D-006). No AI language model is used.
- What weakens the scores, said plainly: Claude wrote the made-up data's generator in earlier sessions and, while planning, saw the data checker's report, which names the signs planted for each pattern. Claude did not read the generator's pattern code or any answer-key row while writing the rules, and changes no limit to fit the answers. The scores are still optimistic and are not an unbiased test.
- Who decided: Claude, within the approved plan.

## D-127 - Detection's records, and where its rules run
- Date: 2026-12-06
- Status: Accepted as built in stage 6A; not yet run on real Spark or in Databricks
- Options considered for running the rules:
1. Turn the rules into database commands - not chosen now: a second form of every rule to keep equal
2. Read Gold's rows and run the declared rules in plain Python - chosen: one form of each rule
- Decision: Findings, evidence and scores go into the designed tables `gold.typology_result`, `gold.typology_evidence` and `gold.risk_score`. The finding table gets extra columns defined in code (customer, account, method, first day seen, supporting values, Gold build). Lists travel as JSON text and are turned back into lists inside the database. Ids are worked out from content, and running the same code on the same Gold build adds nothing.
- Trade-off we accept: Plain Python over all rows suits data of this size, not a bank's. A score counts every finding up to the last data day; old ones do not fade. A subject with no finding has no score row, which is not a statement that it is clean.
- Who decided: Claude, within the approved plan.

## D-128 - What the fast path does when it is unsure
- Date: 2026-12-06
- Status: Accepted as built in stage 6A
- Decision:
1. A payment is held when a rule it could not judge is missing facts, not only when a rule fires.
2. In live use a held or blocked payment does not count in the facts until a person releases it. In a replay of history it counts, because it happened.
3. The search for money coming back stops after 5,000 later transfers; the loop facts are then unknown (D-038).
4. The block list is checked against the accounts, the outside parties and every primary or joint holder. It is empty until screening is built (6B).
5. A payment is judged only with online sessions that happened up to the moment the bank recorded it.
- Trade-off we accept: Holding on missing facts protects against a silent gap but can hold many innocent payments if a feed breaks; a bank would need an alarm and a fallback for that. Nothing here has run against a real payment system.
- Who decided: Claude, from the approved plan and D-124.

## D-129 - The fast path works an account's facts out again for each payment; running totals are not built
- Date: 2026-12-06
- Status: Accepted as built in stage 6A; a limit the owner should know
- The problem: The facts are made from the account's remembered payments each time. The time for a decision therefore grows with how busy the account is.
- Options considered:
1. Keep running totals that are updated and expired payment by payment - not built now: a large rewrite, with every window, reversal and late record to be proven equal to Gold again
2. Keep the simple form, remove the searches that grew with the square of the activity, measure, and say so - chosen
- Measured on this computer, one made-up account, 30 days of payments (C-067), first decision of a day and the next one: 100 payments 0.8 and 0.4 ms; 1,000 payments 6.9 and 2.6 ms; 3,000 payments 22.8 and 7.4 ms; 10,000 payments 98.9 and 25.7 ms.
- Also measured on the 6,000-customer replay: the middle decision 0.31 ms, 999 in 1,000 within 2.76 ms, the slowest 412 ms. The 5 decisions over 20 ms were Python's full memory clean-up; with it off, the slowest was 6.6 ms.
- Trade-off we accept: Milliseconds hold for ordinary accounts, not for very busy ones such as a large business. Before real use: running totals, a bound on memory, and a bound on the device search.
- Who decided: Claude; open to the owner.

## D-130 - The rules were changed after the first scoring, to cut false alarms; how overfitting is limited
- Date: 2026-12-06
- Status: Accepted (the owner: "before going to the 6B the precision is too low can we do the below points", with 3 new datasets and the 3-now, 12-after-6B order chosen through the question dialog)
- The problem: The first valid scoring (detector D1) found all 9 planted stories but flagged 989 other customers of 6,000 (precision 0.019). The money mule rule alone flagged 910.
- What the author knew while changing the rules: the D1 scores on the first dataset, so that dataset is no longer unseen. The generator's pattern code and the answer-key rows were not read. The changes were chosen from the pattern documents, from general money-mule and layering practice, and from figures taken without the answer key (who a rule flags, and how large ordinary money flows are by kind of customer).
- Changes (detector D2):
1. Money mule: only personal accounts (a business collecting from many payers is ordinary and belongs to the funnel and shell patterns of 6B); the share passed on is measured on the money that came IN; the payees are counted (collecting from many and paying one or two); no finding without a young or woken account or a shared device.
2. Layering: what is "material" depends on the customer: 10,000 for a person, 100,000 for a business. The business figure is about the 95th percentile of businesses' 30-day money in on the first dataset (figure taken without the answer key; the old test fired on 17.6% of business account days and 0.7% of person account days). The share passed on is measured on the money in. No finding without a loop of transfers or money sent to another country, the two signs the pattern document names. New parties were removed as corroboration because the document does not name them.
3. Structuring: "moved on" is measured on the money in; a cash-only score stays below HIGH.
4. Reporting: the scoring program also reports findings at HIGH only, and the customers whose combined risk score is HIGH.
- Label-free effect on the first dataset: customers with any finding 957 (16.0%) to 139 (2.3%); customers at HIGH 219 (3.6%) to 65 (1.1%); payments held by the fast path 1,015 to 232. The two paths still agree on every compared fact.
- How overfitting is limited: three new datasets, made with other random seeds after the plan was approved. One (B) may be used to iterate. Two (C, D) stay sealed: nobody scores them until the rules are frozen, committed and pushed; each is scored once per version of the rules. If rules change after a sealed set is scored, that set is burned. Counts are reported with every percentage, because each dataset holds only 3 laundering stories per pattern.
- Result (D2 scored once on the first dataset and on dataset B, 2026-12-06): false alarms 989 to 141 (any finding) or 57 (combined risk score HIGH) of 6,000 customers; precision 0.019 to 0.054 (0.123 for the combined HIGH queue); recall 0.905 to 0.381; F1 0.037 to 0.094 (0.186). Dataset B behaved the same way (precision 0.059, recall 0.429; combined HIGH precision 0.080, recall 0.286). Details in docs/platform/PHASE6_DETECTION_PLAN.md.
- Trade-off we accept: Fewer false alarms cost recall, and it fell by more than half; the sealed datasets C and D are not yet scored. The business figure comes from one dataset's distribution. The same author wrote the data and the rules.
- Who decided: the owner asked for it; Claude chose the changes.

## D-131 - Kinds of evidence, and corroboration
- Date: 2026-12-06
- Status: Accepted as built (detector D2)
- Decision: Every condition of a rule names the kind of evidence it is: money flow, shape of payers and payees, newness, links, cash, geography or profile. A rule can ask for corroboration: a condition that holds from a kind its main (required) conditions do not use. "HIGH" means that without it the score stays below HIGH; "FINDING" means that without it there is no finding. Layering and money mule use "FINDING"; structuring uses "HIGH".
- Options considered: points only (the old way) - not enough: a rule could reach HIGH from one kind of evidence; points weighted by a trained model - not now (stage 6C, and only 300 past cases exist); requiring corroboration - chosen because anyone can read why.
- Honest note: "HIGH" binds today only on the customer-level structuring rule (cash conditions alone add to exactly 70). On the others the points already needed a second kind of evidence.
- Not done: scoring from relations between flagged accounts (a flagged account's payees also flagged) needs the graph work of stage 6C.
- Who decided: Claude, within D-130.

## D-132 - The sealed datasets C and D were scored once with the frozen rules (detector D2)
- Date: 2026-12-06
- Status: Accepted (the owner: "Score C and D once now, then start 6B")
- Note (added 2026-12-06): C and D are used up. They were scored here for D2 and again, for the twelve patterns, in D-138. They are not fresh evaluation data.
- Decision: Score the two sealed datasets once each, on the committed and pushed code (`b834063`, detector `D2-e1c0b818760a`), with no change to any rule before or after.
- Options considered: change the rules again first to win back recall - rejected: it would use up C and D, and the next test would no longer be unseen; never score them - rejected: a held-back test that is never run proves nothing.
- Result (customers right / false alarms / missed; full table in docs/platform/PHASE6_DETECTION_PLAN.md): C, any finding 11 / 118 / 11 (precision 0.085, recall 0.500); C, combined score HIGH 9 / 49 / 13 (0.155, 0.409); D, any finding 15 / 139 / 9 (0.097, 0.625); D, combined score HIGH 13 / 65 / 11 (0.167, 0.542). Fast path held 7 of 73 and 10 of 81 laundering payments, and 146 and 219 other payments of about 118,000. It still equals Gold on every compared fact.
- What it means: the same range as the first dataset and B, a little better; no sign of fitting to the first dataset. Precision is still low (about 1 in 6 in the HIGH queue). 9 stories per dataset make these numbers noisy.
- Trade-off we accept: the sealed sets are spent for D2. Any new rule version needs new sealed datasets, and making them needs the owner's approval for the size.
- Who decided: the owner approved scoring; Claude ran it.

## D-133 - Root-cause analysis of the false alarms and detector D3 (development data only)
- Date: 2026-12-06
- Status: Accepted (the owner: "perform a detailed false-positive root-cause analysis, especially for money mule detection ... Refine the rules using only the development dataset ... After refinement, freeze the rules and evaluate once against the sealed datasets"; two new sealed datasets E and F chosen through the question dialog, because C and D had already been scored once)
- The problem: Detector D2 flagged about 1 customer in 6 correctly in the HIGH queue on the sealed datasets (precision 0.155 and 0.167).
- How the cause was found: a diagnosis program (`detection/evaluation/diagnose.py`) that refuses any dataset whose seed is not on the development list (A and B). For each rule and each combination of signs that fired it, it counts the flagged customers who are in a laundering story of that pattern, in an innocent look-alike, in a story of another pattern, or in none; it prints the middle values of each fact by kind; and for each laundering story it shows how far each rule got on the story's days. Totals only, no ids. C and D were not opened.
- What it showed (A and B together):
  1. Money mule: 73 of the flagged customers (A 37, B 36) were in no story at all. The middle one paid 7 different payees; the laundering mules paid at most 2 payees on 6 to 19 of the 14 to 31 days looked at (about half). The rule listed "few payees" only as a bonus, so an account reached HIGH without it. The two mule stories missed on A were missed because "70% of the money passed on" held on only 5 of 14 and 2 of 18 of their days.
  2. Layering: the ordinary accounts flagged at HIGH sent out far more than they received (the middle one 96,000 dollars out against 15,000 in; a laundering account 85,000 against 91,000). That is spending, not passing money through, but the "share passed on" had no upper bound (values up to 119 times).
  3. Structuring: 14 of the 15 ordinary accounts flagged at HIGH were businesses (shops that deposit cash just under the limit every week); no laundering story was a business.
  4. Structuring look-alikes and some layering look-alikes cannot be told apart with the facts Gold holds: laundering and look-alike have the same deposit counts. Gold has no count of near-limit deposits in a shorter window than 90 days. Not changed: that would be a Gold change and needs approval.
- Changes (detector D3), each tried on A and B before being kept; ordinary customers flagged / laundering customers flagged, A then B:
  - Money mule: payees at most 2 became required: D2 37/1 and 36/3 against 4/1 and 6/2. With the share lowered from 0.7 to 0.5 ("most" is more than half): 6/4 and 7/2. A looser version (3 payees): 12/4 and 18/3, rejected. Chosen: 2 payees and 0.5. Net on A and B: ordinary customers flagged 73 to 13; laundering mule customers 4 to 6 on A and B together (A 1 to 4, B 3 to 2).
  - Layering: money out may be at most 1.5 times money in. At HIGH the ordinary customers fell from 8 to 0 on A and from 10 to 3 on B, with every laundering customer kept. Tried: 2.0 (1 and 3) and 3.0 (3 and 3). 1.5 was chosen as "about what came in".
  - Structuring (account and customer rule): persons only. At HIGH the ordinary customers fell from 6 to 1 on A and from 9 to 0 on B, every laundering customer kept.
- Label-free effect on A: findings 164 to 76, at HIGH 74 to 23, payments held by the fast path 232 to 36; on B: 182 to 81, 84 to 24, 188 to 37. The two paths agree on every compared fact (2,243,126 and 2,221,691).
- Honest limits: the changes were chosen from 6 laundering stories per pattern at most and about 70 ordinary flagged customers per rule; the 0.5, 1.5 and "persons only" values were picked among two or three tried values each. A and B are therefore no longer clean tests. A business that structures cash is no longer caught by the structuring rules until the cash-intensive rule of stage 6B exists (it can judge cash against what the business is expected to handle). Customers who were laundering in another pattern (for example a funnel account) no longer show up as money mules; the funnel rule of 6B is meant to catch them.
- Options rejected: raising limits on the three rules without a reason from the data (arbitrary, and the user asked not to); dropping the money mule rule (loses real recall); tuning on C or D (never opened).
- Final check: two new sealed datasets, E (seed 34000001) and F (seed 35000001), made after the plan was approved and not opened until the rules are frozen, committed and pushed. Each is scored once.
- Who decided: the owner asked for the analysis and the one-time check; Claude chose the changes within it.

## D-134 - Detector D3 scored once on the sealed datasets E and F
- Date: 2026-12-06
- Status: Accepted (the owner: freeze the rules, then evaluate once on sealed data)
- Note (added 2026-12-06): E and F were scored once, for the three original patterns (D3). They are not untouched data and may not be reused as fresh sealed data for stage 6C.
- Decision: The rules of D-133 were committed, tested (1,609 tests passed on a clean copy) and pushed as `3e00c5b`; only then were E and F opened. Each was scored once. No rule changed before or after.
- Result (customers right / false alarms / missed, combined risk score HIGH): E 12 / 11 / 10 (precision 0.522, recall 0.545); F 4 / 15 / 18 (0.210, 0.182); together 16 / 26 / 28 (0.381, 0.364). False-positive rate 0.002. The development datasets A and B: 10 / 12 / 11 (0.455, 0.476) and 4 / 20 / 17 (0.167, 0.191). By pattern, in docs/platform/PHASE6_DETECTION_PLAN.md.
- What it means: precision of the HIGH queue about 2.3 times that of D2 on the earlier sealed pair (0.381 against 0.162), recall lower (0.364 against 0.478). The two sealed sets differ widely (F is much worse than E), so the result is a range. The money mule rule found 3 of 3 stories on E and 1 of 3 on F.
- Trade-off we accept: fewer false alarms cost recall again; a business that structures cash and a mule that pays three or more payees are not caught; E and F are spent for D3, so any further change needs new sealed datasets and the owner's approval for making them.
- Who decided: the owner asked; Claude ran it.

## D-135 - Gold gets the near-limit cash count over 30 and 7 days; existing tables keep everything
- Date: 2026-12-06
- Status: Accepted (the owner, point 3 and 4 of the approval of D3 and stage 6B)
- Decision: Two window totals are added next to the 90-day one, with the same definition: `near_cash_count_30d` and `near_cash_count_7d` in `account_window` and `customer_window`, and `near_threshold_cash_count_30d` and `_7d` in `typology_indicator`. The reason (D-133): 90 days is too long to tell a burst of near-limit deposits from a shop's routine ones.
- Compatible: no existing column, row or definition changes; the feature-set version stays F1 because no existing value changes. A new function `tables.add_missing_columns` adds missing columns to a table made by an earlier build (as nullable columns, with a note why) and leaves rows, columns and rules alone; a test shows a table losing nothing. The stand-in learned `ALTER TABLE ... ADD COLUMNS`. The second calculator (`reference.py`, `reference_b.py`) was taught the new counts, and a hand-worked test checks them on the practice rows.
- Databricks: nothing was run. A new step `gold3` is described in `gold/__init__.py` (the same row counts; 440 described columns instead of 434) so that a later run has its pass marks; the recorded run `gold2` keeps its own numbers, and a test pins both. Running it needs the owner's separate approval.
- Not done: the frozen structuring rules (D3) do not use the new counts: the owner froze D3. Using them is a new rule version and needs new sealed data.
- Who decided: the owner.

## D-136 - Stage 6B: rules for the other nine patterns, and name screening
- Date: 2026-12-06
- Status: Accepted as built (detector D4 = the frozen D3 rules plus the nine patterns)
- Note (added 2026-12-06): the name-based block described below (a confirmed match of a customer's own name) was removed in detector D5; see D-143.
- Decision: Each pattern has its own rules, judged on the slow path from the customer's pattern values at each month end (`gold.typology_indicator`), with the same frame as stage 6A (conditions, points, kinds of evidence, corroboration): FUN-I1 funnel accounts, SHE-I1 shell companies, TRA-I1 trade-based, CAS-I1 cash-intensive businesses, CRY-I1 crypto cycling, REA-I1 real estate, LUX-I1 luxury assets, HAW-I1 hawala, and four sanctions rules (SAN-N1 own name, SAN-O1 an owner's name, SAN-C1 a company the customer pays or is paid by, SAN-I1 money to high-risk countries). Limits were written from the typology notes and the general descriptions, before any scoring of these patterns (first commit `eeef7b6`).
- Name screening (D-122) is a separate step (`detection/screening.py`): it is the only code that reads names, it compares people, companies and outside companies with the made-up list (Jaro-Winkler on cleaned names, also with the words put in order), and saves ids, a score and a kind (`screening_match`). No name is saved; two tests enforce both. A match reaches a customer by their own name, by an owner of their company, or by money to and from a listed outside company. Only a confirmed match of a customer's own name, still on the list, makes the fast path BLOCK; nothing else is blocked.
- The fast path does not judge the nine patterns: they need month-end values that the payment-by-payment memory does not keep. Their findings feed the slow path only (Not built: handing risky customers to the fast path).
- Evidence: payment-based patterns cite their payments; sanctions findings cite the list entries (evidence type WATCHLIST); trade and crypto cite none because the facts are the evidence (invoices and wallet events are not yet linked).
- Options considered: judging them on daily facts like stage 6A - not possible without a large Gold change; one rule per pattern - rejected for sanctions, where the signs are different (name, owner, outside company, money).
- Honest limits: month-end snapshots are 30 days apart, so a pattern that collects in one month and sends in the next (the funnel story in dataset B) is seen in neither; the data holds only the made-up list; the other patterns' innocent look-alikes (clubs, start-ups, wealthy buyers, remittance users) look the same in these facts.
- Who decided: the owner approved the stage; Claude designed it.

## D-137 - Refining the nine patterns on the development datasets only
- Date: 2026-12-06
- Status: Accepted; the rules are frozen and committed before any sealed scoring
- Method: the same as D-133, with the diagnosis program of D-133 extended to all patterns (it still refuses every dataset except A and B): which signs made each rule fire, who was flagged, the values by kind of customer, what each story is made of (counts by kind of part), and how far each rule got on each story's days. Sealed datasets: C and D were scored once for the three old patterns under D2 but never examined for the nine new ones, so they are unseen for these rules; E and F stay preserved as completed benchmarks and are not used.
- What the first version (`eeef7b6`) did on A and B: many ordinary customers flagged by every rule (for example 69 funnel, 90 shell, 195 name matches), and recall missing where the rule asked for the wrong thing.
- Changes, each tried on A and B before being kept (ordinary customers flagged; laundering customers or stories found):
  1. Funnel: at most 2 payees required (a funnel gathers money into one or two places): ordinary 69 to 9 at any level, both laundering customers kept (2 of 6 stories, as before; dataset B's funnel story collects in one month and sends in the next, so no single month end shows both).
  2. Hawala: money-service flow 6,000 instead of 3,000 (ordinary users sit at 3,000 to 4,000; the laundering ones at 7,000 to 25,000): ordinary 128 to 24, stories 6 of 6 kept. 10,000 lost a story on B and was rejected.
  3. Trade: a price at least 1.5 times the usual is required (ordinary companies went up to 1.35 times); ordinary 20 to 0, stories 6 of 6 to 4 of 6. No independent kind of evidence exists for prices, so the guard of D-131 is off for this rule.
  4. Cash-intensive: cash 2.5 times what the company declared instead of 3: stories 2 of 6 to 4 of 6 (more ordinary customers too, 18 to 28).
  5. Crypto: the money must be bought and then sent on to other wallets (the laundering customers bought and sent on almost the same dollars). The version that asked for crypto sold found none; this one found 5 of 6 stories.
  6. Shell companies: few staff required: ordinary 90 to 59, laundering customers all kept.
  7. Real estate and luxury: signs that back up a purchase were re-weighted; "several payers" and "money out within 1.5 times money in" count for little because ordinary buyers show them too; for luxury they are left out (they let 152 and 126 ordinary customers through). A young account was dropped (as common among ordinary buyers). Luxury needs assets 1.5 times three months' expected volume (was 3).
  8. Sanctions: a close name means 0.95 for a customer's own or an owner's name and 0.92 for an outside company (0.88 let 195 ordinary customers through on common names); money to high-risk countries 25,000 (ordinary customers send about 15,000). Screening of owners and outside companies was added because the stories hold listed owners and outside companies, not listed customers (counts by kind of part showed it).
- Options rejected: leaving 0.88 as the name limit (noise); judging only HIGH findings (hides the rest); raising limits for all patterns the same way.
- Honest limits: each choice came from 3 stories per pattern per dataset and a few dozen ordinary customers, one value picked among two or three tried; the dev datasets are no longer clean tests; shell, real estate, luxury, cash-intensive and sanctions still flag many ordinary customers; trade look-alikes are not told apart; no rule was changed after any sealed score.
- Who decided: Claude within the owner's approval of stage 6B.

## D-138 - The nine patterns scored once each on the sealed datasets C and D
- Date: 2026-12-06
- Status: Accepted (point 6 of the owner's approval: evaluate each pattern independently)
- Note (added 2026-12-06): C and D are used up (see D-132). These results were measured with detector D4; detector D5 has not been scored, and it changed only fast-path verdicts.
- Decision: The rules of D-136 and D-137 were committed, tested (1,631 tests passed on a clean copy) and pushed as `912443f`; only then were C and D scored for the nine patterns, once each, and A and B (development) for comparison. E and F were not used. No rule changed before or after.
- Result: per pattern in docs/platform/PHASE6_DETECTION_PLAN.md. Pooled over C and D, any finding: hawala precision 0.217 and recall 0.833; trade-based 0.308 and 0.667; funnel 0.125 and 0.286; crypto 0.095 and 0.500; cash-intensive 0.066 and 0.571; shell 0.066 and 0.875; real estate 0.041 and 0.667; luxury 0.040 and 0.714; sanctions 0.021 and 1.000. All twelve together, combined risk score HIGH: C precision 0.153 and recall 0.463; D 0.126 and 0.434.
- What it means: none of the nine is shown to work well; hawala and trade-based are usable as leads, shell, real estate, luxury and sanctions flag far too many ordinary customers, funnel and crypto miss most stories. Six stories per pattern make every number uncertain. The pattern values are month-end snapshots, so a pattern spread over two months can be missed.
- Not claimed: that all twelve patterns are validated.
- Trade-off we accept: wider coverage (twelve patterns) at the cost of a much larger HIGH queue (138 and 160 false alarms on C and D; D2 on the same datasets had 49 and 65, with three patterns).
- Who decided: the owner asked; Claude ran it.

## D-139 - Stage 6C design, dataset specification, Gold dictionary and roadmap (proposed)
- Date: 2026-12-06
- Status: Proposed. The owner approved the direction with additional requirements and asked for the final design package; implementation and data generation wait for the owner's approval of it.
- What was decided so far (by the owner): add temporal graph intelligence, cross-customer detection, multi-account sequence analysis, historical baselines, de-duplication and case aggregation, evidence-completeness and data-quality scoring, incremental daily processing with state, late-arrival handling and backfills; every finding names its customers, accounts, transactions, relationships, timestamps and reasons; four new datasets (two development, two sealed, 6,000 customers each) with hidden templates; an improved generator; additive Gold; income bands as context, PEP never alone, no raw date of birth; equal typology weights of 1.0 with three separate numbers; typology-specific evidence requirements; a separate escalation policy for an authoritative sanctions match and no blocking on a fuzzy name match; evaluation of all twelve typologies separately without promised targets.
- What the package proposes (not yet approved): docs/platform/PHASE6C_DESIGN.md, PHASE6C_DATASET_SPEC.md, PHASE6C_GOLD_DATA_DICTIONARY.md, PHASE6C_ROADMAP.md.
- Options considered: judging every typology with the same two-family rule (the first draft) - replaced by a requirement per typology; keeping the name-based block of D-136 - rejected because a fuzzy match must never authorise blocking; leaving case aggregation to Phase 7 - offered as an alternative (a decision for the owner); rebuilding all of Gold daily - rejected for bounded look-back processing of affected subjects, with a full rebuild for checking.
- Corrections recorded: the first draft's "about 30 times more rows" estimate was wrong (the existing window tables are sparse); the D-136 name-based block conflicts with the new rule and is to be replaced by a new version, the old behaviour staying as history; the refinement round D-137 used all stories of A and B including the held-back half.
- Trade-off we accept: more tables, state and code, and a longer path before the next sealed result, in exchange for findings that name their proof, for patterns that span accounts and months, and for a fairer test.
- Who decided: the owner (direction and requirements); Claude (the design, for approval).

## D-140 - The owner approved the Stage 6C design package, with conditions; seed, folder and agent arrangements
- Date: 2026-12-06
- Status: Accepted (the owner's approval message of 2026-12-06 and "use your naming and seed proposals"); this replaces the proposed status of D-139.
- Decided by the owner: the four documents are the approved Stage 6C baseline; four new datasets (6C-A and 6C-B for development, 6C-C and 6C-D sealed; 6,000 customers; 12 months; 20 laundering and 40 look-alike scenarios per typology per dataset); a separate independent agent writes the held-out templates; additive data additions with migration, rollback and compatibility tests; income bands as context, PEP never as independent evidence, no age bands, no raw date of birth; case candidates in 6C, separate from confirmed investigations; a fuzzy name match never blocks and the stage 6B name-based block is replaced; local work only, no Databricks, no deploy, no `main`, no Stage 6D without separate approval.
- Arrangements made (Claude's proposals, accepted): dataset names 6C-A to 6C-D; development seeds 61000001 and 62000001; sealed seeds drawn at random into a vault folder outside the repository and never printed, with SHA-256 commitments published in docs/platform/SEALED_COMMITMENTS.md; seeds of earlier datasets can never be reused; the vault hands out a sealed seed only after a freeze manifest is committed and pushed; sealed data is generated after the freeze; the independent agent works in a separate workspace from the specification only, its output goes into the vault and is unread until the final evaluation, and its tool calls are audited afterwards.
- Amendments to the baseline documents: "Amendment 1" appended to each of the four (naming, seeds, folders, agent, blocking wording, case boundary, data additions, migrations, the invoice-feature finding).
- Trade-off we accept: the vault and the agent's isolation rest on procedure and automated checks because this environment cannot sandbox an agent or hide a file from its own operator; the commitments let the owner verify afterwards that the seeds were fixed in advance.
- Who decided: the owner; Claude proposed the arrangements.

## D-141 - Versioned additive migrations
- Date: 2026-12-06
- Status: Accepted, built (aml_platform/migrations).
- Decision: Every table or column stage 6C adds goes through an ordered registry of migrations. A migration creates new tables and adds nullable columns and nothing else. Applying is idempotent; a checksum stops anyone changing a migration after it was applied; only the last applied migration can be rolled back, and only the tables it created are dropped (added columns stay, empty and unread, because an old table cannot safely lose a column); the history in `schema_migration` is append-only.
- Options considered: editing the Gold schema in place (rejected: changes existing definitions); ad hoc `add_missing_columns` calls (kept as the tool, but only inside migrations); a third-party migration tool (rejected: the stand-in and Databricks both need the same small, testable logic).
- Evidence: tests/test_platform_migrations.py (9 tests): applying once, no existing Gold table changes by a row or a column, a changed migration is refused, only the last is rolled back, rollback drops only its own tables, the frozen rules find identical findings before and after.
- Not done: nothing is applied in Databricks.
- Scope of the evidence (clarified 2026-12-06): the nine tests run on the local SQLite stand-in with the small practice Gold only. They were not run on Databricks (Delta) or on a full-size Gold, and no detection run uses the migrations yet.
- Who decided: Claude within the owner's approval of versioned migrations.
- Update (2026-12-12, D-167; the lines above are left as written): the owner approved one exception to "added columns stay": rolling back migration M004, and no other, removes exactly the columns M004 added. The framework refuses the same for every other migration. The general rule above is unchanged.

## D-142 - The finding contract, processing state, and the stage 6C practice world
- Date: 2026-12-06
- Status: Accepted, built (migrations M001 and M002; detection/contract.py, processing.py, practice6c.py).
- Decision: A finding must name a primary subject, customers or accounts, at least one cited record that the bank had recorded by the detection day, at least one reason (signal, kind of evidence, bundle, strength, points counted and not counted, the base facts read), and timestamps; shell-company findings must also cite a relationship. An incomplete finding is refused before anything is written. A case candidate has no owner, review status or decision; detection never writes to the investigation-case tables. Processing state is append-only; the watermark moves only when a run succeeds; a late payment (recorded more than a day after it happened) is LATE within a 30-day horizon (proposed, to be measured) and a BACKFILL beyond it, never dropped. A small practice world holds hand-worked answers (late arrivals, a reversal, a ring sharing a device and a destination, ownership chains and a circle, a crypto chain with a mixer, invoices with partial shipment, a third-party payer, overpayment, a duplicate and a below-range price); Gold's existing values match the hand-worked ones.
- Evidence: tests/test_platform_contract.py (21), test_platform_processing.py (10), test_platform_practice6c.py (8).
- Scope of the evidence (clarified 2026-12-06): these tests run on the local SQLite stand-in only. The contract and the processing state are tested but not yet called by any detection run.
- Who decided: Claude within D-139 and D-140.

## D-143 - A fuzzy name match never blocks; the stage 6B name-based block is replaced (detector D5)
- Date: 2026-12-06
- Status: Accepted, built in step 6C-1 (moved forward from 6C-5 because it corrected a rule violation).
- Decision: Automatic blocking needs an authoritative identifier match under policy SBP-1 (docs/platform/SANCTIONS_BLOCKING_POLICY.md). The fast path accepts only a `BlockList`, which can be built only from `AuthoritativeMatch` records (list entry, party, kind of identifier, days in force); a set of ids, a score or a name comparison is refused by type. A block records the policy version, entry, party, identifier kind, payment and day. A reviewer's decision follows the compliance workflow and is not an automatic block. The data holds no identifiers yet, so no automatic block can come from the list until step 6C-2 adds them; that is intended.
- What was removed: `Links.confirmed_customers` and the blocking on a name closeness of 0.97 (D-136). Test removed with it: `test_only_a_confirmed_watch_list_match_is_blocked...`, replaced by tests that state the new rule; `test_a_confirmed_name_blocks_the_payments_of_that_customer_on_the_fast_path` replaced by `test_a_close_or_identical_name_never_blocks_but_an_identifier_match_does`; the joint-holder test now uses an identifier match.
- Regression tests (tests/test_platform_detection.py): a block list and the engine refuse names, scores and ids that are not identifier matches (TypeError); an identifier kind that is a name (NAME, ALIAS, FUZZY_NAME, SIMILARITY) is refused (ValueError); a party is blocked only on the days the entry was in force; nothing that compares names appears in the blocking code; on the practice world, a reordered, an exact and a close name never block, an identifier match does (customer, company and outside party), a token of the wrong kind does not, an entry taken off the list does not.
- Effect measured: with the new code the slow-path findings on development datasets A and B are identical to the recorded D4 runs (711 and 679 findings, same payments); the fast path differs only on the 29 and 12 payments that D4 had blocked on names (now held or allowed); the two paths still agree on every compared fact (2,243,126 and 2,221,691).
- Options considered: keeping the block for an exact name (rejected: an identical name is still a name); blocking on a reviewer confirmation (rejected: that is a human decision for the workflow); removing blocking altogether (rejected: authoritative matches need an automatic path).
- Who decided: the owner (the rule); Claude (the build).

## D-144 - Generator and data-model versioning for stage 6C: profiles, a tag, a lock
- Date: 2026-12-06
- Status: Accepted as a design by the owner; step 0A done (the tag exists); step 1 done (the DM2 design and the pinned DM1 view); step 2 done (the `c6` profile, generator version 0.2.0, the manifest and the lock); step 3 done (Bronze and Silver under DM2, D-148); step 4 done (vocabulary, interpreter, development templates, signatures, capacity, D-149); step 5 done and accepted (the templates in the c6 data, D-150, D-151); step 6 done (late arrival, D-152).
- Decision: The existing generator gets versioned profiles instead of a second copy of the package. The original (generator `0.1.0`, data model `DM1`, default profile) is preserved; Stage 6C adds generator `0.2.0`, data model `DM2` and profile `c6`, with development datasets `c6_a` and `c6_b` and sealed datasets `6C-C` and `6C-D`. The exact baseline is the Git tag `gen-v0.1.0-pilot` (annotated, at commit `5b1440e598b69e7113469b222c23480590f4db46`), whose message records the fingerprints, the DM1 hashes, the environment and the measured test result. Both original dataset fingerprints stay as permanent tests. DM1 output must stay fingerprint-identical and its table column lists unchanged; the default profile keeps writing `0.1.0` into the answer key (C-071). Each dataset gets a manifest (generator version, Git commit, data-model version, profile, seed, configuration hash, dependency versions, a checksum per output file) and a lock that refuses a changed code identity, a changed configuration, a missing file or a changed checksum. Only a clean commit can be locked; a sealed dataset's manifest holds the commitment id, never the seed.
- Options considered: copying the whole generator into a `generator_v2` package (rejected: duplicates about 4,900 lines of generator and scenario code and the data model would still need a DM1 and a DM2 view; kept as the fallback); raising the global version number (rejected: C-071); resuming old folders with new code (rejected: the generator already refuses it).
- Trade-off we accept: one code base carries two behaviours, so the pinned fingerprints and the DM1 view hash must be tested at every step.
- Step 2 (2026-12-06), what was built: `GeneratorConfig` gains `profile` (default `v1`, left out of the saved settings while default, so every earlier recipe's configuration hash and run identity stay exactly as they were) and a `data_model` property (`c6` gives DM2); `version_for(cfg)` gives 0.1.0 for the default profile and 0.2.0 for `c6` and is what the answer key and the run identity now record (C-071); recipes `c6-dev` (normal-half sizes, seed 61000001; 6C-B uses `--seed 62000001`) and `c6-dry` (half-part sizes, seed 60000001), with PROVISIONAL sizes that steps 4 and 9 will settle; under `c6` the generator writes the DM2 columns empty and the four DM2-only tables with no rows (the DM2 content arrives in steps 4 to 6); `aml_platform/generator/manifest.py` writes a manifest (version, model, profile, commit, seed or the vault's commitment id, configuration hash, code fingerprint, Python and pyarrow versions, dataset fingerprint, a SHA-256 for every data file; no time, so it is reproducible) and a lock; a locked dataset is read-only, refused by `generate` and `accept_parts` whatever the settings, and `verify` reports changed code identity, changed settings, missing, modified and unlisted files, a changed manifest and a changed run identity; only a clean, known commit can be locked and a lock is never replaced. Options considered: refusing only when the code or settings differ (rejected: a locked dataset that is quietly resumed or extended is still a change); locking v1 and c6 differently (rejected: one mechanism). Tests: `tests/test_platform_generator_versions.py` (32). One step-1 test was changed, with the same test id: `test_nothing_outside_the_model_reader_asks_for_dm2_yet` was a scoping guard written in step 1 that said step 2 would use DM2; it now allows exactly one user, `generator/config.py` (the profile-to-model mapping), and still forbids Bronze, Silver, Gold, the quality checks and the cloud code until step 3. No pinned fingerprint, hash or baseline test was changed. Full suite on a clean copy of the final step-2 commit `59a4f6d`: 1,742 passed, 0 skipped, 0 failed; 54 test ids added since the baseline, 0 removed (docs/platform/TEST_BASELINE.md).
- Step 1 (2026-12-06), what was built: `docs/design/model_spec.py` keeps every DM1 table definition untouched and adds a DM2 section: eight optional columns on three existing tables (`silver.watchlist_entry`: identifier_type, identifier_token, alias_group_id, program_code, program_name; `silver.business`: registration_id_token; `eval.scenario_record`: arrived_late, late_days) and four new tables (`silver.watchlist_alias`, `silver.commodity_price_history`, `eval.scenario_template`, `eval.scenario_link`): 4 tables and 31 columns in all, 2 new Bronze feeds. `build_model(version)` and `aml_platform/model.py` take a version and default to DM1, so every existing caller gets exactly what it always got. The raw identifier travels in the feed columns `identifier_value` and `registration_identifier`; Silver will keep only a token. A shared entity can be a company, outside party, device or wallet, never a customer or account. DM2 is read by nothing yet (a test enforces it); the generator, Bronze and Silver start using it in steps 2 and 3. Tests: `tests/test_platform_versions.py` and the frozen structure `tests/dm1_baseline.json`. The DM1 view hash, the DM1 full-model hash and the three DM1 documents are byte-for-byte the baseline's. Full suite on a clean copy of the step-1 commit `ad61d80`: 1,710 passed, 0 skipped, 0 failed; 22 test ids added, 0 removed (docs/platform/TEST_BASELINE.md).
- Evidence (step 0A, measured on a clean copy of the baseline commit): 1,688 passed, 0 failed, 0 skipped, 1 warning from a third-party package; code fingerprint `57dd3d3444157ba5`; DM1 view hash `c5eec662...9ef9`; details in docs/platform/GENERATOR_VERSIONS.md and TEST_BASELINE.md.
- Who decided: the owner (the direction and the tag); Claude (the details).

## D-145 - Independent writer and reviewer for the held-out templates; the drafts are withdrawn
- Date: 2026-12-06
- Status: Accepted as a design; nothing built; no agent has been started.
- Decision: A separate writer agent writes templates 5 and 6 and look-alike families 6 and 7 as declarative data files in a fixed vocabulary, which a generator-side interpreter turns into data. A second, separate reviewer agent session judges overlap with the development templates. Neither sees the detection rules, thresholds, answer keys, development results or sealed seeds, and the reviewer does not disclose held-out content to the development author. The development author's one-line drafts of templates 5 and 6 and families 6 and 7 in PHASE6C_DATASET_SPEC.md are withdrawn: they are not held-out templates, because the development author wrote them and the repository is public. Their text is kept as history, they are never generated, and the writer never receives them. The scenario signature and template metadata live only in the answer-key tables and never enter production detection inputs or Gold features.
- What is enforced: only code and tests that exist or are planned for later steps (see PHASE6C_ACCESS_CONTROL.md, which separates technical controls from procedural ones). The separation of the agents is procedural, not technical isolation: this environment cannot restrict file access at the operating-system level.
- Options considered: the same author writes the held-out templates (rejected: not truly unseen); the owner judges overlap (the owner chose a second agent); a template format that is Python code (rejected: a data format needs no knowledge of the generator).
- Who decided: the owner.

## D-146 - Evaluation margins, the leakage protocol and the test baseline for stage 6C-2
- Date: 2026-12-06
- Status: Accepted by the owner; nothing built yet (steps 7 and 9).
- Decision: Margins are fixed before any dry-run and changed only by a new recorded decision. Payments per customer, ordinary versus scenario customers: mean within 10%, median within 10%, p90 within 15%, p99 within 25%, each with a 95% bootstrap range. Posting-delay mixture within 3 points of 85% same day, 12% in 1 to 3 days, 3% in 4 to 15 days. Referential integrity: zero violations. Exact search for scenario ids, template codes, planted labels and generator-version strings in any production column or value: zero tolerance. Payment count, start day and posting delay are tested as realism and distribution checks, not as metadata. The AUC leakage test uses only non-behavioural clues (customer type, customer-id and account-id format, row position, customer-id numeric rank), in two comparisons (scenario versus ordinary customers; laundering versus look-alike customers). Customers are grouped (a scenario plus everything sharing a device, address, household, owner, company group or declared link) so that no group is in both training and test parts; 20 fixed 70/30 splits (seeds 1 to 20); at least 10 of each class in every test part (otherwise the split is reported as not evaluable, and more than 2 of 20 not evaluable makes the result inconclusive); the model is frozen and learned on training data only; the number of groups, the largest group and the groups per split are reported with class balance, AUC and a bootstrap interval; the limit is a mean held-out AUC of 0.60 and never changes. If it is exceeded the step stops for investigation: the threshold is not tuned and no clue is removed to force a pass. The existing rank-AUC function is verified for ties, class imbalance and edge cases in step 7.
- Test baseline: the measured full run of commit `5b1440e` is the authority (1,688 passed, 0 skipped). Every step reports the test ids added and removed against it, new or changed skips, and the pre-existing test files edited; a count alone is never treated as proof of coverage.
- Who decided: the owner (the margins and protocol); Claude (the proposal).

## D-147 - A cap on cross-typology sharing in the 6C datasets
- Date: 2026-12-06
- Status: Accepted by the owner; nothing built yet (steps 4, 5 and 9).
- Decision: A customer still takes part in at most one scenario. Outside entities (counterparties, wallets, devices, addresses, directors, companies) may be shared on purpose, but no more than 10% of the 720 scenarios of a dataset (72) may take part in intentional cross-typology sharing; a scenario on either side of a link counts. Links are recorded only in the answer-key table `scenario_link`, every referenced entity is validated, and the report names the affected scenarios, shared entities, entity types and connected typologies. This is a stated exception to the independence rule of the dataset specification.
- Not measured yet: how many customers the 720 scenarios need; the capacity worksheet (step 4) computes it before the dry-run.
- Who decided: the owner.

## D-148 - Bronze and Silver under data model DM2; listed identifiers are tokenised by their type
- Date: 2026-12-06
- Status: Accepted by the owner (stage 6C-2 step 3); built and tested on the local stand-in only. Nothing is provisioned in Databricks and no migration was made.
- Decision: The data model travels in the `Places` of Bronze and of Silver (`data_model`, default `DM1`), so every existing call, name and result is unchanged. The Bronze contract (feeds, required values, keys, links), the Bronze tables, the loader and its checks, the release list, the Silver contract (units, tables, decimals, descriptions), its tables, load, checks and value comparison all take the data model from there. A release list made for DM2 says so (`"data_model": "DM2"`); a DM1 list does not, so every DM1 release is byte-for-byte as before; a DM2 list is refused by a DM1 load and the reverse. A listed identifier is protected in the token domain of its TYPE: `NATIONAL_ID` gives the domain `national_id` (the same as a customer's national identity number) and `COMPANY_REGISTRATION` gives `registration_identifier` (the same as a company's registration number), so equal identifiers of one type give equal tokens across tables and the two types never share a domain; a missing or unknown type gives no token and the row goes to the quarantine (new rule `TOKEN_DOMAIN:identifier_token`, besides the table's own CHECK rules), so an identifier is never silently dropped. The value comparison files the list's tokens under the same two domains as the customers' and the companies' tokens, so the one-to-one check covers all of them together. The raw identifier stays in the input files and Bronze (restricted); Silver, Gold, detection, logs and results hold tokens only (docs/platform/IDENTIFIER_PRIVACY.md). Evaluation-only tables are in no Bronze or Silver contract and no landing folder.
- Options considered: a global "active data model" switch (rejected: hidden state that a test could leave set); separate DM2 copies of the Bronze and Silver modules (rejected: duplicated code); one token domain for every identifier (rejected: a person's number could equal a company's); the raw column name `identifier_value` as the domain (rejected: it would stop a listed number from matching the same number on a customer, which is what the blocking policy joins on).
- Trade-off we accept: the DM2 data are checked through the library functions in tests, not through the Databricks job steps, whose fixed row totals are DM1's; the Databricks tables for DM2 are a later, separately approved step. The generator's c6 data hold the new columns empty, so the identifier tests add a few made-up Bronze rows.
- Compatibility: every existing Bronze and Silver test passed unchanged. One existing test replaces `_feed_of` with a one-argument function, so DM1 keeps calling it with one argument. Tests: `tests/test_platform_c6_contracts.py` (25). Full suite on a clean copy of the step-3 commit `b87e472`: 1,767 passed, 0 skipped, 0 failed; 79 test ids added since the baseline, 0 removed (docs/platform/TEST_BASELINE.md).
- Who decided: the owner (the approval of step 3 and the identifier privacy requirements); Claude (the build).

## D-149 - Scenario vocabulary, interpreter, development templates, signatures and capacity worksheet (stage 6C-2 step 4)
- Date: 2026-12-06
- Status: Accepted by the owner (step 4 only); built and tested on this computer. No dataset was made, no sealed template exists, no agent was started.
- Decision: A scenario is described as data, not as code. `aml_platform/generator/c6/` holds: a controlled vocabulary (`vocabulary.py`, documented in `docs/platform/C6_TEMPLATE_VOCABULARY.md`) that refuses unknown words, detection words (`threshold`, `detect`, `alert`, `score`, `rule`, `label`, `answer`, `verdict`, `sar`) and numbers outside the allowed forms; the definitions of the 12 typologies, kept in `typologies.json` apart from any generator code; an interpreter (`interpreter.py`) that plays a template payment by payment through the generator's existing ledger using the scenario's own seeded random numbers, so the same template, seed and world give the same payments; 108 development files in `templates_dev/` (templates T1 to T4 and look-alike families L1 to L5 for each of the 12 typologies; the withdrawn drafts of templates 5 and 6 and families 6 and 7 are not used); an evaluation-only signature (`signature.py`: coarse controlled words, compared only as a count and a level); and the capacity worksheet (`capacity.py`, `docs/platform/PHASE6C_CAPACITY_WORKSHEET.md`).
- Each template promises what its story must contain (`expect`: payment counts, amounts, spans, accounts, counterparties, invoices, shipments, crypto events, list entries) and the interpreter checks the promise after every run; the evidence each typology must leave is checked against its definition. A story that cannot be told with the vocabulary stops and is reported instead of being invented.
- The signature and the template id go only into the evaluation table `scenario_template`. No detection, Gold, Silver, Bronze, quality or cloud code imports the c6 package, and the batch writer does not call the interpreter yet (a test checks both): the templates are not wired into any dataset until step 5.
- Capacity (development seeds 61000001 and 62000001 only; a sealed or other seed is refused): the plan of 720 scenarios (240 laundering over templates 1 to 4, 480 look-alike over families 1 to 5) needs 870 fewest, about 913 on average and 956 most of the 6,000 customers, about 15%. At the provisional 5% of companies, 29 scenarios (seed 61000001) and 27 (seed 62000001) found no suitable company customer (shell-like company, trader, cash business): companies are the scarce kind, 12 per batch of 250. With 7.5% (seed 62000001) or 10% (seed 61000001) of companies every scenario is placed. This is a finding for the owner at gate G2; the recipe was not changed. The 72-scenario sharing cap is respected by the plan (423 scenarios have a shareable outside entity, far more than 72, so the cap is the limit, not the supply).
- Options considered: templates as Python code (rejected: D-145, a data format needs no knowledge of the generator); a free-form story language (rejected: cannot be checked); changing the share of companies now (rejected: step 4 measures, the owner decides at G2); making artificial examples where a typology did not fit (rejected by the owner).
- Limits (stated, not hidden): offsets are limited to 58 days, so the ramp-up of the cash-intensive business is about 7 to 8 weeks; third parties paying a seller directly (luxury purchase) is shown as third parties paying the buyer who pays the seller; sanctions identifier matches are for individuals only (company registration identifiers are not generated until step 5); aliases and identifiers are made by the interpreter but not yet written into batches or landing files (step 5); the worksheet places customers only and does not test that 720 scenarios' activity fits the period together.
- Measured: full suite on a clean copy of commit `59582ac`: 1,958 passed, 0 skipped, 0 failed, 1 third-party warning, 53 min 58 s; 191 test ids added in this step, 0 removed (docs/platform/TEST_BASELINE.md).
- Tests: `tests/test_platform_c6_vocabulary.py`, `tests/test_platform_c6_templates.py` (every template at three difficulties, determinism, hand-checked first-template sequences for all 12 typologies, evaluation-only isolation) and `tests/test_platform_c6_capacity.py`.
- Who decided: the owner (the step and the safeguards); Claude (the build).

## D-150 - Gate G2 design decisions and stage 6C-2 step 5: the templates inside the c6 data
- Date: 2026-12-06
- Status: Approved by the owner (the seven G2 decisions, with step 5); built and tested on this computer. The answer leak found afterwards (C-077) and the related-customers failure (C-078) are fixed (D-151); the pooled payment margin is open. No development dataset (c6-dev) was written to disk; the small dry-run dataset was written to temporary folders for checking. Nothing ran in Databricks, no sealed content was read and no agent was started.
- Owner's decisions: 12.5% companies; suitable stories re-expressed with self-employed individuals and outside group companies, entity types kept legally right, SHELL T3 keeps its three company customers; 180 days of history plus 365 monitored days (c6 only) with continuous onboarding and new-account stories that match account opening; at most 72 intentionally shared scenarios, ordinary hubs allowed, k = 3 ordinary users (report k = 5 too), no uncontrolled incidental sharing; the pooled payment margin of D-146 stays (type-by-type comparisons are added, not substituted; volume is not raised to force a pass); stories up to 180 days, "slow" means at least 60; D-146's leakage test unchanged.
- Population (c6 only; every DM1 recipe is byte for byte as before): exactly 12.5% companies (31 or 32 per 250); 30% of customers join between shortly before the period and 45 days before its end, 45% of those in one of six campaign weeks per group; ordinary activity is weighted by the time an account has been open, so a newcomer does not squeeze a year of payments into a few weeks; a list of outside parties with more of the specialised kinds (`party_mix` "c6", 164 per batch).
- Recipes: `c6-dev` is 545 days, 12.5% companies and 121,120 payments per part of 2,000 customers. The count keeps the normal recipe's payments per month (D-080); the same 40,000 over 545 days would have cut every account's activity to a third. It is a consequence of the period, not a change made to pass a check. `c6-dry` keeps its 500 customers and 5,000 payments (it tries the machinery and says nothing about volumes) and holds each of the 108 templates once. A new setting `scenario_plan` ("full" or "templates") is left out of the saved settings when empty, so no earlier recipe's hash changes.
- Assignment (`generator/c6/plan.py`): per part, 240 scenarios (per typology 20; over three parts 20 laundering and 40 look-alike), rarest kind of customer first, batches filled evenly (30 each). The part number alone fixes the split (7, 7 and 6 laundering stories), so a part never depends on how many parts exist (D-074). The start day is chosen to fit the story's length; a story about new accounts starts 3 to 30 days after the newest member's account opened; every other story uses accounts at least 30 days old. A scenario that finds no customers stops generation.
- Playing (`generator/c6/plant.py`): each template's promises are checked as it is written; a broken promise stops generation. The template id, signature and links go only to the evaluation tables `scenario_template` and `scenario_link`.
- Sharing (`generator/c6/sharing.py`, `quality/sharing.py`): a specialised party and a party made for a story serve one typology per batch; busy parties stay open. Links are planned only on companies, devices, wallets, new parties and specialised parties, and a linked party belongs to its two scenarios alone. An audit classes every shared entity as intentional, ordinary or incidental.
- DM2 content: every company has a registration number (its own random stream); list entries carry a made-up programme; about 40% of the ordinary entries carry identifiers and about 30% aliases, so neither marks a planted entry; a story's identifier is the customer's own (person or company).
- Templates changed: CASH_INTENSIVE T3, L1, L3, L5 and STRUCTURING L4 are self-employed individuals (new word `sole_trader`); SHELL T4 and L5 have one customer company, the sister company banking elsewhere; SANCTIONS T2, L3 and L5 are individuals; CASH_INTENSIVE T2 and L2 run about four months, L5 about two and a half, FUNNEL T4 about three (every "slow" story is now at least 60 days).
- Checker: c6 data are loaded and checked under DM2 (every new link and CHECK rule), plus rules for the link cap, linked entities, new-account ages and incidental sharing. The first generator's evidence rules describe its own stories and are not applied to c6.
- Version: generator 0.2.0 is unchanged: no locked c6 dataset and no published c6 manifest existed. The template files are now part of the code fingerprint, so a changed template can never resume or extend a folder made with another.
- Measured on development seeds 61000001 and 62000001 (full population, not the grouped test of step 7): all 720 scenarios placed on both; customer type alone gives 0.572 (scenario against ordinary) and 0.515 and 0.517 (laundering against look-alike), limit 0.60; new accounts 3 to 59 days old at their story's start; 16.7% of customers join during the monitored year; links 29 and 25 pairs (58 and 50 scenarios, at most 72); on six batches of seed A, 94 entities shared across typologies, 8 intentional, 86 ordinary, 0 incidental at k = 3 and at k = 5.
- Not met, reported and left as it is: on one part (8 batches), payments per customer of scenario customers against ordinary ones differ by +23% in the mean and +34% in the median (pooled), against the 10% margin of D-146. Individuals +4% and +17%, companies +28% and +41%. Even without the stories' own payments the pooled difference is +11% and +15%: scenario customers are more often companies, and those companies are the busy kinds (cash businesses and traders). The formal check with confidence intervals is step 7.
- Options considered: dealing scenarios at random (rejected: step 4 showed it fails); raising the payment count until the margin passes (refused by the owner); sharing nothing between typologies (rejected: ordinary relationships must stay); linking exchanges and shops (rejected: many customers use them, so a link there means nothing).
- Limits: price history (DM2) is still empty (not in step 5's list); late arrival is step 6; past cases still fall on days 35 to 60 of the history; 22 of 46 scenario wallets and every scenario-made parent company are used by no ordinary customer (a possible clue for step 7).
- Tests: full suite on a clean copy of commit `90665ee`: 2,012 passed, 0 failed, 0 skipped, 1 third-party warning, 55 min 3 s; 54 new tests; 4 tests renamed because they asserted the placeholder state (docs/platform/TEST_BASELINE.md).
- Who decided: the owner (the seven decisions); Claude (the build, the c6 payment count and the party list).

## D-151 - Step 5 remediation: amounts, look-alike expectation, invoice rule, related customers
- Date: 2026-12-06
- Status: Approved by the owner (items A, B and C, then "keep related customers apart"); built, tested and run on both complete development datasets on this computer. Step 6 not started.
- A, amounts: every scenario amount is now shown as ordinary payments are (`background.ROUND_SHARE`: cents, except 7% round to the nearest ten); an invoice is paid for what it says. HAWALA L2's savings circle agrees one amount per circle (new form `agreed`) instead of exactly 300 in every circle. Rejected: rounding only the whole-number ranges (shares of earlier amounts would then never be round).
- B, payments per customer: no change made; the failure stays open for step 7 with its limits unchanged.
- C, look-alikes: the hint test expects 2 per laundering story for c6 and still 5 for the first generator (`leakage.LOOK_ALIKES_NEEDED`). The small dry run (every template once, 1.25) still misses it, informationally.
- Invoice rule: the first generator's rule is restored word for word; c6 (DM2) uses its own replacement (`checks.C6_QUERIES`).
- Related customers (the owner chose to keep them apart): customers connected by any chain of shared device, network address, account, street address, owner or parent company, or owning another's company, only play stories of one typology (`generator/c6/sharing.relatives`). When a seeded draw leaves a scenario without customers the next is tried (`plan.PLACE_ATTEMPTS`); the first is used whenever it works. The checker rebuilds the ties from the data with its own code and adds the rule `related_customers_play_one_typology`; devices and companies shared by a planned link are the recorded exception.
- Options considered: direct ties only (placed everything on the first draw, but a chain A-B-C could then join two typologies, so not what "connected" means); chains with a single draw (the dry run could not place two trade stories); ordering placement by typology (placed fewer); counting family ties as ordinary background (rejected by the owner); removing ties (forbidden).
- Effect: both development datasets place all 720 on the first draw; the dry run uses its third; 640 and 662 of 720 scenarios have other customers than before.
- Evidence: both complete datasets pass 462 of 462 rules and 36 of 36 hint tests; numbers in docs/platform/PHASE6C_STEP5_REPORT.md.
- Tests: full suite on a clean copy of commit `e5ef4b2`: 2,031 passed, 0 failed, 0 skipped, 1 third-party warning, 26 min 4 s; 19 new, none removed. The first run, on `4583b47`, failed one guard test (C-079).
- Who decided: the owner (A, B, C and the related-customers option); Claude (chains rather than direct ties, the retries).

## D-152 - Late-arriving transactions: posting delays, slow feeds, a cut-off release and a feed catch-up (stage 6C-2 step 6)
- Date: 2026-12-07
- Status: Approved by the owner (step 6 and the cut-off design); built and tested on this computer; waiting for approval before step 7. Nothing ran in Databricks; no sealed content was read; no agent was started.
- Conflict found before building: specification 7.3 says a late payment "appears in a later part (release)", but a part is a group of customers over the whole period (D-074), so most late payments have no later release to move to. Options put to the owner: a cut-off release (chosen), monthly releases by recorded date (a much larger change to writer, loader, locks and checker), or recorded dates only (no backfill release).
- Decision (c6 only): `posted_ts` follows 85 / 12 / 3% (same day, 1-3, 4-15 days; D-146, within 3 points), weekend and holiday events delayed twice as often, late records on business days; about 2% of outside parties sit behind two slow feeds (always 2-5 days late), whose share is taken out of the ordinary draws; the cut-off is the period's last day; what is not recorded by then goes to `late-0000.parquet` beside the ordinary file, with the crypto records that point at it; a late-connected feed (about 2% of parties) sends its last 60 days of incoming payments at once the day after the cut-off, holding back only payments nothing else points to. `release.publish(..., late=True)` publishes `late-part=NNNN.json` after the part lists; the lists of parts are never changed.
- Draws come from their own random stream per payment or party, so every amount, story and date of event is as in step 5 (checked file by file on both development datasets).
- Evidence: both complete development datasets pass 467 of 467 rules and 36 of 36 hint tests; mixtures 84.84/12.06/3.10 and 85.16/11.87/2.98%; scenario payments are delayed as often as others; docs/platform/PHASE6C_STEP6_REPORT.md.
- Options considered for the cap on posting at the period end: keep capping at the last day (rejected: it would pile records on one day and nothing would ever arrive later).
- Limits: time-of-day and day-of-week rhythm (spec 7.3) and the start-day items of spec 7.2 are not built; late processing in detection is later work.
- Tests: full suite on a clean copy of commit `90d90d5`: 2,068 passed, 0 failed, 0 skipped, 1 third-party warning, 27 min 47 s; 37 new, none removed.
- Who decided: the owner (step 6 and the design); Claude (the details and constants).

## D-153 - Statistical validation, the bank's calendar, price history and unfinished stories (stage 6C-2 step 7)
- Date: 2026-12-07
- Status: Built and measured on this computer; waiting for the owner's approval before step 8. Nothing ran in Databricks; no sealed content was read; no agent was started.
- Pooled payments per customer: **FAIL, reported as failed** (mean +34.1% and +29.7%, median +34.6% and +30.0% against 10%). Options put to the owner: report it as failed (chosen), change the data design (more companies among ordinary customers, or fewer in stories), or change the limit. Trade-off: the known clue "story customers are busier" stays in the data and must be remembered when reading any detection score.
- Statistics are printed by a separate program (`aml_platform/quality/validation.py`), not by the data checker, so a failed margin is visible without blocking the data. PASS means the whole 95% range is inside the limit, FAIL that it is wholly outside, else INCONCLUSIVE (Claude's reading of D-146).
- Calendar (c6 only, `generator/rhythm.py`): pay from day 24, bills on days 1-10, transfers and cheques mostly on working days, cash 9-17, some personal ACH and card payments in the evening. Only when, never how many or how much. Stories follow the same rules (C-082).
- Unfinished stories: about 10% run past the end of the data and are cut there. Options: add unfinished stories only (chosen), also add early starts (not needed: 180 days of history come first), or neither.
- Price history (`generator/prices.py`): one made-up range per goods type and month with a drift and one or two sudden moves; invoices are priced from their own day. Gold does not use it yet.
- Wallets: a story uses the customer's own wallet and ordinary payments may use any wallet of a customer, so story wallets are no longer unused otherwise (13 of 86 and 12 of 85 still are).
- A template's `span_days` promise is measured on the designed days: the calendar may move a payment a few days. Options: widen each template's range (many files, and hides the reason), or do not move first and last payments (leaves the clue of C-082).
- c6 dry run: 10,000 payments instead of 5,000 (C-083).
- Late data: how findings should be reassessed is written down (docs/platform/PHASE6C_C6_PIPELINE_ASSESSMENT.md) and **not implemented**.
- Evidence: both development datasets pass 474 of 474 rules, 4 of 4 separation checks and 36 of 36 hint tests; the DM1 fingerprints match their pins; docs/platform/PHASE6C_STEP7_REPORT.md.
- Tests: full suite on a clean copy of commit `a6e2d82`: 2,108 passed, 0 failed, 0 skipped, 1 third-party warning, 63 min 34 s; 40 new, none removed.
- Who decided: the owner (step 7, the two choices above); Claude (the calendar and price constants, the verdict reading).
- Accepted by the owner on 2026-12-07, with the pooled payment failure left open.

## D-154 - Workspaces, instructions and tools for the held-out writer and reviewer (stage 6C-2 step 8)
- Date: 2026-12-07
- Status: Approved by the owner (step 8 only); built and tested on this computer; waiting for approval before step 9. No writer or reviewer session was started, no held-out template exists, the vault was not opened.
- Sessions are started by the owner as separate Claude Code sessions in their own folders, with `--restricted`, `--strict-mcp-config`, `--disable-slash-commands` and the tools Read, Write, Edit, Glob, Grep only. Options considered: helpers started from the development session (rejected: they receive the project's instructions and memory, C-085); settings-file deny rules (rejected: `--restricted` is simpler and also ignores the owner's allow rules, one of which runs Python without asking); letting the writer run the checker (rejected: any command can read any file, so the owner runs it).
- The sessions cannot run anything, so the check, seal, review and audit tools are run for them and print counts, verdicts, hashes and paths only (`aml_platform/heldout/`).
- Folders `AML_heldout_writer`, `AML_heldout_reviewer` and `AML_heldout_canary` sit next to the project, like the vault.
- The public typology notes are copied without the project's detector sections, detector names and the range its first detector used; the public legal cash limit stays.
- Trade-off we accept: two manual commands per round for the owner, and the restriction is the program's own and not verified, so each session starts with a boundary test and is audited afterwards.
- Evidence: tests/test_platform_heldout.py; docs/platform/PHASE6C_STEP8_REPORT.md.
- Tests: full suite on a clean copy of commit `9c6d1d1`: 2,166 passed, 0 failed, 0 skipped, 1 third-party warning; 58 new, none removed.
- Who decided: the owner (the step and its conditions); Claude (the design details).

## D-155 - The restrictions are tested with a stand-in for the model service; sessions run without a conversation window
- Date: 2026-12-07
- Status: Built; the owner asked that the restrictions be verified, not only described, without starting a writer or reviewer session.
- Decision: `python -m aml_platform.heldout probe` points the installed program at a local stand-in that asks for forbidden things, and judges the program's output and the file system, with a control run without the restriction that must get out. `preflight` is one tiny signed-in run (the owner only) for what a stand-in cannot show. Sessions run with `-p`, the tested mode, with the instructions passed explicitly (C-086).
- Options considered: trusting the program's help text (rejected by the owner's instruction); a real model asked to try to get out (rejected: costs an account, may not try, and judges by what the model says); only the boundary test inside the real session (kept, but it happens too late to be the only check).
- Trade-off we accept: the writer cannot be talked to in a window; it is run, checked, and run again with `--again`.
- Evidence: version 2.1.335: 10 of 10 checks pass; without the restriction the outside file was read and written; docs/platform/PHASE6C_STEP8_REPORT.md.
- Not verified: account connectors in a signed-in run; other versions; ways out not tried.
- Who decided: the owner (verify before claiming); Claude (the method).
- Step 8 accepted by the owner on 2026-12-08.

## D-156 - The practice run is a repeatable program; Gold's gaps are reported, not changed (stage 6C-2 step 9)
- Date: 2026-12-08
- Status: Approved by the owner (step 9 only); done on this computer; waiting for approval before step 10 or any writer or reviewer session.
- Decision: `python -m aml_platform.dryrun` takes the dry-run recipe through the whole local chain and writes its measurements; `compare` checks two runs. It refuses anything larger than 10,000 payments. Gold and detection are used as they are: gaps are written down with the change they would need.
- Options considered: a one-off script (rejected: not repeatable); a bigger run for better timings (rejected: beyond the pilot size needs approval); fixing the past-day proof or the price comparison now (rejected: the step is a check, and the owner asked that shared Gold behaviour not be put at risk).
- A size too small for the data rules (2,000 payments, used by the test) is still run, and recorded as not passing.
- Evidence: both 10,000 runs identical (dataset, 50 tables, findings); Gold 410 checks and the second calculator without difference; docs/platform/PHASE6C_STEP9_REPORT.md.
- Tests: full suite on a clean copy of commit `3e894f0`: 2,178 passed, 0 failed, 0 skipped, 1 third-party warning; 12 new, none removed. The run on `41f12a7` failed one guard test (a missing description).
- Accepted by the owner on 2026-12-08 with all limitations and statistical failures preserved.

## D-157 - The readiness report: five states, recorded figures, computed intervals, no readiness claim (stage 6C-2 step 10)
- Date: 2026-12-08
- Status: Approved by the owner (step 10 only); written; waiting for approval before any further stage. No feature was built.
- Decision: `docs/platform/READINESS_REPORT.md` sorts everything into implemented and tested, implemented but not validated, partial, not implemented, and failed or inconclusive. It repeats recorded measurements and says which few were re-run. Detection scores had no intervals, so 95% Wilson intervals were computed from the recorded counts, with the warning that they are too narrow because customers are not independent.
- Options considered: re-running past scorings for fresh numbers (rejected: the sealed sets are used up and re-scoring is not a new test); leaving the scores without intervals (rejected: the owner asked for them, and single figures mislead on 3 to 6 stories).
- Tests: full suite on a clean copy of commit `f34dfbc`: 2,178 passed, 0 failed, 0 skipped, 1 third-party warning; none new, none removed (documents only).
- Order recommended, not decided: the older application's open fault (D-038) first, then the payment-margin decision, Gold's gaps, the development datasets, the framework, the writer and reviewer, the freeze and sealed run, Databricks.
- Who decided: the owner (the contents); Claude (the sorting, the intervals, the recommended order).
- Who decided: the owner (the step and its limits); Claude (the method).

## D-158 - Stage 6C-3: a rehearsal program for locked development data, acceptance rules for story counts and fairness, two seeds for diagnosis
- Date: 2026-12-08
- Status: Approved by the owner (stage 6C-3 only; gate G3 follows). Local only.
- Decision: `python -m aml_platform.rehearsal` takes one locked c6 development dataset through Bronze, Silver and Gold, refuses any other data, runs no detection and no scoring, and stops itself below 10 GB of free disk or after four hours (the owner's limits). `python -m aml_platform.quality.acceptance` judges what the data checker did not: 20 laundering and 40 look-alike stories per typology, 5 per laundering template, 8 per family, two look-alikes per laundering story, and every story customer of a kind its template asks for. The diagnosis program's development list now holds 61000001 and 62000001.
- Options considered: lifting the 10,000-payment cap of the practice run (rejected: it makes its own data and also runs detection); adding the count rules to the data checker (rejected: they hold only for a dataset of three parts, and the checker's recorded results would no longer compare with step 7); reusing the DM1 rehearsals (rejected: fixed to DM1 data and its row totals).
- What "fairness" means here: the same rule chooses the customers of both kinds of story, and the proportion is fixed. It does not show that the chosen customers are alike in how they behave; the payment-count margin shows they are not (D-153).
- Trade-off: the acceptance rules read the development answer key. They refuse every seed that is not a development seed.
- Who decided: the owner (the three additions and the stop limits); Claude (the method).

## D-170 - Paths stay at four payments for now; the cut is reported, not marked (stage 6C-4)
- Date: 2026-12-13
- Status: Approved by the owner (2026-12-13). Local only; not committed when written. It does not accept stage 6C-4 or gate G4a.
- Decision:
  1. A path stays two to four payments from a starting payment. How paths are built is unchanged: no new depth, no new start rule, no new column, no migration.
  2. A read-only report, `checks.depth_cut_report`, lists each stored link that takes money on from the fourth payment of a path of four, for a day if asked. `checks.depth_cut_counts` gives the build's figures, and `f2rehearsal` records them beside the check results. They are information: nothing passes or fails on them.
  3. The limitation, accepted for the present: a chain longer than four payments may have its continuation omitted; no path row is marked; loops and longer chains may not appear in the path output; the report is an operational indicator, not proof that the path output is complete.
  4. This is an explicit exception, for this limit only, to the data dictionary's requirement that a capped search is flagged and never silent.
  5. **Before the detection framework is frozen, the depth of F2's paths and of group 4b's graph search must be reassessed together.**
- Why: no detection code reads F2 yet; in the old A and B builds the cut was rare (7 of 272 four-payment paths in A, 21 of 264 in B); a longer depth needs a migration; a mark on the path row would mostly arrive after the row is written; group 4b's design has the same four-hop limit.
- Options considered: accepting it with nothing to show it (rejected); marking the path row (rejected: reusing `truncated` would break D-169, a new column needs a migration, and most continuations are recorded later); raising the depth (not now: needs a migration, and growth on busier data is unknown); letting paths start at any payment (not now: changes what a path is, D-161).
- Trade-offs: a reader has to ask; a loop that closes beyond the fourth payment is still not typed `CYCLE`; the report looks one payment further, not the whole chain; it covers only stored paths of four, not paths left out by the limit of 50 or by a reversal; the further payment it names may be on another path.
- Test gap closed: the second calculator's depth had no test (moved to 3 or 5 payments, all 192 tests of the F2 file still passed). Six tests were added (F2 file: 198), and each of the four changes of depth, in either calculator, now makes a test fail.
- Evidence: hand-worked chains, one of them a loop that closes with a fifth payment, on a full F1 and F2 build with every check and the past-day proof. The six F2 test files: 372 passed, 0 failed; the 14 tests that read all platform source passed; both Ruff commands passed; F2 fingerprint unchanged (`495143a9b0ff3f00`). The report was run read-only on the stored old A and B tables: 10 rows for 7 paths in A, 26 for 21 in B, about a second each, matching a separate count; the files did not change. The full suite was not run.
- Not checked: corrected A and B builds, Databricks, speed at larger sizes.
- Who decided: the owner (option 2, the wording of the limitation, the reassessment before the freeze); Claude (the method).

## D-169 - The 50-path limit gives places by path day, then payment ids, and marks the day the places fill (stage 6C-4)
- Date: 2026-12-13
- Status: Approved by the owner (2026-12-13). Local only, on invented data in the SQLite stand-in; datasets A and B were not opened or rebuilt; not committed when written. Amends one statement of D-161 (that all of a start's paths say `truncated`); D-161 is left as written. It does not accept stage 6C-4 or gate G4a.
- Decision:
  1. For one starting payment, eligible paths stand in line by their path day (the day the last payment was recorded) and, within a day, by their payments after the first, in order, each by payment id and then the account that paid it on; a path stands before any longer path that begins with it. The first 50 are kept.
  2. `truncated` is true on the kept paths dated the day the 50th place was filled. Paths of earlier days stay false. A start with fewer than 50 paths has none marked.
  3. `truncated` means the limit was reached and the list of that start's paths may be incomplete. It stays true when no 51st path ever arrives. A reader must look at every row of the start up to the date in question.
  4. A path left out for a reversed payment takes no place (D-168 is unchanged).
  5. A day's paths and marks rest on what was recorded by the end of that day (D-106). While that day's data is still arriving they can change. Nothing checks that a day is complete, and no such check was added.
  6. The builder and the second calculator each do this in their own code: the builder takes paths earliest first and stops at 50; the second calculator lists every path, sorts, takes 50 and marks.
- Why: C-098.
- Options considered: marking only once more than 50 exist (rejected: paths cut on a later day would leave no mark); recording the cut separately (rejected: needs a migration); ordering by recording time and marking only the 50th path (rejected: adds a clock time no other rule uses, and other parts of F2 still change within a day); writing paths only once a later day exists (rejected: breaks the past-day proof and does not cover late loads); sorting each branching by date (does not work: a later payment deeper on an early branch still comes first).
- Trade-offs: exactly 50 paths are now marked though nothing may have been cut; once a start is full, its later and often longer paths are never written. Starts under 50 paths are unchanged. The F2 code fingerprint changes; no migration.
- Supersedes: D-168's "open issue" line, and the fingerprint D-168 calls final (`aea413bae3054d03`). The F2 fingerprint is now `630b71acefa1410b`.
- Evidence: tests were written first, and 13 of them failed on the unchanged code. 24 tests added (the F2 file has 190), none removed; one comment changed. The six F2 test files: 364 passed, 0 failed; both Ruff commands passed. A random trial kept outside the repository (1,500 sets of invented links and 600 sets of invented payments through the real money matching): the two calculators never disagreed, data of a later day changed no past day (with the code before, it did), and starts under 50 paths came out as before. The full suite was not run.
- Not checked: datasets A and B, Databricks, speed and memory at full size.
- Who decided: the owner (the order by path day then payment ids, the mark, its meaning, the wording about the newest day, no day-completion mechanism); Claude (the method).
- Update (2026-12-13, after review; the lines above are left as written): (1) the `truncated` description had said all 50 places were taken on the path's day; only the 50th need be, and it now says so. That changed a description, so **the current F2 fingerprint is `34dea16ce8fefb66`**; `630b71acefa1410b` above is historical. (2) A direct test was added that the limit is for each starting payment (2 cases; the F2 file has 192 tests); each fails when its calculator's limit is shared across starting payments. (3) Point 5 also covers late loads: an earlier day's results can change in a new build when records dated to it are loaded late; nothing keeps past results fixed. (4) The four-payment limit is a separate, unresolved issue (G4a report, section 11.8). The six F2 test files: 366 passed, 0 failed; both Ruff commands passed. The full suite was not run.
- Update (2026-12-13, `hops` description; the lines above are left as written): the `hops` column description and one code description said or implied that any stretch of 2 to 4 payments is a path; they now say paths are counted from a starting payment. Descriptions only: the code is identical without them. **The current F2 fingerprint is `495143a9b0ff3f00`**; `34dea16ce8fefb66` above is historical. The six F2 test files: 366 passed, 0 failed; both Ruff commands passed. The full suite was not run.
- Update (2026-12-13, D-170; the lines above are left as written): the four-payment limit called a separate, unresolved issue above is accepted for the present, with a read-only report; see D-170.

## D-168 - A reversed payment is not linked, and a path holding one is not written (stage 6C-4)
- Date: 2026-12-13
- Status: Approved by the owner (2026-12-13). Local only, on invented practice data in the SQLite stand-in; datasets A and B were not opened or rebuilt; not committed when written. Completes D-161, whose rule the code did not follow for links and paths. It does not accept stage 6C-4 or gate G4a.
- Decision:
  1. A payment counts as reversed from the day its reversal was recorded. Clock times are not compared. A rejected or never-recorded reversal does not count; with several, the earliest does. This is the F1 rule (D-106).
  2. A link is judged on the day the payment out was recorded. Money in or a payment out reversed by then is not linked. A later reversal leaves the link as it is.
  3. A path is not written, nor made longer, when any payment on it was reversed by the path's day (the day its last payment was recorded), even if each link was good when made. Its links stay stored; no path starts at the later payment, because a path starts only at a payment no link produced.
  4. A path's type (SPLIT, MERGE) counts only eligible links: those known on the path's day whose own two payments, the money in and the money out, have no reversal recorded by that day. A later reversal changes no type already written. A link can stay stored and still not count toward a later path's type. Confirmed by the owner (2026-12-13).
  5. The rule keeps its name, `FIFO_168H`.
  6. The forwarded-share signals are unchanged: they already left reversed money out, as of their own day. With the links corrected they can now put the remaining money onward, so their values can change.
  7. Two ordinary checks judge every stored link and path. The second calculator applies the rule in its own code.
  8. A reversal is not carried forward through the money (confirmed by the owner, 2026-12-13). A link is judged on its own two payments and the reversals recorded by its own day, the day its payment out was recorded. A reversed payment further up the chain does not disqualify a later link, whether that reversal was recorded before or after the link was made, and a later reversal never undoes a link that was valid. Example: money reaches X and is moved on to A, and the payment into X is reversed; the move from X to A is not reversed, so the link from it to a payment out of A stands and counts. A path that holds the reversed payment itself is still not written (point 3).
- Why: C-097.
- Options considered: correcting links only (rejected: a path written after the reversal would still hold the money); a new rule name (rejected by the owner: the code now matches the written rule, and the fingerprint separates old builds from new); starting a new path at the payment after the reversed one (not done: it changes what a path's start is).
- Trade-offs: the F2 code fingerprint changes; no migration is needed. Stored A and B links, paths, hops and nine signal columns may differ, by an amount that is not known.
- Limitations: not run on A or B. F1's own "money in before" applies the rule to money in only; F1 is frozen and unchanged.
- Evidence: hand-worked tests written first; on the unchanged code the faulty cases failed and the others passed. `tests/test_platform_gold_f2.py`: 146 tests (131 before this change), none removed or changed. The six F2 test files (the F2 file, `f2_m004`, `f2_lifecycle`, `f2_migration`, `f2_rollback`, `rehearsal`): 320 passed, 0 failed; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed. The full suite was not run. After point 4 was confirmed, 20 hand-worked split and merge tests were added (166 in the F2 file), run against the builder and the second calculator. In a scratch copy, a builder that counted reversed links and a second calculator that also dropped links reversed later each made cases fail. The six F2 files: 340 passed, 0 failed; both Ruff commands passed. No implementation file changed for these tests. The full suite was not run.
- Wording and fingerprint (2026-12-13): after the runs above, descriptions and comments in `schema.py`, `flows.py` and `reference.py` were reworded to match points 2, 3, 4 and 8. Executable behaviour did not change. The final F2 code fingerprint is `aea413bae3054d03` (committed `0ebb0c7`: `0cfb2243ca3bf5fd`). It changed because it is a hash of the raw text of seven F2 files, `schema.py` and `flows.py` among them, so a change of description alone changes it. On this final code the six F2 test files gave 340 passed, 0 failed, and both Ruff commands passed. No full suite was run on the uncommitted changes.
- Open issue, not settled by this decision: the limit of 50 paths per starting payment. A later link can change which earlier paths are kept, and a path left out for reversal takes none of the 50 places, so the rule in point 3 can change which other paths are written. It must be resolved or explicitly approved before G4a is accepted (G4a report, section 11.7).
- Who decided: the owner (the rule, both sides, the path rule, the name, point 4, and point 8, that a reversal is not carried forward; points 4 and 8 were put to the owner by Claude and confirmed on 2026-12-13); Claude (the method).
- Update (2026-12-13, D-169; the lines above are left as written): the 50-path limit called an open issue above has since been corrected in code, and **D-169 is the current rule** (not checked on A or B; gate G4a is not accepted). The fingerprint `aea413bae3054d03` above is historical; D-169 records the current one.

## D-167 - A customer is compared with everyone else in the peer category, at least 20 of them; M004 holds the figures (stage 6C-4)
- Date: 2026-12-12
- Status: Approved by the owner (2026-12-12). Local only: built and tested in the SQLite stand-in on invented practice data; datasets A and B were not opened or rebuilt; not committed when written. Changes D-161 (peer groups); makes an exception, for M004 only, to D-141 and D-165 (added columns stay on roll-back); and changes what D-166 says F2 needs (building and serving now need M004). It does not accept stage 6C-4 or gate G4a.
- Decision:
  1. A category holds everyone it describes, those with a narrower group of their own included. Each customer is given one group: the narrowest whose category holds at least 20 other customers, otherwise the widest.
  2. A customer is compared with the others only, never with themselves: `peer_median`, the median absolute deviation `peer_mad`, and `peer_z` = (value - median) / (1.4826 x spread), cut at plus and minus 10; with no spread, empty when the value equals the median and the cap otherwise (the formula is D-161's).
  3. With fewer than 20 others even in the widest category, the group and `peer_count` are stored and the median, spread and score are empty. That means "not judged", never "normal" (D-006).
  4. Migration M004 adds `peer_count`, `peer_median` and `peer_mad` to `baseline_metric_daily`. `baseline_peer_daily` describes the whole category, the customer included, for information only; its row is written however small the category, because the past-day proof finds its month ends there.
  5. Rolling M004 back removes exactly those three columns. This is an exception to D-141 and D-165 for M004 alone, not a change of the general rule: the framework refuses the option (`drop_added_on_rollback`) for every other migration, and for a table no earlier migration of the list created; M001, M002 and any later migration leave their added columns. D-141's reason was that an old table cannot safely lose a column. What limits that here: only the three columns M004 recorded adding are removed, their types are checked first, the table was made by M003 and not by F1, and no detection code reads it. What those columns held is lost. Once M004 has been applied and rolled back it is not applied again (D-165, tested); an attempt that never reached `APPLIED` can be rolled back and applied again (tested).
  6. Building and serving F2 need M004; withdrawing a build needs only M003; a historical proof needs neither.
  7. A historical proof of a build made before M004 compares everything that can still be compared and reports the peer figures as `not_comparable_made_before_M004`. That result is not a pass, and `proofmatrix` ends `NOT_COMPARABLE` when it is the only thing wrong. A build is taken to be older when the columns are missing, or its rows name a peer group and hold no count anywhere.
  8. The second calculator works the peer figures out by brute force with its own code. It shares the constants; it still takes the naming of a path (`path_id`) from the builder, which is not a peer calculation and is unchanged.
  9. `peer_z`, `peer_count`, `peer_median`, `peer_mad` and the group table's median and spread are on the list of columns a volume-signal ablation leaves out (D-160).
  10. The income band, which the dictionary names for groups of people "if approved", is deferred to group 4c.
- Why: C-096.
- Options considered: comparing a widened customer with only the leftovers (the fault); storing only the score (rejected: it could not be explained from the data); editing M003 (rejected: history is never edited, roadmap Amendment 1 row 8); leaving M004's columns on roll-back (rejected: the owner required precise removal); a setting any migration could switch on (the first version of this change: rejected at review, because the approval is for M004 only); recalculating every customer's comparison from scratch in the builder (rejected: it grows with the square of the category size; each category is sorted once and the customer is left out by position, and a test sets this against the simple method).
- Trade-offs: the F2 code fingerprint changed (648c8add4b1b2fbd to 0cfb2243ca3bf5fd), so no earlier F2 build can be served and its peer figures cannot be re-proved. Removing columns loses what they held, and builds made with M004 then count as older ones. On Databricks, removing a column needs column mapping on the table; this was not tried. The stand-in discards its temporary working views before removing a column, because SQLite refuses the change while a leftover view no longer reads.
- Limitations: not run on A or B, so how many customers there are widened or left unjudged is not known, and speed and memory at that size are not measured. "Everyone with a month-end row" is who can be a peer; no document says more. The second calculator checks group and count for every customer on two month ends, but the figures only for sampled customers and a few of each group. The ordinary checks cannot work out a category's size again; only the second calculator does.
- Known limitation of historical proofs: a build is judged older from its missing peer counts. A newer build whose counts were all lost looks the same, so it is reported as `not_comparable_made_before_M004` when it should be reported as differing. This never lets the proof pass, and such a result is not a successful or valid comparison. The case with the columns present and empty is tested.
- Evidence: hand-worked tests written first, then the change. `tests/test_platform_gold_f2.py` and the new `tests/test_platform_f2_m004.py`: 40 tests more than at `192b98e`, none removed. Full run on 2026-12-12 on a new clone at `192b98e` with the changed code and test files copied in (an uncommitted change, not a committed tree), using the existing `E:\AML\.venv`: 2,697 passed, 0 failed, 0 skipped, 1 third-party Starlette deprecation warning, 53 min 43 s; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed; none of the 1,688 baseline ids missing. Not covered: datasets A and B, Databricks, a fresh environment, GitHub's automated checks, a secret scan. After the review fixes (the M004-only restriction and its tests), the same day: the ten targeted F2 and migration files gave 494 passed; a full run on a second new clone gave 2,710 passed, 0 failed, 0 skipped, the same 1 warning, 37 min 41 s, with both Ruff commands passing in the working copy and in the clone; 53 tests more than at `192b98e`, none removed, none of the 1,688 baseline ids missing. The 2,697 run above did not include the fixes. The same exclusions apply.
- Who decided: the owner (the rule, the 20 others, the empty result, M004 and its removal of columns, the compatibility result, the ablation list, deferring the income band, and limiting the column removal to M004); Claude (the method, and keeping the group table as a description).
- Update (2026-12-13; the lines above are left as written): point 8 says the second calculator still takes `path_id` from the builder. It now names paths with its own code, imports nothing from the builder's modules, and also recalculates the 16 flow columns it missed: `flow_link` (2), `flow_path` (7) and `flow_path_hop` (7).

## D-166 - The F2 tables come from the migration registry, and an F2 build can be rolled back (stage 6C-4 step S3)
- Date: 2026-12-11
- Status: Accepted by the owner (2026-12-11). Local only: built and tested in the SQLite stand-in; not committed when written. Adds to D-161, D-164 and D-165. It does not accept stage 6C-4 or gate G4a.
- Decision:
  1. Registry: migration M003 owns the ten F2 tables (seven feature tables, `build_log_f2`, `feature_catalog_f2`, `proof_activity_f2`) as fixed text. `build_log_f2` allows `STARTED`, `SUCCEEDED` and `ROLLED_BACK`, has a `note` column that may be empty, and refuses edits. The list is M001, M002, M003. `apply_all` and `apply_next` refuse, before applying anything, when the tables of a not-started migration already exist, so F2 tables made the earlier way are never taken over. The F2 build creates no table and refuses unless M003 is applied.
  2. A build's life: `STARTED`, then `SUCCEEDED`; `ROLLED_BACK` may follow either and is final. There is no `FAILED` status: a stopped or failed build is a `STARTED` one without `SUCCEEDED`. The log only grows. (Added 2026-12-12.) A rollback withdraws that build number, not the calculation: neither the number nor the log takes part in it. Rebuilding from the same F1 and Silver data, with the same code (including shared constants outside the F2 fingerprint) and the same Python version, gives the same feature values under a new build number, which can then be served. Matching fingerprints alone do not guarantee this.
  3. Abandoned: a build whose stored rows differ, whose new rows do not read back, or during which Silver changed, is rolled back with a note starting `abandoned:`. Numbers are one series per database, across all F1 builds, and none is used twice.
  4. Resumed: only the highest number logged for that F1 build and fingerprint, and only while it is `STARTED`; every table is compared again.
  5. Rollback (`lifecycle.roll_back`): adds one log line with a reason; no row of any table is changed or removed. It is a function only: there is no command, and no program calls it. It affects only the database it is run on: a copy saved earlier does not hold the line.
  6. One writer: a build or rollback holds a place for its database connection inside one Python process; only the local stand-in is accepted; a second writer is refused, not queued.
  7. One session: both first check that the SQL runner can read a temporary view made by the session it was given. A log line is handed over in a view of its own and written only if the row carries the status and build number asked for.
  8. Input checks: the fingerprint of F1's Silver input is compared before the build and again before `SUCCEEDED`.
  9. Two selections (`gold/f2/lifecycle.py`). `serving_build`: M003 applied, succeeded, not rolled back, today's input fingerprint, today's F1 code, F2 code and feature set. `proof_build`: succeeded and not rolled back, whatever code made it, labelled a historical proof with how it differs from today; it works on results saved before M003. (Added 2026-12-12.) A historical proof recalculates with today's code: a successful result shows that today's code agrees with the stored historical values; it does not independently establish that the code which first made them was correct. Both take only a build of a succeeded F1 build whose fingerprint begins with that F1 build's. The approved contract for readers: a reader that has chosen a build may finish with it, and records both build numbers and fingerprints. The selections return those four values, but no production code reads F2 and nothing makes a reader record them; today `proofmatrix` writes them to `proofs.json`, and `f2rehearsal` records what it built.
  10. Programs: `proofmatrix --f2` chooses one build at the start (of F1 build 1, whose month ends it lists), uses it for every day and writes it to `proofs.json`; merging shards that proved different F2 builds is refused; the zero-row rule of a proof is unchanged. `f2rehearsal` applies the migrations, checks that applying again adds nothing, and records both fingerprints.
- Why: to work on two items that PHASE6C_G4A_REPORT.md section 11 lists as open (11.1 build rollback; 11.2 F2 in the registry), and the faults of C-095. Neither item is shown to be met (see Limitations).
- Options considered: deleting rows on rollback (rejected: nothing earlier is overwritten, D-107, and deleting from several tables can stop half way); a `FAILED` status (not added: the stopped state is already told apart); letting serving accept older code (rejected: nothing shows that two versions are compatible, and nothing forces the `F2` label to change); taking over F2 tables made the earlier way (rejected: ownership could not be shown); a lock held in the database (not done: no mechanism was shown to be atomic for a store that processes share); changing the shared Bronze append (not done: the session check is inside F2).
- Trade-offs: any change to an F2 file that works out or stores values (the seven listed in `gold/f2/build.py` `FILES`), even a comment, leaves no F2 build usable for serving until it is rebuilt. Serving refuses rather than fall back to a build of older code, so the data dictionary's rollback row "Readers see the earlier build" is not met as worded. F2 results saved by group 4a were made the earlier way and by earlier code, so the registry and serving would refuse them. Historical proof is meant to read them. That is shown only by (a) an automated test on a legacy-shaped result filled by today's code, and (b) one probe outside the repository, run after S3 was written, on practice data built by the group 4a code, for one day (37 rows, no difference). Datasets A and B were not opened: it is untested on their saved results.
- Limitations:
  - The writer guard covers one process. A second interrupt while the place is being given back can leave the database marked busy until the process ends. It does not stop hand-written SQL, a migration roll-back or the proof's scratch writes.
  - The session check shows where one statement ran; a runner sending different statements to different sessions would not be found out. The shared Bronze append still uses one fixed view name.
  - The input fingerprint is each Silver table's row count and latest load time (`gold/load.py`, unchanged). A change that keeps both, one undone before the second check, or one made after it, is not seen. F2 does not detect Silver changes by itself.
  - A `SUCCEEDED` build is not compared again, not even by serving. Rows stay unchanged because no code changes them, not because the database forbids it.
  - Nothing was run in Databricks, and F2 refuses any session but the stand-in. Databricks' documentation says that under its default isolation, plain appends that do not read the table never conflict; whether a conditional insert would keep two writers apart there is not established.
  - Rolling back migration M003 drops all ten tables, the build history with them, and it is not applied again (D-165). No repository test rolls M003 back; that testing is still open.
  - After M003 has been rolled back, the build and serving refuse with a clear message, but the historical proof selection fails with the database's raw "no such table" error (seen in a one-off probe; from reading the code, `proofmatrix --f2` would end with that error too).
  - A rollback reaches only the database it is run on. A copy saved before it can still serve and prove the rolled-back build (seen in a one-off probe for serving).
  - A log made before M003 cannot record a rollback. The proof matrix accepts month ends only, and a day on which nothing is judged passes.
  - (Added 2026-12-12.) Merging shards refuses different F2 builds only among shards that record one (`proofmatrix.merge`). A shard saved before S3 records no F2 build and is merged without any complaint, so a merged result can mix it with a shard of another build. The behaviour is not changed.
  - If a saved Gold already held rows in a finding table that M001 extends, the rehearsal's unchanged-table check would report it as changed; no rehearsal output holds one.
- Evidence, automated tests in the repository: `tests/test_platform_f2_migration.py` (new, 30 cases) and `tests/test_platform_f2_lifecycle.py` (new, 47 cases). In the existing files, 10 cases added and none removed (`test_platform_rehearsal.py` 6, `test_platform_migration_registry.py` 3, `test_platform_gold_f2.py` 1); six assertions in `test_platform_gold_f2.py` changed, because an abandoned build is now also `ROLLED_BACK`, and `test_platform_migrations.py` is pinned to M001 and M002. Regression set of 19 files: 1,398 passed, 0 failed, 0 skipped (21 min 45 s); both Ruff commands clean. Checksums: M001 `fb897d2bb5e88964`, M002 `9967269b816fc1da`, M003 `85852f9cb1c99233`. These runs were on the working copy, not a clean copy; the full standard suite has not been run with S3; datasets A and B were not opened or rebuilt.
- Evidence, one-off checks that are not repository tests and are not kept in the repository (their scripts and logs are in a temporary folder): safeguards were removed one at a time in a throwaway copy, and 33 of 34 removals made a test fail (the other, the condition reading the build number from the row, cannot differ since the row must carry the number asked for); the functions that work out and store F2 values were compared with group 4a's by their syntax trees and found identical; the probes named above.
- Still open, among other items (nothing here is accepted): PHASE6C_G4A_REPORT.md 11.1 (no test drops the F2 tables and reruns the frozen rules) and 11.2 (no repository test rolls M003 back); the frozen-rule rerun on datasets A and B; a full-suite run with S3.
- Who decided: the owner (the requirements, the seven design decisions, the two input checks, the session, status and build-number checks, and acceptance of steps 1 to 3); Claude (the method, and three stricter rules added during implementation that the owner accepted only as part of step 3: a chosen build's fingerprint must begin with its F1 build's, serving also requires the current feature set, and shards that proved different F2 builds are not merged).
- Update (2026-12-12; the lines above are left as written): the rollback of M003 now has a repository test, `tests/test_platform_f2_rollback.py` (21 cases; not committed when written). No production code changed. It uses made-up practice data with planted cases and reads the database straight from SQLite.
  - Shown there: rolling M003 back drops exactly the ten F2 tables; every other table, index, protection, row and value is unchanged; the history gains only ROLLBACK_STARTED and ROLLED_BACK; frozen-rule findings and their evidence are identical at four points; an interrupted rollback finishes on retry; afterwards serving, building and rolling back an F2 build is refused, and M003 is not applied again; a copy saved earlier still serves and proves the build. The historical proof fails with the database's raw "no such table" error: the test records this behaviour, and it is not fixed.
  - Results: 21 passed; a seven-file regression subset, 480 passed (459 existing, 21 new), 0 failed, 0 skipped; both Ruff commands passed. One-off check, not in the repository: with the rollback changed in a scratch copy to also drop `late_arrival_log`, 11 cases failed and 10 passed.
  - On the full suite: since the lines above were written, it has been run with S3 as an uncommitted patch over `9c63b77` (2,636 passed, 0 failed, 0 skipped, both Ruff commands clean). No clean-copy run of a commit includes S3 or the new test.
  - Latest full regression run (2026-12-12), after the 2,636 run above, which stays as the earlier record: the 12 S3 files and `tests/test_platform_f2_rollback.py` as an uncommitted patch over `9c63b77`, in the validation copy `E:\AML_s3rb_check`: 2,657 passed, 0 failed, 0 skipped, 1 third-party Starlette deprecation warning, 35 min 59 s; `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` both passed. This is validation of an uncommitted patch, not a run of a clean committed tree. Since that run, description text has changed in two of those files (`migrations/versions.py`, `tests/test_platform_f2_migration.py`); no statement of code changed.
  - Limits: practice data and the local stand-in only; datasets A and B and Databricks were not used. The test requires six rules to fire (STR-A1, LAY-A1, MUL-A1, SAN-N1, SAN-O1, SAN-C1: four of the twelve typologies) and did not record whether others fired; the other typologies were not properly exercised. No damage case covers a changed column or rule, an added view or an altered history row. One interruption point is tested.
  - This does not declare G4a report items 11.1 or 11.2 met, and accepts neither group 4a nor 6C-4.
  - Who decided: the owner (the scope and conditions); Claude (the method).
- Correction (2026-12-12): a limitation above says that after M003 has been rolled back the build and serving refuse with a clear message. The message (`lifecycle.require_registry`) says to apply the migrations, up to M003. That advice cannot be followed: a migration that was applied and then rolled back is never applied again (D-165). The code is not changed.
- Update (2026-12-12, D-167; the lines above are left as written): what F2 needs from the registry changed. Building and serving now need M004, not only M003; withdrawing a build still needs only M003, and a historical proof needs neither. M004 stands above M003, so M003 can be rolled back only after M004. A historical proof of a build made before M004 reports the peer figures as not comparable and does not pass.

## D-165 - Migration safeguards: strict order, safe retry and roll-back, no applying again, old registries refused (stage 6C-4 step S2)
- Date: 2026-12-10
- Status: Accepted by the owner (2026-12-11). Local only: tested in the SQLite stand-in; not committed when written. Adds to D-141. It does not accept stage 6C-4 or gate G4a.
- Decision: the registry of migrations (a "migration" is a versioned change to the tables) works like this.
  1. Order: the applied migrations are always the first N of the list. `apply_all` applies what is pending, in order; `apply_next` applies exactly one, and only when all earlier ones are applied.
  2. History: four events (`APPLY_STARTED`, `APPLIED`, `ROLLBACK_STARTED`, `ROLLED_BACK`), numbered, in a table that refuses edits. An interrupted apply or roll-back is finished by calling it again, with the definition the attempt was started with.
  3. A migration that reached `APPLIED` and was then rolled back is never applied again. One that never reached `APPLIED` may be rolled back, corrected and applied.
  4. Ownership: a migration refuses tables that already exist and records what it will create. Roll-back checks all of those tables first and drops only them. Added columns stay; a column of the same name that no earlier attempt of that migration recorded is refused.
  5. A registry in the earlier format is refused by `events`, `history`, `status`, `apply_all`, `apply_next` and `roll_back` and left as it is. It is recognised by its columns, append-only protection and rules, not only by a missing `sequence` column. There is no upgrade.
  6. Reading creates nothing. Apply and roll-back refuse a catalog this project did not make.
  7. In the stand-in, a table's properties now include its rule texts and whether it is append-only. Append-only counts only when both triggers are on that table with exactly the definition table creation writes.
  - The checksums of M001 and M002 are unchanged. The finding tables are now created only by a migration that adds columns to them.
- Why: faults in the earlier framework (C-094). The roadmap (Amendment 1, row 8) requires migrations "applied once, rolled back only for the last one, history never edited". D-141 called the history append-only, but nothing enforced it.
- Options considered: applying again after a roll-back (the earlier behaviour, which a test required: rejected, because the requirement says applied once); letting a later migration be applied on its own (the first S2 design: rejected, it could run ahead of earlier ones); upgrading an old registry in place (not done: the owner chose refusal; no supported workflow was found that had used one, and Databricks was not checked); judging append-only by trigger names (the first version: rejected, look-alike triggers passed); trying an UPDATE and a DELETE during the check (rejected: it needs a write, and one row cannot show that a conditional trigger blocks all rows).
- Trade-offs: with strict order, rolling back an applied migration ends that database's progress through the list; the registry offers no way back, so the data is rebuilt. A half-applied migration whose code was edited must be restored before it can be retried or rolled back; there is no override.
- Limitations: no lock, so concurrent runs are not supported; `events`, `history` and `status` do not check that the numbers run 1, 2, 3; for tables that migrations create, rule texts, empty-or-not and append-only are not checked; a table or column re-created by hand with the same shape cannot be told apart; rules and exact triggers rebuilt by hand pass; nothing is verified on Databricks; the F2 tables are not in the registry.
- Evidence: `tests/test_platform_migration_registry.py` (new, 166 tests); `tests/test_platform_migrations.py` (9 tests; one assertion changed from "can be applied again" to "is refused"; no test removed). Agreed 16-file regression set: 1,303 passed, 0 failed, 0 skipped (20 min 2 s). `tests/test_platform_practice6c.py`: 8 passed. Both Ruff commands clean. Full standard test suite on the S1/S2 working tree: 2,549 passed, 0 failed, 0 skipped, in 35 min 18 s. Both agreed Ruff checks passed. One third-party Starlette deprecation warning. The untracked Spark test file and tests_spark/ were excluded. This was not a clean-copy run. The roadmap's rerun of the frozen rules on datasets A and B was not run.
- Who decided: the owner (the scope, refusing old registries, never applying again, acceptance); Claude (the method).
- Correction (2026-12-11): the Evidence line above says that one assertion changed in `tests/test_platform_migrations.py`. Commit `4159606` changed two assertion lines in that file: applying again is now expected to be refused, and the expected history no longer holds a second `APPLIED` for M002. Both follow from point 3 of this decision, and no test was removed. The original line is left as written.
- Update (2026-12-11, D-166): step S3 added migration M003, which owns the ten F2 tables, so the limitation above that the F2 tables are not in the registry no longer holds. `apply_all` and `apply_next` now also refuse, before applying anything, when the tables of a not-started migration already exist. The rest stands, including that the registry has no lock. The lines above are left as written.
- Update (2026-12-12, D-167; the lines above are left as written): point 4 says added columns stay. M004 is the one approved exception: its roll-back removes exactly the three columns it added, and the framework refuses the same for any other migration. Point 3 applies to M004 as to the others: applied and then rolled back, it is not applied again. The checksums of M001 to M003 are unchanged.

## D-164 - A Gold F2 build succeeds only when every table reads back as computed (stage 6C-4 step S1)
- Date: 2026-12-10
- Status: Accepted by the owner. Local only; not committed when written. Adds to D-161. It does not accept stage 6C-4 or gate G4a.
- Decision: before an F2 build is marked `SUCCEEDED`, each of its tables and its catalog is read back and compared with the rows computed now. The comparison is a fingerprint (SHA-256) of every row, sorted with duplicates kept, then one fingerprint of those, plus the row count. Values are first put into one form: missing stays missing (never empty text); whole numbers; money rounded half up to the column's places; other numbers as their shortest exact text; true or false; times as the same instant in UTC with any fraction kept (a time that cannot be read fails the check). The build number, run and time written are not part of the content. An empty table is written and then checked. An unfinished build whose stored rows differ is left untouched and never marked succeeded; a new build number is used for the rebuild. If rows just written do not read back as computed, the build stops.
- Why: C-093.
- Options considered: comparing row counts (ruled out by the owner: a count cannot show a damaged value); removing the unfinished rows and writing them again (not done: nothing earlier is overwritten, D-107).
- Trade-offs: every table is read back, which costs time and memory; not measured at full size. A build already marked `SUCCEEDED` is returned as it is and not compared again. `gold/f2/build.py` is part of F2's code fingerprint, so the F2 evidence on datasets A and B was produced under the earlier fingerprint; they have not been rebuilt.
- Not included: no `FAILED` or `ROLLED_BACK` status, no "latest good build" view, no change to the tables.
- Update (2026-12-11, D-166): step S3 changed part of this. An unfinished build whose stored rows differ, and a build whose new rows do not read back, are now also marked `ROLLED_BACK` (abandoned) and never used, provided that line can be written. If it cannot, the build stays `STARTED` and no new number is taken; a later run of the same F1 build and code compares every table again in full and can mark that same number succeeded, only if every row then matches and Silver matches. A build can be rolled back; there is still no `FAILED` status; the latest good build is chosen by a function (`serving_build`), not a database view; the tables are now made by migration M003. The rest stands, and the lines above are left as written.
- Evidence: `tests/test_platform_gold_f2.py` went from 37 to 87 tests (50 new, none removed). 15-file regression set: 1,137 passed, 0 failed, 0 skipped (20 min 55 s). Both Ruff commands clean. Practice data only; datasets A and B were not opened. Full standard test suite on the S1/S2 working tree: 2,549 passed, 0 failed, 0 skipped, in 35 min 18 s. Both agreed Ruff checks passed. One third-party Starlette deprecation warning. The untracked Spark test file and tests_spark/ were excluded. This was not a clean-copy run.
- Who decided: the owner (the requirements and the review); Claude (the method).

## D-163 - One index in the local stand-in so that the past-day proof matches sessions from the payments
- Date: 2026-12-10
- Status: Approved by the owner (this index only, with its test, the Gold test files and one timed proof of dataset A, 31 August 2026). Local only; not committed when written.
- Decision: `aml_platform/gold/local.py` `INDEXES` for `digital_session` also holds `("session_id",)`, added last so the two existing indexes keep their names. It is built when a stand-in is filled or a saved one is restored; saved files are not changed. The proof's SQL, its checks, every Gold definition and the data are unchanged.
- Why: C-092. Without the index SQLite started the proof's session match at the customers and read every payment out once for each session.
- Measured, dataset A, 31 August 2026, fresh session, same timing wrapper: the session statement took 854.2 s before and 0.21 s with the index. The whole proof took 1,216.9 s before and 158.2 s with it (970.2 s is what the matrix recorded for this date). The proof gave 46,041 rows in 11 tables and no failure, with every table's rows judged equal to the run before.
- Plans, on empty tables: of 212 queries of the normal Gold build only the session match changes, and it reads the tables in the same order, now through this index instead of one SQLite builds for itself; of 180 queries of the proof only the session match changes, and its order changes to start from the payments.
- Limitations: (1) the total speed-up is not all due to the index. Statements whose plan and SQL did not change also ran about 2.3 times faster in the second run, and loading the saved file took 1.7 s against 5.0 s, so the computer was slower during the first run; the cause is not known. (2) Measured on one date of one dataset; the later month ends have not been timed with the index. (3) It affects only the SQLite stand-in; Databricks has its own query planner. (4) The month ends proved before this change were proved without the index. (5) The other slow statements (window totals, earlier payments, money in before) are not helped by it.
- Options considered: a four-column index on `digital_session` (same plan, larger); indexes on `payment_transaction` (did not fix the plan, or changed five other plans); table statistics (did not fix it and made the normal build's plan slow); changing the proof's SQL (not allowed).
- Who decided: the owner; Claude (the method).

## D-161 - Gold F2 group 4a: rolling signals, bursts, baselines, flow links and paths
- Date: 2026-12-09
- Status: Approved by the owner (group 4a only, after the D-160 pre-work). Local only; 4b and 4c are not started.
- Decision: seven new tables, written beside F1 and never into it, each row marked `feature_set_version = 'F2'`: `flow_link`, `flow_path`, `flow_path_hop`, `signal_account_daily`, `signal_customer_daily`, `baseline_metric_daily`, `baseline_peer_daily`, with their own build log (`build_log_f2`) and catalog (`feature_catalog_f2`). F2 follows one finished F1 build and has one row for each F1 `account_window` or `customer_window` row (baselines: six rows for each customer day). Code: `aml_platform/gold/f2/`; the build-and-prove program: `python -m aml_platform.f2rehearsal`.
- How it is built: in Python, on the computer running the job, from F1's `account_activity` and a few allowed Silver tables, not as Spark SQL. Reason: the matching of money out to money in (oldest first, with a 168-hour limit and used-up amounts), the largest count inside any 7 days and the median-based baselines need loops and state that portable SQL cannot express without procedural code, and the SQLite stand-in is very slow on the equivalent joins. Trade-off: the whole of an F1 build's activity is held in memory (about 4 GB at 6,000 customers), so a much larger dataset or a real Databricks run would need a different execution (the separate Spark proposal), not just a configuration change.
- Rules every value follows: only payment sides recorded by the end of the day are used, not rejected, not reversals and not reversed by then (the F1 rule); windows are by event date. Matching rule `FIFO_168H`: payments out are taken in the order the bank recorded them; each takes the oldest money in that was recorded by then, happened no later than the payment out and at most 168 hours before it, and is not used up; so a link never changes when later data arrives. A path is any stretch of two, three or four payments joined by links, starting at a payment no link produced; it is written on the day its last payment was recorded and typed (`CYCLE`, `SPLIT`, `MERGE`, `CHAIN`) by the links known on that day; at most 50 paths are kept for one start, and if there are more all of them say `truncated` (the work limit is never silent).
- Baselines: for a day D and a measure, the customer's 30-day value is set against 18 windows ending 31, 38, ... 148 days before D (one every 7 days), counting only windows wholly inside the customer's own history (from their first usable payment). The middle and the median absolute deviation give a robust z, cut at plus and minus 10; with no spread the score is empty when the value equals the middle and the cap otherwise. History of under 30 days before the window is `NONE`, 30 to 89 `YOUNG`, 90 or more `MATURE`; a baseline without windows has no score. Peer groups exist only at month ends, where every open customer has a row: person = type and time as a customer; company = type, line of business and time as a customer; a group under 20 members is widened (company: drop the time, then the line of business).
- Differences from the dictionary (PHASE6C_GOLD_DATA_DICTIONARY.md sections A to C): (1) flow_link's key also holds `account_id`. (2) A path is every stretch of two to four payments, not only the longest chain; the first design (longest chains) failed the past-day proof because whether a chain was "complete" depended on later links (C-091). (3) `shared_destination_customers_30d` is not built: it needs the hub marking of group 4b. (4) Added: 3- and 14-day payment counts and money in and out, `cash_conductors_all_accounts` at 7, 30 and 90 days, `shared_device_customers` at 7, 30 and 90 days, `truncated` on paths, `baseline_windows` on baselines. (5) Peers are month-end only. (6) The dwell percentiles are weighted lower quantiles (the first value at which the dollars so far reach the share).
- Late arrivals: a link, a path and every signal for day D use only what was recorded by D, so a late payment appears from its recorded day on and changes nothing earlier. The 30-day lateness horizon was measured against the generated delays: see PHASE6C_G4A_REPORT.md. The LATE and BACKFILL processing modes are 6C-5 and are not built here.
- Checks: the ordinary table rules; one F2 row for every F1 subject-day; six metrics for every customer day; no money matched twice; every linked payment is a recorded side of the account; every path hop is a Silver payment and follows the one before through a link; peer members add up; a second, independent calculation from Silver (its own matching simulation, its own path search) on 100 accounts and customers and every path; and the past-day proof, which rebuilds one day's F2 rows from F1 activity rebuilt from Silver cut after that day.
- Results (2026-12-09, measured; details in PHASE6C_G4A_REPORT.md): A 3,910,161 rows and B 3,915,576 rows; 130 ordinary checks, the independent second calculation and the F2 past-day proof on all 18 month ends of each dataset agree; every Silver and F1 table is exactly as before; the frozen rules reproduce on the old A and B; 2,331 tests passed on `507f543`. Open: the F1 month-end proof (A 11 of 18, B 6 of 18, no failures so far).
- Update (2026-12-11): the open F1 item above is closed: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af`; month ends only. The F2 result above (36 of 36) is separate. The results above were measured before the F2 build change of D-164 (`e8308a9`), and D-164 records that datasets A and B have not been rebuilt. Gate G4a has not been accepted: open requirements include those in PHASE6C_G4A_REPORT.md section 11.
- Who decided: the owner; Claude (the method).
- Update (2026-12-12, D-167, C-096; the lines above are left as written): the peer groups described above changed. A category now holds everyone it describes, a customer is compared with the others only, and at least 20 others are needed; `peer_count`, `peer_median` and `peer_mad` were added by migration M004. The check that peer members add up was replaced, because a customer is now counted in more than one category. The peer figures of the A and B results above were made by the earlier rule, and A and B have not been rebuilt.
- Update (2026-12-13, D-168, C-097; the lines above are left as written): the rule above, "not reversed by then", was not applied to flow links or paths by the code that made the results above. It is now (D-168). The A and B links, paths, hops and the signal values that rest on links were made without it.
- Update (2026-12-13, D-169; the lines above are left as written): the statement above that all of a start's paths say `truncated` when there are more than 50 no longer holds. **D-169 is the current rule for the 50-path limit:** places go by path day, then payment ids, and only the paths dated the day the 50th place was filled are marked. Separately, a chain longer than four payments is cut with no mark; that is unresolved (G4a report, section 11.8).
- Update (2026-12-13; the lines above are left as written): in difference (2), "every stretch of two to four payments" means those counted from a payment that no link produced: the first two, three and four payments of a chain from it. Later stretches of the chain are not paths, and payments after the fourth are on no path of that chain (G4a report, section 11.8).
- Update (2026-12-13, D-170; the lines above are left as written): the four-payment cut called unresolved above is accepted for the present, with a read-only report; see D-170. The depth is to be reassessed with group 4b before the detection framework is frozen.

## D-160 - Datasets 6C-A and 6C-B accepted for development use with recorded exceptions; 6C-4 pre-work and group 4a approved
- Date: 2026-12-09
- Status: Owner decision. Gate G3 is closed on this basis. Local only.
- Decision 1: datasets `c6_a` and `c6_b` are **accepted for development, diagnosis and controlled tuning only, with recorded exceptions; they are not fully accepted.** G3 asked for "all checks pass"; that is not met and the owner waived it for development use. Not an independent-evaluation acceptance (sealed datasets, held-out templates and the freeze do not exist yet) and not a production-readiness statement (`READINESS_REPORT.md`).
- Exceptions that every report using A or B must state: (1) payment counts per customer, pooled mean and median: FAIL (A +34.1% and +34.6%, B +29.7% and +30.0%, limit 10%); (2) payments per customer of individuals, median: FAIL (+21.6% in both); (3) all inconclusive statistical results (A 9, B 8); (4) payment amounts and timing differ between scenario and ordinary customers (for example the median internal transfer 28,946 against 2,397; no limit exists for this, so it is disclosed, not judged).
- Restrictions: no limit is weakened and the payment-count gap is not tuned away. Detection evaluation on A and B includes the volume-signal ablation (the same evaluation with signals that rest on payment counts and volumes removed), so a gain that exists only because scenario customers have more payments shows up. Results on A and B are development numbers.
- Decision 2: Gold F2 is built only on the c6 datasets A and B. DM1 datasets are used only for backward-compatibility tests; DM1 fingerprints, the frozen D3 and D4 rules, the baseline tags and every Gold F1 table stay as they are.
- Decision 3, pre-work of group 4a: C-088 fixed (the past-day proof is rebuilt as of its own day); the proof is run on every month end of both datasets, each in a fresh session; Silver tables that cannot be rebuilt by date are listed; USD invoices have exchange rate 1, a needed rate that is missing makes the evidence incomplete; reference prices are used only if their range started by the day of judgement and covers the invoice's issue date, never a future or current price, and are flagged incomplete when absent (`gold/pricing.py`).
- Decision 4: 6C-4 group 4a only (rolling 3- and 14-day signals, bursts, robust baselines with maturity and peer groups, flow links and paths), additive, with traceability to Silver records. 6C-5 processing modes are not part of it. The proposed 30-day lateness horizon is to be measured against the generated delays before it is called validated. If the SQLite stand-in cannot finish within the stop rules (10 GB free disk, 4 hours), stop and report with measurements and a separate local Spark proposal; the environment is not switched without approval. Stop at gate G4a; 4b needs separate approval.
- Status at the end of group 4a (2026-12-09): item 3 is **not finished**. The past-day proof on every month end is incomplete: dataset A 11 of 18, dataset B 6 of 18, no failure so far; the rest is open (PHASE6C_G4A_REPORT.md section 2). It was run in parallel with group 4a, not before it as ordered. The other pre-work items are done.
- Update (2026-12-11): item 3 is finished. The F1 past-day proof on datasets A and B: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af` (the first by `proofmatrix`, the second by a timing program kept outside the repository that calls the same `gold/checks.cut_off`), so not on one identical code version. The group 4a report records that the two versions make the same comparisons. The F2 past-day proof of group 4a is a separate result: 36 of 36. These are month-end results, not validation of every date. Gate G4a has not been accepted. Evidence: PHASE6C_G4A_REPORT.md sections 2, 3 and 5.
- Who decided: the owner; Claude (the method).

## D-159 - Gold counts a payment behind an alert only from the day it was recorded (fixes C-090)
- Date: 2026-12-09
- Status: Approved by the owner (scope: the two Gold queries, the independent calculator, regression tests, rebuild of Gold for datasets A and B from their saved Silver). Local only.
- Decision: `counterparty_profile.alerted_payments_to_date` (`gold/profiles.py`) and `alert_analytics.payments_behind_to_date` and `amount_behind_usd_to_date` (`gold/analytics.py`) count a payment behind an alert only when `to_date(posted_ts)` is on or before the day of the row. The independent calculator (`gold/reference_b.py`) applies the same rule on the payment's recorded date. A payment with no recorded date is never counted, as everywhere else in Gold (the data holds none behind an alert). The cell descriptions in the catalogue were left as they are, so that the pinned column documentation does not change.
- Why: the stored values used a fact (that the payment exists) that was only recorded after the day. The generator links five late-recorded payments to alerts that were raised before the payment was recorded, in each of A and B (D-152). One of the five in B lies between the alert and the 31 May 2026 month end, and the cut-off proof caught it.
- Options considered: change the generator so that no alert refers to a payment not yet recorded (rejected: it changes the datasets and their fingerprints, and a real system can also learn of a payment through an alert before it is posted); relax the cut-off proof for these two tables (rejected: it weakens a check); count by the payment's event date (rejected: the rest of Gold goes by the recorded date, D-106).
- New program mode: `python -m aml_platform.rehearsal --data <locked dataset> --gold-from <earlier rehearsal folder> --out <new folder>` restores the saved stand-in of an earlier rehearsal, checks that the earlier run is of this dataset (fingerprint), drops only the Gold tables, builds Gold again and runs every Gold check, the second calculator and the past-day proof. Bronze and Silver are not run again; their earlier results are carried over, and every Silver table must hash exactly as it did in the earlier run, both before and after. The earlier folder is only read.
- Trade-off: the past-day proof still examines one month end per build. The two new tests cover both sides of a month end (a payment recorded on the day counts, one recorded the next day does not) and the exact fault of B (event 25 May, recorded 2 June, alert 29 May).
- Who decided: the owner; Claude (the method).

## D-038 - A search or assessment that did not finish is never shown as clear (older application)
- Date: 2026-12-08 (number reserved on 2026-11-26)
- Status: Approved by the owner; written and tested on this computer on `production-hardening`. **Not deployed**: `main` and the app deployed in Databricks still have the fault (C-021), so that app should stay out of use.
- Problem: a failed or cut-off linked-account search was recorded only as a warning, so the run could end as `no_action` with a "low" risk tier.
- Decision, in five parts:
  1. Everything not searched or assessed is listed in `missing_sources`, the field the status rules obey: a source down, a linked-account search that failed or hit a limit, the account's own history cut off, a typology assessment that could not be checked.
  2. The model is told "UNKNOWN", never "none", and code writes those summary sections over whatever the model says. A rule that could not see everything is "not assessed", never "did not flag".
  3. Where something is missing, the tier is "unknown" instead of "low", and the outcome is `incomplete` instead of `no_action`, on every screen, tool and report.
  4. Results saved before this are recognised from their warning texts when shown (`service/completeness.py`). No saved record is edited.
  5. If no outcome can be determined, the run is `failed`.
- Owner's rules: a draft resting on unfinished evidence **cannot be approved**, only rejected or escalated (enforced in `JobStore.decide`, so the page, notebook and terminal tool all obey it). A search that completed and found no record at all is a new outcome, `not_found`, kept apart from a failed search.
- Options considered: a warning banner only (rejected: the outcome, tier and reports would still read as clear); treating every rejected AI match as incomplete (rejected: a match the model could not support with red flags is a finished judgement; only one citing a document or record that was never shown is "unverified"); editing old records (rejected: saved records are evidence); adding a column to the health-check table (rejected: it would change a cloud table; a draft on unfinished evidence is stored there with status `draft_incomplete`).
- Trade-offs: busy accounts that hit a search limit now come out `incomplete` and their drafts cannot be approved; how often is not measured. An `incomplete` result without a draft is "no review needed", so it cannot be marked escalated in the app. A profile or case system outage now also blocks approval.
- Not included (owner's limit): query time limits, alerts, the failing jobs (C-024, C-025), any deployment.
- Tests: full suite on a clean copy of commit `c2a7cf5`: 2,228 passed, 0 failed, 0 skipped, 1 third-party warning; 50 new, none removed.
- Who decided: the owner (the three rules above and the limits); Claude (the method).

### C-070 - Zero invoice features were absent data, not a Gold defect; a silent drop was found
- Date: 2026-12-06
- Symptom: `invoices_overpaid_90d` and the below-range count were 0 for every customer of dataset A.
- Cause: the generated data contains no overpaid or underpaid invoice (553 invoices, each paid exactly in full) and no price below its range (47 are above). Gold counts them correctly: the new practice world has an overpaid invoice and a below-range invoice and Gold counts both. While testing, a weakness appeared: an invoice is left out silently when the exchange-rate table has no row for its issue date, even in dollars. Dataset A has a row for every invoice date, so it was not hit.
- Fix: none to Gold (it is F1). The 6C invoice reconciliation will treat dollars as rate 1 and mark a missing rate incomplete; the generator must produce overpaid, underpaid and below-range invoices (an acceptance check).
- Lesson: a feature that is always zero needs a test on made-up rows before it is called a defect or accepted.

### C-071 - Raising the global generator version would have changed the pilot fingerprint
- Date: 2026-12-06
- Symptom: Found while planning step 6C-2, before any code changed. `GENERATOR_VERSION` is written into the planted-scenario rows of the answer key (`generator/scenarios/base.py`), and the dataset fingerprint covers those rows.
- Cause: The version text is data, so changing the constant to `0.2.0` would silently change the pilot and half-size fingerprints.
- Fix (planned, step 2): a helper `version_for(cfg)` returns `0.1.0` for the default profile and `0.2.0` only for the `c6` profile; new settings fields are left out of the saved settings while they hold their default values.
- Lesson: a version string stored in the data is part of the data; check what a fingerprint covers before changing a constant.

### C-072 - A lock test passed only because the working tree was dirty
- Date: 2026-12-06
- Symptom: The full run on a clean copy failed `test_only_a_clean_known_commit_can_be_locked[]`: locking with an empty commit string succeeded. On my computer, with uncommitted changes, the same test passed.
- Cause: `lock_dataset` used `commit or code_version()`, so an empty commit given on purpose was replaced by the detected commit, which is clean in a clean copy.
- Fix: the detected commit is used only when no commit is given (`commit is None`); an empty, unknown or uncommitted commit is refused. The test was not changed.
- Lesson: a test that depends on the state of the working tree can pass for the wrong reason; the full run on a clean copy found it.

### C-073 - A window of days between customers was measured from the middle, not from the first
- Date: 2026-12-06
- Symptom: A test of "customers who joined within 30 days of each other" found a spread of 47 days.
- Cause: `choose_people` accepted every customer within the window on either side of a starting customer, so two of them could be twice the window apart.
- Fix: the window now runs forward from the earliest customer, so the whole group is inside it. The capacity worksheet was made again (877 customers used instead of 879; the placement counts did not change).
- Lesson: "within N days of each other" is a statement about the whole group; test the spread, not one distance.

### C-074 - "New account" stories were not using new accounts
- Date: 2026-12-06
- Symptom: Found in the capacity review: at the start of a story about new accounts the accounts were 122 days old on average with a 180-day period and 210 days with 365; nobody joined after day 58.
- Cause: the first generator's onboarding stops at day 60 and its start days are drawn without looking at the accounts.
- Fix: c6 customers join through the whole period, and a new-account story's start is chosen from its members' opening days (3 to 59 days old, measured).
- Lesson: a pattern's words ("new", "recent") need a check on the data, not only on the code that chooses the customers.

### C-075 - A template's length was underestimated, so a payment fell outside the period
- Date: 2026-12-06
- Symptom: two batches of seed 62000001 stopped with "payment on day 548 is outside the period".
- Cause: `span_days` ignored the span of crypto purchases and the stagger of chains, rings and one-per-member steps; one look-alike could run 44 days while it declared under one.
- Fix: `span_days` counts them; a scan of every template 40 times found none running past its declared span.
- Lesson: a bound used for scheduling must be tested against what the code really does.

### C-076 - Two checker rules did not fit what c6 stories do
- Date: 2026-12-06
- Symptom: the dry run failed "ownership at most 100%" for three companies and "invoice payment is between its parties" for three payments.
- Cause: (1) a story added an owner on top of the existing one (a real defect of the interpreter); (2) the invoice rule assumed one side of an invoice payment is outside the bank, but two customer companies can settle an invoice.
- Fix: (1) the existing owner keeps only what is left; (2) the rule accepts two accounts when both holders are the invoice's parties, and still refuses a stranger (tested both ways).
- Lesson: run the checker on new kinds of data before trusting that it still means what it says.

### C-077 - Scenario payments were mostly whole dollar amounts
- Date: 2026-12-06
- Symptom: found while preparing the step 5 report: on four batches of c6-dev, 58.9% of scenario payments have no cents against 6.4% of all other payments (the first generator: 12.7% against 6.5% on its half-size set).
- Cause: the c6 interpreter (written in step 4) draws a whole number when a template gives a range of whole numbers, so most scenario amounts are whole dollars. Ordinary payments are drawn to the cent.
- Why the tests missed it: the older checker prints this clue as information and nothing in the c6 tests compares amounts of scenario and ordinary payments.
- Fix (approved, D-151): template amounts are drawn as ordinary payments are; a test holds the two shares within 3 points. Measured on the complete datasets: 8.0% against 6.5% (A) and 8.0% against 6.6% (B).
- Lesson: a new writer of payments needs the same-look test before its data are called ready.

### C-078 - Relatives landed in stories of different typologies
- Date: 2026-12-06
- Symptom: the dry run passed, but both complete development datasets failed one rule: two customers sharing a household phone played stories of different typologies. About 25 further pairs per dataset were tied by a joint account or by owning the other's company, which no check looked at.
- Cause: the planner took each customer once but never looked at their ties.
- Fix: D-151 (connected customers play one typology; the checker covers every kind of tie).
- Lesson: a small dry run does not stand for a whole dataset; run the checker on the full size before saying a step works.

### C-079 - A guard test failed in the full run after a late change
- Date: 2026-12-07
- Symptom: the full run of the remediation commit gave 2,030 passed, 1 failed: the guard listing which files may name DM2.
- Cause: the checker was changed to pick the c6 invoice rule by data model, and only the c6 test files were rerun before committing.
- Fix: the guard's list includes the checker, and it now asserts that Bronze, Silver, Gold, detection and cloud code never name DM2.
- Lesson: after a change to shared code, run the guard tests too, not only the tests of the feature.

### C-080 - Moving one random draw changed every dataset, the first generator's included
- Date: 2026-12-07
- Symptom: the step 6 datasets had a few more or fewer rows than step 5's, though only recording dates were meant to change; the pinned half-size fingerprint no longer matched.
- Cause: the draw of the posting hour was moved below the row's other random values, which changes the order of draws for every profile. Found before any commit.
- Fix: the draw is back in its old place, with a comment saying why; both DM1 fingerprints match their pins.
- Lesson: the order of random draws is part of the data; after any change to shared generator code, check the pinned fingerprints before anything else.

### C-081 - A few records pointed at a payment that had not arrived
- Date: 2026-12-07
- Symptom: loading the dry run as known at the cut-off, Silver held 2 crypto records in quarantine (their payment was in the late file).
- Cause: only the payments were split between the ordinary and the late files.
- Fix: records that point at a late payment go with it; at the cut-off nothing refers to anything not yet arrived (tested).
- Lesson: splitting data by arrival needs the references split with it.

### C-082 - After adding the calendar, any cash deposit outside business hours belonged to a story
- Date: 2026-12-07
- Symptom: comparing story and ordinary payments **type by type**: no ordinary cash deposit fell outside 9-17, 39% of story ones did (about 800 per dataset); story wires fell on closed days 28% of the time against 4%.
- Cause: step 7 gave ordinary payments the bank's calendar but stories only partly (the middle payments of a series). The pooled figures (weekend, night) looked mild and hid it.
- Fix: every story payment goes through the same rules, a day only moving forward, with money never leaving an account before it arrived; a checker rule (cash in business hours, stories included), a test, and a by-type table in the validation. After the fix: 0% and 0%; wires 4.2% against 4.3%.
- Lesson: a new rule for ordinary data must reach the planted data in the same change, and clues must be looked for inside each payment type, not only over all payments.

### C-083 - The dry run was too small for the sharing rule
- Date: 2026-12-07
- Symptom: the 5,000-payment dry run failed "no incidental sharing": two outside people had only 2 ordinary users.
- Cause: after the step 7 changes moved which customers were drawn, so few ordinary payments went to some outside parties that two stories made up their only users. Preferring untouched parties in stories did not help and was removed.
- Fix: the dry run has 10,000 payments (no incidental sharing on four seeds); the loading tests keep 5,000 to stay quick.
- Lesson: a rule that counts ordinary users needs enough ordinary activity; the dry run stands for the shape of the data, not for its statistics.

### C-084 - Unfinished stories broke code that assumed every step happens
- Date: 2026-12-07
- Symptom: a story cut at the end of the data stopped the run with a type error: a payment named an invoice that was never issued.
- Cause: later steps refer to earlier ones, which an unfinished story may not have.
- Fix: a missing invoice means the payment, the shipments and the crypto sale that depend on it are not written; promises are not checked for unfinished stories; a test covers it.
- Lesson: "cut at the end" must be applied to everything that depends on what was cut.

### C-085 - The planned reading material and way of starting the writer would have exposed detection to it
- Date: 2026-12-07
- Symptom: found while preparing step 8, before any folder was built. (1) The access plan listed the public typology notes as safe, but they carry "How this project's detector maps to it" sections with limits. (2) A helper started from the development session would be given the project's instructions and memory, which hold detection results.
- Cause: the plan of step 0B was written from the notes' titles and without considering what a helper inherits.
- Fix: the notes are cleaned by the builder, which refuses forbidden text; sessions are started separately in their own folders, and the audit voids a record that holds the project's instructions or memory.
- Lesson: check the contents of every file handed over, and what a new session is given without asking.

### C-086 - The first start command would not have worked as described
- Date: 2026-12-07
- Symptom: found when testing the restrictions: (1) restricted mode did not give the session the folder's `CLAUDE.md`, so the writer would have started without its instructions; (2) the standalone program's sign-in on this computer had expired.
- Cause: I described the command from the program's help text without running it.
- Fix: the instructions are passed with `--append-system-prompt-file`; the probe checks they arrive; the owner is told to sign in first.
- Lesson: a command handed to someone is untested until it has been run; run it against a stand-in when the real run is not allowed.

### C-087 - I reported that detection does not use the new identifiers; the fast path does
- Date: 2026-12-08
- Symptom: in the step 9 practice run the fast path blocked 14 payments, which needs an identifier match.
- Cause: the step 7 assessment was written from a search for reads in the findings code and missed `screening.authoritative_matches`, which the fast path uses; the sentence was then repeated in the step 7 and 8 reports.
- Fix: the statements are corrected where they stand. The slow path still uses no identifier or alias.
- Lesson: "nothing reads X" is a claim about every path; search for the column names across the whole package before writing it.

### C-088 - Gold's past-day proof failed every row on a quiet Sunday
- Date: 2026-12-08
- Symptom: at 2,000 practice payments the cut-off proof reported 754 of 754 account rows different, and the same for eight other tables.
- Cause: the proof picks the second month end without asking whether anything was recorded that day. 31 May 2026 is a Sunday with no record, so the rebuild stops on 29 May and the stored rows of the 31st look missing. With DM1 data every day has records, so it never showed.
- Fix: NOT FIXED (step 9 changes no Gold code). The same proof passes on month ends with payments; the practice run reports both.
- Lesson: a proof that chooses its own sample must choose one that can be proved.

### C-089 - The first version of the D-038 fix still had places that read as clear
- Date: 2026-12-08
- Symptom: after the main fix and its tests passed, three places still looked settled: the side-by-side view on the page said "Typologies matched: none" for an account nothing was assessed on; the web list and report views labelled a failed or unfinished job as evidence-complete; the weekly check stored a draft built on unfinished evidence as a plain `draft_ready`.
- Cause: each is a second place that works out the same answer its own way; the tests covered the main path.
- Fix: all three fixed, with tests. Found by looking at the real page in a browser with made-up records, and by comparing the report SQL (run in local Spark) record by record with the web list.
- Lesson: "never shown as clear" is a claim about every screen and report; open each one.
- Related: D-038, C-021

### C-098 - Later data changed which earlier paths were kept, and both calculators agreed
- Date: 2026-12-13
- Symptom: none in use (no detection code reads F2, and the old A and B builds marked no path). Found while the D-168 work was reviewed.
- Faults: with more than 50 paths from one starting payment, places went in the order of payment ids over every link, so a later link could push out a path of an earlier day (in memory: 50 paths of one day became 49); `truncated` was one value for the whole start, so later data rewrote the marks of earlier days.
- Cause: the limit was applied to the whole set with no regard to date. The second calculator was written from the same description. The one test of the limit used a single day and checked only the count and the mark, and the practice data never reaches the limit. The same family as C-091.
- Fix: D-169.
- Lesson: a limit is a choice between rows, so it needs its own no-look-ahead case; agreement between two calculators does not show it.
- Related: D-161, D-169, C-091

### C-097 - Flow links were written from money already reversed, and both calculators agreed
- Date: 2026-12-13
- Symptom: none in use (no detection code reads F2). Found while the second calculator was being completed: money in on 1 May, its reversal recorded on 2 May, was still linked to money out on 3 May.
- Faults: link matching left out rejected payments and reversals themselves, but not payments that had been reversed; paths could hold such money. The forwarded-share signals left it out, so signals and links disagreed: in a practice case the share read 0.0 where it should have read 1.0.
- Cause: D-161's rule "not reversed by then" was applied where the signals read the links and not where the links were made. The second calculator was written from the same reading, and no check looked.
- Fix: D-168.
- Lesson: two calculators agreeing does not show that a written rule is applied; each rule needs its own hand-worked case.
- Related: D-161, D-168

### C-096 - A widened peer group held only the leftover customers, and the second calculator agreed
- Date: 2026-12-12
- Symptom: none in use (no detection code reads F2). Found when hand-worked tests were written for values that had none: of 23 people, 2 new ones were widened to "all individuals" and compared with a group of 2, although the column said the group was widened until it had 20 members.
- Faults: a category's size was counted over everyone it described, but its figures were worked out only from the customers given to it; and every customer was part of their own comparison.
- Cause: the rule was written as "merge a small group into a wider one" without saying who the wider group holds. The builder and the second calculator read it the same way, and a check required each customer to be counted in exactly one group, so all three agreed.
- Fix: D-167.
- Lesson: a second calculator written from the same reading of a sentence checks the arithmetic, not the reading. A value worked out by hand from what the column promises found it in one test.
- Related: D-161, D-167

### C-095 - An F2 build given another session's SQL runner could add rows to a different build, and three smaller faults
- Date: 2026-12-11
- Symptom: none in use: every F2 program makes its runner from its own session. Found while the S3 code was uncommitted (it still is, as written), by reviewing it and by removing safeguards one at a time, and reproduced in the stand-in.
- Faults: (1) the shared Bronze append puts rows into a view in one session and inserts in the other, from whatever that one appended last: a rolled-back build's `flow_link` went from 7 to 14 rows, and in a constructed case a `SUCCEEDED` build's catalog from 115 to 230 and it was still served (the 7 and 14, and that it was still served, come from one-off probes; the repository test reproduces both cases, and shows 7 to 8 rows for the first because it writes one row a batch). (2) An interrupt between taking the writer's place and the `try` block left the database marked busy. (3) A log line was read from a view with a fixed name, so under the same misuse an earlier line could be written again. (4) A new check on the build number hid the status check from its only test, which then passed with the status check removed.
- Cause: two arguments were assumed to be one session; the place was taken outside the `try`; one view name served every call; a test case differed in two ways at once.
- Fix: D-166 points 6 and 7; the test case now differs in its status only. The shared append itself is unchanged.
- Lesson: here "cannot happen" was only believed until a test tried it, and a new check had hidden an older one from its test.
- Related: D-164, D-166, C-093

### C-094 - The migration framework could drop a table it had not created, and could misreport its history
- Date: 2026-12-10
- Symptom: none seen in use (no program outside the tests ran it). Found while designing step S2 and reproduced.
- Faults: applying M002 alone also created the finding tables; a roll-back dropped a table that existed before, with its row; an edited definition made a roll-back drop another table; history rows could be deleted; a roll-back against a catalog this project did not make created a registry table there; reading the status created one; a column of the wrong type was recorded as applied; two events in the same second gave the wrong status.
- Cause: nothing recorded which tables a migration owned, history was ordered by time, and the registry table was neither protected nor checked.
- Found later, during the owner's reviews of the fix: an old registry with a `sequence` column added by hand was not recognised, and a refused apply added a rule to it; look-alike triggers counted as append-only; a half-applied migration could be rolled back with an edited definition.
- Fix: D-165.
- Lesson: "append-only" written in a document is not a safeguard until code enforces it and a test tries to break it.
- Related: D-141, D-165

### C-093 - A stopped Gold F2 build could be marked succeeded with rows missing
- Date: 2026-12-10
- Symptom: none seen in a run. Found in a read-only design review of group 4a.
- Cause: when a build was resumed, any table that already held at least one row for it was skipped as finished. Rows are written in batches of 100,000, so a stop between batches left part of a table, and the next run marked the whole build succeeded.
- How it was shown: the 14 first new tests all failed on the old `gold/f2/build.py`.
- Fix: D-164. The owner's review of the first fix found that one instant written two ways (`.5` and `.500000`, or another time offset) compared as different; times are now compared as instants.
- Not checked: whether any saved build of datasets A or B holds such a gap (saved data was not opened).
- Lesson: "has rows" is not "is complete".
- Related: D-164, D-161, D-107

### C-092 - The past-day proof matched sessions the wrong way round and read every payment once per session
- Date: 2026-12-10
- Symptom: the F1 past-day proof grew much faster than the data: 41 s for the first month end of dataset A and 6,921 s for 28 February 2027, so the month-end matrix could not be finished within the four-hour limit.
- Cause (the largest part): one statement, the match of payments to online sessions (`gold_ti_session`), took 344 of 421 s at 30 June and 854 of 1,217 s at 31 August. The proof reads Silver through views cut off after the day, and SQLite then started from the customers, looked up each customer's sessions and, for every session, read all outgoing payments. The normal build starts from the payments, so it never showed there.
- How it was found: timing each SQL statement of two proofs with a wrapper outside the project, then comparing query plans on empty tables.
- Fix: D-163, one index on the session id in the stand-in. Not a change to the proof or its results.
- Not settled: whether the rest of the proof grows too fast, and whether the late month ends now fit within four hours.
- Lesson: when a slow program is only "slow with more data", time its parts before estimating; and a plan seen in one program is not the plan of another that reads the same tables through views.
- Related: D-163, C-088, D-160

### C-091 - The first path design failed the past-day proof: a "complete chain" depends on later links
- Date: 2026-12-09
- Symptom: the F2 past-day proof on 1 May 2026 in the practice world reported one differing path.
- Cause: the first design wrote only the longest chain from each start, typed by all the links of the build. Rebuilt as of 1 May, the chain P01 to P02 was complete and a chain; in the full build it was not written (P01 was later paid on twice more, so the longest chains were others) and its type had become SPLIT. So the same path row depended on the future.
- Fix: every stretch of two to four payments is a path, written on the day its last payment was recorded and typed by the links known on that day (D-161). Practice values and tests now state the type each path has on its own day.
- Lesson: "longest" and "complete" are questions about the future. A row that is written once on its day may only say what was known on that day.
- Related: D-106, D-161

### C-090 - Gold's past-day proof failed on dataset B: two values counted a payment that was not yet recorded
- Date: 2026-12-09
- Symptom: the 6C-3 rehearsal of dataset B (6c3_rehearsal_b) finished every stage, but the past-day proof for 31 May 2026 reported two differing rows: `counterparty_profile` CPY_H85FRDYTX500S187, `alerted_payments_to_date` stored 1, rebuilt 0 (1 of 3,930 rows); and `alert_analytics` FUNDS_MOVEMENT, `payments_behind_to_date` 78 against 77 and `amount_behind_usd_to_date` 171,056.79 against 169,510.13 (1 of 8 rows). Dataset A passed the same proof (and everything else).
- Cause: one payment (TXN_KB94H1GGNA18WWFR, USD 1,546.66) happened on 25 May, was recorded on 2 June, but is linked to an alert raised on 29 May. The two values count the payments behind alerts raised by the day without asking whether each payment had been recorded by that day (`gold/profiles.py` and `gold/analytics.py`, mirrored in `gold/reference_b.py`). The proof rebuilds the day from Silver as recorded by 31 May, where that payment does not yet exist. So Gold used a fact that was recorded after the day. The data holds five such links in A and five in B (a late-recorded payment linked to an alert raised before it was recorded, D-152); only B has one that straddles a proof month end.
- Kind: correctness, not speed. Both rehearsals finished inside the four-hour limit (A 14,160.9 s, B 9,499.3 s).
- Fix: D-159 (2026-12-09): a payment behind an alert counts only from the day it was recorded, in both Gold queries and in the second calculator; Gold rebuilt from the saved Silver of A and B. The datasets, their fingerprints and every validation rule are unchanged. Results: see docs/platform/PHASE6C_STEP3_REHEARSAL_REPORT.md.
- Lesson: the cut-off proof checks one month end only; the same weakness exists on any month end that falls between an alert's date and its payment's recording date.
- Related: D-152, C-088, D-158

## Challenge log

### C-069 - The new datasets were refused by Bronze's fixed row totals
- Date: 2026-12-06
- Symptom: A new dataset made with another seed passed the generator's checks, but the Bronze load stopped with "Bronze holds 160933 of its rows, not 160363".
- Cause: The loaders hold the saved dataset's totals as fixed numbers on purpose, so that a wrong release cannot pass. Every dataset with another seed has other totals.
- Fix: Only for rehearsing on this computer, a scratch script takes each total from what the step actually loaded. No project code was changed; the loaders keep their fixed totals for Databricks.
- Lesson: "Run on another dataset" is not free here; a Databricks run on a new dataset would need its own, owner-approved totals.
- Related: D-095, D-130

### C-068 - The first scoring counted every innocent look-alike as laundering
- Date: 2026-12-06
- Symptom: The first scoring run printed 18 laundering stories for each pattern and "0 of 0" look-alikes, where the data should hold far fewer laundering stories and many look-alikes. The whole table was wrong and was not used.
- Cause: The answer key stores its yes/no flag as text. The scoring code turned the text "False" into yes, because any non-empty text counts as yes in Python. The test answer key used real booleans, so no test could see it.
- Fix: The flag is read strictly: the usual text forms are accepted and anything else stops the scoring (`metrics.truthy`). The test answer key now stores text, as the real one does; the old code fails three tests and the new code passes. The detection rules, limits and findings were not touched, so the saved findings stay valid. The wrong output was set aside, not deleted.
- Lesson: A made-up answer key in tests must be stored the way the real one is.
- Related: D-123

### C-067 - A busy account took 5 seconds to decide
- Date: 2026-12-06
- Symptom: The test data's accounts are quiet, and decisions took under a millisecond. A made-up account with 10,000 payments in 30 days took 5.3 seconds for the first decision of a day; with 3,000 it took 0.3 seconds.
- Cause: For each payment out, every earlier payment of the account was searched for the latest money in.
- Fix: Money in is put in order once and searched backwards from the payment's moment; two other repeated look-backs are remembered once their day is over. The same account now takes 99 ms, then 26 ms. A test counts the searching.
- Lesson: A speed measured on small, quiet data says little. Measure with the biggest case that could arrive.
- Related: D-125, D-129

### C-066 - Reading the finished 6A code again found three more faults
- Date: 2026-12-06
- Symptom: None seen in any run; found by reading the code before the first scoring.
  1. The replay gave the fast path all of a day's online sessions before that day's first payment, so a decision could use a session that had not happened yet.
  2. A listed customer was blocked only as an account's primary holder, not as a joint holder.
  3. A run that stopped after writing evidence and scores but before the findings would write both again when repeated.
- Fix: Sessions are given in time order; every primary and joint holder is checked; rows already written are left out. The fast path's code is now part of the detector version, and its saved decisions are refused for scoring if made by other code.
- Lesson: Comparing facts at the end of each day with Gold cannot show what a decision in the middle of the day knew. That needs its own test.
- Related: D-125, D-128

### C-065 - A long run would have been labelled with code it did not run
- Date: 2026-12-06
- Symptom: While the first full-size detection run was still building its input, rule-side files were edited. The run had loaded the old code but worked out its version code from the files later, so it would have saved old results under the new code's name.
- Cause: The version was computed when the run recorded its findings, not when the code was loaded.
- Fix: The version is taken as the code is loaded, with a test. The affected run was stopped after its input was saved, and its results are not used.
- Lesson: A label saying which code made a result must be taken from the code that is running.
- Related: D-123

### C-064 - Three planted mistakes went unnoticed
- Date: 2026-12-05
- Symptom: In the end-of-phase review, 3 of 8 mistakes planted in stage 5B's statements were caught by nothing: counting an ownership before it began, counting reversed payments in the pattern values, and counting closed accounts as open.
- Cause: Neither the practice world nor the small test data held a case where the mistake changes a value. The code itself was right.
- Fix: The practice world got an ownership starting after the month end, an account closed before it and a reversed payment to a property firm; three tests plant the same mistakes.
- Lesson: A check proves only what its data can show. After building checks, break the code and see.
- Related: D-109

### C-063 - The same data gave a value differing in its 17th digit
- Date: 2026-12-05
- Symptom: Run 655013500997512 built all of Gold and passed its 404 checks and the second calculator, but rebuilding 31 May without its future gave other values in 2 of 696 payment signs. The run is recorded as failed checks. The same rebuild had passed on this computer.
- Cause: One column divides by an average of DOUBLEs. Spark adds in no fixed order. The two rows themselves could not be looked at (nothing saves them), so the cause is shown, not read off them: 469 of the 696 rows have a ratio whose last digit depends on the order of adding, and real Spark on this computer gave 3 different answers for one row's 19 amounts as built, and 1 answer when added exactly first.
- Fix: D-118. The next run's rebuild showed no differences (run `668947616884496`).
- Lesson: The practice database on this computer adds in a fixed order, so it cannot show this. The practice world is too small to show it either.
- Related: D-109, D-118

### C-062 - The first Databricks run of 5B failed: the practice world was half old
- Date: 2026-12-05
- Symptom: Run 391583498844524 failed after about 16 minutes of running with `KeyError: 'R01'`, a made-up payment of the practice world.
- Cause: The practice area still held stage 5A's made-up rows. The practice writes only into empty tables, so the payments added for 5B were never written, while the new tables that refer to them were.
- Reproduced: building 5A's practice with the 5A code and then running 5B's practice on it gave the same error on this computer.
- Fix: D-117. Also rehearsed on this computer: the whole 5B job on top of a finished 5A job succeeds, and 5A's build stays unchanged.
- What it changed in Databricks (read-only look before and after): nothing removed; the real 5A tables, Silver and Bronze unchanged; 8 new empty tables in `gold`, the new empty `gold_sensitive`, and new tables and rows in the practice area. The real build had not started.
- Lesson: Every local test started from an empty place. A run in Databricks starts from what earlier runs left; rehearse that.
- Related: D-109, D-117

### C-061 - The practice database stood still again, on the 5B steps
- Date: 2026-12-04
- Symptom: The full-size practice printed nothing new for about 19 minutes. Small data had passed in seconds.
- Cause: As C-058: the new working lists of 5B were not told to be computed once and indexed. A related slow check re-worked the month ends for every row (80 seconds even on small data).
- Fix: All of 5B's working lists are kept and indexed in the stand-in; the check defines the month ends once. The whole step then took under 8 minutes. The rebuild-without-the-future proof also no longer rebuilds a table that stored no row for that day.
- Lesson: Writing the warning down (C-058) was not enough. A test-size run that is quick says nothing about full size.
- Related: C-058, D-109

### C-059 - Gold 5A could use a payment before the bank had recorded it
- Date: 2026-12-04
- Symptom: Found while writing the second calculator for 5B. On a made-up case, a cash deposit recorded four days late changed an earlier day's "new cash places" from 2 to 1. The rebuild-without-the-future proof caught it (1 row each in the account and customer totals).
- Cause: Two look-backs ignored the day of recording. The practice world only had a payment recorded one day late, which cannot trigger it.
- Fix: D-115, and the four-day-late case is now part of the practice world.
- Effect on what ran in Databricks: none expected. The flaw needs a payment recorded 2 or more days late; in the input data every payment that went through was recorded the same day or one day later (measured: 113,434 and 5,949).
- Lesson: A time trap in test data must be as bad as real data could be, not as bad as today's data is.
- Related: D-106, D-115

### C-060 - "Unknown" where the truth was zero
- Date: 2026-12-04
- Symptom: The second calculator disagreed on 93 of 651 sampled pattern rows: the paid-for-property-and-luxury ratio was empty in Gold and 0 in Python.
- Cause: A customer with no payments in the window had no totals row, and the SQL added two empties.
- Fix: No payments means nothing paid: zero.
- Lesson: The second calculator earns its cost; the hand-worked world had no such customer.
- Related: D-109

### C-057 - Real Spark refused a check the practice database accepted
- Date: 2026-12-04
- Symptom: On real Spark the practice stopped at "Correlated subqueries in the join predicate cannot reference both join inputs".
- Cause: The check that recalculates totals asked, inside a join condition, whether a reversal existed. SQLite allows that; Spark does not.
- Fix: Each payment is first given the day it was undone, then joined to the days.
- Lesson: Run every statement on the real engine before paying for a cloud run. This one would have failed there.
- Related: D-109

### C-058 - The practice database stood still on the full data
- Date: 2026-12-04
- Symptom: Building the account totals on the 6,000 customers made no progress for more than 20 minutes.
- Cause: SQLite computed a shared list again for every account joined to it. Spark and the SQL itself were not at fault.
- Fix: The stand-in now computes such lists once and indexes them. The whole Gold step then took under 4 minutes, and the Gold tests fell from about 3 minutes to 36 seconds.
- Lesson: When a run is silent, time each step on its own before guessing.
- Related: D-109

### C-053 - The first Gold plan would have used the future
- Date: 2026-12-03
- Symptom: Plan version 1 counted a payment on the day it happened. The owner asked whether the plan was really the best; on the second look this was wrong.
- Cause: The day a payment happens and the day the bank records it differ for 4.9% of completed payments.
- Fix: D-106.
- Lesson: Before building on dates, count how often the two dates differ.
- Related: D-106, D-110

### C-054 - Real Spark refused what the SQLite stand-in accepted
- Date: 2026-12-03
- Symptom: The practice passed in SQLite; on real Spark the test adapter refused a decimal going into a DOUBLE column.
- Cause: SQLite barely checks types; the adapter was also stricter than a real insert.
- Fix: The adapter converts as a strict insert does, and the SQL names the DOUBLE type itself.
- Lesson: A stand-in proves logic, not that the real engine accepts it.
- Related: D-109

### C-055 - The "rebuild without the future" proof computed the same thing over and over
- Date: 2026-12-03
- Symptom: The practice on real Spark, a dozen rows, was still running after about 15 minutes with over 3,000 seconds of processor time, and was stopped.
- Cause: The rebuilt activity was only a view, so every statement that read it, directly or through other views, computed the whole chain again.
- Fix: It is computed once into `gold.proof_activity` and read from there.
- Lesson: Spark does not remember a view's result. Save what is read many times. In Databricks this would have used the daily quota.
- Related: D-109

### C-056 - Three weaknesses found in review, before any run
- Date: 2026-12-03
- Symptom: (a) After a failed run caused by wrong code, a corrected run would have kept the wrong build as "done". (b) A practice stopped while writing its made-up rows would write some twice. (c) The incomplete-Silver gate looked only at successful Silver runs, ignoring a later failed one.
- Cause: Restarts were only tested for the real build, not for these cases.
- Fix: (a) The build is tied to the code too. (b) Only empty practice tables are written. (c) The latest Silver run must itself have succeeded.
- Lesson: Ask of every "already done" shortcut: done by which code, from which data?
- Related: D-107, D-111

### C-046 - The rehearsal and the stand-in found two bugs the plan did not show
- Date: 2026-11-28
- Symptom: (a) The first audit event was refused: the design requires `previous_hash`, and the first event had none. (b) On the 6,000-customer copy, loading again counted 4 files as new and the once-only check failed.
- Cause: (a) The chain had no starting value. (b) Some input files hold no rows, so they leave nothing in a table and looked never loaded.
- Fix: (a) The first event names a fixed starting value. (b) An empty file is verified but has nothing to load, and the check accepts zero rows for it.
- Lesson: A stand-in that really runs the SQL and enforces table rules, and a rehearsal on the full-size copy, find what small made-up cases miss.
- Related: D-091, D-092

### C-047 - A Bronze step that stopped part way could not be finished
- Date: 2026-11-28
- Symptom: Found in review, before any run. Run 2, started again after stopping part way, refused: Bronze held more rows than run 1's total. Run 1, started again, loaded the rest but was judged failed, because it had loaded fewer rows than a first run.
- Cause: Both rules assumed a first, uninterrupted run. The tests stopped and restarted the loader, not the whole step.
- Fix: The earlier step's own files must be complete; the pass mark is rows already there plus rows loaded. Tests now stop each whole step and run it again.
- Lesson: Test the restart at the level that will really be restarted. A stop is likely when a shared daily quota can end a run.
- Related: D-091

### C-048 - The first practice showed Silver waiting for itself
- Date: 2026-12-01
- Symptom: On the first run of the practice, customers and counterparties were never loaded, and every payment waited for a counterparty.
- Cause: Customers and counterparties also fill a restricted table that points back at the main table. The unit counted that pointer as a parent to wait for, so the unit waited for itself.
- Fix: A restricted table's pointer to the main table of its own unit is not waited for (they are written together); it is still checked afterwards. A test covers it.
- Lesson: Run the whole flow on a small made-up case before the full data; this showed in 0.1 seconds.
- Related: D-096

### C-050 - A payment with no exchange rate was rejected for good
- Date: 2026-12-01 (found in the Phase 4 review, before any Databricks run)
- Symptom: A payment whose day had no rate, and none in the 7 days before, was quarantined with a final rule and never looked at again, even if the rate arrived in a later part.
- Cause: A missing rate was treated as a rejected value, not as a missing parent like every other link.
- Fix: The rule is now `MISSING_PARENT:fx_rate`: the payment waits and is retried each run, then loaded and marked FIXED. The practice shows a rate that arrives later (it prices a waiting payment) and a payment that never gets one (it keeps waiting).
- Lesson: Ask of every rejection: can the missing thing still arrive? If yes it is waiting, not rejected.
- Related: D-097, D-101

### C-051 - A review finding of mine was wrong (withdrawn)
- Date: 2026-12-02; withdrawn 2026-12-03
- What I claimed: that the practice would pass even if a personal value were stored as its own token, so I added a second run of the blocking checks.
- What is true: I had not run the old practice with that break. When run on 2026-12-03, the old practice **failed**: its tampering step requires exactly the two planted failures, and the token checks failed too. The added step only repeated work, which would have cost time in Databricks, and was removed. The test for the token break stays.
- Lesson: Show that a gap really lets something through before calling it a finding.
- Related: D-100

### C-052 - The first Silver run in Databricks failed: the workers did not have our code
- Date: 2026-12-03 (run 220006704288324)
- Symptom: The tables were created, then the first practice build stopped with `PythonException ... ModuleNotFoundError: No module named 'aml_platform'`.
- Cause: The upload puts our code on Databricks' main computer only. The typing and token functions were sent to the worker computers by name, so a worker tried to import our code. The stand-in runs everything in one place and could not show it. I had listed this as "not proven" but had not tested it.
- Fix: The functions are sent whole (`register_pickle_by_value` of the transform module, in `transform.register`), and the job asks the workers to run two of them before it creates anything. A test sends them to a separate Python that cannot see our code (and shows the old way fails with the same message). Fewer statements are asked where there is nothing to do, and the run's time limit is one hour.
- Lesson: When code runs in more than one place, test it where it does not have the code. The laptop could have shown this with one separate process.
- Related: D-098, D-103

### C-049 - Two of my "the practice must fail" tests did not test what they said
- Date: 2026-12-01
- Symptom: One test expected the practice to report a wrong answer, but the table's own required-value rule stopped the load first. Another switched off one function while a second function still made the same decision.
- Cause: The pretend faults were not complete breaks.
- Fix: The test accepts either way of stopping (a wrong answer or a refused row, both stop the run) and the no-zone test switches off both functions.
- Lesson: A test that tries to break something must break the whole decision, not part of it.
- Related: D-100

### C-045 - Hint tests fail by chance at small sizes, and two facts also lean for real
- Date: 2026-11-28
- Symptom: With 6,000 customers three hint tests were outside their limits, and from 10,000 such a test stops acceptance.
- Cause: Mostly the few laundering customers (facts with no lean were outside 7 of 40 times at 4,000). KYC rating (0.562) and company volume (0.451) also lean for real, inside the limits, because of which customers some patterns need.
- Fix: None. Measured on 40 throwaway datasets; the owner chose to change nothing now (2026-11-28). The test rule is still open and matters before 10,000 customers.
- Lesson: One dataset cannot tell a built-in hint from chance; averaging many datasets can.
- Related: D-085, D-088, docs/platform/NORMAL_DATABRICKS_PLAN.md section 13

### C-044 - The normal data sometimes could not be built, and single tests hid how often
- Date: 2026-11-27
- Symptom: "not enough eligible customers" for the shell company or trade pattern. With 4,000-customer parts, 10 of 10 single parts built, but 3 of 10 two-part runs failed.
- Cause: Too few companies per batch, first because of the part size, then because small companies rarely shared an office.
- Fix: D-084 and D-086. A sweep repeating only the choosing step over 60 datasets showed 18 failing before the fix and 0 after.
- Lesson: A handful of successful builds does not show a failure rate; test the failing step over many seeds.
- Related: D-084, D-086

### C-043 - Data could not be added without changing what existed
- Date: 2026-11-27
- Symptom: A 500-customer set and the 1,000-customer pilot differed in 20 of 23 tables of the same batches; half the account ids differed.
- Cause: Account positions, transfers to other customers, story dealing and past-case shares used the TOTAL size. Two more would have appeared with parts: later parts getting fewer past cases, and hint tests that would never start blocking.
- Fix: D-074 and D-075. The pilot's fingerprint is unchanged and is now a fixed test.
- Lesson: "Safe restart" and "can grow" are different properties; test growth before promising it.
- Related: D-058, D-059

### C-042 - Answer-key facts were saved where detection can read them
- Date: 2026-11-27
- Symptom: 41 quality results about the answers, and run-record totals giving exactly 2,428 answer rows, under `monitoring` (laptop and live pilot).
- Cause: All results and all row counts were saved in one place. Earlier checks looked for answers in the input files, not in what the pipeline records about itself.
- Fix: D-070. The live pilot tables are unchanged (deleting needs approval).
- Lesson: Check every place a reader can see, including logs, counts and monitoring, not only the data.
- Related: D-045, D-066

### C-041 - A run could be called a success without proof
- Date: 2026-11-27
- Symptom: With a pretend Databricks: failed or missing results were recorded as `succeeded`; a possibly running job did not block another.
- Cause: The launcher trusted the job's ending state. The tests asked what happens when Databricks reports failure, not when it reports success wrongly or not at all.
- Fix: D-071.
- Lesson: "It finished" and "it passed" are different facts.
- Related: D-069

### C-040 - Matching row counts did not prove matching data
- Date: 2026-11-27
- Symptom: A pretend Spark that changed a value was not noticed, and the "same fingerprint" claim did not cover the saved files.
- Cause: The fingerprint is made from rows before saving.
- Fix: D-072; the live files were compared once and are identical.
- Lesson: Know exactly which step a proof covers.
- Related: D-068

### C-039 - The Databricks generator is far slower than the laptop
- Date: 2026-11-26
- Symptom: About 30 s to write each batch of 250 customers in Databricks, against under 1 s on the laptop. Estimate for 20 million payments: about 33 hours of writing.
- Cause: UNKNOWN (not measured). Likely: about 20 small separate Spark writes per batch.
- Fix: NOT FIXED. Options A to D in the Databricks report; the owner chooses.
- Lesson: A design that is correct at pilot size can be unusable at full size; measure time per piece early.
- Related: D-058, D-068

### C-038 - Real Spark refused a setting the pretend Spark required
- Date: 2026-11-26 (first Databricks run)
- Symptom: `[UNSUPPORTED_OPERATION] errorifexists is not supported.` at the first write.
- Cause: This workspace's Spark Connect refuses the mode name `errorifexists`, although the documentation lists it. The test double was written from the same wrong assumption.
- Fix: The owner approved it; the mode name is now `error`, and the pretend Spark refuses what real Spark refused. The next two runs succeeded.
- Lesson: A pretend system only repeats what its author believes; only the real one can correct that. The same lesson as C-025.
- Related: D-068, D-069

### C-037 - The first Databricks tests missed two unsafe changes
- Date: 2026-11-26
- Symptom: All 41 new tests passed at once. With safety bugs planted in a copy, they caught 10 of 12; "Spark replaces existing data" passed unnoticed.
- Cause: The pretend Spark accepted any write mode. The second "miss" was a planted change in code that receipts never use.
- Fix: The pretend Spark rejects every mode except never-replace; the second bug was planted in the right place. Both are now caught.
- Lesson: A pretend system must refuse what the real one must never be asked to do.
- Related: D-069

### C-036 - The tests missed planted bugs
- Date: 2026-11-26 (Phase 2 review)
- Symptom: With bugs planted in a copy of the code, the tests caught 11 of 15. Unnoticed: rows no longer shuffled, planting changing a customer's risk rating, laundering always taking the first eligible customers, and laundering picking first.
- Cause: The design rules for fairness had no direct tests; they were only visible through weak statistics.
- Fix: Direct tests for the first three. The fourth has no effect, because picks are random draws from the eligible group.
- Lesson: A passing suite says nothing until you have seen it fail for the bug you care about.
- Related: D-045, D-061

### C-035 - The evidence claim was stronger than the evidence
- Date: 2026-11-26 (Phase 2 review)
- Symptom: 144 of 144 stories passed, but only when judged on the payments the answer key lists.
- Cause: The checker was given exactly the payments that make up each story.
- Fix: A second, whole-account view is reported. Checks that crashed or assumed the order of payments on wider data were guarded.
- Lesson: Test with the information the real user of the data would have.
- Related: D-064

### C-034 - The checker accepted edited files
- Date: 2026-11-26 (Phase 2 review)
- Symptom: A changed or added input file passed and the report still showed the original fingerprint. Four kinds of wrong input ended in a crash.
- Cause: The fingerprint was read from the receipts and never compared with the files; some errors were not caught.
- Fix: Files are verified first; each wrong input gives a plain message.
- Lesson: Misuse your own tool before trusting its report.
- Related: D-062

### C-033 - Common-sense mistakes passed 395 rules
- Date: 2026-11-26 (Phase 2 review)
- Symptom: 33 customers joined as children, 12 owners were children, 211 payments were on dormant accounts and 33 wage payments came from companies with no employees.
- Cause: Dates of birth, ownership dates, account status and payroll were each drawn without looking at the others; the rules came from the data model, which does not say these things.
- Fix: The facts are now drawn consistently, with four checks for this synthetic data.
- Lesson: Rules derived from a design only catch what the design says.
- Related: D-063

### C-032 - Payments carried clues unrelated to laundering
- Date: 2026-11-26
- Symptom: Planted payments were made at night 21.5% of the time against 11.4% for others, never used a cash machine (others 36.1%), were never in another currency (others 7.5%) and had round amounts more often.
- Cause: Planted times were computed differently, planted cash was forced to branches, and only US-dollar customers could be chosen. The customer-level leak tests could not see any of it.
- Fix: One daily rhythm for every payment, cash places include machines, currency no longer decides who is chosen, and some normal amounts are round. A payment-level table is now in every report, with a test.
- Lesson: Test every level the data can be read at, not only the level you first thought of.
- Related: D-045, D-061

### C-031 - The tests and checks were far too slow, then stopped completely
- Date: 2026-11-26
- Symptom: A test run did not finish in over 10 minutes.
- Cause: Copying a SQLite database with unsaved changes waits forever. Separately, joining a customer to payments on either side could not use an index and took about 12 seconds per run.
- Fix: Save after loading; build a customer-to-payment table once (the shortcut tests went from about 12 s to 0.13 s).
- Lesson: When something is slow, time each part before guessing.
- Related: D-060

### C-030 - The checker accepted stories it should have refused
- Date: 2026-11-26
- Symptom: A shell-company story still passed after its company was given 50 employees; a real sanctions-evasion story failed.
- Cause: The thin-company requirement was shown but did not count in the verdict. The checker used only the earliest similar list entry, which was an unrelated name sharing the same company ending.
- Fix: A laundering verdict now needs the surface signs and every indicator; every similar listing date is tried. Two limits that were looser than the stories (account age, pass-through share) were tightened.
- Lesson: Prove a check can say no by damaging the data.
- Related: D-060

### C-029 - Some seeds could not build or built wrong data
- Date: 2026-11-26
- Symptom: Of the first 25 other seeds, 1 crashed and 2 produced a money-mule story using accounts that were not new; of 60 seeds, 2 more crashed and 2 had a failing scenario.
- Cause: Company types and foreign payees were drawn purely by chance, so a batch could have none left; eligibility used a looser meaning of 'new' than the population builder.
- Fix: Company types and foreign payees are dealt as exact shares per batch; one shared definition of a recent joiner.
- Lesson: One seed that works proves little; test many.
- Related: D-058

### C-028 - A leak test was measuring the wrong thing
- Date: 2026-11-26
- Symptom: Declared income ranked laundering customers outside the limits in 9 of 25 seeds (average 0.415).
- Cause: Companies have no personal income and were counted as zero, so the test measured 'company or person'. Companies are about 35% of laundering customers against 20% of all customers.
- Fix: Birth date and personal income are measured among people only (income average 0.490 over 60 seeds), and the company skew is reported separately.
- Lesson: Look at what a number actually measures before changing the data to satisfy it.
- Related: D-045, D-061

### C-027 - A hawala story broke its own timing rule
- Date: 2026-11-26
- Symptom: 143 of 144 planted scenarios matched on the first complete run.
- Cause: The money was sometimes sent abroad slightly more than 3 days after the last payment in (3.03 and 3.27 days).
- Fix: The send time is now counted from the last payment in.
- Lesson: Fix the generator, not the check, when the check is right.
- Related: D-061

### C-026 - The Phase 1 design passed its own checks but had gaps
- Date: 2026-11-26 (independent review the same day)
- Symptom: Missing diagram links, missing value rules, payment rules that accepted bad rows, an activity table that could count rejected payments, no way to see several cash depositors, an over-stated promise about names, and a generator kept only in a temporary folder.
- Cause: The first checks only tested what the designer had already thought of.
- Fix: All fixed in the design; the definition and its tests moved into the repository (`docs/design/model_spec.py`, `tests/test_data_model.py`). Details: section 12 of the Phase 1 design.
- Lesson: Review with new questions and examples that should FAIL, and test the checker by damaging the design.
- Related: D-041, D-043, D-045, D-047, D-049

### C-001 - Structuring was missed by a short detection window
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: A real structuring account in the data was not caught.
- Cause: It spread its deposits about 52 days apart across three branches, outside a 7-day window.
- Fix: Widened the sliding window to 90 days.
- Lesson: Test thresholds on live-looking data, not only on neat samples.
- Related: D-003
- Evidence: `detection/structuring.py`, `typology_docs/structuring.md`

### C-002 - Models sometimes answered in the wrong shape
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: A list field arrived as one sentence or as JSON text, and a whole answer was sometimes wrapped around it. In one case the same prompt failed twice and then succeeded six times.
- Cause: UNKNOWN beyond "models occasionally slip" (stated in `invoke_structured`).
- Fix: Lenient list types (`StringList`, `JsonList`), and `invoke_structured` retries a schema mismatch once, then raises a recorded `ModelOutputError` instead of a stack trace. The error says what the model sent.
- Lesson: Plan for an unreliable answer shape.
- Related: D-002
- Evidence: `agents/llm.py`, `agents/models.py`, `evaluation_results/phase5_report.md` "What the evaluation changed" 3; `tests/test_llm_robustness.py`

### C-003 - A Claude model rejected "temperature 0"
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: A request error from Claude Sonnet 5.
- Cause: Newer models reject an explicit temperature (comment in `agents/llm.py`).
- Fix: Send a temperature only to models listed as accepting one; call any other model without it, "slightly more variable, but never broken".
- Lesson: Do not assume every model accepts the same settings.
- Related: D-010
- Evidence: `agents/llm.py` (`_TEMPERATURE_OK_PREFIXES`); `tests/test_llm_provider.py`

### C-004 - Sonnet 5 mis-filled a field named "body"
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: The model packed its whole answer into the field as a JSON string.
- Cause: UNKNOWN; the code comment only reports that it happened repeatedly and that a field named `facts` filled correctly.
- Fix: Renamed the field to `facts`.
- Lesson: A field's name can change how a model fills it.
- Related: D-010
- Evidence: `agents/models.py` (`NarrativeText.facts`)

### C-005 - The layering reason hid facts from the later agents
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: The typology step called a red flag "cannot be assessed" although the detector had established the fact.
- Cause: The reason text only said "crosses borders"; the route (and the negative case, "stays within one country") lived only in a field the later agents never read.
- Fix: Every fact the detector established now goes into the reason text, including the route (for example US to KY).
- Lesson: What downstream agents read is the text, not the fields.
- Related: D-004
- Evidence: `detection/layering.py` (comment above `facts`); `tests/test_detection.py`

### C-006 - A typology "match" that cited no supported red flag
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: A low-confidence hawala "match" on a layering account cost 5 points of typology precision in the evaluation.
- Cause: One shared detail (a country) matched while every other red flag was unassessable.
- Fix: `finalize_assessment` drops a match with no supported red flag, and the prompt says so.
- Lesson: Measuring on many accounts finds problems single runs hide.
- Related: D-002
- Evidence: `agents/typology.py`, `evaluation_results/phase5_report.md`

### C-007 - The test of the fact-checker had its own bug
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: The fact-checker seemed to miss 6 of 68 planted errors.
- Cause: For accounts whose profile says "not a PEP", the test planted "is not a politically exposed person", which is true. It was a bug in the test, not the judge.
- Fix: The test now recognises the several ways the evidence words a negative.
- Lesson: Always sanity-check the test itself.
- Related: D-011
- Evidence: `evaluation/judge_check.py` (`_NOT_PEP_RE` comment); `evaluation_results/phase5_report.md`

### C-008 - Claude on Vertex AI never got quota
- Date: 2026-10-11 or earlier (stated in the first commit's README and `docs/deploy.md`)
- Symptom: Claude calls on Vertex AI could not be used.
- Cause: Google had not granted quota to the project. The first-commit `docs/deploy.md` says new projects start at zero and Google may deny the request until the billing account is a full paid account; whether that was the cause here: UNKNOWN.
- Fix: Used the Anthropic API, and later Gemini (D-021).
- Lesson: Ask for model quota early.
- Related: D-021
- Evidence: commit `bbdd4c5` (`README.md`, `docs/deploy.md`); current `README.md`

### C-009 - Installing the packages took over 30 minutes
- Date: by 2026-10-11 (in the first commit's `Dockerfile`)
- Symptom: `pip install` in the cloud build ran for 30 minutes or more.
- Cause: pip's dependency resolver backtracked on this set of packages.
- Fix: Used `uv`, which resolves in seconds.
- Lesson: When an install is slow, try another resolver before waiting.
- Related: D-016
- Evidence: `git show bbdd4c5:Dockerfile` (comment above the `uv` line)

### C-010 - Databricks job settings: wrong host form, and success reported as failure
- Date: 2026-10-11 (commit `20cae21`)
- Symptom: Jobs could not reach the workspace; a job that finished correctly was shown as failed.
- Cause: The SQL connector wants the bare host name without `https://`; and Databricks reports `sys.exit(0)` as a failure (comment in `databricks/jobs/investigate.py`).
- Fix: Pass the bare host (bundle variable `server_hostname`) and exit only on a real error.
- Lesson: Test the first real run on the platform early.
- Related: D-017
- Evidence: commit `20cae21`; `databricks.yml`; `databricks/jobs/investigate.py`

### C-011 - Review notebook libraries clashed, and tests leaked settings
- Date: 2026-10-11 (commits `52d262e` and `6f2d9fe`)
- Symptom: The notebook failed to run; some tests changed the real environment.
- Cause: Notebook: the commit title says compatible libraries had to be installed; the exact clash is UNKNOWN beyond what the notebook's `%pip` line shows (older `pydantic` and `pydantic-settings` pinned; `httpx`, `tenacity`, `python-dotenv` added). Tests: the fixture's own comment says the job entry points copy secrets and settings into `os.environ`, so tests could leak into each other.
- Fix: Pinned libraries in the notebook's `%pip` line; each test in `tests/test_dbx.py` now gets its own copy of the environment (automatic `private_environment` fixture).
- Lesson: Tests must not touch the real environment.
- Related: D-025
- Evidence: commits above; `databricks/notebooks/review.py`; `tests/test_dbx.py`

### C-012 - Gemini returned empty citations
- Date: 2026-10-12 (commit `7fd21ec`)
- Symptom: The typology step saw no evidence ids.
- Cause: Gemini's schema cannot express a free-form map (D-023).
- Fix: The list form of citations and a derive-from-claims fallback.
- Lesson: A schema that works for one model family may not work for another.
- Related: D-023
- Evidence: `agents/models.py`, `agents/evidence.py`

### C-013 - The automated checks failed because a package was missing
- Date: 2026-10-12 (commit `b23fc9c`)
- Symptom: CI was failing.
- Cause: `google-auth`, which the keyless Gemini login needs, was missing from the core requirements.
- Fix: Added it to `requirements-core.txt`.
- Lesson: Run the CI recipe in a clean environment before pushing.
- Related: D-022
- Evidence: commit `b23fc9c`; `requirements-core.txt`

### C-014 - A Gemini call hung for 28 minutes
- Date: 2026-10-12 (commit `8acee18`)
- Symptom: A job was held for 28 minutes.
- Cause: A model request had no deadline.
- Fix: Every Gemini call has a 300-second deadline and at most 2 retries.
- Lesson: Every outside call needs a deadline.
- Related: D-021
- Evidence: commit `8acee18`; `agents/llm.py` (`GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_RETRIES`)

### C-015 - The Databricks web login was unreliable
- Date: 2026-10-12 (commit `54cfefa`)
- Symptom: Reviewing a draft through Databricks' own web screens was unreliable.
- Cause: UNKNOWN beyond the commit message ("when the Databricks web login is unreliable").
- Fix: Added `scripts/dbx_review.py`, a terminal tool that runs the same review logic.
- Lesson: Keep a second way to do a critical step.
- Related: D-025
- Evidence: commit `54cfefa`; `scripts/dbx_review.py`

### C-016 - The notebook report was cut at 4,000 characters
- Date: 2026-10-12 (commit `4a22940`)
- Symptom: The whole report did not show.
- Cause: `dbutils.notebook.exit` returns at most 4,000 characters (comment in the notebook).
- Fix: Print the full report; return the truncated copy only when `return_result` is "yes".
- Lesson: Know the limits of the platform's return channel.
- Related: D-025
- Evidence: commit `4a22940`; `databricks/notebooks/review.py`

### C-017 - Temporary outages of the data sources
- Date: by 2026-10-11 (exact date UNKNOWN)
- Symptom: A Databricks warehouse waking up returned a 400 "try again later"; Salesforce once returned a 404 on its query endpoint "intermittently".
- Cause: Temporary conditions of the outside systems (comments in `ingestion/retry.py`).
- Fix: Retries only for errors known to be temporary, with growing waits; never for Salesforce login failures (a repeated bad login can lock the user). A source that still fails becomes a recorded gap (D-006).
- Lesson: Separate temporary errors from permanent ones.
- Related: D-006
- Evidence: `ingestion/retry.py`; `tests/test_retry.py`

### C-018 - Firebase web key flagged by the secret scan
- Date: 2026-10-11 (commit `091955b`)
- Symptom: The secret scan objected to a key in `web/config.js`.
- Cause: A Firebase web key is meant to be public.
- Fix: Allow-listed that one file in `.gitleaks.toml`.
- Lesson: Document every scan exception.
- Related: D-029
- Evidence: commit `091955b`; `.gitleaks.toml`

### C-019 - Cloud deployment pipeline permission failures
- Date: 2026-10-11 (commit `53dc720`)
- Symptom: The deploy pipeline could not submit builds.
- Cause: The deploy account could not act as the build account, and gcloud lists the project's buckets, which needed its own permission.
- Fix: Builds run as a dedicated build account; the deployer may act as it, list buckets (custom role) and read the build bucket.
- Lesson: Check the minimum permissions a tool needs before narrowing them.
- Related: D-016 (that setup was later removed, D-017)
- Evidence: commit `53dc720` message

### C-020 - Documentation drifted from the code (found in this review)
- Date: 2026-11-19 (found while writing this file; not from git)
- Symptom: Several documents no longer match the code.
- Cause: The system moved from Google Cloud to Databricks (D-017) and from Claude to Gemini (D-021) and some text was not updated.
- Fix: NOT FIXED (this task changes no code). Details are in FLOW.md section 7.
- Lesson: Update docs in the same task as the code.
- Related: D-017, D-021
- Evidence: `README.md`, `service/jobs.py`, `service/audit.py`, `dbx/investigate.py`, `docs/phase0-checklist.md`

### C-021 - A failed linked-account search can end as "no action"
- Date: 2026-11-26 (found in code review, then reproduced with fake sources in Phase 0)
- Symptom: Databricks failing during the linked-account search gave `missing_sources` empty and final status `no_action`; only a warning showed the failure.
- Cause: `expand_network` records a warning and `complete = False`, which nothing reads; `decide_outcome` looks only at `missing_sources`.
- Fix: fixed in the code on 2026-12-08 (D-038), on `production-hardening` only. **Not deployed**, and `main` still has the fault.
- Lesson: Test an outage at every query, not only the first one.
- Related: D-004, D-006

### C-022 - The test answers show through other data
- Date: 2026-11-26 (Phase 0)
- Symptom: The data follows each account's expected pattern. Transactions: only structuring and high-risk accounts have cash deposits, all between $7,000 and $10,000; only layering-chain accounts have counterparties; normal accounts have neither. Fields shown to the models: the id letter, one KYC review date per group, risk rating, and the number and outcome of past cases (counts in `IMPLEMENTATION_STATUS.md` section 7.4).
- Cause: The synthetic data was made with these fields varying by group; the generator for most of it is not in the repository.
- Fix: NOT FIXED. New data must use neutral ids and fields that do not follow the answer, with a leakage test.
- Lesson: Check every field and every behaviour the system can see, not only the answer column. Include innocent activity that looks like each pattern. Earlier accuracy scores, including 100% risk tier, are not proof that the detectors work; whether the models used the field clues is not tested.
- Related: D-005

### C-023 - The Databricks token in .env stopped working
- Date: 2026-11-26 (Phase 0)
- Symptom: API calls and SQL both answered "Invalid access token".
- Cause: UNKNOWN (expired or revoked).
- Fix: The owner put a new token in `.env` on 2026-11-26; it works.
- Lesson: Check credentials before planning work that depends on them.
- Related: D-020

### C-024 - The weekly canary has been failing since 2026-10-26
- Date: failures 2026-10-26 to 2026-11-16 (job history, read 2026-11-26)
- Symptom: Every scheduled run in that period failed with `ImportError: cannot import name 'ComplexWarning' from 'numpy.core.numeric'`. The last stored results are from 2026-10-12.
- Cause: Loading the embedding library imports the platform's `sklearn`, which cannot use the installed `numpy`. Likely trigger: unpinned library ranges (not proven).
- Fix: NOT FIXED (Phase 0 changes no code or jobs). See P-12 in DECISION_LOG.md.
- Lesson: Pin library versions and send an alert when a scheduled job fails; a quality check that fails unnoticed checks nothing.
- Related: D-027, D-017

### C-025 - The investigate job fails at start-up
- Date: failures 2026-10-26 and 2026-10-27; last success 2026-10-20 (job history, read 2026-11-26)
- Symptom: `SystemError: Internal error: spark should be initialized with the first notebook command`.
- Cause: UNKNOWN why it began. The trace shows it fails at the first SQL statement, in `service/delta.py` `spark_sql`.
- Fix: NOT FIXED. See P-12.
- Lesson: Tests with a fake Spark cannot catch how the real platform provides Spark.
- Related: D-018
- Evidence: `README.md` says 550 tests (actual 577); several code docstrings still mention Cloud Run, Firestore, Cloud Storage or Claude; `docs/phase0-checklist.md` is the Google Cloud checklist; the README cost row compares unlike things.

## Questions for the owner (every UNKNOWN)
Status on 2026-11-23: the owner answered "I do not know" to the date and "who decided" questions (1 and 2) and then asked that every remaining question be treated the same way. All items below therefore stay UNKNOWN. If anyone later finds a real answer (for example in old notes or a mentor's memory), update the entry and remove it from this list.
1. D-001 to D-015: what were the real dates of the early decisions, if you remember any? Who decided each (you, a mentor, a client)?
2. D-003: why a floor of $7,000 and a minimum of 3 deposits? D-004: why 4 hops, 30 accounts, 500 rows?
3. D-007: were other ways to search the documents considered (all documents in the prompt, a hosted vector database)? Why local?
4. D-010: who chose the model split and was a single model considered for the whole chain?
5. D-011: was an evaluation library such as RAGAS considered? (The Phase 5 report mentions none.)
6. D-015: why can only a supervisor approve?
7. D-016: which other clouds were compared and why Google Cloud? May the deployment plan file kept outside the repository be used as a source?
8. D-017: why move from Google Cloud to Databricks?
9. D-021: why Gemini as the default rather than Claude through the Anthropic API?
10. D-025: why a Databricks App rather than other web hosting?
11. D-026: why a per-run model choice and a compare view?
12. D-027: why a weekly canary on 7 accounts, and why a 90% bar?
13. D-029: why is the repository public?
14. How were the 99,502 transactions and 47,475 case records generated? Only the Salesforce profile generator (`generate_salesforce_customers.py`) and the high-risk seed script are in the repository.
15. README results table: the Claude cost row ($2.63) is the whole evaluation (pipeline $0.88 + judge tests $1.30 + fact checking $0.46), while the Gemini cost row ($3.36) is the pipeline run alone. Which should the README show? (A like-for-like pipeline-only comparison is $0.88 for Claude and $3.36 for Gemini.) The Claude "about 30 seconds per account" figure appears only in the README, with no report file behind it.
