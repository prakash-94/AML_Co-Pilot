# Stage 6C-2 step 6: late-arriving transactions

Date: 2026-12-07. Everything ran on this computer. Nothing ran in Databricks, no cloud resource was touched, no sealed seed,
held-out content or sealed answer key was read, and no agent was started. Decision record: D-152; challenges C-080, C-081.

**State: built and tested; waiting for the owner's approval before step 7.** The full-suite result is in `TEST_BASELINE.md`
(row "6"). Step 5's open failures are unchanged and carried into step 7.

## Tests

Full suite on a clean copy of commit `90d90d5`: **2,068 passed, 0 failed, 0 skipped, 1 third-party warning**, 27 min 47 s.
37 new tests, none removed. Both Ruff checks clean. Pinned DM1 fingerprints unchanged.

## What was built (c6 only; the first generator is unchanged)

| Item | How |
|---|---|
| Recorded date (`posted_ts`) | about 85% same day, 12% 1 to 3 days, 3% 4 to 15 days; weekend and holiday events delayed twice as often; late records fall on business days |
| Two slow outside feeds | about 2% of outside parties; their payments are always 2 to 5 days late |
| Cut-off | the last day of the period. A part's ordinary files hold what the bank had recorded by then |
| Later release | payments not yet recorded at the cut-off, and the crypto records that point at them, in separate `late-0000.parquet` files, released after the parts |
| Backfill | a feed connected late sends up to 60 days of incoming payments at once, recorded the day after the cut-off |
| Answer key | `arrived_late` and `late_days` for every scenario payment |
| Checker | five new rules (mixture, the 15-day limit, the 60-day limit, reversals, late flags) |

Code: `generator/posting.py` (new), `activity.py`, `population.py`, `batches.py`, `writer.py`, `storage.py`,
`bronze/release.py`, `quality/c6.py`.

## The owner's choice of design

The specification says a late payment "appears in a later release", but a part is a group of customers covering the whole
period, not a slice of time. The owner chose the **cut-off release**: ordinary late payments carry a later recorded date and
are processed by it; only what was not recorded by the cut-off, with the feed catch-up, is a separate later release.

## Complete development datasets

| | A (seed 61000001) | B (seed 62000001) |
|---|---|---|
| Dataset fingerprint | `045e522e872b018a` | `df44b192aa7ff3d6` |
| Checker: data rules; hint tests; separation | 467 of 467; 36 of 36; 4 of 4 | 467 of 467; 36 of 36; 4 of 4 |
| Same day / 1-3 / 4-15 days (target 85 / 12 / 3, within 3) | 84.84 / 12.06 / 3.10 % | 85.16 / 11.87 / 2.98 % |
| Rows in late files: payments / crypto records | 728 / 6 | 720 / 4 |
| Feed catch-up payments (1 to 60 days late) | 299 | 290 |
| Share delayed: scenario against other payments | 15.39 / 15.23 % | 14.83 / 14.91 % |

A repeat build of A gave the same fingerprint. The datasets are in `local_data/step6_c6_a` and `_b` (not in git, not locked,
for checking only). The step 5 datasets are untouched.

**Compared file by file with the step 5 datasets**, the only differences are: recorded dates of 70,252 (A) and 68,979 (B)
payments, the bank code of 164 outside parties (the feeds), and the late flags. Every amount, date of event, story,
customer and account is the same, so the step 5 statistics still hold.

## Earlier parts are never rewritten

Adding a second part leaves every file of the first, late files included, byte for byte the same. Publishing a late release
changes no earlier release list. Loading it into Bronze and Silver (local stand-in) adds rows and changes none already
loaded; afterwards nothing is in quarantine and every Silver check passes.

## Not done and limits

- **Time of day and week** (salaries at month end, rent at month start, business-hours cash, fewer weekend payments),
  listed in specification 7.3, is not in step 6's list and is not built. Events still fall on all days alike.
- The specification's 7.2 items on start days (scenarios from day 30, about 10% still running at the end) are not built.
- Late processing in detection (re-judging findings, backfill promotion) is stage 6C-5 work (corrected 2026-12-08; this said 6C-8); Gold and detection have not
  run on c6 data.
- The slow-feed share of payments (about 1.2%) was measured and taken out of the ordinary draws so the whole keeps the
  mixture; it is a setting of the made-up bank, not a fact about real banks.
- Where no business day exists inside a delay band (after 31 December), the record falls on a closed day.

## Carried into step 7 (unchanged by this step)

1. Pooled payments per customer: **failing** (mean about +28% and +29% against ±10%).
2. Online sessions: 13-14% of scenario payments against 31% of others.
3. Wallets and companies used by stories but by no ordinary customer.
4. Formal statistical validation, confidence intervals and amount-distribution checks.
5. Commodity price history (now assigned to step 7 in the roadmap).
