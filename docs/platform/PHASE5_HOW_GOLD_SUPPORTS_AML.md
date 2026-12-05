# How Gold supports AML detection

**AML** means anti-money laundering: finding money that someone is trying to make look clean. All data here is made up.

## 1. Where Gold sits
| Layer | In one line |
|---|---|
| Bronze | The files exactly as they arrived |
| Silver | The same records, cleaned, typed, linked, with personal data hidden or set apart |
| **Gold** | **Facts worked out from Silver that help an investigator or a detector** |
| Phase 6 (not built) | Detectors read Gold and raise findings |
| A person | Reviews every finding. The system decides nothing and files nothing |

A raw payment says little: "8,000 dollars in cash". Gold puts it in context: the third such deposit just under the reporting limit, at a place this account never used, with most of it gone ten hours later.

## 2. Three rules that make the facts usable
1. **No peeking at the future.** A fact for a day uses only what the bank had **recorded** by the end of that day. A reversal counts from the day it was recorded; an alert's outcome from the day it was closed.
2. **Facts and flags, no verdicts.** Gold holds no risk score and calls nothing suspicious. Scoring is Phase 6.
3. **Checked in more than one way** before it is believed (section 7).

Why rule 1 matters: a detector tested on facts that include later knowledge looks better than it will ever be on a real day.

## 3. One worked example
From the made-up practice world, with values worked out by hand beforehand. On 1 May, account A1 receives 8,000 dollars in cash. Ten hours later it sends 3,000 to a party in a high-risk country.

| Gold value on 1 May | Value | What it tells a reader |
|---|---|---|
| `near_threshold_cash_count_90d` | 1 | A cash deposit just under the 10,000 reporting limit |
| `median_pass_through_hours_30d` | 10 | Money stayed about ten hours |
| `rapid_out_usd_30d` | 3,000 | Money left within 48 hours of arriving |
| `high_risk_out_usd_30d` | 3,000 | It went to a high-risk country |
| `inflow_vs_expected_ratio` | 8.0 | Eight times the activity expected of this customer |
| `is_new_party` (on the payment) | yes | The account had never dealt with the receiver |

None of these proves anything. Together they are a reason for a person to look.

## 4. What is in Gold
Row counts are from the Databricks run of 2026-12-05 (build 3).

| Table | One row for | Rows |
|---|---|---|
| `account_activity` | each side of a payment that is one of our accounts | 130,150 |
| `network_edge_daily` | each link per day: payments, shared devices and addresses, ownership, crypto transfers | 107,797 |
| `account_window`, `account_features_daily`, `account_behaviour_daily` | an account on a day with activity, and each month end | 185,258 each |
| `customer_window`, `customer_features_daily`, `customer_behaviour_daily` | the same for a customer across their accounts | 150,865 each |
| `transaction_indicator` | each payment side that went through: signs as known that day | 128,609 |
| `account_profile` | an account at a month end | 71,462 |
| `customer_profile` | a customer at a month end | 35,792 |
| `counterparty_profile` | an outside party at a month end | 18,095 |
| `business_profile` | a company at a month end | 3,636 |
| `typology_indicator` | a customer at a month end: values for the 12 patterns | 35,792 |
| `alert_analytics` | past alerts of one kind at a month end | 48 |
| `investigation_analytics` | past cases of one kind at a month end | 40 |
| `gold_sensitive.customer_sensitive_profile` | a customer at a month end: public-office flag, occupation, income, source of funds | 35,792 |
| `feature_catalog` | each column: meaning, window, sources, time rule, sensitivity, patterns | 434 |

**Window** means how far back a value looks: 1, 7, 30 or 90 days.

## 5. The general signals
| Signal | Plain meaning | Where to read it |
|---|---|---|
| Transaction velocity | Much busier today than usual | `velocity_ratio_1d`, `tx_count_1d` to `tx_count_90d` |
| Amount deviation | Unusual sums, for itself or for its kind | `amount_deviation_1d`, `peer_out_ratio_30d`, `amount_vs_earlier_average` |
| Cash activity | How much is cash, how close to the limit, where | `cash_share_30d`, `near_threshold_cash_count_90d`, `new_cash_places_30d` |
| Rapid fund movement | Money in and straight out | `rapid_out_share_30d`, `hours_since_inflow` |
| Counterparty concentration | Money mostly with one party | `top_recipient_share_30d`, `top_account_share_90d` |
| Dormant account reactivation | Quiet for 60 days or more, then active | `dormant_returns_30d`, `is_after_quiet_spell` |
| Shared devices | Different customers on one device | `shared_device_customers_30d` |
| Geography | Unusual places and countries | `high_risk_out_usd_30d`, `foreign_sessions_30d`, `is_foreign_session` |
| Circles | Money that comes back | `circles_2step_30d`, `circles_3step_30d` |

## 6. The 12 laundering patterns
"Seen" says how much of the pattern payment data can show at all.

