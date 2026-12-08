# ARCHITECTURE_DIAGRAM.md

Last updated: 2026-12-06 (documentation corrections after the review of stage 6C step 1). Section 1 is **the existing system** (the first app, from the code on branch `production-hardening`; FLOW.md has the file-by-file detail). Section 2 is the **target**. Built so far: the data generator, Bronze, Silver and Gold (the last three ran in Databricks), and detection stages 6A and 6B (this computer only). Sections 3 to 5 are historical (written in November 2026).

**How to read the status words in this file.** *Built and used*: it ran, and its results are real. *Tested, not integrated*: its tests pass, but no detection run uses it yet, so it is not operational. *Planned*: not built. A test on the local SQLite stand-in is not a test on Databricks (Delta) and not a test on full-size data.
The diagrams are written in Mermaid, a text format that GitHub draws as a picture.

## 1. Existing architecture (one account at a time)

```mermaid
flowchart TB
    U["Reviewer"] --> APP["Web page: Databricks App aml-copilot (FastAPI)"]
    CLI["Command line, one account"] --> PIPE
    APP -->|"Run now: one account id"| JOB["Job aml-investigate, one run at a time"]
    JOB --> RULES["Job rules: valid id, daily limit, run once"]
    RULES --> PIPE

    subgraph SRC["Live sources read during each run"]
      DBX[("Databricks view transactions_safe")]
      SF[("Salesforce Customer_Profile__c")]
      SB[("Supabase case_history")]
    end

    subgraph PIPE["LangGraph chain"]
      E["1 Evidence: fetch, follow wires, 2 rule detectors, model summary"]
      T["2 Typology: search documents, model judges, code checks"]
      N["3 Narrative: model drafts, code checks"]
      F["4 Fact check: model quotes proof, code verifies"]
      E --> T --> N --> F
    end

    SRC --> E
    DOCS["typology_docs folder"] --> VEC[("ChromaDB index, rebuilt inside each job")]
    VEC --> T
    LLM["Gemini on Vertex AI or Claude"] -.-> PIPE
    F --> STORE[("Delta: documents and append-only audit_objects")]
    STORE --> APP
    NB["Notebook or terminal review"] --> STORE
    STORE --> REP["Pipeline aml-reporting: 4 summary views, no dashboard"]
    CAN["Weekly canary job, 7 accounts"] --> PIPE
    CAN --> EV[("Delta eval_runs")]
    EV --> REP
```

What this means: every run **asks three systems about one account**. Nothing scans all customers, and nothing creates alerts.

## 2. Target architecture (data design approved; built: generator, Bronze, Silver, Gold, and detection stages 6A and 6B)
Data design details: [docs/design/PHASE1_DATA_ARCHITECTURE.md](docs/design/PHASE1_DATA_ARCHITECTURE.md). Table links: [ER_DIAGRAMS.md](docs/design/ER_DIAGRAMS.md).

```mermaid
flowchart TB
    GEN["Synthetic data generator (Phase 2)"]
    subgraph CAT["Databricks catalog aml_platform_dev (proposed)"]
      LAND["landing: files and micro-batches"]
      BR["bronze: raw rows plus batch, source, time, rescued data"]
      SI["silver: validated, linked, history kept"]
      SR["silver_restricted: names, personal data, rejected rows"]
      FE["gold: account activity, features, network links"]
      DET["Detection: rules first"]
      SCR["Name screening: separate step, names only"]
      AL["gold: findings, risk scores, unchanging alerts"]
      EV["eval: ground truth, leakage and quality results"]
      MO["monitoring: batches, runs, quality, gaps, delay, cost"]
      AU["audit: append-only events and tool access"]
    end
    GEN --> LAND
    GEN -->|"only the generator writes answers"| EV
    LAND --> BR --> SI
    BR --> SR
    SI --> FE --> DET --> AL
    SI --> SCR
    SR --> SCR
    SCR --> AL
    EV -.->|"read by evaluation only"| EVAL["Evaluation"]
    AL -.-> EVAL
    BR -.-> MO
    DET -.-> MO
    AL -.-> AU

    subgraph CASES["Supabase: case management (designed in Phase 11)"]
      CASE["cases, assignments, comments, append-only history, decisions"]
    end
    AL -->|"publish once per alert key"| CASE
    CASE -->|"closed cases, one way"| BR

    subgraph AGENTS["LangGraph investigation of one case"]
      ORCH["Orchestrator"]
      CODE["Code-led: customer, transactions, network, past cases, evidence"]
      MODEL["Model-led: typology, SAR draft, compliance check"]
      ORCH --> CODE --> MODEL
    end
    CASE --> ORCH
    MCP1["MCP: Databricks read only, narrow views"] --> CODE
    MCP2["MCP: Supabase, writes need permission and audit"] --> ORCH
    AL --> MCP1
    CASE --> MCP2
    KB["Typology documents and vector index"] --> MODEL
    MODEL -->|"draft with a name placeholder, for a person"| CASE

    API["FastAPI: sign-in, roles, name lookup, audit"] --> CASE
    API --> AL
    SR -->|"names only, for permitted people"| API
    INV["Investigator dashboard"] --> API
    SUP["Supervisor dashboard"] --> API
```

