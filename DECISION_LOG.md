# DECISION_LOG.md - platform decisions waiting for the owner

**There is one history of decisions: DECISIONS.md** (D-001 to D-036 and D-039 to D-069 decided or recorded; D-037 reserved and open; with options, reasons and rejected choices). To avoid two logs that disagree, this file does not copy it. It lists what is still open for the platform. When a decision is made, it is written into DECISIONS.md as the next D- number and removed from here.
If the owner would rather have this file as the only log, that is the first open decision below (moving the history would need approval).

## Already decided (see DECISIONS.md)
| ID | Short form |
|---|---|
| D-005, D-006, D-002 | Never expose the answer key; an outage is never "all clear"; code checks the model. **Findings 7.3 and 7.4 in IMPLEMENTATION_STATUS.md show gaps in the first two today** |
| D-030 | Production engineering practices on synthetic data |
| D-032 | Databricks Free Edition (to be revisited if it cannot support the targets) |
| D-031, D-033, D-034 | PDF reports and timed trial (not in the new prompt; see P-4) |
| D-035, D-036 | Work on `production-hardening`; `main` untouched without permission; existing version kept separate |

## Phase 1 proposals, accepted on 2026-11-26 (full text in DECISIONS.md)
The Phase 2 instruction referred to the approved Phase 1 model; Claude said it would read that as approval, and the owner did not object when approving the build plan.
The independent review on 2026-11-26 changed the design details but none of the recommended options. D-047 now states its limit honestly: free text can still contain names. **Note for D-049 and D-052: the storage estimate assumes features only for evaluated subjects and dates.**
| ID | Proposal |
|---|---|
| D-039 | Neutral ids |
| D-040 | Customers, accounts (with holders) and outside parties as separate tables |
| D-041 | One row per payment, plus a per-account activity table |
| D-042 | Exact money types, UTC times |
| D-043 | Pipeline tests keys and links; bad rows go to quarantine |
| D-044 | Keep history; score 'as of' a date |
| D-045 | Separate answer key, leakage rules and tests |
| D-046 | New catalog `aml_platform_dev` with layer schemas (answers P-6) |
| D-047 | Restricted schema for personal data; no structured name field goes to a model; free text held back until redaction is tested |
| D-048 | Bronze keeps every value as text, with lineage |
| D-049 | Clustering, not partitions; process only changes |
| D-050 | Databricks owns alerts and history; Supabase owns live cases (answers the ownership part of P-7) |
| D-051 | Map Salesforce's structure; do not copy its records |
| D-052 | 180 days, uneven activity, grow in four steps |

## Open, from before Phase 1
P-3 (first scope) was settled by the Phase 2 instruction, which asked for all 12 typologies.

| Ref | Question | Options | Recommendation |
|---|---|---|---|
| P-1 | Decision log | (a) Keep DECISIONS.md as the one log, this file as the open list; (b) move all history into DECISION_LOG.md | (a): nothing moves, existing links stay valid |
| P-2 | Relation to the earlier plan | (a) The new 15-phase roadmap replaces it and absorbs its fixes; (b) finish the old plan first | (a) |
| P-4 | PDF reports and time saved | (a) Keep, in Phase 12; (b) drop | Owner's choice; (a) if the manager report is still wanted |

## Decided for Phase 2 on 2026-11-26
D-053 past alerts from a pretend older system; D-054 `GENERATION` run layer; D-055 fixed lists; D-056 new folder `aml_platform/`; D-057 laptop first, pilot P0.
Made by Claude inside the approved plan, open to change: D-058 plain-Python batches; D-059 Parquet text files with receipts; D-060 checks from the model; D-061 how planted patterns are kept from giving themselves away.
From the Phase 2 review, also open to change: D-062 files verified before checking; D-063 synthetic-data promises kept apart from Silver rules; D-064 stories also judged on whole accounts, reported and not tuned.

**2026-11-26: the owner accepted the Phase 2 review** ("I accept the review.") with the unfinished work still open. D-062 to D-064 were made during that review and were not discussed one by one. The acceptance does not start the Databricks step, scaling or Phase 3.

**2026-11-27, made during the Databricks review, open to change:** D-070 answer-key facts never saved under `monitoring`; D-071 the start script judges results and blocks after a doubtful run; D-072 the Spark writer reads files back.

