# Plan - testing the "normal" data in Databricks

**Status (2026-11-27): step A is built and tested on this computer (section 10). **Both runs ran and passed every pass mark (section 11).** The owner accepted step A and approved both runs of step B on 2026-11-27 ("I accept step A. Commit it without pushing. Approve step B: both runs. Nothing urgent needs the daily allowance.").** Sections 1 to 9 are the plan as approved with "Approve step A. Retire the old test areas and keep them".
Asked for by the owner: "Plan the Databricks test of the normal data". Data: section 11 of [SPEED_AND_PARTS_PLAN.md](SPEED_AND_PARTS_PLAN.md).

## 1. Goal
Show that the normal data can be made, added to and checked in Databricks at 4,000 customers, and measure time and memory. It is not a test of the full size.

## 2. Measured on this computer first (2026-11-27)
Made the Databricks way (one save per table per part), `normal-half` recipe, in a temporary folder. Not Databricks results.

| | Part 1 (2,000 customers) | Adding part 2 (2,000 more) |
|---|---|---|
| Rows, with answer rows | 81,866 | 80,977 |
| Saves | 28 | 23 |
| Making and writing | 16.3 s | 12.2 s |
| Biggest save | 40,000 payments, 2.48 MB | 40,000 payments, 2.49 MB |
| Full checker | 31.2 s (2,000 customers) | **82.1 s** (4,000 customers) |
| Peak memory of the program, so far | 324 MB | **553 MB** |
| Required checks | 402 of 402; accepted | 402 of 402; accepted |
| Hint tests outside limits (warnings at this size) | 6 of 36 | 3 of 36 |
| Data fingerprint | `143bd008375ac09a` | `fa73ca614a70ded6` |

Data files: 8.7 MB in all. This was the first time the normal recipe was saved by part.

## 3. Flow
```mermaid
flowchart TD
    PC["This computer: make the expected data, start one run"] --> R1["Run 1: new storage, bad-row proof, make part 1 (2,000 customers)"]
    R1 --> C1{"All required checks pass?"}
    C1 -->|no| STOP["Stop and report"]
    C1 -->|yes| ACC["Part 1 accepted"]
    ACC --> R2["Run 2: add part 2 (2,000 more); part 1 must not change"]
    R2 --> C2{"All required checks pass?"}
    C2 -->|no| STOP
    C2 -->|yes| REP["Compare, measure time and memory, check the old setup, report"]
```

## 4. Step A - on this computer (no Databricks)
| # | Change | Why |
|---|---|---|
| A1 | New catalog `aml_platform_dev3_normal` | The normal data is a new dataset |
| A2 | `aml_platform_dev2_parts` and `aml_platform_dev2_whole` join `aml_platform_dev` on the **retired** list: kept, never written, nothing deleted | Their data came from earlier code and cannot be added to |
| A3 | Two steps, `normal1` and `normal2`. The steps `part1`, `part2`, `whole` and `grow` are removed | Their datasets can no longer be continued; `grow` would be refused. Tests tied to them are replaced and each removal is explained in DECISIONS.md. Their results stay in the documents |
| A4 | The job records its peak memory | Memory in Databricks has never been measured |
| A5 | No step may exceed 4,000 customers (tested) | A larger size must be a new decision |
| A6 | Fixed fingerprints for the two normal steps; the whole path run with a pretend Spark | Catches unplanned data changes before a run |

Nothing in the data-making code changes in step A.

## 5. Step B - the two runs (separate approval)
| Run | Does | Starts only if |
|---|---|---|
| 1 `normal1` | New storage; part 1, 2,000 customers, 40,000 payments | You approve |
| 2 `normal2` | Adds part 2: 4,000 customers, 80,000 payments in all | Run 1 passes |

One-time runs, no automatic retry, **at most 2 failed runs** in all, 30-minute limit each. Any quota error or doubtful run stops everything (as today). Before the runs: a read-only record of the old setup and a check that nothing is running. After: the same record again.

