# Stage 6C implementation roadmap

Date: 2026-12-06. Status: **a plan only. Nothing here has started.** It waits for your approval. It belongs to [PHASE6C_DESIGN.md](PHASE6C_DESIGN.md); the data it needs is in [PHASE6C_DATASET_SPEC.md](PHASE6C_DATASET_SPEC.md) and [PHASE6C_GOLD_DATA_DICTIONARY.md](PHASE6C_GOLD_DATA_DICTIONARY.md).

**Update 2026-12-11:** the work has since started. 6C-1 to 6C-3 have been carried out (the 6C-3 datasets are accepted for development use with recorded exceptions, D-160), and 6C-4 group 4a is built but not accepted. The status paragraphs below give each step's state; the plan, its gates and its acceptance criteria are unchanged.

## 0. In plain words

The work is split into small steps. After each important step I stop, show you what exists and what it measured, and wait. Nothing is generated and nothing is built until you approve the design. No step uses Databricks, deploys anything, touches `main`, or changes a frozen rule or a recorded result.

Sizes are relative effort (S small, M medium, L large), not calendar promises. Compute times are from earlier runs of similar work on this computer and are marked "Not measured yet" for the new work.

## 1. Rules for every step

| Rule | Detail |
|---|---|
| Branch | `production-hardening` only; checked before every commit; `main` never |
| Tests | Every step comes with tests; the full suite runs on a clean copy before any push; the count only goes up (baseline today: 1,631); I report the total and how many are new |
| Documents | `DECISIONS.md` and `FLOW.md` updated in the same step; a Challenge entry for any problem that took real effort |
| Frozen | D3 and the nine D4 rules, and every recorded evaluation result (D-134, D-138), are not edited. A test that re-runs the frozen rules on development datasets A and B and requires identical findings runs at every Gold or framework change |
| Additive Gold | Existing tables, columns and rows unchanged; a hash test proves it at every Gold step |
| Labels | Only `detection/evaluation/` reads the answer key. Development labels are read only through the diagnosis program, which refuses sealed seeds. Sealed labels are not read until the freeze |
| Databricks | None. A Databricks step is 6D and needs your separate approval |
| Reports | Every stage ends with a short report in `docs/platform/` with measured numbers or "Not measured yet" |

## 2. The sequence

```
6C-0 approval ─► 6C-1 foundations ─► 6C-2 generator v2 ─► 6C-3 development data ─► 6C-4 Gold F2 (groups)
                                                                                        │
        6C-10 review ◄─ 6C-9 sealed run ◄─ 6C-8 freeze ◄─ 6C-7 scores and cases ◄─ 6C-6 typologies ◄─ 6C-5 framework
```

| Step | Size | Needs from you before it starts |
|---|---|---|
| 6C-0 Approval | - | Your answers to the decisions at the end of this document |
| 6C-1 Foundations | M | The step-0 approval |
| 6C-2 Generator v2 | L | Approval of the data-model changes and of who writes the held-out templates |
| 6C-3 Development data | M (compute) | The dry-run report approved |
| 6C-4 Gold F2 | L | The foundations stop passed |
| 6C-5 Detection framework | L | The first Gold group passed |
| 6C-6 Typologies | L | The framework baseline passed |
| 6C-7 Scores and cases | M | Typology development reports reviewed |
| 6C-8 Freeze | S | Your approval to freeze |
| 6C-9 Sealed run | M (compute) | The freeze committed and pushed |
| 6C-10 Review | S | Stage report; Stage 6D is separate |

## 3. The steps in detail

### 6C-0 Approval of the design (you)
**Output:** your answers to the ten decisions in design section 12 and the seven in dataset spec section 12 (they overlap; one reply covers both). **Stop.**

