# Stage 6C Gold data dictionary (proposed additions)

Date: 2026-12-06. Status: **a proposal. Nothing in this document is built, and no existing table, column or row changes.** It waits for your approval. It belongs to [PHASE6C_DESIGN.md](PHASE6C_DESIGN.md).

## 0. In plain words

"Gold" is the layer of calculated facts that detection reads (for example "money in over the last 30 days"). This document lists every new fact and table the better detection needs, what each one means in plain words, how it is worked out, how it is protected, and how we prove it is right. It also says which facts Gold already has, so nothing is made twice.

## 1. Rules that hold for every new table

| Rule | What it means |
|---|---|
| Additive only | New tables are added. Existing tables, columns, rows, definitions and feature-set version F1 do not change. Detection of the frozen rules reads exactly what it reads today |
| New feature-set version F2 | Every new table carries `feature_set_version = 'F2'` so the new definitions are told apart from F1 |
| Numbered builds | Every row carries `_gold_build`, `_run_id`, `_built_at` (as today). Nothing is overwritten; a later build adds rows (D-107) |
| Knowledge time | `as_of_date` is the day by whose end the bank had recorded the facts. A fact for day D uses only what was recorded by D (D-106). A payment that arrives late appears from its recorded day onwards |
| Event time | `event_date` and `event_ts` say when it happened; `recorded_date` says when the bank knew. Both are kept where both matter |
| Sparse rows | Like the existing window tables, a row exists only on days when the subject had activity (about 150,000 to 190,000 rows per build at 6,000 customers), plus the month-end rows the older tables keep. **Not measured yet** for the new tables |
| Incomplete is not clear | Every table carries completeness flags (`complete_30d`, `complete_90d`) where a window is used; a window not fully covered by data is flagged, never read as "nothing happened" (D-006) |
| No names, no raw identity data | Names stay in the screening step (D-122). Raw date of birth and exact income are never read by detection (section 7) |
| Types | Money `DECIMAL(18,2)`; ratios and scores `DOUBLE`; counts `INT`; flags `BOOLEAN`; dates `DATE`; times `TIMESTAMP`; ids `STRING` |

## 2. What Gold already has (so we do not repeat it)

| Need | Already in Gold | Gap this proposal fills |
|---|---|---|
| Rolling windows | 1, 7, 30 and 90 days of payments, money in and out (`account_window`, `customer_window`); near-limit cash counts over 90, 30 and 7 days (D-135) | 3 and 14 days; bursts; largest burst inside a window |
| Velocity and deviation | `velocity_ratio_1d`, `amount_deviation_1d`, `peer_out_ratio_30d` in `*_behaviour_daily` | Only one day against a simple average; no robust baseline, no history maturity, no peer group |
| Pass-through | `rapid_out_usd_30d`, `rapid_out_share_30d`, `median_dwell_hours_30d`, `out_in_ratio_30d` | Each outflow is tied only to the latest inflow; no matching of amounts, no distribution of delays, no destination share |
| Novelty | `new_parties_30d`, `is_new_party`, `days_since_party_first`, `new_cash_places_30d`, `dormant_returns_30d` | No value-weighted novelty, no "large first payment" |
| Counterparties | `counterparty_profile`: `our_accounts_90d`, `our_customers_90d`, `two_way_accounts_90d`, `top_account_share_90d`, `new_accounts_30d` | Not read by detection yet; no daily node features, no hub marking |
| Graph | `network_edge_daily`: daily edges between accounts and outside parties with counts and dollars | No validity intervals, no ownership, device, address or wallet edges, no clusters, no motifs |
| Devices and addresses | `shared_device_customer_count_30d`, `shared_address_customers` | Only counts; no cluster, no shared destination |
| Ownership | `business_profile`: `owner_people`, `owner_businesses`, `directors`, `same_address_businesses`, `businesses_sharing_owner`, `high_risk_owner_businesses` | One level only; no effective percentages through chains, no circular groups |
| Invoices | `invoices_priced_above_range_90d`, `invoices_overpaid_90d`, `shipped_to_invoiced_ratio_90d` in `typology_indicator` | Customer totals only; no invoice-level reconciliation of price, shipment and payment, no related-party flag. **`invoices_overpaid_90d` and the "priced below" count are 0 for every customer in dataset A: a first task is to find out whether that is a defect or simply absent data** |
| Crypto | `crypto_bought_usd_90d`, `crypto_sold_usd_90d`, `crypto_swaps_90d`, `crypto_sent_out_usd_90d`, `crypto_to_mixing_usd_90d` | Totals only; no hops, delays or wallet kinds along a chain |
| Findings | `typology_result`, `typology_evidence` (designed to hold invoices, shipments, crypto events and list entries; only payments are used), `risk_score` | No subject roles, reasons, relationships, quality scores, groups |

## 3. Table groups at a glance

| Group | New tables | Feeds |
|---|---|---|
| A. Temporal signals | `signal_account_daily`, `signal_customer_daily` | structuring, funnel, mule, cash, real estate, luxury |
| B. Baselines | `baseline_metric_daily`, `baseline_peer_daily` | cash-intensive, shell, real estate, luxury, mule, all (deviation) |
| C. Flow and sequences | `flow_link`, `flow_path`, `flow_path_hop` | layering, mule, funnel, hawala |
| D. Graph | `graph_edge_temporal`, `graph_node_daily`, `graph_cluster_daily`, `graph_cluster_member`, `motif_instance`, `motif_member`, `motif_transaction` | mule, funnel, layering, shell, hawala |
| E. Ownership | `ownership_effective_daily`, `business_group_daily` | shell, sanctions, trade |
| F. Trade | `invoice_reconciliation`, `trade_company_daily` | trade, hawala |
| G. Crypto | `wallet_flow_hop`, `crypto_customer_daily` | crypto |
| H. Context (restricted, bands only) | `gold_sensitive.customer_context_band` | customer risk, real estate, luxury (context only) |
| I. Screening | extra columns on `screening_match` | sanctions |
| J. Findings and cases | `finding_subject`, `finding_reason`, `finding_relationship`, `finding_quality`, `finding_score`, `finding_group`, `finding_group_member`, `customer_risk_daily`, `investigation_priority_daily`; extra columns on `typology_result` | every typology |
| K. Processing | `processing_state`, `late_arrival_log`, `backfill_run`, `data_quality_daily` | incremental processing, late data |

