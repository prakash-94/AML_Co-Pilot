# Phase 4 plan: the Silver layer

**Status: Silver RAN in Databricks on 2026-12-03 UTC and passed (section 10), after one failed run (section 9). Independently reviewed on this computer (section 8.6). **The owner accepted Phase 4 on 2026-12-03** ("Accept Phase 4. Commit and push it to production-hardening."), with the missing Silver value check open. Gold is not authorized.**

## 1. What Silver is
A **table** is a grid of rows. **Bronze** keeps every value exactly as it arrived (text only). **Silver** decides what we can trust: correct types, one time zone, one currency for totals, no repeated rows, links that point to real rows, personal data hidden, and a **quarantine** for rows we cannot trust. A row is never silently dropped: it is either in a Silver table or in the quarantine, with a reason.

The Phase 1 design already defines Silver: 25 tables in `silver`, 3 in `silver_restricted` (`customer_pii`, `counterparty_pii`, `quarantine_record`), with types, CHECK rules, keys and links in `docs/design/model_spec.py`. This phase builds the pipeline that fills them.

## 2. Owner choices made on 2026-12-01
- Phase 3 is accepted, and is pushed to `production-hardening` (never `main`).
- The secret key for personal-data tokens lives in a Databricks secret. **Created on 2026-12-01** (scope `aml_platform`, key `token_key`): the owner found the command-line steps too hard, said "Yes, create the secret for me", and a one-off program did it with the sign-in already in `.env`. The key is made inside that program with a secure random generator and was never printed, saved or shown to anyone. The free workspace accepted it; that a job can read it is shown only by the Silver run, which checks first and stops before writing anything if the secret cannot be read.

## 3. Facts found while planning
- **Checked on the real 6,000-customer data** (read-only scan of all 25 feeds, 240,363 rows): 0 repeated keys, 0 empty required values, 0 empty or space-padded text, one timestamp format only (already UTC, ends in `Z`; 617 payments have no `posted_ts`, which the design allows), 4 currencies (USD 112,317 payments, GBP 2,689, CAD 2,684, EUR 2,310), `fx_rate` has all 720 = 180 days x 4 currencies, 0 broken links (all 49), and a child never points to a parent in a later part.
- So on the real data most transformations change nothing. Silver will report 0 rejected and 0 duplicates there: a true result, not a failure. The 7-day rate fallback, time-zone conversion and orphan retry are only exercised by the practice area and tests, and the report says so.
- The owner earlier said yes to "deliberately broken records, as an option that is off by default" (DECISION_LOG P2-D); it was never built. Building it would change the generator, which stops Databricks datasets accepting new parts. Silver uses a practice area of broken Bronze rows instead (same idea as `bronze_test`, D-093); the generator and Bronze are not touched.
- Silver columns the pipeline computes (`DERIVED_COLUMNS`): `event_date`, `amount_usd`, `fx_rate_date`, `session_date`, `is_current`, `address_token`, `case_origin`. Protected columns arrive raw (`national_id`, `email`, `phone_number`, `ip_address_text`, `conductor_id_number`, `bank_identifier`, `chain_tx_hash`, `wallet_address`, `registered_address`) and Silver replaces them with tokens.
- The table CHECK rules in `model_spec.py` are reused as the row-validity rules, so there is no second hand-written rule list.

