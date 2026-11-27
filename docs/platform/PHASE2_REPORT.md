# Phase 2 report - synthetic data (local pilot)

**Status on 2026-11-26: independently reviewed (section 11), and the owner accepted the review with the unfinished work still open. Afterwards, Databricks code was prepared on this computer only (PHASE2_DATABRICKS_PLAN.md, Gate A); sections 1 to 11 describe the state before that. **The pilot then ran in Databricks: [PHASE2_DATABRICKS_REPORT.md](PHASE2_DATABRICKS_REPORT.md), which replaces the Databricks gaps and the Databricks scaling view below.** The generator and its checks work on the owner's computer. Nothing was run, created or changed in Databricks, Supabase or Salesforce in this build. Phase 2 is NOT complete:** the parts that need Databricks are listed in section 8. The owner chose this order ("build it on my computer only. Stop before using Databricks").

Every number here was measured on this computer, except where it says **estimate**. The full table of checks is in [PHASE2_VALIDATION_REPORT.md](PHASE2_VALIDATION_REPORT.md).

## 1. How the generator works
```
settings (sizes + seed)
  -> batch 0: reference data
  -> batches 1 to 4, each 250 customers:
       1 people and accounts   2 planted patterns   3 normal activity   4 old cases and alerts
  -> Parquet files, then a receipt for the batch
check: quality rules -> answer-key separation -> pattern evidence -> leak tests -> report
```
| Idea | What it means |
|---|---|
| Seed | A starting number. Same seed, code and settings give the same data, also in a separate program run (tested) |
| Batch | One group of customers and everything they did. Any batch can be rebuilt on its own |
| Receipt (checkpoint) | A small file written after a batch's data. A batch without a matching receipt is rebuilt |
| Batch ID | The folder name, `batch=0001`. Bronze (Phase 3) will add it as a column |
| Answer key | Which stories are laundering. Stored in `eval/`, never in `landing/` |

Step-by-step with file names: FLOW.md section 9. Choices: DECISIONS.md D-053 to D-061.

## 2. Files created (no notebooks)
| Place | Files | Job |
|---|---|---|
| `aml_platform/generator/` | `config`, `seeded`, `names`, `reference`, `population`, `activity`, `background`, `history`, `batches`, `writer`, `__main__` | Make, write and restart |
| `aml_platform/generator/scenarios/` | `base`, `flows`, `firms`, `assets` | The 12 patterns |
| `aml_platform/quality/` | `loader`, `checks`, `evidence`, `leakage`, `report` | Check the data |
| `aml_platform/` | `model.py`, `requirements.txt` | Read the approved model; one library (`pyarrow`) |
| `tests/` | `test_platform_generator.py`, `test_platform_quality.py` | 115 tests (98 from the build, 17 added by the review) |

Changed: `docs/design/model_spec.py` (the three approved additions) and its generated files, `requirements-ci.txt`, `.gitignore`, and the project documents. The existing application (`aml_copilot/`, `databricks/`, `databricks.yml`) was not changed.

## 3. Tables and storage affected
- **Connected systems:** none touched in this build.
- **On this computer:** `local_data/pilot_p0/`, ignored by git because it holds the answer key.

| Folder | Holds | Bytes |
|---|---|---|
| `landing/` | 25 feeds as Parquet text columns, one folder per batch | 1,762,025 |
| `eval/` | Answer key (3 tables) and leak-test results | 88,052 |
| `monitoring/` | Run history and quality results | 12,547 |
| `_checkpoints/` | 5 receipts | 18,178 |
| **Total** | about 1.9 MB (monitoring grows with every check) | about 1,880,800 |

The design grew from 51 to **53 tables** and from 23 to **25 feeds** (past alerts, D-053).

## 4. Pilot results
| Measure | Result |
|---|---|
| Customers / accounts / payments | 1,000 / 2,000 / 10,000 (exact) |
| All rows, including supporting records and the answer key | 30,318 |
| Planted stories | 144: 24 laundering and 120 innocent look-alikes |
| Time to generate | 1.9 s writing batches; 2.4 s for the whole command |
| Time to check | 5.9 s |
| Peak memory | 105 MB generating, 134 MB checking |
| Restart test | Stopped after 2 batches, resumed: finished batches skipped, final data identical |
| Data fingerprint | `bd91b055ffd131c7` |

