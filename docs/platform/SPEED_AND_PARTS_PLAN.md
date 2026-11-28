# Plan - faster Databricks runs, and adding data in parts

**Status (2026-11-27): step A is built on this computer and tested; the owner accepted it on 2026-11-27 and approved starting step B. Step B is built and tested with a pretend Spark (section 8). On 2026-11-27 the owner accepted it and approved step C with two new catalogs. **Step C ran on 2026-11-27: all three runs succeeded; one speed target was missed (section 9).** Nothing in steps A or B was run in Databricks.** The owner approved step A with the three recommendations in section 6 ("Approve step A with your recommendations."). Sections 1 to 5 are the plan as approved; section 7 reports step A.
Asked for by the owner: "plan the speed fixes and adding data in parts". Continues P2-E (speed).

**Words used here.** A *group* is 250 customers, as today. A **part** is a pack of whole groups that is added, saved and restarted as one piece. A *recipe* is the settings that decide what every part looks like.

## 1. What is true today

### Data cannot be added later
Tested on this computer on 2026-11-27, in memory, nothing saved: a 500-customer set (same amount of everything per group) compared with the 1,000-customer pilot.

| Part of the data | Result |
|---|---|
| Reference group 0 | 0 of 6 tables differ |
| Group 1 and group 2 | **20 of 23 tables differ in each** |
| Group 1 ids | Customer and payment ids the same; **only 250 of 500 account ids the same** |

Causes, read in the code:

| Cause | Where |
|---|---|
| Extra account numbers start after the **total** number of customers | `account_facts`, `_accounts` in `generator/population.py` |
| A payment to another customer picks from **all** customers | `to_customer` in `generator/background.py` |
| Planted stories are dealt over **all** groups | `plan` in `generator/scenarios/base.py` |
| Past cases and alerts are totals divided among **all** groups | `share` in `generator/config.py` |
| A folder made with other settings is refused | `prepare_folder` in `generator/writer.py` |

### Where the time went (successful second run, 968 s in all)
| Part | Time | How known |
|---|---|---|
| Writing | 92 s | Job summary |
| Between the last write and the saved check results | 831 s | File times |
| of which the second (SQLite) checker | 25 s | The report written in Databricks |
| the rest: loading answer tables and the Spark checks | about 13 min | **Inferred**; the two were not timed separately |

- Writing: about 1 to 2 s for **each table saved** (23 per group), and 3 rows took as long as 2,500. File times are whole seconds, so this is rough. It suggests a mostly fixed cost per save; **not proven for large saves.**
- Checking: 439 statements, of which 381 read data, giving 358 results.

## 2. Design

### 2.1 Adding data in parts
| Rule | Meaning |
|---|---|
| A part never depends on parts after it | Its content comes from the seed, the recipe and its own number. Totals are not used |
| Existing files are never changed | Adding means writing new files only |
| The recipe is fixed once | Only the **number of parts** may grow. Any other change is refused |
| Money may go to the same part or an earlier one | Earlier parts stay unchanged. Limit: older customers never send money to newer ones |
| Stories, past cases and alerts are counted **per part** | Every part has all 12 typologies with their look-alikes |
| Numbering continues | Part 2 starts at the next group number, so ids stay unique (to be tested) |
| Same dates | A part adds **more customers** over the same 180 days, not more days |
| The generator is frozen while a dataset grows | The code fingerprint already refuses changed code |

**Proof that nothing broke:** the pilot made as one 1,000-customer part must still give fingerprint `bd91b055ffd131c7`.

### 2.2 Faster writing
- Build all groups of a part, then **save each table once per part**: with 4 groups, 23 saves instead of 92.
- One receipt per part, written last. A stopped part is written again; finished parts are skipped.
- Time each step separately: building, saving, reading back, fingerprinting.
- Limit: one part is held in memory. How large a part may be is **not measured**.

### 2.3 Faster checking
- One pass per table answers its required-value rules, CHECK rules, type check and row count together. Unique ids and links stay separate. Estimate: **about 118 data-reading statements instead of 381**. Time saved is **not known**.
- When a part is added: row-by-row rules on the **new rows only**; unique ids and links against **all** data.
- The answer tables must accept a new part's rows without loading old ones again (today they only load when empty).
- **Bad-row proof:** feed the checks deliberately bad rows and require a failure for each kind (required, type, unique, link, CHECK).
- Time answer loading and checks separately.

