# Capacity worksheet: c6-dev (6,000 customers, 24 batches of 250)

Written by `aml_platform/generator/c6/capacity.py` from the development templates and the real population of a development seed, built in memory only (no payment made, nothing written).
Plan: 20 laundering and 40 look-alike scenarios for each of 12 typologies = 720 scenarios; laundering shared evenly over templates 1 to 4, look-alikes over families 1 to 5.

## Customers the plan needs

**All 720 scenarios: 870 fewest, 913 average, 956 most customers** of 6,000 (15.2% on average). A customer takes part in at most one scenario.

| Typology | Scenarios | Fewest | Average | Most |
|---|---|---|---|---|
| STRUCTURING | 60 | 60 | 60 | 60 |
| LAYERING | 60 | 118 | 130 | 143 |
| MONEY_MULE | 60 | 119 | 150 | 180 |
| FUNNEL_ACCOUNT | 60 | 70 | 70 | 70 |
| SHELL_COMPANY | 60 | 83 | 83 | 83 |
| TRADE_BASED | 60 | 60 | 60 | 60 |
| CASH_INTENSIVE | 60 | 60 | 60 | 60 |
| CRYPTO_CYCLING | 60 | 60 | 60 | 60 |
| REAL_ESTATE | 60 | 60 | 60 | 60 |
| LUXURY_ASSET | 60 | 60 | 60 | 60 |
| HAWALA | 60 | 60 | 60 | 60 |
| SANCTIONS_EVASION | 60 | 60 | 60 | 60 |

By template (scenarios, customers each, customers in all):

