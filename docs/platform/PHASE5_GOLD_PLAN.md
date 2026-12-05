# Phase 5 plan: the Gold layer, with alternatives checked and security

**Status: approved by the owner on 2026-12-03, after two rounds of asking for a better plan. Stage 5A is built, and ran in Databricks on 2026-12-04 (results below); **the owner accepted it the same day** and asked to start 5B. **Stage 5B ran in Databricks and passed on 2026-12-05, on the third run (results below); the owner accepted it the same day.** The explanation and the end-of-phase review are written (2026-12-05); **the owner accepted Phase 5 as complete on 2026-12-05.** Phase 6 is not authorized.**

## Context
You approved Phase 5: business-ready Gold data for AML analysis, no future leakage, answer key isolated, aggregations validated, documented, then wait for Phase 6. You asked me to double-check against alternatives and include security.
**Gold** = facts calculated from Silver. A **feature** = one such fact. **Leakage** = a fact for a date that secretly uses information from after it.

## Alternatives I compared
| Question | Options | Choice and why |
|---|---|---|
| What builds Gold | our own jobs running database commands (SQL); Databricks pipelines; Databricks Feature Engineering; extra tools such as dbt | **Our own SQL jobs.** Same pattern as Bronze and Silver, testable on your computer, no new service. The others add services I have not tested on Free Edition |
| Time rule | by the day it happened; by the day the bank **recorded** it | **Recorded day.** The first rule leaks: 5,902 completed payments (4.9%) were recorded a day later |
| How to compute time windows | join every payment; pre-total per day; pre-total per account, happened-day **and** recorded-day | **The third.** Measured: plain daily totals gave 188.5 million where the correct answer was 196.3 million on a test slice, because they lose late records |
| Typology indicators | one row per value (about a million rows, my estimate); one row per customer per month end with a column per indicator | **Wide table**, much smaller; a catalog says which column serves which typology |
| Rebuilding | fill empty tables once; every build adds a new numbered version | **Numbered builds.** Nothing is ever overwritten, and late data can be rebuilt. Costs storage |
| Test engine | SQLite imitation; DuckDB; real Spark on your computer | **SQLite plus real Spark** (you approved the download). Spark catches Databricks-style errors first |
| Delivery | all at once; two stages | **Two stages, 5A then 5B.** Two failed Databricks runs lock the launcher |
| Proof | more SQL; test tools; a second calculator in plain Python | **Second calculator** plus the cut-off proof. Independent of the SQL |

Sizes estimated when planning: 185,117 account rows, 150,465 customer rows, from 128,609 payment sides. These left out rejected payments and reversal rows; the built sizes are in "Results on this computer" below.

## Your earlier choices (unchanged)
Facts and flags, no 0 to 100 score. Extra tables defined in Gold code; design file untouched. Rows for active days plus month ends.