### Pass marks (fixed before the runs)
| Mark | How it is shown |
|---|---|
| Same data as this computer | Both fingerprints equal |
| Adding part 2 changes nothing in part 1 | Data files, receipt and acceptance record compared before and after |
| Required checks pass | 358 Spark checks; 402 rules and the stories in the full checker; the two checkers agree |
| Checks can fail | All 6 planted faults counted exactly, in each run |
| No repeats | The 402 rules include unique ids and no shared e-mail, phone or national id (these three run in the full checker only) |
| Answers stay private | Nothing about them under `monitoring`; no private file in the input area |

**Measured, with no pass mark:** writing time per save, time per stage, peak memory, hint tests (warnings below 10,000 customers).

## 6. What it may cost, and what could go wrong
| Item | What is known |
|---|---|
| Time | **Not known.** Earlier runs on 30,000 rows: 2 to 4 minutes to start, 6 to 7 minutes running. This has about 5 times the rows |
| Daily allowance | **Not known.** Only the first pilot's three runs were measured (0.93 DBU); it was smaller. The old app's daily job (07:00 UTC) shares the allowance |
| Memory | The biggest risk. This computer needed 553 MB at 4,000 customers; what the Databricks run gets is unknown. The full checker holds all data in memory, and a part is not accepted without it. If it runs out, the run fails and counts toward the limit of 2 |
| Full checker time | On this computer it went from 31 s to 82 s when the data doubled |
| Big saves | One save of 40,000 rows has never been tried there (the earlier largest part held 10,000 payments) |
| Real Spark | Pretend Spark cannot prove acceptance; one earlier first run failed this way |

## 7. What this will not prove
That 10 million payments fit Free Edition. The full checker cannot work at that size: the story and hint checks need Spark versions first. Checking speed at larger sizes is unknown.

## 8. Option not chosen
Uploading the files already on this computer would be simpler, but would not show that Databricks can make the data or add a part.

## 9. Questions for the owner
| # | Question | Recommendation |
|---|---|---|
| 1 | Retire the two earlier test catalogs and remove their steps (nothing deleted)? | Yes |
| 2 | Build step A now, on this computer only? | Yes; the runs are approved separately after its report |

## 10. Step A result (2026-11-27, on this computer)
| # | Done |
|---|---|
| A1 | Catalog name `aml_platform_dev3_normal` set in the code. **Nothing has been created in Databricks** |
| A2 | `aml_platform_dev`, `aml_platform_dev2_parts`, `aml_platform_dev2_whole` are on the retired list: the code cannot use them. Nothing deleted |
| A3 | Steps `normal1`, `normal2`. Removed: `part1`, `part2`, `whole`, `grow`. A new run record, `local_data/databricks_normal_runs.json` |
| A4 | Each stage (writing included) records its time and the Python program's peak memory, and writes both to the run's log as it ends, so a stopped run shows how far it got. Memory used by Spark itself is **not** measured. Not readable on Windows (recorded as unknown) |
| A5 | No step beyond 4,000 customers (tested) |
| A6 | Fixed fingerprints `143bd008375ac09a` and `fa73ca614a70ded6`; both steps run on the real normal data with a pretend Spark: 402 rules, 358 Spark checks (pretend), 28 and 23 saves, part 1 unchanged, 162,843 rows |

**How the tests are built:** most job tests use the small "half" test recipe, which is quick to make, because they test how the job behaves. The real normal data goes through both steps once.

| Check | Result |
|---|---|
| Full test suite | **965 passed**, 1 warning, in 23 min 37 s. Then 2 tests were added (below) and passed on their own: **967 tests in all** (counted with `pytest --collect-only`). The full suite was not run again after those 2 |
| Databricks and parts tests alone | 172 passed in 9 min 37 s |
| Planted bugs in the step A code | 9 of 9 caught |
| Lint | `ruff check .` and CI's command pass |
| Data-making and checking code | Unchanged |

**The count fell once, from 966 to 965,** and the owner's rule says it should only go up. Reason: five tests of the removed `grow` step went away, and tests that ran once per step now run for 2 steps instead of 3 or 4; 8 new cases did not make up for all of it. Two behaviours of step A then had no test (old steps cannot be started; the new test keeps its own run record), so one test was added for each: 967. Details in D-087.

