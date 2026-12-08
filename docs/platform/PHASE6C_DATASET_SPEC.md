# Stage 6C dataset-generation specification

Date: 2026-12-06. Status: **a specification only. No dataset has been generated and no generator code has been changed.** It waits for your approval. It belongs to the design in [PHASE6C_DESIGN.md](PHASE6C_DESIGN.md); the tables it feeds are in [PHASE6C_GOLD_DATA_DICTIONARY.md](PHASE6C_GOLD_DATA_DICTIONARY.md); the order of work is in [PHASE6C_ROADMAP.md](PHASE6C_ROADMAP.md).

All data is made up. The same author writes the data and the detection, which is why section 8 sets rules to reduce that weakness. Nothing here says how a real bank would do.

## 0. In plain words

We need new practice data to test the better detection fairly. This document says exactly what the practice data must contain, how many cases of each kind, how some "ways of laundering" are kept hidden from the people tuning the rules, how innocent customers who look suspicious are built, and how we check the data is internally consistent. Nothing is built until you approve.

Words: a **scenario** is one planted story (a laundering case, or an innocent look-alike). A **template** is a recipe for a kind of scenario. A **typology** is a named way of laundering (there are 12). **Development data** is for building and tuning. **Sealed data** is opened once, at the end, after the rules are frozen.

## 1. What you approved (restated) and how this specification answers it

| Your requirement | Where answered |
|---|---|
| Two development datasets, 6,000 customers each | Section 3 |
| Two sealed evaluation datasets, 6,000 customers each | Section 3 |
| Different random seeds | Section 3.2 |
| Varied scenario generation | Sections 4 and 5 (6 laundering templates per typology, 7 look-alike families) |
| Realistic legitimate look-alike behaviour | Section 5 |
| Hold out some scenario templates from development | Section 4.2 (templates 5 and 6, and look-alike families 6 and 7, are absent from development) |
| Adequate independent scenario counts for every typology | Section 3.3 (counts, confidence-interval widths, independence rules) |
| Do not inspect sealed labels or results until the rules are frozen | Section 9 |
| More realistic mule, funnel, layering, crypto, ownership, trade, sanctions and look-alike behaviour | Sections 4 to 6 |
| Referential integrity, reproducibility, realistic timelines | Sections 7 and 10 |

## 2. What the generator does today (facts found by reading its structure, not its laundering parameters)

| Fact | Consequence for this specification |
|---|---|
| Each dataset plants a fixed number of laundering scenarios and look-alikes per typology; today 3 laundering and 15 look-alikes per typology (36 and 180 in all), in 2 variants, A (development) and B (held back), and 3 difficulty levels (easy, medium, hard) | Too few per typology for narrow confidence intervals (3 stories give a range of 23% to 95% for a measured 70%). The variant idea is kept and widened to templates |
| Laundering and look-alike scenarios of one typology draw their customers from the same eligible pool, in the same number (the "fairness rule L4") | Kept. It is what stops customer facts from giving the answer away |
| Scenarios consume about 290 customers of 6,000 (about 5%) | The new counts raise this to about 16% (section 3.3); an actual dry-run must confirm |
| A payment is posted 0 to 6 hours after it happened | **There is no realistic late arrival.** Late-arriving transactions cannot be tested with today's data. Section 7.3 adds them |
| Parts (releases): a part's data never depends on how many parts exist, and a finished part is never rewritten | Kept. Late and backfilled payments are new rows in a later part, never edits to an earlier one |
| The data checker, including leakage ("hint") tests, runs on every dataset | Kept and extended (section 10) |
| Known data clues from Phase 2: customers in planted stories have more payments (16.5 against 9.1 on average); companies are over-represented; nothing is planted in the first 90 days | Section 7.2 removes the first two and shortens the third |

## 3. The four datasets

### 3.1 Roles

| Name | Role | Customers | May be used for |
|---|---|---|---|
| DEV1 | Development (tuning) | 6,000 | Building and tuning rules, features, scores |
| DEV2 | Development (validation) | 6,000 | Checking that what was tuned on DEV1 also holds on a second dataset; still development, so allowed to inform choices |
| SEAL1 | Sealed | 6,000 | One scoring, after the freeze |
| SEAL2 | Sealed | 6,000 | One scoring, after the freeze |
| A and B | Development (existing) | 6,000 | Allowed, as before |
| C, D, E, F | Closed benchmarks | 6,000 | **Never used for tuning again.** Their recorded results stay as they are |

