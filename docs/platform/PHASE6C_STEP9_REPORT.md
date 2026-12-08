# Stage 6C-2 step 9: practice run, measurements and Gold compatibility

2026-12-08. Local only, on the SQLite stand-in. Practice data only (the dry-run recipe, seed 60000001). No sealed data,
held-out template or writer or reviewer session; nothing in Databricks; nothing scored; **no Gold or detection code
changed**. Decision D-156, challenges C-087 and C-088.

Repeatable: `python -m aml_platform.dryrun --out <new folder> [--payments 10000] [--lock]`, and
`python -m aml_platform.dryrun compare <folder> <folder>`.

## The short answer

- The whole chain runs on the new data: make, check, Bronze, Silver, Gold, detection.
- Gold's own checks and its second calculator **agree** on the new data. Late payments do not rewrite past days.
- Gold is **not ready for a trade evaluation** (it ignores the dated prices), and its Databricks job steps refuse the new data.
- Two runs of the same size give **identical** data, tables and findings.

## What was run

500 customers, 108 scenarios (each development template once), at 5,000 and 10,000 payments, and 10,000 a second time.
10,000 is the size of the pilot, and the program refuses anything larger.

## Measurements

Seconds on this computer. They are stand-in timings and say nothing about Databricks.

| Stage | 5,000 | 10,000 |
|---|---|---|
| Make the data | 2.3 | 2.5 |
| Data checker | 1.8 | 2.9 |
| Statistics | 2.7 | 2.7 |
| Bronze and Silver | 64.0 | 125.7 |
| Silver value checks | 24.6 | 49.1 |
| Gold build (one) | 8.2 | 15.6 |
| Gold checks, second calculator, past-day proof | 4.9 | 8.1 |
| Detection, both paths | 2.5 | 4.1 |
| **Whole run** (with repeats and extra builds) | **126** | **235** |
| Peak memory | 394 MB | 487 MB |

Gold at 10,000: 18 tables, 216,839 rows; the stand-in file is 86 MB.

**Full development size (363,000 payments, 6,000 customers):** making one took about 50 seconds (measured in step 7).
Loading it through Bronze, Silver and Gold is **not measured yet**.

## Capacity (practice answer key, counts only)

| Figure | Value |
|---|---|
| Scenarios | 108, of which 11 still running at the end |
| Customers used | 142 of 500 (1.3 per scenario) |
| Payments used | 851, 7.9 per scenario, 8.5% of the budget |

## Acceptance checks of the specification (section 10), on the 10,000 run

| Check | Result |
|---|---|
| Data checker | 474 of 474 rules; 4 of 4 answer-key separation. At 5,000 one rule fails (too few ordinary users of some outside parties, C-083) |
| Hint tests | 34 of 36 inside limits. The two outside are not enforced below 10,000 customers: declared company volume, and look-alikes per laundering story (the dry run holds each template once) |
| Counts (20 and 40 per typology) | Not applicable: the dry run holds each template once |
| Independence, ownership, trade and crypto links, late arrival, answer key | Covered by the checker's rules, which pass |
| Fairness (laundering and look-alikes from the same pool) | **No automated check exists** |
| Clues | Payment margin **fails** at the median (+45% pooled, +60% individuals); clue tests pass. This size is too small to say anything about volumes; the development-size failure (+34%, +30%) stands |
| Reproducibility | Passed (below) |

## Reproducibility

| Test | Result |
|---|---|
| The same data made twice inside one run | Same fingerprint |
| Two complete runs of 10,000 | Same dataset; all **50 Silver and Gold tables** the same; same findings |
| Lock a copy, then damage one file | Locked from commit `2a3a730`; 0 problems, then 1 problem found, then 0 after restoring |
| Another computer, system or library version | **Not tested** |

The comparison ignores run ids and the times things were made. The token key is fixed for practice runs only.

## Gold compatibility

### Works

| What | Evidence |
|---|---|
| Builds all 18 tables; building again adds nothing | 10,000 run |
| Gold's 410 checks | 0 failed |
| The second calculator (plain Python) | 16 tables, 41,800 rows, 0 differences |
| The past-day proof (a day rebuilt without its future) | 3,524 rows, 0 differences at 5,000 and 10,000 |
| Late payments | In every shared row of the daily tables, **0 changed** after the late release; only the earlier build's newest day is not repeated |
| Detection on that Gold | Slow path: 113 findings, 249 scores. Fast path: 9,947 decisions, median 0.09 ms; 194,559 facts equal Gold, 0 different. **Not scored** |

### Fails

| What | Detail |
|---|---|
| The past-day proof when the chosen day has no payment | At 2,000 payments **every row failed**: 31 May 2026 is a Sunday with nothing recorded, so the rebuild stops on the 29th. The same proof passes on days with payments: Gold's values are right, the proof's choice of day is not (C-088) |
| The Gold job step `gold2` | Status `SILVER_INCOMPLETE`: it needs the Silver job's own record, and its launcher expects the DM1 row totals |
| The Bronze job step `bronze1` | Refused: it is fixed to the DM1 recipe |

### Wrong for this data, though nothing fails

| What | Measured at 10,000 |
|---|---|
| Invoice prices are judged against one fixed range per goods type, not the range of the invoice's day | Ordinary invoices: 2 of 41 judged differently. Scenario invoices: 3 of 20. Few invoices, so no rate can be read from this |
| Aliases, sanctions programmes and the dated prices are read by nothing in Gold | By its list of readable tables |

### Changes that would be required (none made)

| Change | When it is needed | Effect on DM1 |
|---|---|---|
| Gold trade values use the dated price range where there is one, as a **new feature version** | Before any trade-based evaluation | None if the new version is only used where dated prices exist |
| The past-day proof picks a month end that has a recorded payment | Before relying on the proof for c6 | None: DM1 month ends have payments |
| Bronze, Silver and Gold job steps learn a c6 dataset (recipe, data model, expected totals) | Before any Databricks run of c6 | DM1 entries stay as they are |

## A correction to my step 7 and 8 reports

I wrote that detection does not use the new identifiers. **That was wrong (C-087).** The **fast path** reads national
identity and company registration tokens to decide automatic blocks (policy SBP-1). What remains true: the **slow path**
that makes findings and scores uses neither identifiers nor aliases, and nothing uses aliases or programmes.

On this practice data the fast path **blocked 14 payments** of 2 parties with an identifier match. Both are in laundering
scenarios; no look-alike or ordinary party matched. Two parties are far too few to say that blocking is safe, and no real
payment is connected.

## Late data

14 payments were recorded after the period ended (13 late, 1 older than 30 days), touching 15 accounts; no finding named
one of them. Findings are **still not reassessed** after late data.

## Outstanding limitations

1. **Pooled payments per customer FAIL** the 10% limit.
2. **Gold's commodity-price comparison** must be updated before trade-based evaluation.
3. **New identifier and alias support in detection is incomplete** (see the correction above).
4. **Late-arrival reassessment is not implemented.**
5. **Signed-in connector isolation is not verified** (step 8).
6. The part that builds sealed data from held-out templates is not written and belongs to no step.
7. Nothing here ran on real Spark or Databricks, or at full development size.

## Tests

Full suite on a clean copy of commit `3e894f0`: **2,178 passed**, 0 failed, 0 skipped, 1 third-party warning; 12 new, none removed. The run before it failed one test (a missing description in the new program), fixed by that commit; the measurements above come from `2a3a730`, which differs from it only by that description. Both Ruff commands pass. Both DM1 fingerprints match their pins. The generator, Bronze, Silver, Gold, detection, checker and held-out code are unchanged since step 8.
