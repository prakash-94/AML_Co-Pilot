# Salesforce migration and retirement plan (PLAN ONLY - nothing has been changed)

Phase 1 field mapping and behaviour to preserve: [SALESFORCE_MAPPING.md](../design/SALESFORCE_MAPPING.md).

Facts come from the Phase 0 assessment (IMPLEMENTATION_STATUS.md section 5.3).

## Key point first
**The new platform can stop depending on Salesforce without deleting or disconnecting anything.** Because the owner keeps the existing version separate (D-036), and that version reads Salesforce on every investigation, **retiring Salesforce itself would break the existing version.** So "stop using it in the new platform" and "retire it" are two different steps.

## What is there to migrate
| Item | Value | Recommendation |
|---|---|---|
| `Customer_Profile__c` | 2,103 synthetic records, 6 business fields | Do **not** carry into the new dataset: the values give away test answers (finding 7.3), there is no customer id, and the new data will be generated fresh |
| Standard objects (accounts, contacts, leads, cases, opportunities) | 13 to 31 records each, not read by the code | Out of scope. Ownership and origin not checked: do not touch |
| Automation | No triggers or validation rules on the object; one flow definition in the org, not checked | Check the flow before any retirement |

Optional: an archive copy of the 2,103 records for reproducing old results. It would hold names (synthetic) and must not be committed to the public repository without approval.

## Code that depends on Salesforce
| File | Dependency |
|---|---|
| `aml_copilot/ingestion/sources.py` | `SalesforceSource` (the query) |
| `aml_copilot/ingestion/pipeline.py`, `normalize.py` | Uses the source, maps field names, reports it as missing when down |
| `aml_copilot/ingestion/retry.py` | Salesforce retry rules |
| `aml_copilot/agents/evidence.py` | Prompt says "none found in Salesforce" |
| `aml_copilot/config.py`, `dbx/runtime.py` | Settings and secret names |
| `aml_copilot/evaluation/dataset.py` | Test sample assumes which accounts have profiles |
| `databricks.yml`, `scripts/dbx_deploy.py`, `scripts/put_databricks_secrets.py`, `.github/workflows/deploy.yml`, `.env.example`, `requirements-core.txt` | Deployment settings, secrets, library |
| `seed_high_risk_accounts.py`, `generate_salesforce_customers.py` | Data scripts that write to Salesforce |
| Tests: `test_ingestion`, `test_retry`, `test_seed_high_risk`, `test_dbx`, `test_evidence_agent`, `test_expansion`, `test_investigation`, `test_narrative_agent` | Mention Salesforce; to be reviewed file by file |
| `README.md`, `docs/databricks.md`, `FLOW.md`, `CLAUDE.md` | Documentation |

(Three typology documents mention the word only in passing; they need no change.)

## Stages (each needs approval; each can be undone until stage 5)
| Stage | When | What | Gate to move on |
|---|---|---|---|
| 1. Design | Phase 1 | Design customer, KYC and account tables in Databricks with a customer id; map every old field to a new one | Owner approves the model |
| 2. Build apart | Phases 2 to 5 | Generate new KYC data straight into Databricks. No Salesforce reads or writes on the new path | Gold customer profile passes its data checks |
| 3. Switch the new path | Phases 6 to 9 | New code reads profiles through one "profile source" interface backed by Databricks | A test proves the new path runs with Salesforce settings removed |
| 4. Remove from the new version | After Phase 9 | On the branch only: remove the Salesforce code, settings, library and tests that no longer apply, explaining any removed tests in DECISIONS.md | Full test suite passes; test count rule followed |
| 5. Retire the system (optional) | Only when the owner retires the **existing** version too | Archive if wanted, revoke the integration user's token, reset the password, remove the secrets. Deleting records is a separate explicit approval | Nothing running reads Salesforce |

Rules: no record is deleted and no integration disconnected before the owner explicitly approves that exact action.

## Worth doing regardless (needs approval, not part of Phase 0)
The code signs in as a System Administrator. A dedicated read-only integration user would follow least privilege. It is an account change in Salesforce, so the owner would make it.

## "Why only about 2,000 customers?"
See IMPLEMENTATION_STATUS.md section 7.1: query paging, how the data was loaded, and a 5 MB storage ceiling. Moving customer data to Databricks removes the storage ceiling for this project; new limits there are still unverified.
