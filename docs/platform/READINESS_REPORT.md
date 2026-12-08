# AML Investigation Copilot: readiness report

Date: 2026-12-08. Branch `production-hardening` (head `22adb76` when written). Stage 6C-2, step 10.

## 0. The verdict

**This project is not production-ready, and nothing in it shows how it would perform at a real bank.** All data is made up.
The same author wrote most of the data, the detection rules and the checks. No real payment system, real customer or real
investigator has ever been connected.

What it does show: a data pipeline that runs and can be reproduced, twelve rule-based patterns that find some planted
stories with **many false alarms**, and honest records of what fails.

**Words used.** *Precision:* of the customers flagged, the share that belong to a laundering story. *Recall:* of the laundering
customers, the share found. *95% interval:* the range that very likely holds the true figure; a wide one means little data.
*Clue score (AUC):* how well a single property separates two groups; 0.50 means it tells nothing. *DM1 / DM2:* the original
data design, and the original plus additions. *c6:* the newer generator profile that writes DM2.

## 1. Status at a glance

### Implemented and tested

| What | Evidence |
|---|---|
| Data generator for the original design (DM1), repeatable | Two fingerprints pinned by tests; Databricks data matched the computer's |
| Bronze and Silver for DM1, in Databricks | 240,363 rows to 249,387 rows; 0 rejected; every value compared with its source |
| Gold for DM1, in Databricks | 18 tables, 1,576,016 rows, 404 checks, second calculator, past-day proof |
| c6 data with 108 development scenario templates (local) | Data rules 474 of 474 on both development-size trial sets |
| Bronze, Silver and Gold reading c6 data (local stand-in) | Checks and second calculator agree; rebuilding gives the same tables |
| Fast path agrees with Gold on the facts it uses | 0 differences on every comparison made (about 2.2 million facts per development set) |
| Blocking only on an official identifier match, never on a name | Tests refuse names, scores and loose ids |
| Answer key kept away from detection | Tests; separation checks 4 of 4 |
| Dataset manifests and locks; sealed seeds fixed in advance | Damage detected; seed commitments published |

### Implemented but not fully validated

| What | Why not validated |
|---|---|
| All 12 detection patterns | Measured on 3 to 6 made-up stories per pattern, DM1 data; never on c6; never on real data |
| Risk scores | Points chosen by the author; not calibrated |
| Writer and reviewer restrictions | Tested with a stand-in for the AI service; never signed in |
| Finding record format ("contract"), processing state, database changes with undo | Tested on made-up rows; **no detection run uses them** |
| Late-payment generation | Matches its design; detection does not act on it |

### Partially implemented

| What | Present | Missing |
|---|---|---|
| Sanctions screening | Name closeness; identifier-based blocking | Aliases; identifiers in findings and scores |
| Commodity price history | Made, loaded into Bronze and Silver | Gold does not read it |
| Late arrival | Data, loading, Gold counts by recorded date, a function listing late payments | Reassessing findings |
| Evidence in findings | Payments for most patterns | Trade and crypto findings cite no invoice, payment or event |
| The held-out test | Folders, instructions, check, seal, review, audit | The templates, and the generator part that would use them |

### Not implemented

Anomaly, graph or trained models; case candidates; a review queue or workflow for held payments; case management; AI agents
and tool access on the new platform; dashboards; deployment of the new platform; real-time connection; Gold version 2;
reassessment after late data; sealed datasets.

### Failed or inconclusive

| What | Result |
|---|---|
| Payments per customer, story customers against others | **FAIL** (section 10) |
| Several other payment margins | **INCONCLUSIVE** |
| Detection quality | Low precision for every pattern; the best queue measured is right 0.38 of the time, on little data |
| Gold's past-day proof on a day with no payment | **Fails** (a defect of the proof, section 6) |
| Databricks job steps on c6 data | **Refuse it** |
| Older application: a failed linked-account search | **Fixed in code on 2026-12-08, not deployed** (D-038); the deployed app and `main` can still end as "no action" |

## 2. Architecture and completed stages

There are two separate systems in the repository.