### 2.4 A new place
Catalog `aml_platform_dev` stays untouched (D-073). Proposed new catalog: `aml_platform_dev2`. Today the code refuses to run while another `aml_platform*` catalog exists; it will get a fixed list holding only the retired catalog, which it never writes to. The start script gets a new run record.

## 3. Flow
```mermaid
flowchart LR
    REC["Recipe, fixed once"] --> NEW["Make only the new part"]
    NEW --> SAVE["Save each table once for the part"]
    SAVE --> DONE["Receipt written last: the part is saved"]
    DONE --> CHK["Check new rows; ids and links against all data"]
    CHK --> OK{"All checks pass?"}
    OK -->|yes| USE["Part accepted for later steps"]
    OK -->|no| STOP["Stop and report; the part is not accepted"]
    OLD[("Earlier parts: never changed")] --> CHK
```
"Saved" and "accepted" are different. Step A must record which parts are accepted, so that later steps never read a part that failed its checks.

## 4. Steps and approvals
| Step | Work | Uses Databricks? | Approval |
|---|---|---|---|
| A | Adding in parts, on this computer, with tests | No | This plan |
| B | Faster writing and checking, stopwatches, bad-row proof, new place; pretend Spark | No | After the report on A |
| C | One test run in the new place | **Yes** | Separate, after the report on B |

### Tests required for step A
| Test | Must show |
|---|---|
| Add part 2 | No file of part 1 changes |
| Two parts at once, or one then one more | Same data |
| Ids and links across parts | No repeated id; every link found |
| Stop while adding, then restart | Nothing lost or doubled |
| Pilot as one part | Fingerprint `bd91b055ffd131c7` |
| Change the recipe of an existing dataset | Refused |

Every size in these tests stays at or below the pilot.

### Step C: what is run and the pass marks (fixed before the run)
Two small datasets in the new place, neither larger than the pilot: **(1)** a 500-customer part, then a second 500-customer part added (proves adding); **(2)** one 1,000-customer part (4 groups per save).

| Measure | Pass mark |
|---|---|
| Adding the second part | No file of the first changes |
| Data of dataset 2 | Fingerprint `bd91b055ffd131c7` |
| Writing time per group of 250, 4 groups per save | At least 3 times faster than the earlier 28 to 32 s |
| Checking the 1,000-customer set | Under 4 minutes (earlier: about 13 minutes including loading) |
| Checks | Agree with the second checker; every kind of bad row is caught |
| `monitoring` | Nothing about the answer key |

The pass marks are targets chosen by Claude, not predictions. At most 2 failed runs, then stop. Compute: the earlier three runs used 0.93 DBU; this run's use is **not known**.

## 5. What this plan does not solve
| Open | Note |
|---|---|
| That the full size (10 million payments since D-083; 20 million when this was written) fits Free Edition | The test gives measurements, not a guarantee |
| The full SQLite checker at large sizes | It holds all data in memory. Story and leak checks need a Spark version before large sizes |
| The final part size | Larger parts mean fewer saves. With 4 groups per part, and **if** a save still took the same time (unproven), full-size writing would be about 8 hours instead of 33. It must be chosen before the real dataset starts, because the recipe cannot change later |
| The final recipe | The pilot has 5 payments per account; the goal (10 million payments, 1 million accounts since D-083) means 10. The real dataset therefore starts fresh with its own recipe |
| Hint tests | From 10,000 customers they block use. One is outside its limit on the pilot today (informational) |
| Realism | A fixed share of laundering stories in every part is far higher than expected in real life; decide before the real dataset |

## 6. Questions for the owner
| # | Question | Recommendation |
|---|---|---|
| 1 | Should a new part add more customers, or more months for the same customers? | More customers. More months fits the later near-real-time phase |
| 2 | May money go from a new part to earlier ones? | Yes; never change earlier parts |
| 3 | Keep the same share of laundering stories in every part? | Yes for testing; decide again before the real dataset |