## 4. How each requested item is met
| Requested | What Silver does |
|---|---|
| Schema validation | Bronze columns must match the model's raw columns (Bronze already blocks this). A row whose Bronze `ingestion_status` is not OK is counted and quarantined with a reason |
| Data type standardization | Text is converted to the model's types; a value that cannot be converted is quarantined (`TYPE_CAST`), never turned into a wrong value |
| Timestamp and timezone normalization | `Z` or `+hh:mm` accepted and converted to UTC; no zone at all is quarantined (`TIMESTAMP_NO_ZONE`), never guessed; dates come from the UTC value |
| Currency validation and normalization | Code trimmed and upper-cased, must be 3 letters with a rate; `amount_usd = amount x rate` from the rate of the event day, or the latest earlier day up to 7 days back (`fx_rate_date` records the day used; the 7 is a default the owner can change); no rate: the payment waits (`MISSING_PARENT:fx_rate`) and is looked at again each run, so a rate that arrives later still prices it |
| Deduplication | Same key and identical content: keep one, count it. Same key but different content: keep none, quarantine all versions (`DUPLICATE_KEY_CONFLICT`), because we cannot know which is right |
| Missing-value analysis | For every Silver column: how many are empty, against whether the design allows empty. Empty where not allowed: quarantine. Empty where allowed: reported only |
| Customer-account relationship validation | `account_holder` must point to a real account and customer. An account without a holder, or a customer without an account, is a **warning, not quarantine** (D-063: do not throw evidence away) |
| Counterparty relationship validation | A payment's counterparty, country, session and invoice must exist; a counterparty's business and country are checked |
| Invalid record detection | Every design CHECK rule of a table is a row rule with its own rule id and plain-language reason |
| PII masking | Names, birth date, street and postal code go only to `silver_restricted`. Open tables carry keyed tokens (HMAC-SHA256 with the secret key). A quarantined row's raw payload lives only in `silver_restricted`. A check proves no raw personal value is in any open table |
| Data quality checks | After loading: row accounting (Bronze rows = Silver + quarantined + duplicates collapsed), keys unique, every link resolves, rules hold, lineage resolves to Bronze, no raw personal data, a second load adds 0. BLOCK or WARN, recorded like Bronze |
| Quarantine handling | `silver_restricted.quarantine_record`, status OPEN. A row whose parent is missing is re-tested on the next run; if the parent has arrived it is loaded and a new row marks it FIXED. Children of a quarantined parent are quarantined too and counted separately |
| Lineage back to Bronze | Every Silver row keeps its Bronze batch, source file and record hash, plus the Silver run id and load time. Defined in Silver code, not in `model_spec.py` (same reason as D-089) |
| Before and after examples, row counts, rejected records, duplicate counts, quality metrics | Reported in this document after the runs: real numbers (0 rejected, 0 duplicates) plus the practice area's planted faults, each with a before row and an after row. A number not measured is written "Not measured yet" |

## 5. What gets built
New code only in `aml_platform/silver/`. Nothing changes in `aml_platform/generator`, `aml_platform/model.py` or `docs/design/model_spec.py`.
- `__init__.py` constants, lineage columns, steps, places. `contract.py` per-table facts worked out from the model, including load order from the foreign keys.
- `transform.py` SQL builders (typing, UTC, currency, tokens). `rules.py` row rules, duplicates, parents and children.
- `tables.py` creates the tables (reuses `aml_platform/bronze/tables.py`). `load.py` runs in dependency order and handles only Bronze rows not yet handled.
- `checks.py` the post-load checks. `practice.py` broken Bronze rows in a separate `silver_test` schema.
- `job.py` runs inside Databricks. `launch.py` is the launcher (reuses `submit_and_judge`; record in `local_data/databricks_silver_runs.json`; needs `--yes-use-databricks`). `local.py` rehearses on this computer with the existing stand-in.
- Reused: `aml_platform/bronze/audit.py`, `bronze/release.py`, `aml_platform/model.py`.

## 6. Order of work
1. Close Phase 3: record acceptance, run the full tests, scan for secrets and personal details, push to `production-hardening` only.
2. Build Silver and its tests on this computer.
3. Rehearse on a copy of the 6,000-customer Bronze data: real numbers for the report.
4. Independent review (new probes, break things, fix in scope, report).
5. Update DECISIONS, FLOW, architecture diagram, whiteboard, decision log, this document.
6. **One Databricks run (`silver1`), only after the owner approves it.** It uses the shared daily quota (the old job runs at 07:00 UTC). It checks the secret first, builds, builds again (must add 0), checks. Adding parts one by one is proven on this computer, not in Databricks.
7. Report, then **wait for approval before Gold**.