## 4. The tables

Column meanings are in plain words. "Key" lists the columns that identify a row (with `as_of_date` and `_gold_build`).

### A. Temporal signals

**`signal_account_daily`**: one row per account per active day. Key: `account_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `account_id`, `as_of_date`, `feature_set_version` | STRING, DATE, STRING | Whose and which day | |
| `near_cash_count_3d`, `near_cash_count_14d` | INT | Cash deposits just under the reporting limit over 3 and 14 days | Same definition as the existing 7, 30 and 90-day counts |
| `max_near_cash_in_any_7d_90d` | INT | The most near-limit deposits inside any 7-day stretch within the last 90 days | Sliding window over event dates |
| `tx_burst_ratio_7d_90d` | DOUBLE | Payments in the last 7 days against an even week of the last 90 | `tx_count_7d / (tx_count_90d * 7 / 90)`; empty if no payments in 90 days |
| `in_burst_ratio_7d_90d`, `out_burst_ratio_7d_90d` | DOUBLE | The same for money in and money out | Dollars |
| `peak_day_tx_count_30d` | INT | The most payments on a single day in 30 days | |
| `active_days_30d` | INT | Days with any payment in 30 days | |
| `cash_gap_cv_90d` | DOUBLE | How regular the gaps between cash deposits are (coefficient of variation) | Empty with fewer than 4 deposits; low means machine-like regularity |
| `round_amount_share_30d` | DOUBLE | Share of payments whose amount is a multiple of 100 | |
| `forwarded_share_24h`, `forwarded_share_72h`, `forwarded_share_7d` | DOUBLE | Share of money in that was matched to money out within 24 hours, 72 hours, 7 days | From `flow_link` (group C); each outflow dollar is matched once |
| `retained_share_30d` | DOUBLE | Share of money in not matched to any outflow | `1 - forwarded_share_7d`, floored at 0 |
| `dwell_p25_hours_30d`, `dwell_p50_hours_30d`, `dwell_p75_hours_30d` | DOUBLE | How long money stayed, as a spread | From `flow_link` delays, weighted by dollars |
| `forwarded_to_top_party_share_30d` | DOUBLE | Of the matched outflow, the share that went to one party | |
| `net_flow_ratio_30d` | DOUBLE | (in - out) / (in + out): -1 all out, +1 all in | Empty if both are 0 |
| `new_payee_value_share_30d`, `new_payer_value_share_30d` | DOUBLE | Share of money out (in) that went to (came from) parties first dealt with in the last 30 days | Dollars |
| `distinct_new_payees_7d`, `distinct_new_payers_7d` | INT | New parties in 7 days | |
| `first_time_payee_large_count_30d` | INT | Payments to a first-time payee that are at least the larger of 1,000 dollars and 3 times the account's own median payment of the prior 90 days | Uses only earlier payments |
| `bank_new_counterparty_share_30d` | DOUBLE | Share of outside parties dealt with that the bank itself first saw within 30 days | From `counterparty.first_seen_date` |
| `account_age_days`, `dormant_days_before_activity` | INT | Age; quiet days before this burst | |
| `late_recorded_share_30d`, `max_record_lag_days_30d` | DOUBLE, INT | Share of payments recorded more than a day after they happened; the longest lag | For data-quality scoring |
| `complete_30d`, `complete_90d` | BOOLEAN | Window fully covered by data | |

**`signal_customer_daily`**: one row per customer per active day. Key: `customer_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `customer_id`, `as_of_date`, `feature_set_version` | | | |
| `own_accounts_active_7d` | INT | Own accounts with activity in 7 days | |
| `new_accounts_30d` | INT | Own accounts opened in the last 30 days | |
| `cross_account_forward_share_7d` | DOUBLE | Share of money that moved between the customer's own accounts and then left | Uses `flow_link` across own accounts |
| `cash_conductors_all_accounts_30d` | INT | Different people who handed in cash across all own accounts | Extends the existing customer-level count to 7 and 90 days as `_7d`, `_90d` columns |
| `shared_conductor_customers_30d` | INT | Other customers whose accounts received cash from the same person within 30 days | Via `conductor_token`; a cross-customer smurfing sign |
| `shared_destination_customers_30d` | INT | Other customers who paid the same outside party within 30 days | Hubs excluded (see `graph_node_daily.hub_flag`) |
| `shared_device_customers_30d` | INT | Exists today (`shared_device_customer_count_30d`); repeated here with `_7d` and `_90d` versions | |
| `late_recorded_share_30d` | DOUBLE | As above, at customer level | |
| `complete_30d`, `complete_90d` | BOOLEAN | | |

### B. Historical behavioural baselines

A baseline is what is normal for that customer, worked out only from the past. The "baseline period" for a 30-day value ending on day D is the 150 days before the 30-day window (days D-180 to D-31), so a value is never compared with itself.

