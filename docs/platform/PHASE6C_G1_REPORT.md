# Stage 6C gate G1 report: foundations (step 6C-1)

Date: 2026-12-06. Branch: `production-hardening`. Nothing was generated, nothing ran in Databricks, nothing was deployed, `main` was not touched. This report is the evidence the roadmap asks for at gate G1. It waits for your review before step 6C-2.

## In plain words

Before any new data or rules, the safe ground was laid: a way to add tables and columns that can be checked and undone, a strict definition of what a finding must contain, a record of how far daily processing has got, a small hand-made world whose right answers are known, a vault for the secret sealed seeds, and one safety correction you asked for: a name can never block a payment.

## What was done, against the roadmap's list

| Roadmap item | Done | Where |
|---|---|---|
| Versioned migrations | Yes. Ordered, checksummed, applied once, only the last rolled back, history never edited. Two migrations: M001 (finding contract) and M002 (processing state, late arrivals, backfills, daily data quality) | `aml_platform/migrations/`, D-141 |
| Finding contract | Yes. A finding must name a primary subject, customers or accounts, cited records recorded by the detection day, reasons (kind of evidence, bundle, strength, points counted and not counted, base facts), timestamps and, for shell companies, a relationship. An incomplete one is refused before anything is written | `detection/contract.py`, D-142 |
| Case candidates kept apart from investigations | Yes. The candidate table has no owner, review status or decision; detection never writes to the investigation-case tables (tests) | M001, D-142 |
| Processing state, late-arrival and backfill records | Yes. Append-only; the watermark moves only on success; a late payment is LATE or a BACKFILL, never dropped | `detection/processing.py`, M002 |
| Extended practice world | Yes. 9 hand-worked situations (below) | `detection/practice6c.py` |
| Check of the always-zero invoice features | Yes: absent data, not a defect; one latent weakness found (C-070) | D-142 |
| Existing tables unchanged | Yes. A hash of every row of every existing Gold table before and after the migrations is identical, and every old column is still in place | test |
| Frozen rules reproduce | Yes (below) | run |
| Name-based blocking replaced (moved forward from 6C-5) | Yes. Detector D5 | `detection/blocking.py`, D-143, `SANCTIONS_BLOCKING_POLICY.md` |
| Seed management | Yes. Vault outside the repository, sealed seeds never printed, hash commitments published | `aml_platform/vault.py`, `SEALED_COMMITMENTS.md`, D-140 |

## Evidence

**Frozen rules reproduce.** Detection (the frozen D3 and D4 rules) was run again with the new code on development datasets A and B and compared with the recorded runs:

| Dataset | Findings now | Recorded | Identical (rule, subject, window, score, detection day, payments) | Fast-path verdicts that changed | Fast path equals Gold |
|---|---|---|---|---|---|
| A | 711 | 711 | Yes | 29, all were name-based blocks, now holds or allowed | 2,243,126 facts, 0 different |
| B | 679 | 679 | Yes | 12, all were name-based blocks, now holds or allowed | 2,221,691 facts, 0 different |

**Migrations.** Nine tests: applying creates the new tables and columns once; a second apply does nothing; no existing Gold table changes by one row or column; a migration edited after it was applied is refused; only the last migration can be rolled back; a roll-back drops only its own tables and leaves the earlier migration and every old table untouched; the frozen rules find exactly the same before and after; the history only grows.

**Finding contract.** 21 tests: 13 ways to break the contract each refused with a reason in words; points not counted do not add to the confidence; a shell-company finding must cite a relationship; a complete finding writes subjects, evidence, relationships and reasons and reads back; an incomplete one writes nothing; the database itself refuses an unknown kind of evidence; a case candidate holds no human-decision column; detection never writes to the case tables.

**Practice world, checked by hand and against Gold.** The ring of three accounts (opened in one week, one shared device, three different payers each, 95% passed to one hub within a day): Gold gives money in 3,000, money out 2,850, three senders, one recipient, and each customer shares the device with two others, exactly as worked out by hand. Late payments: one recorded 3 days after it happened (LATE), one 44 days after (BACKFILL beyond the 30-day horizon), one reversed; found as expected. Ownership by chains: an owner holds 60% of one company through two chains, 100% of another and 40% of a third; two companies own each other (a circle); a company has 40% of its ownership unrecorded. Crypto: a chain through an unknown wallet, a mixing service and an exchange, with the delays worked out. Trade: an invoice priced 2.5 times the usual, 40% shipped, 80% paid by a company that is not the buyer five days before anything shipped; an overpaid invoice; a duplicate; one priced below its range. Gold already counts the overpaid, the above-range and the below-range invoices on these made-up rows.

**Blocking regression tests** (D-143): the block list and the engine refuse names, scores and plain ids; a name kind is refused as an identifier kind; a party is blocked only on the days its entry was in force; nothing that compares names appears in the blocking code; on the practice world a reordered, an exact and a close name never block, while an identifier match does (for a customer, a company and an outside party), a token of the wrong kind does not and an entry taken off the list does not.

**Seed vault.** Sealed seeds drawn at random into the vault (not read by me, not printed); commitments published; they cannot be replaced; they are handed out only after a pushed, unchanged freeze manifest; no earlier seed can be reused; nothing the vault prints holds a seed (tests, 6).

## Tests

1,688 tests collected, up from 1,631: 57 new (finding contract 21, practice world 8, processing 10, migrations 9, vault 6, detection blocking and tidying 3 net). The full run on a clean copy of commit `f8e57df` passed: 1,688 passed, 0 failed (20 min 45 s). The first full run had found two failures (four functions without a docstring, and three new files not listed as version-defining); both were fixed and the whole suite was run again. `ruff check` is clean.

## Problems and corrections found on the way

- **C-070:** the always-zero invoice features are absent data; Gold drops an invoice silently when the exchange-rate table has no row for its issue date. The 6C invoice reconciliation will treat dollars as rate 1 and flag a missing rate.
- The name-based block of stage 6B broke your rule. It was replaced now rather than in step 6C-5.
- The old tests for that block were replaced, with the reasons in D-143.

## What is not done (by design)

No generator change, no dataset, no Gold table beyond the migration tables (which hold no rows), no new rule, no independent agent started, no Databricks. The `watchlist_alias`, identifier, program, registration and price-history changes are step 6C-2.

## What I need from you

Review this report and approve step 6C-2. That step changes the data generator and the Bronze and Silver contracts (additive), writes the independent agent's workspace and instructions, and ends with a capacity dry-run. It generates no real dataset: you review the dry-run report at gate G2 before any of the four datasets is made.
