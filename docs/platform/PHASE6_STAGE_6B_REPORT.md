# Stage 6B report: the Gold enhancement and the nine other patterns

Date: 2026-12-06. Branch: `production-hardening`. Nothing was run in Databricks. Nothing was deployed. `main` was not touched. All data is made up. The same author wrote the data and the rules, so none of this says how a real bank would do.

## 1. What you approved, and what was done

| Your point | What was done |
|---|---|
| 1. Freeze D3, do not tune on E or F | The three old patterns' rules are pinned by a test (a fingerprint of every condition, limit, point and kind of evidence). E and F were not opened again. |
| 2. Keep E and F as sealed benchmarks | Untouched. Their results stay as recorded in D-134. |
| 3 and 4. Gold near-limit counts over shorter windows, backward compatible | `near_cash_count_30d` and `near_cash_count_7d` added next to the 90-day count (D-135). See section 2. |
| 5. Stage 6B: the nine other patterns, including cash-intensive | Funnel, shell company, trade-based, cash-intensive, crypto, real estate, luxury, hawala, sanctions (D-136). |
| 6. Each pattern evaluated on its own | Section 4. Precision, recall, false-positive rate, false negatives, and the evidence each cites. |
| 7. Labels separate from detection inputs | Only `detection/evaluation/` reads the answer key; a test still enforces it. The new diagnosis program refuses every dataset except A and B. |
| 8. Do not claim all twelve are validated | Not claimed. Section 5. |
| 9. Nothing in Databricks | Nothing ran there. A step `gold3` is described but not run. |
| 10. Only `production-hardening` | Yes. |

## 2. The Gold enhancement and why it is compatible

- Two new window totals, with the same definition as the 90-day one: Gold's `account_window` and `customer_window` and the customer pattern values (`typology_indicator`) now also hold the number of cash deposits just under the reporting limit in the last 30 days and the last 7 days.
- No existing column, row, table or definition changed. The feature-set version stays F1 because no existing value changed.
- A table made by an earlier build lacks the new columns. `tables.add_missing_columns` adds them (as columns that may be empty for old rows) and nothing else; a test shows a table losing no row and no column. The same function ran for real when the development datasets' Gold was rebuilt from the older saved one: the new build 2 sits beside build 1.
- The second, independent calculator was taught the new counts, and a hand-worked test checks them on the practice rows (for example 1 May and 12 May deposits give 7-day counts of 1, 30-day counts of 1 and 2).
- For Databricks, a step `gold3` is described with the same row counts and 440 described columns instead of 434. The recorded run `gold2` keeps its own numbers. Running `gold3` needs your separate approval.
- Not used by the frozen rules: structuring (D3) does not read the new counts. A structuring version that does would be new and needs new sealed data. Only the cash-intensive rule reads the 30-day count.

## 3. What was built for the nine patterns

| Pattern | Rule | What it needs (required) | Supporting signs | What a finding cites |
|---|---|---|---|---|
| Funnel account | FUN-I1 | Cash paid in in 3 or more regions, most money out within 48 hours, 2 or fewer payees | many payers, cash, many cash places, 3 or more people handing in cash | cash deposits and the quick payments out |
| Shell company | SHE-I1 | A company, most money out within 48 hours, 3 or fewer declared staff | young company, shared address, owner companies, high-risk-country owners, balanced money | the quick payments out |
| Trade-based | TRA-I1 | A company with invoices, a price 1.5 times the usual or more | priced above or below range, overpaid, part shipped | none (the invoice facts are the evidence, values stored with the finding) |
| Cash-intensive | CAS-I1 | A company, cash 2.5 times what it declared | mostly cash, near-limit bursts (30 days), moved on, many regions, few staff, shared address | the cash deposits |
| Crypto cycling | CRY-I1 | At least 10,000 dollars of crypto bought and then sent on | swaps, mixing service, sent abroad, quick turnaround | none (values stored) |
| Real estate | REA-I1 | 50,000 dollars to property sellers and at least 3 times expected volume | several payers, balanced month, cash, crypto proceeds, high-risk country | the payments to property sellers |
| Luxury assets | LUX-I1 | 15,000 dollars to luxury sellers and at least 1.5 times expected volume | cash, crypto proceeds, high-risk country | the payments to luxury sellers |
| Hawala | HAW-I1 | 6,000 dollars to or from money-service businesses | many payers, many payees, cash, sent abroad, stays briefly | the money-service and cross-border payments |
| Sanctions | SAN-N1, SAN-O1, SAN-C1, SAN-I1 | Own name, an owner's name, or a company paid or paying is close to a listed name; or 25,000 dollars to high-risk countries | same name, high-risk money, new parties | the list entries (type WATCHLIST) and the high-risk payments |

Name screening is a separate step and the only code that reads names. It saves ids, a score and a kind of match, never a name; two tests enforce both. A customer is blocked on the fast path only when their own name is a confirmed match to an entry still on the list. The nine patterns are judged on the slow path from month-end values; the fast path still judges only the three old patterns.

*(Note added 2026-12-08: that name-based block was removed by detector D5, D-143. A name never blocks now.)*

## 4. Results, each pattern on its own

Sealed datasets C and D (never examined for these nine patterns; each scored once; rules frozen and pushed before). Customers right / false alarms / missed. Pooled over both datasets: 6 stories per pattern.