## 11. Step B result (in Databricks, 2026-11-27 local time; 28 November UTC)
Two one-time runs, one try each, **0 failures**. Serverless: Python 3.11.10, Spark 4.2.0. Code: commit `fb17b57`.

| | normal1 (2,000 customers) | normal2 (adds 2,000) |
|---|---|---|
| Waiting to start / running | 225 s / 437 s | 155 s / 438 s |
| Rows written, with answer rows | 81,866 | 80,977 |
| Saves | 28 | 23 |
| Writing | 52.3 s (6.5 s per group of 250) | 46.3 s (5.8 s per group) |
| of it: Spark write / read-back / building | 42.8 / 4.9 / 3.6 s | 26.7 / 4.1 / 13.4 s |
| Spark checks (data questions) | 259.6 s (118) | 277.2 s (121) |
| Full checker | 17.3 s | 47.6 s |
| Creating objects / loading answers | 41.9 / 14.7 s | 5.8 / 13.0 s |
| Python peak memory | 2,399 MB | 2,430 MB |
| Hint tests outside limits (warnings at this size) | 6 of 36 | 3 of 36 |

### Pass marks
| Mark | Result |
|---|---|
| Same data as this computer | **Met:** both fingerprints equal (`143bd008375ac09a`, `fa73ca614a70ded6`) |
| Adding part 2 changes nothing in part 1 | **Met:** all 30 files watched unchanged |
| Required checks pass; the two checkers agree | **Met:** 358 of 358 Spark checks; 402 of 402 rules; 72 and 144 stories; no disagreement |
| Checks can fail | **Met:** all 6 planted faults counted exactly in both runs |
| No repeats | **Met:** the 402 rules, with unique ids and no shared e-mail, phone or national id |
| Answers stay private | **Met**, checked afterwards in the files: 730 results under `monitoring`, 0 about the answers; run records count input rows only; no private file in the input area |

162,843 rows in all (160,363 input, 2,480 answer rows). Old setup after the runs (read-only): same other catalogs, same old-app tables, same 18 retired-catalog tables, same 11 jobs, no active run. New: the one catalog.

### What the measurements show, and do not
- **Memory:** the peak read about 2.4 GB at the first stage, before any data was made, and never rose. So making and checking this data never pushed the program above that level. It does **not** show how much memory the data used, what the limit is, or anything about Spark's own memory.
- **Spark checks** took 260 to 277 s here against 244 s for the earlier 30,318-row test, with about 2.7 and 5.4 times the rows. This suggests their time follows the number of questions more than the rows, at these sizes; **not proven**.
- **Full checker:** 17 s then 48 s (on the laptop 31 s then 82 s). It grew faster than the data in both places.
- **Compute units used:** not measured (needs a query that uses compute; not run).

### Toward 10 million payments (rough, not measured)
At about 6 s per group of 250, **writing** for 500,000 customers (2,000 groups) would be about 3 to 3.5 hours, if the time per group stayed the same; that is untested at any larger size. **The full checker is the clearest blocker:** it holds all data in memory and a part is not accepted without it, so its story and hint checks need Spark versions before much larger sizes. How Spark checks and the daily allowance behave at larger sizes is unknown.

**2026-11-27: the owner accepted step B** ("I accept step B, commit it without pushing"). This does not start Phase 3, a larger size, another run or the query for computing used.

## 12. Going past 1% of the target: a third part (2026-11-28)
The owner asked to pass 1% before thinking about Bronze ("make progress to 1 % and then we thonk bronze"), then approved step A ("Approve step A to reach 1.2%.").

| | Now in Databricks | With a third part | Target |
|---|---|---|---|
| Customers | 4,000 | 6,000 (1.2%) | 500,000 |
| Accounts | 8,000 | 12,000 (1.2%) | 1,000,000 |
| Payments | 80,000 | 120,000 (1.2%) | 10,000,000 |

Parts hold 2,000 customers, so exactly 1% (5,000) cannot be reached by adding a part (D-088).

- **Step A (this computer only):** allow 6,000 customers, add the step `normal3`, with tests; make all three parts in a new folder, checking after each.
- **Step B (one Databricks run, needs its own approval):** commit step A here without pushing, then `run --step normal3`. Same pass marks as section 5. It uses the daily allowance shared with the old app. The run limit stays 30 minutes.