| Pattern | What it looks like | Main Gold values (`typology_indicator` unless said) | Seen | Innocent look-alike |
|---|---|---|---|---|
| Structuring | Cash split to stay under the reporting limit | `near_threshold_cash_count_90d`, `cash_in_count_7d`, `cash_places_30d`, `cash_conductors_30d` | good | Market traders who deposit often |
| Layering | Money pushed through chains to hide its start | `rapid_out_share_30d`, `circles_2step_30d`, `circles_3step_30d`, `own_account_transfer_usd_30d`; `network_edge_daily` | good for chains inside the data | Salary, supplier and family transfers |
| Money mules | Accounts lent or recruited to pass money on | `newest_account_age_days`, `median_pass_through_hours_30d`, `shared_device_customers_30d`, `dormant_returns_30d`, `foreign_sessions_30d` | good | Families sharing a device; students |
| Funnel accounts | Many payers, many places, one collector | `senders_30d`, `cash_regions_30d`, `new_parties_30d`; `counterparty_profile` | good | Clubs, landlords, online sellers |
| Shell companies | A company with little real business | `business_age_days`, `business_employee_count`, `same_address_businesses`, `owner_businesses`, `top_recipient_share_30d`; `business_profile` | partial | New firms, holding companies, shared offices |
| Trade-based | Wrong prices or goods on invoices | `invoices_priced_above_range_90d`, `invoices_priced_below_range_90d`, `shipped_to_invoiced_ratio_90d`, `invoices_overpaid_90d` | partial: only invoiced trade | Price swings, part shipments, instalments |
| Cash-intensive | Dirty cash mixed into a cash business | `cash_share_30d`, `cash_vs_business_expected_ratio`; `revenue_ratio_90d` in `business_profile` | partial | Seasonal peaks, growing firms |
| Crypto cycling | Money turned into crypto and moved on | `crypto_bought_usd_90d`, `crypto_sold_usd_90d`, `crypto_swaps_90d`, `crypto_sent_out_usd_90d`, `crypto_to_mixing_usd_90d` | partial: only known wallets | Active traders |
| Real estate | Money placed into property | `real_estate_out_usd_90d`, `asset_out_vs_expected_ratio`; `asset_out_90d_vs_income_ratio` (sensitive) | limited: only the payments | Genuine house purchases |
| Luxury goods | Money placed into jewellery, cars, art | `luxury_out_usd_90d`, `asset_out_vs_expected_ratio` | limited: only the payments | Wealthy buyers |
| Hawala | Value moved outside the banking system | `money_service_in_usd_30d`, `money_service_out_usd_30d`, `recipients_30d`, `cash_in_usd_30d` | limited: the informal transfer is invisible | Savings groups, remittance firms |
| Sanctions evasion | Getting around a ban on dealing | `high_risk_out_usd_30d`, `cross_border_out_usd_30d`, `high_risk_owner_businesses`, `crypto_to_mixing_usd_90d` | partial: **no list matching yet** | Lawful trade with higher-risk countries |

## 7. Why the numbers can be trusted, and how far
| Check (run of 2026-12-05) | Result |
|---|---|
| A made-up practice world with hand-worked values and traps for peeking ahead | passed |
| Gold agrees with Silver, and rules of every table (404 blocking checks) | 0 failed |
| A second calculator written separately in Python, on a sample (128,772 rows) | no differences |
| One month end rebuilt with everything later removed (52,331 rows) | no differences |

Limits of these checks: the second calculator looks at a sample and shares Gold's definitions, so a wrong definition passes both. The rebuild covers one day. They show the numbers match the definitions, not that the definitions find laundering.

## 8. A single value proves little
Of 185,258 account days in the same run:

| Account days showing | Count |
|---|---|
| money out within 48 hours of money in | 41,271 |
| cash just under the limit | 7,268 |
| money to a high-risk country | 12,851 |
| a return after a long quiet spell | 5,172 |
| money coming back in two transfers | 865 |
| money coming back in three transfers | 12 |

More than one account day in five shows rapid movement. Most such things are ordinary life, which is why a detector must combine values and a person must judge.

Of 35,792 customer month ends: payments to luxury sellers 1,942; to money service businesses 1,740; to property firms 435; invoices priced above the normal range 88; company owners in high-risk countries 42; crypto to a "mixing service" 34; invoices paid beyond their value **0** (none exists in this data).

**How well any of these separates the planted laundering from innocent customers is not measured.** That needs the answer key, which detection may never read, and belongs to evaluating Phase 6.

## 9. What Gold cannot do
- It raises no finding and gives no score.
- No watch-list name matching: names are kept out of Gold.
- It sees only this bank's records: no other bank, no informal transfer, no ownership of goods.
- Some facts have no history, so past days use today's value (country ratings, a party's category, a company's staff and revenue, a wallet's owner). Each such column says so in `feature_catalog`.
- Invoices, shipments and crypto movements have no recorded date; they count from their own date.
- In the first 30 to 90 days of data, "new" parties and comparisons with the past look larger than they are (`complete_30d`, `complete_90d`).
- A peer average includes the account or customer itself. A circle already known stays counted if its return payment is reversed later.
- If an earlier payment is recorded after a later one, the later one keeps its "new place" or "after a quiet spell" mark.

## 10. Looking at it in Databricks
Open **Catalog → `aml_platform_dev3_normal` → `gold`**. Every table holds several builds: **use build 3** (`_gold_build = 3`). Build 1 is stage 5A only, and build 2 is marked failed. Running a query uses the free daily quota.

## 11. What comes next
Phase 6 would add detectors that read these values and explain each finding with the records behind it. It has not been designed or approved here.
