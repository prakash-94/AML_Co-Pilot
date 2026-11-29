# Phase 1 - Data architecture and data model (DESIGN ONLY)

> **Note (2026-11-27):** the owner changed the target from 20 million payments to **10 million** (D-083). The sizes and estimates in this design, including the "S3" row, were worked out for 20 million and have not been redone.

> **Note (2026-11-28):** the columns Bronze adds were renamed and one was added (D-089): `batch_id`, `source_system`, `source_file`, `ingestion_timestamp`, `ingestion_status`, `record_hash`, `rescued_data`. This design's generated files still show the old names, because editing `model_spec.py` would stop the made datasets from growing.

**Status: proposed on 2026-11-26, reviewed the same day (section 12), then approved with the Phase 2 instruction and extended by three owner-approved changes (D-053 to D-055). No table, catalog or setting has been created in any connected system.**
Files in this folder:
| File | What it is |
|---|---|
| This file | The design and every decision, explained |
| [ER_DIAGRAMS.md](ER_DIAGRAMS.md) | Six diagrams of how the tables link |
| [DATA_DICTIONARY.md](DATA_DICTIONARY.md) | Every table and column, with types, keys and rules |
| [model_spec.py](model_spec.py) | **The single source of the design.** Running it checks the design and rewrites the dictionary, diagrams and JSON |
| [data_model.json](data_model.json) | The same model for programs to read (generated) |
| `tests/test_data_model.py` | Tests that the design is consistent, that the checker catches damage, and that the generated files are current |
| [SALESFORCE_MAPPING.md](SALESFORCE_MAPPING.md) | Field mapping and the behaviour to preserve |

Words used: a **table** is a grid of rows. A **primary key** identifies one row. A **foreign key** points to a row in another table. A **schema** is a named group of tables; a **catalog** is a group of schemas. **Bronze, Silver, Gold** are raw, cleaned and business-ready data. **Ground truth** is the answer key used only for testing.

## 1. Summary (Steps 1 and 2)
- **53 designed tables:** 25 in silver, 3 in silver_restricted, 12 in gold, 5 in eval, 6 in monitoring, 2 in audit; 429 columns, 84 foreign keys, 126 CHECK rules. Plus 25 Bronze tables that share one pattern.
- All 13 entity groups requested are covered, and all 12 typologies are mapped to columns that exist in the design.
- **Added beyond the list, with reasons:** a made-up screening list (needed for sanctions evasion), goods reference prices (needed to spot trade over- or under-pricing), ownership links (shell companies), online sessions (links people to devices and network addresses), features, network links, risk scores, findings, and quality and audit records.