Design ideas behind the proposal (each is a decision):
- **Databricks does the heavy work**; a model sees only the evidence for one case.
- **The answer key sits apart** in `eval`; detection, screening and agent identities cannot read it (D-045).
- **"Agent" does not have to mean "calls a model".** Which of the nine need one is a Phase 9 decision.
- **Near real time as small frequent batches** (serverless streaming supports only `AvailableNow` triggers).
- **One owner per fact:** detection facts in Databricks, case work in Supabase (D-050).
- **Names:** no structured name field goes to a model; free text is held back from models until redaction is built and tested (D-047).

## 2a. What is built of the new platform (Phase 2, on this computer only)

```mermaid
flowchart LR
    SET["Settings and seed"] --> GEN["Generator: one batch of 250 customers at a time"]
    SPEC["Approved data model: model_spec.py"] --> GEN
    GEN --> LAND[("local_data landing: 25 feeds, Parquet")]
    GEN --> ANS[("local_data eval: answer key")]
    GEN --> REC[("receipts: safe restart")]
    LAND --> CHK["Checker: SQLite stand-in"]
    ANS --> CHK
    REC -->|"files must match, or the check refuses"| CHK
    SPEC --> CHK
    CHK --> REP["Validation report and quality results"]
    CHK -->|"only if usable"| ACC[("accepted-part records")]
    ACC -->|"accepted parts are never rewritten"| GEN
```

A dataset grows by adding parts made with one fixed recipe; a part never depends on how many parts exist (D-074). The "normal" recipe follows the planned mix, 4,000 customers per part (D-080, D-084).

The checker judges planted stories two ways: on the payments the answer key lists, and (informational) on every payment of the story's accounts.

### 2b. In Databricks: the data test (ran up to 6,000 customers on 2026-11-28)

```mermaid
flowchart LR
    LAUNCH["launch.py on this computer: needs a confirmation flag"] -->|"one-time serverless run, no retries"| JOB["job.py in Databricks"]
    JOB --> BAD["bad-row proof: the checks must be able to fail"]
    BAD --> SINK["SparkSink: one save per table per part"]
    SINK --> LV[("volume landing.files: feeds only")]
    SINK --> PV[("volume eval.generator_files: answers, receipts, acceptance records, report")]
    PV --> AT[("eval tables: new rows added")]
    LV --> SQL["Spark SQL core checks: one pass per table"]
    LV --> FULL["Full checker, SQLite"]
    PV --> FULL
    SQL -->|"both must pass"| ACC["part accepted"]
    FULL --> ACC
    FULL --> MON[("monitoring tables: nothing about the answers")]
    FULL --> PRIVRES[("private eval area: results about the answers")]
    JOB -->|"summary with timings: a failed or missing result is not a success"| LAUNCH
```

Test place for the normal data: catalog `aml_platform_dev3_normal` (three parts, 6,000 customers, 244,062 rows, all accepted). The catalogs of earlier tests (`aml_platform_dev`, `aml_platform_dev2_parts`, `aml_platform_dev2_whole`) exist and are retired: kept, never written (D-073, D-087). The first pilot's monitoring tables still hold facts about the answers. Bronze, Silver and Gold were added to the same catalog (sections 2c to 2e). Not built: the cases, the AI investigation agents, the tools for them and the dashboards in the target picture above.

### 2c. Bronze (Phase 3): ran in Databricks on 2026-11-29 UTC

All arrows ran in Databricks (the last one, to Silver, was built afterwards, in section 2d): 25 tables, 240,363 rows, 327 checks passed in each loading run and 352 in the `verify` run. That run compared all 240,363 stored rows with their source files: no differences (D-095).