| Typology | Template | Kind of customer | Scenarios | Each | Fewest | Average | Most |
|---|---|---|---|---|---|---|---|
| STRUCTURING | T1 | person | 5 | 1 | 5 | 5 | 5 |
| STRUCTURING | T2 | person | 5 | 1 | 5 | 5 | 5 |
| STRUCTURING | T3 | person | 5 | 1 | 5 | 5 | 5 |
| STRUCTURING | T4 | multi_account | 5 | 1 | 5 | 5 | 5 |
| STRUCTURING | L1 | person | 8 | 1 | 8 | 8 | 8 |
| STRUCTURING | L2 | person | 8 | 1 | 8 | 8 | 8 |
| STRUCTURING | L3 | person | 8 | 1 | 8 | 8 | 8 |
| STRUCTURING | L4 | cash_business | 8 | 1 | 8 | 8 | 8 |
| STRUCTURING | L5 | person | 8 | 1 | 8 | 8 | 8 |
| LAYERING | T1 | any | 5 | 3 | 15 | 15 | 15 |
| LAYERING | T2 | any | 5 | 6 to 10 | 30 | 40 | 50 |
| LAYERING | T3 | any | 5 | 3 to 4 | 15 | 17.5 | 20 |
| LAYERING | T4 | any | 5 | 2 | 10 | 10 | 10 |
| LAYERING | L1 | person | 8 | 1 | 8 | 8 | 8 |
| LAYERING | L2 | person | 8 | 2 | 16 | 16 | 16 |
| LAYERING | L3 | multi_account | 8 | 1 | 8 | 8 | 8 |
| LAYERING | L4 | company | 8 | 1 | 8 | 8 | 8 |
| LAYERING | L5 | trader | 8 | 1 | 8 | 8 | 8 |
| MONEY_MULE | T1 | recent_joiner | 5 | 1 | 5 | 5 | 5 |
| MONEY_MULE | T2 | recent_joiner | 5 | 5 to 12 | 25 | 42.5 | 60 |
| MONEY_MULE | T3 | recent_joiner | 5 | 1 | 5 | 5 | 5 |
| MONEY_MULE | T4 | recent_joiner | 5 | 4 to 6 | 20 | 25 | 30 |
| MONEY_MULE | L1 | person | 8 | 2 to 4 | 16 | 24 | 32 |
| MONEY_MULE | L2 | recent_joiner | 8 | 1 | 8 | 8 | 8 |
| MONEY_MULE | L3 | person | 8 | 1 | 8 | 8 | 8 |
| MONEY_MULE | L4 | person | 8 | 3 | 24 | 24 | 24 |
| MONEY_MULE | L5 | person | 8 | 1 | 8 | 8 | 8 |
| FUNNEL_ACCOUNT | T1 | person | 5 | 1 | 5 | 5 | 5 |
| FUNNEL_ACCOUNT | T2 | person | 5 | 3 | 15 | 15 | 15 |
| FUNNEL_ACCOUNT | T3 | person | 5 | 1 | 5 | 5 | 5 |
| FUNNEL_ACCOUNT | T4 | person | 5 | 1 | 5 | 5 | 5 |
| FUNNEL_ACCOUNT | L1 | person | 8 | 1 | 8 | 8 | 8 |
| FUNNEL_ACCOUNT | L2 | person | 8 | 1 | 8 | 8 | 8 |
| FUNNEL_ACCOUNT | L3 | person | 8 | 1 | 8 | 8 | 8 |
| FUNNEL_ACCOUNT | L4 | person | 8 | 1 | 8 | 8 | 8 |
| FUNNEL_ACCOUNT | L5 | person | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | T1 | shell_like | 5 | 1 | 5 | 5 | 5 |
| SHELL_COMPANY | T2 | shell_like | 5 | 1 | 5 | 5 | 5 |
| SHELL_COMPANY | T3 | company | 5 | 3 | 15 | 15 | 15 |
| SHELL_COMPANY | T4 | shell_like | 5 | 2 | 10 | 10 | 10 |
| SHELL_COMPANY | L1 | shell_like | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L2 | company | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L3 | company | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L4 | shell_like | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L5 | company | 8 | 2 | 16 | 16 | 16 |
| TRADE_BASED | T1 | trader | 5 | 1 | 5 | 5 | 5 |
| TRADE_BASED | T2 | trader | 5 | 1 | 5 | 5 | 5 |
| TRADE_BASED | T3 | trader | 5 | 1 | 5 | 5 | 5 |
| TRADE_BASED | T4 | trader | 5 | 1 | 5 | 5 | 5 |
| TRADE_BASED | L1 | trader | 8 | 1 | 8 | 8 | 8 |
| TRADE_BASED | L2 | trader | 8 | 1 | 8 | 8 | 8 |
| TRADE_BASED | L3 | trader | 8 | 1 | 8 | 8 | 8 |
| TRADE_BASED | L4 | trader | 8 | 1 | 8 | 8 | 8 |
| TRADE_BASED | L5 | trader | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | T1 | cash_business | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | T2 | cash_business | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | T3 | cash_business | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | T4 | cash_business | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | L1 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L2 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L3 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L4 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L5 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CRYPTO_CYCLING | T1 | person | 5 | 1 | 5 | 5 | 5 |
| CRYPTO_CYCLING | T2 | person | 5 | 1 | 5 | 5 | 5 |
| CRYPTO_CYCLING | T3 | person | 5 | 1 | 5 | 5 | 5 |
| CRYPTO_CYCLING | T4 | person | 5 | 1 | 5 | 5 | 5 |
| CRYPTO_CYCLING | L1 | person | 8 | 1 | 8 | 8 | 8 |
| CRYPTO_CYCLING | L2 | person | 8 | 1 | 8 | 8 | 8 |
| CRYPTO_CYCLING | L3 | person | 8 | 1 | 8 | 8 | 8 |
| CRYPTO_CYCLING | L4 | person | 8 | 1 | 8 | 8 | 8 |
| CRYPTO_CYCLING | L5 | person | 8 | 1 | 8 | 8 | 8 |
| REAL_ESTATE | T1 | person_with_income | 5 | 1 | 5 | 5 | 5 |
| REAL_ESTATE | T2 | shell_like | 5 | 1 | 5 | 5 | 5 |
| REAL_ESTATE | T3 | person_with_income | 5 | 1 | 5 | 5 | 5 |
| REAL_ESTATE | T4 | recent_joiner | 5 | 1 | 5 | 5 | 5 |
| REAL_ESTATE | L1 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| REAL_ESTATE | L2 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| REAL_ESTATE | L3 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| REAL_ESTATE | L4 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| REAL_ESTATE | L5 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| LUXURY_ASSET | T1 | modest_spender | 5 | 1 | 5 | 5 | 5 |
| LUXURY_ASSET | T2 | modest_spender | 5 | 1 | 5 | 5 | 5 |
| LUXURY_ASSET | T3 | modest_spender | 5 | 1 | 5 | 5 | 5 |
| LUXURY_ASSET | T4 | modest_spender | 5 | 1 | 5 | 5 | 5 |
| LUXURY_ASSET | L1 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| LUXURY_ASSET | L2 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| LUXURY_ASSET | L3 | company | 8 | 1 | 8 | 8 | 8 |
| LUXURY_ASSET | L4 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| LUXURY_ASSET | L5 | person_with_income | 8 | 1 | 8 | 8 | 8 |
| HAWALA | T1 | person | 5 | 1 | 5 | 5 | 5 |
| HAWALA | T2 | person | 5 | 1 | 5 | 5 | 5 |
| HAWALA | T3 | person | 5 | 1 | 5 | 5 | 5 |
| HAWALA | T4 | trader | 5 | 1 | 5 | 5 | 5 |
| HAWALA | L1 | person | 8 | 1 | 8 | 8 | 8 |
| HAWALA | L2 | person | 8 | 1 | 8 | 8 | 8 |
| HAWALA | L3 | trader | 8 | 1 | 8 | 8 | 8 |
| HAWALA | L4 | recent_joiner | 8 | 1 | 8 | 8 | 8 |
| HAWALA | L5 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | T1 | company | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | T2 | company | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | T3 | person | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | T4 | person | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | L1 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L2 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L3 | company | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L4 | trader | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L5 | company | 8 | 1 | 8 | 8 | 8 |

## Customers that exist, by kind