## Step 0: real Spark trial (time-boxed)
Install `pyspark` from pypi.org into a **separate** test environment (about 450 MB; the project's own environment stays as it is). Try a few Gold-style commands. If it will not run properly on Windows (unknown), I stop, say so, and continue with SQLite only.

## Stage 5A: base and behaviour features
- Designed tables: `account_activity`, `network_edge_daily`, `account_features_daily`, `customer_features_daily`.
- New: `account_behaviour_daily`, `customer_behaviour_daily` (1, 7, 30, 90 days: counts, sums, velocity, amount deviation from own past and from **peers** of the same customer type on the same dates, cash, rapid movement and dwell time, money-in to money-out ratio, many-to-one and one-to-many, new and concentrated counterparties, dormant return, shared devices, geography, circles) and `feature_catalog` (meaning, window, sources, time rule, sensitivity, typologies, written from the code).
- Order inside 5A: features for structuring, layering and money mules first.

## Stage 5B: profiles, indicators, analytics
`transaction_indicator`; `customer_profile`, `account_profile`, `counterparty_profile`, `business_profile` (month ends); `typology_indicator` (12 typologies, values only, no verdict); `alert_analytics`, `investigation_analytics` (900 past alerts, 300 past cases; an outcome counts only from its closing date).
Not built (Phase 6): scores, findings, alerts.

## Proof the numbers are right and honest
1. Hand-calculated practice cases (`gold_test`) with traps: late record, later reversal, later KYC change. Exact match or the real build does not start.
2. Second calculator in plain Python: every feature, for sampled accounts and customers, on all their dates.
3. Cut-off proof: delete everything after date D, rebuild, rows for D identical.
4. Reconciliation both ways: activity equals Silver payment sides; customer totals equal their accounts; core sums recalculated from Silver for all rows in Databricks.
5. Every check is shown to fail on a planted error before I rely on it.
6. Missing or incomplete data is marked, never shown as quiet (D-006). Facts with no history (address, residence, counterparty category, country rating) are labelled so.

## Security
| Risk | Protection (enforced by code and tests) |
|---|---|
| Answer key reaching features | Gold reads only a fixed list of Silver tables; never `eval`, `bronze`, `silver_restricted`; a test inspects every command |
| Personal data copied | A column-by-column allow-list: no names, birth dates, addresses, tokens, company names or free text; an unlisted column fails the build |
| Sensitive customer facts (politically exposed, income, occupation) | Only in a separate `gold_sensitive` area |
| Hostile text changing a command | Commands are built from fixed text only |
| Silent changes | Each build records input versions, row counts and a tamper-evident audit trail |
| Secrets | Gold needs none; secret scan before every push (the repository is public) |

**Stage 5S, access permissions (changes security settings, so separate approval):** read-only look at owners, permissions, service accounts and what automatic table statistics reveal; then a least-privilege proposal with safe views; apply only after your yes, and test that a limited account is really refused. Whether Free Edition can enforce this is **UNKNOWN** ([its limits page](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) lists no account console and does not mention permissions). Your task: check your Databricks token has an expiry date; I never open `.env`.

## My definitions (you can change any)
Near-threshold cash 7,000 to under 10,000 USD (old app, D-003; why 7,000: UNKNOWN). Customer's accounts: PRIMARY or JOINT on D. Dormant return: 60+ quiet days. Rapid movement: out within 48 hours of money in. Circle: back within 30 days in 2 or 3 transfers. Peers: same customer type. Geography: session from another country, payment to a HIGH-risk country, cash at a place unused for 90 days. Never chosen by looking at the answer key.

## Order and stops
1. Whiteboard section 8, `ARCHITECTURE_DIAGRAM.md`, `docs/platform/PHASE5_GOLD_PLAN.md`.
2. Step 0 (Spark trial). 3. 5A on this computer, tests, rehearsal (I keep the Silver result on disk so each try does not start from Bronze), independent review. **Stop:** you decide commit/push and the 5A Databricks run.
4. 5B the same way. **Stop.** 5. 5S read-only look. **Stop** before any change.
6. "How Gold supports AML detection" document. **Wait for Phase 6 approval.**
Reused: `aml_platform/silver` and `bronze` patterns, `quality` `Result`, `cloud/launch.submit_and_judge`. New code in `aml_platform/gold/`. No change to the generator, `model.py` or `model_spec.py`.

## Results on this computer (stage 5A, 2026-12-04; not Databricks)
One Gold step on the 6,000-customer data, from the saved Silver, in the SQLite stand-in: SUCCEEDED.

| What | Result |
|---|---|
| Gold rows | 1,246,520 in 9 tables |
| Rows by table | activity 130,150; links 107,797; account totals, features and behaviour 185,258 each; customer totals, features and behaviour 150,865 each; catalog 204 |
| Counted straight from the input files | payment sides 130,150, account days 185,258, customer days 150,865: equal |
| Blocking checks | 206 run, 0 failed |
| Second calculator | 123,640 rows compared (sample of accounts and customers, and every link), no differences |
| Rebuild without the future | day 2026-05-31, 18,000 rows, no differences |
| Building again | added nothing |
| Silver | unchanged |
| Rows showing rarer facts (account days) | money out soon after money in 41,271; just-under-threshold cash 7,268; high-risk country 12,851; dormant return 5,172; two-step circle 865; three-step circle 12 |

These counts say a fact is present, not that it finds laundering: how well features separate planted cases is **not measured**.

**Real Spark on this computer** (made-up practice world only): the whole job practice passed: every hand-worked value, building again, rebuilding without the future, the checks, the second calculator, and the job's two other questions. It does not show Delta, permissions, speed or cost.

**All project tests:** 1,444 passed on this working copy (20 min 41 s), 100 of them new; `ruff check .` clean.

**Found and fixed before any Databricks run:** C-053 to C-058 in DECISIONS.md, and one definition that differed from this plan (a cash place counts as new when never used or not for over 90 days).

**For the Databricks run:** how long it takes and how much of the daily quota it uses are **not measured**. The run limit is one hour. On this computer some single statements took 30 to 40 seconds on real Spark even with a few rows, because of long chains of views, so a slow run is a real risk.

Things to know when reading the values:
- In the first 30 to 90 days of data, "new" parties and comparisons with the past look larger than they are. `complete_30d`, `complete_90d` and `window_complete` mark those rows.
- A peer average includes the account or customer itself.
- A circle already known stays counted if its return payment is reversed later.
- The second calculator checks a sample and shares the definitions with the SQL.

## Results on this computer (stage 5B, 2026-12-04; not Databricks)
Stage 5B adds nine tables: payment signs (`transaction_indicator`), month-end profiles of accounts, customers, outside parties and businesses, values for the 12 laundering patterns (`typology_indicator`), numbers about past alerts and cases, and the sensitive customer facts in their own area (`gold_sensitive`). One build now fills all 18 Gold tables under a new number (D-107, D-112 to D-115).

One Gold step on the 6,000-customer data, from the saved Silver, in the SQLite stand-in: SUCCEEDED.

| What | Result |
|---|---|
| Gold rows | 1,576,016 in 18 tables |
| Stage 5B rows | payment signs 128,609; account profiles 71,462; customer profiles 35,792; outside parties 18,095; businesses 3,636; pattern values 35,792; alert numbers 48; case numbers 40; sensitive 35,792; catalog now 434 |
| Counted straight from the input files | all nine 5B totals: equal |
| Stage 5A's tables | same row counts as before, and the same counts of rarer facts as the 5A run in Databricks |
| Blocking checks | 404 run, 0 failed |
| Second calculator | 128,772 rows in 16 tables compared, no differences |
| Rebuild without the future | day 2026-05-31, 52,331 rows, no differences |
| Building again | added nothing |
| Silver | unchanged |
| Month-end rows showing rarer pattern values | paid to luxury sellers 1,942; to money service businesses 1,740; to property firms 435; invoices priced above the normal range 88; owners in high-risk countries 42; crypto to a "mixing service" 34; **invoices paid beyond their value: 0** |

The zero: no invoice in this data is paid more than its value (checked in the input files: highest share 100%), so only the made-up practice world exercises that value.

**Real Spark on this computer** (made-up practice world only), 2026-12-04: the whole job practice passed: every hand-worked value, building again, rebuilding without the future (43 rows), the checks and the second calculator. It does not show Delta, permissions, speed or cost. It took about 60 minutes here, while other runs shared the computer; stage 5A's took 15 to 17.

**All project tests:** 1,497 passed on this working copy (45 min 55 s, while other runs shared the computer), 53 of them new (one more test came with the two-hour limit); `ruff check .` clean.

**Risk for a Databricks run:** the run limit was one hour (D-103); **the owner raised it to two hours before the run (D-116)**. Stage 5A's practice took 380 s there. How long 5B takes there is **not measured**; since its practice is several times larger, running out of one hour was a real risk. A change made after this Spark run (tables with no rows for a day are no longer rebuilt) shortens it by an amount not measured.

**Found while building 5B, and fixed:**
- A flaw in 5A: a payment recorded 2 or more days late could reach an earlier day (C-059, D-115). The data that ran in Databricks records at most one day late, so no effect is expected there.
- One 5B value said "unknown" where the truth was zero; the second calculator caught it (C-060).
- The practice database stood still again until 5B's working lists were indexed (C-061).
- Two catalog labels claimed more than we know (proxy flag, overpaid invoices); corrected.

**Limits of 5B:**
- No sign yet from the made-up watch list: matching needs names, which Gold may not read (Phase 6).
- Which accounts belong to a past case, and which payments sit behind a past alert, have no date of their own: they count from the case's opening and the alert's raising.
- Invoices, shipments and crypto movements have no recorded date: they count from their own date. Facts with no history (party category, staff, revenue, wallet owner and category, country ratings) use today's value.
- If an earlier payment is recorded after a later one, the later one keeps its "after a quiet spell" or "new place" mark (D-115).
- The `gold_sensitive` area separates the sensitive facts; who may read it is not yet restricted (stage 5S).
- How well any value separates planted cases: Not measured yet.

## End-of-phase review (2026-12-05)
How Gold supports detection is explained in [PHASE5_HOW_GOLD_SUPPORTS_AML.md](PHASE5_HOW_GOLD_SUPPORTS_AML.md); access is in [PHASE5_ACCESS_REVIEW.md](PHASE5_ACCESS_REVIEW.md). Before Phase 6, the phase was reviewed again with tests that had not been made before. All on this computer, in the SQLite stand-in; nothing ran in Databricks.

| New test | Result |
|---|---|
| Rebuild without the future on four other days of the full data (30 April, 15 June, 30 June, 31 August) | no differences (50,328; 2,164; 52,352; 52,392 rows) |
| Names, addresses, e-mail, phone, identity and address tokens and company legal names searched in all 83 text columns of Gold | none found |
| Totals not compared before (near-limit deposits, all past alerts and cases, all customers, alerts naming an account) | all equal Silver |
| Do past alerts or cases give away the planted laundering? | already tested by the data checker on this data: passed (ranking scores 0.53 and 0.53, where 0.5 is chance) |
| Eight new mistakes planted in the code | 5 caught, **3 not caught** (C-064); after adding the cases to the practice world, all 8 caught |
| Unfinished or placeholder code in `aml_platform/gold` | none found |

Requirements of the phase: all datasets, the 1, 7, 30 and 90 day windows, the named signals, no future leakage, aggregation checks, isolation of the answer key, the explanation and the documents are in place.

**Changed after the last Databricks run:** the practice world gained three cases (C-064). It was rehearsed on this computer, not on real Spark or in Databricks. The values of real Gold are not affected.

**Still open, outside this phase:** earlier Bronze review findings (docs/platform/PHASE3_BRONZE_PLAN.md section 10); the warning-test rule before 10,000 customers; GitHub's automatic test run stops after 15 minutes and the tests now take longer, so a merge request to `main` would fail; access separation is not enforced by permissions yet (D-120).

## First Databricks run of stage 5B (2026-12-05 UTC): failed
The owner approved one run ("Raise the limit to 2 hours, commit and push 5B, then run it in Databricks."), on commit `b61c6f5`. Run `391583498844524` **failed** in the practice step after 255 s starting up and 987 s running: the practice area still held 5A's made-up rows (C-062). The real build had not started; nothing was removed and 5A's tables are unchanged. The fix (D-117) is built and tested on this computer, including the whole job on top of a finished 5A job. **It has not run in Databricks.** One more failed run locks the launcher.

## Second Databricks run of stage 5B (2026-12-05 UTC): built, one proof differed
The owner approved it ("Commit the fix, run it in Databricks, and push if all tests pass."), on commit `5ebc9d5`. Run `655013500997512`: 175 s starting up, 1,733 s running (about 32 minutes in all; practice 906 s, practice objects 208 s, build 224 s, checks 66 s, second calculator 69 s, rebuild without the future 178 s). **Outcome: checks failed.**

| What | Result |
|---|---|
| Practice on the made-up world (fresh area `gold_test_a5168d82`) | passed |
| Silver rows held back | 0 |
| Gold rows | build 2: 1,576,016 in 18 tables, every table equal to the rehearsal |
| Blocking checks | 404 run, 0 failed |
| Second calculator | 128,772 rows compared, no differences |
| Rebuild without the future, 31 May | 52,331 rows; **2 of 696 payment signs differed** |
| Building again | added nothing |
| Silver | unchanged |

Cause and fix: C-063, D-118 (rounding noise in one average; the fix is built and tested on this computer only). Build 2 stays in Databricks and is marked failed in `monitoring.pipeline_run`; nothing should read it as good. Two failed runs have now **locked the launcher**: another run needs the owner's decision. A read-only look before and after: one new schema (the fresh practice area), rows added in `gold`, `gold_sensitive`, monitoring and audit; no table removed; other catalogs, the old app, jobs, input files, answer key, Bronze, Silver and the restricted area unchanged.

**After that run:** commit `5ebc9d5` was pushed to `production-hardening` after all 1,501 tests passed on a clean copy of it (48 min 48 s). With the rounding fix (not yet committed), the full-size practice on this computer passed: 1,576,016 rows, 404 checks, 128,772 rows by the second calculator and 52,331 rebuilt rows, no differences; 159 Gold tests passed. The practice database adds in a fixed order, so these cannot show the rounding effect itself; only the test that forbids sums of approximate numbers and the real-Spark trial do.

## Third Databricks run of stage 5B (2026-12-05 UTC): passed
The owner approved it ("Commit the rounding fix, unlock one run, and run it."), on commit `ef4f63f` (pushed after 1,512 tests passed on a clean copy, 20 min 38 s). Run `668947616884496`: **succeeded**. 225 s starting up, 1,584 s running (about 30 minutes in all; practice 917 s, build 226 s, rebuild without the future 182 s, checks 72 s, second calculator 71 s).

| What | Result |
|---|---|
| Practice on the made-up world | passed |
| Silver rows held back | 0 |
| Gold rows | build 3: 1,576,016 in 18 tables, every table equal to the rehearsal |
| Blocking checks | 404 run, 0 failed |
| Second calculator | 128,772 rows compared, no differences |
| Rebuild without the future | day 2026-05-31, 52,331 rows, no differences |
| Building again | added nothing |
| Rows showing rarer facts and pattern values | equal to the rehearsal; stage 5A's counts unchanged |
| Silver | unchanged |

A read-only look before and after: rows added in `gold`, `gold_sensitive`, the practice area, monitoring and audit; no new or removed table; other catalogs, the old app's tables, jobs, input files, answer key, Bronze, Silver, the restricted area and secret scope names unchanged. **Build 3 is the one to use**: build 1 is stage 5A's, and build 2 is marked failed (C-063). How much of the daily free quota the runs used: not measured.

## Results in Databricks (stage 5A, 2026-12-04 UTC)
The owner approved one run ("Approve the Gold 5A run."), on the code of commit `341826a`. Run `138648525454723`: **succeeded** on the first try.

| What | Result |
|---|---|
| Time | 125 s starting up, 849 s running (about 16 minutes in all). Of the running time, the practice took 380 s and creating its tables 138 s; the real build 108 s; checks 32 s; second calculator 33 s; rebuild without the future 46 s |
| Practice on the made-up world | passed, including the second calculator |
| Silver rows held back | 0 |
| Gold rows | 1,246,520 in 9 tables, every table equal to the rehearsal |
| Blocking checks | 206 run, 0 failed |
| Second calculator | 123,640 rows compared, no differences |
| Rebuild without the future | day 2026-05-31, 18,000 rows, no differences |
| Building again | added nothing |
| Rows showing rarer facts | equal to the rehearsal |
| Silver | unchanged |

**A read-only look before and after** showed: new schemas `gold` (11 tables: the 9, the build log and the proof table) and `gold_test` (made-up practice rows); rows added to the monitoring and audit tables; unchanged: other catalogs, the old app's tables, jobs, input files, the answer key area, Bronze, Silver, the restricted area and secret scope names.

How much of the daily free quota the run used: **not measured**. The risk stated before the run (running out of the one-hour limit) did not happen.

## Limits I am stating now
Not the last word: reviews usually find something. No detection, scores or machine learning. How well features separate planted cases: Not measured yet. Synthetic data says nothing about real laundering. Databricks time and quota use: Not measured yet. GitHub's 15-minute test limit is shorter than the tests (about 20 minutes); to fix before any merge to `main`.

## Verification
Full `pytest -q` (baseline 1,344, never lower), `ruff check .`, proofs 1 to 6, real-Spark checks where the trial works, and after each approved run a read-only before/after comparison.
