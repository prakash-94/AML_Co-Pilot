# PROJECT_MASTER.md - Enterprise AML Intelligence and Investigation Platform

**This file describes the TARGET and the permanent rules. It does not say what is built.** For what exists today, read IMPLEMENTATION_STATUS.md.
Source: the owner's master project prompt and Phase 0 prompt (received 2026-11-26), summarized.

## 1. The goal
Grow the existing one-account AML Copilot into a platform that monitors many customers and accounts, raises alerts, and helps people investigate them. It should resemble a financial institution's monitoring and investigation setup. All new data is synthetic (made up). It is a learning project built to production engineering practices (D-030), not a bank-ready compliance product.

Plain words: **AML** = anti-money laundering. **Alert** = something the system flags for a person to look at. **Case** = the record of an investigation. **SAR** = Suspicious Activity Report, filed with a regulator by people, never by this system.

## 2. Target data volumes (settings to aim for, NOT measured performance)
| Dataset | Target |
|---|---|
| Customers | 500,000 |
| Accounts | 1 million |
| Transactions | 10 million |
| Counterparties | 250,000 |
| Businesses | 50,000 |
| Devices | about 650,000 (about 1.3 per customer, D-081) |
| Historical cases | 25,000 |

**Changed by the owner on 2026-11-27** from 20 million transactions to 10 million (D-083). Every other figure was halved to keep the same mix. The earlier figures were 1 million customers, 2 million accounts, 20 million transactions, 500,000 counterparties, 100,000 businesses, 500,000 devices and 50,000 cases. **Devices:** the owner then decided to keep about 1.3 per customer (D-081), which replaces the halved figure of 250,000.

Start with small validation datasets and scale up step by step.

## 3. Data model (14 connected datasets)
Customers; KYC profiles; bank accounts; financial transactions; counterparties; businesses; devices and IP addresses; locations and branches; foreign exchange rates; trade invoices and shipments; cryptocurrency wallets and transactions; AML alerts; historical investigation cases; ground-truth labels.
They need primary keys, foreign keys and consistent relationships. **Ground-truth labels (the answer key) are used only for evaluation and are isolated from detection.**

## 4. Typologies (12 laundering patterns)
Structuring and smurfing; layering; money mule networks; funnel accounts; shell companies; trade-based laundering; cash-intensive business; cryptocurrency conversion and cycling; real estate integration; luxury asset integration; hawala and informal value transfer; sanctions evasion.
Data must contain realistic transaction sequences and linked entities, not random rows with suspicious labels.

## 5. Who owns what
| Part | Responsibility |
|---|---|
| Databricks | The central data platform: customer, account, transaction, counterparty, business and device data; Bronze, Silver, Gold; features; risk calculations; detection results; analytics |
| Supabase | Case management: cases, assignments, statuses, comments, review history, approve/reject workflow |
| Salesforce | Part of the existing project. The new synthetic data must not depend on it. Nothing is disconnected or deleted before assessment, any needed migration, and explicit approval |
| AI agents | Coordinate investigations on small, scoped evidence. They never process raw bulk transactions through a model |

**Bronze** = raw data as received, plus when and where it came from, and bad-record tracking. **Silver** = cleaned, de-duplicated, standardized, validated, with bad rows set aside and personal data protected. **Gold** = business-ready results: risk profiles, features, typology results, network analysis, alerts, analytics.

## 6. Required capabilities
- Monitoring of many customers: scheduled batch and near-real-time; risk at customer, account and transaction level; alert priority; duplicate handling; investigation queue. Measure throughput and latency; never invent them.
- Nine agents (LangGraph): Orchestrator, Customer Intelligence, Transaction Analysis, AML Typology, Network Intelligence, Historical Case Analysis, Evidence Collection, SAR Narrative Drafting, Compliance Verification. Defined inputs, outputs, state and routing. People make final decisions; never decide guilt or file a SAR.
- MCP tools (a standard way to give an AI controlled tools) for Databricks and Supabase: read-only by default; writes need authorization, validation and an audit record; never unrestricted database access.
- Investigator dashboard and supervisor dashboard, using real connected data only.
- Engineering: organized Git, tests, CI/CD, Docker, Kubernetes where appropriate, cloud deployment, sign-in and permissions, secrets management, monitoring, logging, audit trails. Verify infrastructure and permissions first.
- Technologies only where they are needed, each with a stated reason. Candidates: Python, PySpark, Databricks, Delta Lake, Unity Catalog, SQL, scikit-learn, PyTorch or TensorFlow, NLP, LLMs, LangChain, LangGraph, RAG, embeddings, vector database, graph analytics, FastAPI, Supabase, MCP, Databricks APIs.