**`baseline_metric_daily`** (one row per customer, active day and metric). Key: `customer_id`, `metric_code`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `metric_code` | STRING | `IN_USD`, `OUT_USD`, `TX_COUNT`, `CASH_USD`, `NEW_PARTIES`, `NEAR_LIMIT_CASH` | Extensible |
| `value_30d` | DOUBLE | The customer's value over the last 30 days | |
| `base_median`, `base_mad` | DOUBLE | The middle and the typical spread (median absolute deviation) of the same measure in 30-day windows of the baseline period | Robust to one huge value |
| `robust_z` | DOUBLE | `(value_30d - base_median) / (1.4826 * base_mad)`, capped at +/-10; empty when base_mad is 0 and the value equals the median | |
| `history_days` | INT | Days of history before the 30-day window | |
| `maturity` | STRING | `MATURE` (at least 90 history days), `YOUNG` (30 to 89), `NONE` (under 30) | A `YOUNG` or `NONE` baseline is flagged, never silently used |
| `peer_group_id` | STRING | The peer group, at month ends | See `baseline_peer_daily` |
| `peer_count` | INT | Other customers in the group's category, never counting this one | Added by migration M004 (Amendment 2) |
| `peer_median`, `peer_mad` | DOUBLE | The middle and typical spread of the **other** members' 30-day values | Empty with fewer than 20 others (Amendment 2) |
| `peer_z` | DOUBLE | `(value_30d - peer_median) / (1.4826 * peer_mad)`, capped at +/-10; empty when peer_mad is 0 and the value equals the median, or with fewer than 20 others | Empty means not judged, never normal |

**`baseline_peer_daily`** (one row per peer group, day and metric). Key: `peer_group_id`, `metric_code`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `peer_group_id` | STRING | For a person: customer type, tenure band (under 90, 90 to 365, over 365 days), and income band if approved; for a company: customer type, industry code, tenure band | A customer with fewer than 20 others is given the next wider group, which holds everyone it describes (Amendment 2) |
| `members`, `peer_median`, `peer_mad` | INT, DOUBLE | Size and the spread of the whole category's 30-day values, the customer included | A description only; not what a customer is compared with (Amendment 2) |

### C. Flow matching and sequences

A "flow link" ties money out of an account to the money that came in earlier, so a chain of accounts can be followed with amounts and delays.

**`flow_link`**: one row per matched piece. Key: `out_transaction_id`, `in_transaction_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `account_id`, `as_of_date` | | The account and the recorded day of the outflow | |
| `in_transaction_id`, `out_transaction_id` | STRING | The inflow and the outflow | |
| `matched_amount_usd` | DECIMAL | How much of the outflow is attributed to this inflow | First in, first out within a dwell limit of 168 hours (the existing dwell limit); an inflow's matched total never exceeds its amount, an outflow's never exceeds its amount; never a payment reversed by the day the outflow was recorded (Amendment 3) |
| `delay_hours` | DOUBLE | Hours from inflow to outflow | |
| `out_party_type`, `out_party_id` | STRING | Where the outflow went | |
| `matching_rule` | STRING | `FIFO_168H` | Versioned so the rule can change later |

**`flow_path`**: one row per path of linked accounts. Key: `path_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `path_id` | STRING | Id derived from the transactions on it | |
| `as_of_date` | DATE | Recorded day of the last hop | |
| `origin_node_type`, `origin_node_id`, `end_node_type`, `end_node_id` | STRING | Where it started and ended | |
| `hops` | INT | Number of payments on the path | 2 to 4 (work limit) |
| `start_ts`, `end_ts`, `total_hours` | TIMESTAMP, DOUBLE | Timeline | Each hop's outflow is after the previous hop's inflow was recorded (time-respecting) |
| `start_amount_usd`, `end_amount_usd`, `retained_share` | DECIMAL, DOUBLE | Money at start and end; share left behind on the way | |
| `distinct_customers`, `distinct_accounts` | INT | How many people and accounts it crosses | |
| `crosses_border` | BOOLEAN | Any hop changes country | |
| `path_type` | STRING | `CHAIN`, `SPLIT`, `MERGE`, `CYCLE` | `SPLIT` and `MERGE` count eligible links only (Amendment 3) |

**`flow_path_hop`**: Key: `path_id`, `hop_index`. Columns: `transaction_id`, `from_node_id`, `to_node_id`, `amount_usd`, `delay_hours_from_previous`, `event_ts`, `recorded_ts`.

### D. Temporal relationship graph

A graph is dots joined by lines. Here the dots are customers, accounts, outside parties, companies, devices, addresses, wallets and cash-handing people; the lines are payments, ownership, device use and so on, each with the time it was true.

**`graph_edge_temporal`**: one row per change of an edge's state (so the history of every link is kept). Key: `edge_id`, `valid_from`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `edge_id` | STRING | Id from type, source and target | |
| `edge_type` | STRING | `PAYS` (account to account or outside party), `HOLDS` (customer holds account), `OWNS` (person or company owns company), `DIRECTS` (director of), `USES_DEVICE`, `SHARES_ADDRESS`, `OWNS_WALLET`, `WALLET_TRANSFER`, `INVOICED` (company to company), `CASH_DEPOSITED_BY` (conductor to account) | Extensible |
| `source_node_type`, `source_node_id`, `target_node_type`, `target_node_id` | STRING | The two ends | Node types: CUSTOMER, ACCOUNT, COUNTERPARTY, BUSINESS, DEVICE, ADDRESS, WALLET, CONDUCTOR, LIST_ENTRY |
| `valid_from`, `valid_to` | DATE | When this version of the edge was true; `valid_to` empty while true | Ownership uses its own dates; payments use first and last day of the state |
| `first_event_date`, `last_event_date` | DATE | First and last event on the edge | |
| `event_count`, `total_amount_usd` | INT, DECIMAL | Events and dollars up to `valid_from` or over the validity | Payment edges only |
| `weight` | DOUBLE | Ownership percent for `OWNS`; otherwise empty | Percent known at that time |
| `recorded_date` | DATE | When the bank knew | Late data creates a later row; the earlier rows stay |

