# Stage 6C-2 step 5: completion report

Date: 2026-12-06. **State: built and tested, NOT complete** (see "Not met"). Everything ran on this computer. No development
dataset (`c6-dev`) was written to disk; the small dry-run dataset was written to temporary folders for checking. Nothing ran in
Databricks, no sealed seed or held-out content was read, and no agent was started. Decision record: D-150 (C-074 to C-077).

## Tests

Full suite on a clean copy of commit `90665ee`: 2,012 passed, 0 failed, 0 skipped, 1 third-party warning, 55 min 3 s. Both Ruff
checks clean. Pinned DM1 fingerprints and hashes unchanged. Details: `TEST_BASELINE.md`.

## What was built

| Item the owner asked for | Where | State |
|---|---|---|
| Templates inside the batch generator, all 12 typologies | `generator/c6/plan.py`, `plant.py`, `generator/batches.py` | Built, tested |
| Interconnected activity | the 108 templates, through the existing ledger | Built, every promise checked as written |
| Continuous onboarding | `generator/population.py` (c6 only) | Built, tested |
| New-account timing | `plan.py` | Built, tested |
| Company registration numbers | `reference.py`, `batches.py` | Built |
| Aliases and list identifiers | `reference.py`, `interpreter.py` | Built |
| `scenario_template` and `scenario_link` records | `plant.py`, `signature.py` | Built, evaluation only |
| Controlled cross-typology sharing | `generator/c6/sharing.py`, `quality/sharing.py` | Built, audited |
| Referential-integrity checks | `quality/` (c6 loaded under DM2, plus c6 rules) | Built, dry run passes |
| Deterministic assignment | `plan.py` | Built, tested |

## Measured (development seeds 61000001 and 62000001)

| Check | Seed 61000001 | Seed 62000001 |
|---|---|---|
| Scenarios placed, of 720 | 720 | 720 |
| Customers used, of 6,000 | 894 | 899 |
| Customer type alone, scenario against ordinary (limit 0.60) | 0.572 | 0.572 |
| Customer type alone, laundering against look-alike | 0.515 | 0.517 |
| Planned links (scenarios involved, at most 72) | 29 (58) | 25 (50) |

The two customer-type figures count the whole population. The grouped test with 20 splits of D-146 is step 7.

Other measurements:

- New accounts are 3 to 59 days old at their story's start (before this step: typically 122 to 210 days).
- 16.7% of customers join during the 365 monitored days.
- Sharing, six batches of seed 61000001: 94 entities shared across typologies; 8 intentional, 86 ordinary, 0 incidental at
  k = 3 and at k = 5. In the small dry run, k = 5 shows 3 incidental (its activity is thin).

## Not met

**1. Scenario payments are mostly whole dollar amounts (C-077): an answer leak.** In the monitored period, four batches of
seed 61000001: 58.9% of 915 scenario payments have no cents, against 6.4% of 42,081 other payments. Cause: the interpreter
draws whole numbers from whole-number ranges. Proposed fix (not made): draw cents the way ordinary payments are drawn, and add
a test that holds the two shares close.

**2. The older hint test "look-alikes per laundering story" fails.** It asks for at least 5 look-alikes per laundering story
(the first generator's rule); the approved 6C plan has 2 (40 against 20), and the dry run 1.25. It is informational below
10,000 customers and would block above. The rule was not changed; it needs the owner's decision.

**3. Pooled payments per customer (limit 10%, D-146).** One part of seed 61000001, scenario customers against ordinary ones:

| Group | Mean | Median | 90th | 99th |
|---|---|---|---|---|
| Pooled | +23% | +34% | +17% | +33% |
| Individuals | +4% | +17% | -6% | -11% |
| Companies | +28% | +41% | +17% | +8% |
| Pooled, without the stories' own payments | +11% | +15% | +11% | +20% |

Why: companies are about twice as active as individuals and are 25% of scenario customers against 10% of ordinary ones;
the scenario companies are the busy kinds (cash businesses and traders); the stories add their own payments on top. No
volume or margin was changed. Confidence intervals come in step 7.

## Other single-payment clues (information, for step 7)

Same four batches, scenario payments against other payments: with an online session 12.0% against 31.9%; made between midnight
and 6 am 9.2% against 11.4%; not completed 0.0% against 1.3%.

## Limits and open points

- Not done in step 5 from the owner's payment decision: bootstrap confidence intervals and the amount-distribution check (step 7).
- All planned links turned out to be shared outside parties: no story pair could share a company, device or wallet.
- Gold and detection have not run on c6 data.
- Price history (a DM2 table) is still empty: it was not in step 5's list and no step owns it yet.
- Late arrival is step 6; the posting delays are still almost all same-day.
- Scenario-made wallets and parent companies are often used by no ordinary customer (22 of 46 wallets in six batches): a
  possible clue, to be measured in step 7.
- Past cases still fall on days 35 to 60 of the 180-day history.
- The small dry run (`c6-dry`) has about 10 payments per customer over 545 days; it cannot say anything about volumes.
- Whole development datasets (about 363,000 payments each) were generated only in memory, batch by batch; the checker has not
  run on a whole one. Writing one needs the owner's approval, and the checker holds all data in memory.
