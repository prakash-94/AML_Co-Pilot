# Phase 6 plan: the AML detection engine

**Status: the owner answered four questions on 2026-12-05 and then added a requirement: stop suspected laundering within milliseconds, designed to work with real data. The section "Real-time requirement" below revises the plan. **Approved 2026-12-06** ("Approve the Phase 6 plan with both recommendations, start 6A"): block only what a written rule makes certain, hold high risk for a person, and build the fast path in 6A. Stage 6A is built and was run on this computer; see "Stage 6A: what was built and measured" at the end.**

The owner approved starting Phase 6 with the "PHASE 6 – AML DETECTION ENGINE" instructions. This plan comes first, as the project rules ask.

## What it is, in one paragraph
Fixed program code that reads Gold for **every** customer and records **findings**: "this looks like this pattern, because of these facts, in these payments". It gives explainable risk scores. It uses **no AI language model**. That is the difference from the investigation agents, which take **one** account that is already flagged, gather evidence and draft text for a person.

## The parts, kept separate
| Part (folder in `aml_platform/detection/`) | What it does |
|---|---|
| `rules/` | One small module for each pattern in the owner's list (real estate and luxury goods are two patterns sharing a module) |
| `anomaly/` | "Unusual for itself or for its kind", with plain statistics |
| `graph/` | Looks at links: circles of money, groups on shared devices, many-to-one collectors |
| `ml/` | A model trained on past investigation results |
| `screening/` | Compares names with the made-up watch list; the only part that reads names |
| `scoring/` | Turns findings into scores for payments, accounts and customers, with the reason and points for each |
| `record/` | Saves findings and their evidence |
| `evaluation/` (separate program) | The only code that reads the answer key, and only after findings are saved |

## What every finding records
Customer, account, payments, rule or model and its version, pattern, score, supporting values, time of detection, and links to the evidence records. It uses the designed tables `typology_result` and `typology_evidence`, with extra columns defined in code (as in Gold). A search that was cut off or lacks data is marked **incomplete**, never "clear".

