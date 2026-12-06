# Stage 6C technical design: better detection quality

Date: 2026-12-06. Status: **a design only. Nothing in it is built.** It waits for your approval. Nothing here changes a frozen rule, touches `main`, runs in Databricks, deploys anything or creates new data.

How this was prepared: the analysis uses only the two development datasets A and B (their answer key is allowed for development, through the diagnosis program) and label-free counts from their detection runs. The sealed datasets C, D, E and F were not opened. The numbers quoted from them are the results already recorded in D-134 and D-138; nothing was recomputed or tuned on them.

All data is made up and written by the same author as the rules. Nothing below says how a real bank would do. Where a number was not measured it says **Not measured yet**.

---

## 0. The short version

**The problem in one paragraph.** Today every rule looks at one customer, in a monthly snapshot, and adds up points for a handful of facts. That is why ordinary customers get flagged (a shop, a home buyer and a launderer can all show "large payments, several payers"), why some laundering is missed (it is spread over two months, or over several accounts, and one customer's snapshot never shows the whole), and why some findings have no payments behind them (trade and crypto cite nothing).

**What the design changes, in five moves.**
1. **Look at relationships, not only at one customer:** who pays whom, which accounts end up paying the same destination, who owns which company, which devices are shared, which wallets pass crypto along. (A "graph": dots for customers and companies, lines for money and ownership.)
2. **Look at behaviour over time, not one month end:** daily rolling windows, how a customer differs from their own past, how quickly money moves on, how new the people they pay are.
3. **Ask for several independent kinds of evidence,** and count each kind once, so two facts that really say the same thing do not add up twice.
4. **Keep three separate numbers:** how sure we are that a pattern is real (detection confidence), how risky the customer is (customer risk), and what a person should open first (investigation priority).
5. **Prove it better,** with more varied made-up laundering and more varied innocent look-alikes, on data that stays separate from tuning, reporting every typology on its own, with its uncertainty.

**What it will not do:** raise limits or hide alerts to look better. Where recall falls, it will say so.

**What it needs from you** (section 11): approval of the design; approval to make new datasets and to change the data generator for more varied scenarios; approval for two Gold additions; and, only later and separately, Databricks.

---

## 1. Words used here (read once)

| Word | Plain meaning |
|---|---|
| Typology | A named way of laundering money (for example "structuring"). There are 12. |
| Finding | One alert from one rule about one customer or account. |
| Precision | Of the customers we flag, the share who really are laundering. High precision means few false alarms. |
| Recall | Of the customers who really are laundering, the share we flag. High recall means few misses. |
| False-positive rate | The share of innocent customers we flag. |
| Look-alike | An innocent customer built to look like a launderer (a shop, a start-up, a wealthy buyer). |
| Gold | The table layer of facts the detection reads (for example "money in over 30 days"). |
| Sealed dataset | Made-up data nobody looks at while building the rules, scored once at the end. |
| Signal | One measured behaviour, with a strength and the payments behind it. |
| Family | A kind of evidence (money flow, shape of payers, how new, links, cash, geography, profile). Two signals from one family count as one kind of evidence. |
| Graph / network | Dots (customers, companies, accounts, devices, wallets) joined by lines (payments, ownership, shared devices). |
| Entity resolution | Deciding whether two records are the same person or company despite different spelling. |

---

## 2. Where we are (facts, with where they come from)

| Measure | Result | Source |
|---|---|---|
| Three old patterns, combined HIGH queue, sealed E and F | precision 0.381, recall 0.364 together (E 0.522 and 0.545; F 0.210 and 0.182) | D-134 |
| Nine new patterns, pooled over sealed C and D, any finding | precision 0.02 to 0.31; recall 0.29 to 1.00 | D-138 |
| All twelve, combined HIGH queue, sealed C and D | precision 0.126 to 0.153; recall 0.43 to 0.46 | D-138 |
| Customers flagged by more than one rule (development A and B) | about 30% (101 of 354; 104 of 348) | label-free count, this stage |
| Findings with no payment cited (A and B) | all trade-based and all crypto findings; real estate, luxury and the own-name sanctions rule cite a median of 1 payment | label-free count, this stage |

---

## 3. Root-cause analysis, typology by typology

Each row is what the development data (A and B) showed. "Missed" means a planted laundering story the rules did not flag. All twelve are covered; the ones the owner named as priorities are marked with a star.

### 3.1 Structuring (cash split to stay under the reporting limit) ★

| Question | Finding |
|---|---|
| Why are innocent customers flagged? | Before D3 the main cause was businesses with routine cash (fixed by judging persons only, D-133). What remains: the innocent look-alikes make the same number of near-limit deposits (3 to 5 in 90 days) as the launderers, so deposit count alone cannot tell them apart. |
| Why are stories missed? | The "several people handed in cash" fact is empty on most days (the data records the person who handed in cash only sometimes). The customer-level rule needs two accounts. The 90-day count cannot tell a burst of deposits in a week from the same deposits spread over three months. |
| Evidence | Cash deposits are cited. Good. |
| Missing Gold features | Burst counts inside 7 and 14 days (the 30 and 7-day counts now exist, but the frozen rules do not use them); deposit regularity (same weekday, same amount); the same person handing cash into several customers' accounts. |

### 3.2 Layering (moving money through accounts to blur its trail)

| Question | Finding |
|---|---|
| Innocent flagged? | Spending from savings (fixed in D3); what remains are salary and supplier chains and people moving their own money between their accounts, which have the same shape. |
| Missed? | The rule looks at one account. The planted chains run over several accounts of different customers; no chain is ever followed. "Money came back" (a circle) was never true on any laundering story's days, so that sign never helped. A pass-through that is slower than 48 hours is not counted as passed on. |
| Evidence | Quick payments out are cited, not the chain. |
| Missing | The chain itself: path of money over 2 to 4 hops with times; share of each inflow forwarded to the same next account; delay per hop. |

### 3.3 Money mule ★

| Question | Finding |
|---|---|
| Innocent flagged? | Fixed mostly in D3 (payees must be 2 or fewer). What remains: families and students who receive from a few people and pay one person. |
| Missed? | Recall swung from 3 of 3 stories on E to 1 of 3 on F, so the rule is not stable. A mule that pays three or more payees, or that keeps part of the money for a week, is missed. The rule sees one account; the mule accounts of one planted story also share a device and pay the **same destination**, which no rule uses. |
| Evidence | Payments in and the quick payments out are cited. Good. |
| Missing | Destination convergence (how many of our customers pay the same outside party); cohort features (new accounts opened close together, same device, same destination); delay from receipt to forwarding as a distribution, not one 48-hour line. |

### 3.4 Funnel accounts ★

| Question | Finding |
|---|---|
| Innocent flagged? | Customers who spend: they take cash in several regions and pay many payees. Fixed by asking for 2 or fewer payees (D-137). |
| Missed? | The funnel in dataset B collects cash in one month and sends it abroad in the next. A month-end snapshot sees the collection at one month end and the transfer at the next, never both. The "people who handed in cash" fact is mostly empty. |
| Evidence | Cash deposits and quick payments are cited. |
| Missing | A daily rolling view (collect over 14 days, send within the next 14); a link from "money collected" to "money sent on" (matching); fan-in and fan-out counts for the account; the destination shared with other funnels. |

### 3.5 Shell companies ★

| Question | Finding |
|---|---|
| Innocent flagged? | Start-ups and holding companies have the same few staff and shared address; 27 and 32 ordinary companies are flagged on A and B. |
| Missed? | Older shells (one planted shell in A was over 7 years old) do not look young. No rule looks at who owns whom. |
| Evidence | Only quick payments out. |
| Missing | The ownership network: one owner behind several companies, nested or circular ownership, companies sharing an address or a director, companies with an owner in a high-risk country; company age against money moved; no regular payroll-like payments. |

### 3.6 Trade-based laundering ★

| Question | Finding |
|---|---|
| Innocent flagged? | Look-alikes with real price swings, part shipments and instalments. (On the development data the ordinary-customer count is 0 after D-137, but only because the rule needs a price 1.5 times the usual.) |
| Missed? | A price below the range and an invoice overpaid never appear: both features are 0 for every customer in dataset A. **It is not yet known whether that is a defect in the Gold definition or simply absent from the data. This needs checking first.** The rule never reaches HIGH because nothing independent confirms it. |
| Evidence | **None cited.** Findings carry only stored values. |
| Missing | Invoice-level analysis: each invoice's price against that commodity's range; the payment matched to the invoice; shipment against invoice quantity; repeated trading with the same counterparty; trading between companies that share an owner or address. Evidence links to invoices and shipments. |

### 3.7 Cash-intensive businesses

| Question | Finding |
|---|---|
| Innocent flagged? | Seasonal peaks and growing businesses: the cash ratio against the declared figure is 2.5 times or more for about 6% of businesses with a declared figure (counted without the answer key). |
| Missed? | The planted cash businesses sit at 2.9 to 3.5 times, right at the limit, and one at 2.89 was missed. A business with low declared cash never looks unusual. |
| Evidence | Cash deposits cited. |
| Missing | The business against its own past months (a sudden jump), against others in its industry, cash share trend, and whether the cash leaves again. |

### 3.8 Crypto conversion and cycling ★

| Question | Finding |
|---|---|
| Innocent flagged? | Frequent traders and holders who move coins to their own wallets look the same in 90-day totals. |
| Missed? | The planted flows pass through about 3 wallets each (10 pass-through wallets across 3 stories) plus facilitators; the rule sees only totals bought and sent. Stories on E and F were missed. |
| Evidence | **None cited**, although the data holds the crypto events. |
| Missing | The wallet chain: hops, time between receiving and sending on, the kind of wallet (exchange, self-hosted, mixing, unknown), the share ending at a mixer. Evidence links to crypto events. |

### 3.9 Real estate integration

| Question | Finding |
|---|---|
| Innocent flagged? | Ordinary buyers also pay 50,000 dollars or more and exceed three months of expected volume; 44 to 60 false alarms per dataset. |
| Missed? | About two thirds of the planted ones are found (pooled recall 0.67). What marks them is several sources of money in just before the purchase (about 4 outside payers per story) and money out matching money in, which ordinary buyers also show, so the rule can only give them little weight. |
| Evidence | Only the payment to the seller (a median of 1). |
| Missing | Source-of-funds pattern (number of distinct new payers in the 30 days before), the buyer's history of large payments, a link to the sources' own relations; the declared source of funds and income (held in the restricted area, off limits without your approval). |

### 3.10 Luxury asset integration

Same shape as real estate: ordinary wealthy buyers are flagged (51 to 69 false alarms per dataset); planted buyers are cash-funded or use several sources; evidence is a median of 1 payment. Missing: the customer's own history of luxury spending, expected volume by segment, cash and crypto funding in the same window.

### 3.11 Hawala and informal value transfer

Works best (pooled precision 0.22, recall 0.83). Remaining weakness: ordinary remittance users and community groups. Missing: the settlement partner (the party that receives the collected money abroad), two-way balancing flows between collectors, many payers into one customer then one transfer out.

### 3.12 Sanctions evasion ★

| Question | Finding |
|---|---|
| Innocent flagged? | The main cause is names. Common words in company names make many ordinary companies "close" to a listed name; 132 to 153 customers are flagged wrongly per dataset. The first version at 0.88 closeness flagged 134 and 195 ordinary customers on A and B by their own name alone. |
| Missed? | None are missed (recall 1.0), but the planted cases are not the customer's own name. The stories contain a listed **owner** or a listed **outside company** (counts of story parts showed it). |
| Evidence | The list entries are cited, but the payments cited are any payment to a high-risk country, **not the payments to the listed company**. |
| Missing | Real entity resolution: weight rare words more than common ones, compare country and registration, handle aliases, use ownership share (for example 25% or more), follow ownership more than one step, and tie the match to the money sent. Date of birth and country are held in the restricted area and need your approval. |

### 3.13 Overlap between rules (correlated signals)

Counted without any answer key on A and B:
- About 30% of flagged customers are flagged by two or more rules (253 of 354 by one rule in A; 244 of 348 in B).
- The most overlapping pairs are the account and customer versions of structuring (75% to 100% of the smaller set: they are the same evidence twice), the counterparty-sanctions rule with trade, cash-intensive, funnel and shell (companies with many counterparties match more names by chance: 39% to 73% of the smaller set), luxury with money-to-high-risk-countries (37%), and cash-intensive with shell (30%).
- Today the combined score adds a fixed 10 points for every further typology, whether or not it is the same facts counted again.

### 3.14 Evidence gaps

| Finding | Detail |
|---|---|
| No payments cited | All trade-based and all crypto findings (0%). |
| Thin | Real estate, luxury and own-name sanctions: median 1 payment. |
| Wrong payments | Sanctions money findings cite payments to high-risk countries, not to the listed company. |
| Unused evidence types | The designed table allows invoices, shipments and crypto events as evidence; none is used. |

### 3.15 Gold features that are missing or unproven

Listed with the design of the features in section 5. The ones to **check first**: `invoices_overpaid_90d` and the "priced below range" count are 0 for every customer on A (defect or absent data?).

---

## 4. The detection architecture

### 4.1 The idea in a picture

```
Silver and Gold facts
   │
   ▼
 SIGNALS  (small, named behaviours, each with a strength 0 to 1, a family, and the records behind it)
   │            e.g. "forwarded 85% of what came in within 24 hours"
   ▼
 BEHAVIOUR BUNDLES  (signals that really measure the same thing are grouped; the group counts once)
   │
   ▼
 TYPOLOGY SCENARIOS  (needs signals from at least two independent families; follows relationships)
   │
   ├──► DETECTION CONFIDENCE   how sure are we this pattern is real (per finding)
   ├──► CUSTOMER RISK          how risky is this customer in general
   └──► INVESTIGATION PRIORITY what should a person open first
```

The three paths use the same signals, but a signal is only allowed to count once toward each number.

### 4.2 Four kinds of building block

1. **Per-customer signals** (what exists today, made richer): rolling windows, pass-through, newness, deviation from the customer's own history.
2. **Relationship signals** (new): they look at the graph.
3. **Evidence links** (new): every finding names the payments, invoices, shipments, crypto events or list entries behind it.
4. **Rolling windows**: a daily view in place of the month-end snapshot, so a pattern spread over two months is seen.

### 4.3 The relationship layer

Four small graphs, each built from tables we already hold (no new data source):

| Graph | Dots | Lines | Used by |
|---|---|---|---|
| Money | accounts, customers, outside parties | payments (amount, time) | mule, funnel, layering, hawala, shell |
| Ownership | people, companies | owns, controls, director of (with share and dates) | shell, sanctions |
| Shared things | customers, devices, addresses | uses, lives at | mule, shell |
| Crypto | wallets | transfers (amount, time) | crypto |

Cheap graph features only, in this stage: counts of neighbours (fan-in, fan-out), shared destination counts, paths of up to 4 hops with a work limit, connected groups (the groups of customers who share a device or a destination). No heavy graph learning (as before: too few labelled cases, hard to explain).

---

## 5. Gold feature engineering

All new columns are **additive** (nothing existing changes), in a new daily table `gold.signal_daily` plus a few extra columns, each with a hand-worked test, the second-calculator check, and the existing migration function for older tables. Nothing runs in Databricks without a separate approval.

| Group | Feature (plain name) | Plain definition | Serves | Source tables |
|---|---|---|---|---|
| Velocity | `tx_burst_ratio` | Payments in the last 7 days divided by the average week of the last 90 days | structuring, funnel, mule | account_activity |
| Velocity | `max_deposits_in_any_7d` | Largest number of near-limit deposits inside any 7-day stretch in 90 days | structuring | account_activity |
| Rolling windows | near-limit counts over 3, 7, 14, 30, 90 days; money in and out over 1, 3, 7, 14, 30, 90 days | The same definition over more windows (7 and 30 days exist since D-135) | structuring, cash | account_activity |
| Pass-through | `forwarded_share_24h`, `forwarded_share_7d` | Share of money in that left within 24 hours or 7 days, matched to the same outflow once | mule, layering, funnel | account_activity |
| Pass-through | `dwell_p25_hours`, `dwell_p75_hours` | How long money stayed, as a spread, not a single middle value | mule, layering | account_activity |
| Pass-through | `forwarded_to_top_party_share` | Share of forwarded money that went to one party | mule, funnel, hawala | account_activity |
| Beneficiary novelty | `new_payee_value_share_30d` | Share of money out that went to parties first paid in the last 30 days | mule, real estate, luxury | account_activity |
| Beneficiary novelty | `first_payment_large_count` | Large first payments to a new party | real estate, luxury, shell | account_activity |
| Own-history deviation | `in_usd_vs_own_90d`, `out_usd_vs_own_90d`, `cash_vs_own_90d` | This month divided by the customer's own median month of the 90 days before, with the spread of those months (a robust z-score) | cash-intensive, luxury, real estate, shell | account_window |
| Peer deviation | `cash_vs_industry`, `volume_vs_segment` | The customer against the median of its industry or customer segment | cash-intensive, shell | customer_profile, business |
| Counterparty network | `destination_fan_in` | How many of our customers paid this outside party in the last 30 days | mule, funnel, layering | network_edge_daily |
| Counterparty network | `shared_destination_customers_30d` | Other customers who paid the same destination as this customer | mule, funnel | network_edge_daily |
| Counterparty network | `fan_in_sources_30d`, `fan_out_destinations_30d` | Distinct sources and destinations of an account | funnel, hawala, mule | account_activity |
| Shared devices | `shared_device_and_destination` | Customers who share a device and also pay the same destination | mule | digital_session, payments |
| Ownership | `owner_company_count`, `owner_in_company_cluster` | Companies one owner stands behind; size of a group of companies linked by owner or address | shell | business_ownership, business |
| Ownership | `ownership_depth`, `circular_ownership` | Steps up the ownership chain; whether a company ends up owning itself | shell, sanctions | business_ownership |
| Ownership | `owner_high_risk_share` | Share of the company owned by owners in high-risk countries | shell, sanctions | business_ownership, country |
| Cash | `cash_conductors_all_accounts_30d` | People who handed in cash across all of a customer's accounts | structuring, funnel | account_activity |
| Crypto flow | `wallet_hops`, `pass_through_wallets`, `received_to_sent_hours` | Steps from the customer's wallet to the end of the chain, wallets that pass coins on, delay between receiving and sending | crypto | crypto_event, crypto_wallet |
| Crypto flow | `to_mixer_share`, `wallet_service_mix` | Share of coins ending at a mixing service; split by wallet type | crypto | crypto_wallet |
| Trade | `invoice_price_zscore`, `invoice_price_band_breach` | Each invoice's price against the usual range of its commodity | trade | trade_invoice, commodity |
| Trade | `invoice_payment_matched_share`, `overpaid_invoice_count` | How much of each invoice was paid, by whom, and when | trade | trade_invoice, payments |
| Trade | `shipped_vs_invoiced`, `related_party_invoice_share` | Quantity shipped against invoiced; share of invoices with companies that share an owner or address | trade | shipment, trade_invoice, business |
| Sanctions | `name_rarity_weight`, `country_match`, `ownership_share` | How rare the shared words are; whether the countries agree; how much of the company the listed owner holds | sanctions | screening step (names), country, business_ownership |
| Evidence | `evidence_link` tables | Each finding linked to the payment, invoice, shipment, crypto event or list entry records | all | all |

Restricted data (not used without your approval): declared income, source of funds, PEP flag and date of birth are in the restricted area. Two of the sanctions and real estate improvements would use them; the design keeps both versions (with and without) so you can choose.

First check: why `invoices_overpaid_90d` and the "priced below range" count are 0 for every customer.

Snapshot change: the pattern values move from month ends to **daily** rows (about 1.1 million rows for 6,000 customers over 180 days; not yet measured on Databricks).

---

## 6. Detection logic for the priority typologies

Each shows the signals, how they are grouped by kind of evidence, and what the finding cites. A finding needs **at least two independent families** (and for the strongest level, three).

### 6.1 Money mule behavioural analysis
- Signals: several payers (shape); forwarded share within 24 hours and 7 days (flow); few payees and one dominant destination (shape); the account is new or woke up (newness); shared device with other customers (link); **the same destination as other mule-like accounts (network)**.
- New idea: a **mule cohort**: accounts that share a device or a destination and were opened or woke up close together are examined as a group; a group with several members raises each member's confidence and cites the others.
- Cites: payments in, payments forwarded, the shared device sessions, the shared destination's payments.

### 6.2 Sanctions entity resolution
Five steps, each separately tested:
1. Clean the names (case, accents, endings), as now.
2. **Block**: only compare names that share a rare word, to keep it fast.
3. **Score** with word weights (a rare word counts more than "John" or "Trading"), word order, and aliases.
4. **Attributes**: country and registration agree or not; date of birth if you approve it. A disagreement lowers the score; an agreement raises it.
5. **Decision classes:** EXACT, STRONG, POSSIBLE, WEAK. Only STRONG and EXACT make findings; POSSIBLE goes to a review list without a score.
- Relationships: own name; owner (with share, 25% or more; up to 2 steps); a controller; a company the customer pays or is paid by, **tied to the dollars exchanged and the payments cited**.
- Only a confirmed own-name match blocks a payment on the fast path, as now.

### 6.3 Shell company relationship analysis
- Signals: company age against money moved (newness); few staff (shape); shared address and shared owner with other companies (link); nested or circular ownership (link); owner in a high-risk country (geography); money passes through quickly (flow); no payroll-like regular payments (shape); invoices only with related companies (link).
- Group analysis: companies in one owner-or-address cluster are judged together; one cluster with several fast-moving members is stronger than one company alone.

### 6.4 Funnel account network detection
- Signals on a **daily rolling** view: many sources over several regions in the last 14 days (shape and geography); few destinations; a **matched** transfer out within the next 14 days (flow); people who handed in cash across all accounts (link); the destination shared with other funnels (network).
- This closes the two-month gap: the collection and the transfer no longer have to fall in one month-end snapshot.

### 6.5 Crypto transaction-flow analysis
- Signals: coins bought and sent on within N hours (flow); number of hops and pass-through wallets (network); wallet kinds (exchange, self-hosted, mixing, unknown) (link); a mixer at the end (link); cross-border cash-out (geography).
- Cites the crypto events along the chain, not only totals.

### 6.6 Trade-based invoice analysis
- Signals per invoice then rolled up per company: price against the commodity band (flow); payment more than the invoice value or from a third party (flow); shipped less than invoiced (shape); trading between companies sharing an owner or address (link); repeated round amounts (shape).
- Findings cite invoice and shipment records and the payments matched to them. Three independent families can now exist, so the guard of D-131 can apply to this rule.

### 6.7 Structuring across rolling windows
- Signals: near-limit deposit counts over 3, 7, 14, 30 and 90 days (cash); the largest burst in any 7-day stretch (cash); several places and people (link); the same person into several customers (network); regularity (same amount or weekday) (shape); money moved on (flow).
- A cash-only burst stays below HIGH until a second family agrees, as now.
- The frozen structuring rules are not changed; the new rule runs next to them under a new id so both can be compared on the same data.

### 6.8 The other five typologies
Layering (chain and hop delay), cash-intensive (own history and industry peers), real estate and luxury (source-of-funds pattern and own history), hawala (settlement partner and two-way flows) get the same treatment in a later step of the sequence.

---

## 7. Risk scoring methodology

### 7.1 Three numbers, kept apart

| Number | Question it answers | Built from | Range |
|---|---|---|---|
| **Detection confidence** (per finding) | How sure are we that this pattern really happened? | Independent signal families, caps, evidence strength | 0 to 100 |
| **Customer risk** (per customer) | How risky is this customer regardless of this month? | Customer type, age of relationship, past alerts and case outcomes, geography, ownership links; the restricted income and PEP facts only if you approve | 0 to 100 |
| **Investigation priority** (per customer, per day) | Which should a person open first? | Confidence × money involved × recency × typology weight, lowered when the same facts were already reviewed | ordered list |

Why separate: a high-risk customer with a weak pattern and a low-risk customer with a very strong pattern should not get the same number for different reasons.

### 7.2 Detection confidence without double counting
1. Every condition declares the **base facts** it reads and its **family**.
2. Conditions that share a base fact (for example "share passed on" and "rapid-out share") are one **bundle**; a bundle adds only its strongest condition.
3. Within a family, points are capped (the family's strongest signal in full, the next at half, then nothing): two flow signals are not worth two kinds of evidence.
4. A finding needs two independent families to exist and three to reach HIGH, in line with D-131.
5. The reasons always add up to the score, and the score names the records behind each reason.
6. **Calibration:** after the rules are frozen, the score is mapped to the share of its findings that were right on the development data, in bins, so "70" has a meaning (a measured precision), reported with its uncertainty. Not measured yet.

### 7.3 Combining typologies
- Today: strongest finding plus a fixed 10 for each further typology.
- Proposed: a further typology adds only if **its evidence families differ** from the first one's; two typologies resting on the same facts add nothing. Mirror findings (the account and customer versions of structuring) count as one.

### 7.4 Priority
Priority = confidence × exposure (dollars in the pattern, capped) × recency (newer first) × typology weight (set by you, default equal), reduced when a case on the same customer was closed as a false positive recently (kept honest by D-121's rule that history teaches only from the day a case closed). Output is a list with the reasons; it is **not** an alert queue (that is Phase 7).

---

## 8. Evaluation methodology

### 8.1 Data roles (strict)
| Role | Datasets | Rule |
|---|---|---|
| Closed benchmarks | C, D, E, F | Never used for tuning again. Their recorded results stay. |
| Development | A, B (and any new development sets) | Analysis and tuning allowed; the diagnosis program refuses all others. |
| New sealed | to be made (needs your approval) | Opened once, after the rules are frozen, committed and pushed. |

### 8.2 More diverse made-up data (needs your approval to make)
The current data has 3 laundering stories and about 15 look-alikes per typology per dataset, each one built one way. Proposed for new sets: about 10 laundering stories per typology in several variants (different amounts, durations, speed, accounts used, and attempts to evade a rule such as spreading deposits over weeks or keeping a share), and about 30 look-alikes per typology of several kinds (seasonal shop, growing business, student, family, wealthy buyer, community group, frequent crypto trader). **This is a generator change and needs a decision under the data rules (D-074, D-075); it is not done.** Also needed: reduce the remaining data clues (planted customers have more payments than others; nothing is planted in the first 90 days; DECISION_LOG P2-B).

### 8.3 Reporting, for every typology
Precision, recall, false-positive rate, false negatives, with a 95% uncertainty range (so the small numbers are shown as small); stories found; alerts per 1,000 customers; days from the start of a story to the first finding; and **evidence quality**: the share of findings with records behind them, and the share of cited records that are really part of the story.

### 8.4 Tests that keep us honest
- **Ablation:** switch off one family at a time; if results do not change, the family is not needed.
- **Stability:** report each dataset alone and pooled; the spread is part of the result.
- **Frozen before sealed:** the scoring program keeps its current rule: it refuses unless the code is committed and pushed and the findings came from exactly that code.
- **Complexity budget:** each new rule may use a fixed number of conditions; every limit carries a written reason.
- **Label separation:** only the evaluation package reads the answer key (an existing test), and the new diagnosis tool refuses non-development datasets (an existing test).

---

## 9. Testing strategy (code)

| Layer | What is tested |
|---|---|
| Each Gold feature | A hand-worked value on the practice world, the second independent calculator, migration of an older table without losing anything |
| Each signal | A small made-up world with one planted case and one look-alike; strength, family and cited records checked by hand |
| Each rule | Hand-worked scores; the two-family and three-family rules; correlated signals add once |
| Both paths | Slow path equals fast path on every compared fact where both exist; the new daily table's parity with Gold |
| Frozen rules | The existing fingerprint test stays; new detectors have new ids and sit beside the frozen ones |
| Safety | No name outside the screening step; no answer key in detection; additive Gold only |
| Breakage | Break each new piece on purpose and confirm a test fails (done before for 6A and D3) |
| Speed | Runtime of the daily features and the graph steps on the 6,000-customer data, and decision time on the fast path unchanged |

---

## 10. Implementation sequence (each step ends with a stop for your review)

| Step | What | Done when |
|---|---|---|
| 6C-0 | You approve this design and answer the questions in section 11 | Your reply |
| 6C-1 | Check the trade features that are always 0; add the Gold features of section 5 in groups (additive, local only), starting with rolling windows, pass-through and counterparty networks | Hand-worked tests and parity pass; counts of new rows measured |
| 6C-2 | Evidence links and the scoring frame (signals, bundles, families, three numbers); reproduce today's results as a baseline | Baseline numbers match the recorded ones on A and B |
| 6C-3a | Money mule cohort and sanctions entity resolution | Development analysis report; stop |
| 6C-3b | Shell ownership analysis and funnel network | Development analysis report; stop |
| 6C-3c | Crypto flow, trade invoices and structuring over rolling windows | Development analysis report; stop |
| 6C-3d | The remaining five typologies | Development analysis report; stop |
| 6C-4 | Combined customer risk and investigation priority | Reasons add up; no double counting (tested) |
| 6C-5 | Freeze, new sealed data (with your approval), one scoring | The report of section 8.3 |
| 6D | Databricks and deployment | Only with your separate approval |

Nothing in the table starts without your approval of that step.

---

## 11. What I need from you

1. **Approve the design** (or tell me what to change).
2. **New datasets:** how many development and sealed sets, and of what size (suggested: 2 development and 2 sealed of 6,000 customers; about 35 minutes each on this computer, no Databricks). Not generated without your approval.
3. **Generator change** for more varied laundering and look-alike scenarios (a decision under D-074 and D-075).
4. **Gold additions:** approval for the daily signal table and the additive columns of section 5.
5. **Restricted data:** whether any restricted fact (income, PEP, date of birth) may be used, with a test that a forbidden read is refused (D-120), or whether to keep the restricted versions out.
6. **Typology weights** for priority (default: equal).
7. **Priority order** if you want a different one from section 10.

---

## 12. Expected trade-offs (honest)

| Choice | Gain | Cost or risk |
|---|---|---|
| Relationship signals | Catch laundering spread over several accounts; make look-alikes distinguishable | More code and slower runs; a graph is only as good as the links in the data |
| Daily instead of month-end values | Patterns across two months become visible | About 30 times more rows; more storage and time; **Not measured yet on Databricks** |
| Two independent families needed | Fewer false alarms from one repeated fact | Recall can fall where the data holds one kind of evidence only |
| Three separate numbers | Clear meaning; fewer arguments about one score | More to explain and test |
| Entity resolution with attributes | Far fewer name false alarms | Needs country and, ideally, date of birth (restricted); without them it only improves partly |
| More varied made-up scenarios | A fairer test | Still the same author; not a real bank; needs your approval and time |
| Not raising limits | Honest results | The numbers may go up less than a threshold change would suggest, and some may go down |

**What I will not promise:** any precision or recall. Every target is **Not measured yet**. A realistic aim to report against, not a promise: fewer false alarms per true case in the HIGH queue and findings that all name their records; recall held at or above today's, and where it falls, reported plainly. The look-alikes are built to resemble the laundering, so there is a ceiling this data cannot show past.

---

## 13. What stays frozen and what is protected

- D3 and the nine D4 rules are not edited; new detectors get new ids next to them.
- Sealed datasets C, D, E and F are never used for tuning.
- No Databricks run, deploy, new dataset or `main` change without your separate approval.
- The answer key stays separate from everything the detection reads.