**Version 1, the older application** (`aml_copilot/`): one account number in; evidence from three data systems; a typology
match; a drafted report; a fact check; a person decides. It never files anything. **Two of its Databricks jobs were failing
when last read (2026-11-26); not re-checked.** A safety fault is open (section 13).

**Version 2, the new platform** (`aml_platform/`), the subject of this report:

```mermaid
flowchart LR
    GEN["Generator (made-up data)"] --> LAND[("Input files")]
    GEN --> KEY[("Answer key, kept apart")]
    LAND --> BRZ[("Bronze: as it arrived")]
    BRZ --> SLV[("Silver: cleaned, personal data tokenised")]
    SLV --> GLD[("Gold: facts per day and customer")]
    GLD --> SLOW["Slow path: 12 patterns, findings and scores"]
    GLD --> FAST["Fast path: 3 patterns, allow, hold or block"]
    SLV --> NAMES["Name screening"] --> SLOW
    KEY --> SCORE["Scoring program only"]
    SLOW --> SCORE
    SLOW -. "not built" .-> PEOPLE["Review queue and a person"]
    FAST -. "not built" .-> PEOPLE
```

| Phase (of 0 to 14) | State |
|---|---|
| 0 Review of the old project, 1 data design | Done |
| 2 Made-up data | Done at small size: 6,000 customers, 120,000 payments in Databricks, about 1% of the 10 million goal |
| 3 Bronze, 4 Silver, 5 Gold | Done and accepted, run in Databricks (DM1) |
| 6 Detection | Partly: 6A and 6B built and scored on this computer; 6C-1 foundations; 6C-2 steps 0A to 10 |
| 7 to 14 (monitoring many customers, near real time, agents, tools, cases, dashboards, release, hardening) | Not started |

## 3. Data: generation, validation, reproducibility

| Data | What it is | Where | State |
|---|---|---|---|
| Pilot and "normal" (DM1) | Up to 6,000 customers, 120,000 payments, 12 patterns | Computer and Databricks | Passed their checks |
| A to F (DM1) | Detection datasets of 6,000 customers | Computer | A, B development; C to F used up by scoring |
| c6 trial copies of 6C-A and 6C-B | 6,000 customers, 363,360 payments, 545 days, 720 scenarios each (240 laundering, 480 look-alike) | Computer | Checked; **not locked**, so not yet the official datasets |
| c6 dry run | 500 customers, 10,000 payments, each template once | Computer | Used for step 9 |
| 6C-C, 6C-D (sealed) | For the final test | | **Do not exist.** Only their seed commitments are published |

**Validation of the c6 trial sets (step 7):** 474 of 474 data rules, 4 of 4 answer-key separation checks, 0 of 36 hint tests
outside limits; 72 of 720 scenarios still running at the end; posting delays within 3 points of 85/12/3% (measured in step 6).
The payment margin fails (section 10).

**Reproducibility:** the same code and seed rebuilt development set A with the same fingerprint; two complete 10,000-payment
runs gave the same data, all 50 Silver and Gold tables and the same findings; a locked copy detected one damaged file.
**Not tested:** another computer, operating system or library version.

**Time and memory (stand-in, 10,000 payments):** whole run 235 seconds, peak 487 MB; Bronze and Silver 126 seconds of it.
Making a development-size set took about 50 seconds; **loading one through Bronze, Silver and Gold is not measured.**

## 4. The twelve typologies

All twelve have rules, and **none is validated**. Figures are customers, newest measured version of each rule, on sealed DM1
datasets (3 stories per dataset). Intervals were computed for this report from the recorded counts; they treat customers as
independent, which they are not, so **the true uncertainty is wider**. Rules have since moved to version D5, which changed only
fast-path blocking; D5 itself has not been scored. **Nothing has been measured on c6 data.**