### Step A result (on this computer; nothing ran in Databricks)
Made in `local_data/normal_6000`, one part at a time.

| | 1 part | 2 parts | 3 parts |
|---|---|---|---|
| Rows added, with answer rows | 81,866 | 80,977 | 81,219 |
| Writing the new part | 6.8 s | 6.8 s | 7.7 s |
| Full checker | 11.7 s | 31.4 s | 58.7 s |
| Rules passed | 402/402 | 402/402 | 402/402 |
| Planted stories matching | 72/72 | 144/144 | 216/216 |
| Answer-key separation checks | 4/4 | 4/4 | 4/4 |
| Hint tests outside limits (warnings at this size) | 6/36 | 3/36 | 3/36 |
| Earlier files watched / changed | 0 / 0 | 200 / 0 | 393 / 0 |

- With 1 and 2 parts the data fingerprints **equal those of the two Databricks runs**. With 3 parts it is `c25d0cc31645c6f7`; step B must match it.
- In all: 244,062 rows (240,363 input, 3,699 answer rows).
- **A separate look, without the project's checker:** 120,000 payments with no repeated id and no two the same even ignoring the id; no repeated customer or account id; 6,000 e-mails, 6,000 phone numbers and 5,712 national ids, none repeated.
- The code that makes data is unchanged since the commit that ran in Databricks (`fb17b57`), so the data there can be added to. The launcher's real run record allows `normal3` next.
- **Not measured:** how long the run takes in Databricks, its memory and compute at 6,000 customers.

### Noticed for later: the hint tests start blocking at 10,000 customers
Three facts still separate guilty from innocent customers a little more than allowed. With 3 parts: date of birth 0.637 and KYC risk rating 0.609 (limit 0.60), monthly volume among companies 0.372 (limit 0.40). They have moved toward the allowed range as parts were added, but that does **not** show they will be inside it. From 10,000 customers (five parts) a test outside its limit **stops acceptance**. Before going past 8,000 customers, this must be looked at on this computer.

978 tests passed in one full run (11 new); `ruff check .` clean.

**2026-11-28: the owner said to finish through loading into Databricks** ("complete untill loqds to databricks"). Claude replied, before doing it, that this means: save step A here without pushing, then one run that adds part 3, with no retry without asking. It does not start Phase 3 or a larger size.

### Step B result (in Databricks, 2026-11-28)
One one-time run (`738267602369967`), one try, **succeeded**. Serverless: Python 3.11.10, Spark 4.2.0. Code: commit `b95852a`.

| | normal1 | normal2 | normal3 |
|---|---|---|---|
| Waiting to start / running | 225 / 437 s | 155 / 438 s | 225 / 582 s |
| Rows written, with answer rows | 81,866 | 80,977 | 81,219 |
| Saves | 28 | 23 | 23 |
| Writing per group of 250 customers | 6.5 s | 5.8 s | 7.2 s |
| Spark checks (data questions) | 259.6 s (118) | 277.2 s (121) | 331.9 s (121) |
| Full checker | 17.3 s | 47.6 s | 86.6 s |
| Python peak memory | 2,399 MB | 2,430 MB | 2,425 MB |
| Hint tests outside limits (warnings at this size) | 6 of 36 | 3 of 36 | 3 of 36 |

| Pass mark | Result |
|---|---|
| Same data as this computer | **Met:** fingerprint `c25d0cc31645c6f7` |
| Adding part 3 changes nothing in parts 1 and 2 | **Met:** all 55 files watched unchanged |
| Required checks pass; the two checkers agree | **Met:** 358 of 358 Spark checks; 402 of 402 rules; 4 of 4 separation; 216 stories; no disagreement |
| Checks can fail | **Met:** all 6 planted faults counted exactly |
| No repeats | **Met:** the 402 rules |
| Answers stay private | **Met**, checked afterwards in the files: 1,095 results under `monitoring`, 0 about the answers; run records count the 240,363 input rows only; no private file in the input area |