### 3.2 Seeds and names (proposed)

| Dataset | Seed | Folder |
|---|---|---|
| DEV1 | 61000001 | `local_data/c6_dev1` |
| DEV2 | 62000001 | `local_data/c6_dev2` |
| SEAL1 | 71000001 | `local_data/c6_seal1` |
| SEAL2 | 72000001 | `local_data/c6_seal2` |

The seeds differ from every earlier one (20261126, 31000001 to 35000001). Different seeds change the people, accounts, amounts, dates and which customers are drawn. The recipe (counts and templates) differs between development and sealed in the way section 4.2 states.

### 3.3 How many scenarios, and why

Today a typology has 3 laundering scenarios in a dataset. The table shows how wide the 95% uncertainty range (Wilson interval) is for a measured recall of 70% at different counts:

| Independent laundering scenarios measured | Range for a measured 70% | Range for a measured 50% |
|---|---|---|
| 3 (today, one dataset) | 23% to 95% | 13% to 87% |
| 6 (today, two datasets) | 33% to 92% | 19% to 81% |
| 20 (proposed, one dataset) | 48% to 85% | 30% to 70% |
| 40 (proposed, two datasets pooled) | 55% to 82% | 35% to 65% |
| 60 | 57% to 80% | 38% to 62% |

**Proposed counts per dataset, for every typology:**

| Kind | Per typology | All 12 typologies | Notes |
|---|---|---|---|
| Laundering scenarios | 20 | 240 | 40 per typology across the two sealed datasets: a range of about 27 points wide for a measured 70% |
| Look-alike scenarios | 40 | 480 | 2 look-alikes for each laundering one; the look-alikes are the hard negatives. 80 per typology across two datasets |
| Ordinary customers (no scenario) | - | about 5,000 | The base for the false-positive rate. 4,500 ordinary customers with 45 flagged gives a rate of 1.0%, range 0.75% to 1.34% |

Estimated customers inside scenarios: about 330 laundering plus 650 look-alike customers (about 980, 16% of 6,000). **Not measured yet:** the generator must do a dry-run (section 11) to confirm the capacity and the payment count.

**Why the prevalence matters.** In a real bank far fewer than 1 in 100 customers launder. In this data about 5% do. Precision depends on that share, so a precision measured here is higher than the same detector would give in a bank. Every report therefore also gives the **false-positive rate** (which does not depend on the share) and the **prevalence-adjusted precision**: with true-positive rate T, false-positive rate F and a stated share p, precision = T·p / (T·p + F·(1 - p)), reported for p = the data's own share, 1% and 0.1%.

**What "independent" means.** Two laundering scenarios count as independent only when they share no customer, account, device, address or outside party, except the one hub or destination a template deliberately defines inside a single scenario; their dates, amounts, counts and delays are drawn separately; and they start on different dates. A mule ring or a funnel network is one scenario with several customers. A test checks this by looking for links between scenarios (section 10).

### 3.4 What each dataset contains

| Item | DEV1 and DEV2 | SEAL1 and SEAL2 |
|---|---|---|
| Customers, accounts, payments | 6,000 customers; accounts and payments as in the "normal" recipe, scaled by the dry-run | Same |
| Period | Proposed 12 months (decision 3 in section 12); the existing sets are 6 months | Same as development |
| Laundering scenarios per typology | 20, from templates 1 to 4 (5 each) | 20: from templates 1 to 4 (3 each, 12 in all) and from templates 5 and 6 (4 each, 8 in all, **absent from development**) |
| Look-alike scenarios per typology | 40, from families 1 to 5 (8 each) | 40: families 1 to 5 (6 each, 30 in all) and families 6 and 7 (5 each, 10 in all, **absent from development**) |
| Difficulty (evasion level) | Mixed: 40% none, 40% moderate, 20% strong | Same mix |
| Late-arriving payments | Yes (section 7.3) | Yes, same model, other seed |
| Backfill release | 1 part holding payments dated up to 60 days earlier | Same |

## 4. Laundering templates (6 for each typology)

### 4.1 How the templates were chosen

