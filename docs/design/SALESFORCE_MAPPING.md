# Salesforce to Databricks: mapping and dependencies (Phase 1 DESIGN ONLY)

Nothing has been migrated, changed or disconnected. Stages and gates for leaving Salesforce are in [SALESFORCE_MIGRATION_PLAN.md](../platform/SALESFORCE_MIGRATION_PLAN.md).

## 1. What we move: the structure, not the records (proposed, D-051)
The 2,103 existing records should **not** be copied into the new platform: their risk rating and review date follow the test answers, they are keyed by the old revealing account ids, and they have no customer id. New KYC data will be generated in Databricks. The existing version keeps using Salesforce unchanged (D-036).

## 2. Field mapping (`Customer_Profile__c`)
| Salesforce field (type) | New column | Change | Rule for new data |
|---|---|---|---|
| `Name` (text 80) | `silver_restricted.customer_pii.full_name` | Moved to restricted personal data | Required |
| `Account_Id__c` (text 50, not marked unique) | Split into `silver.customer.customer_id`, `silver.account.account_id`, `silver.account_holder` | One profile per account becomes one customer with many accounts, and accounts with many holders | New neutral ids; the old id is **not** stored anywhere in the platform |
| `Occupation__c` (text 100) | `silver.kyc_profile.occupation` | Versioned over time | Optional (empty for businesses) |
| `Risk_Rating__c` (**multi-select** Low/Medium/High) | `silver.kyc_profile.risk_rating` + `risk_rating_rule_version` | Exactly one value, with the rule version | `LOW`, `MEDIUM` or `HIGH`, computed from KYC facts only |
| `Is_PEP__c` (checkbox) | `silver.kyc_profile.is_pep` | Versioned | Required. **No profile means "unknown", never "no"** |
| `KYC_Last_Reviewed__c` (date) | `silver.kyc_profile.last_reviewed_date` | Versioned | Required; dates spread independently of any pattern |
| `Id`, `CreatedDate`, `LastModifiedDate`, owner fields | Not mapped | Salesforce bookkeeping. History comes from `valid_from`/`valid_to` and batch lineage | - |
| (none) | `customer_type`, `onboarding_date`, `residence_country_code`, income, expected volume, source of funds | New facts needed for detection and investigation | Generated |

If the owner later wants the old records migrated anyway, they would land in a separate Bronze table for reference only, never joined to the new customers.

## 3. Behaviour the new design must preserve
The current code relies on these behaviours (read in `ingestion/` and `agents/evidence.py`).
| Today | Must keep | How the design keeps it |
|---|---|---|
| `CustomerProfile` gives account id, name, occupation, risk rating, PEP flag, last review date | The same facts available to an investigation | A Gold "subject profile" view joins `account_holder`, `customer`, current or point-in-time `kyc_profile`. Names are added only for people with permission (see D-047) |
| If Salesforce cannot be queried, it is listed in `missing_sources`; if it answers with no record, a "no profile" warning is added | **"Source failed" and "no profile" stay different** | The profile reader reports source failure separately from an empty result; `completeness_gap` records failures |
| More than one record for an account raises `EntityResolutionError` | Never silently pick a person | This changes meaning: several holders are now legitimate. The reader must return **all** holders with their roles, and raise only for a broken state, such as two `PRIMARY` holders at one time |
| `resolve_entity` checks that every record belongs to the requested account | The same safety check | Check that every returned record links to the requested account or its holders |
| A missing `Is_PEP__c` becomes `False` (`normalize_profile`) | Do **not** keep this | Missing stays unknown |
| The model sees name, occupation, risk rating, PEP and review date | The narrative must still say who the account holder is | The model receives a placeholder for the name; code inserts the real name after the model finishes (D-047). Free text is not sent until redaction exists |

## 4. Data dependencies to preserve
| Dependency | Today (verified in Phase 0) | In the new design |
|---|---|---|
| `account_id` joins the three systems | All 2,103 profiles and all 4,469 case accounts exist among the 21,469 transaction accounts | Foreign keys from account_holder and investigation_case_account to `silver.account`, tested by the pipeline |
| Which accounts have a profile | The evaluation picks only profiled accounts (`evaluation/dataset.py`) | Every new customer has a KYC profile; missing profiles are generated on purpose as data-quality cases |
| Demo accounts `ACC-H-*` in all three systems | Added by `seed_high_risk_accounts.py` | They stay in the existing version only |
| The existing version reads Salesforce on every investigation | Live dependency of `main` | Nothing in Salesforce is changed while that version is kept (D-036) |

## 5. Code and settings that depend on Salesforce (to change only on the new path, in later phases)
`ingestion/models.py` (`CustomerProfile`, the shape other code relies on), `ingestion/__init__.py` (exports it), `ingestion/sources.py` (`SalesforceSource`), `ingestion/pipeline.py`, `ingestion/normalize.py`, `ingestion/retry.py`, `agents/evidence.py`, `config.py`, `dbx/runtime.py` (secret names), `evaluation/dataset.py` (which accounts have profiles), `databricks.yml`, `scripts/dbx_deploy.py`, `scripts/put_databricks_secrets.py`, `.github/workflows/deploy.yml`, `.env.example`, `requirements-core.txt`, the two data scripts, and the tests that mention Salesforce.

**Design for the switch:** the new code asks a "profile source" interface for facts. Its Databricks version reads Gold; the Salesforce version stays only in the existing code. A test must show the new path runs with all Salesforce settings removed.

## 6. The other two old sources (for reference)
| Old data | New home | Reuse the records? |
|---|---|---|
| `workspace.aml_copilot.transactions` (99,502 rows; one account, one optional counterparty, amount as a floating-point number, time as text) | `silver.payment_transaction` | No: they give away the answers (IMPLEMENTATION_STATUS.md 7.4). The old table is not touched |
| Supabase `case_history` (47,475 rows) | `silver.investigation_case_history` + `investigation_case_account` | No: outcomes follow the account group, and only 8 different note texts. The old table is not touched |