**Now in Databricks:** 6,000 customers, 12,000 accounts, 120,000 payments (**1.2% of the target**); 240,363 input rows and 3,699 answer rows, 244,062 in all; three accepted parts.

Old setup, compared read-only before and after: same catalogs, old-app tables, retired-catalog tables and 11 jobs; no active run.

**What the times show, and do not:** running took 582 s against about 437 s before. The full checker went 17, 48, 87 s as parts were added, and Spark checks rose to 332 s. Three runs, one each, do not show how these grow at larger sizes. The run limit is 1,800 s. The peak memory again appeared at the first stage and never rose, so it says nothing about the data's own use. **Compute units used: not measured.**

**2026-11-28: the owner accepted the 1.2% result** ("I accept the 1.2% result. Commit it without pushing. Approve step A for 10,000."). The same message approved step A of the plan for 10,000 customers: measure the warning (hint) tests on separate throwaway datasets on this computer. It does not start a 10,000-customer dataset, a Databricks run or Bronze.

## 13. Toward 10,000 customers, step A: what causes the warnings (2026-11-28)
**Method:** 40 separate throwaway datasets on a laptop (seeds 801-840), each made like the saved data: two `normal-half` parts, 4,000 customers. Only the hint tests were run. Each dataset was removed after measuring. No project code or saved data changed, and Databricks was not used.

| Fact | Saved 6,000 | Average of 40 (+/- 95%) | Times outside, of 40 | Where the lean comes from |
|---|---|---|---|---|
| Birth date | 0.637 | 0.521 (0.019) | 3 | A very small lean, mostly money mules (0.55). The saved reading is mostly chance |
| KYC risk rating | 0.609 | 0.562 (0.009) | 4 | **Real**, inside limits: the cash-business pattern (rank 0.95), sanctions (0.74), shell companies (0.71), hawala (0.62). The KYC rule rates cash businesses and some countries higher |
| Monthly volume, companies | 0.372 | 0.451 (0.025) | 11 | **Real**, inside limits: shell company stories (rank 0.23). The other patterns together lean slightly the other way |

(Allowed: 0.40 to 0.60. "Rank" is where a pattern's laundering customers sit on that fact; 0.5 is typical.)

- No average of any single-fact test was outside the limits, and no yes/no rule was outside in any of the 40.
- **Chance alone often trips a test at this size:** declared income and individuals' monthly volume average 0.499 and 0.496, yet each was outside 7 of 40 times. Only 15 of the 40 datasets had no test outside.
- **Rough estimates, not measurements** (scores treated as bell-shaped, spread shrinking with the square root of the number of laundering stories, facts treated as unrelated): adding 4,000 customers to the saved 6,000 leaves birth date outside with about 34%, KYC rating 19%, company volume 46%; at least one of the three about 71%. A fresh 10,000-customer dataset would have about 2%, 2% and 15%. Only building the real 10,000 shows the real result.
- **Rough size at which a single dataset's chance of a false failure falls to about 1% for each of these facts:** about 12,000 to 13,000 customers for birth date and KYC rating, and about 50,000 for company volume.

### The share of suspicious activity
A `normal-half` part holds the same 72 planted stories as a 4,000-customer `normal` part, so its suspicious share is twice as high (noted in `generator/config.py`). Measured: customers in a laundering story are **0.40%** in the one-part `normal` data and **0.83%** in the saved 6,000. The share for larger data is still undecided and must be decided before millions of payments are made.

### Choices (for the owner)
1. **Change nothing now; go on to Bronze.** The tests only block from 10,000 customers.
2. **Before growing: let these tests block only from about 50,000 customers**, warn below that, and keep the limits. A change to the test only, so the data can be kept. Weaker between 10,000 and 50,000: a hint there would warn, not stop; measuring many datasets again after any change to the data-making code would be the guard.
3. **Change how data is made** so shell companies and risk ratings lean less. The saved data could not be added to; a new dataset would be needed.

**2026-11-28: the owner accepted step A and chose to change nothing now** ("I accept step A. Commit it without pushing. Change nothing now."). The tests, their limits and the data stay as they are; the three choices above stay open. This does not start a 10,000-customer dataset, a Databricks run or Bronze.