| Typology | Rule | Judged | Version, data | Right / false / missed | Precision (95%) | Recall (95%) | Known gaps |
|---|---|---|---|---|---|---|---|
| Structuring | STR-A1, STR-C1 | daily, both paths | D3, E+F | 5 / 30 / 1 | 0.14 (0.06-0.29) | 0.83 (0.44-0.97) | Persons only; look-alikes not separable |
| Layering | LAY-A1 | daily, both paths | D3, E+F | 7 / 80 / 12 | 0.08 (0.04-0.16) | 0.37 (0.19-0.59) | Weakest of the three |
| Money mule | MUL-A1 | daily, both paths | D3, E+F | 8 / 11 / 11 | 0.42 (0.23-0.64) | 0.42 (0.23-0.64) | Unstable: all 3 stories on E, 1 of 3 on F |
| Funnel account | FUN-I1 | month end, slow | D4, C+D | 2 / 14 / 5 | 0.12 (0.03-0.36) | 0.29 (0.08-0.64) | A funnel across two months is missed |
| Shell company | SHE-I1 | month end, slow | D4, C+D | 7 / 99 / 1 | 0.07 (0.03-0.13) | 0.88 (0.53-0.98) | Start-ups look the same |
| Trade-based | TRA-I1 | month end, slow | D4, C+D | 4 / 9 / 2 | 0.31 (0.13-0.58) | 0.67 (0.30-0.90) | Cites no payments; fixed prices |
| Cash-intensive | CAS-I1 | month end, slow | D4, C+D | 4 / 57 / 3 | 0.07 (0.03-0.16) | 0.57 (0.25-0.84) | Noisy |
| Crypto cycling | CRY-I1 | month end, slow | D4, C+D | 4 / 38 / 4 | 0.10 (0.04-0.22) | 0.50 (0.22-0.78) | Cites no events |
| Real estate | REA-I1 | month end, slow | D4, C+D | 4 / 93 / 2 | 0.04 (0.02-0.10) | 0.67 (0.30-0.90) | Ordinary buyers look the same |
| Luxury assets | LUX-I1 | month end, slow | D4, C+D | 5 / 120 / 2 | 0.04 (0.02-0.09) | 0.71 (0.36-0.92) | Wealthy buyers look the same |
| Hawala | HAW-I1 | month end, slow | D4, C+D | 5 / 18 / 1 | 0.22 (0.10-0.42) | 0.83 (0.44-0.97) | Only partly visible in bank data |
| Sanctions evasion | SAN-N1, O1, C1, I1 | month end, slow | D4, C+D | 6 / 285 / 0 | 0.02 (0.01-0.04) | 1.00 (0.61-1.00) | Name closeness floods; no aliases |

| The whole queue (customers whose combined score is HIGH) | Right / false / missed | Precision (95%) | Recall (95%) |
|---|---|---|---|
| Twelve patterns, D4, C and D | 48 / 298 / 59 | 0.14 (0.11-0.18) | 0.45 (0.36-0.54) |
| Three patterns, D3, E and F | 16 / 26 / 28 | 0.38 (0.25-0.53) | 0.36 (0.24-0.51) |

These two rows use different rules and datasets and must not be read as before and after.

For c6, each typology has 4 development laundering templates and 5 look-alike families (108). **No held-out template exists.**

## 5. Detection: rules, slow path, fast path

No AI language model and no learned model is used anywhere in the new platform's detection.

| | Slow path | Fast path |
|---|---|---|
| Reads | One Gold build | Facts held in memory, payment by payment (a replay of recorded data) |
| Patterns | All 12 (3 daily, 9 at month end) | Structuring, layering, money mule |
| Produces | Findings with reasons and payments; scores 0 to 100 | ALLOW, HOLD (for a person) or BLOCK |
| Blocking | Never | Only on an official identifier match (policy SBP-1) |
| Measured | Step 9, c6 dry run: 113 findings, not scored | Step 9: 9,947 decisions, median 0.09 ms. Stage 6A: median 0.31 ms, slowest 412 ms (memory clean-up); an account with 10,000 payments in 30 days took 99 ms |

**A HOLD goes nowhere today:** there is no queue or person's screen to receive it. The timings exclude network and storage.
Laundering payments held by the fast path before they went were few (D4: 15 of 279 and 12 of 290). Tests that deliberately
break the code were run for the first three patterns, **not for the other nine**.

## 6. Silver and Gold compatibility

| | DM1 | c6 (DM2) |
|---|---|---|
| Bronze, Silver | Databricks and local | Local only: 424 checks and 264 value checks pass, 0 quarantined (step 9) |
| Gold build and checks | Databricks and local | Local only: 410 checks, second calculator (41,800 rows), no differences |
| Late payments | Not applicable | Past days unchanged in every shared row |
| Databricks job steps | Ran | **Refuse**: Bronze is fixed to the DM1 recipe; Gold needs the Silver job's record and DM1 totals |