## 7. Phases
0 Assessment; 1 Data architecture, data model, Salesforce migration planning; 2 Synthetic data; 3 Bronze; 4 Silver; 5 Gold and features; 6 Detection engine; 7 Multi-customer monitoring; 8 Near-real-time; 9 Multi-agent investigation; 10 MCP; 11 Supabase case management; 12 Dashboards; 13 Git, CI/CD, containers, deployment; 14 Testing, security, optimization. Details: docs/platform/ROADMAP.md.

## 8. Permanent rules
1. This file does not authorize any phase. Execute only the phase the owner authorizes, then stop and wait for approval.
2. At the end of each phase: summary; files changed; database changes; validation results; limitations and open issues; updated documents; what the owner learned; the next phase.
3. Never delete data, overwrite existing tables, disconnect integrations, expose credentials or make destructive changes without explicit approval.
4. All work is on the branch `production-hardening`. Nothing is added to `main` without the owner's permission; the existing version stays separate (D-036).
5. Teach while building: what, why, where it fits, technologies, steps, affected files or tables, code explained, validation, real results, and how to discuss it in an interview.
6. Ask instead of making an irreversible assumption. Documents describe what is really implemented, and label plans as plans.
7. The code rules in CLAUDE.md still apply.
8. **After every phase, before the next one** (probe with questions the first checks never asked, break the tests on purpose): an independent review as a senior engineer, with no new development. Check that every requirement is met; that the work actually runs; for unfinished or placeholder parts; that database changes are correct; that tests are meaningful and passing; security and performance concerns; and that the documents match what exists. Run the validations and show real outputs, fix only what is inside the approved phase, update IMPLEMENTATION_STATUS.md, PROJECT_MASTER.md, ARCHITECTURE_DIAGRAM.md and DECISION_LOG.md, give the completion report, and wait for approval. (Owner, 2026-11-26.)

## 9. Phase record
| Phase | State on 2026-11-27 |
|---|---|
| 0 Assessment | Delivered |
| 1 Data design | Delivered, independently reviewed (13 defects fixed), approved with the Phase 2 instruction. Three additions approved (D-053 to D-055). Not tested on Databricks |
| 2 Synthetic data | Local pilot built, reviewed and accepted. The pilot ran in Databricks. **Databricks part independently reviewed on 2026-11-27** (11 problems, fixed in code or documents; 812 tests pass) and **accepted by the owner**. First pilot data kept unused (D-073); it used 0.93 DBU of job compute. **Open:** fixed code not yet run in Databricks, a faster design before any larger size, broken test records. **Adding data in parts built on a laptop** (step A, 859 tests), accepted; step B approved. Step B built and tested with a pretend Spark (904 tests); accepted; step C approved, not yet run. Speed unmeasured. **Step C ran in Databricks** (3 of 3 succeeded; checking target narrowly missed). Normal data built and tested on a laptop (966 tests), **accepted by the owner**. Normal-data Databricks steps accepted; both runs approved. Both runs passed in Databricks (4,000 customers), **accepted by the owner**. Phase 3 not started. Third part (to 1.2%) built on a laptop; not run in Databricks. Part 3 passed in Databricks (6,000 customers, 1.2%); **accepted by the owner** |
| 3 Bronze | Ran in Databricks and passed; reviewed; all 240,363 rows match their source files; **accepted by the owner on 2026-12-01** |
| 4 Silver | **Ran in Databricks 2026-12-03 and passed** (one failed run first); 249,387 rows; **accepted by the owner on 2026-12-03**; the value check passed in Databricks (249,387 rows). Gold not authorized |
| 5 Gold | **Approved 2026-12-03**; stage 5A run in Databricks and accepted 2026-12-04; 5B saved to GitHub; **passed in Databricks 2026-12-05** (third run, build 3) and **accepted**; access looked at, nothing changed (D-120); explanation and end-of-phase review written; **Phase 5 accepted as complete 2026-12-05** |
| 6 Detection | **Plan approved 2026-12-06**; stage 6A (structuring, layering, money mules, fast path) built and run on this computer; scoring and the owner's review pending |
| 7 to 14 | Not started |

**Data size steps:** P0 pilot (1,000 customers, 10,000 payments; built, D-057), then S0 to S3 as in the Phase 1 design. Every step beyond P0 needs the owner's approval.

## 10. How the documents fit together
| Document | Holds |
|---|---|
| PROJECT_MASTER.md | Target and permanent rules (this file) |
| IMPLEMENTATION_STATUS.md | What really exists, and what was verified when |
| ARCHITECTURE_DIAGRAM.md | Existing and proposed diagrams, comparison, reuse and redesign |
| DECISION_LOG.md | Open platform decisions; points to DECISIONS.md, the one history of decisions |
| DECISIONS.md, FLOW.md, CLAUDE.md | History of choices and problems; how the existing system works; working rules |
| docs/platform/ | Roadmap, Salesforce migration plan, Phase 2 plan, report and validation report |
| docs/design/ | Phase 1 data design: `model_spec.py` (source of the design), explanation, ER diagrams, data dictionary, JSON model, Salesforce mapping |