The templates are written from public descriptions, not from the existing generator or from the detection rules: the FATF and FinCEN typology notes already in `typology_docs/`, and the eight laundering shapes of the public IBM AMLworld work (fan-out, fan-in, gather-scatter, scatter-gather, simple cycle, random, bipartite and stack; Altman et al., arXiv 2306.16424). Where several templates exist for a typology they differ in shape, speed, number of accounts and how they hide.

### 4.2 Which templates are held out

> **WITHDRAWN DRAFTS (2026-12-06, Amendment 2).** Every row below numbered T5 or T6, and the columns L6 and L7 of section 5, are one-line drafts written by the development author before the independent-writer decision (D-140, D-145). They are **not held-out templates**: the development author wrote and knows them and this repository is public. They are withdrawn, kept here only as history, never generated and never given to the independent writer. They are **replaced by independently authored templates** that the writer agent will produce (see PHASE6C_ACCESS_CONTROL.md). The words "sealed only" in the original text described the earlier plan.

Templates 1 to 4 are in development and in sealed data. **Templates 5 and 6 (and look-alike families 6 and 7) appear only in the sealed data.** They test whether detection still works on a way of laundering it was not built against. Results are reported separately for seen and unseen templates. With 8 unseen scenarios per typology in each sealed dataset (16 across both), the unseen-template range is wide (a measured 70% has a range of 46% to 87%); it is reported as indicative.

Who writes templates 5 and 6 matters: if the same author who writes the detection also writes them, they are not truly unseen. Two options (decision 4 in section 12): (a) the same author, with the rule that those templates are written first, kept in a separate module and never opened while the detection is built; (b) **recommended:** a separate agent writes them from this specification alone, without seeing detection code or development results. Option (b) needs your approval to start a separate agent.

### 4.3 The catalogue

> **WITHDRAWN DRAFTS (2026-12-06, Amendment 2).** Every row below numbered T5 or T6, and the columns L6 and L7 of section 5, are one-line drafts written by the development author before the independent-writer decision (D-140, D-145). They are **not held-out templates**: the development author wrote and knows them and this repository is public. They are withdrawn, kept here only as history, never generated and never given to the independent writer. They are **replaced by independently authored templates** that the writer agent will produce (see PHASE6C_ACCESS_CONTROL.md). The words "sealed only" in the original text described the earlier plan.

Column "Hides by" gives the evasion: none, slow (spreads over time), split (spreads over accounts or people), blend (mixes with normal activity).

**1. Structuring (cash split to stay under the 10,000 dollar reporting limit)**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | One-person smurfing | 3 to 8 cash deposits of 7,000 to 9,900 dollars into one account at one branch over 2 to 6 weeks | none | dev, sealed |
| T2 | Rotating places | The same pattern across 3 to 6 branches and machines | split | dev, sealed |
| T3 | Several depositors | 3 to 6 different people hand in cash for one account | split | dev, sealed |
| T4 | Own accounts | Deposits spread over 2 to 4 of the customer's own accounts | split | dev, sealed |
| T5 | Smurf network | A group of unrelated people's accounts receive cash, then pass it to one collecting account | split, blend | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Slow drip | Amounts vary from 6,500 to 9,900 dollars over 10 to 14 weeks, mixed with small ordinary cash, with periodic transfers out | slow, blend | WITHDRAWN draft (was: sealed only); not a held-out template |

**2. Layering (moving money through accounts to blur its trail)**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Three-hop chain | Money passes through 3 customers' accounts within 72 hours, 1% to 3% kept at each hop | none | dev, sealed |
| T2 | Scatter-gather | One account sends to 4 to 8 intermediaries, who all pay one account | split | dev, sealed |
| T3 | Round trip | Money returns to its source through 3 to 4 accounts | none | dev, sealed |
| T4 | Cross-border hop | Domestic account, a foreign company, back to a domestic account | split | dev, sealed |
| T5 | Stack | 6 or more accounts with varied delays; hops staggered over weeks | slow, split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Gather-scatter with invoices | Several payers into one company account, then split to many payees with invoice references | blend | WITHDRAWN draft (was: sealed only); not a held-out template |