## 7. Not in this phase
Gold, detection and features. Bronze findings F2 to F7, the warning-test rule before 10,000 customers and the memory limit of the full checker stay open.


## 8. Result on this computer (2026-12-01 and 2026-12-02): built, tested, rehearsed; NOT run in Databricks

Everything in this section was measured on this computer, in a stand-in that runs the SQL in SQLite. It is not Databricks. **Not measured yet:** the run in Databricks, its speed and its compute use, and whether real Spark and Delta accept every statement.

### 8.1 Tests
- **1,289 tests passed in one full run (26 min 27 s), none failed; `ruff check .` clean.** The baseline was 1,140, so 149 are new (all in `tests/test_platform_silver.py`). No test was removed.
- Two Bronze files were touched (an optional audit-chain name; the stand-in stores numbers as numbers); all Bronze tests still pass.

### 8.2 Rehearsal on the 6,000-customer data (Bronze, Silver, Bronze, Silver, check)
| Step | Bronze rows | Silver rows | Rejected | Repeats | Held back | Checks run (blocking), failed | Bronze changed? |
|---|---|---|---|---|---|---|---|
| Silver, parts 1 and 2 loaded | 160,363 | 166,377 | 0 | 0 | 0 | 388 (357), 0 | No |
| Silver, part 3 added (adds only the 80,000 new payments) | 240,363 | **249,387** | 0 | 0 | 0 | 388 (357), 0 | No |
| Build again | | adds 0 | | | | | |
| Final Bronze check | 240,363 compared with their files | | | | | no problems | |

Why 249,387 and not 240,363: customers (6,000) and counterparties (3,024) are each stored twice, an open row and a locked row, so 9,024 more rows (D-096, D-098). In this input nothing is rejected and nothing repeats, because the generated data is clean: that is a true result, not a proof that the rules work (see 8.4).

**Rows by Silver table (27):** payment_transaction 120,000; digital_session 50,753; account_holder 13,207; account 12,000; ip_address 12,000; device 7,860; kyc_profile 7,552; customer 6,000 (+ customer_pii 6,000); counterparty 3,024 (+ counterparty_pii 3,024); alert_history_transaction 1,416; crypto_event 1,173; alert_history 900; crypto_wallet 782; fx_rate 720; shipment 648; business 606; trade_invoice 553; investigation_case_account 397; business_ownership 325; investigation_case_history 300; location 60; watchlist_entry 58; typology_catalog 12; country 9; commodity 8.

**Quality measures:** 388 checks, 357 of them blocking, all passed: every Bronze row is in Silver or in the quarantine; every Silver row traces to its Bronze row (batch, file, fingerprint); keys are unique; every link points at a real row; every CHECK rule of the design holds; no personal token equals a raw value and each has 64 characters; the audit chain is intact; no account lacks a holder and no customer lacks an account. **Missing-value analysis:** no required column is empty in any table; 17 of 27 tables have empty values only in columns the design allows to be empty (for example `payment_transaction`: 87,449 of 120,000 have no `originator_counterparty_id` because most payers are our own accounts; `posted_ts` empty in 617 payments).

### 8.3 Before and after (real rows and the practice's)
| What | Before (Bronze text) | After (Silver) |
|---|---|---|
| A real payment | `event_ts` 2026-04-01T10:59:55Z, `amount` "240.27", currency USD | UTC time 2026-04-01 10:59:55, `event_date` 2026-04-01, amount 240.27 as a decimal, `fx_rate_date` 2026-04-01, `amount_usd` 240.27 |
| Practice: time with an offset, currency with spaces and small letters | `2026-06-12T12:00:00+02:00`, " usd ", "250.50" | `2026-06-12 10:00:00` UTC, "USD", 250.50, rate of 2026-06-12 |
| Practice: no rate on the payment's day | GBP, 80.00, on 2026-06-15; rates only for 2026-06-10 | rate of 2026-06-10 used, `fx_rate_date` says so, `amount_usd` 100.00 |
| Practice: a personal value | e-mail `Pat.Example@example.com` | `email_token` = 64-character keyed fingerprint; the readable e-mail exists nowhere in the open tables |
(In the stand-in, decimals print without trailing zeros, such as 250.5; in Databricks they are decimals with two places.)