The existing `network_edge_daily` stays as it is (daily totals between accounts and outside parties). `graph_edge_temporal` adds the other edge types and validity.

**`graph_node_daily`**: one row per node per active day. Key: `node_type`, `node_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `in_degree_30d`, `out_degree_30d` | INT | Different sources paying in and destinations paid, 30 days | |
| `in_usd_30d`, `out_usd_30d` | DECIMAL | Dollars | |
| `new_edges_30d` | INT | Links first seen in 30 days | |
| `top_source_share_30d`, `top_destination_share_30d` | DOUBLE | Share from the largest source, to the largest destination | |
| `reciprocal_share_30d` | DOUBLE | Share of money that flowed both ways between the same two nodes | |
| `hub_flag` | BOOLEAN | Marked as a hub: category is payroll, utility, government, exchange or bank, or degree at or above the 99th percentile of its node type | Hubs are not used to join customers into clusters (they would join everyone) |
| `our_customers_30d` | INT | For an outside party: how many of our customers dealt with it | Exists as `counterparty_profile.our_customers_90d`; 30 days added |

**`graph_cluster_daily`** and **`graph_cluster_member`**: groups of customers linked by shared things.

| Table | Column | Type | Meaning |
|---|---|---|---|
| cluster | `cluster_id`, `as_of_date`, `link_types` | STRING | Id (stable while the group stays), the day, the kinds of link that formed it (`DEVICE`, `DESTINATION`, `OWNER`, `ADDRESS`, `CONDUCTOR`, `WALLET`) |
| cluster | `member_count`, `customer_count`, `account_count` | INT | Size |
| cluster | `total_in_usd_30d`, `total_out_usd_30d`, `internal_flow_share` | DECIMAL, DOUBLE | Money, and the share that moved between members |
| cluster | `external_destination_count`, `top_destination_share` | INT, DOUBLE | Where the group's money goes |
| cluster | `median_member_age_days`, `opened_within_30d_share` | DOUBLE | How new the members are |
| cluster | `formed_date`, `parent_cluster_id` | DATE, STRING | When it first existed; the group it grew from |
| member | `cluster_id`, `as_of_date`, `member_type`, `member_id`, `role` | STRING | A member and its role (`HUB`, `COLLECTOR`, `MULE`, `UNKNOWN`) assigned by structure only, never from the answer key |

A cluster has at most 200 members; a larger one is split by link type and flagged `TRUNCATED` (D-006: not read as clear).

**`motif_instance`**, **`motif_member`**, **`motif_transaction`**: recognised shapes in the graph.

| Table | Column | Type | Meaning |
|---|---|---|---|
| instance | `motif_id`, `as_of_date`, `motif_type` | STRING | `FAN_IN`, `FAN_OUT`, `SCATTER_GATHER`, `GATHER_SCATTER`, `CYCLE`, `STACK`, `BIPARTITE` |
| instance | `anchor_node_type`, `anchor_node_id` | STRING | The centre |
| instance | `start_ts`, `end_ts`, `participants`, `total_amount_usd`, `max_hops` | | Size and timing |
| instance | `window_days`, `truncated` | INT, BOOLEAN | Search window (7 or 14) and whether the work limit cut the search short |
| member | `motif_id`, `node_type`, `node_id`, `role`, `order_index` | | Who took part and in which order |
| transaction | `motif_id`, `transaction_id`, `hop_index` | | The payments that make the shape |

Search limits (fixed and recorded): at most 4 hops, a 7 or 14 day window, at most a set number of neighbours per node, hubs skipped.

### E. Beneficial ownership

**`ownership_effective_daily`**: one row per company, owner and day the ownership changes or the company is active. Key: `business_id`, `owner_node_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `owner_node_type`, `owner_node_id` | STRING | The ultimate owner (a person or a company) | |
| `direct_percent` | DOUBLE | Share held directly | From `business_ownership` valid on the day |
| `effective_percent` | DOUBLE | Share held counting chains: the shares multiplied along each chain and added over chains | Chains up to 4 levels; the total for a company never exceeds 100; missing percentages are recorded as unresolved, not guessed |
| `min_depth` | INT | Fewest levels between owner and company | |
| `path_count` | INT | Number of chains | |
| `is_nominee_role` | BOOLEAN | The role is nominee | |
| `owner_country_risk` | STRING | Risk rating of the owner's country | |
| `circular_flag` | BOOLEAN | The company ends up owning itself | |

**`business_group_daily`**: one row per company per day. Key: `business_id`.

| Column | Type | Meaning |
|---|---|---|
| `owners_at_25_percent_or_more` | INT | Owners (counting chains) at 25% or more |
| `top_owner_effective_percent`, `unresolved_percent` | DOUBLE | The largest owner's share; the share nobody is recorded as holding |
| `chain_depth_max`, `circular_group_id`, `group_company_count` | INT, STRING, INT | Depth, the circular group, its size |
| `shared_director_companies`, `shared_address_companies` | INT | Other companies with a shared director or address |
| `high_risk_effective_percent` | DOUBLE | Share owned by owners in high-risk countries |
| `age_days`, `employee_count` | INT | As in the existing `business_profile` |
| `data_quality_flag` | STRING | `OK`, `OVER_100`, `UNRESOLVED`, `CYCLE` |

### F. Invoice, shipment and payment reconciliation

