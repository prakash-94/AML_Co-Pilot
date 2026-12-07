# Capacity worksheet: c6-dev (6,000 customers, 24 batches of 250)

Written by `aml_platform/generator/c6/capacity.py` from the development templates and the real population of a development seed, built in memory only (no payment made, nothing written).
Plan: 20 laundering and 40 look-alike scenarios for each of 12 typologies = 720 scenarios; laundering shared evenly over templates 1 to 4, look-alikes over families 1 to 5.

## Customers the plan needs

**All 720 scenarios: 857 fewest, 900 average, 943 most customers** of 6,000 (15.0% on average). A customer takes part in at most one scenario.

| Typology | Scenarios | Fewest | Average | Most |
|---|---|---|---|---|
| STRUCTURING | 60 | 60 | 60 | 60 |
| LAYERING | 60 | 118 | 130 | 143 |
| MONEY_MULE | 60 | 119 | 150 | 180 |
| FUNNEL_ACCOUNT | 60 | 70 | 70 | 70 |
| SHELL_COMPANY | 60 | 70 | 70 | 70 |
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
| STRUCTURING | L4 | sole_trader | 8 | 1 | 8 | 8 | 8 |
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
| SHELL_COMPANY | T4 | shell_like | 5 | 1 | 5 | 5 | 5 |
| SHELL_COMPANY | L1 | shell_like | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L2 | company | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L3 | company | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L4 | shell_like | 8 | 1 | 8 | 8 | 8 |
| SHELL_COMPANY | L5 | company | 8 | 1 | 8 | 8 | 8 |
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
| CASH_INTENSIVE | T3 | sole_trader | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | T4 | cash_business | 5 | 1 | 5 | 5 | 5 |
| CASH_INTENSIVE | L1 | sole_trader | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L2 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L3 | sole_trader | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L4 | cash_business | 8 | 1 | 8 | 8 | 8 |
| CASH_INTENSIVE | L5 | sole_trader | 8 | 1 | 8 | 8 | 8 |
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
| SANCTIONS_EVASION | T2 | person | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | T3 | person | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | T4 | person | 5 | 1 | 5 | 5 | 5 |
| SANCTIONS_EVASION | L1 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L2 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L3 | person | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L4 | trader | 8 | 1 | 8 | 8 | 8 |
| SANCTIONS_EVASION | L5 | person | 8 | 1 | 8 | 8 | 8 |

## Customers that exist, by kind

| Kind | Needed (fewest / average / most) | Exist in all | Fewest in a batch | Average per batch |
|---|---|---|---|---|
| any | 70 / 82 / 95 | 6,000 | 250 | 250.0 |
| person | 343 / 351 / 359 | 5,250 | 218 | 218.8 |
| company | 60 / 60 / 60 | 750 | 31 | 31.2 |
| person_with_income | 82 / 82 / 82 | 5,250 | 218 | 218.8 |
| modest_spender | 20 / 20 / 20 | 5,059 | 207 | 210.8 |
| recent_joiner | 76 / 98 / 121 | 1,594 | 53 | 66.4 |
| multi_account | 13 / 13 / 13 | 3,322 | 125 | 138.4 |
| shell_like | 36 / 36 / 36 | 273 | 10 | 11.4 |
| trader | 89 / 89 / 89 | 192 | 8 | 8.0 |
| cash_business | 31 / 31 / 31 | 264 | 11 | 11.0 |
| sole_trader | 37 / 37 / 37 | 681 | 22 | 28.4 |

## Placing every scenario

The generator's planner placed the scenarios over the 24 batches, rarest kind of customer first: **720 placed, 0 found no customers** (892 customers used).

What if the share of companies were different (a what-if only; nothing is changed):

| Share of companies | Placed | Found no customers | Customer-type clue, scenario against ordinary |
|---|---|---|---|
| 5.0% | 712 | 8 | 0.609 |
| 10.0% | 720 | 0 | 0.585 |
| 15.0% | 720 | 0 | 0.558 |

## Outside parties the templates ask for

| Party kind (category, type, foreign) | Most one scenario needs | Fewest in any batch |
|---|---|---|
| ('ART', None, None) | 1 | 4 |
| ('GENERAL_RETAIL', None, None) | 3 | 28 |
| ('IMPORT_EXPORT', 'BUSINESS', None) | 1 | 24 |
| ('IMPORT_EXPORT', None, None) | 3 | 24 |
| ('IMPORT_EXPORT', None, True) | 2 | 18 |
| ('JEWELLERY', None, None) | 2 | 4 |
| ('LUXURY_GOODS', None, None) | 1 | 5 |
| ('MONEY_SERVICES', None, True) | 1 | 4 |
| ('PAYROLL', None, None) | 1 | 7 |
| ('PROFESSIONAL_SERVICES', None, None) | 3 | 16 |
| ('PROFESSIONAL_SERVICES', None, True) | 1 | 6 |
| ('REAL_ESTATE', None, None) | 1 | 10 |
| ('UTILITIES', None, None) | 1 | 7 |
| ('VEHICLES', None, None) | 1 | 5 |
| (None, 'BUSINESS', None) | 3 | 57 |
| (None, 'FINANCIAL_INSTITUTION', None) | 1 | 4 |
| (None, 'FINANCIAL_INSTITUTION', True) | 1 | 4 |
| (None, 'PERSON', None) | 18 | 41 |

## What customer type alone says (limit 0.60, D-146)

The full population is counted here. The grouped, repeated-split test of D-146 is step 7.

| Comparison | Share of companies in each group | Area under the curve |
|---|---|---|
| Scenario customers against ordinary customers | 24.6% against 10.4% | 0.571 |
| Laundering customers against look-alike customers | 22.2% against 26.3% | 0.520 |

## New accounts

88 accounts play stories about new accounts; at the story's start they are 3 to 58 days old (middle value 25).

## Sharing of outside entities between scenarios of different typologies

Cap: 72 of 720 scenarios may take part, counting both sides of a link (at most 36 links). Scenarios whose template names an outside entity that could be shared: 423. By kind of entity: BUSINESS 28, COUNTERPARTY 415, DEVICE 13, WALLET 60.
Links planned by the generator: 31 (62 scenarios), by kind of entity: COUNTERPARTY 31.


## The second development dataset (seed 62000001), the same recipe

720 placed, 0 found no customers at the recipe's 12.5% companies. Customer-type clue: 0.570 (scenario against ordinary), 0.522 (laundering against look-alike). Planned links: 27. What-ifs: 5.0% companies: 715 placed, 5 found no customers; 10.0% companies: 720 placed, 0 found no customers.

## What this means

- **Overall the plan fits.** The 720 scenarios need about 900 of the 6,000 customers (15%); the rest stay ordinary customers.
- **Every scenario found its customers** at the recipe's share of companies, for both development seeds.
- **Outside parties are enough:** every kind the templates ask for exists in every batch, in the numbers needed.
- **Sharing:** at most 72 scenarios may take part (36 links); customers are never shared between scenarios.
- **Not shown:** this worksheet places customers only. Whether the activity itself keeps every promise is checked when data is generated; whether payment volumes and other clues stay inside their limits is step 7.