## Open now
| Ref | Question | Recommendation |
|---|---|---|
| P2-F | Accept the Databricks review? | **Done 2026-11-27:** accepted, with the open points still open |
| P2-G | The old pilot data with facts about the answer key | **Decided:** kept and left unused; the next run starts in a new place (D-073) |
| P2-H | What did the pilot use? | **Done:** 0.93 DBU of job compute for the three runs |
| P2-I | Commit the Databricks work and its review? | **Done:** local commit, not pushed |
| P2-J | Approve the plan for faster runs and adding data in parts? | **Done 2026-11-27:** step A approved with the three recommendations (D-074) |
| P2-K | Accept step A, and approve step B? | **Done 2026-11-27:** "I accept step A. Commit it without pushing, then start step B" |
| P2-L | Accept step B? | **Done 2026-11-27:** accepted |
| P2-M | Approve step C: three one-time Databricks runs in two new catalogs? | **Approved 2026-11-27:** "I accept step B. Commit it without pushing. I approve step C with two new catalogs" |
| P2-N | Accept step C (writing target met, checking target missed by about 15 s)? | **Done 2026-11-27:** accepted |
| P2-U | Approve the plan to test the normal data in Databricks? | **Step A approved 2026-11-27:** "Approve step A. Retire the old test areas and keep them" |
| P2-V | Accept step A and approve the two Databricks runs? | **Approved 2026-11-27:** "I accept step A. Commit it without pushing. Approve step B: both runs. Nothing urgent needs the daily allowance." |
| P2-W | Accept step B? | **Done 2026-11-27:** accepted. On 2026-11-28 the owner chose to pass 1% of the target before thinking about Bronze |
| P2-X | One small query to learn the computing used by the two runs? It uses a little of the daily allowance | Yes |
| P2-Y | Approve building the third part on this computer (step A, to 1.2%)? | **Approved 2026-11-28:** "Approve step A to reach 1.2%." |
| P2-Z | Accept step A, and approve the one Databricks run that adds part 3 (step B)? | **Approved 2026-11-28:** "complete untill loqds to databricks" |
| P3-A | Accept the 1.2% result? | **Done 2026-11-28:** accepted. "I accept the 1.2% result. Commit it without pushing. Approve step A for 10,000." |
| P3-B | Warning tests (step A for 10,000 is done): what next? | **Done 2026-11-28:** accepted; change nothing now. "I accept step A. Commit it without pushing. Change nothing now." The test rule is still open and matters before 10,000 customers |
| P3-C | Start Phase 3 (Bronze)? | **Approved 2026-11-28:** "I approve starting Phase 3." A plan was shown first (docs/platform/PHASE3_BRONZE_PLAN.md) |
| P3-D | Approve step A (build on this computer) with choices A to D? | **Approved 2026-11-28:** "Approve step A with your recommendations." |
| P3-E | Accept step A, and approve the two Bronze runs? | **Done:** approved 2026-11-28; both runs passed on 2026-11-29 UTC and Phase 3 was independently reviewed |
| P3-F | Add a blocking check that compares every Bronze value with its source file (finding F1)? | **Built 2026-11-29 on this computer:** 1,140 tests passed (39 new) |
| P3-G | Accept the value check, and approve one check-only run (`verify`) in Databricks? | **Done 2026-11-29:** approved and passed: 240,363 rows compared, no differences. Finding F1 closed |
| P3-H | Accept Phase 3 (Bronze) as complete, with findings F2 to F7 open? | **Accepted 2026-12-01:** the owner approved Phase 4 and chose "Accept Phase 3 and push now". Findings F2 to F7 stay open |
| P4-A | Start Phase 4 (Silver)? | **Approved 2026-12-01:** "I approve Phase 4." A plan was shown first and approved (docs/platform/PHASE4_SILVER_PLAN.md). Gold is not authorized |
| P4-B | Where does the secret key for personal-data tokens live? | **Decided 2026-12-01:** a Databricks secret. **Created 2026-12-01** (scope `aml_platform`, key `token_key`) by a one-off program after the owner's "Yes, create the secret for me"; the value was never shown to anyone. Whether a job can read it: not yet shown |
| P4-C | Approve the one Databricks run (`silver`)? | **Approved 2026-12-02:** "run in databricks and once done let me know". It **failed** 2026-12-03 (workers lacked our code, C-052) |
| P4-D | Approve a second `silver` run with the fix? | **Approved 2026-12-03:** "Approve one more Silver run." **It succeeded:** 249,387 Silver rows, 0 rejected, 388 checks, 0 failed |
| P4-E | Accept Phase 4 (Silver)? | **Accepted 2026-12-03:** "Accept Phase 4. Commit and push it to production-hardening." The value comparison it left open was closed the same day (P4-F) |
| P4-F | Add a check comparing every Silver value with its Bronze text, and run it? | **Done 2026-12-03:** approved, built, and the Databricks run passed: 249,387 rows compared, no differences |
| P4-G | Accept the value check? | **Accepted 2026-12-03:** "Accept the value check. Commit and push it to production-hardening." |
| P5-A | Start Phase 5 (Gold)? | **Approved 2026-12-03** ("I approve Phase 5"). The owner asked twice for a better, double-checked plan including security; version 3 approved (docs/platform/PHASE5_GOLD_PLAN.md) |
| P5-B | What do profiles contain before scoring is chosen? | **Decided:** facts and flags, no 0 to 100 score |
| P5-C | Where are the extra Gold tables defined? | **Decided:** in Gold's own code; the design file is not edited |
| P5-D | On which days are features calculated? | **Decided:** active days plus month ends |
| P5-E | Download real Spark (`pyspark`) to test Gold commands on this computer? | **Decided yes** (pypi.org, about 450 MB, in a separate environment) |
| P5-F | Save stage 5A to GitHub? | **Decided 2026-12-04:** "Commit and push Gold 5A" (branch `production-hardening` only). The Databricks run of 5A is not yet approved |
| P5-G | Run Gold 5A once in Databricks? | **Approved and run 2026-12-04:** "Approve the Gold 5A run." Succeeded (run 138648525454723) |
| P5-H | Accept stage 5A, save the run record, and start 5B? | **Decided 2026-12-04:** "Accept Gold 5A, commit and push, then start 5B." Commit and push to `production-hardening` only. 5B is built on this computer; its Databricks run is not yet approved |
| P5-I | Save stage 5B to GitHub, and run it once in Databricks (step `gold2`)? | **Decided 2026-12-05:** "Raise the limit to 2 hours, commit and push 5B, then run it in Databricks." Push to `production-hardening` only (D-116). Pushed `b61c6f5`; the run `391583498844524` failed (C-062) |
| P5-J | Save the fix (D-117) and run 5B once more in Databricks? | **Decided 2026-12-05:** "Commit the fix, run it in Databricks, and push if all tests pass." Run `655013500997512`: built, 404 checks passed, one proof differed (C-063) |
| P5-K | Save the rounding fix (D-118), unlock the launcher and run once more? | **Decided 2026-12-05:** "Commit the rounding fix, unlock one run, and run it." One run only (D-119). Run `668947616884496` **succeeded** |
| P5-L | Accept stage 5B and save the run record? | **Decided 2026-12-05:** "Accept 5B, commit and push, then do the access look." Push to `production-hardening` only. The access look is read-only; any change needs a new approval |
| P5-M | What to change about access after the read-only look? | **Decided 2026-12-05:** "Accept the access recommendation, save it, and write the Gold explanation." Nothing is changed now; the rule for future accounts is D-120 |
| P6-A | Phase 6: model learning source, name screening, who scores, which data? | **Decided 2026-12-05** (D-121 to D-123): past case results; one screening step may read names; a separate program Claude runs; existing data |
| P6-B | Approve the Phase 6 plan (docs/platform/PHASE6_DETECTION_PLAN.md)? | **Decided 2026-12-06:** "Approve the Phase 6 plan with both recommendations, start 6A" |
| P6-C | Real-time requirement (stop within milliseconds, work with real data): what may be blocked automatically, and is the fast path built in Phase 6? | **Decided 2026-12-06:** both recommendations (D-124, D-125) |
| P6-D | Stage 6A reviewed: keep the rules as scored, or loosen or tighten them before stage 6B? | **Waiting for the owner.** Recommendation: do not tune on 3 stories; see the plan, "What this means" |
| P6-E | After detector D2 (precision up 3 to 6 times, recall down by more than half): score the sealed datasets C and D now, or change the rules again first? | **Decided 2026-12-06:** "Score C and D once now, then start 6B". Scored once each; the sealed sets are now used up for D2 (D-132) |
| P6-F | After the sealed scores (precision of the HIGH queue 0.155 and 0.167): refine the rules on the development data only and check once on sealed data? And, since C and D were already scored, which data is the final check? | **Decided 2026-12-06:** the owner asked for the root-cause analysis and refinement ("Do not proceed to the next stage or modify main without my approval", so 6B is not started) and chose two new sealed datasets, E (seed 34000001) and F (seed 35000001). Detector D3 (D-133). Scored once on E and F (D-134): the HIGH queue is right for 0.381 of its customers and finds 0.364 of the laundering customers (E 0.522 and 0.545, F 0.210 and 0.182). **Waiting for the owner:** accept D3 as it is, change the rules again (new sealed datasets needed), or start 6B |
| P6-G | Approval of D3 as the baseline, the Gold near-limit enhancement and stage 6B (nine more patterns, including cash-intensive) | **Decided 2026-12-06** ("I accept D3 provisionally", ten points; do not start the next stage or deploy anything): D3 frozen (pinned by a fingerprint test), E and F kept as benchmarks, Gold enhancement D-135, stage 6B D-136, refinement on development data D-137, one-time scoring on C and D for the nine patterns. Stage 6B built and scored once on C and D (D-138): pooled precision/recall by pattern, any finding: hawala 0.217/0.833, trade 0.308/0.667, funnel 0.125/0.286, crypto 0.095/0.500, cash 0.066/0.571, shell 0.066/0.875, real estate 0.041/0.667, luxury 0.040/0.714, sanctions 0.021/1.000; all twelve at HIGH 0.126 to 0.153 / 0.43 to 0.46. **Waiting for the owner's review**; no pattern is called validated; no next stage and no Databricks run without separate approval |
| P6-H | Stage 6C design (better detection quality) | **Direction approved 2026-12-06 with additional requirements** (temporal graph, cross-customer detection, sequence analysis, baselines, de-duplication and case aggregation, evidence completeness and data quality, incremental processing, late data and backfills; four new datasets; generator and additive Gold approved; restricted data for synthetic use). Final design, dataset specification, Gold dictionary and roadmap: see P6-I |
| P6-I | Stage 6C final design package | **Decided 2026-12-06:** approved with conditions (D-140): datasets 6C-A to 6C-D, 12 months, 20 and 40 scenarios per typology, independent agent for held-out templates, additive data additions, case candidates in 6C, fuzzy name never blocks. "You may proceed with the approved local Stage 6C work in accordance with the roadmap and its approval gates" |
| P6-J | Gate G1 of Stage 6C (foundations): review PHASE6C_G1_REPORT.md and approve step 6C-2 (generator v2 and the independent agent's workspace) | **Waiting for the owner.** P6-I decided 2026-12-06 (design package approved with conditions, D-140). Done in 6C-1: versioned migrations, finding contract, processing state, practice world, invoice check, identifier-only blocking, seed vault. Nothing generated, no Databricks, no deploy |
| P6-K | Gate G4a: accept stage 6C-4 group 4a? | **Waiting for the owner.** Requirements remain open (including docs/platform/PHASE6C_G4A_REPORT.md section 11). F1 past-day proof: 36 of 36 month ends passed across two code versions, 17 on `32abb18` and 19 on `7e931af`. F2: 36 of 36. Month ends only. Update 2026-12-11: step S3 accepted (D-166: F2 tables in the registry, build rollback); section 11 of the report says what is still untested |
| P5-N | Accept Phase 5 as complete, and save the explanation and the review? | **Decided 2026-12-05:** "Accept Phase 5, commit and push." Push to `production-hardening` only. Phase 6 needs its own approval and a plan first |
| P2-R | Accept the fixed normal data? | **Done 2026-11-27:** accepted |
| P2-S | Devices target | **Decided:** keep about 1.3 per customer (D-081) |
| P2-T | Commit this work on this computer (no push)? | **Done:** committed locally |
| P2-Q | Target size | **Changed 2026-11-27:** 10 million payments instead of 20 million (D-083); the other targets halved |
| P2-O | Plan to reach about 100,000 rows | **Local build approved 2026-11-27:** "I accept step C. Commit it without pushing. Build the 100,000-row plan on my computer only" |
| P2-A | Try the pilot in Databricks? | **Done:** it ran on 2026-11-26 and was reviewed on 2026-11-27 |
| P2-E | The Databricks generator took about 30 s per batch; estimate about 33 hours of writing for 20 million. Which way to make it faster? Options A to D in docs/platform/PHASE2_DATABRICKS_REPORT.md | Measure option A (fewer, larger Spark writes) at pilot size first; no larger data until a plan is approved |
| P2-B | Reduce the remaining clues (payment counts, company share) before any detector is measured? | Not before Phase 6: changing activity volume also changes how realistic the data is |
| P2-D | Add deliberately broken records (planned in the roadmap) for testing Bronze and Silver? | Yes, as an option that is off by default, before Phase 3 |
| P2-C | Push this work? It is committed on the owner's computer only ("Commit it on my computer only. Don't push."). The repository is public and the documents describe current weaknesses | Owner's choice; review those documents first |

## Open, needed later
| Ref | Question | Phase |
|---|---|---|
| D-037 | How the new version is kept apart from the live app and data (second deployment target, or local only) | before 2/3 |
| P-8 | Second Supabase project or the existing one, and where the case audit history lives | 11 |
| P-9 | ML or rules only, and how to judge ML fairly | 6 |
| P-10 | Which agents call a model, and the spending limit | 9 |
| P-11 | Budget, if Free Edition proves too small; whether Kubernetes is justified | when known, 13 |
| P-12 | The existing version's two failing jobs: (a) repair them in a separately approved task; (b) pause the weekly canary until it is repaired; (c) leave as is. A deployment replaces the live version, so it needs approval | any time |
| P-13 | The workspace also holds other projects: are they the owner's, do they stay, and how much of the shared quota may this project use? | before any Databricks run |
