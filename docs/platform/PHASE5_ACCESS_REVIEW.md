# Phase 5, stage 5S: who can reach what (read-only look, 2026-12-05)

**Status: looked, nothing changed. The owner accepted the proposal on 2026-12-05** ("Accept the access recommendation, save it, and write the Gold explanation."; D-120). The owner asked for the look with "Accept 5B, commit and push, then do the access look." Any change to permissions or settings needs a new approval.

How it was done: read-only requests to the Databricks workspace (no compute, no commands run on data). No secret value, address or id is copied here, because this repository is public.

Words used: a **grant** is a permission given to someone. A **service account** is a login used by a program, not a person. The **owner** of an object can always read and change it.

## What was found
| Question | Found |
|---|---|
| How many people have access | One: the owner, who is also the workspace administrator and owns every platform catalog, area and file folder |
| Has anyone else been given anything on the new platform | No. No grant on the 4 platform catalogs, on any area of the current one, on its file folders, or on any of 235 tables and views |
| The old app's two service accounts | No grant on any platform catalog. They can use parts of the old app's own data (grants on 5 of its 10 tables, some allowing changes); one of them may start one job |
| Who may use the SQL query engine | The owner, administrators, and everyone in the workspace's general user group, which includes those service accounts. Using it spends the shared free daily quota; it gives no data by itself |
| Secrets | Two stores of secrets; only the owner can manage them. Only names were looked at |
| The owner's access token | One, and it has an expiry date |
| The old app and other jobs | The old app is stopped. Its daily job succeeded on each of the last four days, including 2026-12-05 |

## Where sensitive data sits
Keeping sensitive facts in `gold_sensitive` separates them in Gold only. The same facts, and more, are also here:

| Place | What it holds |
|---|---|
| `gold_sensitive` | public-office flag, occupation, income, source of funds, two income ratios |
| `silver.kyc_profile` | public-office flag, occupation, income, source of funds, **in the general Silver area** |
| `silver_restricted` | names, birth dates, addresses; rejected rows as received |
| `bronze` raw tables | names, birth dates, identity numbers, e-mail, address, income, as received |
| `landing` file folders | the original files, with the same |
| `eval` area and its file folder | the answer key |

All data is made up. In a real bank each of these would need its own restriction.

## What table details reveal without reading the table
Databricks keeps automatic statistics about tables. Table details hold the **lowest and highest value** of income and of the public-office flag (`gold_sensitive`, `silver.kyc_profile`) and of birth date (`silver_restricted.customer_pii`). The raw Bronze text tables keep none for those columns. The values themselves were not read. Anyone allowed to see a table's details could see them; today that is only the owner.

## Not established
- Whether this free edition really **refuses** a limited account was not tested: there is no limited account on the platform to test with. (Grants do exist for the old app's service accounts.)
- Whether turning automatic statistics off also removes values already kept: UNKNOWN.

## Proposal (accepted)
1. **Change nothing now.** Only the owner can reach the platform, and an owner cannot be shut out of their own objects, so there is nothing to take away.
2. **Rule for every future account** (the detection job in Phase 6, AI helpers later), applied and tested when the account is first made, with the owner's approval:
   - only what it needs from `gold`;
   - nothing from `gold_sensitive`, `silver_restricted`, `bronze`, `landing` or `eval`;
   - never `silver.kyc_profile` itself: a view of it without the four sensitive columns;
   - AI helpers read views, never base tables;
   - after granting, a test that a forbidden read is really refused.
3. **Optional now, not recommended while the data is made up:** turn automatic statistics off for `gold_sensitive` and `silver_restricted`. It is a settings change, may need compute, and its effect on values already kept is unknown.