**3. Money mules**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Recruited student | A new account receives from 3 to 6 payers and forwards to one destination within 24 hours, keeping 5% to 10% | none | dev, sealed |
| T2 | Ring | 5 to 12 accounts opened within 30 days, sharing a device or address, all forwarding to one hub | split | dev, sealed |
| T3 | Job-scam mule | Many small inbound payments, then outbound to a crypto exchange or money-service business | blend | dev, sealed |
| T4 | Two-tier | Mule to mule to hub | split | dev, sealed |
| T5 | Woken account | An old dormant account suddenly active for 2 to 3 weeks, then quiet | slow | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Slow mule | Forwards weekly, keeps a share, mixes with ordinary-looking spending | slow, blend | WITHDRAWN draft (was: sealed only); not a held-out template |

**4. Funnel accounts**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Regional cash funnel | Cash deposits by many people across 4 to 8 regions, then one transfer abroad | none | dev, sealed |
| T2 | Two-level funnel | Collector accounts pay an intermediate account, which pays the destination | split | dev, sealed |
| T3 | Online funnel | Many small online payers (not cash) into a collector, then abroad | blend | dev, sealed |
| T4 | Scheduled cash-out | Weekly collection and weekly transfer | slow | dev, sealed |
| T5 | Funnel network | Several funnels sharing one destination, staggered in time | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Household group | A funnel run through several accounts of one household or business group | split, blend | WITHDRAWN draft (was: sealed only); not a held-out template |

**5. Shell companies**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Young shell | A company under a year old, 0 to 3 staff, shared address, money moves through quickly | none | dev, sealed |
| T2 | Nominee chain | Ownership through 2 to 3 holding companies to a hidden owner (nominee) | split | dev, sealed |
| T3 | Circular group | 3 to 5 companies own each other and trade invoices | split | dev, sealed |
| T4 | Shared registered group | Companies sharing an address and a director; money fans across them | split | dev, sealed |
| T5 | Aged shell | A company over 7 years old, reactivated, no payroll-like payments, large irregular flows | slow | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Threshold ownership | Owners each hold just under 25% through a foreign agent | split | WITHDRAWN draft (was: sealed only); not a held-out template |

**6. Trade-based laundering**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Over-invoiced import | Unit price 1.8 to 4 times the commodity band, paid in full | none | dev, sealed |
| T2 | Under-invoiced export | Price below the band, with a side payment | none | dev, sealed |
| T3 | Phantom shipment | Invoice paid, no shipment or much less quantity | none | dev, sealed |
| T4 | Duplicate invoicing | The same shipment invoiced and paid twice | split | dev, sealed |
| T5 | Third-party payer and carousel | Payment by a company that is not the buyer; goods traded round related companies | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Mixed pricing | Normal invoices with occasional outliers and quantity manipulation | blend | WITHDRAWN draft (was: sealed only); not a held-out template |

**7. Cash-intensive businesses**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Over capacity | A car wash or restaurant deposits 3 to 5 times its declared capacity | none | dev, sealed |
| T2 | Ramp-up | Cash rises gradually over 8 to 12 weeks | slow | dev, sealed |
| T3 | Commingled | Illicit cash mixed with real takings | blend | dev, sealed |
| T4 | To the owner | Cash passes to the owner's personal accounts or abroad | split | dev, sealed |
| T5 | Several outlets | Cash split over several outlets and accounts under one owner | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Near-limit deposits | Deposits rotate places and stay near the reporting limit | split, slow | WITHDRAWN draft (was: sealed only); not a held-out template |

**8. Crypto cycling**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Mixer route | Fiat to an exchange, to a wallet, to a mixer, to another exchange, cash out | none | dev, sealed |
| T2 | Peel chain | Many hops, each passing most of the coins on | split | dev, sealed |
| T3 | Chain hopping | Swaps across several assets between hops | blend | dev, sealed |
| T4 | Small deposits | Many small deposits to several wallets, then consolidation | split | dev, sealed |
| T5 | Over-the-counter desk | Coins pass through an over-the-counter service with cross-border cash-out | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Shared wallets | Wallets owned by several customers feed one wallet | split | WITHDRAWN draft (was: sealed only); not a held-out template |

**9. Real estate**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Pooled purchase | Several unrelated sources pay in just before a purchase, beyond declared income | none | dev, sealed |
| T2 | Through a company | Purchase made by a shell company | split | dev, sealed |
| T3 | Flip with related loans | Rapid resale with loans from related parties | blend | dev, sealed |
| T4 | New customer, all cash | A recently onboarded customer pays all cash | none | dev, sealed |
| T5 | Family nominee | A relative pays for the buyer | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Staged payments | Deposit and instalments from foreign accounts | slow | WITHDRAWN draft (was: sealed only); not a held-out template |