**Defect found (not fixed):** Gold's proof that a past day uses no later information picks a month end without checking that
anything was recorded that day. With nothing recorded (a quiet Sunday at 2,000 payments) every row "fails". On days with
payments it passes.

**Never run:** c6 on real Spark or Databricks; c6 Gold at development size. Who may read Gold's sensitive area in Databricks is
not restricted (looked at in Phase 5; you chose to change nothing).

## 7. Commodity price history

| Step | State |
|---|---|
| Generator writes monthly ranges per goods type, with drift and sudden moves, labelled synthetic | Done, tested |
| Trade invoices are priced from their own day's range | Done, tested |
| Bronze and Silver load it | Done, tested (local) |
| Gold compares invoices with it | **No.** Gold uses one fixed range per goods type |
| Effect measured (10,000-payment run) | 2 of 41 ordinary and 3 of 20 scenario invoices judged differently; too few to give a rate |

**No trade-based result on c6 data should be trusted until Gold uses the dated ranges.**

## 8. Identifiers, alternative names and blocking

| Capability | Fast path | Findings and scores |
|---|---|---|
| National identity and company registration identifiers (as tokens) | **Used, for blocking** | Not used |
| Name closeness against the list's main names | Never blocks | Used (sanctions rules) |
| Aliases (alternative names on the list) | Not used | **Not used** |
| Sanctions programme, wallet addresses | Not used | Not used |

On the step 9 practice data the fast path blocked 14 payments of 2 parties, both in laundering scenarios. Two parties prove
nothing about how often an innocent party would be blocked. A token proves two values are equal, not that the list or the bank's
record is correct. Screening of outside parties is by company name only.

## 9. Late arrival and reassessment

Present: late posting, two slow feeds, a late release and a catch-up in c6 data; Bronze and Silver load them without changing
earlier rows; Gold counts a payment from the day the bank recorded it; a function lists late payments and labels them LATE
(up to 30 days) or BACKFILL.

**Not built: nothing reassesses a finding when late data arrives.** Only the practice run calls the listing function. No daily
runner, no superseding finding, no flag to a person. In the 10,000 run, 14 payments arrived after the period (13 late, 1
backfill) and no finding named an affected account.

## 10. Statistics, leakage and confidence intervals

### 10.1 Payments per customer, story customers against others (limits fixed in advance, D-146)

PASS: the whole interval is inside the limit. FAIL: wholly outside. INCONCLUSIVE: it straddles the limit.

| Group, figure (limit) | Set A | Verdict | Set B | Verdict |
|---|---|---|---|---|
| All, mean (10%) | +34.1% (22.9 to 46.6) | **FAIL** | +29.7% (18.3 to 42.1) | **FAIL** |
| All, median (10%) | +34.6% (22.0 to 44.7) | **FAIL** | +30.0% (19.5 to 39.0) | **FAIL** |
| All, 90th percentile (15%) | +26.2% (13.1 to 42.7) | INCONCLUSIVE | +15.2% (3.7 to 25.0) | INCONCLUSIVE |
| All, 99th percentile (25%) | +51.8% (5.1 to 118.5) | INCONCLUSIVE | +49.9% (8.8 to 75.3) | INCONCLUSIVE |
| People, mean (10%) | +18.9% (8.4 to 31.5) | INCONCLUSIVE | +15.9% (3.2 to 30.3) | INCONCLUSIVE |
| People, median (10%) | +21.6% (10.5 to 29.7) | **FAIL** | +21.6% (10.5 to 31.6) | **FAIL** |
| People, p90 (15%) | +13.7% (0.9 to 29.9) | INCONCLUSIVE | -1.2% (-9.9 to 8.8) | PASS |
| People, p99 (25%) | +30.6% (-20.0 to 99.7) | INCONCLUSIVE | +5.2% (-24.0 to 71.1) | INCONCLUSIVE |
| Companies, mean (10%) | +19.3% (-0.1 to 40.9) | INCONCLUSIVE | +14.9% (-1.0 to 33.9) | INCONCLUSIVE |
| Companies, median (10%) | +23.2% (4.4 to 43.5) | INCONCLUSIVE | +16.0% (-1.2 to 34.7) | INCONCLUSIVE |
| Companies, p90 (15%) | +12.8% (-11.1 to 48.4) | INCONCLUSIVE | +7.7% (-20.7 to 51.9) | INCONCLUSIVE |
| Companies, p99 (25%) | +49.3% (-16.7 to 147.8) | INCONCLUSIVE | +17.6% (-13.1 to 61.6) | INCONCLUSIVE |