### 8.4 The practice on made-up broken rows (what proves the rules work)
It runs first and must give exactly the right answer, written down before it runs. It did: 9 good rows loaded, and every planted fault was caught with its own rule and a reason in words: a number "12,50" (TYPE_CAST), a time with no zone (TIMESTAMP_NO_ZONE), amount 0 (CHECK rule), a missing customer country (REQUIRED), a bad date (TYPE_CAST), a business customer with no company (CHECK), a bad currency code (CHECK), a missing counterparty, a missing customer and a missing account (MISSING_PARENT, waiting), a row from Bronze marked not OK (BRONZE_STATUS), **two rows with one key and different values (both quarantined)**, **1 identical repeat (kept once, counted)**, a payment with no rate that never gets one (waiting), a payment whose rate arrives later (loaded, marked FIXED), a payment whose account arrives later (loaded, marked FIXED), a payment that reverses another that comes later in the same load (loaded in a second pass). A further build adds nothing, a changed Silver row is caught by the checks, and the blocking checks pass on the practice's own result.

### 8.5 Every important transformation, in plain words
| Transformation | What it does and why |
|---|---|
| Type standardisation | Every value arrives as text. Dates must be exactly yyyy-mm-dd and real (2026-02-30 is refused); numbers must be plain digits; 'true' or 'false' for yes/no. A value that does not fit is quarantined with its rule, never changed into something else |
| Money kept exactly | A number with more decimals than the column keeps is refused unless the extra decimals are zeros: rounding would change money silently |
| Time and time zone | `Z` or `+hh:mm` is accepted and converted to UTC. A time with no zone is quarantined: guessing could move a payment to another day. The date is taken from the UTC time, so 23:30 at -05:00 becomes the next day |
| Currency | Codes are trimmed and put in capitals. `amount_usd` = amount x the rate of the payment's day, or the latest earlier day within 7 days; `fx_rate_date` records which day was used. No rate: the payment waits and is looked at again each run (D-097, C-050) |
| Repeats | An identical row that arrives again is kept once and counted. Two rows with the same key but different values are both quarantined, because we cannot know which is right. A later conflicting row is quarantined; the earlier one stays |
| Links (customer-account, counterparty and others) | A row must point at a real row. A parent that is not there yet means the row waits and is tried again; it is loaded and marked FIXED when the parent arrives. Children of a rejected parent wait too. Account without holder, or customer without account, is a warning, not a rejection |
| Invalid records | Every CHECK rule of the approved design is a row rule with its own id and reason in words |
| Personal data | Names, birth dates, street and postal code go only to the locked tables. Open tables hold keyed fingerprints (HMAC-SHA256 with a secret key) so equal values still match. Free text (`reference_text`, notes) is not masked in this phase (design: Phase 9) |
| Quarantine | `silver_restricted.quarantine_record`: the rule, the reason, the raw row (locked, it may hold personal data) and a status. It is only ever added to |
| Lineage | Every Silver row keeps its Bronze batch, source file and fingerprint, plus the run and the load time |

### 8.6 Independent review (2026-12-02)
New probes tried to break Silver: odd text (quotes, SQL, emoji, 5,000 letters), a time that changes the day, a row stopped between its two tables, a later conflicting row, a second copy of a loaded row, and deliberate breaks of the code (a rule removed, a rate window wider, a time guessed, a decimal rounded, a token equal to the raw value, a second table not written). **One real finding, fixed, with tests:** C-050 (a payment with no rate was rejected for good instead of waiting). A second finding I recorded (C-051) turned out to be wrong and is withdrawn. A first run of the practice also showed C-048 (a unit waiting for itself).

