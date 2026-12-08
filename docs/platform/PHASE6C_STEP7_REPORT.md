# Stage 6C-2 step 7: statistical validation, bank calendar, price history, pipeline assessment

2026-12-07. Local only. Nothing ran in Databricks; no sealed data, seed or held-out template was read; no agent was started.
Decision: D-153. Challenges: C-082 to C-084.

## The short answer

- **One margin still fails.** Customers in stories make about 30% more payments than other customers (the limit is 10%). The
  owner chose to report this as failed rather than change the limit or the ordinary activity.
- **The clue test passes.** Nothing that is not behaviour (customer type, id formats, row order) tells story customers apart
  (highest 0.57 against a limit of 0.60).
- **A leak this step itself created was found and fixed** before anything was committed (C-082).
- **Gold and detection are not ready for c6 data** (see PHASE6C_C6_PIPELINE_ASSESSMENT.md).

## What was measured, and how

Two development datasets of 6,000 customers (`local_data/step7_c6_a`, seed 61000001; `step7_c6_b`, seed 62000001), three
parts each. `python -m aml_platform.quality.validation --data <folder>` prints every figure below. It is separate from the data
checker, so a failed statistic does not stop the data from being used; it is reported.

Verdicts (my reading of D-146): **PASS** when the whole 95% range is inside the limit, **FAIL** when the whole range is outside,
**INCONCLUSIVE** otherwise. A "range" (95% confidence interval) is where the true figure very likely lies.

| Check on the data checker | A | B |
|---|---|---|
| Quality rules | 474 of 474 | 474 of 474 |
| Answer-key separation | 4 of 4 | 4 of 4 |
| Shortcut tests outside limits | 0 of 36 | 0 of 36 |
| Dataset fingerprint | `3b5794b5a8dfc8bf` | `cbc9479d3877b420` |
| Stories / still running at the end | 720 / 72 | 720 / 72 |

A second build of A from the same code gave the same fingerprint (the data can be reproduced exactly).

## A1-A3. Payments per customer: story customers against everyone else

| Figure (limit) | A | Verdict | B | Verdict |
|---|---|---|---|---|
| Mean (10%) | +34.1% (22.9 to 46.6) | **FAIL** | +29.7% (18.3 to 42.1) | **FAIL** |
| Median (10%) | +34.6% (22.0 to 44.7) | **FAIL** | +30.0% (19.5 to 39.0) | **FAIL** |
| 90th percentile (15%) | +26.2% (13.1 to 42.7) | INCONCLUSIVE | +15.2% (3.7 to 25.0) | INCONCLUSIVE |
| 99th percentile (25%) | +51.8% (5.1 to 118.5) | INCONCLUSIVE | +49.9% (8.8 to 75.3) | INCONCLUSIVE |

**Why it fails** (unchanged from the step 5 diagnosis):

1. Stories need companies far more often (25% of story customers against 10% of others), and companies pay about twice as often.
2. The story's own payments are added on top (about 6 per story customer).

Within one customer type the gap is smaller but still over the limit for the median of people (+21.6% in both, FAIL).

**Why A is higher than in step 6** (+27.6% then): every customer has the same ordinary activity as in step 6 (checked customer
by customer: the calendar moves payments, it never adds or removes any). Only the choice of story customers changed, and this
draw picked busier ones. B is almost as before (+29.3% then).

## A4. Online sessions

13% of story payments have an online session against 31% of others. Given the **kinds** of payment stories use, ordinary
payments would show 13.4% (A) and 12.9% (B). The whole difference comes from the mix of kinds, which is behaviour. Not changed.

## A5. Wallets and companies only stories use

- **Wallets (a real artefact, mostly fixed).** Before: the wallets stories gave to customers were never used for anything else.
  Now a story uses the customer's own wallet, and ordinary crypto payments may use any of a customer's wallets. **Remaining:**
  13 of 86 (A) and 12 of 85 (B) customer wallets that stories use still have no ordinary event, against about 6% of customer
  wallets with no event at all. A weak clue stays.