### 6C-1 Foundations (no data is generated)
| Work | Done when |
|---|---|
| Version scaffolding: feature-set version F2, a registry of new tables, the "latest good build" view | Tests show old readers unchanged |
| The finding contract: new tables and columns of dictionary section J, with migration | A finding without subjects, evidence, reasons or timestamps is refused (test) |
| Processing state, late-arrival log, backfill record, data-quality table (dictionary K), migration | Migration, rollback and idempotence tests pass |
| An extended practice world (a few dozen hand-made rows): late arrivals, a reversal, two ownership chains and a circle, a crypto chain with a mixer, an invoice with a partial shipment and a payment by a third party, a ring of accounts sharing a device and a destination | Used by every later test; hand-worked expected values written down |
| Check of the always-zero invoice features (`invoices_overpaid_90d`, priced below range): defect or absent data? | Finding written up; if a defect, a fix as a new F2 column, never an edit of F1 |
| Test that existing tables are unchanged by the new provisioning (hash of rows) | Passes |

**Gate G1 (short report):** tests pass; old results reproduce; answer on the zero features. **Stop for your review.**

### 6C-2 Generator v2 (after approval of the specification)
| Work | Done when |
|---|---|
| Additive data-model changes (list identifiers, aliases, program; company registration identifier; optional commodity price history), design file regenerated, Bronze and Silver contracts extended | The data checker and all existing tests pass; the pilot fingerprint changes only with a recorded decision |
| Development templates 1 to 4 for each of the 12 typologies and look-alike families 1 to 5 | Each template has a small test world with hand-checked output |
| Realism items of dataset spec 6 (rings, funnels, chains, wallet chains, ownership, invoices and shipments, sanctions links) | Referential-integrity checks pass |
| Late posting, late feeds, backfill release (spec 7.3) | The measured delay mixture matches within the stated margin; a part never rewrites an earlier part |
| Removal of known clues (spec 7.2) | The payment-count, customer-type and start-day tests pass |
| Held-out templates 5 and 6 and look-alike families 6 and 7: written separately (by the agent you choose) and **not generated** | Reviewed for specification compliance only; not run on development |
| Dry-run: a small recipe, capacity report (customers and payments per scenario, total payments against budget) | **Gate G2: the capacity report is shown to you; counts may be reduced** |

**Stop at G2.**

### 6C-3 Development data
| Work | Compute (Not measured yet) |
|---|---|
| Generate DEV1 then DEV2 (6,000 customers each), run the existing checker and the acceptance checks of spec 10 | About 35 minutes each for the existing recipe; more for the longer period |
| Bronze, Silver and Gold F1 rehearsal on this computer | About 25 to 45 minutes each |
| Record counts per typology, template and look-alike family | |

**Status (2026-12-09):** built and run; see PHASE6C_STEP3_REHEARSAL_REPORT.md. A and B pass Bronze, Silver and Gold (Gold after the C-090 fix, D-159); the payment-count mean and median failures remain recorded, so the datasets are not marked fully accepted. **Owner decision (2026-12-09, D-160): A and B are accepted for development use with recorded exceptions, not fully accepted.** Gate G3 is closed on that basis. 6C-4 group 4a is approved (with pre-work); 4b and 4c are not.

**Gate G3:** counts match the specification; all checks pass. The development answer keys are used only through the diagnosis program. **Stop.** (Sealed datasets are not generated here unless you chose "earlier and left closed".)

### 6C-4 Gold F2 (additive), in three groups
Each group is built with its hand-worked tests, the second-calculator reconciliation, the "no look-ahead" test, the migration and rollback tests and a measurement of rows and seconds on DEV1 (and a half-size run for scaling).

| Group | Tables (dictionary) | Notes |
|---|---|---|
| 4a | A temporal signals, B baselines, C flow links and paths | Foundation for most signals |
| 4b | D graph (edges, nodes, clusters, motifs), E ownership | Search limits and hub marking tested |
| 4c | F invoice reconciliation, G crypto flows, H context bands, I screening columns, K data quality | Context bands only through the approved read path |

**Gates G4a, G4b, G4c:** each ends with a short measured report (rows, seconds, tests) and an unchanged-existing-tables proof. **Stop after each.**