```mermaid
flowchart LR
    P2CHK["Phase 2 (section 2b): required checks passed"] -->|"writes"| ACC
    P2GEN["Phase 2 (section 2b): the generator in Databricks"] -->|"saves"| LV
    ACC[("accepted-part records: private area")] --> PUB["publish: data-maker's side"]
    LV[("volume landing.files: input files")] --> PUB
    PUB --> REL[("volume landing.releases: file names, row counts, fingerprints")]
    REL --> LOAD["loader: verify each file, one INSERT per table of the files not there yet"]
    LV --> LOAD
    LOAD --> BR[("bronze: 25 append-only tables, source values as text plus 7 columns")]
    LOAD -->|"a file that fails is not loaded"| ERR[("monitoring.ingest_error")]
    LOAD --> MON[("monitoring: ingest_batch, pipeline_run")]
    LOAD --> AUD[("audit.platform_event: append-only, each event linked to the one before")]
    BR --> CHK["checks: rows, once only, shape, repeats, required values, links, audit chain"]
    REL --> CHK
    LV -->|"every stored row compared with its file"| CHK
    CHK --> DQ[("monitoring.data_quality_result")]
    BAD["practice files, broken on purpose"] --> PRAC["the same loader and checks, in schema bronze_test"]
    BR --> SILVER["Silver (section 2d): built after this section"]
```

The loader and checks never read the answer key (D-090). The practice runs first: if it does not report exactly the planted faults, no real data is loaded (D-093).

### 2d. Silver (Phase 4): ran in Databricks on 2026-12-03 UTC

Approved on 2026-12-01; ran in Databricks on 2026-12-03 (run 621145220350437, after one failed run): 240,363 Bronze rows became 249,387 Silver rows in 27 tables, none rejected, 388 checks passed, Bronze unchanged, and the practice caught every planted fault. The same numbers as the rehearsal on this computer. The `verify` step then compared every Silver value with its Bronze text: 249,387 rows, no differences (D-104). Gold was built afterwards (section 2e). The secret key box is something the owner creates; the code only reads it and never prints it.

```mermaid
flowchart LR
    BR[("Phase 3 (section 2c): bronze, 25 tables, source values as text")] --> BUILD
    KEY["token key: a Databricks secret the owner creates"] --> BUILD
    BUILD["build, parents first: type every value, UTC time, dollar amount, tokens, repeats"] --> SIL[("silver: 25 tables, each row names its Bronze row")]
    BUILD --> RES[("silver_restricted: names and addresses, and the quarantine with reasons")]
    SIL --> CHK["checks: every row accounted for, traces to Bronze, keys, links, rules, no raw personal data"]
    RES --> CHK
    BR -->|"every Bronze row must be in Silver or in the quarantine"| CHK
    BR -->|"verify step: every value compared"| CHK
    CHK --> DQ[("monitoring.data_quality_result")]
    BUILD --> AUD[("audit.platform_event: its own chain, silver_build")]
    PRAC["practice rows, broken on purpose"] --> PRACB["the same build and checks, in schema silver_test"]
    SIL --> GOLD["Gold (section 2e): built after this section"]
```

A row is never dropped silently: it is in a Silver table or in the quarantine with a rule and a reason. A row waiting for a parent is looked at again on the next run. The practice runs first: if it does not report exactly the planted faults, the real build does not start (D-100). The build and checks never read the answer key.

### 2e. Gold (Phase 5): stage 5A ran in Databricks on 2026-12-04 and is accepted; stage 5B ran there, passed and was accepted on 2026-12-05

```mermaid
flowchart LR
    SIL[("Phase 4 (section 2d): silver, verified value by value")] --> BA["5A: activity, network links, behaviour features (1, 7, 30, 90 days)"]
    RULE["time rule: only what was recorded by the end of the day"] --> BA
    BA --> G[("gold: facts per account and customer")]
    G --> BB["5B: payment signs, month-end profiles, 12 pattern values, past alert and case numbers"]
    BB --> G2[("gold: the 5B tables")]
    BB --> GS[("gold_sensitive: public-office flag, occupation, income, source of funds")]
    PRAC["hand-calculated practice cases"] --> BA
    PROOF["second calculator and rebuild-without-the-future proof"] --> G
    G --> DET["Phase 6: detection and scores (section 2f)"]
```