**10. Luxury assets**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Cash-funded purchase | A car or jewellery bought with recently paid-in cash, beyond declared income | none | dev, sealed |
| T2 | Several dealers | Many purchases at several dealers in a short time, then resale | split | dev, sealed |
| T3 | Paid by third parties | Others pay the seller | split | dev, sealed |
| T4 | Art through an agent | Overpayment through an intermediary | blend | dev, sealed |
| T5 | Crypto-funded | Purchase paid from crypto proceeds | blend | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Quick refund | Purchase then a refund to a different account | split | WITHDRAWN draft (was: sealed only); not a held-out template |

**11. Hawala**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Collector | One customer receives from many senders and settles through a money-service partner | none | dev, sealed |
| T2 | Mirror payments | Matched amounts in and out across two countries | split | dev, sealed |
| T3 | Community collective | A community account with periodic bulk transfers | blend | dev, sealed |
| T4 | Trade settlement | Settlement through over-invoiced trade | blend | dev, sealed |
| T5 | Dealer network | Several dealers settle with each other | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Low and slow | Small regular remittances to many recipients | slow | WITHDRAWN draft (was: sealed only); not a held-out template |

**12. Sanctions evasion**

| No. | Template | What happens | Hides by | Set |
|---|---|---|---|---|
| T1 | Listed owner | A listed person owns 25% or more (aggregated 50% or more) of a customer's company | none | dev, sealed |
| T2 | Listed counterparty | The customer pays a company owned by a listed party | none | dev, sealed |
| T3 | Identifier match | The customer's identifier equals a listed entry's identifier (authoritative match) | none | dev, sealed |
| T4 | Alias or spelling variant | A listed person's alias or transliteration, with the same country and identifier | blend | dev, sealed |
| T5 | Aggregated 50% rule | Two listed owners with 30% and 25% | split | WITHDRAWN draft (was: sealed only); not a held-out template |
| T6 | Layered ownership | Listed owner, holding company, company, with payments via a third country | split | WITHDRAWN draft (was: sealed only); not a held-out template |

## 5. Look-alike families (7 for each typology)

A look-alike is an innocent customer built to share some signs with the laundering. Families 1 to 5 are in development and sealed data, **6 and 7 only in sealed data** (the L6 and L7 entries in this table are withdrawn drafts, see Amendment 2; the independent writer produces the real families 6 and 7). Each laundering scenario is paired with two look-alikes of the same typology, drawn from the same eligible customers (the fairness rule L4).

| Typology | L1 | L2 | L3 | L4 | L5 | L6 (WITHDRAWN draft; not held-out) | L7 (WITHDRAWN draft; not held-out) |
|---|---|---|---|---|---|---|---|
| Structuring | Market trader banking daily | Landlord taking cash rent | Club collections with several people | Seasonal cash shop | One-off large cash sale paid in pieces | Vending operator with fixed deposits | Charity cash collection |
| Layering | Salary to rent to supplier | Parent and child transfers | Person moving own savings between own accounts | Payroll processor | Reseller passing money through | Broker settlement | Escrow payments |
| Money mule | Family sharing a device | Student with allowance and part-time pay | Marketplace seller payouts | Flatmates splitting bills | Charity fundraiser paying one beneficiary | New customer's onboarding burst | Gig worker paid by several apps |
| Funnel | Club dues | Landlord with several properties | Online seller | Crowdfunding | Church collections | Market stall co-operative | School fund |
| Shell company | Start-up | Holding company | Property vehicle | Firm at a shared virtual office | Franchise outlet with a shared parent | Family-owned group | Professional practice sharing premises |
| Trade-based | Real price swings | Part shipments and instalments | Currency effects | Bulk discounts | Intercompany pricing, documented | Seasonal goods | Commodity broker |
| Cash-intensive | Holiday peak | Growing business | Festival spike | Laundromat declared correctly | Reopening after closure | Market stall | Cash-in-transit client |
| Crypto | Frequent trader | DeFi user | Miner | Pay in crypto | Self-custody mover | Charity donations | Exchange arbitrage |
| Real estate | Mortgage purchase | Inheritance | Sale of a previous home | Family gift | Investor with several properties | Downsizing | Relocation purchase |
| Luxury assets | Wealthy customer | Collector | Company vehicle | Wedding jewellery | Trade-in sale | Auction buyer | Corporate gift |
| Hawala | Ordinary remittance customer | Savings circle | Importer paying suppliers | Student paying tuition abroad | Family support abroad | Seasonal worker sending money home | Small trader paying overseas supplier |
| Sanctions | Common-name false friend (other identifier and country) | Entry taken off the list | Similar company name | Lawful trade with higher-risk countries | Partly shared name words | Delisted owner | Same name, different registration |

