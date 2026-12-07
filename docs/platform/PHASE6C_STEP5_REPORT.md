# Stage 6C-2 step 5: report after remediation

Date: 2026-12-07. Everything ran on this computer. Nothing ran in Databricks, no sealed seed or held-out content was read,
and no agent was started. Decision records: D-150 (the build) and D-151 (the remediation); challenges C-074 to C-079.

**State: the checker passes both complete development datasets; one statistical requirement fails and is open (pooled
payments per customer). Step 6 not started. Waiting for the owner's acceptance; step 5 is not accepted yet.**

## Tests and baselines

- Full suite on a clean copy of commit `e5ef4b2`: **2,031 passed, 0 failed, 0 skipped, 1 third-party warning**, 26 min 4 s.
- The first run, on `4583b47`, had 1 failure (2,030 passed): a guard test not rerun after a late change (C-079). Only that
  test changed between the two commits.
- Both Ruff checks clean.
- DM1: pinned pilot and half-size fingerprints, the four recipe hashes, the view hash and the baseline id list unchanged;
  the half-size set was made again and matched (`c8379cde4ab99e9a`).
- Identifier privacy tests pass, including the one on identifiers the generator itself made (Bronze to Silver).
- Both complete datasets were made by the committed generator code (code fingerprint `19be3a531d09e35d`).

## What step 5 built

| Item the owner asked for | Where |
|---|---|
| Templates inside the batch generator, all 12 typologies | `generator/c6/plan.py`, `plant.py`, `generator/batches.py` |
| Continuous onboarding; new-account timing | `generator/population.py` (c6 only), `plan.py` |
| Company registration numbers; aliases and list identifiers | `reference.py`, `interpreter.py`, `batches.py` |
| `scenario_template` and `scenario_link` records (evaluation only) | `plant.py`, `signature.py` |
| Controlled sharing; related customers kept apart | `generator/c6/sharing.py`, `quality/sharing.py` |
| Referential-integrity checks | `quality/` (c6 loaded under DM2, plus `quality/c6.py`) |

## The owner's items

| Item | Result |
|---|---|
| A. Whole-dollar scenario amounts (answer leak, C-077) | Fixed |
| B. Pooled payments per customer | **FAILS**, open for step 7; no limit, volume or population changed |
| C. Look-alikes per laundering story | c6 now expects the approved 2; the first generator still expects 5 |
| Related customers in different stories (C-078, found on whole datasets) | Fixed, the owner's choice: keep them apart |

## Complete development datasets

| | 6C-A seed 61000001 | 6C-B seed 62000001 |
|---|---|---|
| Customers; rows written | 6,000; 582,940 | 6,000; 580,698 |
| Dataset fingerprint | `aac16dff02d74b8b` | `b6f725c32dfd413a` |
| Checker: data rules | 462 of 462 | 462 of 462 |
| Answer-key separation | 4 of 4 | 4 of 4 |
| Hint tests outside limits | 0 of 36 | 0 of 36 |
| Scenarios without customers | 0 of 720 | 0 of 720 |
| Customers in stories | 892 | 896 |
| Planned links (scenarios, at most 72) | 31 (62) | 27 (54) |
| Entities shared across typologies: intentional / ordinary / incidental (k = 3 and k = 5 alike) | 31 / 303 / 0 | 27 / 293 / 0 |
| Connected customer groups with two or more story members / of mixed typology | 35 / 0 | 34 / 0 |
| New accounts at story start, days | 3 to 58 | 3 to 59 |

A repeat build of 6C-A gave the same fingerprint. The two datasets are in `local_data/step5_final_c6_a` and `_b` (not in
git, not locked). They are for checking only; they are not the 6C-A and 6C-B of a later step.

The checker's line "scenarios matching the answer key: 0/0" is expected: the first generator's evidence rules are not used
for c6, whose stories are checked against their templates as they are written.

## Related customers