How these values serve the twelve patterns: docs/platform/PHASE5_HOW_GOLD_SUPPORTS_AML.md. Gold reads only a fixed list of Silver tables (22), never the answer key, the raw layers, the restricted names or the watch list. Who may read `gold_sensitive` is not yet restricted (stage 5S); the owner chose to change nothing for now.

### 2f. Detection (Phase 6): stages 6A and 6B built and scored on this computer (nothing in Databricks)

Stage 6A built three patterns (structuring, layering, money mule); stage 6B added nine (funnel account, shell company, trade-based, cash-intensive, crypto cycling, real estate, luxury assets, hawala, sanctions evasion). The slow path judges all twelve. The fast path judges only the three original ones.

```mermaid
flowchart LR
    G[("Gold (section 2e)")] --> SLOW["slow path: all 12 patterns, rules on each account and customer day"]
    PAY["each payment, in recorded order"] --> FAST["fast path: 3 original patterns; facts held in memory; allow, hold or block"]
    RULES["one set of rule definitions"] --> SLOW
    RULES --> FAST
    NAME["name screening (6B): the only code that reads names; a name can raise a finding or a hold, never a block"] --> SLOW
    SLOW --> F[("findings, evidence and scores")]
    FAST --> D["decisions and their times"]
    G --> CMP["comparison: memory equals Gold (0 differences on A and B)"]
    FAST --> CMP
    F --> EVAL["separate scoring program: the only reader of the answer key"]
    D --> EVAL
    IDL["official-ID block list (SBP-1, detector D5): intended, but no ID columns exist in the current data, so the list is empty"] -.->|"not operational"| FAST
```

Solid arrows: built and run on this computer. The dashed arrow: built and tested, but it cannot take effect, because the current datasets hold no official identifiers. Until the data has them (stage 6C-2 is planned to add them), the machine blocks nothing. Rule D5 (official ID only; a name never blocks, D-143) replaced the name-based block of stage 6B. The machine holds high risk for a person and files nothing (D-124).

Scores, each with its stage, rule version and dataset (precision / recall of the combined HIGH queue; made-up data, about 6 stories per pattern, the same author wrote the data and the rules):

| Status | Stage and rule version | Dataset | Precision | Recall |
|---|---|---|---|---|
| Latest measured | 6B, 12 patterns, D4 | C (scored once, now used up) | 0.153 | 0.463 |
| Latest measured | 6B, 12 patterns, D4 | D (scored once, now used up) | 0.126 | 0.434 |
| Historical | D3, 3 original patterns | E and F together (each scored once) | 0.381 | 0.364 |
| Historical | D2, 3 original patterns | first development dataset (8 right, 57 false alarms, 13 missed) | 0.123 | 0.381 |
| **Not scored** | **D5** | none | n/a | n/a |

The D2 row is the combined HIGH queue, like every other row. For D2 on the same dataset, any finding gives precision 0.054 and recall 0.381 (8 right, 141 false alarms, 13 missed), and findings at HIGH only give 0.116 and 0.381; the 0.054 is not a HIGH-queue figure. Source: `PHASE6_DETECTION_PLAN.md`, table "Scores of D2 against the answer key", and the saved output of that scoring run (commit `99aa5e9`, detector `D2-e1c0b818760a`).

D5 changed fast-path verdicts only: 29 on dataset A and 12 on dataset B, all of them earlier name-based blocks that became holds or allowed. Slow-path findings on A and B are identical to the recorded runs (711 and 679). So the 6B numbers above still describe the slow path, but the 6B fast-path counts do not describe D5.

Dataset status: A and B are development datasets. C and D were used up by the 6B scoring. E and F were scored once, for the three original patterns (D3). None of A to F may be reused as fresh sealed data for stage 6C; the new sealed datasets 6C-C and 6C-D do not exist yet.

### 2g. Stage 6C step 1 (foundations): tested on the local SQLite stand-in only; gate G1 accepted; step 6C-2 approved step by step (steps 0A to 10 done; stage 6C-3 and later not started)

Nothing in this section runs in Databricks, and nothing in it is used by a detection run yet. "Tested" means: the tests pass on the local SQLite stand-in, using the small made-up practice Gold. Not tested on Databricks (Delta), and not applied to a full-size Gold. The full suite of 1,688 tests passed on commit `f8e57df`; later commits changed only documents.