**Status of 4a (updated 2026-12-11, D-160, D-161):** built and proved on datasets A and B (all seven tables, 130 ordinary checks, the independent second calculation, the F2 past-day proof on all 18 month ends of each dataset, every Silver and F1 table unchanged, frozen rules reproduced; 2,331 tests passed, Ruff clean); evidence in PHASE6C_G4A_REPORT.md. **The F1 past-day proof was completed on 10 December: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af`.** The F2 result is separate. All are month-end results. Gate G4a waits for the owner's decision and has open requirements (including PHASE6C_G4A_REPORT.md section 11); 4b and 4c are not approved.

**Hardening after 4a (D-164, D-165):** the owner has accepted the implementations of S1 (an F2 build succeeds only when verified) and S2 (migration registry safeguards). They were committed on 2026-12-11 (`e8308a9`, `4159606`) and had not been pushed as of 2026-12-11. A clean copy of `4159606` gave 2,549 passed, 0 failed, 0 skipped, with both Ruff checks passing (2026-12-11). **This is not acceptance of group 4a or of 6C-4.** Still open, among other items: the ten F2 tables (seven feature tables, a build log, a catalog and a proof scratch table) are created by the build itself and are not in the migration registry; F2 has no "latest good build" view (G4a report section 11.1), and a code search on 2026-12-11 found none for the view listed under 6C-1; no rerun of the frozen rules on the original development datasets A and B is recorded after the G4a run (report section 6). How the registry is to treat the three supporting tables is an open question for the next design step (S3, not yet approved); this note decides nothing and changes no requirement.

**Step S3 (2026-12-11, D-166), after the note above:** accepted by the owner; not committed when written; local stand-in only. Migration M003 now holds all ten F2 tables, the three supporting ones included, and the build creates none. An F2 build can be rolled back, and serving and historical proof are separate selections made by functions, not by a database view. A rollback affects only the database where it is done. Update (2026-12-12): `tests/test_platform_f2_rollback.py` (21 cases, not committed when written) now rolls M003 back on practice data: exactly the ten F2 tables are dropped, no other table or row changes apart from two history lines, and the frozen-rule findings are identical before and after. Still open, among other items: this is not shown on datasets A and B or in Databricks; the test requires six specified rules to fire, covering four of the twelve typologies; the data dictionary's rollback row "Readers see the earlier build" is not met as worded, because serving refuses rather than fall back to a build of older code; the frozen rules have not been rerun on datasets A and B since the group 4a run. **Neither group 4a nor 6C-4 is accepted.**

### 6C-5 Detection framework
| Work | Done when |
|---|---|
| Signals, bundles, families, evidence slots | Unit tests; bundle and family caps proven |
| Finding writer using the full contract; evidence links for invoices, crypto events, sessions, list entries | Contract tests; cited records recorded by the detection day |
| Evidence completeness and data-quality scores | Hand-worked cases |
| De-duplication and case candidates | Known split stories merge; unrelated stories stay apart (tests) |
| Entity resolution and the sanctions escalation policy; the fast-path block rule changed to authoritative matches only (new version) | A fuzzy match never produces a block (test) |
| Incremental runner: DAILY, LATE, BACKFILL, FULL, with state | Day-by-day equals full build; repeated run adds nothing; late data supersedes; backfill promotes only after reconciliation (tests) |
| **Baseline reproduction:** the frozen D3 and D4 rules run through the new framework | Identical findings to the recorded runs on A and B |

**Gate G5:** reproduction passes; framework tests pass. **Stop.**

### 6C-6 Typologies (priority order, development data only)
For each group: design the signals from the design document, build, diagnose on DEV1 with the diagnosis program, check on DEV2, write a development report with the measures of design section 8.3 on development data (these are development results, not tests).

| Sub-step | Typologies | Why first |
|---|---|---|
| 6a | Money mule (with cohorts), sanctions (entity resolution, ownership, counterparties) | Your first two priorities |
| 6b | Shell company (ownership clusters), funnel (networks over rolling windows) | Graph work builds on 6a |
| 6c | Crypto flows, trade invoices, structuring over rolling windows | Need Gold groups 4a to 4c |
| 6d | Layering (paths), cash-intensive (baselines), real estate, luxury, hawala | Reuse earlier parts |

**Gates G6a to G6d:** a short development report each. Every limit and strength used is written down with its reason; nothing is tuned on a sealed set. **Stop after each.**

### 6C-7 Scores, cases, fairness, performance
| Work | Done when |
|---|---|
| Customer risk and investigation priority (equal typology weights of 1.0), documented formulas | Components stored with every value |
| Calibration of confidence on development data (bins with uncertainty) | Reported; not used on sealed data |
| Fairness checks on development data; the PEP-alone and income-alone tests | Tests pass; report written |
| Performance measurements (design 8.5) and budgets | Recorded; tests enforce them |
| The ablation list (design 8.4), fixed in advance | Written into the freeze manifest |

**Gate G7:** report. **Stop.**

### 6C-8 Freeze
| Work | Done when |
|---|---|
| Freeze manifest: rules, features, signals, caps, scores, configuration, code version, the ablation list, the seeds and checksums of the sealed answer keys if already generated | Committed and pushed |
| Full test suite on a clean copy; secret scan | Passes |

**Gate G8: your approval to open the sealed data.** **Stop.**

### 6C-9 Sealed run
| Work | Done when |
|---|---|
| Generate SEAL1 and SEAL2 (or open them if generated), run the data checker, process Bronze to Gold F2 | Checks pass; counts as specified |
| Run detection once on each sealed dataset, with the frozen version | Findings written |
| Score once each, with all measures of design 8.3 and the ablations of the manifest | Report written |

**Gate G9:** the report. **Stop.** No change is made to any rule after seeing a sealed score; a later change needs new sealed data.

### 6C-10 Review
Independent review of the stage, a report, an update of the status documents, and a proposal for Stage 6D (Databricks and deployment), which needs your **separate approval**. Nothing in 6D starts before that.

## 4. What can go wrong, and what happens

| Risk | What happens |
|---|---|
| The generator cannot fit 20 and 40 scenarios per typology in 6,000 customers or the payment budget | The dry-run shows it; counts are reduced with your approval and the confidence ranges recalculated |
| A new Gold table is too slow or too large | Measured at its gate; a cap or a coarser definition is proposed; no silent truncation |
| The hidden templates turn out to be easy or impossible | Reported as measured; no change after seeing them |
| Graph clusters join unrelated customers | Hub rules, caps and a split are tested; a merge-error rate is measured against the answer key |
| Incremental result differs from the full build | The step does not pass; the difference is investigated before anything else |
| A defect is found in an existing feature (for example the always-zero invoice features) | A Challenge entry is written; the fix is a new F2 column; F1 is not edited |
| Late data is handled wrongly | The late-arrival tests fail; the step does not pass |
| Results get worse than the current ones | They are reported plainly with the cause; nothing is hidden or tuned on sealed data |

## 5. Version control and records

| Item | Plan |
|---|---|
| Commits | One or more commits per step on `production-hardening`, each with its tests and documents; pushed after the full suite passes |
| Decisions | New entries from D-139 on: the design, each data-model change, the finding contract, the sanctions blocking policy, the freeze |
| Records never edited | D-134, D-138 and the recorded score tables; new results in new files |
| Data | `local_data/` stays out of git; the sealed answer-key checksums (not content) are committed in the manifest |
| Status documents | `IMPLEMENTATION_STATUS.md`, `FLOW.md`, `DECISION_LOG.md` and the memory note updated at every gate |

## 6. Decisions needed now (summary; details in the other documents)

1. Approve the design, specification, dictionary and roadmap.
2. Additive data-model changes (list identifiers, aliases, program; company registration identifier; optional commodity price history).
3. Period of the new datasets: 6 or 12 months.
4. Who writes the held-out templates (same author, or a separate agent from the specification alone).
5. Case candidates inside 6C or left to Phase 7.
6. Sanctions blocking policy: fuzzy never blocks; authoritative match or reviewer decision only; the existing name-based block replaced as a new version.
7. Age bands: none in the first version.
8. Sealed data: generated after the freeze, or earlier and left closed.
9. Seeds and folders, and the counts of scenarios.
10. Whether you want a stop after every gate (as written) or only after groups of gates.

## Amendment 1 (2026-12-06, owner approval of the design package; D-140)

The owner approved the four documents as the baseline with these decisions. Where this section and the text above differ, this section governs.

| No. | Change |
|---|---|
| 1 | **Dataset names.** The four new datasets are **6C-A and 6C-B (development)** and **6C-C and 6C-D (sealed)**, 6,000 customers each, 12 months of transactions, 20 laundering and 40 look-alike scenarios per typology per dataset. They replace the names DEV1, DEV2, SEAL1 and SEAL2 used above. The earlier datasets A to F keep their names and stay closed or development as before. |
| 2 | **Seeds.** Development seeds: 6C-A = 61000001, 6C-B = 62000001. The sealed seeds are random, kept in a vault folder outside the repository, never printed or written in a document; only SHA-256 commitments are published (SEALED_COMMITMENTS.md). They replace the proposed 71000001 and 72000001. A seed of any earlier dataset can never be reused (tested). |
| 3 | **Folders.** Development data: `local_data/c6_a`, `local_data/c6_b` (not committed). Sealed data, held-out templates and answer-key checksums: the vault folder next to the repository (`AML_vault`), never inside it. The independent agent's workspace is a separate folder holding only the specification and the generator's helper interfaces. |
| 4 | **Independent agent.** Approved for the held-out templates and look-alike families (templates 5 and 6, families 6 and 7). It works from the dataset specification, without access to detection rules, thresholds or development templates, and does not copy them; it documents scenario coverage and expected evidence. Its output goes to the vault and is not read until the final evaluation; automated checks print counts only. Limit: this environment cannot sandbox an agent, so isolation rests on a separate workspace, written instructions and an audit of its tool calls, which is reported to the owner. |
| 5 | **Blocking.** An automatic block needs an authoritative identifier match under the documented policy SBP-1 (SANCTIONS_BLOCKING_POLICY.md). A fuzzy, partial or similarity-based name match never blocks. A reviewer's decision follows the compliance workflow and does not become an automatic block. This narrows the design text of section 7.4, which also allowed a reviewer confirmation to block. Done in step 6C-1 (D-143). |
| 6 | **Case candidates are in 6C**, kept separate from confirmed investigations. They carry no owner, review status or decision; a person accepts, escalates and decides in the Phase 7 workflow. A test enforces it. |
| 7 | **Data additions** (additive, with migration, rollback and backward-compatibility tests): list-entry identifiers (kind and token), a table of **name aliases**, sanctions **program** code and name, a company **registration identifier**, and a **commodity price history** whose rows carry source, currency, effective dates and provenance (the generator version and parameter set that made the prices). They replace the alias-group id and the "optional" price history of the dataset specification section 7.4. |
| 8 | **Versioned migrations.** All additive changes go through the migration registry (D-141): ordered, checksummed, applied once, rolled back only for the last one, history never edited. |
| 9 | **Restricted data** as approved: income bands as context; PEP for enhanced due diligence and never as evidence by itself; no age bands in the first version; no raw date of birth as a detection feature. |
| 10 | **A finding about the Gold invoice features (C-070).** In dataset A the overpaid and below-range invoice counts were 0 for every customer because the generated data has none (every invoice is paid exactly in full; none is priced below its range), not because Gold is wrong; Gold counts them correctly on made-up rows. A latent weakness was found: Gold leaves an invoice out silently when the exchange-rate table has no row for its issue date, even for dollars. The invoice reconciliation of 6C must treat dollars as rate 1 and flag a missing rate as incomplete (D-006). The generator must produce overpaid, underpaid and below-range invoices (acceptance check in the dataset specification). |

### Step 6C-1 as carried out (2026-12-06)

Done, with evidence in PHASE6C_G1_REPORT.md: the migration registry; the finding-contract tables and their validator; processing state and late-arrival classification; the extended practice world with hand-worked answers; the invoice-feature check; the replacement of the name-based block (moved forward from 6C-5 because it corrected a rule violation); the seed vault and commitments. Gate G1 was accepted by the owner, who approved step 6C-2 to be carried out one step at a time (see "Step 6C-2 as approved" below).

### Step 6C-2 as approved (2026-12-06; D-144 to D-147)

Approved design (profiles inside the existing generator; declarative held-out templates written by a separate writer agent and reviewed for overlap by a separate reviewer agent; procedural separation, stated as such). **Each step needs the owner's separate approval and ends with a stop.** The baseline for the whole step is the measured full run of commit `5b1440e` (TEST_BASELINE.md).

| Step | Work | Status |
|---|---|---|
| 0A | Verify the baseline, run the full suite once on a clean copy, record fingerprints and hashes, create and push only the annotated tag `gen-v0.1.0-pilot` | **Done 2026-12-06** (1,688 passed, 0 skipped) |
| 0B | Documents and board only: version register, test baseline, access-control record, withdrawn drafts, decisions | **Done 2026-12-06** (this step; no code changed) |
| 1 | DM2 design and the pinned DM1 view (`model_spec.py`, `model.py`, `tests/test_platform_versions.py`, `tests/dm1_baseline.json`, `DM2_ADDITIONS.md`) | **Done 2026-12-06**, commit `ad61d80` (design only; nothing reads DM2 yet; 1,710 passed) |
| 2 | Profile `c6`, version `0.2.0`, recipes, dataset manifest and lock (`config.py`, `writer.py`, `batches.py`, `manifest.py`, `__main__.py`, `tests/test_platform_generator_versions.py`) | **Done 2026-12-06** (the c6 data are the existing scenarios plus empty DM2 fields; DM2 content comes in steps 4 to 6) |
| 3 | Bronze and Silver contracts accept the DM2 fields; list identifiers become tokens by type (local stand-in only; `docs/platform/IDENTIFIER_PRIVACY.md`, D-148) | **Done 2026-12-06** (no Databricks, no migration) |
| 4 | Template vocabulary, validator, interpreter, development templates 1 to 4 and families 1 to 5, signatures, capacity worksheet (`aml_platform/generator/c6/`, `docs/platform/C6_TEMPLATE_VOCABULARY.md`, `PHASE6C_CAPACITY_WORKSHEET.md`, D-149) | **Done 2026-12-06** (templates are not wired into any dataset yet; capacity finding: 5% companies is too few, see D-149) |
| 5 | The templates in the c6 data: gate G2 decisions, planner, continuous onboarding, identifiers and aliases, answer-key tables, sharing cap and audit, referential-integrity checks (D-150) | **Accepted 2026-12-07** (local only; D-151; open statistical failure carried to step 7: pooled payment margin) |
| 6 | Late posting, late feeds, backfill release (`generator/posting.py`, D-152) | **Accepted 2026-12-07** (cut-off release; local only) |
| 7 | Hidden-clue and leakage checks with the margins pinned in code and the grouped-split AUC protocol; confidence intervals and amount-distribution checks; investigate the failing pooled payment margin, the online-session gap and the story wallets and companies no ordinary customer uses; **commodity price history (DM2): owned by step 7** | **Accepted 2026-12-07** (D-153; pooled payment margin fails and is left open; local only) |
| 8 | Writer and reviewer workspaces, instructions, seal and audit tools (no agent started) | **Accepted 2026-12-08** (D-154, D-155; no session started; starting one needs its own approval) |
| 9 | Dry-run on a small recipe, measurements, small Gold compatibility check | **Accepted 2026-12-08** (D-156; local only; Gold gaps listed, none changed) |
| 10 | Gate G2 report (written as the project readiness report, `READINESS_REPORT.md`, D-157) | **Written 2026-12-08, awaiting approval** |

Gate G2 is as in the table above plus: the tag record can be verified from the tag message, the lock tests pass, the test-id comparison with the baseline is complete, and the AUC protocol result is reported. A small dry-run is not evidence of full-scale readiness.