## 7. Step A result (2026-11-27, on this computer)
| Check | Result |
|---|---|
| Pilot made as one part | Same fingerprint as before the change (`bd91b055ffd131c7...`) |
| Half-size set, one part | Same fingerprint as before the change (`c8379cde4ab99e9a...`) |
| Adding part 2 to it | All 56 files that existed are unchanged; 48 new files |
| Both parts checked together | 399 of 399 rules, 4 of 4 separation tests, 144 of 144 stories |
| 20 new seeds, two parts each | No crash or failed check; all 40 parts have exactly the recipe (customers, accounts, payments, past cases, alerts, 12 patterns each with 1 laundering and 5 look-alikes); no repeated account id; no earlier part points to a later one; 2,759 payments of the second parts reach first parts |
| Planted bugs | First 19 of 20 caught; after adding one test, 20 of 20 |
| Full test suite / lint | 859 passed, 1 warning (812 before, 47 new, none removed) / `ruff check .` passes |

**Found while building, missed by the plan:** past cases and alerts of an added part would have been fewer than in part 1; and the hint tests would never have started blocking, because the checker knew only the size of one part. Both are fixed and tested.

**How to try it** (two half-size parts are the size of the pilot):
`python -m aml_platform.generator run --out local_data/two_parts --recipe half --parts 1`, then the same with `--parts 2`, then `check --out local_data/two_parts`.

**Limits of step A**
| Limit | Note |
|---|---|
| Earlier customers receive more incoming transfers as parts are added, and never send to later ones | Unrelated to which stories are laundering, but unrealistic. Measure before a large dataset |
| With the half-size recipe all of part 1's stories are variant A and part 2's are variant B (held back for testing) | The pilot recipe has both in every part |
| The checker still loads all parts into memory and checks all of them each time | Step B (Spark) and later work |
| Databricks code is not ready for several parts: the job makes one part, answer tables load only when empty, Spark row counts expect one part | Step B |
| Acceptance records sit in the private area, which later ingestion cannot read | Phase 3 decides how it learns which parts are accepted |
| Two programs adding to one dataset at once are not prevented | As before |
| That each part has exactly the recipe is proven by tests; the checker compares totals | Consider a per-part rule in step B |

## 8. Step B result (on this computer, with a pretend Spark)
### What changed
| Plan item | Built |
|---|---|
| One save per table per part | `save_by="part"` in `generate`; one receipt per part, written last. The laptop still saves batch by batch (D-076) |
| One pass per table | `table_pass`, `one_pass_query` (D-077) |
| Row rules on new rows only when adding | Filtered by the folder number Spark reads from `batch=...`; unique ids, links and dataset row counts use all data |
| Answer tables accept a new part | Only rows whose key is not there yet are inserted; a wrong total is refused |
| Bad-row proof | `cloud/canary.py`: four made-up rows, six kinds of check, exact counts required before anything can be accepted |
| Stopwatches | Writing: build, save, measuring files, Spark write, read-back. Checking: each stage |
| New place | **Two** catalogs, `aml_platform_dev2_parts` and `aml_platform_dev2_whole`, not one: see D-078. `aml_platform_dev` cannot be used by the code |

### Measured here (counts, not speed)
| Check | Before | Now |
|---|---|---|
| Saves for the pilot | 98 | **28** |
| Saves to add a half-size part (2 groups) | 46 | **23** |
| Data-reading statements for 358 core check results | 381 | **118** (121 when adding a part: three whole-table counts) |
| Same data when saved by part | - | Same fingerprints, pilot still `bd91b055ffd131c7...` |
| Full test suite / lint | 859 | **904 passed**, 1 warning / `ruff check .` passes |
| Planted bugs | - | First 20 of 21 caught (one test checked what the job said, not what it asked); after fixing that test, **21 of 21** |

The one-pass queries and the bad-row queries are also **really run** in SQLite by the tests, on clean and on damaged data, and give the same counts as one query per rule.