## 6. Realism requirements

| Area | Requirement |
|---|---|
| Money mule networks | Account opening times clustered (within 30 days for rings); shared devices and addresses for some rings but not all; recruitment-like first payments; a final burst then abandonment; some mules keep a share; two-tier rings |
| Funnel networks | Collectors in several regions; many different depositors; a destination shared by some funnels; weekly and irregular rhythms; cross-border transfers |
| Multi-account layering | Chains across several customers; delays from minutes to days; amounts split and merged; small fees kept; cycles and stacks; both domestic and cross-border hops |
| Crypto wallet chains | Fiat purchase linked to the first crypto event; hops with realistic delays; peel chains; swaps; mixing and over-the-counter services; exchange on- and off-ramps; wallets owned by customers, outside parties or unknown |
| Beneficial ownership | Owners that are people or companies; percentages that add to at most 100%; changes over time (valid from and to); nominee roles; chains of 2 to 4 levels; circular groups; directors shared across companies; shared registered addresses |
| Trade-based laundering | Invoices tied to shipments and to payments; commodity price bands; part shipments; duplicate invoices; third-party payers; time order of invoice, shipment and payment |
| Sanctions relationships | A list with entries for people, companies and (optionally) wallets; entry dates and removal dates; aliases and spelling variants; identifiers for some entries; owners and counterparties linked to entries; look-alikes with common names |
| Legitimate behaviour | Look-alike scenarios exactly as in section 5; ordinary customers with salary cycles, rent, shopping, bills, family transfers, savings moves |

## 7. Data-model and timeline requirements

### 7.1 Referential integrity (every dataset)

Every payment names accounts or outside parties that exist; every account has a holder; every holder row is valid in time; accounts are opened before their first use and closed after their last; every invoice has a buyer and a seller company, every shipment an invoice, every crypto event two wallets, every wallet an owner or none; ownership percentages of one company at one time add to at most 100%; every device and session belongs to a customer; scenario links from the answer key point only to rows that exist. The existing checker covers most of this; the additions are in section 10.

### 7.2 Removing known data clues

| Clue | Required change |
|---|---|
| Customers in planted stories have more payments than others (16.5 against 9.1 today) | Customers drawn for scenarios (laundering and look-alike) get background activity drawn from the same distribution as everyone else; a test compares payment counts of scenario customers and ordinary customers and fails when the means differ by more than a set margin |
| Companies are over-represented among planted customers | Scenario eligibility is stratified so the customer-type mix of scenario customers matches the population, except where a template needs a company |
| Nothing is planted in the first 90 days | Scenarios may start from day 30 (so that 30 days of baseline exist) with about 10% starting earlier and labelled "young baseline"; about 10% are still running at the end (censored) |

### 7.3 Realistic timelines and late arrival

| Feature | Specification |
|---|---|
| Time of day and week | Salaries near the end of the month, rent near the start, business-hours cash deposits, fewer payments on weekends and holidays, evening online payments |
| Posting delay | Replaces today's flat 0 to 6 hours with a mixture: about 85% posted the same day, 12% in 1 to 3 days, 3% in 4 to 15 days; two outside banks' feeds are always 2 to 5 days late; weekend and holiday delays |
| Late-arriving payments | The recorded date is later than the event date; the payment appears in a later part (release); the part is new, not a rewrite of an earlier one |
| Backfill release | One release holds payments dated up to 60 days before its period (as when a new source is onboarded) |
| Reversals | As today: a payment later undone; recorded date of the reversal later than the payment's |
| Answer key | For every scenario payment: whether it arrived late and by how many days, so detection delay can be measured |