### Entities at a glance
| Requested | Tables |
|---|---|
| Customers and KYC | customer, customer_pii, kyc_profile |
| Accounts | account, account_holder |
| Transactions | payment_transaction, gold.account_activity |
| Counterparties | counterparty, counterparty_pii |
| Businesses | business, business_ownership |
| Devices and IP addresses | device, ip_address, digital_session |
| Locations and branches | location, country |
| FX rates | fx_rate |
| Trade invoices and shipments | trade_invoice, shipment, commodity |
| Crypto wallets and events | crypto_wallet, crypto_event |
| Alerts | alert_history, alert_history_transaction (past alerts from a pretend older system, D-053); gold.alert, alert_result, alert_transaction (this platform's own detection output) |
| Historical investigation cases | investigation_case_history, investigation_case_account |
| Ground-truth labels | eval.scenario, scenario_entity, scenario_record |

## 2. Keys, relationships, types and constraints (Step 2)
- Every table has a primary key. Links are listed per column in the data dictionary.
- **What Databricks enforces:** `NOT NULL` and `CHECK`. **What it does not:** primary keys, foreign keys, unique rules ([constraints](https://docs.databricks.com/aws/en/tables/constraints)). The pipeline tests those (D-043).
- Because a failing CHECK fails the whole write, quality rules filter bad rows into quarantine **before** writing; CHECK is the safety net.
- CHECK rules on optional columns say what happens when the value is empty.
- Some links point to different tables depending on a type column (`subject_type` + `subject_id`, evidence records, network nodes, eval members). A database cannot express these as foreign keys; the pipeline must test them.
- `payment_transaction` finds its exchange rate by three columns (rate date, currency, USD).
- Rules that span rows or tables (for example one current KYC version, one primary holder, unique transaction ids across all dates) cannot be CHECK rules. They are listed per table in the data dictionary and become pipeline tests.
- **Bronze feed contract:** the dictionary lists the source columns of all 25 Bronze feeds, which the Phase 2 generator must deliver.
- The payment rules are tested against 24 example payments in `tests/test_data_model.py` (all 17 rules, evaluated locally with stand-ins for two Databricks functions). This tests the logic, not Databricks.
- Cash can be handed in by someone other than the holder, so cash payments can record a protected `conductor_token`; without it, several people depositing into one account (smurfing) would be invisible.

## 3. Catalog and schema design (Step 4, D-046)
Proposed names. Nothing is created yet; `workspace.aml_copilot` stays as it is.

```mermaid
flowchart LR
    subgraph CAT["Catalog aml_platform_dev (proposed)"]
      LAND["landing: files as received"]
      BR["bronze: raw rows plus lineage"]
      SI["silver: cleaned, linked data"]
      SR["silver_restricted: personal data and rejected rows"]
      GO["gold: features, risk, findings, alerts"]
      EV["eval: ground truth and quality results"]
      MO["monitoring: batches, runs, quality, delay, cost"]
      AU["audit: append-only events and tool access"]
    end
    LAND --> BR --> SI --> GO
    BR --> SR
    GO -.-> EV
    SI -.-> MO
    GO -.-> AU
```

### Who may do what (software identities)
R = read, W = write (includes reading), - = no access. Databricks permissions do not offer "insert only" as such (to be confirmed in Phase 3), so append-only is enforced by the table's `delta.appendOnly` setting, and these identities must not own the tables. Whether Free Edition allows all of these identities and grants must be tested in Phase 3 (two service principals exist today).
| Identity | landing | bronze | silver | silver_restricted | gold | eval | monitoring | audit |
|---|---|---|---|---|---|---|---|---|
| Data generator | W | - | - | - | - | W | W | - |
| Ingestion | R | W | - | - | - | - | W | append |
| Transform | - | R | W | W | - | - | W | append |
| Detection | - | - | R | - | W | - | W | append |
| Name screening (small, separate step) | - | - | R | R: names only | W: screening_match only | - | W | append |
| Agent tools | - | - | - | - | R, through narrow views only (some views are built on silver) | - | W (model usage) | append |
| Evaluation | - | - | R | - | R | R, W | R | append |
| App and dashboards | - | - | - | names only through a controlled lookup | R | - | R | R, append |

- Only the generator and evaluation identities can reach `eval`. The detection, screening and agent identities have no permission on it at all.
- Sanctions screening has to compare names, so it is a separate step with read access to names only; it writes match scores, not names. Whether a name-only permission needs a dedicated view is settled in Phase 3.
- A workspace admin (the owner) can see everything. These rules protect the software, not against the admin.

## 4. Protecting the test answers (D-045)
**Rules for the Phase 2 generator**
| # | Rule |
|---|---|
| L1 | Ids are created before patterns are assigned and carry no meaning |
| L2 | Planted and normal rows are written in the same batches and files, in shuffled order |
| L3 | No name outside eval (table, column, file, batch, setting copied into data) mentions a pattern or label |
| L4 | KYC facts, risk rating, review dates, PEP status, occupation and age are drawn without looking at the assigned pattern; the rating comes from KYC rules only. A pattern is built around the facts a customer already has; the facts are not changed to fit it |
| L4a | Exception: for some typologies an attribute IS part of the real signal: shell companies (few staff, recent incorporation, shared address), money mules (newly opened account), sanctions evasion (name similarity, country risk), cash-intensive business (industry). Innocent subjects with the same attributes must exist in larger numbers, and each exception is written down per attribute |
| L5 | Past cases come from their own noisy process, and are dated before the activity being tested |
| L6 | Every typology has innocent look-alikes (section 5), including normal cash deposits near the threshold and normal transfers between named parties |
| L7 | Generator settings are written separately from detector thresholds; some pattern variants are kept in a HOLDOUT split that is never used to tune |
| L8 | The old 99,502 transactions, profiles and cases are not reused |

**Automatic tests (proposed limits, to be tuned in Phase 2; results stored in `eval.leakage_check`)**
| Test | Passes when |
|---|---|
| Each single non-behaviour field (id characters, creation order, batch, KYC fields, past-case count) used alone to guess illicit; attributes listed under L4a are judged by the yes/no rule test below instead | Ranking score (AUC; 0.5 is a coin toss) between 0.40 and 0.60 |
| Each simple yes/no rule (for example "has any cash deposit", "has any counterparty") | It cannot find most illicit cases while being right more than half the time |
| Look-alike coverage | At least 5 innocent look-alikes per planted scenario, for every typology |
| Access test | Detection and agent identities are refused on `eval` |

With only a few planted cases these numbers swing by chance, so the tests count from step S1 upward and report the uncertainty. Real KYC risk often does relate to crime. The strict limit is a deliberate choice so that early results measure behaviour. It can be relaxed later, openly.

## 5. Typology coverage: what the data can and cannot show
| Typology | How visible in this data | Main data used | Innocent look-alikes that must also be generated |
|---|---|---|---|
| Structuring and smurfing | good | `payment_transaction.amount_usd`, `payment_transaction.location_id`, `account_holder.customer_id`, `customer_features_daily.near_threshold_cash_count_90d` | Shops and market traders who deposit cash often, including amounts near the limit |
| Layering | good for chains inside the data | `payment_transaction.originator_account_id`, `payment_transaction.beneficiary_account_id`, `payment_transaction.event_ts`, `network_edge_daily.edge_type` | Salary, supplier and family transfer chains; moving one's own savings |
| Money mule networks | good | `digital_session.device_id`, `account.opened_date`, `account_features_daily.median_pass_through_hours_30d`, `customer_features_daily.shared_device_customer_count_30d` | Families sharing a device; students who receive and quickly spend money |
| Funnel accounts | good | `payment_transaction.location_id`, `account_features_daily.distinct_senders_30d`, `account_features_daily.distinct_cash_locations_30d`, `location.region` | Clubs, landlords and online sellers collecting many small payments |
| Shell companies | partial | `business.employee_count`, `business.registered_address_token`, `business.incorporation_date`, `business_ownership.owner_business_id` | New start-ups and holding companies with few staff; shared office addresses |
| Trade-based laundering | partial: only invoiced trade | `trade_invoice.unit_price`, `commodity.reference_price_high_usd`, `shipment.shipped_quantity`, `payment_transaction.invoice_id` | Real price swings, part shipments, instalment payments |
| Cash-intensive business laundering | partial | `business.expected_monthly_cash_usd`, `business.industry_code`, `customer_features_daily.cash_vs_business_expected_ratio` | Seasonal peaks and growing businesses |
| Cryptocurrency conversion and cycling | partial: only wallets the data knows | `crypto_event.event_type`, `crypto_event.linked_transaction_id`, `crypto_wallet.service_category`, `crypto_wallet.owner_customer_id` | Frequent traders who move between exchanges and own wallets |
| Real estate integration | limited: seen only through payments | `counterparty.category_code`, `payment_transaction.amount_usd`, `kyc_profile.declared_annual_income_usd`, `kyc_profile.source_of_funds` | Genuine house purchases funded by savings, family or a sale |
| Luxury asset integration | limited: seen only through payments | `counterparty.category_code`, `payment_transaction.amount_usd`, `kyc_profile.expected_monthly_volume_usd` | Wealthy customers buying cars, jewellery or art |
| Hawala and informal value transfer | limited: the informal transfer itself is invisible | `counterparty.counterparty_type`, `account_features_daily.distinct_recipients_30d`, `account_features_daily.cash_in_usd_30d`, `network_edge_daily.total_amount_usd` | Community savings groups and ordinary remittance businesses |
| Sanctions evasion | partial: against a made-up list only | `watchlist_entry.listed_name`, `screening_match.match_score`, `business_ownership.owner_business_id`, `country.jurisdiction_risk` | Common names that look like a listed name; lawful trade with higher-risk countries |
"Limited" means a detector can only see indirect signs. No detector should claim to see an informal hawala settlement or who finally owns a property. The screening list is entirely made up: never real people or companies.

## 6. Partitioning, storage and scale (Step 5, D-049 and D-052)
### Scale steps (settings; the full-size column is the target, not a measurement)
| Step | Customers | Accounts | Payments | Purpose |
|---|---|---|---|---|
| S0 (0.1%) | 1,000 | 2,000 | 20,000 | Pipeline correctness only: too few cases to judge accuracy |
| S1 (1%) | 10,000 | 20,000 | 200,000 | First measurements of storage, time and quota |
| S2 (10%) | 100,000 | 200,000 | 2,000,000 | Tuning on the development split |
| S3 (100%) | 1,000,000 | 2,000,000 | 20,000,000 | Target |
Counterparties (500,000), businesses (100,000), devices (500,000) and past cases (50,000) scale in the same proportion. Other row counts in the data dictionary are assumptions. Assumed mix at S3: about 50,000 of the customers are businesses.
**Share of planted illicit patterns:** proposed 0.5% of customers at S3 (about 5,000, roughly 400 per typology) and higher, around 5%, at S1 so there are enough cases to look at (about 40 per typology). These are test settings, not real-world rates.
**Move to the next step only when:** quality and leakage tests pass; storage, run time and quota use are measured and written down; and the owner agrees.

### Storage estimate (assumptions, to be replaced by measurements at S1)
Today's table uses about 7.8 bytes per row, but that figure cannot be reused: the new rows have many more columns and random-looking ids, which compress poorly.
| Data | Assumed rows | Assumed bytes per row | Estimate |
|---|---|---|---|
| bronze payments (text) | 20 million | 150 to 300 | 3 to 6 GB |
| silver payments | 20 million | 100 to 200 | 2 to 4 GB |
| gold.account_activity | up to 40 million | 80 to 150 | 3 to 6 GB |
| daily features | up to 40 million | 100 to 200 | 4 to 8 GB |
| sessions | 10 million | 100 to 200 | 1 to 2 GB |
| network links | up to 25 million | 80 to 150 | 2 to 4 GB |
| everything else | - | - | 1 to 2 GB |
| **Rough total** | | | **about 15 to 35 GB**, before kept old versions and repeated test loads |
This is far below the 1 TB under which Databricks advises not to partition ([partitioning advice](https://docs.databricks.com/aws/en/tables/partitions)). Whether Free Edition's quota allows it is **not verified**.

### Storage format and retention (proposed)
- Tables are Delta tables. Landing files are Parquet or JSON lines (decided in Phase 2).
- How long to keep landing files, Bronze history and old Delta versions is **not decided**. Proposal: keep Bronze until the project ends (synthetic data), and decide clean-up of old versions after measuring storage at S1. The audit tables are never cleaned while the project lives.
- Growth also comes from repeated test loads: each scale step starts from empty tables in a development catalog, and emptying them needs the owner's approval.

### Layout ([liquid clustering](https://docs.databricks.com/aws/en/tables/clustering): the platform keeps related rows together)
| Table | Clustering columns | Why |
|---|---|---|
| silver.payment_transaction | event_date, originator_account_id, beneficiary_account_id | Time windows, and finding a payer or receiver |
| gold.account_activity | account_id, event_date | "Everything for this account in this period", the investigation query |
| feature tables | account or customer id, as_of_date | Look up a subject at a date |
| gold.network_edge_daily | source_node_id, edge_date | Follow links from a node |
| small tables | none | Not worth it |

### Processing
- **Bronze:** append only; loading the same file again must not duplicate rows (batch and record fingerprint).
- **Silver:** merge by primary key. Limiting a merge to changed dates is faster but could miss the same id under another date, so id uniqueness is also checked across the whole table. Late rows are accepted. A row waiting for its parent is retried before quarantine.
- **Gold:** recalculate only what new, late or reversed data affects. Because features look back up to 90 days, a payment dated D changes every feature date from D to D + 90 days. A feature row is produced for every subject and date that detection evaluates, **including quiet days**: an older row is never carried forward, because its time windows would be wrong. Totals count only completed payments that are not reversals. A full rebuild from Bronze must always be possible.
- **This adds feature rows:** the 40 million row figure assumes only evaluated subjects and dates; scoring all 2 million accounts every day for 90 days would be about 180 million rows. Which subjects are evaluated each day is a Phase 7 decision, and the storage estimate must be redone then.
- **Near real time:** small frequent batches using `AvailableNow` ([serverless limits](https://docs.databricks.com/aws/en/compute/serverless/limitations)). About 111,000 payments a day averages 1.3 a second; real arrival is uneven, and delay will be measured.
- **Network search:** step-by-step joins on the daily link table with a hop limit and special handling for very busy "hub" nodes (merchants, funnel accounts). **Any limit or failure is recorded** in `inputs_complete`, `incomplete_reasons` and `monitoring.completeness_gap`, so a cut-off search cannot look clean. This supports whatever D-038 decides. A graph library is added only if measurements show a need.
- **Generation:** runs in Databricks, in pieces that give the same result for the same seed. (Corrected in Phase 2: an earlier version said this computer has too little free disk. Drive E: has about 9 GB free but drive C: has about 1.2 TB, so local generation is a possible fallback. Its speed is not measured.)
- **Not verified:** liquid clustering and automatic table optimization on Free Edition; daily quota with other projects in the workspace.

## 7. Alerts, cases and audit (D-050)
- `gold.alert` never changes after it is written. `alert_key` (subject, typology, window group, detector version) stops duplicates; later evidence for the same alert is **added** to `alert_result` and `alert_transaction`.
- Publishing to the case system uses `alert_key`, so sending twice creates one case item; each publication is written to the audit schema.
- **Supabase (to be designed in Phase 11, listed here only to fix ownership):** investigation_case, case_alert, case_assignment, case_comment, case_event (append-only), review_decision; row-level access rules. The existing `case_history` table is not touched.
- Closed cases are copied one way into `silver.investigation_case_history` with `case_origin = SYNCED_FROM_CASE_SYSTEM`.
- The new audit tables are append-only and hash-chained like today's. The existing audit tables are not touched.

## 8. Personal data and untrusted text (D-047)
- Direct personal data: only in Bronze/landing (raw) and `silver_restricted`.
- Tokens are made with a secret key, so equal values still match but cannot be guessed back.
- **Structured name fields are never sent to a model:** personal names stay in `silver_restricted`, and for business customers the company name (`silver.business.legal_name`) is the customer's name, so views used by models leave it out. The model writes a placeholder that code fills in afterwards.
- **This does not yet guarantee that no name reaches a model:** free text (`reference_text`, case `summary_text`) can contain names. Until a redaction step exists and is tested (Phase 9), free text is not sent to a model.
- Occupation, PEP status and income are sensitive and are sent only when a step needs them.
- `reference_text`, case `summary_text` and quarantined raw rows are **untrusted**: a payer could write instructions into them. They are passed to models only as clearly marked data, with tests for this in Phase 9.

## 9. The decisions
All 14 were **accepted on 2026-11-26** with the Phase 2 instruction (see DECISIONS.md). The tables below show the options as they were put to the owner.

### D-039 - Neutral identifiers
**The question:** Today's account ids reveal the test answer and allow only 100,000 ids per letter.

| Option | Good | Bad |
|---|---|---|
| 1. Opaque ids: a type prefix (CUS, ACC, TXN) plus 16 random-looking characters, created from the seed BEFORE any pattern is assigned **(recommended)** | says nothing about behaviour; repeatable; practically no collisions | long and hard to read; larger tables |
| 2. Sequential numbers | small and readable | creation order can reveal which rows were planted |
| 3. Keep the ACC-letter format | no code changes | keeps giving away the answer; too few ids |

**Why recommended:** Ids must carry no information about the answer. The type prefix only says what kind of thing it is.
**What we give up:** Harder to type and remember; `ids.py` and the text checks that expect ACC and TXN patterns must change on the new path.

### D-040 - How customers, accounts and outside parties are modelled
**The question:** One customer needs many accounts, accounts can have several holders, and money moves to parties outside the bank.

| Option | Good | Bad |
|---|---|---|
| 1. Separate customer, business and counterparty tables, with an account_holder link table **(recommended)** | clear keys; many accounts per customer and joint accounts work | a company can appear as business, customer and counterparty, linked by business_id |
| 2. One 'party' table for every person and company, with subtypes | one place for any party | more joins and harder to learn; mixes our customers with strangers |
| 3. One customer per account, as today | simplest | cannot meet the requirement |

**Why recommended:** It meets the requirement with keys a beginner can follow, and keeps our customers apart from outside parties.
**What we give up:** Matching the same real outside party across records is not solved by the model.

### D-041 - The shape of a transaction
**The question:** How is one movement of money stored?

| Option | Good | Bad |
|---|---|---|
| 1. One row per movement with a payer side and a receiver side, plus a Gold account_activity table with one row per own-account side **(recommended)** | no double counting; network links are direct; features stay simple | the data is stored twice, in two shapes |
| 2. Two ledger rows per transfer (debit and credit) as the main table | easy per-account totals | internal transfers are counted twice by mistake; the two rows can disagree |
| 3. Keep today's account plus optional counterparty shape | no change | cannot express who paid whom between two of our accounts |

**Why recommended:** The source of truth has exactly one row per payment; the per-account view is derived and can be rebuilt.
**What we give up:** Gold can hold up to twice the rows.

### D-042 - Money and time types
**The question:** Today amounts are floating-point numbers and times are text.

| Option | Good | Bad |
|---|---|---|
| 1. DECIMAL for money (DECIMAL(38,18) for crypto amounts), TIMESTAMP in UTC plus a date column, original amount plus US-dollar amount with the rate date **(recommended)** | exact sums; correct time windows; conversions can be explained | conversion needs an FX rate for every day and currency |
| 2. Floating-point numbers and text times | no conversion work | rounding errors in money; unsafe time comparisons |
| 3. Whole cents as integers | exact | currencies differ in decimal places; harder to read |

**Why recommended:** Money and time errors would silently break thresholds such as the structuring limit.
**What we give up:** A payment with no matching FX rate goes to quarantine.

### D-043 - How keys and relationships are enforced
**The question:** Databricks does not enforce primary keys, foreign keys or unique rules; it does enforce NOT NULL and CHECK, and a failing CHECK fails the whole write.

| Option | Good | Bad |
|---|---|---|
| 1. Declare the keys, enforce NOT NULL and CHECK as a safety net, and test keys and links in the Silver pipeline BEFORE writing; failing rows go to quarantine; a row whose parent has not arrived yet is retried before quarantine **(recommended)** | bad rows are visible and counted; one bad row does not stop a batch | quality rules must be written and tested |
| 2. Rely on the declared keys | no extra work | duplicates and broken links would pass unnoticed |
| 3. Drop bad rows | clean tables | money movements would disappear silently |

**Why recommended:** In AML a silently missing or duplicated payment changes the result.
**What we give up:** More pipeline code and one more run step.

### D-044 - Keeping history
**The question:** An investigator needs what was known at the time, and detectors must not use later information.

| Option | Good | Bad |
|---|---|---|
| 1. Versioned rows with valid_from and valid_to for KYC, ownership and account holders; features and scores are stored 'as of' a date **(recommended)** | point-in-time answers; prevents using the future | joins must filter by date |
| 2. Keep only the latest values | simple | rewrites the past and can leak later information into testing |
| 3. Rely on Delta time travel | no design work | old versions are removed by clean-up; hard to query by business date |

**Why recommended:** Point-in-time correctness is needed both for honest evaluation and for explaining an alert.
**What we give up:** More careful queries.

### D-045 - Protecting the answer key and testing for leakage
**The question:** Phase 0 showed that hiding one column is not enough.

| Option | Good | Bad |
|---|---|---|
| 1. A separate eval schema that detection and agent identities cannot use, no link from other tables into it, design rules for the generator, and automatic leakage tests that must pass before data is used **(recommended)** | isolation can be tested; shortcuts are caught | more generator work; the thresholds need tuning |
| 2. A hidden column removed by a view, as today | little work | did not stop the clues found in Phase 0 |
| 3. Keep answers outside Databricks | strong separation | evaluation becomes harder to repeat and audit |

**Why recommended:** Results are only worth showing if the data cannot give the answer away.
**What we give up:** The owner is a workspace admin and can still see everything: isolation protects the software identities, not the human admin.

### D-046 - Catalog and schema layout
**The question:** Where do the new tables live without touching the existing version?

| Option | Good | Bad |
|---|---|---|
| 1. One new catalog, aml_platform_dev, with schemas landing, bronze, silver, silver_restricted, gold, eval, monitoring, audit **(recommended)** | fully separate from workspace.aml_copilot; a later environment is another catalog with the same schemas; permissions by schema | needs the right to create a catalog (not tested) |
| 2. New schemas inside the existing workspace catalog, prefixed aml_ | no catalog needed | shares a catalog with the old version; every workspace user already has USE CATALOG on it |
| 3. One catalog per layer | very strong separation | many catalogs; clumsy with environments |

**Why recommended:** Cleanest separation. Other managed catalogs already exist in the workspace, which suggests creating one is possible, but this has not been tested. If it is not allowed, use option 2.
**What we give up:** One more thing to set up in Phase 3.

### D-047 - Protecting personal data
**The question:** Pipelines and models should see as little personal data as possible.

| Option | Good | Bad |
|---|---|---|
| 1. Direct personal data only in a separate silver_restricted schema; matching uses keyed tokens; models get a placeholder instead of a name, and code inserts the name afterwards **(recommended)** | simple, testable permissions; no structured name field is sent to a model | an extra join for people allowed to see names; free text can still contain names, so it is not sent to a model until a tested redaction step exists; company names of business customers must be left out of model views |
| 2. Column masks on the main tables | no table split | more conditions on compute and views; harder to test on Free Edition (not verified) |
| 3. No special protection because the data is synthetic | least work | teaches the wrong habit and cannot move to real data |

**Why recommended:** Permissions are granted per schema and are inherited by its tables, so restricted tables need their own schema.
**What we give up:** Tokens need a secret key kept in a secret scope. A plain hash is not enough, because phone numbers can be guessed.

### D-048 - What Bronze looks like
**The question:** Bronze must keep the original records, including broken ones.

| Option | Good | Bad |
|---|---|---|
| 1. One table per feed with every source column as text, plus batch, source, time, fingerprint and rescued-data columns **(recommended)** | nothing is lost or converted at load time; bad values can be studied | more storage; types are applied later |
| 2. Typed Bronze tables | smaller; fewer steps | bad values may be dropped or emptied on load |
| 3. Keep only the raw files | least storage | hard to query and trace |

**Why recommended:** Lineage and malformed-record tracking are requirements.
**What we give up:** Raw personal data sits in Bronze and landing, so only load and transform identities may read them.

### D-049 - Table layout and processing at scale
**The question:** How should about 20 million payments be stored and refreshed?

| Option | Good | Bad |
|---|---|---|
| 1. No partitions; liquid clustering on the columns queries filter by; process only new and affected data; hold network links in a daily edge table **(recommended)** | follows the vendor advice for tables under 1 TB; the layout can change later | clustering support and automatic optimization on Free Edition are not yet verified |
| 2. Partition by date | familiar | the vendor advises against partitioning below 1 TB; many small files |
| 3. No layout work and full rebuilds | simplest | cost and time grow with every run |

**Why recommended:** The estimated data (tens of gigabytes) is far below 1 TB.
**What we give up:** Incremental logic is harder to get right than rebuilding; a full rebuild from Bronze must stay possible.

### D-050 - Who owns alerts and cases
**The question:** Databricks detects; people work cases in Supabase; some historical cases are analytical data.

| Option | Good | Bad |
|---|---|---|
| 1. Databricks holds alerts as unchanging detection facts and the synthetic case history; Supabase owns live status, assignments, comments and decisions; closed cases are copied back to Databricks one way **(recommended)** | one owner per fact; detection results cannot be edited by case work | a copy step to build and monitor |
| 2. Everything about alerts and cases in Supabase | one operational store | 500 MB free limit; analytics would need constant copying |
| 3. Everything in Databricks | one platform | Databricks tables suit case-by-case editing poorly; contradicts the requested split |

**Why recommended:** It matches the requested responsibilities and avoids two places that can change the same fact.
**What we give up:** Dashboards see case status with a delay equal to the copy interval. The existing Supabase table and Delta audit stay untouched.

### D-051 - Moving away from Salesforce
**The question:** What is migrated from Salesforce?

| Option | Good | Bad |
|---|---|---|
| 1. Map the structure; generate new KYC data in Databricks; do not copy the 2,103 records; leave Salesforce as is for the existing version **(recommended)** | no leaked clues; nothing destructive | old test accounts cannot be compared one to one |
| 2. Copy the 2,103 records into the new model | reuses data | brings in the answer clues and old ids; only about 1 in 10 accounts has a profile |
| 3. Keep calling Salesforce from the new platform | no migration | 5 MB storage cannot hold the target; contradicts the master prompt |

**Why recommended:** The records are synthetic and flawed, so their structure is what has value.
**What we give up:** Two customer data sets exist while both versions run.

### D-052 - Data period, mix and scale steps
**The question:** The targets give an average of only 10 payments per account, and today 31% of accounts belong to a planted pattern or chain.

| Option | Good | Bad |
|---|---|---|
| 1. A 180-day period; very uneven activity (many quiet accounts, some busy); planted patterns a small configurable share, with at least 5 innocent look-alikes for each; grow in steps 0.1%, 1%, 10%, 100% **(recommended)** | room for 90-day windows and a later test period; more realistic mix | few planted cases at small sizes, so the share must be higher there |
| 2. 90 days | denser activity | no history before a 90-day window; no separate test period |
| 3. 365 days | room for long patterns | very thin activity: about 10 payments per account in a year |

**Why recommended:** 180 days gives 90 days of history plus 90 days to monitor and test. 20 million payments is about 111,000 a day.
**What we give up:** Still sparse on average. All numbers are settings and can change.

## 10. What this design has not proven
- No table exists, so nothing was tested on Databricks. `tests/test_data_model.py` checks consistency (every foreign key points to a primary key of the same type and is drawn; no link from other schemas into eval; direct personal data only in the restricted schema; every required entity and typology mapped), that the checker catches damaged designs, and 24 payment examples. CHECK syntax is verified with SQLite, which is not Databricks SQL.
- Not yet defined: the exact grouping window inside `alert_key` (Phase 7), the list of case types, the roles inside a scenario, retention periods, and the leakage limits (to be tuned in Phase 2).
- Free Edition capacity, catalog creation, extra service principals, clustering and streaming behaviour need testing from Phase 3, at small size first.
- A design that avoids obvious leaks can still leak in ways found only once data exists; the Phase 2 tests are there to find them.
- Synthetic results will never show real-world accuracy.

## 11. How to explain this in an interview
- "I keep one row per payment as the source of truth and derive the per-account view, so transfers are never double counted."
- "The platform doesn't enforce foreign keys, so my pipeline tests them and quarantines failures instead of dropping money movements."
- "I found my first synthetic data gave the answers away, so I added design rules and leakage tests, and planned innocent look-alikes for every pattern."
- "Every finding carries whether its inputs were complete, so a cut-off search can't look like all clear."
- Say plainly that this is a design: nothing is built or measured yet.

## 12. Independent review of this design (2026-11-26)
The first version passed its own checks, then a second pass with new questions found these defects. All are fixed.
| # | Defect found | Fix |
|---|---|---|
| 1 | 12 of 79 foreign keys were missing from the ER diagrams | Every key is now drawn (a sixth diagram holds links across areas); a test enforces it |
| 2 | 18 columns with fixed values had no CHECK rule | Rules added (one open list remains on purpose: scenario roles); the checker now requires them |
| 3 | Rules accepted an internal transfer to an outsider, a self-payment, an unknown channel and cash with no place | Rules added and tested |
| 4 | The activity table could not exclude rejected or reversed payments | Status and reversal columns plus a rule |
| 5 | Several people depositing cash could not be seen | `conductor_token` and a feature |
| 6 | Alerts and risk profiles could be incomplete without a reason | Rules and a reason column |
| 7 | "Models never receive names" was more than the design guaranteed (company names, free text) | Narrower, honest statement and rules |
| 8 | Using the latest feature row for a quiet day would use out-of-date time windows | Rule: never carry forward; row estimate caveat |
| 9 | Cross-row rules and Bronze feed columns were not written down | Both are now in the dictionary |
| 10 | The generator lived only in a temporary folder and Phase 1 had no tests in the project | `model_spec.py` and `tests/test_data_model.py` |
| 11 | Removing any one of two payment rules went unnoticed by the examples | Two examples added; removing each of the 17 rules is now noticed |
| 12 | Moving the generator copied an old second `table` function that replaced the documented one; tests and CI's lint command did not see it | Duplicate removed; a test now requires each function once, with a description |
| 13 | Found after the review report: this document still said there were five ER diagrams after a sixth was added | Corrected; the numbers test now checks the diagram count |
