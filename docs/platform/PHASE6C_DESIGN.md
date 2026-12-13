# Stage 6C technical design (enhanced, version 2)

Date: 2026-12-06. Status: **a design only. Nothing in it is built. No dataset has been generated.** It waits for your approval. It replaces the first draft of this file (commit `0d0bc49`, never pushed); section 13 lists what changed and what was corrected.

Companion documents: [dataset-generation specification](PHASE6C_DATASET_SPEC.md), [Gold data dictionary](PHASE6C_GOLD_DATA_DICTIONARY.md), [implementation roadmap](PHASE6C_ROADMAP.md).

How this was prepared: the analysis uses only the development datasets A and B, label-free counts, the structure of the code, and public sources (section 2). Sealed and closed datasets C, D, E and F were not opened; their recorded results (D-134, D-138) were not edited. All data is made up and written by the same author as the rules, so nothing here says how a real bank would do. Where a number was not measured it says **Not measured yet**, and this document promises no precision or recall.

---

## 0. The short version

**The problem.** The rules judge one customer at a time, from a monthly snapshot, by adding up points for a few facts. So an ordinary shop, home buyer or company can look like a launderer; laundering that runs through several accounts or across two months is missed; and many findings do not say which payments, accounts or relationships are behind them.

**The design, in ten moves** (the first eight are your additional requirements):
1. A **temporal relationship graph**: who pays whom, who owns whom, which devices and addresses are shared, which wallets pass coins on, each link with the dates it was true.
2. **Cross-customer detection**: look at groups of customers that behave alike or are tied together (rings of mule accounts, funnel networks, groups of shell companies).
3. **Multi-account sequence analysis**: follow money through a chain of accounts, in time order, with amounts and delays.
4. **Historical baselines**: compare each customer with their own past (and with similar customers), using only data recorded before.
5. **De-duplication and case aggregation**: one underlying story becomes one case candidate, not twenty alerts; a person is never asked to read the same payment ten times.
6. **Evidence-completeness and data-quality scores**: for every finding, how much of the proof is present and how trustworthy the input data was.
7. **Incremental daily processing with state**: process each day's new data instead of rebuilding everything, with a record of how far we have got.
8. **Late-arriving data and historical backfills**: a payment that arrives days late is handled correctly, and a past period can be rebuilt without overwriting anything.
9. **Three separate numbers** (detection confidence, customer risk, investigation priority), typology-specific evidence rules, no double counting of correlated signals.
10. **A stronger test**: four new made-up datasets (two for development, two sealed), more varied laundering and innocent look-alikes, some laundering templates hidden from development, every typology reported separately with uncertainty ranges.

Every finding will name its customers, accounts, transactions, relationships, timestamps and the reasons it was raised (section 5).

**What it will not do:** raise limits or hide alerts to look better. Where recall falls, it will say so.

**One correction you should know about now.** The current fast path (D-136) blocks a payment when a customer's own name is a "confirmed" match to the list. Under your new rule, a fuzzy name match must never authorise blocking. In the design a name match can lead to a hold for review at most, and blocking needs an authoritative identifier match or a recorded reviewer decision (section 7.4). The existing behaviour is frozen history and nothing is deployed; the change would be made as a new version, with your approval.

---

## 1. Your requirements, and where each is answered

| # | Requirement | Where |
|---|---|---|
| 1.1 | Temporal relationship graph intelligence | 4.3; dictionary D |
| 1.2 | Cross-customer behavioural detection | 4.4; dictionary A, D |
| 1.3 | Multi-account transaction sequence analysis | 4.5; dictionary C |
| 1.4 | Historical customer behavioural baselines | 4.6; dictionary B |
| 1.5 | Alert de-duplication and case aggregation | 4.8; dictionary J |
| 1.6 | Evidence completeness and data-quality scoring | 4.9; dictionary J, K |
| 1.7 | Incremental daily processing with state management | 4.10; dictionary K |
| 1.8 | Late-arriving transactions and historical backfills | 4.11; dataset spec 7.3; dictionary K |
| 1.9 | Every finding names customers, accounts, transactions, relationships, timestamps, reasons | 5; dictionary J |
| 2 | Four datasets (2 development, 2 sealed, 6,000 customers each), different seeds, varied scenarios, realistic look-alikes, hidden templates, adequate independent counts, no sealed labels until frozen | Dataset spec 3 to 5, 9 |
| 3 | A more realistic generator (mules, funnels, layering, crypto, ownership, trade, sanctions, look-alikes) with integrity, reproducibility, timelines | Dataset spec 4 to 7 |
| 4 | Additive Gold: temporal, rolling windows, novelty, pass-through, graph, invoice-shipment-payment reconciliation, historical deviation; migration, rollback, reconciliation, performance tests | Dictionary 1, 4, 6 |
| 5 | Income bands as context; PEP supports due diligence but never triggers; no raw date of birth; age bands only if justified; document use, explainability, fairness | 7.5; dictionary H, 8 |
| 6 | Equal weights 1.0; three separate numbers; no double counting; typology-specific evidence; sanctions escalation policy; fuzzy names never block | 7 |
| 7 | All 12 typologies separately: precision, recall, false-positive rate, false negatives, precision-recall curves, confidence intervals, evidence completeness, ablation, processing performance; no promised targets | 8 |
| 8 | production-hardening only; no `main`; no Databricks; no deploy; no change to frozen evaluation records; version control; no 6D without approval | 11 |

---

## 2. Research notes (what was read and what it changed)