**`invoice_reconciliation`**: one row per invoice per day its state changes (issued, shipped, paid). Key: `invoice_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `seller_business_id`, `buyer_business_id`, `hs_code`, `issue_date` | | From `trade_invoice` | |
| `unit_price_usd`, `reference_price_usd`, `price_ratio_to_reference` | DOUBLE | The price and its ratio to the commodity's usual price | Converted to dollars on the issue date |
| `price_band_position` | STRING | `BELOW`, `IN`, `ABOVE` the commodity's low-high band | |
| `quantity_invoiced`, `quantity_shipped_to_date`, `shipped_share` | DOUBLE | | From `shipment` as recorded by the day |
| `shipment_count`, `first_ship_date`, `last_ship_date` | | | |
| `destination_mismatch` | BOOLEAN | Shipment destination country differs from the buyer's country | |
| `paid_usd_to_date`, `paid_share`, `payment_count`, `overpaid_usd` | | Payments that name the invoice | Reconciles to the sum of payments carrying the `invoice_id` |
| `payer_is_buyer` | BOOLEAN | Every payer is the buyer | |
| `unrelated_payer_count` | INT | Payers that are not the buyer and not linked to it by ownership or address | |
| `paid_before_shipment_days` | INT | Days between payment and first shipment (negative if paid after) | |
| `duplicate_group_id` | STRING | Invoices with the same seller, buyer, commodity and quantity within 30 days share an id | |
| `related_party` | BOOLEAN | Seller and buyer share an owner, address or director | From `business_group_daily` |
| `has_shipment`, `has_payment` | BOOLEAN | Evidence present | For completeness scoring |

**`trade_company_daily`**: one row per company per day. Key: `business_id`.

| Column | Meaning |
|---|---|
| `invoices_90d`, `invoiced_usd_90d` | Counts and dollars |
| `price_above_band_share_90d`, `price_below_band_share_90d` | Shares of invoices outside the band |
| `max_price_ratio_90d`, `price_ratio_p90_90d` | Ratios |
| `shipped_share_90d_weighted` | Shipped share weighted by dollars |
| `overpaid_usd_90d`, `unmatched_payment_usd_90d` | Payments beyond or without an invoice |
| `related_party_invoice_share_90d`, `repeat_counterparty_share_90d` | Concentration and related trading |
| `round_trip_flag` | Goods or money returned to the starting company within 90 days |

### G. Crypto flows

**`wallet_flow_hop`**: one row per crypto event as seen from a customer's starting wallet. Key: `crypto_event_id`, `origin_wallet_id`.

| Column | Type | Meaning |
|---|---|---|
| `origin_wallet_id`, `hop_depth` | STRING, INT | The customer's wallet the chain starts from; steps from it |
| `from_wallet_id`, `to_wallet_id`, `event_type`, `value_usd`, `event_ts`, `recorded_ts` | | The event |
| `dwell_hours_at_from_wallet` | DOUBLE | Hours between the coins arriving at the sending wallet and leaving it |
| `from_service_category`, `to_service_category` | STRING | `EXCHANGE`, `SELF_HOSTED`, `MIXING`, `UNKNOWN` and others |
| `is_mixer_to`, `is_on_ramp`, `is_off_ramp` | BOOLEAN | The target is a mixer; fiat to crypto; crypto to fiat (linked to a payment) |
| `linked_transaction_id` | STRING | The fiat payment linked to the event, if any |

Chains are followed up to 5 hops with a work limit; a cut-off chain is flagged `truncated`.

**`crypto_customer_daily`**: one row per customer per active day. Key: `customer_id`.

| Column | Meaning |
|---|---|
| `bought_usd_90d`, `sold_usd_90d`, `sent_out_usd_90d`, `to_mixer_usd_90d`, `swaps_90d` | Existing totals, repeated for use with the new ones |
| `to_mixer_share_90d` | Share of coins sent out that ended at a mixer within the followed hops |
| `max_chain_depth_90d`, `pass_through_wallets_90d` | Deepest chain; wallets that passed on at least 80% of what they received within 48 hours |
| `received_to_sent_median_hours_90d` | Typical delay between receiving and sending on |
| `service_mix_self_hosted`, `service_mix_exchange`, `service_mix_mixer`, `service_mix_unknown` | Shares of coins by kind of wallet reached |
| `fiat_to_crypto_median_hours` | Typical delay from the fiat payment to the first crypto event |
| `complete_90d`, `truncated_chains` | Coverage flags |

### H. Context bands (restricted data, synthetic only, bands only)

**`gold_sensitive.customer_context_band`**: one row per customer per month end. Key: `customer_id`.

| Column | Type | Meaning | Rule |
|---|---|---|---|
| `income_band` | STRING | A band of the declared income: `B1` lowest to `B5` highest, fixed thresholds written in the design | Never the exact income |
| `activity_vs_income_band` | STRING | `WITHIN`, `ABOVE`, `FAR_ABOVE`, `UNKNOWN`: money in over 90 days against the band | Context only |
| `pep_flag` | BOOLEAN | The customer is marked as a politically exposed person | May support enhanced due diligence and customer risk; **never creates a finding by itself** and is not part of detection confidence |
| `age_band` | STRING | Always empty in the first version | Reserved. Raw date of birth is never read by detection. An age band would be added only if a development analysis shows it is needed and a fairness review passes (section 7 of the design) |

Detection may read this table and no other restricted table, and only these columns; a test shows that reading `declared_annual_income_usd`, the exact `is_pep` source row or a date of birth is refused (D-120).

### I. Screening (extra columns on the existing `screening_match`)

| New column | Type | Meaning |
|---|---|---|
| `match_class` | STRING | `EXACT`, `STRONG`, `POSSIBLE`, `WEAK` |
| `rare_word_score` | DOUBLE | How much of the closeness comes from rare words rather than common ones |
| `attribute_agreement` | STRING | `AGREE`, `DISAGREE`, `UNKNOWN` for country and registration |
| `identifier_match` | BOOLEAN | An authoritative identifier on the entry equals the subject's identifier |
| `authoritative_confirmed` | BOOLEAN | `identifier_match`, or a recorded reviewer decision that the match is real (reviewer decisions come from Phase 7; none exist yet) |
| `relationship_type` | STRING | `SELF`, `OWNER`, `CONTROLLER`, `COUNTERPARTY`, `WALLET` |
| `ownership_effective_percent` | DOUBLE | For `OWNER`: the share held, counting chains |
| `hops_to_customer` | INT | Steps from the matched party to the customer |
| `entry_in_force_from`, `entry_in_force_to` | DATE | Dates the entry was on the list |

### J. Findings, scores and case candidates

Today a finding carries one customer or account, a window, a score, a text explanation and a list of payments. The new tables make a finding say, in separate records, who and what is behind it.

**Extra columns on `typology_result`** (additive, nullable): `finding_version` INT; `supersedes_result_id` STRING; `first_event_ts`, `last_event_ts` TIMESTAMP; `first_recorded_ts`, `detected_asof_date` TIMESTAMP, DATE; `status` (`ACTIVE`, `SUPERSEDED`, `RETIRED`); `template_hint` is never stored (it would point to the answer key).

**`finding_subject`**: Key: `result_id`, `subject_type`, `subject_id`. Columns: `role` (`PRIMARY`, `HUB`, `MEMBER`, `SOURCE`, `DESTINATION`, `OWNER`, `COUNTERPARTY`, `PASS_THROUGH`), `customer_id`, `account_id` (where known).

**`finding_reason`**: Key: `result_id`, `reason_no`. Columns: `signal_code`, `family`, `bundle_code`, `strength` (0 to 1), `points` (counted), `points_before_cap`, `counted` BOOLEAN (false when a bundle or family cap made it not count), `plain_text`, `base_facts` (names of the Gold columns read), `values` (the numbers).

**`finding_relationship`**: Key: `result_id`, `edge_id`. Columns: `edge_type`, `source_node_id`, `target_node_id`, `valid_from`, `valid_to`, `role` (why it matters).

**`typology_evidence`** (existing) gains use of its designed types: `TRANSACTION`, `INVOICE`, `SHIPMENT`, `CRYPTO_EVENT`, `SESSION`, `WATCHLIST`. Columns unchanged.

**`finding_quality`**: Key: `result_id`. Columns: `evidence_completeness` (0 to 1), `required_slots`, `filled_slots`, `missing_slots` (text), `data_quality_score` (0 to 1), and its parts: `window_coverage`, `record_lag`, `identifier_coverage`, `quarantine_impact`, `baseline_maturity`, `screening_freshness`; `inputs_complete` BOOLEAN; `quality_label` (`GOOD`, `PARTIAL`, `POOR`).

**`finding_score`**: Key: `result_id`. Columns: `detection_confidence` (0 to 100), `families_counted`, `bundles_counted`, `capped` BOOLEAN, `calibrated_precision_estimate` and its range (empty until a calibration exists), `scoring_version`, `escalation_policy` (`NONE`, `SANCTIONS_AUTHORITATIVE`).

**`finding_group`** (case candidate) and **`finding_group_member`**: Key: `group_id`. Columns: `group_id`, `as_of_date`, `primary_typology`, `typologies` (all), `customer_count`, `account_count`, `finding_count`, `transaction_count` (distinct), `first_event_ts`, `last_event_ts`, `window_start`, `window_end`, `max_detection_confidence`, `status` (`OPEN_CANDIDATE`, `UPDATED`, `MERGED`, `SUPERSEDED`), `merged_into_group_id`. Member: `group_id`, `result_id`, `reason_for_grouping` (shared customer, account, outside party, device, owner, motif). **No assignment, queue, owner or workflow status:** those belong to Phase 7.

**`customer_risk_daily`**: Key: `customer_id`. Columns: `customer_risk` (0 to 100), `components` (customer type, tenure, geography, ownership complexity, KYC rating, income-band context, PEP flag, past alerts and case outcomes), `pep_flag_used` BOOLEAN, `scoring_version`. Cannot create a finding.

**`investigation_priority_daily`**: Key: `group_id`. Columns: `priority_score`, `rank`, `components` (detection confidence, customer risk, exposure dollars, recency, typology weight), `typology_weight` (1.0), `data_quality_label` (shown, not subtracted), `scoring_version`.

### K. Processing state and data quality

**`processing_state`**: one row per pipeline per run. Columns: `pipeline_name`, `run_id`, `watermark_recorded_date` (everything recorded up to this day has been processed), `status` (`STARTED`, `SUCCEEDED`, `FAILED`, `ROLLED_BACK`), `code_version`, `feature_set_version`, `input_fingerprint`, `rows_in`, `rows_out`, `seconds`, `started_at`, `finished_at`.

**`late_arrival_log`**: Key: `transaction_id`, `recorded_date`. Columns: `event_date`, `lag_days`, `source_feed`, `affected_accounts`, `affected_customers`, `reevaluation_run_id`, `findings_created`, `findings_superseded`.

**`backfill_run`**: Columns: `backfill_id`, `from_date`, `to_date`, `scope` (all or a set of subjects), `new_build`, `compared_to_build`, `rows_same`, `rows_changed`, `rows_new`, `reconciliation_passed` BOOLEAN, `promoted` BOOLEAN, `promoted_at`.

**`data_quality_daily`**: Key: `feed`, `as_of_date`. Columns: `rows_recorded`, `late_share` (recorded more than a day after the event), `max_lag_days`, `null_identifier_share`, `quarantined_rows`, `feed_gap_hours`.

## 5. Row volumes (expected, not measured)

Existing tables at 6,000 customers hold, per build, about 150,000 (`customer_window`) to 185,000 (`account_window`) rows and 130,000 payment sides (`account_activity`). The new daily tables follow the same sparse pattern, so each is expected to be of the same order, with these exceptions: `baseline_metric_daily` about six times a daily table (six metrics); `flow_link` about one row per outflow (about 130,000); `graph_edge_temporal` a few hundred thousand state rows; the motif and path tables much smaller. **Not measured yet:** the real figures come from the first build on development data and are then written here and into the performance budgets.

## 6. Tests required before any table is accepted (migration, rollback, reconciliation, performance)

| Kind | Test | Pass condition |
|---|---|---|
| Migration | Run the new provisioning on a Gold made before this change | Existing tables are byte-for-byte unchanged (a hash of every existing table's rows before and after); new tables exist; running it twice changes nothing |
| Migration | Old detection after migration | The frozen rules (D3, D4) give identical findings and scores on the development datasets A and B |
| Rollback | Mark a new build `ROLLED_BACK` and read through the "latest good build" view | Readers see the earlier build; old tables untouched |
| Rollback | Drop all new tables | The frozen rules still run and give identical findings |
| Reconciliation | Rolling windows | Each new window total equals a second, independent calculation on the practice rows and on a random sample of development subjects (as the existing second calculator does) |
| Reconciliation | Flow links | For every account and day, the sum of matched amounts is no more than the sum of inflows and no more than the sum of outflows; no inflow dollar matched twice |
| Reconciliation | Graph | The sum of dollars on `PAYS` edges over a day equals the sum of payments of that day; every `OWNS` edge matches a `business_ownership` row valid on the day; cluster members appear once per cluster per day |
| Reconciliation | Ownership | Effective percentages of a company never exceed 100; a circular group is flagged |
| Reconciliation | Invoices | `paid_usd_to_date` summed over invoices equals the sum of payments carrying an invoice id; shipped quantities sum to the shipment table's |
| Reconciliation | Crypto | The sum of value on a chain's first hop equals the events leaving the origin wallet |
| Reconciliation | Incremental against full | Processing day by day (including late arrivals) gives the same rows as one full build |
| Time safety | No look-ahead | A feature for day D, rebuilt with all later data removed, is identical (the existing "rebuild without the future" check, extended) |
| Performance | Size and time | Each table's rows and build seconds are recorded on development data; time per row is stable between a half-size and a full-size dataset (no hidden quadratic growth); budgets are set after the first measurement and then enforced |
| Performance | Work limits | Graph and path searches respect their caps; a capped search is flagged `truncated`, never silent |
| Safety | Names and restricted data | No table outside the screening step holds a name; no new table holds a raw date of birth or exact income; the context table holds bands only |
| Safety | Answer key | No new table or column names or points to the answer key (D-045) |

## 7. Who may read what (access)

Detection reads the existing allowed Gold tables, plus the new Gold tables listed in groups A to G, J and K, plus `gold_sensitive.customer_context_band` (columns `income_band`, `activity_vs_income_band`, `pep_flag` only). It reads nothing else from `gold_sensitive`, `silver_restricted`, `bronze`, `landing` or `eval`. The list is held in code and a test enforces it (D-120). The screening step is the only code that reads names.

## 8. Feature-use register for sensitive or fairness-relevant features

| Feature | Source | Allowed use | Not allowed | Explainability | Fairness note |
|---|---|---|---|---|---|
| `income_band`, `activity_vs_income_band` | Declared income, banded | Context for customer risk; supporting (never alone, capped) signal for real estate and luxury "beyond means" | A finding from income alone; any use of exact income | Reason text says "money in is above the declared income band" | Income can correlate with protected groups; use only against the customer's own declared band, never to rank people by wealth; alert rates by band are monitored (section 8 of the design) |
| `pep_flag` | PEP marker | Customer risk and enhanced due diligence note | A finding on its own; counted in detection confidence | Shown as "PEP: review enhanced due diligence" and kept out of the reasons for the pattern | Being a PEP is not itself suspicious (FFIEC and the 2020 interagency statement); a test shows a customer whose only signal is PEP gets no finding |
| `age_band` | Date of birth | Empty in the first version | Raw date of birth; any use without a development analysis and a fairness review | Not applicable yet | Age is a protected characteristic in many places; default off |
| `country_risk`, `owner_country_risk`, `high_risk_out_usd` | Country rating | Geography family signals | Treating residence or nationality as suspicion by itself | Reason text names the country rating | Country can proxy for nationality or ethnicity; geography never counts as the only family |
| Name closeness | Names | Screening step only | Blocking on a fuzzy match; any name stored outside the screening step | Class and the matched entry id are shown, not the names | Transliteration and common names create unequal false-alarm rates by language or origin; the false-alarm rate is monitored by country group |

## Amendment 1 (2026-12-06, owner approval of the design package; D-140)

The owner approved the four documents as the baseline with these decisions. Where this section and the text above differ, this section governs.

| No. | Change |
|---|---|
| 1 | **Dataset names.** The four new datasets are **6C-A and 6C-B (development)** and **6C-C and 6C-D (sealed)**, 6,000 customers each, 12 months of transactions, 20 laundering and 40 look-alike scenarios per typology per dataset. They replace the names DEV1, DEV2, SEAL1 and SEAL2 used above. The earlier datasets A to F keep their names and stay closed or development as before. |
| 2 | **Seeds.** Development seeds: 6C-A = 61000001, 6C-B = 62000001. The sealed seeds are random, kept in a vault folder outside the repository, never printed or written in a document; only SHA-256 commitments are published (SEALED_COMMITMENTS.md). They replace the proposed 71000001 and 72000001. A seed of any earlier dataset can never be reused (tested). |
| 3 | **Folders.** Development data: `local_data/c6_a`, `local_data/c6_b` (not committed). Sealed data, held-out templates and answer-key checksums: the vault folder next to the repository (`AML_vault`), never inside it. The independent agent's workspace is a separate folder holding only the specification and the generator's helper interfaces. |
| 4 | **Independent agent.** Approved for the held-out templates and look-alike families (templates 5 and 6, families 6 and 7). It works from the dataset specification, without access to detection rules, thresholds or development templates, and does not copy them; it documents scenario coverage and expected evidence. Its output goes to the vault and is not read until the final evaluation; automated checks print counts only. Limit: this environment cannot sandbox an agent, so isolation rests on a separate workspace, written instructions and an audit of its tool calls, which is reported to the owner. |
| 5 | **Blocking.** An automatic block needs an authoritative identifier match under the documented policy SBP-1 (SANCTIONS_BLOCKING_POLICY.md). A fuzzy, partial or similarity-based name match never blocks. A reviewer's decision follows the compliance workflow and does not become an automatic block. This narrows the design text of section 7.4, which also allowed a reviewer confirmation to block. Done in step 6C-1 (D-143). |
| 6 | **Case candidates are in 6C**, kept separate from confirmed investigations. They carry no owner, review status or decision; a person accepts, escalates and decides in the Phase 7 workflow. A test enforces it. |
| 7 | **Data additions** (additive, with migration, rollback and backward-compatibility tests): list-entry identifiers (kind and token), a table of **name aliases**, sanctions **program** code and name, a company **registration identifier**, and a **commodity price history** whose rows carry source, currency, effective dates and provenance (the generator version and parameter set that made the prices). They replace the alias-group id and the "optional" price history of the dataset specification section 7.4. |
| 8 | **Versioned migrations.** All additive changes go through the migration registry (D-141): ordered, checksummed, applied once, rolled back only for the last one, history never edited. |
| 9 | **Restricted data** as approved: income bands as context; PEP for enhanced due diligence and never as evidence by itself; no age bands in the first version; no raw date of birth as a detection feature. |
| 10 | **A finding about the Gold invoice features (C-070).** In dataset A the overpaid and below-range invoice counts were 0 for every customer because the generated data has none (every invoice is paid exactly in full; none is priced below its range), not because Gold is wrong; Gold counts them correctly on made-up rows. A latent weakness was found: Gold leaves an invoice out silently when the exchange-rate table has no row for its issue date, even for dollars. The invoice reconciliation of 6C must treat dollars as rate 1 and flag a missing rate as incomplete (D-006). The generator must produce overpaid, underpaid and below-range invoices (acceptance check in the dataset specification). |

## Amendment 2 (2026-12-12, owner decision; D-167)

Where this section and the text above differ, this section governs.

| No. | Change |
|---|---|
| 1 | **Who is compared with whom.** A category holds everyone it describes, narrower groups included. A customer is given the narrowest one holding at least **20 other** customers, otherwise the widest, and is compared with the others only. |
| 2 | **Too few.** With fewer than 20 others even in the widest category, `peer_count` is stored and `peer_median`, `peer_mad` and `peer_z` are empty. |
| 3 | **Columns.** `peer_count`, `peer_median` and `peer_mad` are added to `baseline_metric_daily` by migration M004, whose roll-back removes exactly these three. |
| 4 | **Income band.** The band named "if approved" for groups of people is deferred to group 4c. |
| 5 | **Ablation.** `peer_z` and the figures behind it are left out with the volume signals (D-160). |

## Amendment 3 (2026-12-13, owner decision; D-168)

Where this section and the text above differ, this section governs.

| No. | Change |
|---|---|
| 1 | **Reversed.** A payment counts as reversed from the day its reversal was recorded; clock times are not compared; a rejected or never-recorded reversal does not count. |
| 2 | **Links.** A link is judged on its own two payments, the money in and the money out, on the day the money out was recorded (the link day). If either has a reversal recorded by then, no link is made. A reversal recorded after the link day leaves the link stored. |
| 3 | **Not carried forward.** A reversal of a payment further up the chain does not disqualify a later link. |
| 4 | **Paths.** A path is judged on the day its last payment was recorded (the path day). It is not written, nor made longer, when any payment on it has a reversal recorded by then. |
| 5 | **Split and merge.** Only eligible links count: those known on the path day whose own two payments have no reversal recorded by then. A link can stay stored and still not count. |
| 6 | **Signals.** A day's forwarded shares leave out payments reversed by that day. Earlier days are not changed. |
| 7 | **Rule name.** `FIFO_168H` is kept. |

## Amendment 4 (2026-12-13, owner decision; D-169)

Where this section and the text above differ, this section governs.

| No. | Change |
|---|---|
| 1 | **Limit.** At most 50 paths are kept for one starting payment. |
| 2 | **Order.** Places go to the earliest path day first; within a day, by the path's payments after the first, in order (payment id, then the paying account); a path stands before any longer path that begins with it. |
| 3 | **Mark.** `truncated` is true on the paths dated the day the 50th place is filled. Rows of earlier days stay false. |
| 4 | **Meaning.** The limit was reached and the list may be incomplete, even if no further path ever arrives. |
| 5 | **Past results.** A day's paths rest on what was recorded by the end of it. While the newest day's data is arriving, its results can change. An earlier day's results can also change in a new build if records dated to it are loaded late. A payment that happened earlier but is recorded now changes only days from its recorded day on. The system neither checks that a day is complete nor keeps past results fixed. |
| 6 | **Four payments.** A chain longer than four payments may have its continuation omitted; no path row is marked; loops and longer chains may not appear in the path output. A read-only report lists stored links one payment beyond paths of four; it is an indicator, not proof that the output is complete. This is an accepted exception, for this limit only, to the requirement that a capped search is flagged; the depth is to be reassessed with group 4b before the detection framework is frozen (D-170; G4a report, section 11.8). |
| 7 | **What a path is.** A path starts at a payment that no link produced; the first two, three and four payments of a chain from it are paths. Later stretches of the chain are not. |