Cause: stories use companies far more often (25% against 10%), and each story adds about 6 payments. Neither limits nor
ordinary activity were changed (your decision). On the dry run the median also fails (+45%, +60% for people).

### 10.2 Clue tests on things that are not behaviour (limit 0.60)

| Comparison, all clues together | Set A | Set B |
|---|---|---|
| Story customers against others | 0.570 (0.563 to 0.578) PASS | 0.556 (0.547 to 0.565) PASS |
| Laundering against look-alikes | 0.519 (0.501 to 0.532) PASS | 0.525 (0.511 to 0.541) PASS |

Highest single clue: customer type, 0.572 (A) and 0.567 (B), close to the limit. Id formats 0.500; row order and id order at
most 0.54.

### 10.3 Leaks found and what happened

| Leak | State |
|---|---|
| Scenario amounts were whole dollars far more often (59% against 6%) | Fixed (now 8% against 6.5%) |
| Relatives landed in stories of different typologies | Fixed |
| "New account" stories used old accounts | Fixed |
| Any cash deposit outside business hours belonged to a story | Fixed |
| Wallets used by stories were never used otherwise | **Mostly fixed**; about 15% of story customers' wallets still are (about 6% of other customer wallets have no event) |
| Busier story customers | **Open** (10.1) |
| Timing by payment type: story ACH on closed days 6-8% against 3%; story wires and ACH more often in daytime; crypto cash-outs more often in the evening | **Open**, weak (0.50 to 0.60 per payment) |
| Amounts differ by payment type (story wires about 3 times larger; story card payments much smaller) | Open; treated as behaviour, not judged |
| Fewer online sessions in story payments | Not a leak: explained by the kinds of payment |
| DM1 data: planted customers had more payments (16.5 against 9.1), more companies, nothing planted in the first 90 days | **Open for DM1**, so it applies to every detection score in section 4 |
| DM1 "normal" data: KYC risk rating and company volume lean towards some patterns (average of 40 trial sets: 0.56 and 0.45) | Open; inside limits on average |
| Version 1's demonstration data gives the answers away | Open |

## 11. Tests, commits, compatibility

**Latest full run:** 2,178 passed, 0 failed, 0 skipped, 1 warning from a third-party package (clean copy of `f34dfbc`, the
commit that added this report, 30 minutes). Ruff passes. No code has changed since step 9.

| Stage 6C-2 step | Code commit | Tests passed |
|---|---|---|
| Baseline (tag `gen-v0.1.0-pilot`) | `5b1440e` | 1,688 |
| 1, 2, 3, 4 | `ad61d80`, `59a4f6d`, `b87e472`, `59582ac` | 1,710 / 1,742 / 1,767 / 1,958 |
| 5 and remediation | `90665ee`, `e5ef4b2` | 2,012 / 2,031 |
| 6, 7 | `90d90d5`, `a6e2d82` | 2,068 / 2,108 |
| 8, 9 | `9c6d1d1`, `3e894f0` | 2,166 / 2,178 |

Failed full runs are recorded (steps 2, 5 and 9, each fixed and rerun). No test of the 1,688 baseline is missing. Some older
tests were edited with each step; they are listed in `TEST_BASELINE.md`.

**DM1 compatibility:** pilot fingerprint `bd91b055ffd131c7` and half-size `c8379cde4ab99e9a` match their pins today; the DM1
data design is frozen and tested; DM2 is used only where asked for. **Limit:** DM1 has not been re-run in Databricks since the
c6 changes.

**Git:** `production-hardening` only. `main` unchanged at `1de6991`; the baseline tag unchanged. The repository is public.