### One example of each side (structuring, both marked HARD; checked again after the review fixes)
**Suspicious:** four cash deposits just under 10,000 US dollars within 15 days, at two cash machines and two branches, then most of it wired away.
| Date | Payment | US dollars (rounded) |
|---|---|---|
| 07-03, 07-08, 07-13, 07-18 | cash deposits | 9,634; 9,635; 9,471; 8,194 |
| 07-22 | wire out | 31,394 |

**Innocent look-alike:** seven cash deposits over six weeks at the same two places, two of them over 7,000, with bills and suppliers paid along the way.
| Date | Payment | US dollars (rounded) |
|---|---|---|
| 07-23 to 09-02 | 7 cash deposits | 2,781 to 7,850 |
| 08-06 to 08-28 | 4 bill and supplier payments | 3,217 to 5,140 |

## 5. Data quality and integrity
| What you asked to validate | Result |
|---|---|
| All data-quality rules | **399 of 399 passed** (4 added by the review) |
| Row counts; unique ids; links between tables; duplicate rows and payments | Passed |
| Missing and invalid values, types, allowed values | Passed |
| Dates inside the period; plausible amounts; currency matches the account; exchange rates | Passed |
| Customers and accounts; payments and outside parties; sessions, invoices, crypto links | Passed |
| Answer-key separation (no answer columns, ids or words in input files) | **4 of 4 passed** |
| Run time, storage, memory | Measured above |
| Databricks time, storage and compute use | **Not measured: not run there** |

**Can the checks say no?** Yes, tested: 26 kinds of damaged data are caught, plus badly typed values, answers leaked into inputs, a planted shortcut, and removed behaviour for each of the 12 patterns.

### Problems found while building, and fixed
| # | Problem | Fix |
|---|---|---|
| 1 | Two code errors stopped the first check run | Fixed |
| 2 | A hawala story broke its own 3-day timing rule | Generator fixed |
| 3 | Other seeds crashed (a batch ran out of eligible companies or foreign payees) or used "new" accounts that were not new | Exact shares per batch; one meaning of "new" |
| 4 | The checker accepted a "shell company" with 50 employees, and missed a real sanctions story because of a look-alike list name | Checker fixed |
| 5 | A leak test really measured "company or person" | Income and birth date measured among people only; company skew reported |
| 6 | Checks were slow; some tests waited forever | Unsaved database changes were the cause of the wait; one slow query rewritten |
| 7 | **Single payments gave clues:** planted ones were more often at night, never at a cash machine, never in another currency, more often round | Fixed and now measured in every report |
| 8 | My first cash-machine fix then made planted cash use machines too often (64% against 48%, a measure that also mixed in withdrawals) | Same one-in-three share as normal deposits; deposits measured alone. 20-seed average: 35.0% planted, 33.2% others |
| 9 | Saved check results pointed to a run that was never recorded | The check is now recorded as a run |
| 10 | The whole-project style check found 15 problems in the new code | Fixed; data confirmed unchanged |

## 6. Typology coverage
For each of the 12 typologies: 2 laundering stories (one for development, one held back) and 10 innocent look-alikes. **144 of 144** match the answer key **when only the payments the answer key lists are judged**: each laundering story shows every indicator, and each look-alike shows the surface behaviour but misses at least one. Indicators per typology are in section 4 of the validation report.

### When every payment on the story's accounts is judged
A detector is not told which payments belong to a story. Across 40 new seeds:
| Payments judged | Laundering stories still shown (of 24), average | Range | Look-alikes that then match laundering |
|---|---|---|---|
| Only the listed ones | 24.0 | 24 | 0 |
| All, during the story's dates | **22.0 (92%)** | 16 to 24 | 14 of 4,800 (0.3%) |
| All, plus 7 days before and after | **19.9 (83%)** | 13 to 23 | 26 of 4,800 (0.5%) |

Lost most often with 7 extra days (of 80 stories each): layering 45, money mule 34, shell company 34, funnel account 21, cash-intensive 18, hawala 13, sanctions 1. Normal payments on the same account add destinations, time or running costs, which these simple indicators do not tolerate. The stories were **not** changed to make this number look better: real accounts do mix the two. It does mean these indicators are no basis for a detector (Phase 6).
In the pilot, 22 and 21 of 24 remain and no look-alike matches. Separately, on the pre-fix pilot, none of 798 customers outside every story matched any of the 7 single-customer patterns tried (where a check lacked data it needed, that customer was not testable).

**What this does not prove:** the same author wrote the stories and the checks. It shows the data contains what was intended. It does not show that a detector will find it, or that real laundering looks like this.