### 7.4 Additive data-model changes (decision 2 in section 12)

| Change | Why | Effect |
|---|---|---|
| `watchlist_entry`: add an identifier, an alias-group id and a program name (all nullable) | Authoritative identifier matches and aliases for the sanctions typology | New nullable columns in the design file, the Bronze contract and Silver; old data stays valid |
| `business`: add a registration identifier (nullable) | Company-level identifier match | Same |
| Optional: a commodity price history (date, commodity, band) | So trade look-alikes have real price swings and reference prices move over time | New table; today there is one fixed band per commodity |

Each change follows the data-model rules (changing the design file, regenerating, and the pilot's fingerprint test changes only with a decision, D-074).

## 8. Reducing the "same author" weakness

| Measure | What it does |
|---|---|
| Templates written from public sources | The recipes do not come from the detection rules |
| Held-out templates and look-alike families | Detection is tested on shapes it was not built against |
| Optional separate author for the held-out templates | Strongest independence (section 4.2) |
| Distinct seeds, recipes and eligible-customer pools | The sealed data is not a copy of the development data |
| Separate reporting of seen and unseen templates | Shows how much performance depends on having seen the shape |
| Prevalence-adjusted metrics | Corrects the over-large share of laundering |
| Process rule | Nobody reads the sealed answer key or the held-out template code while the detection is built |

## 9. Sealed-data protocol

1. Sealed datasets are generated after the detection is frozen (decision 5 in section 12). If you prefer them earlier, they are generated and left closed.
2. When a sealed dataset is generated, the checksum of every answer-key file is recorded in a committed manifest (checksums only, not content). Any later change shows as a different checksum.
3. The scoring program refuses to score a sealed dataset unless a freeze manifest naming the exact rules, features, scores, configuration and code version was committed and pushed first, and the findings came from exactly that version. This extends today's rule (D-123).
4. The diagnosis program (D-133) keeps a list of development seeds, now including DEV1 and DEV2, and refuses every other dataset, including SEAL1 and SEAL2 (tested).
5. Each sealed dataset is scored once per frozen version. Reports state which version.
6. Ablation runs on the sealed data are listed in the freeze manifest in advance and run in the same single pass.

## 10. Acceptance checks for a generated dataset (before it is used)

| Check | Pass condition |
|---|---|
| Existing data checker | All checks pass (referential integrity, quarantine-free, leakage tests) |
| Counts | 20 laundering and 40 look-alike scenarios for every typology; template counts as in section 3.4 |
| Independence | No link between two scenarios except a deliberately shared hub inside one scenario |
| Fairness rule | Laundering and look-alike customers of one typology come from the same eligible pool in the same number |
| Clues | Payment counts, customer-type mix and start-day spread of scenario customers match ordinary customers within the set margins |
| Ownership | Percentages add to at most 100%; circular groups only where the template says |
| Trade and crypto | Every shipment links to an invoice; every crypto chain is continuous; time order holds |
| Late arrival | The measured posting-delay mixture matches section 7.3 within a margin; a part never rewrites an earlier part |
| Reproducibility | The same seed and recipe give identical files (checked by checksum on a small recipe) |
| Answer key | One row per scenario with typology, template, laundering or not, start and end dates, parts and late flags; kept apart from everything detection reads |

## 11. Dry-run before the real generation

Before any real dataset is generated, a dry-run with a small recipe checks the capacity (customers per scenario, payments per scenario, total payment count against the payment budget), the acceptance checks above and the late-arrival model, and produces a capacity report for your review. Only after that report are the four datasets generated.

Time on this computer (from the existing datasets): about 35 minutes to generate and about 25 to 45 minutes to load Silver and build Gold for one dataset, so about 1 to 1.5 hours each. The longer period proposed (12 months) roughly doubles rows and time. **Not measured yet** for the new recipes.

## 12. Decisions needed from you

1. Approve this specification (counts, templates, protocol).
2. Approve the additive data-model changes of section 7.4 (identifier, alias group and program on list entries; registration identifier on companies; optionally a commodity price history).
3. Period length: 6 months (as now) or 12 months (recommended: baselines and seasonality; about twice the rows).
4. Who writes the held-out templates: the same author (a), or a separate agent from this specification alone (b, recommended).
5. When to generate the sealed datasets: after the freeze (recommended), or earlier and left closed.
6. The proposed seeds and folder names.
7. Whether 20 laundering and 40 look-alike scenarios per typology per dataset is acceptable, or you want fewer (for example 15 and 30) after the dry-run shows the capacity.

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

## Amendment 2 (2026-12-06, Stage 6C-2 step 0B; D-144 to D-147)

The owner approved the Stage 6C-2 design with these decisions. Where this section and the text above differ, this section governs (Amendment 1 still applies where Amendment 2 is silent).

| No. | Change |
|---|---|
| 1 | **Withdrawn drafts.** The development author's one-line drafts of templates 5 and 6 and look-alike families 6 and 7 (sections 4.3 and 5) are withdrawn. They are not held-out templates, are never generated and are never given to the independent writer. They are replaced by independently authored templates. The original text stays as history. |
| 2 | **Writer and reviewer.** A separate writer agent writes templates 5 and 6 and families 6 and 7 as declarative data files; a second, separate reviewer agent session judges overlap with the development templates. Neither sees the detection rules, thresholds, answer keys, development results or sealed seeds. The separation is procedural, not technical isolation (PHASE6C_ACCESS_CONTROL.md). The scenario signature and template metadata live only in the evaluation and answer-key tables and never enter production detection inputs or Gold features. |
| 3 | **Independence rule (section 3.3 and the check in section 10).** Two scenarios are independent unless they are linked by an intentional cross-typology link. No more than 10% of the 720 scenarios of a dataset (72) may take part in such links; a scenario on either side of a link counts as taking part. Links are recorded only in the answer-key table `scenario_link`, every referenced entity is validated, and the report lists the affected scenarios, shared entities, entity types and connected typologies. A customer still takes part in at most one scenario. |
| 4 | **Names.** DEV1 is 6C-A (folder `c6_a`, seed 61000001), DEV2 is 6C-B (folder `c6_b`, seed 62000001), SEAL1 is 6C-C and SEAL2 is 6C-D (sealed; random seeds in the vault; the seeds 71000001 and 72000001 of section 3.2 are not used). Generator version `0.2.0`, data model `DM2`, profile `c6`; the original generator `0.1.0` with `DM1` is preserved and tagged (GENERATOR_VERSIONS.md). |
| 5 | **Evaluation checks** are fixed before the dry-run (D-146): payments per customer compared between ordinary and scenario customers (mean within 10%, median within 10%, p90 within 15%, p99 within 25%, with 95% bootstrap ranges); delay mixture within 3 points; zero tolerance for scenario ids, template codes, labels and version strings found in any production table; a grouped-split AUC test on genuinely non-behavioural clues (customer type, customer and account id format, row order) with a fixed 0.60 limit. Payment count, start day and posting delay are tested separately as realism checks, not as metadata. |

## Amendment 3 (2026-12-07, stage 6C-2 step 6; D-152)

| # | Change |
|---|---|
| 1 | **Late arrival and releases (section 7.3).** A part is a group of customers over the whole period, so "appears in a later release" is implemented as a **cut-off release**, chosen by the owner: ordinary late payments carry a later recorded date; payments not recorded by the period's last day, with the records that point at them and a late-connected feed's 60-day catch-up, are released after the parts. |
| 2 | Time of day and week (first row of 7.3) and the start-day items of 7.2 are not built and belong to no step yet. |

## Amendment 4 (2026-12-07, stage 6C-2 step 7; D-153)

| # | Change |
|---|---|
| 1 | **Time of day and week (first row of 7.3)** is built for `c6`: salaries from day 24 of the month, regular bills on days 1 to 10, payroll near the month's end, fewer payments on weekends and holidays by payment type, cash in business hours, part of personal online and card payments in the evening. |
| 2 | **Start days (third row of 7.2).** About 10% of stories are still running when the data ends. The owner chose not to add early starts: the 180 days of history before the first story already give a baseline. |
| 3 | **Commodity price history** is filled: one range per commodity and month, made up and labelled synthetic, with a drift and one or two sudden moves; trade invoices are priced from their own day's range. |
| 4 | The row of 7.2 that asks scenario customers' payment counts to match everyone else's within the D-146 margins **fails** and is reported as failed (owner's decision); no limit and no ordinary activity was changed. |