| Pattern | C any finding | D any finding | Pooled precision | Pooled recall | False-positive rate C, D | Missed (pooled) | At HIGH, pooled right / false / missed |
|---|---|---|---|---|---|---|---|
| Funnel accounts | 1 / 9 / 3 | 1 / 5 / 2 | 0.125 | 0.286 | 0.002, 0.001 | 5 | 2 / 14 / 5 |
| Shell companies | 3 / 49 / 1 | 4 / 50 / 0 | 0.066 | 0.875 | 0.008, 0.008 | 1 | 0 / 22 / 8 |
| Trade-based | 2 / 4 / 1 | 2 / 5 / 1 | 0.308 | 0.667 | 0.001, 0.001 | 2 | 0 / 1 / 6 |
| Cash-intensive | 3 / 21 / 1 | 1 / 36 / 2 | 0.066 | 0.571 | 0.004, 0.006 | 3 | 3 / 46 / 4 |
| Crypto cycling | 1 / 19 / 3 | 3 / 19 / 1 | 0.095 | 0.500 | 0.003, 0.003 | 4 | 0 / 14 / 8 |
| Real estate | 3 / 45 / 0 | 1 / 48 / 2 | 0.041 | 0.667 | 0.007, 0.008 | 2 | 0 / 15 / 6 |
| Luxury assets | 2 / 51 / 2 | 3 / 69 / 0 | 0.040 | 0.714 | 0.009, 0.011 | 2 | 1 / 7 / 6 |
| Hawala | 2 / 9 / 1 | 3 / 9 / 0 | 0.217 | 0.833 | 0.002, 0.002 | 1 | 4 / 8 / 2 |
| Sanctions evasion | 3 / 132 / 0 | 3 / 153 / 0 | 0.021 | 1.000 | 0.022, 0.025 | 0 | 5 / 186 / 1 |

All twelve patterns together, customers whose combined risk score is HIGH: C 25 / 138 / 29 (precision 0.153, recall 0.463, false-positive rate 0.023); D 23 / 160 / 30 (0.126, 0.434, 0.027). Fast path, laundering payments held before they went / other payments held: C 15 of 279 and 455 of 118,152; D 12 of 290 and 113 of 118,160.

Development datasets A and B (the rules were refined on these, so they are not tests): A combined HIGH 28 / 147 / 22 (0.160, 0.560); B 20 / 156 / 32 (0.114, 0.385). The scores of the old three patterns (D3) on E and F are in D-134 and have not changed.

## 5. What this means

- **Usable leads:** hawala (pooled 4 right and 8 false alarms at HIGH) and trade-based (4 of 6 stories with 9 false alarms, though none reaches HIGH because a price far out of line is a finding on its own).
- **Too noisy:** shell companies, real estate, luxury assets and sanctions flag 45 to 153 ordinary customers per dataset. Their innocent look-alikes (start-ups, ordinary home buyers, wealthy buyers, common names) look the same in the facts Gold holds. Sanctions finds every laundering customer but a company a customer deals with is often close in name to a listed one; dates of birth or countries would be needed.
- **Missing most stories:** funnel accounts (a funnel that collects in one month and sends in the next shows both signs at no single month end) and crypto cycling.
- **Cash-intensive** now exists, as asked. At HIGH it found 3 of 7 laundering customers with 46 false alarms.
- **The whole queue:** with twelve patterns the HIGH queue has precision 0.13 to 0.15 and recall 0.43 to 0.46; it holds 138 and 160 false alarms on C and D (D2, with three patterns, had 49 and 65 on the same datasets).
- **Not claimed:** that all twelve patterns are validated. Each was measured on its own, on 6 stories per pattern; all nine have a precision of 0.31 or less. Validation would need more stories per pattern, a real bank's data and its investigators' verdicts.

## 6. How the rules were made without fitting them to the answers

1. First version written from the typology notes and general descriptions, committed before any scoring (`eeef7b6`).
2. A diagnosis program (development datasets A and B only; it refuses every other dataset, tested) showed which signs made each rule fire, who was flagged, and how far each rule got on each laundering story. Changes were chosen by mechanism, for example "a funnel pays 2 or fewer payees", not by raising limits. All variants tried are in D-137.
3. Rules frozen, 1,631 tests passed on a clean copy, pushed (`912443f`), then C and D scored once each.
4. Limits of this: each change came from 3 stories per pattern per dataset and a few dozen ordinary customers; one value was picked among two or three tried; the same author wrote the data.

## 7. Checks run

- Full test suite on a clean copy of the frozen commit: 1,631 passed (1,609 before; 22 new tests in the detection and Gold test files); `ruff` clean.
- The fast path equals Gold on every compared fact on all four datasets (A 2,243,126, B 2,221,691, C 2,220,208, D 2,229,592; 0 different).
- Deliberate breakage of the new nine-pattern rules (breaking the code on purpose to see whether a test notices): Not measured yet. It was done for the stage 6A rules and the D3 changes (D-133).

## 8. Not done and what needs you

- Databricks: `gold3` and any detection run there need your separate approval.
- The nine patterns are not judged on the fast path.
- Counterparty screening is by company name only; people who are outside parties have no names in the data.
- Trade and crypto findings cite no payments or invoices yet (only stored values).
- A business that structures cash is judged only by the cash-intensive rule (cash against what it declared); a business within its declared cash is not caught.
- The next stage (6C: anomaly, graph and trained model) and any new sealed datasets need your approval.
