# Phase 4 plan: the Silver layer

**Status: approved by the owner on 2026-12-01 ("I approve Phase 4."). Building on this computer. Nothing has run in Databricks. Gold is not authorized.**

## 1. What Silver is
A **table** is a grid of rows. **Bronze** keeps every value exactly as it arrived (text only). **Silver** decides what we can trust: correct types, one time zone, one currency for totals, no repeated rows, links that point to real rows, personal data hidden, and a **quarantine** for rows we cannot trust. A row is never silently dropped: it is either in a Silver table or in the quarantine, with a reason.

The Phase 1 design already defines Silver: 25 tables in `silver`, 3 in `silver_restricted` (`customer_pii`, `counterparty_pii`, `quarantine_record`), with types, CHECK rules, keys and links in `docs/design/model_spec.py`. This phase builds the pipeline that fills them.

## 2. Owner choices made on 2026-12-01
- Phase 3 is accepted, and is pushed to `production-hardening` (never `main`).
- The secret key for personal-data tokens lives in a Databricks secret the owner creates. Claude never sees it. Whether Free Edition supports secrets: UNKNOWN. The Databricks run checks first and stops before writing anything if the secret is missing.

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
| Currency validation and normalization | Code trimmed and upper-cased, must be 3 letters with a rate; `amount_usd = amount x rate` from the rate of the event day, or the latest earlier day up to 7 days back (`fx_rate_date` records the day used; the 7 is a default the owner can change); no rate: quarantine `NO_FX_RATE` |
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