### 8.7 What is not proven, and open points
- **Not run in Databricks.** Not shown there: that Spark and Delta accept every statement; that the Python functions run on Databricks' workers; that a job can read the secret (it was created on 2026-12-01 and is only listed by name); speed and compute use (not measured; on this computer the build took 284 s for the last 80,000 payments, which says nothing about Databricks).
- Python functions are slower than built-in ones: acceptable for 240,363 rows, to be revisited before 10 million payments.
- Two builds at the same moment are not prevented (a duplicate key would be caught by the key check). The same limit as Bronze finding F3.
- Free text is not masked. Bronze findings F2 to F7 stay open.
- A rate that arrives after a payment was priced from an earlier day does not re-price that payment.

## 9. First Databricks run (2026-12-03 UTC): FAILED
- One one-time serverless run (220006704288324), approved with "run in databricks and once done let me know". Setup 225 s, execution 419 s.
- It created the Silver, restricted and practice tables (create 161 s, practice objects 175 s), then the first practice build stopped: the worker computers did not have our code (`No module named 'aml_platform'`, C-052). **No real Silver row was written** (the failure was in the practice, before the real build). The practice's Bronze tables in `silver_test` hold the first made-up rows; a new run skips them.
- Compared read-only afterwards (no compute, 03:10 UTC): old app tables, retired catalogs, jobs, input files, private files, answer tables, Bronze and Bronze practice tables and secret scopes unchanged. New: schemas `silver` (25 tables), `silver_restricted` (3, including the quarantine) and `silver_test` (38). That the real Silver tables are empty follows from where it stopped; it was not queried.
- Fix built and tested on this computer; not yet run. A second run needs the owner's approval; after a second failure the launcher refuses to start any more.

## 10. Second Databricks run (2026-12-03 UTC): SUCCEEDED
One one-time serverless run (621145220350437), approved with "Approve one more Silver run.", after all 155 Silver tests passed on the fixed code. Python 3.11.10, Spark 4.2.0. Code: commit `df8c340` with uncommitted changes (marked as such by the launcher).

| | Databricks | Rehearsal on this computer |
|---|---|---|
| Waiting to start / running | 225 s / 960 s (16 min) | |
| Bronze rows / payments | 240,363 / 120,000 | the same |
| Silver rows (27 tables) | **249,387** | the same, and every table's count equal |
| Rejected / repeats / held in quarantine | 0 / 0 / 0 | the same |
| Building again added | 0 rows | the same |
| Checks run / blocking / failed | 388 / 357 / **0** | the same |
| Empty values per column | equal in every table; no required column empty | |
| Practice on broken rows | exactly the expected answer | the same |
| Silver rows before this run | 0 (so the failed first run wrote no real row) | |
| Bronze rows unchanged | yes | |

Stage times (seconds): check the workers 13, create tables 23 (they existed), practice tables 14, practice 348, snapshot 10, **build 267**, build again 86, checks 130, records 6, profile 15; whole step 944. Peak memory of the main program 2,318 MB. **Compute units used: not measured.**

Before and after in Databricks: a practice time `2026-06-12T12:00:00+02:00` with currency " usd " became `2026-06-12 10:00:00` UTC and "USD", amount 250.50; a GBP payment of 80.00 on 2026-06-15 used the rate of 2026-06-10 and became 100.00 USD; a practice e-mail became a 64-character token; a real payment of 240.27 USD kept its value, with its time in UTC.

Compared read-only afterwards (no compute): old app tables, retired catalogs, jobs, schemas, input files, private files, answer tables, Bronze and Bronze practice tables and secret scopes unchanged. Only the Silver, restricted and practice tables changed (rows written).

**Now proven that was open:** real Spark and Delta accept the statements; the typing and token functions run on the workers; the job can read the secret.