### Answer-leak tests (informational at this size)
- Default seed: **34 of 35 within limits.** Outside: expected monthly volume (0.624; 0.5 is a coin toss, limit 0.60).
- **40 new seeds (201-240):** no crash; all 40 passed quality, separation and listed-payment story checks; no yes/no shortcut rule exceeded its limit.
- Single facts outside the 0.40-0.60 band in those 40 seeds: join date 10 (new accounts are part of the money-mule pattern), declared income 6, expected volume 5, row position 3, id order 2, birth date 2, batch number 1, risk rating 1. Row position, id order and batch number are random by construction.

## 7. Resources and scaling (do not scale yet)
### Storage for 20 million payments (**estimate**, from pilot bytes per row)
| Item | Estimate |
|---|---|
| Landing files | **2.5 to 2.8 GB**, 37 to 43 million rows (payments about 1.4 GB) |
| Bronze, Silver, Gold later | Not estimated again. Phase 1's assumption of about 15 to 35 GB still has no measurement behind it |

Weak points: tiny pilot files compress differently from large ones; the full design assumes fewer companies than the pilot.

### Time and compute (**estimate**, one core of this computer)
| Part | Estimate |
|---|---|
| Writing 4,000 batches at 0.30 to 0.60 s each | 20 to 40 minutes. The upper figure allows for twice the payments per batch; it was not measured |
| Planning, which the code currently repeats for every batch (0.35 s measured once) | about 23 more minutes. Easy to remove by computing it once |
| Checking the full data | **Not possible with today's checker:** it holds everything in memory. It must move to Spark SQL |
| Databricks | **No estimate: nothing measured there** |

### Recommended batch size
Keep **250 customers per batch** (2,500 payments in the pilot, 5,000 at full size). Memory stays bounded because one batch is held at a time. On Databricks, start with the pilot and group batches only after measuring.

### Free Edition limits
See PHASE2_PLAN.md section 2: serverless only, a shared daily quota with no published number, compute shut down when it is exceeded, no RDD APIs.

### Fallback if Databricks is too small
Generate on this computer **to drive C:** (about 1.2 TB free; drive E: has 9.4 GB) and upload only the `landing/` files to a Databricks volume; keep `eval/` apart. **Not tested:** upload time, and whether Free Edition can store and process the result. If it cannot, stay at a smaller step.

### Before anything larger
1. Compute the plan once. 2. Add size presets (past cases, alerts and laundering share cannot yet be set from the command line). 3. Move the checks to Spark SQL. 4. Measure S1 (200,000 payments) and repeat the estimate. Each size needs your approval.

## 8. Limitations and improvements
**Phase 2 requirements not met yet**
- Not run in Databricks. No PySpark or Spark SQL code has been written. Free Edition compatibility is **not shown**.
- No catalog, volume or table created, so the right to create a catalog is still unproven.
- Blocking other software accounts from the answer key cannot be tested until Phase 3.

**Planned in the roadmap, not built**
- No deliberately broken records. The roadmap listed them for Phase 2, to test how Bronze and Silver set bad rows aside. The pilot data is clean. Add them, as a separate option that is off by default, before Phase 3.

**The data**
- Thin: about 10 payments per customer in six months. No account balances, so money is not conserved. Behaviour is much simpler than real life.
- Far more planted activity than reality (24 laundering stories among 1,000 customers).
- A customer is in at most one story; a story stays inside one batch; each typology has 2 variants.
- **Remaining clues a detector could use unfairly:** planted customers have more payments (ranking score for laundering 0.70); 36% of laundering customers are companies against 20% of all; nothing is planted in the first 90 days; planted payments are slightly less often at night (about 9% against 12%) and are never rejected or reversed.
- Look-alikes and laundering were designed together, so rules may separate them more cleanly than in real life.
- Several stories are no longer recognised when their accounts' normal payments are included (section 6).
- No account is dormant or closed, every customer is an adult, and companies without employees pay no wages. These are promises about this synthetic data, kept apart from the future Silver rules, because real data can break them and some of those cases are warning signs.

**The code**
- The checker uses SQLite as a stand-in for the future Silver step; protected values use a plain fingerprint there, not a keyed one.
- Repeatability was shown on this computer with Python 3.11. Another Python version or operating system is untested.
- About 270 lines are longer than the project's 100-character rule, mostly text and queries. Older code has such lines too; the automatic checks do not enforce it.
- The new tests have not run on GitHub.
- The check confirms files match their receipts. That catches mistakes, not someone who edits both.
- Two copies writing one folder are not prevented: the second normally stops with a message. Run one at a time.