"Connected" means any chain of: a shared phone or computer, network address, account, street address, owner or parent
company, or one customer owning another's company. All connected customers who play stories play the same typology. No
relationship was removed or changed. The checker reads the ties from the data itself, with its own code.

Capacity: both development datasets place everything on the first seeded draw. The small dry run needs its third draw (the
first leaves two trade stories without a trading company). Compared with before the change, 640 (A) and 662 (B) of 720
scenarios have other customers; every scenario keeps its typology and template.

## Clues a detector could use

Area under the curve of one yes-or-no clue (0.50 says nothing; D-146's limit is 0.60). Whole population; the grouped
20-split test of D-146 is step 7.

| Clue | A: scenario vs ordinary / laundering vs look-alike | B |
|---|---|---|
| Customer is a company | 0.571 / 0.520 | 0.570 / 0.522 |
| Customer has a relative | 0.516 / 0.526 | 0.505 / 0.502 |

Payments in the monitored year, scenario against other:

| | A | B |
|---|---|---|
| No cents | 7.99% / 6.51% | 8.03% / 6.62% |
| Whole hundreds | 0.83% / 0.59% | 0.62% / 0.56% |
| Between midnight and 6 am | 8.2% / 11.6% | 8.3% / 11.4% |
| With an online session | **13.3% / 31.3%** | **14.1% / 31.1%** |
| Not completed | 0.0% / 1.4% | 0.0% / 1.3% |

Used by no ordinary customer, of all such entities stories use: wallets **105 of 196** (A), 101 of 192 (B); companies made
for a story **33 of 33**; outside parties 8 of 1,612 (A); devices 5 of 501 (A).

The online-session gap, the wallets and the companies are **not explained or fixed**; they are for step 7.

## B. Payments per customer (open failure)

Scenario customers against ordinary ones, whole file, with 95% bootstrap intervals (2,000 resamples of customers). The
percentages are how much higher the scenario customers' value is. **PASS**: the whole interval is inside the limit;
**FAIL**: the whole interval is outside; **INCONCLUSIVE**: it crosses. This way of reading the interval is Claude's: D-146
asks for the ranges but does not say it.

| Pooled | Limit | A | B |
|---|---|---|---|
| Mean | 10% | +27.6% [+17.4, +38.3] **FAIL** | +29.3% [+19.3, +40.7] **FAIL** |
| Median | 10% | +28.8% [+20.7, +38.7] **FAIL** | +30.0% [+22.0, +41.0] **FAIL** |
| 90th percentile | 15% | +22.0% [+7.6, +31.0] inconclusive | +25.4% [+12.1, +35.7] inconclusive |
| 99th percentile | 25% | +11.3% [-8.8, +71.9] inconclusive | +20.8% [+4.9, +53.0] inconclusive |

| By customer type | Mean | Median | 90th | 99th |
|---|---|---|---|---|
| Individuals, A | +11.8% inconclusive | +21.1% **fail** | +4.2% inconclusive | -14.2% pass |
| Individuals, B | +11.3% inconclusive | +23.7% **fail** | +7.0% inconclusive | +0.4% inconclusive |
| Companies, A | +17.1% inconclusive | +17.9% inconclusive | +5.4% inconclusive | +35.0% inconclusive |
| Companies, B | +23.9% inconclusive | +21.1% inconclusive | +31.6% inconclusive | +17.6% inconclusive |

Without the stories' own payments the pooled mean still differs by +16.9% (A) and +18.7% (B): who is chosen matters as much
as what the stories add.

## The invoice rule

The first generator's data are judged by exactly the 35 pipeline queries they had before step 5 (compared programmatically).
c6 data (DM2) use one replacement query that also accepts an invoice settled between two bank customers who are both on it.

## Limits

- Price history (a DM2 table) is empty and no step owns it. Late arrival is step 6.
- All planned links are shared outside parties; no story pair could share a company, device or wallet.
- The confidence intervals come from a one-off script, not yet from the checker; the formal check is step 7, as is the
  amount-distribution check.
- Gold and detection have not run on c6 data. Past cases fall on days 35 to 60 of the history.