**Not shown by this run:** that each Silver value equals what its Bronze text should become (the checks compare accounting, lineage, keys, links, rules and tokens, not every value; the same kind of gap as Bronze finding F1; tests on this computer compare times and dollar amounts); adding Silver part by part in Databricks; two builds at once; compute used.

## 11. The value check (D-104): built and rehearsed on this computer (it ran in Databricks later, section 12)
Approved on 2026-12-03 ("Add the Silver value check first." and "Approve the value check plan."). It closes the gap in section 10: it compares **every Silver value with its Bronze text**, using only the database's own functions (never Silver's typing or token functions), and needs no secret.

**What it checks (241 value rules on 27 tables):** every Silver row has its Bronze row; text, codes, numbers, dates, yes/no and times equal what the Bronze text should become (times as the same moment in UTC); the worked-out columns (dates, `is_current`, `amount_usd`, `fx_rate_date`, case origin) are worked out again; tokens are empty exactly when the original is, equal originals have equal tokens and different originals different ones. It first shows on made-up values that exactly the planted wrong ones are counted, and raises no false alarm on the practice rows.

**Rehearsal on the 6,000-customer data (stand-in, not Databricks):** all six steps without a problem; **249,387 of 249,387 rows compared, no differences**; 388 other checks, 0 failed; Bronze and Silver rows unchanged. In the stand-in the value comparison took 869 s (its engine goes through exchange rates one by one; this says nothing about Databricks, where it is **not measured**). After the rehearsal one safety change was made (numbers are read with `try_cast`, so a text that is not a number counts as a difference instead of stopping the check); it was re-tested with the tests and the practice rows, not with a second full rehearsal.

**Tests found one thing of mine:** an older test "undid" its change by writing 5 instead of the original amount; the new check caught it on the shared test data. The test now restores the real value.

**Limits:** tokens are not proven to come from the key (the key is never put in a statement); text with tabs or line breaks at its edges would be reported as different (the input has none).

## 12. The value check run in Databricks (2026-12-03 UTC): PASSED; the open gap of section 10 is closed
One one-time serverless run (290293495594409), one try, approved with "Approve the value check run.", after all 204 Silver tests passed. Python 3.11.10, Spark 4.2.0. Code: commit `6a20c08` with uncommitted changes (marked by the launcher).

| | Result |
|---|---|
| Waiting to start / running | 185 s / 284 s |
| Proof on made-up values, on real Spark | exactly the planted differences in every kind (8 values, 2 token clashes) |
| Practice rows (values Silver really changed) | 32 compared, no false alarm |
| **Silver rows compared with their Bronze text** | **249,387 of 249,387 (27 tables, 241 value rules): no differences** |
| All other checks | 388 run (357 blocking), 0 failed |
| Rows loaded | none (the step loads nothing) |
| Bronze and Silver rows unchanged (rows, fingerprints, load times) | yes |
| Records added | its check results, one `pipeline_run` (`silver_verification`), one audit event (2 in Silver's chain) |
| Stage times (s) | proof 7, practice 24, snapshots 28, values 54, other checks 141, records 9 |

Compared read-only afterwards (no compute): old app tables, retired catalogs, jobs, schemas, input and private files, answer tables, Bronze and secret scopes unchanged. Some `silver`, `silver_restricted` and `silver_test` tables show a newer "updated" time (about 06:17 UTC): Databricks' own automatic statistics (`PREDICTIVE_ANALYZE` in the table properties) wrote them; each table's last data write is still from the build run (about 03:35 UTC). **Compute units used: not measured.**

**The owner accepted the value check on 2026-12-03** ("Accept the value check. Commit and push it to production-hardening.").

**What this shows:** at the time of the run, every Silver value that has a source matched what its Bronze text should become, using the database's own functions. **What it does not show:** that tokens were made with the secret key (only that they match one to one and are empty exactly when the original is); the run and load columns Silver adds; later loads (this step is separate from the build).