- **Wallets with no customer:** no difference from ordinary ones.
- **Companies (not a clue):** 33 companies named by stories have no customer, payment or invoice, and so do 173 (A) and 169 (B)
  ordinary ones.

## A6. Amounts

Whole-dollar amounts: 7.4% against 6.4% (A), 7.7% against 6.6% (B). Amounts **by payment type differ**, as laundering moves
more money: for example story wires have a median of about 23,000-24,000 against about 7,000, and 60% of story internal
transfers are above the ordinary 99th percentile. Story card payments are much smaller than ordinary ones (median about 34
against 204). These are behaviour of the templates and are not judged against any limit.

## A7. Other possible leaks

| Clue test (limit 0.60; 0.50 means no information) | A | B |
|---|---|---|
| Customer type | 0.572 PASS | 0.567 PASS |
| Customer id format, account id format | 0.500 PASS | 0.500 PASS |
| Row position, id number order | at most 0.503 PASS | at most 0.494 PASS |
| All together | 0.570 PASS | 0.556 PASS |
| Laundering against look-alike, all together | 0.519 PASS | 0.525 PASS |

Customer type is the closest to its limit. No answer-key value (story id, template code, signature, set name, version) appears in
any input file (new checker rule).

**Timing, type by type.** Cash deposits are inside business hours for everyone (0% outside, stories included). Story wires fall on
closed days as often as ordinary ones (4-5%). **Remaining differences:** story ACH payments fall on closed days more often (6-8%
against 3%, because salaries and bills, which are ordinary, are scheduled on working days); story wires and ACH are a little
more often in daytime; the 27-28 story crypto cash-outs are more often in the evening (about 32% against 11-12%). Each is a weak
clue on its own (0.50 to 0.60 per payment).

## B. The bank's calendar (c6 only)

Salaries from day 24 of the month, bills on days 1 to 10, payroll near the month's end, bank transfers and cheques mostly on
working days, cash deposits from 9 am to 5 pm, some personal ACH and card payments in the evening. Stories follow the same
rules. A day only moves forward, steps that come "after" count from the real day, and money never leaves an account before it
arrived when the story had it arrive first.

**Story dates.** About one story in ten is still running when the data ends (owner's choice; no early starts). What would happen
after the last day is not there. They are marked in the answer key only (`scenario_template.unfinished`).

## C. Commodity price history

One range per goods type and month (144 rows), made up and labelled synthetic, with a slow drift and one or two sudden moves.
Trade invoices, ordinary and story, are priced from the range of their own day. Checker rules: every invoice date has exactly one
range, ranges never overlap, ordinary invoices are near their range.

## D. Gold, detection and late data

See PHASE6C_C6_PIPELINE_ASSESSMENT.md. In short: the Gold calculations run on c6 data but compare prices with the old fixed
ranges (must be fixed before any trade score), the Gold job step refuses c6, and **reassessment of findings after late data is
designed there and not implemented**.

## Changes to checks and tests you should know about

| Change | Why |
|---|---|
| A template's `span_days` promise is measured on the days the template designed, not the days after the calendar moved them | A payment designed for a Saturday now happens on Monday; one story's length read 14 days against a promise of 15 to 24 |
| The small dry run has 10,000 payments instead of 5,000 | With 5,000 a few outside parties had too few ordinary users and the sharing rule failed. The loading tests keep 5,000 to stay quick |
| The test "every story fits inside the year" no longer applies to unfinished stories, which are checked separately | They are meant not to fit |
| Tests that expected an empty price history now expect rows | It is filled in this step |

## Not done and limits

- The pooled payment margin **fails**; the p90 and p99 margins are inconclusive at this size.
- Statistics were measured on two development datasets. They say nothing about the sealed datasets, which do not exist yet.
- Synthetic data: none of this is evidence about real banks.
- Gold, detection and scoring have not been adapted to c6.

## Tests

Full suite on a clean copy of commit `a6e2d82`: **2,108 passed**, 0 failed, 0 skipped, 1 third-party warning; 40 new, none removed. Both Ruff commands pass. The DM1 fingerprints match their pins.