### Not proven until step C
| # | Point |
|---|---|
| B1 | **How much faster anything is.** Fewer saves and questions do not prove less time |
| B2 | That real Spark shows the `batch=...` folder name as a column (the new-rows filter depends on it) |
| B3 | That real Spark accepts the new queries, the bad-row views and the add-only-new-rows insert |
| B4 | That a whole part can be handed to Spark in one save at this size, and how much memory it takes |
| B5 | Restart in the middle of a run: tested here only; the three test steps do not stop on purpose |
| B6 | Saving by part makes the "file batch" hint test weaker (one folder holds a whole part); the row-position hint test still covers position |

### Step C as it is now built
| Step | Command ends with | What it shows | Needs first |
|---|---|---|---|
| part1 | `--step part1` | A half-size part in `aml_platform_dev2_parts` | - |
| part2 | `--step part2` | Adding a part; no earlier file changes | part1 |
| whole | `--step whole` | The pilot as one part in `aml_platform_dev2_whole`; writing and checking time against the first pilot | - |

Three one-time runs, each separately started; at most 2 failed runs, then stop. No dataset is larger than the pilot. The pass marks of section 4 stand. The compute they will use is **not known** (the first pilot's three runs used 0.93 DBU). Command: `python -m aml_platform.cloud.launch run --step part1 --yes-use-databricks`, only after the owner approves.

## 9. Step C result (in Databricks, 2026-11-27 local time)
Owner approval: "I accept step B. Commit it without pushing. I approve step C with two new catalogs". The approval did not say whether anything urgent needed the daily allowance; the runs went ahead on the approval, and the owner was told so while the first run ran. No quota error occurred. Three one-time runs, one try each, 0 failures. Serverless: Python 3.11.10, Spark 4.2.0.

| | part1 (500 customers) | part2 (adds 500) | whole (1,000, one part) |
|---|---|---|---|
| Waiting to start / running | 215 s / 432 s | 124 s / 399 s | 145 s / 370 s |
| Rows written (with answer rows) | 15,582 | 14,808 | 30,318 |
| Saves | 28 | 23 | 28 |
| Writing, in all | 46.4 s | 32.6 s | 36.7 s |
| of it: Spark write / read-back / building | 42.1 / 3.0 / 0.7 s | 24.7 / 2.4 / 3.4 s | 31.3 / 3.4 / 1.2 s |
| Writing per group of 250 | 23.2 s | 16.3 s | **9.2 s** |
| Spark checks (data questions) | 267.7 s (118) | 282.8 s (121) | 244.0 s (118) |
| Loading answers / second checker | 14.8 / 6.7 s | 12.9 / 13.4 s | 11.0 / 10.0 s |
| Creating objects | 46.5 s | 6.0 s | 28.2 s |

### Pass marks (fixed before the run)
| Mark | Result |
|---|---|
| Adding the second part changes no earlier file | **Met:** all 30 files watched (data, receipt, acceptance record) unchanged |
| Dataset 2 gives fingerprint `bd91b055ffd131c7` | **Met** |
| Writing per group, 4 groups per save, at least 3 times faster than 28 to 32 s | **Met, narrowly:** 9.2 s, about 3.1 to 3.4 times faster |
| Checking the 1,000-customer set under 4 minutes | **Missed, narrowly:** 244 s of Spark checks plus 11 s of loading answers = 255 s. The earlier figure, about 13 minutes including loading, was inferred; against it this is about 3 times faster |
| Checks agree with the second checker; every kind of bad row caught | **Met** in all three runs: 358 of 358, 399 of 399, 6 of 6 planted fault kinds. **This is the first time the Spark checks were seen to fail in real Spark** (on the bad rows) |
| `monitoring` holds nothing about the answer key | **Met**, checked afterwards in the files of both catalogs: 0 results about the answers; run records count input rows only |

### Also confirmed in real Spark (open points B2 to B4, O1, O6)
The `batch=...` folder name appears as a column (part2 judged row rules on folder 3 only); the new queries, the bad-row views and the add-only-new-rows insert were accepted; a whole part was saved in one go at this size; the read-back comparison passed. Memory was not measured. B5 (restart inside a run) was not exercised.

### Other results
- All data equals this computer's: part1 `c8379cde4ab99e9a`, part2 `d096c6fb07545185`, whole `bd91b055ffd131c7`.
- Hint tests outside their limits (informational below 10,000 customers): 3 of 35 for one half-size part, 1 of 35 for two half-size parts and for the pilot.
- Judging only new rows did not make part2's checks faster (282.8 s against 267.7 s). At this size the time seems to follow the number of questions, not rows; **not proven**.
- Old setup after the runs (read-only): same other catalogs, same old-app tables, same retired-catalog tables, same 11 jobs, no active run. New: the two test catalogs.
- Compute units used: **not measured** (needs a query that uses compute; not run).

### What this means for the full size (rough estimate, not a measurement)
At 9.2 s per group of 250, writing for 1,000,000 customers (4,000 groups) would be about 10 hours, against about 33 estimated before. It assumes the time per group stays the same although full-size groups hold twice the payments, with 4 groups per part. Larger parts could mean fewer saves; neither is measured. Checking at large sizes is not estimated.

## 10. Owner's new target (2026-11-27)
The owner wrote "continue process till 100000" and then "rows": grow to about 100,000 rows. The plan shown: add 5 more half-size parts to the two-part dataset (7 parts), first on this computer, then, after a separate approval, in one Databricks run. The owner accepted step C and approved building it on this computer only: "I accept step C. Commit it without pushing. Build the 100,000-row plan on my computer only".

## 11. The "normal" data (2026-11-27, on this computer only)
Asked for by the owner: "dont create duplicates make the data as normal with lot of customers and payments and accounts as per your flow", "keep building the data", "fix the normal data". Nothing ran in Databricks. Decisions D-080 to D-086.

### One saved part (`local_data/normal_4000`, fingerprint `2fa96151de8036c2`)
| For 4,000 customers | Planned | Made |
|---|---|---|
| Accounts / payments / past cases | 8,000 / 80,000 / 200 | 8,000 / 80,000 / 200 |
| Businesses / outside parties | 400 / 2,000 | 386 / 2,008 |
| Devices | 2,000 | **5,236** (accepted: about 1.3 per customer, D-081) |

161,928 rows (with the answer key), about 11 MB; built in 30 s. 402 of 402 data rules, 4 of 4 separation tests, 72 of 72 stories, 0 of 36 hint tests outside limits. No repeated payment ids, identical payments, e-mails, phone numbers or national ids; 3 repeated person names, 1 repeated company name. Customers in a laundering story: 0.4% (companies 2.1%, individuals 0.3%); companies in any story: 14%; payments in a laundering story: 0.13%.

### 20 full variations (4,000 customers each)
| | One part of 4,000 | 2,000, then 2,000 more |
|---|---|---|
| Built and passed required checks | 10 of 10 | 10 of 10 |
| Earlier part unchanged after adding | - | 10 of 10 |
| Transfers received, part 1 to part 2 | - | 1.20 to 1 |
| Average: monthly volume, companies | 0.444 | 0.442 |
| Average: monthly volume, individuals | 0.499 | 0.512 |
| Average: joining date | 0.575 | 0.473 |

Limits are 0.40 to 0.60 (0.5 is a coin toss). Single datasets still fall outside now and then: with few laundering customers the scores swing. The company volume average sits below 0.5, probably partly because shell companies are small; measure again on much larger data.

Before the office fix (D-086), 3 of the 10 two-part runs failed to build. A sweep of the choosing step over 60 datasets (1,920 batches): 18 would fail before, 0 after.

### Tests
966 passed, 1 warning, in 19 minutes (918 before, 48 new, none removed). One older assertion changed from 399 to 402 data rules (three new "no two customers share" rules). Planted bugs: 13 of 13 caught in the new rules, 2 of 2 in the office fix. The four older test versions checked keep their exact data.

### Not done or not known
The share of suspicious activity for the real dataset; company names will repeat heavily at full size (about 112,000 possible names for 50,000 businesses plus outside parties); nothing about this recipe has run in Databricks, where memory for a 4,000-customer part is unmeasured; the full checker still holds all data in memory; the long test run (19 minutes).

**2026-11-27: the owner accepted the normal data** ("I accept the normal data. Keep about 1.3 devices per customer. Commit it without pushing"). This does not start a Databricks run or a larger dataset.