## 9. Beginner-friendly explanation
We built a **pretend bank**. A program invents customers, accounts and payments. Most behave normally. A few act out money-laundering stories. For each of those, five innocent people do something that looks similar, so a detector cannot just say "lots of cash means guilty".

The program writes in **batches**, like packing 4 boxes. After packing a box it writes a receipt. If the power fails, it checks the receipts and packs only what is missing.

A second program is the **inspector**. It checks that nothing is broken, that the answer sheet is hidden away, that each story really happens in the data, and that there is no easy way to cheat. Testing the inspector by deliberately breaking things showed it had gaps, which were fixed.

## 10. Explaining this phase in an interview
Say only what you understand and what you did; be open that an AI coding assistant wrote the code with you.
- **What:** "A seeded, restartable synthetic data generator for 12 laundering typologies, with innocent look-alikes and a separate answer key."
- **Restart:** "Each batch depends only on settings, code and its number. A receipt written last tells a restart what is finished."
- **Leakage:** "My old data gave the answers away, so I tested for shortcuts. Customer-level tests passed while single payments still leaked through time of day and currency. I only saw it when I looked at that level too."
- **Testing the tests:** "All checks passed, then damaging the data showed the checker accepted a shell company with 50 employees."
- **Many seeds:** "One seed worked; others crashed. One good run is weak evidence."
- **Honesty:** "It has run only on a laptop. The full-size figures are estimates, and Databricks is not measured."

Likely follow-ups: Why not let Spark generate it? (Stories with several steps are easier to write and test in plain Python; Spark can later run independent batches, untested.) How do you know the data is realistic? (I do not; it is designed, not learned from real data.)

## 11. Independent review (2026-11-26)
Questions the build's own checks had not asked. No new features were added.

| Question | Verdict |
|---|---|
| 1. Every Phase 2 requirement met? | **No.** PySpark/Spark SQL, supported workspace storage, running and measuring in Databricks are not done (owner asked to stop first). "Avoid loading all records into memory" holds for the generator, **not** for the checker. The rest is met on this computer |
| 2. Does the code work? | Yes on this computer, after the fixes below. Runs with all network connections blocked |
| 3. Unfinished or placeholder parts? | A search found no placeholder markers |
| 4. Database changes correct? | No table was created, changed or deleted in any connected system. The review did not connect to them (the owner had asked to stop before Databricks), so their present state was **not re-read** |
| 5. Tests meaningful and passing? | 743 pass. They were weaker than they looked: see planted bugs below |
| 6. Security and performance? | No passwords or keys in files that could be committed; no connector library used. Answer key is local and ignored by git. The checker will not scale. The repository is public: review before any push |
| 7. Documents match the code? | Flow guide names and counts matched; the "144 of 144" wording overstated the evidence and is now qualified |

### Found and fixed
| # | Found | Fix and proof |
|---|---|---|
| 1 | 33 people joined the bank under 18; 12 company owners were under 18 | Birth dates and ownership start dates corrected: 0 of each |
| 2 | 211 payments on accounts marked dormant; 33 wage payments from companies with no employees | All accounts active; such companies pay no wages: 0 of each |
| 3 | **The checker accepted an edited or added input file and still showed the original fingerprint** | It now verifies every file against its receipt and refuses (tested: edited, added, removed) |
| 4 | Too few payments, a damaged settings file, an output path that is a file, or two copies at once ended in a crash | Each now gives a plain message |
| 5 | Checks crashed or assumed too much when given all of an account's payments | Guards added |
| 6 | "144 of 144" was judged only on hand-listed payments | The whole-account view is now in every report |
| 7 | Tests missed 4 of 15 planted bugs | 3 now caught. The 4th (laundering picks first) changes nothing: picks are random draws. Two bugs undoing review fixes are also caught |
| 8 | While fixing: two new report fields were in the wrong order | 3 existing tests caught it |
| 9 | While fixing: I first put the four new data rules among the future Silver rules, which would have thrown away real warning signs | Moved to a separate synthetic-data group |

Observed and not a defect: 181 salary-type payments go to students and retired people (possible in real life; the data has no unemployed customers); 25 customers have no payment (quiet customers are intended).

### Validation outputs after the fixes
```text
quality rules: 399/399 passed
answer-key separation: 4/4 passed
scenarios matching the answer key: 144/144
shortcut tests outside limits: 1/35
dataset fingerprint bd91b055ffd131c7 (restarted run identical)
743 passed, 1 warning
ruff check . : All checks passed!
```