| Source | What it says (as found) | What it changed here |
|---|---|---|
| [Altman et al., "Realistic Synthetic Financial Transactions for AML Models" (IBM AMLworld), arXiv 2306.16424](https://arxiv.org/pdf/2306.16424) | An agent-based generator with exact ground truth; eight laundering shapes: fan-out, fan-in, gather-scatter, scatter-gather, simple cycle, random, bipartite, stack. Gradient-boosted trees need hand-made graph features; graph networks do well without them | The template library (dataset spec 4) and the motif types (dictionary D) use these shapes; features are hand-made and explainable rather than learned graphs |
| [OFAC FAQs 398 to 402 (50 Percent Rule)](https://ofac.treasury.gov/faqs/topic/1521) | Ownership, not control, makes an entity blocked; stakes of several blocked persons add up (also across programs); indirect ownership through entities that are themselves 50% owned counts | `ownership_effective_daily` counts chains and adds owners; the sanctions logic keeps ownership and control as different relationships |
| [FinCEN customer due diligence rule and FAQs](https://www.fincen.gov/resources/statutes-and-regulations/cdd-rule-faqs) | A beneficial owner is anyone holding 25% or more (ownership prong) or controlling the company (control prong); a bank may use a lower threshold | The 25% level is the "visible owner" threshold; effective percentages are stored so any level can be applied |
| Sanctions-screening commentary (a Federal Reserve working paper and vendor material; secondary) | Fuzzy matching trades more false alarms for fewer misses; thresholds should follow the institution's risk and be explainable; human oversight stays | Name closeness is a scored signal and a review route only; entity resolution adds rare-word weighting and attributes; no blocking on a fuzzy match |
| [FFIEC BSA/AML manual on PEPs](https://bsaaml.ffiec.gov/manual/RisksAssociatedWithMoneyLaunderingAndTerroristFinancing/20) and the [2020 interagency PEP statement](https://www.fincen.gov/sites/default/files/shared/PEP%20Interagency%20Statement_FINAL%20508.pdf) | PEP status is a factor to weigh, not inherently high risk; PEP accounts get the same suspicious-activity monitoring; the customer profile sets the expected-activity baseline | PEP supports customer risk and due diligence notes only, never a finding; expected activity from the profile feeds the baseline context |
| [Confluent's documentation on event time, watermarks and late data](https://docs.confluent.io/cloud/current/flink/how-to-guides/handle-late-arriving-data.html) and [Databricks on late-arriving data](https://developers.databricks.com/perspectives/what-is-the-best-way-to-handle-late-arriving-data-in-a-streaming-lakehouse) | Separate event time from processing time; a watermark says how far data is complete; late data is either kept, diverted for reprocessing or dropped; a too-tight watermark silently loses valid data; idempotent merges correct late records | Two time axes, a lateness horizon, a late-arrival log, versioned findings, an idempotent re-evaluation (4.11) |
| [Oracle's network-based surveillance white paper](https://oracle.com/a/ocom/docs/industries/financial-services/fs-network-based-surveillance-wp-5043830.pdf), [IBM Safer Payments case aggregation notes](https://www.ibm.com/support/pages/node/7184859) and consultancy articles | Events are ingested, enriched, consolidated, then scored; duplicate events should not be reprocessed; the aggregation key and conditions decide how well consolidation works; a new event on an entity with an open case can attach to that case; severity and case priority are kept separate | Finding fingerprints, case candidates keyed by shared subjects, separate confidence and priority (4.8, 7) |
| Papers on confidence intervals for classification metrics (for example [arXiv 2309.14621 on the F1 score](https://arxiv.org/pdf/2309.14621)) | Wilson intervals suit small samples and extreme proportions; when observations are nested in a unit, a cluster bootstrap is needed; no source compared the two directly under severe imbalance | Wilson intervals for simple proportions; a bootstrap that resamples whole scenarios; both reported (8.3) |

Points not settled by the sources and so left to your decision or measurement: the best matching rule for pass-through attribution, the right cluster size cap, and any numeric limit. These are marked "proposed" and are measured on development data before they are frozen.

---

## 3. Where we are, and why (root causes in short)

Sources: the recorded results D-134 and D-138, development datasets A and B, label-free counts. Detail of the first analysis is kept in section 3 of the first draft in git history.

| Typology | Why ordinary customers are flagged | Why planted cases are missed | Evidence gap |
|---|---|---|---|
| Structuring | Look-alikes make the same number of near-limit deposits in 90 days; one rule judges only one account | The "several people" fact is mostly empty; 90 days hides bursts; frozen rules do not use the 7 and 30-day counts | Deposits cited |
| Layering | Salary and supplier chains look the same | One account at a time: chains over several customers are never followed; no circle was ever seen on a planted case | Quick payments cited, not the chain |
| Money mule | Families and students receive from a few people and pay one | Unstable (3 of 3 stories on E, 1 of 3 on F); a mule paying 3 or more payees is missed; no use of shared destination or cohort | Payments cited |
| Funnel | Spenders collecting cash in several regions | Collect-then-send over two month ends is never seen whole | Cash cited |
| Shell company | Start-ups and holding companies share the signs | No ownership analysis; old shells do not look young | Quick payments only |
| Trade-based | Real price swings and part shipments | Overpaid and priced-below counts are 0 for all customers in A (to be checked: defect or absent data) | **None** |
| Cash-intensive | Seasonal peaks and growth against a declared figure | Planted cases sit at the limit; no own-history baseline | Cash cited |
| Crypto | Frequent traders' totals look the same | Chains through several wallets are never followed | **None** |
| Real estate | Ordinary buyers also pay large sums | The signs that mark planted buyers (several sources just before) are common among ordinary buyers | One payment |
| Luxury | Wealthy buyers | Same | One payment |
| Hawala | Ordinary remittance users | Few planted cases; no settlement partner view | Payments cited |
| Sanctions | Common words make ordinary company names "close" | Planted cases are listed owners and listed outside companies, not the customer's own name | List entries cited, but payments cited are not the payments to the listed party |

Common causes across typologies:
1. One customer at a time, so every pattern that spans accounts or customers is invisible.
2. Month-end snapshots, so patterns that span two months are invisible; the existing window tables are daily, and the nine newer rules read the monthly table.
3. Facts that are present but unused (counterparty fan-in, daily edges, business ownership fields, 7 and 30-day counts).
4. Conditions that add points for the same thing seen twice (for example "share passed on" and "rapid-out share").
5. A single score answering three questions (how sure, how risky, what first).
6. The data: 3 laundering stories per typology; fixed late posting of 0 to 6 hours (so no late data to test); known clues (planted customers have more payments).
7. In D-137 the refinement looked at all laundering stories of A and B, including the half marked "held back"; A and B can no longer give a clean held-back test. In 6C the held-out templates exist only in sealed data.

---

## 4. The architecture

### 4.1 Overview

```
Silver tables (payments, accounts, owners, devices, invoices, shipments, wallets, list ...)
   │
   ▼  Gold, additive (dictionary): daily signals, baselines, graph, flows, ownership,
   │  invoice and crypto reconciliation, context bands, data-quality
   ▼
SIGNALS (named behaviours, strength 0-1, family, bundle, the records behind each)
   ▼
BUNDLES (signals that measure the same thing count once)  ──►  FAMILIES (kinds of evidence)
   ▼
TYPOLOGY RULES (each typology has its own evidence requirements, section 6)
   ▼
FINDINGS (who, what, when, why: section 5)  ──►  de-duplication and CASE CANDIDATES (4.8)
   ▼
THREE NUMBERS: detection confidence | customer risk | investigation priority (section 7)
   ▼
QUALITY SCORES: evidence completeness | data quality (4.9)
```

Everything runs on the slow path (batch, on this computer first). The fast path keeps deciding each payment from facts in memory. Hand-over between them stays as in D-124 and D-136, except for the sanctions change in 7.4.

### 4.2 What each layer is for (plain words)

| Layer | In plain words |
|---|---|
| Gold features | Calculated facts, worked out once with rules that never look into the future |
| Signals | "This account forwarded 85% of what came in within 24 hours": one measured behaviour with its proof |
| Bundles | Two signals that are really the same fact are glued together so they cannot add up twice |
| Families | Kinds of evidence: money flow, shape of payers and payees, newness, links, cash, geography, profile |
| Typology rules | Each pattern states which kinds of evidence it needs |
| Findings | One raised pattern, with all its people, accounts, payments, relationships, times and reasons |
| Case candidates | Findings about the same story grouped together |

### 4.3 Temporal relationship graph intelligence

**In plain words.** Draw a dot for every customer, account, outside party, company, device, address and wallet, and a line for every payment, ownership, device use and wallet transfer. Keep, for each line, when it started and when it stopped being true. Then ask questions as of any day: "who was paying whom in the last 14 days?", "who owned this company on that date?".

**Why temporal.** A line is true only for a time. A payment path must go forward in time (a payment cannot be forwarded before it arrives); ownership changes; a device is shared only while both customers use it. Asking the question "as of day D, using only what was recorded by D" is what keeps the detection free of hindsight (D-106).

**What is built** (tables in dictionary D and E):
1. `graph_edge_temporal`: every line with validity dates, so history is never lost.
2. `graph_node_daily`: for each dot, how many it deals with, how much, how new, whether it is a "hub" (payroll, utility, government, exchange, or a very high count).
3. `graph_cluster_daily` and `graph_cluster_member`: groups of customers joined by a shared device, address, destination, owner, cash-handing person or wallet, formed only from lines that overlap in time and never through hubs.
4. `motif_instance` (with members and transactions): recognised shapes inside a time window: fan-in, fan-out, scatter-gather, gather-scatter, cycle, stack, bipartite.
5. `ownership_effective_daily` and `business_group_daily`: who ultimately owns what, counting chains.

**Search limits.** Paths and motifs are searched up to 4 hops, within 7 or 14 days, with a cap on neighbours, skipping hubs. When a cap cuts a search short, the result is marked `truncated`; a truncated search is never read as "nothing found" (D-006).

**Explainability.** Every graph signal cites the lines (relationships) and the payments behind it (section 5).

**Not used:** neural networks over the graph. They need many labelled cases, we have few, and their reasons are hard to give.

### 4.4 Cross-customer behavioural detection

**In plain words.** Some laundering shows only when several customers are looked at together: ten accounts opened in the same fortnight, using one device, all paying one destination.

**How.** From the clusters of 4.3 the detection computes group features: size, how many members are new, how much money moves between members, how concentrated the destinations are, how alike the members' timing is. A group signal raises confidence for each member and **cites the other members** as relationships.

Cross-customer signals: shared destination, shared device and destination together, shared cash-handing person, groups opened within 30 days, groups whose money leaves to one place, sets of companies with the same owner or address and quick movement.

**Safeguards.** Hubs are excluded so everyone is not joined to the payroll provider. A group over 200 members is split and flagged. Families sharing a device are the main innocent look-alike, which is why a shared device alone never creates a finding (it is one family, `LINK`).

### 4.5 Multi-account transaction sequence analysis

**In plain words.** Follow the money: a payment arrives, a payment of about the same size leaves soon after, to another account, which does the same. Record each step with its amount and its delay.

**How.** `flow_link` ties each outflow to the earlier inflows it most plausibly came from (first in, first out within 168 hours, each dollar matched once). `flow_path` and `flow_path_hop` join links across accounts into time-respecting paths of 2 to 4 steps and label their type (chain, split, merge, cycle). Path features: number of steps, total hours, share left behind on the way, whether it crosses a border, how many different customers it crosses.

**What this changes.** Pass-through is measured on matched money, not on "any outflow within 48 hours of the latest inflow". An outflow larger than what came in (spending from savings) is no longer counted as passed-on money.

**Also covered** (sequences inside one customer): an account that opens, bursts and goes quiet; a customer who opens several accounts close together; money that moves between the customer's own accounts and then leaves.

### 4.6 Historical customer behavioural baselines

**In plain words.** "Large" means nothing without "large for whom". A baseline is what is normal for that customer, worked out only from earlier data.

**How.** For six measures (money in, money out, payment count, cash, new parties, near-limit cash) the 30-day value is compared with the same measure in 30-day windows from days 31 to 180 before. The comparison uses the median and the median absolute deviation, so one huge month does not spoil it. Each baseline records how much history there was (`history_days`) and a maturity label (`MATURE`, `YOUNG`, `NONE`). A young or missing baseline is shown as such and the signal is weakened, never silently trusted. A second comparison is with a peer group (same type, industry or tenure band, income band if approved) of at least 20 members. (Updated 2026-12-12, D-167: at least 20 **other** customers, the customer left out of their own comparison; the income band is deferred to group 4c.)

**Cold start.** Customers with under 30 days of history have no baseline; their signals use absolute limits only and the finding says so.

**Leakage guard.** A test rebuilds a baseline with all later data deleted and requires the same numbers.

**Not available:** seasonality over a year (the development data covers 6 months today; a 12-month period is proposed in the dataset specification).

### 4.7 Signals, bundles, families

Every condition becomes a **signal** with: a code, a family, a bundle, the Gold columns it reads (its base facts), a strength between 0 and 1 (a straight line between a weak limit and a strong limit written in the design), and the records it cites. Two signals in one **bundle** (for example "forwarded within 24 hours" and "rapid-out share") count once, the stronger. Points in one **family** are capped. The typology rule says which families it needs (section 6). Details of the arithmetic are in 7.2.

### 4.8 De-duplication and case aggregation

**In plain words.** One story should be one case to open, not many alerts.

**Boundary with Phase 7.** Phase 7 owns alerts, work queues, assignment and outcomes. Stage 6C produces **case candidates**: groups of findings and their ranking, with no owner, status workflow or assignment. If you want case aggregation to wait for Phase 7, say so (decision 5 in section 12).

**Step 1: a finding fingerprint.** A hash of the typology, the main subjects (sorted), the anchor (cluster or motif) and the window start rounded to the same 14-day bucket. Two rules that find the same thing (for example the account and customer versions of structuring) get the same fingerprint and become one finding with two detectors listed among the reasons.

**Step 2: life of a finding.** `NEW`, then `UPDATED` when its window extends or evidence is added, `SUPERSEDED` when a re-evaluation after late data replaces it (the old version stays, linked), `RETIRED` when no longer supported. To prevent flapping, a finding is retired only after 14 days without support.

**Step 3: case candidates.** Findings of one typology or several are grouped when they share a customer, account, outside party, device, owner, cluster or motif and overlap in time (gap of at most 14 days). Within a group each transaction is counted once, so exposure is not inflated. A group over 100 findings is split by typology and cluster and flagged.

**Step 4: new evidence for an existing story** attaches to the existing group instead of creating a new one (as the Oracle paper suggests for events on an entity with an open case).

**Measured, not assumed:** how many findings become how many candidates, and the share of candidates that are merged wrongly (two unrelated stories joined) or split wrongly (one story in two); both are reported against the answer key at evaluation (8).

### 4.9 Evidence completeness and data-quality scoring

Two scores, kept apart from detection confidence.

**Evidence completeness (0 to 1): "is the proof present?"** Each typology lists the evidence slots a complete finding has, for example for a money mule: money in, money out matched, the destination, the account's age, the shared device or destination (optional). Completeness is the weighted share of required slots with at least one cited record (required slot weight 1, optional 0.5). A record counts only if it was recorded by the detection day, is not rejected, and was not reversed by then. Missing slots are listed by name.

**Data quality (0 to 1): "can we trust the inputs?"** The average of six parts, each 0 to 1: window coverage (the existing `complete_30d` and `complete_90d`); record lag (share of payments recorded more than a day late); identifier coverage (share of payments with the party known); quarantine impact (share of the subject's rows that were quarantined); baseline maturity; screening freshness (days since the list and names were last screened). The label is `GOOD` (at least 0.9), `PARTIAL` (0.7 to 0.9) or `POOR` (below 0.7); the limits are proposed and fixed before the freeze.

**How they are used.** They are shown with every finding and used to route it. They never raise confidence. A `POOR` quality or incomplete evidence sets `inputs_complete` to false and the finding is shown as incomplete, never as clear (D-006). Both are reported at evaluation (8.4).

### 4.10 Incremental daily processing with state management

**In plain words.** Each day, process only what is new, remember how far we have got, and make sure the result is exactly what a full rebuild would give.

**Modes of one job:**

| Mode | What it processes |
|---|---|
| DAILY | Everything recorded since the last watermark |
| LATE | Late-arriving rows (event date earlier than the watermark) and everything they touch (4.11) |
| BACKFILL | A named date range, in a new build (4.11) |
| FULL | Everything, for checking and for version changes |

**One daily run:**
1. Read the state: watermark (the last recorded day fully processed), code and feature versions.
2. Find the new or changed rows (new payments, reversals, ownership changes, session rows, list changes).
3. Work out the **affected subjects**: every account, customer, outside party, company and wallet touched, plus the neighbours whose graph features change (within the search limits).
4. Rebuild the features of the affected subjects only, over the longest look-back needed (90 days for windows, 180 days for baselines), as of each recorded day since the watermark.
5. Re-judge the affected subjects and clusters.
6. Update the finding ledger and the case candidates (4.8): new, updated, superseded, retired.
7. Write the processing record and move the watermark. If any step fails nothing moves (a failed run is marked `FAILED`; the next run repeats it).

**State that must be stored** (small): `processing_state` (watermark and versions), the finding ledger (`typology_result` with its status) and the case-candidate registry. **State that is derived and can always be rebuilt:** features, baselines, edges, clusters, motifs. The in-memory state of the fast path is rebuilt from the same rows (it is how the existing replay test works).

**Guarantees:** the same input gives the same output (idempotent); a daily run repeated gives no new rows; a version change (code or features) triggers a FULL rebuild into a new numbered build, never an overwrite (D-107); after N days of daily runs the result equals one full build (a test, section 9).

### 4.11 Late-arriving transactions and historical backfills

**Two clocks.** `event_date` is when it happened; `recorded_date` is when the bank knew. Gold already works on the recorded day (a fact for day D uses only what was recorded by D), which is the right view for "what could we have known". A late payment simply appears from its recorded day onwards in that view.

**Why late data still needs work:**
- Findings that the late payment would have changed need re-evaluating, in an "as it really happened" view, so the case is complete for the investigator.
- Detection delay must be measured: how long after the event could we have raised it?

**Policy:**
1. **Lateness horizon** (proposed 30 days; set by measurement): late data inside the horizon is processed in LATE mode; older data is a backfill and is flagged.
2. **Late-arrival log:** every late payment is logged with its lag, source feed and the findings affected.
3. **Re-evaluation:** affected subjects are re-judged for the event window; affected findings get a new version and the old one is marked superseded (linked, not deleted). The finding says "re-evaluated because late data arrived on date X".
4. **No silent loss:** a payment older than the horizon is never dropped; it goes to a backfill queue.
5. **Backfill:** a range is rebuilt, in recorded order, into a **new build**; it is compared with the build it replaces (rows same, changed, new); only when reconciliation passes is the new build promoted (the "latest good build" pointer moves); rollback is moving the pointer back. Nothing is overwritten.
6. **Testing:** the dataset specification adds late posting (mostly same day, some 1 to 3 days, a few up to 15, two outside feeds always 2 to 5 days late) and a backfill release.

---

## 5. The finding contract

Every finding, whatever its typology, carries (tables in dictionary J):

| Must identify | Where it is held |
|---|---|
| The **customers** and **accounts** involved, each with a role (primary, hub, member, source, destination, owner, counterparty, pass-through) | `finding_subject` |
| The **transactions** behind it (and invoices, shipments, crypto events, sessions, list entries) | `typology_evidence` (existing, with its designed types now used) |
| The **relationships**: the graph lines that matter, with their dates | `finding_relationship` |
| The **timestamps**: first and last event, first recorded, detection day, window start and end, version, supersedes | extra columns on `typology_result` |
| The **detection reasons**: every signal, its family and bundle, strength, points counted and not counted, the Gold columns read and the values | `finding_reason` |
| Its **scores**: detection confidence and the separate quality scores | `finding_score`, `finding_quality` |
| Its **case candidate** | `finding_group_member` |

**Rule enforced by test:** a finding with an empty subject list, no evidence record, no reason or no timestamp is refused; so is a cited record that was not recorded by the detection day.

---

## 6. Detection logic by typology, and the evidence each needs

A finding exists only when the typology's **evidence requirement** is met. "Families" are the kinds of evidence of 4.7. HIGH needs the stated number of independent families. Signals are named in plain words; each cites the records shown.

| Typology | Main signals (family) | Evidence requirement to exist | HIGH needs | Records cited |
|---|---|---|---|---|
| **Money mule** ★ | Several payers (shape); matched forwarding within 24 hours and 7 days (flow); one dominant destination (shape); account new or woke up (newness); shared device or address (link); **same destination as other accounts in a group, opened close together (link, cross-customer)** | Flow plus at least one of shape, newness, link | Three families, or a group of at least 3 members | Payments in and forwarded; the shared sessions; the group's links |
| **Sanctions** ★ | Entity-resolution class (see 7.4); relationship to the customer: self, owner, controller, outside company paid; ownership percentage counting chains; dollars exchanged with the listed party; country; new account | Authoritative confirmation (own policy) **or** a strong match plus at least one independent signal (ownership, money to the listed party, high-risk country) | Authoritative confirmation, or three families | List entry; the ownership lines; the payments to the listed party |
| **Shell company** ★ | Company age against money moved (newness); few staff (shape); shared address, shared director, shared owner with other companies (link, cross-customer); nested or circular ownership (link); owner in a high-risk country (geography); money passes through (flow); no payroll-like regular payments (shape) | Profile (company) plus at least two of link, flow, shape, geography | Link plus flow plus a third family | Ownership lines; the group's lines; the quick payments |
| **Funnel** ★ | Many sources over several regions in a rolling 14 days (shape, geography); matched transfer out in the next 14 days to few destinations (flow); people who handed in cash across all accounts (link); destination shared with other funnels (link, cross-customer) | Shape plus flow plus a destination concentration | Three families | Deposits; the matched transfer; the shared destination's lines |
| **Crypto** ★ | Coins bought and sent on within hours (flow); hops and pass-through wallets (link); wallet kinds along the chain (link); a mixer at the end (link); swaps (shape); cash-out across a border (geography) | Flow plus a chain of at least 2 hops | Mixer, or three families | The crypto events along the chain; the linked fiat payment |
| **Trade-based** ★ | Price against the commodity band per invoice (flow); payment above invoice or from a third party (flow); shipped quantity against invoiced (shape); trading with related companies (link); repeated round amounts (shape); duplicate invoices (shape) | At least one invoice anomaly, with the invoice and its shipment and payments present | Two anomaly types, or one plus a related-party link | Invoices, shipments, matched payments |
| **Structuring** ★ | Near-limit counts over 3, 7, 14, 30 and 90 days (cash); the largest burst in any 7 days (cash); several places and people (link); the same person handing cash into several customers (link, cross-customer); regularity (shape); money moved on (flow) | Cash plus at least one of link, flow, shape | Three families (cash alone stays below HIGH) | The deposits |
| **Layering** | A matched path of 2 or more steps across accounts (flow, link); delay per step; share left behind; cycle or stack motif; cross-border step (geography) | A path of at least 2 steps across at least 2 customers, or a cycle | Cycle, or three families | Each hop's payment and the path's lines |
| **Cash-intensive** | Cash against own history (baseline) and against the declared figure and peers (profile); cash then leaving (flow); several places or regions (geography); near-limit bursts (cash) | A baseline or declared-figure deviation plus one of flow, geography, link | Three families | Cash deposits; the payments out |
| **Real estate** | Large asset payment (flow); several new sources just before (shape); money in matching money out (flow); cash or crypto funding (cash, link); high-risk country (geography); activity above the income band (profile, context, capped, never alone) | Flow plus a source-of-funds pattern (shape) or a funding link | Three families | The payment to the seller; the source payments |
| **Luxury** | As real estate with luxury sellers and the customer's own history of luxury spending (baseline) | As real estate | Three families | The payments to sellers |
| **Hawala** | Money-service payments (flow); many payers and payees (shape); cash (cash); sent abroad (geography); money stays briefly (flow); settlement partner and two-way balancing (link) | Flow plus shape plus one of cash, geography, link | Three families | Payments to and from money services and across borders |

★ = priority typologies named by you.

**Look-alike defences built into the rules** (examples): families sharing a device (mule) need a destination or a pass-through as well; start-ups (shell) need ownership or address links, not age alone; wealthy buyers (luxury) need cash, crypto or third-party funding, not size alone; remittance users (hawala) need several payers plus another sign.

---

## 7. Risk scoring

### 7.1 Three numbers, kept apart

| Number | Question | Built from | Used for |
|---|---|---|---|
| **Detection confidence** (per finding, 0 to 100) | How sure are we that this pattern really happened? | Independent evidence families, caps, the typology's requirement | Whether and how strongly to raise it |
| **Customer risk** (per customer, 0 to 100) | How risky is this customer regardless of any one pattern? | Customer type, tenure, geography, ownership complexity, KYC rating, income-band context, PEP flag, past alerts and case outcomes | Context; enhanced due diligence; priority. **Cannot create a finding** |
| **Investigation priority** (per case candidate, a rank) | What should a person open first? | Confidence, customer risk, money involved, how recent, typology weight 1.0 | Ordering |

Data quality and evidence completeness are shown next to the numbers and do not change them.

### 7.2 Detection confidence without double counting

1. Every signal declares its base facts (the Gold columns it reads), its family and its bundle.
2. A **bundle** counts once (its strongest signal). Signals that share a base fact are always one bundle.
3. Inside a **family**, the strongest bundle counts in full, the second at half, the rest not at all, up to the family's cap (proposed 40 points).
4. The typology's **evidence requirement** (section 6) must be met first. If it is not, there is no finding.
5. Confidence is the sum of the families' points, at most 100. HIGH (70 and over) also needs the typology's stated number of families.
6. Every counted and every uncounted point is listed in `finding_reason` (`counted`, `points_before_cap`), so an investigator sees what was not double counted.
7. **Combining typologies in one customer:** a further typology adds points only for evidence families that the first did not already use; findings that rest on the same base facts add nothing; mirror findings are one.
8. **Calibration** (later, development data only): the score is mapped to the share of past findings in that range that were right, in bins, with a range of uncertainty. Not measured yet. It is reported, not used to tune on sealed data.

All limits, caps and strengths are written down and fixed before the freeze. Typology weights start equal at 1.0 (your instruction) and are reported with every priority.

### 7.3 Customer risk and priority

- **Customer risk** adds documented points for factors such as company type, tenure under 90 days, high-risk residence or owner country, ownership depth of 3 or more or a circular group, a high KYC rating, activity above the income band, a PEP marker, and past alerts or false-positive cases (a past case counts only from the day it closed, as in D-121). The sum is capped at 100. The point values are proposed and fixed before the freeze.
- **Priority** is confidence, scaled up by customer risk, by the money involved (on a log scale, capped) and by recency (newest first, falling to half at 60 days), times the typology weight (1.0). The formula and its parts are stored with every ranking so it can be explained. It is a ranking, **not an alert queue** (Phase 7).

### 7.4 Sanctions: matching classes, escalation, blocking

**Entity resolution** (replaces closeness alone):
1. Clean the names (case, accents, endings, punctuation).
2. **Block:** compare only names that share a rare word, to stay fast.
3. **Score** with rare-word weighting (a rare surname counts more than "John" or "Trading"), word order and aliases.
4. **Attributes:** country and registration agree, disagree or are unknown; a disagreement lowers the class, an agreement raises it; identifier equality is separate (below).
5. **Class:** `EXACT`, `STRONG`, `POSSIBLE`, `WEAK`.
6. **Relationship and money:** is the match the customer, an owner (with the share counting chains: 25% as the visible-owner level, aggregated 50% as the ownership-blocking test), a controller, or an outside company; and how many dollars moved to or from the listed party.

**Escalation policy (separate from the behavioural rules):**

| Situation | Treatment |
|---|---|
| **Authoritative confirmed match**: an authoritative identifier on the list entry equals the subject's identifier, or a reviewer decision confirms the match | A sanctions finding exists **without** needing two behavioural signals; it escalates immediately to a sanctions reviewer; confidence for this path is stated as "authoritative" and not computed from behaviour |
| `STRONG` fuzzy match | A finding only with at least one independent signal (ownership link, money to the party, high-risk country); action at most **hold for review** |
| `POSSIBLE` | Review list only, no finding, no action |
| `WEAK` | Not recorded as a finding |

**Blocking:** the machine blocks a payment **only** when the match is authoritative (an identifier equals, or a reviewer confirmed) and the entry is in force. **A fuzzy name match, however close, never authorises a block.** Because the data holds no identifiers yet, the dataset specification adds list identifiers (dataset spec 7.4) so the policy can be tested; reviewer decisions come from Phase 7. Until then no machine block can occur from names, which is intended.

### 7.5 Restricted information (synthetic data only)

| Item | Decision recorded | Explainability and fairness |
|---|---|---|
| **Income bands** | Allowed as context: customer risk context and a capped supporting signal for real estate, luxury and cash "beyond means"; never a finding alone; exact income is never read by detection | Reason text says "money in is above the declared income band". Income can correlate with protected groups, so the band is used only against the customer's own declaration, never to rank people by wealth, and alert rates by band are monitored |
| **PEP status** | Supports customer risk and an enhanced due diligence note; **cannot create a finding and is not part of detection confidence** (test: a customer whose only signal is PEP gets no finding) | Following the FFIEC manual and the 2020 interagency statement: PEP status is not itself suspicious |
| **Date of birth** | Never read by detection | Age is a protected characteristic in many places |
| **Age band** | Not used in the first version (the column is reserved and empty). A band could be added only if a development analysis shows it is needed for a named typology (for example student mules) and a fairness review passes | Default: off. If it is ever used it would be a context signal in one family, capped, with alert-rate monitoring by band |

**Fairness checks proposed** (on made-up data, for method only): alert rate and false-positive rate by customer type, residence country group, income band and (if ever used) age band; the ratio of the highest to the lowest group's rate is reported with its uncertainty and any ratio over 1.25 is explained or fixed. Name-based closeness is checked for unequal false-alarm rates by name origin where the data allows. These checks describe the made-up data and do not prove fairness in a bank. The feature-use register is in dictionary section 8.

---

## 8. Evaluation methodology

### 8.1 Data roles
Closed benchmarks C, D, E, F (never used for tuning again; recorded results unchanged). Development: A, B, DEV1, DEV2. Sealed: SEAL1, SEAL2 (opened once, after the freeze; dataset spec 9). Templates 5 and 6 and look-alike families 6 and 7 exist only in sealed data.

### 8.2 Unit of evaluation
- **Recall:** by laundering scenario (found if any finding of the right typology names a subject of the scenario near its dates) and by customer.
- **Precision and false-positive rate:** by customer; false-positive rate over the ordinary customers (no scenario), and separately over look-alike customers (the hard negatives).
- **Case level:** after case aggregation, the share of candidates that contain a laundering scenario, merged wrongly or split wrongly.
- **Prevalence-adjusted precision** (dataset spec 3.3), because the data has about 5% laundering customers.

### 8.3 What is reported for each of the 12 typologies separately

| Measure | How |
|---|---|
| Precision, recall, false-positive rate, false negatives (counts) | At the finding levels any and HIGH; customer level and scenario level |
| Precision-recall curve | Rank customers by detection confidence; plot precision against recall as the cut-off moves; give the area under it |
| Confidence intervals | Wilson interval for each simple proportion; a bootstrap that resamples whole scenarios (customers in one scenario are not independent) for the curve area and the combined measures; both given |
| Seen against unseen templates | Separate rows for templates 1 to 4 and 5 to 6 |
| By difficulty and by late or on time | Separate rows |
| Evidence completeness | Mean completeness; share of findings with every required slot; evidence precision (cited records that really belong to the scenario) and evidence recall (scenario records cited) |
| Data quality | Distribution of the data-quality label |
| Detection delay | Days from scenario start to first finding |
| Alert burden | Findings, case candidates and customers per 1,000 customers |

No target is set or promised. Any figure not measured is written "Not measured yet".

### 8.4 Ablation (listed in advance)
Switch off, one at a time: graph signals; cross-customer clusters; flow matching; baselines; novelty signals; each family; case aggregation; the requirement gates; data-quality routing. The list is fixed in the freeze manifest before sealed scoring, run in the same single pass, and reported with the change in each measure. An ablation that changes nothing is a candidate for removal.

### 8.5 Processing performance
For each stage on 6,000-customer data: rows written, seconds, memory; daily incremental run time against a full rebuild; backfill time for 30, 60 and 90 days; late-arrival re-evaluation time; fast-path decision time (median and 99th percentile, as measured since stage 6A). Budgets are set after the first measurement and then tested; Databricks timings stay "Not measured yet" until you approve a run.

### 8.6 Honest-evaluation rules
Rules and configuration are written down and committed before sealed scoring; a freeze manifest names exactly what was frozen; the scoring program refuses otherwise (dataset spec 9); the answer key is read only by the evaluation package (an existing test); the diagnosis tool refuses non-development datasets (an existing test, extended to the new seeds).

---

## 9. Testing strategy (code)

| Layer | What is tested |
|---|---|
| Each Gold feature | A hand-worked value on a small practice world; the second independent calculator; migration of an older table (dictionary 6) |
| Graph and sequences | Small hand-drawn graphs with known motifs, cycles, time order, hubs, truncation |
| Baselines | Rebuild with all later data removed gives the same values; maturity labels |
| Entity resolution | A fixed set of pairs (same, close, different, alias, reordered) with expected classes; a fuzzy match never produces a block |
| Rules and scores | Hand-worked confidence for each typology; a bundle counts once; a second family adds; a family cap holds; mirror findings merge |
| Finding contract | A finding missing subjects, evidence, reasons or time is refused; cited records are recorded by the detection day |
| De-duplication and cases | Known stories split into several findings become one candidate; two unrelated stories stay two; late evidence attaches to an existing case |
| Incremental and late data | Day-by-day processing equals one full build; a repeated day adds nothing; a late payment creates a superseding version; a backfill promotes only after reconciliation; rollback restores the earlier build |
| Restricted data | PEP alone gives no finding; income band alone gives no finding; detection cannot read raw income or date of birth; names appear only in the screening step |
| Frozen rules | The fingerprint test of D3 stays; new detectors have new ids |
| Fairness | The alert-rate ratio report runs and fails if a group's rate is missing |
| Speed | Work limits respected; time per row stable between a half-size and a full-size dataset |
| Breakage | Each new piece is broken on purpose and a test must fail (as done in 6A and D-133) |

---

## 10. Expected trade-offs and risks (honest)

| Choice | Gain | Cost or risk |
|---|---|---|
| Graph, cluster and sequence signals | Cases spread over several accounts and customers become visible | More code, slower runs, and a graph is only as good as the links in the data; hubs and caps limit it |
| Daily features and incremental processing | Patterns across two months are seen; yesterday's work is reused | More tables and state; sparse rows keep size near the existing daily tables, but **Not measured yet** |
| Baselines | "Unusual for this customer" | Needs history: young customers get weaker signals; 6 months of data limits seasonality |
| Evidence requirements per typology | Fewer one-signal false alarms | Recall can fall where the data shows only one kind of evidence |
| Three separate numbers | Clear meaning | More to explain and test |
| Entity resolution with attributes and a strict blocking rule | Fewer name false alarms and no unauthorised block | Needs identifiers and countries (added to the made-up data); without them the policy is mostly review |
| Case aggregation | Fewer things to open | Risk of merging two stories; measured |
| More varied scenarios and hidden templates | A fairer test | Still the same author, still made-up data; mitigations in dataset spec 8 |
| Not raising limits | Honest results | Some numbers may go up less than a threshold change would suggest, and some may go down |

**What I will not promise:** any precision or recall figure. Every target is **Not measured yet**. The look-alikes are built to resemble the laundering, so there is a ceiling this data cannot show past, and a rate measured with about 5% laundering customers is not a rate a bank would see.

---

## 11. Your restrictions and how they are kept

| Restriction | How |
|---|---|
| Keep everything on `production-hardening`; do not modify `main` | Branch checked before every commit; nothing is pushed anywhere else |
| No Databricks; deploy nothing | None used; the roadmap puts any Databricks work in stage 6D, which needs your separate approval |
| Do not modify frozen historical evaluation records | D-134 and D-138 and the plan's recorded score tables are not edited; new results go in new files |
| Do not inspect sealed labels or results until the rules are frozen | Dataset spec 9; a freeze manifest and a scoring program that refuses otherwise |
| Do not inspect or reuse C, D, E, F for tuning | Closed; the diagnosis tool refuses them |
| Do not generate datasets or implement before approval | Nothing is generated or implemented; this document, the specification, the dictionary and the roadmap are the only outputs |
| Keep all changes version-controlled | Every document and later change is committed to the branch; Gold changes are additive and numbered builds are never overwritten |
| Do not begin Stage 6D without approval | The roadmap ends before 6D |
| Frozen rules unchanged | D3 and the nine D4 rules are not edited; new detectors have new ids and run beside them |

---

## 12. Decisions needed from you

1. **Approve** this design, the dataset specification, the Gold data dictionary and the roadmap, or say what to change.
2. **Additive data-model changes** for identifiers, aliases and the list program on list entries, a registration identifier on companies, and (optional) a commodity price history (dataset spec 7.4).
3. **Period of the new datasets:** 6 months (as now) or 12 months (recommended).
4. **Who writes the held-out templates:** the same author, or a separate agent working from the specification alone (recommended; needs your approval to start an agent).
5. **Case aggregation boundary:** keep "case candidates" in 6C (recommended), or leave aggregation to Phase 7.
6. **Sanctions blocking policy:** confirm that a fuzzy match never blocks, and that the existing name-based block (D-136) is replaced by the policy in 7.4 as a new version.
7. **Age bands:** confirm the default of not using any in the first version.
8. **When to generate the sealed datasets:** after the freeze (recommended) or earlier and left closed.
9. **Seeds and folder names** (dataset spec 3.2).
10. **Counts:** 20 laundering and 40 look-alike scenarios per typology per dataset, or fewer after the dry-run.

---

## 13. What changed from the first draft, and corrections

| Change | Detail |
|---|---|
| New requirements added | Temporal graph, cross-customer detection, sequence analysis, baselines, de-duplication and case aggregation, evidence completeness and data quality, incremental processing, late data and backfills, the finding contract |
| Evidence requirement per typology | The first draft asked for two independent families for every finding. Now each typology has its own rule (section 6), and a confirmed authoritative sanctions match has a separate escalation policy |
| **Correction: blocking** | The existing fast path blocks on a confirmed name match (D-136). That is not allowed under your rule. The design replaces it (7.4); the existing behaviour is a frozen record and was only ever run on this computer |
| **Correction: row count** | The first draft said the daily view would be "about 30 times more rows" (a figure for a row per customer per day). The existing window tables are sparse, with rows only on active days (about 150,000 to 190,000 per build), so the new daily tables are expected to be of the same order. **Not measured yet** |
| Gold features checked against what exists | Several features in the first draft already exist (counterparty fan-in, one-day deviation, daily edges, one-level ownership). The dictionary marks what exists and adds only what is missing |
| Honest note | The refinement round D-137 used all stories of A and B, including the half marked "held back" (section 3, cause 7) |
| Restricted data | Income bands and the PEP marker approved for synthetic data as context only; date of birth never read; age bands off by default |
| First-draft sections 4 to 7 | Folded into sections 4, 6 and 7 here |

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