## 12. The independent writer and reviewer

**Neither has been started; no held-out template exists.**

| Tested (stand-in for the AI service, no account, program version 2.1.335) | Result |
|---|---|
| Reading or writing outside the folder, many path forms, shortcut folders | Refused |
| Commands, web, helpers, connectors, hidden tools | Not available |
| The same without the restriction | Got out, so the test can detect it |

| Limitation | |
|---|---|
| **Signed-in connector isolation is not verified**; the command-line program's sign-in had expired, and `preflight` has not passed | Owner's step before any session |
| Windows puts no barrier between the folders and the project (one account) | A separate Windows account or computer would |
| The development session could open held-out files | Procedure only |
| The writer is an AI of the same family as the developer | Overlap review does not measure this |
| An app update can change the program | Rerun `probe` |

## 13. Remaining work, dependencies, risks, order

### Risks, most serious first

| Risk | Consequence |
|---|---|
| **Version 1's deployed app and `main` can still report a failed or cut-off linked-account search as "no action"** (D-038, C-021). Fixed on `production-hardening` on 2026-12-08, after this report was written; not deployed | A person could be told an account is clear when the search failed |
| Anyone reading synthetic scores as bank performance | A false sense that laundering is caught |
| Same author for data, rules and checks; open clues in the data | Scores better than they deserve |
| About 6 false alarms for every right one in the twelve-pattern queue | Unusable workload |
| Version 1's jobs failing with no alerts (as read 2026-11-26) | Faults go unnoticed |
| The writer's separation relies on one program's restrictions | The held-out test could be contaminated without proof |
| Stand-in database is not Databricks | Surprises at the first c6 run (earlier phases had several) |
| Cost and quota of the free Databricks workspace | Larger sizes may not be possible |

### Recommended order

Each item needs your approval. Stage names are those of `PHASE6C_ROADMAP.md`.

| No. | Work | Depends on | Why here |
|---|---|---|---|
| 1 | Version 1: the "looks all clear" fault is fixed in code (D-038); keep the old deployment out of use until the owner approves deploying the fix; decide about its failing jobs | Owner's approval | The only known fault that could mislead a person |
| 2 | Decide the payment margin: keep it as a stated limitation, or change the data design | Nothing | Changing the data after datasets are locked costs a new version |
| 3 | Fix Gold's past-day proof; Gold uses dated prices (part of 6C-4) | Item 2 not required | Needed before trade results mean anything |
| 4 | Make, check and lock the development sets 6C-A and 6C-B (6C-3); measure the full pipeline | Item 2; approval for the size | Everything after needs them |
| 5 | Rest of Gold version 2 (6C-4), then the detection framework: full finding records, late-data runner, identifiers and aliases (6C-5) | Item 4 | Closes the gaps of sections 8 and 9 |
| 6 | Typology work, scores, fairness, performance (6C-6, 6C-7) | Item 5 | |
| 7 | Writer, then reviewer; **build the generator part that uses held-out templates** (no stage owns it yet) | Sign-in and `preflight`; your separate approval. Can start any time after item 2 | Must be done before the freeze |
| 8 | Freeze (6C-8), sealed run (6C-9), review (6C-10) | Items 6 and 7 | The only fair test |
| 9 | Databricks (6D): job steps learn c6 | Item 8; separate approval | |
| 10 | Phases 7 to 14: review queue and workflow first (a HOLD needs a person), then the rest | Item 9 | |

## 14. Corrections made while preparing this report

- The step 7 and step 8 reports said detection used no identifiers; the fast path does (corrected in step 9).
- Two documents placed the late-data runner in stage 6C-8; the roadmap puts it in 6C-5. Corrected.
- The detection record said nine patterns had precision of 0.2 or less; two are higher (0.31 and 0.22). Corrected.
- The stage 6B report describes a block on a confirmed name; version D5 removed it. A note now says so.

## 15. What this report did not check

It repeats recorded measurements; except for Ruff, the original-data fingerprints, the writer and reviewer folders and the
restriction test, nothing was re-run for it. Not looked at: the current state of Databricks and of the older app's jobs, sealed
data and seeds, a legal or regulatory review, a security review of the whole system, and any real-world data.