```mermaid
flowchart LR
    G[("Gold (section 2e)")] --> FOUND["6C-1 foundations"]
    FOUND --> MIG["tested, not integrated: versioned database changes M001 and M002 with undo (D-141)"]
    FOUND --> CON["tested, not integrated: finding contract, a finding must say who, which records, why, when (D-142)"]
    FOUND --> STATE["tested, not integrated: daily processing state for late arrivals and backfill"]
    FOUND --> SBP["built; not operational: blocking rule SBP-1, official ID match only (D-143)"]
    FOUND --> VAULT["built: sealed seed vault outside the project; only fingerprints published (D-140)"]
    FOUND --> G1{{"gate G1: accepted by the owner"}}
    G1 --> TAG["built (step 0A): baseline tag gen-v0.1.0-pilot at 5b1440e; 1,688 tests passed, 0 skipped"]
    TAG --> DM2["tested, not integrated (step 1): data model DM2 = DM1 plus 4 tables and 32 columns; DM1 pinned byte for byte; read by nothing yet"]
    DM2 --> PROF["tested, not integrated (step 2): generator 0.2.0, profile c6, manifests and dataset locks; the default profile unchanged; c6 data are empty DM2 fields for now"]
    PROF --> BS["tested, not integrated (step 3, local stand-in only): Bronze and Silver load DM2; listed identifiers become tokens by type; raw identifiers stay in Bronze"]
    BS --> TPL["tested, not integrated (step 4): vocabulary, interpreter, 108 development templates, signatures, capacity worksheet; not wired into any dataset"]
    TPL --> INT["tested, not integrated (step 5, this computer only): templates inside the c6 data, planner, identifiers and aliases, planned links and sharing audit; related customers kept apart; open failure: pooled payment margin"]
    INT --> LATE["tested, not integrated (step 6, this computer only): late posting, slow feeds, later release and feed catch-up"]
    LATE --> STAT["tested, not integrated (step 7, this computer only): statistics and leakage checks, bank calendar, price history, unfinished stories; open failure: pooled payment margin"]
    STAT --> HELD["built, not used (step 8): writer and reviewer folders, instructions, check, seal, review and audit tools; no session started, no held-out template"]
    HELD --> DRY["tested, not integrated (step 9, this computer only): practice run through Bronze, Silver, Gold and detection; reproducible; open: Gold ignores dated prices"]
    DRY --> S2["written (step 10): readiness report, awaiting approval; not production-ready"]
    S2 -.-> G2{{"planned: gate G2, before any dataset is made"}}
    G2 -.-> DATA["planned: 6C-3 to 6C-10, datasets 6C-A and 6C-B (build) and 6C-C and 6C-D (sealed), new rules, sealed run"]
    DATA -.->|"separate approval"| D6["planned: 6D Databricks"]
    classDef tested fill:#fff4c2,stroke:#a08000
    classDef built fill:#d9f2d9,stroke:#2e7d32
    classDef planned fill:#f2f2f2,stroke:#888,stroke-dasharray: 4 3
    class MIG,CON,STATE,SBP,DM2,PROF,BS,TPL,INT,LATE,STAT,HELD,DRY tested
    class VAULT,TAG built
    class S2,G2,DATA,D6 planned
```

- **Undo.** Rolling back a migration drops only the tables that migration made. The seven columns it added to `typology_result` stay in place, empty and unread, because an existing table cannot safely lose a column. No existing Gold table changed by a row or a column (checked by a hash before and after).
- **Blocking rule SBP-1.** Official identifier match only; a name never blocks. It is not operational because the current data has no identifier columns.
- **Case candidates** planned for 6C carry no human decision; people decide in Phase 7.
- No dataset has been generated for 6C.

## 3. Existing versus proposed (HISTORICAL: as written on 2026-11-19 to 27)