## Honest scoring
- Rules and limits are written from the pattern documents and Gold's definitions, then **saved to GitHub before the first scoring**, so history shows they were not tuned to the answers.
- The same author (me) wrote the made-up data's patterns. Results will therefore look better than they should. I will not read the generator's pattern code while writing detectors.
- The data holds, for each pattern, **3 laundering stories and 15 innocent look-alikes** (36 and 180 in all; from the data checker's report). One missed story moves a pattern's recall by a third, so counts are reported with every percentage.
- Reported: precision, recall, F1, false-positive rate and the confusion matrix, for customers (main), stories and payments, per pattern, with the development and held-back halves apart.
- None of this describes how a real bank would do.

## Proving it works
A made-up practice world with planted cases and look-alikes with hand-worked findings; a rebuild-without-the-future check on findings; a second calculator for the rules; deliberately broken code to see the checks fail; and a rehearsal on the state earlier Databricks runs left.

## Order and stops
| Stage | Content | Ends with |
|---|---|---|
| 6A | The frame, rules for structuring, layering and money mules, scores, scoring program, on this computer | stop, your review |
| 6B | Rules for the other patterns, including the sanctions check | stop |
| 6C | Anomaly, graph and trained model; combined scores; final scoring | stop |
| 6D | Databricks (each run approved by you), the explanation document, review | wait for Phase 7 approval |

**Not in this phase:** alerts, work queues and priorities (Phase 7); any language model; any change to the old app.

## Risks
Databricks free daily quota; a locked launcher after failed runs; whether the model libraries exist on Databricks (not verified; if missing, that part is rehearsed here only and said so); long test runs.

## Real-time requirement (added by the owner, 2026-12-05)
**No detection algorithm exists or runs today.** Gold only calculates facts with fixed time-window sums. Everything below is proposed.

### What is and is not possible
- A payment can be **decided in milliseconds** (allow, hold, block) from facts kept up to date for each account.
- Most laundering patterns appear across days. One payment seldom shows them, so the first payments of a new pattern will usually pass.
- Blocking on suspicion alone harms innocent customers. Proposed: **block** only what a written rule makes certain (a confirmed watch-list hit); **hold for a person** on high risk; **allow and keep watching** otherwise. Nothing is filed and no account is closed by the machine (D-002).

### Research summary (secondary sources unless marked; legal points need a lawyer)
| Finding | Source |
|---|---|
| Sanctions screening stops prohibited payments before they leave; transaction monitoring is mostly after the event; a mix is usual | [Unit21](https://www.unit21.ai/blog/the-complete-guide-to-transaction-monitoring), [Feedzai](https://www.feedzai.com/blog/transaction-screening/) (vendors) |
| For EU instant payments, customers are checked against EU lists at least daily rather than each payment | [Bird & Bird](https://cm.twobirds.com/en/insights/2024/global/instant-payments-regulation) |
| US sanctions authority asks for a risk-based approach to instant payments | [OFAC guidance](https://ofac.treasury.gov/media/928316/download) (official) |
| A US bank may not reveal that a suspicious activity report exists | [FinCEN](https://www.fincen.gov/resources/sar/sar-confidentiality/) (official) |
| In the UK, a firm asking consent must not process the payment for 7 working days | [practitioner article](https://www.fdcapital.co.uk/daml-requests-in-practice-how-the-consent-regime-works/) |
| Payment fraud decisions are cited as fitting about 100 ms | [Redis](https://redis.io/en/blog/real-time-fraud-detection), [Databricks](https://databricks.com/blog/how-build-real-time-fraud-detection-using-spark-real-time-mode-and-lakebase) (vendors) |
| Graph pattern features computed as payments arrive, with boosted trees, beat graph neural networks on synthetic data (authors' report) | [Graph Feature Preprocessor](https://arxiv.org/html/2402.08593v2) |
| A public synthetic AML benchmark made by others exists | [IBM AMLworld](https://arxiv.org/pdf/2306.16424) |
| Databricks serverless jobs support no continuous or processing-time stream triggers, and not direct real-time mode; the Free Edition has no online tables and shuts compute for the day over quota | [serverless limits](https://docs.databricks.com/aws/en/compute/serverless/limitations), [Free Edition limits](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations), [real-time reference](https://docs.databricks.com/aws/en/structured-streaming/real-time/reference) (official) |
| US model risk guidance was revised in 2026 | [FDIC](https://www.fdic.gov/model-risk-management-revised-guidance.pdf) (official; applicability to a given bank not checked) |

### Two speeds, one set of definitions
| Path | When | What runs | Where in this project |
|---|---|---|---|
| Fast | each payment, before it goes | account facts held in memory and updated per payment; screening result lookup; threshold rules; short link checks; a small model; decision with reasons | plain Python on this computer, replaying payments; time measured, not assumed |
| Slow | daily or monthly | long patterns, wider graph work, model training, name screening of all parties; hands watch and risk lists to the fast path | Databricks, on Gold |

A replay test must show that the fast path's facts equal Gold's for the same moment. Missing data or a failed engine never counts as clear (D-006).

### Algorithms proposed
| Job | Algorithm | In plain words | Path |
|---|---|---|---|
| Known patterns | threshold rules over 1, 7, 30 and 90 day windows | "four cash deposits just under the limit in 21 days" | both |
| Unusual for itself or its kind | robust z-score (median and median absolute deviation) | how far from normal, not fooled by one huge value | both |
| Unusual combinations | Isolation Forest | odd records are quick to separate from the rest | both (trained slow, applied fast) |
| Learned from past cases (D-121) | logistic regression as the baseline; gradient-boosted trees | weighted evidence; many small decision trees | both; weak expected (38 positive cases) |
| Money moving between parties | fan-in and fan-out counts; time-ordered cycle search up to 4 steps with a work limit | many-to-one, one-to-many, money coming back | fast: short; slow: full |
| Groups | connected groups by shared device or address | who is tied together | slow |
| Watch-list names (D-122) | name clean-up, Jaro-Winkler similarity, word reordering | spelling and order differences | slow, plus lookup in fast |
| Scoring | points for each reason, 0 to 100 | every score can be explained | both |
| Not proposed now | graph neural networks | need many labelled cases, and are harder to explain | - |

### What "works with real data" needs, and what cannot be shown here
Built in: a written input format a bank maps its feeds to; quality checks and quarantine; late, repeated and out-of-order payments; every decision logged with its reasons and versions; watching for changing data; limits adjusted from the bank's own investigator results; a **shadow period** (decide but do not act, and compare) before any hold is real. **Cannot be shown:** that it catches real laundering. That needs a bank's real data and its investigators' results. Millisecond operation in production also needs paid streaming infrastructure; the Free Edition cannot provide it.

### Effect on the stages
Near-real-time work was planned for Phase 8; the owner's requirement brings its core into Phase 6. Proposed: 6A adds the fast path for the first three patterns, the replay test and measured decision times; 6B and 6C extend both paths; 6D is unchanged. Connecting a real payment system is not included.

## The owner's answers
| Question | Answer | What it means |
|---|---|---|
| What may the trained model learn from? | **Past case results** | 300 past investigations, 38 of them sent higher or reported (counted in the input files). A case teaches the model only from the day it closed, and the model is judged on later months. The answer key is never used to train. Expect weak results: past history barely relates to the planted patterns in this data (the data checker's ranking score for past case counts was 0.53, where 0.5 is chance) |
| May a sanctions check read names? | **Yes, one step** | A separate `screening` step reads customer, company, outside-party and watch-list names, and saves only record ids, a match score and the kind of match. No name is saved. Gold's own build still never reads names. A test enforces both |
| Who runs the scoring that reads the answer key? | **A separate program that Claude runs** | Only after findings are saved; it prints totals only; nobody browses the answer key. The permission check may ask the owner to allow it |
| Which data is scored? | **The existing data** | 36 laundering and 180 look-alike stories; results are stated as counts, with their uncertainty |

## Stage 6A: what was built and measured (before any scoring)
Everything here ran on the owner's computer in the stand-in database (SQLite), not in Databricks and not on real Spark. Data: the made-up set of 6,000 customers and 120,000 payments.

**Built:** four rules (structuring for an account and for a customer, layering, money mules); findings with their payments; scores for customers, accounts and payments with the reasons and points; records in `gold.typology_result`, `typology_evidence` and `risk_score`; the fast path; the replay comparison with Gold; the separate scoring program.

**Slow path** (detector version `D1-81a2360f6b87`):
| Measure | Result |
|---|---|
| Findings | 1,504: money mule 1,061; layering 399; structuring 29 (account) and 15 (customer) |
| Customers with at least one finding | 957 of 6,000 |
| High score (70 or more) | 285 customers, 285 accounts, 3,172 payments |
| Rows of evidence; scores | 12,484; 12,635 |
| Account or customer days that could not be judged | 0 |
| Time, after Gold exists | 15.5 s |

957 flagged customers is far more than the data holds laundering stories (3 per pattern), so many false alarms are expected, above all from the money mule rule. No limit was changed after seeing these counts.

**Fast path** (replay of the recorded payments, each timed):
| Measure | Result |
|---|---|
| Decisions | 119,383: 118,368 allow, 1,015 hold, 0 block (no watch list yet) |
| Not fully judged | 0 |
| Time for a decision | middle 0.31 ms; 95 in 100 within 0.87 ms; 99 in 100 within 1.39 ms; 999 in 1,000 within 2.76 ms |
| Slowest | 412 ms |
| Facts compared with Gold at the end of each day | 2,007,688, 0 different |

These times are for one computer, facts held in memory, no network, no saving to disk. A real system adds all of that.

**Why the slowest took so long (measured in a second replay):** the 5 decisions over 20 ms each contained a full memory clean-up by Python (its "garbage collection", a pause to free unused memory). With the clean-up switched off during a replay, the slowest decision was 6.6 ms and none was over 20 ms. Switching it off in a long-running service has its own risks and is not built.

**A very busy account is slower** (D-129): on a made-up account, 1,000 payments in 30 days take 7 ms, 10,000 take 99 ms.

**What was checked:** hand-worked scores for one planted case of each pattern; the replay comparison; code broken on purpose in 19 ways, after which 18 are caught by a test and 1 cannot change any result (a condition that is always true).

**Faults found and fixed before scoring:** C-065, C-066, C-067.

**Known limits:** the same author made the data and the rules (D-126); the data still holds clues named in Phase 2 (customers in planted stories, laundering or innocent look-alike, have more payments on average, 16.5 against 9.1; companies are over-represented; nothing is planted in the first 90 days; docs/platform/PHASE2_VALIDATION_REPORT.md; the question of reducing them, DECISION_LOG P2-B, is still open); old findings do not fade from a score; running totals, a memory bound and a bound on the device search are needed before real use.

**Scores against the answer key** (first valid scoring, 2026-12-06, on the saved code `530aec8`; the first attempt was invalid, C-068). The data holds 3 laundering stories for each of the three patterns, so each pattern's recall rests on 3 stories. Customers: right / false alarms / missed.
| Pattern | Stories found | Customers | Precision | Recall | F1 | False-positive rate | Innocent look-alikes flagged |
|---|---|---|---|---|---|---|---|
| Structuring | 3 of 3 | 3 / 28 / 0 | 0.097 | 1.000 | 0.176 | 0.005 | 9 of 15 |
| Layering | 3 of 3 | 9 / 334 / 0 | 0.026 | 1.000 | 0.051 | 0.056 | 5 of 39 |
| Money mule | 3 of 3 | 7 / 910 / 2 | 0.008 | 0.778 | 0.015 | 0.152 | 9 of 47 |
| All three together | 9 of 9 | 19 / 989 / 2 | 0.019 | 0.905 | 0.037 | 0.165 | 29 of 101 |

The development half (6 stories) and the held-back half (3 stories) are in `evaluation.json` of the run folder; they differ by at most one story and say nothing reliable on their own.

Fast path, payments stopped before going: **25 of 72** payments of laundering stories (35%); **990 of 118,387** other payments (0.8%).

**What this means, plainly:** every planted story was seen, but the rules also flag about 1 in 6 customers (989 false alarms against 21 laundering customers), mostly by the money mule rule (910). A bank could not work that many. Structuring and layering also flag many of the innocent look-alikes, which are built to look like the pattern. These scores are on made-up data written by the same author as the rules, with the clues named under "Known limits", so they say nothing about a real bank. No limit was changed after the scores were seen.

## Refinement round after the first scoring (detector D2, started 2026-12-06)
The owner asked to cut the false alarms, score the rules better, and check on new data before 6B (D-130, D-131). Two answers were chosen: three new made-up datasets of 6,000 customers each (different seeds; one to iterate on, two sealed), and the three patterns first, all 12 after 6B.

| Point asked | What was done |
|---|---|
| 1. Fewer false alarms | Money mule: a person's account only, share measured on the money in, payees counted, a young, woken or device-sharing account needed. Layering: material sum 10,000 for a person and 100,000 for a business, share measured on the money in, a loop or another country needed. Structuring: share on the money in |
| 2. Better scoring | Every condition names its kind of evidence; corroboration from another kind is needed (D-131). Reports now include findings at HIGH only and the customers whose combined risk score is HIGH. Relations between flagged accounts need stage 6C |
| 3. Unseen data | Datasets B, C, D (seeds 31000001, 32000001, 33000001). C and D stay sealed until the rules are frozen and pushed. All 12 patterns: after 6B |

**Label-free result on the first dataset** (no answer key used): customers with any finding 957 (16.0%) to 139 (2.3%); at HIGH 219 (3.6%) to 65 (1.1%); payments held by the fast path 1,015 to 232; the fast path still equals Gold on 2,243,126 compared facts.

**Scores of D2 against the answer key** (saved code `99aa5e9`, detector `D2-e1c0b818760a`; each dataset scored once; 3 laundering stories per pattern, 9 in all; customers right / false alarms / missed):
| Run | Stories found | Customers | Precision | Recall | F1 | False-positive rate |
|---|---|---|---|---|---|---|
| First dataset, D1 (before), any finding | 9 of 9 | 19 / 989 / 2 | 0.019 | 0.905 | 0.037 | 0.165 |
| First dataset, D2, any finding | 7 of 9 | 8 / 141 / 13 | 0.054 | 0.381 | 0.094 | 0.024 |
| First dataset, D2, findings at HIGH | 7 of 9 | 8 / 61 / 13 | 0.116 | 0.381 | 0.178 | 0.010 |
| First dataset, D2, combined customer score HIGH | 7 of 9 | 8 / 57 / 13 | 0.123 | 0.381 | 0.186 | 0.009 |
| New dataset B, D2, any finding | 8 of 9 | 9 / 144 / 12 | 0.059 | 0.429 | 0.103 | 0.024 |
| New dataset B, D2, findings at HIGH | 5 of 9 | 6 / 73 / 15 | 0.076 | 0.286 | 0.120 | 0.012 |
| New dataset B, D2, combined customer score HIGH | 5 of 9 | 6 / 69 / 15 | 0.080 | 0.286 | 0.125 | 0.011 |

Fast path, laundering payments held before they went / other payments held: first dataset 8 of 72 (11%) and 224 of 118,387 (0.19%), before 25 of 72 and 990; dataset B 6 of 67 (9%) and 182 of 118,315 (0.15%). On both, the fast path equals Gold on every compared fact (2,243,126 and 2,221,691).

**What this shows, plainly:**
- False alarms fell by about 85% to 94% (989 to 141 or fewer on the first dataset) and precision rose 3 to 6 times (0.019 to 0.054 for any finding, 0.116 for HIGH). It is still low: about 1 in 9 to 1 in 12 customers in the HIGH queue is a planted laundering customer.
- Recall fell by more than half (0.905 to 0.381): the money mule rule now finds 1 of 3 planted stories on the first dataset and 3 of 3 on dataset B, and layering finds all 3 on the first dataset but only 3 customers of 9. With 3 stories per pattern one story moves a pattern by a third, so single numbers are noisy.
- Dataset B, which was not used to choose the changes, behaves like the first dataset (precision 0.059 against 0.054, recall 0.429 against 0.381). That is some evidence that the changes were not fitted to the first dataset. It is not proof.
- No change was made after seeing these numbers. Datasets C and D are still sealed.
- Not measured yet: the 9 other patterns (6B).

**Sealed datasets C and D, scored once each (2026-12-06, owner: "Score C and D once now, then start 6B")**, saved code `b834063` (rules unchanged since `99aa5e9`), detector `D2-e1c0b818760a`. Nothing was changed before or after seeing these numbers. Customers right / false alarms / missed:
| Run | Stories found | Customers | Precision | Recall | F1 | False-positive rate |
|---|---|---|---|---|---|---|
| Dataset C, any finding | 8 of 9 | 11 / 118 / 11 | 0.085 | 0.500 | 0.146 | 0.020 |
| Dataset C, findings at HIGH | 7 of 9 | 10 / 50 / 12 | 0.167 | 0.455 | 0.244 | 0.008 |
| Dataset C, combined customer score HIGH | - | 9 / 49 / 13 | 0.155 | 0.409 | 0.225 | 0.008 |
| Dataset D, any finding | 9 of 9 | 15 / 139 / 9 | 0.097 | 0.625 | 0.169 | 0.023 |
| Dataset D, findings at HIGH | 8 of 9 | 14 / 68 / 10 | 0.171 | 0.583 | 0.264 | 0.011 |
| Dataset D, combined customer score HIGH | - | 13 / 65 / 11 | 0.167 | 0.542 | 0.255 | 0.011 |

Fast path, laundering payments held before they went / other payments held: dataset C 7 of 73 (9.6%) and 146 of 118,358 (0.12%); dataset D 10 of 81 (12.3%) and 219 of 118,369 (0.18%). The fast path equals Gold on every compared fact (2,220,208 and 2,229,592).

**What the sealed scores show, plainly:**
- On data the rules never saw, the results are in the same range as on the first dataset and B, a little better (precision for any finding 0.085 and 0.097 against 0.054 and 0.059; recall 0.50 and 0.63 against 0.38 and 0.43). With 9 stories and 22 to 24 laundering customers per dataset, differences this small are within noise. There is no sign that the rules were fitted to the first dataset or to B.
- Precision is still low: in the HIGH queue about 1 customer in 6 is a planted laundering customer (0.155 to 0.171), against 1 in 53 before D2. A bank could not rely on this alone; the relations between flagged accounts (stage 6C) and the other nine patterns (6B) are the main things still missing.
- Layering is the weakest pattern: 2 of 3 stories on C, and 3 of 9 laundering customers on D. Structuring finds its stories but with many false alarms among the look-alikes.
- C and D are now used up for D2: scoring them again after a change would not be an unseen test. New sealed datasets are needed for the next rule version.

## Stage 6B (2026-12-06): the other nine patterns, name screening and a Gold enhancement
The owner approved D3 as the baseline (frozen; E and F kept as sealed benchmarks) and approved stage 6B and a Gold enhancement (ten points, DECISION_LOG P6-G). No Databricks run; nothing deployed; `main` untouched.

| Part | What was built | Where |
|---|---|---|
| Gold enhancement (D-135) | Near-limit cash count over 30 and 7 days (account and customer windows, pattern values); an additive column migration for tables made earlier; a described step `gold3`, not run | `gold/windows.py`, `gold/indicators.py`, `gold/tables.py` |
| Nine patterns (D-136) | Funnel, shell company, trade-based, cash-intensive, crypto, real estate, luxury, hawala, sanctions (four rules); judged from each customer's pattern values at every month end; slow path | `detection/rules/*.py` |
| Name screening (D-122) | The only step that reads names; saves ids, scores and kinds; a name close to a listed one reaches a customer by their own name, an owner, or a company they deal with | `detection/screening.py` |
| Fast path | Unchanged for the three old patterns; a customer whose own name is confirmed as a listed one is blocked; nothing else is blocked | `detection/stream/` |
| Honest scoring | Rules written first (commit `eeef7b6`), refined on the development datasets A and B only (D-137), frozen and pushed, then scored once on C and D, which were never examined for these patterns | `detection/evaluation/` |


**Scores of stage 6B (detector D4, rules frozen and pushed as `912443f` after 1,631 tests passed; sealed datasets C and D scored once each, 2026-12-06).** C and D had been scored for the three old patterns under D2, but never examined for the nine new ones. D3's rules are unchanged (fingerprint test). Customers right / false alarms / missed; precision; recall; each pattern judged on its own, 3 laundering stories per dataset. Pooled over C and D (6 stories per pattern; 36 laundering customers of the nine patterns in all). **These are measurements on 6 stories each, not validations: no pattern is shown to work.**
| Pattern | Any finding C | Any finding D | Pooled: precision, recall | Findings at HIGH, pooled | Pooled at HIGH: precision, recall |
|---|---|---|---|---|---|
| Funnel accounts | 1 / 9 / 3 | 1 / 5 / 2 | 0.125, 0.286 | 2 / 14 / 5 | 0.125, 0.286 |
| Shell companies | 3 / 49 / 1 | 4 / 50 / 0 | 0.066, 0.875 | 0 / 22 / 8 | 0.000, 0.000 |
| Trade-based | 2 / 4 / 1 | 2 / 5 / 1 | 0.308, 0.667 | 0 / 1 / 6 | 0.000, 0.000 |
| Cash-intensive | 3 / 21 / 1 | 1 / 36 / 2 | 0.066, 0.571 | 3 / 46 / 4 | 0.061, 0.429 |
| Crypto cycling | 1 / 19 / 3 | 3 / 19 / 1 | 0.095, 0.500 | 0 / 14 / 8 | 0.000, 0.000 |
| Real estate | 3 / 45 / 0 | 1 / 48 / 2 | 0.041, 0.667 | 0 / 15 / 6 | 0.000, 0.000 |
| Luxury assets | 2 / 51 / 2 | 3 / 69 / 0 | 0.040, 0.714 | 1 / 7 / 6 | 0.125, 0.143 |
| Hawala | 2 / 9 / 1 | 3 / 9 / 0 | 0.217, 0.833 | 4 / 8 / 2 | 0.333, 0.667 |
| Sanctions evasion | 3 / 132 / 0 | 3 / 153 / 0 | 0.021, 1.000 | 5 / 186 / 1 | 0.026, 0.833 |

False-positive rate (any finding), C and D: funnel 0.002 and 0.001; shell 0.008 and 0.008; trade 0.001 and 0.001; cash-intensive 0.004 and 0.006; crypto 0.003 and 0.003; real estate 0.007 and 0.008; luxury 0.009 and 0.011; hawala 0.002 and 0.002; sanctions 0.022 and 0.025. Stories found (all twelve patterns together): any finding 30 and 34 of 36; at HIGH 17 and 18 of 36.

All twelve patterns together, customers whose combined risk score is HIGH: C 25 / 138 / 29 (precision 0.153, recall 0.463, false-positive rate 0.023); D 23 / 160 / 30 (0.126, 0.434, 0.027). Fast path, laundering payments held before they went / other payments held: C 15 of 279 and 455 of 118,152; D 12 of 290 and 113 of 118,160. The fast path equals Gold on every compared fact (A 2,243,126; B 2,221,691; C 2,220,208; D 2,229,592).

The development datasets (refined on; not tests): A combined HIGH 28 / 147 / 22 (0.160, 0.560); B 20 / 156 / 32 (0.114, 0.385). The per-pattern tables for A and B are in `evaluation.json` of their run folders.

**What this shows, plainly:**
- Hawala is the best: pooled at HIGH 4 right, 8 false alarms; trade-based finds 4 of 6 stories with 9 false alarms but none reaches HIGH (a price far out of line is a finding on its own); cash-intensive reaches HIGH for 3 of 7 customers.
- Shell companies, real estate and luxury assets find most laundering customers but flag 45 to 69 ordinary customers per dataset, and at HIGH find none or one: their innocent look-alikes (start-ups, ordinary home buyers, wealthy buyers) look the same in these facts.
- Sanctions finds every laundering customer but flags 132 to 153 others per dataset: a company a customer deals with is often close in name to a listed one. It is a screening step to be tightened with more data (dates of birth, countries), not a detector to rely on.
- Funnel accounts and crypto cycling miss most stories; a funnel that collects in one month and sends in the next is not visible at one month end.
- With the nine patterns added, the HIGH queue holds 138 and 160 false alarms on C and D (D2 on the same two datasets: 49 and 65; D3 was not scored on them): the precision of the whole queue is 0.13 to 0.15, with recall 0.43 to 0.46.
- Not claimed: that all twelve patterns are validated. Each was measured on its own; the nine have a precision of 0.31 or less (corrected 2026-12-08; this said 0.2); the three old ones are as in D-134.
- No rule was changed after any sealed score.

## Root-cause analysis and detector D3 (2026-12-06, development data only)
The owner asked for a detailed analysis of the false alarms, rule changes made on the development data only, a freeze, and one check on sealed data; and not to start the next stage. C and D could not serve any more (they were scored once with D2), so two new sealed datasets, E (seed 34000001) and F (seed 35000001), were made and are not opened until the rules are frozen, committed and pushed. The decision and all variants tried are in D-133.

| Rule | What the analysis found (datasets A and B) | Change (D3) | Effect on A and B (ordinary customers flagged; laundering customers flagged) |
|---|---|---|---|
| Money mule | 73 of the flagged customers were in no story; they paid many different payees (middle 7), the laundering mules paid at most 2 | Payees at most 2 is required; "most" is more than half (0.5, was 0.7) | 73 to 13; 4 to 6 |
| Layering | The flagged ordinary accounts sent out several times what they received (spending from savings, not passing money through) | Money out at most 1.5 times money in is required | At HIGH: 18 to 3; laundering unchanged |
| Structuring | 14 of 15 ordinary accounts flagged at HIGH were businesses with routine cash deposits | Persons only (businesses: cash-intensive rule of 6B, not built) | At HIGH: 15 to 1; laundering unchanged |

Label-free: findings on A 164 to 76, at HIGH 74 to 23; payments held by the fast path 232 to 36 (B: 188 to 37). Fast path and Gold still agree on every compared fact. Not changed: structuring look-alikes cannot be told apart with the facts Gold holds (Gold has no near-limit count for a shorter window than 90 days; adding it needs approval). Only the three patterns have a detector, so results can be given for three typologies; the other nine are Not measured yet.

**Scores of D3 (saved and pushed code `3e00c5b`, detector `D3-efe5fac6d15a`; each sealed dataset scored once, 2026-12-06).** Customers right / false alarms / missed; fast path equals Gold on every compared fact (A 2,243,126; B 2,221,691; E 2,231,508; F 2,228,154).
| Dataset | View | Stories found | Customers | Precision | Recall | F1 | False-positive rate |
|---|---|---|---|---|---|---|---|
| A (development), D2 before | combined score HIGH | - | 8 / 57 / 13 | 0.123 | 0.381 | 0.186 | 0.009 |
| A (development) | any finding | 8 of 9 | 10 / 60 / 11 | 0.143 | 0.476 | 0.220 | 0.010 |
| A (development) | combined score HIGH | - | 10 / 12 / 11 | 0.455 | 0.476 | 0.465 | 0.002 |
| B (development), D2 before | combined score HIGH | - | 6 / 69 / 15 | 0.080 | 0.286 | 0.125 | 0.011 |
| B (development) | any finding | 7 of 9 | 7 / 67 / 14 | 0.095 | 0.333 | 0.147 | 0.011 |
| B (development) | combined score HIGH | - | 4 / 20 / 17 | 0.167 | 0.191 | 0.178 | 0.003 |
| **E (sealed)** | any finding | 9 of 9 | 15 / 56 / 7 | 0.211 | 0.682 | 0.323 | 0.009 |
| **E (sealed)** | findings at HIGH | 7 of 9 | 13 / 11 / 9 | 0.542 | 0.591 | 0.565 | 0.002 |
| **E (sealed)** | combined score HIGH | - | 12 / 11 / 10 | 0.522 | 0.545 | 0.533 | 0.002 |
| **F (sealed)** | any finding | 6 of 9 | 6 / 61 / 16 | 0.090 | 0.273 | 0.135 | 0.010 |
| **F (sealed)** | findings at HIGH | 4 of 9 | 4 / 15 / 18 | 0.210 | 0.182 | 0.195 | 0.003 |
| **F (sealed)** | combined score HIGH | - | 4 / 15 / 18 | 0.210 | 0.182 | 0.195 | 0.003 |
| E and F together, combined score HIGH | | | 16 / 26 / 28 | 0.381 | 0.364 | 0.373 | 0.002 |
| C and D together under D2, combined score HIGH (before) | | | 22 / 114 / 24 | 0.162 | 0.478 | 0.242 | 0.010 |

**Each pattern, on the sealed datasets** (customers right / false alarms / missed; precision; recall; false-positive rate). Only three of the 12 typologies have a detector; the other nine are Not measured yet (stage 6B).
| Pattern | Dataset | Any finding | Findings at HIGH |
|---|---|---|---|
| Structuring | E | 3 / 15 / 0; 0.167; 1.000; 0.003 | 1 / 4 / 2; 0.200; 0.333; 0.001 |
| Structuring | F | 2 / 15 / 1; 0.118; 0.667; 0.003 | 0 / 2 / 3; 0.000; 0.000; 0.000 |
| Layering | E | 4 / 38 / 6; 0.095; 0.400; 0.006 | 4 / 3 / 6; 0.571; 0.400; 0.001 |
| Layering | F | 3 / 42 / 6; 0.067; 0.333; 0.007 | 3 / 8 / 6; 0.273; 0.333; 0.001 |
| Money mule | E | 7 / 5 / 2; 0.583; 0.778; 0.001 | 7 / 5 / 2; 0.583; 0.778; 0.001 |
| Money mule | F | 1 / 6 / 9; 0.143; 0.100; 0.001 | 1 / 6 / 9; 0.143; 0.100; 0.001 |

Fast path, laundering payments held before they went / other payments held: A 10 of 72 and 26 of 118,387; B 6 of 67 and 31 of 118,315; E 13 of 79 and 10 of 118,367; F 5 of 75 and 46 of 118,331.

**What this shows, plainly:**
- On the two sealed datasets together, the HIGH queue is right for 0.381 of its customers (D2 on the earlier sealed pair: 0.162): false alarms fell from 114 to 26 customers of about 12,000. Recall fell from 0.478 to 0.364. The two pairs are different datasets, so this is a comparison of two measurements, not a controlled one.
- The two sealed datasets disagree widely: E 0.522 precision and 0.545 recall, F 0.210 and 0.182. With 9 stories and about 22 laundering customers per dataset, one story moves a result by a third. Treat the result as "somewhere between F and E".
- Development data A improved the most (0.123 to 0.455), then B (0.080 to 0.167), then the sealed ones (0.38 together). The size of that order is some sign of fitting to A and B, which the rules were refined on, as expected.
- False negatives: 28 of 44 laundering customers are missed in the HIGH queue on E and F together. The money mule rule is the unstable one: all 3 stories on E and 1 of 3 on F (it needs 2 or fewer payees, and a mule that pays 3 is missed). Structuring at HIGH missed 2 of 3 and 3 of 3 stories; its look-alikes are still not separable with the facts Gold holds.
- The cost named in D-133 is real and not measured separately: a business that structures cash is no longer caught until stage 6B.
- No rule was changed after seeing any sealed score. E and F are now used up for D3.