| Kind | Needed (fewest / average / most) | Exist in all | Fewest in a batch | Average per batch |
|---|---|---|---|---|
| any | 70 / 82 / 95 | 6,000 | 250 | 250.0 |
| person | 322 / 330 / 338 | 5,712 | 238 | 238.0 |
| company | 89 / 89 / 89 | 288 | 12 | 12.0 |
| person_with_income | 82 / 82 / 82 | 5,712 | 238 | 238.0 |
| modest_spender | 20 / 20 / 20 | 5,506 | 226 | 229.4 |
| recent_joiner | 76 / 98 / 121 | 859 | 27 | 35.8 |
| multi_account | 13 / 13 / 13 | 3,628 | 141 | 151.2 |
| shell_like | 41 / 41 / 41 | 103 | 4 | 4.3 |
| trader | 89 / 89 / 89 | 72 | 3 | 3.0 |
| cash_business | 68 / 68 / 68 | 120 | 5 | 5.0 |

## Placing every scenario

Scenarios dealt over the 24 batches and placed scarcest kind first: **691 placed, 29 found no customers** (877 customers used).

| Typology | Template | Scenarios that found no customers |
|---|---|---|
| SHELL_COMPANY | L2 | 1 |
| SHELL_COMPANY | L5 | 1 |
| SHELL_COMPANY | T3 | 2 |
| SHELL_COMPANY | T4 | 3 |
| STRUCTURING | L4 | 1 |
| TRADE_BASED | L1 | 1 |
| TRADE_BASED | L2 | 2 |
| TRADE_BASED | L3 | 2 |
| TRADE_BASED | L4 | 4 |
| TRADE_BASED | L5 | 3 |
| TRADE_BASED | T1 | 2 |
| TRADE_BASED | T2 | 2 |
| TRADE_BASED | T3 | 3 |
| TRADE_BASED | T4 | 2 |

What if the share of companies were different (a what-if only; nothing is changed):

| Share of companies | Placed | Found no customers |
|---|---|---|
| 8% | 717 | 3 |
| 10% | 720 | 0 |
| 15% | 720 | 0 |
| 20% | 720 | 0 |

## Outside parties the templates ask for

| Party kind (category, type, foreign) | Most one scenario needs | Fewest in any batch |
|---|---|---|
| ('ART', None, None) | 1 | 2 |
| ('GENERAL_RETAIL', None, None) | 3 | 28 |
| ('IMPORT_EXPORT', 'BUSINESS', None) | 1 | 9 |
| ('IMPORT_EXPORT', None, None) | 3 | 9 |
| ('IMPORT_EXPORT', None, True) | 2 | 7 |
| ('JEWELLERY', None, None) | 2 | 2 |
| ('LUXURY_GOODS', None, None) | 1 | 3 |
| ('MONEY_SERVICES', None, True) | 1 | 4 |
| ('PAYROLL', None, None) | 1 | 7 |
| ('PROFESSIONAL_SERVICES', None, None) | 3 | 7 |
| ('PROFESSIONAL_SERVICES', None, True) | 1 | 1 |
| ('REAL_ESTATE', None, None) | 1 | 4 |
| ('UTILITIES', None, None) | 1 | 7 |
| ('VEHICLES', None, None) | 1 | 3 |
| (None, 'BUSINESS', None) | 3 | 27 |
| (None, 'FINANCIAL_INSTITUTION', None) | 1 | 4 |
| (None, 'FINANCIAL_INSTITUTION', True) | 1 | 4 |
| (None, 'PERSON', None) | 18 | 40 |

## Sharing of outside entities between scenarios of different typologies

Cap: 72 of 720 scenarios may take part, counting both sides of a link (at most 36 links). Scenarios whose template names an outside entity that could be shared: 423. By kind of entity: BUSINESS 28, COUNTERPARTY 407, DEVICE 13, WALLET 60.
No link is made in this step: links are made and checked in step 5.


## The second development dataset (seed 62000001), the same recipe

693 placed, 27 found no customers at the recipe's 5% companies. What-ifs: 7.5% companies: 720 placed, 0 found no customers; 10.0% companies: 720 placed, 0 found no customers.

## What this means

- **Overall the plan fits.** The 720 scenarios need about 913 of the 6,000 customers (15%); the rest stay ordinary customers.
- **The shortage is companies, not customers.** With 5% of customers being companies, 29 scenarios (seed 61000001) and 27 (seed 62000001) find no customer of the kind they need: traders, shell-like companies and cash businesses are few in each batch of 250.
- **A larger share of companies fixes it:** 10.0% is the smallest share tried here at which every scenario of seed 61000001 is placed (seed 62000001: 7.5%). This is a what-if only; changing the recipe is a decision for the owner at gate G2.
- **Outside parties are enough:** every kind the templates ask for exists in every batch, in the numbers needed.
- **Sharing:** the cap is 72 scenarios taking part (36 links); 423 scenarios have an outside entity that could be shared. Customers are never shared between scenarios.
- **Not shown:** this worksheet places customers only. It does not test that the activity of 720 scenarios fits the period together, or the load on one account; the dry-run (step 9) does the first, a later step the second.