This table describes the first app and the November plan. Its figures (for example the old app's "2 rule detectors") are the November ones, not today's. Today the platform's detection has 12 patterns (section 2f).

| Component | Existing | Proposed | Change |
|---|---|---|---|
| Scope | One account per run | Millions of customers, many accounts each | New |
| Customer and account model | No customer id and no accounts table; Salesforce holds one profile per account id | Customers, KYC, accounts with keys | New |
| Account ids | `ACC-[SLNH]-nnnnn`, the letter reveals the test answer | Neutral ids with enough room | Redesign |
| Transactions | One table, 99,502 rows covering 63 days | About 10 million, with linked entities (D-083) | Redesign |
| Data layers | One table and one safe view | Bronze, Silver, Gold | New |
| KYC source | Salesforce (live call per run) | Databricks tables | Replace |
| Past cases | Supabase `case_history`, read only | Synthetic history in Databricks; live cases in Supabase; closed cases copied back one way (proposed, D-050) | Redesign |
| Case management | Job records and decisions in Delta `documents` | Supabase cases, assignments, comments, history | Redesign |
| Detection | 2 rule detectors, run on one account's fetched rows | 12 typologies, set-based over all data | Redesign |
| Monitoring and alerts | None | Batch and near-real-time alerts and queue | New |
| Agents | 3 agents plus a fact check; the orchestrator is plain code | 9 defined agents | Extend |
| RAG | 8 documents and 1 PDF in ChromaDB, rebuilt per job | Documents for all 12 typologies, persistent index | Extend |
| MCP | None | Databricks and Supabase tools | New |
| Machine learning | None | Only where it beats rules in a fair test | New, optional |
| Web | One page: start, read, compare, decide | Investigator and supervisor dashboards | Redesign |
| Deployment | One Asset Bundle target (`prod`) | Separate targets, containers where useful | Extend |

## 4. Reusable components (keep and adapt) (HISTORICAL: as written in November 2026)

The "577 passing tests" below was the count of the first app on 2026-11-19. The suite now has 1,688 tests (section 2g).

| What | Where | Why it can be reused | Change needed |
|---|---|---|---|
| "Model writes, code checks" guards | `agents/checks.py`, `finalize_assessment`, `finalize_narrative` | The main safety design | New id formats in the checks (patterns assume `TXN`, `CASE`, `ACC`) |
| Fact check and exact checks | `guardrails/` | Works on drafts, not on bulk data | Becomes the base of Compliance Verification; it is not a legal compliance check |
| Model client factory, retries on bad answers, Google keyless login | `agents/llm.py`, `agents/gcp_auth.py` | Independent of data size | Add Claude timeouts; check the client library is still supported |
| LangGraph pattern with replaceable parts | `agents/*.py` | Testable without live systems | New agents and routing |
| Document chunking, search and tagging | `retrieval/`, `typology_docs/` | Same method for more documents | 4 typologies have no document; persist the index |
| Job rules and hash-chained audit logic | `service/jobs.py`, `service/audit.py` | Storage is behind an interface | A new storage adapter if cases move to Supabase |
| Web security basics | `dbx/webapp.py` | Sign-in header, roles, same-origin check | More routes and roles |
| Retry rules | `ingestion/retry.py`, `ingestion/databricks_auth.py` | Still needed | Drop Salesforce rules for the new path |
| Evaluation harness and spending cap | `evaluation/` | Measures quality and cost | Answers must come from a separate table, not id letters |
| Detector rules | `detection/` | A clear, explainable starting point and a source of tests | Rewrite for Spark; see below |
| Tests and CI | `tests/`, `.github/workflows/` | 577 passing tests | Tests for each new layer; run checks on the branch |

## 5. Components that need redesign (HISTORICAL: as written in November 2026)

These are the problems seen in the first app in November. Several were addressed by the new platform; the list was not re-checked in this correction.

| Component | Reason (seen in the code or measured today) |
|---|---|
| Account id format and `ids.py` | The family letter reveals the answer to the model. Five digits allow 100,000 ids per letter, far below 2 million accounts |
| Synthetic data | Transactions, risk rating, KYC review date and case history all line up with the answer; normal accounts have no look-alike activity (IMPLEMENTATION_STATUS.md section 7.4). The code that made the bulk transactions, the 2,000-row customer batch and the cases is not in the repository |
| Deployed jobs | The investigate job and the weekly canary are failing (IMPLEMENTATION_STATUS.md section 7.2) |
| Per-account ingestion | One query set per account cannot monitor millions of accounts |
| Layering detector | It treats **all** rows found around the account as one "chain" and times them together (`detect_layering`), instead of following one path of money |
| Structuring detector | Looks at one account only; no customer-wide or multi-account view |
| Linked-account search outcome | A failed search could end as `no_action`; fixed in code on 2026-12-08 (D-038), not deployed |
| Job storage and one-run-at-a-time | `documents` relies on a single writer (D-019) |
| Transaction record | No payer side, cash depositor, status or exact money type (addressed in the Phase 1 design, not built) |
| Evaluation answers | Taken from id letters (`evaluation/dataset.py`) |
| Salesforce dependency | See docs/platform/SALESFORCE_MIGRATION_PLAN.md |
| Sign-in to Salesforce | The code signs in as a System Administrator who can change all data, although it only needs to read |
