# Stage 6C-2: the scenario vocabulary (step 4, D-149; changed in step 5, D-150)

This page lists every word a development template may use. The code that checks the words is
`aml_platform/generator/c6/vocabulary.py`; a test fails if a word is allowed there and missing here.

**What a template is.** A small data file that describes one story in banking words: who takes part, what they do, in what
order, and what the finished story must contain. It holds no detection rule, no limit, no score and no answer. The
words `threshold`, `detect`, `alert`, `score`, `rule`, `label`, `is_illicit`, `answer`, `verdict` and `sar` are refused anywhere
in a template, so a template cannot describe how a pattern is caught.

**What the interpreter is.** `interpreter.py` reads a template and plays it through the generator's existing payment ledger,
one payment at a time. The same template, the same seed and the same world give the same payments. The definitions of the
twelve typologies (`typologies.json`) are kept apart from the generator code.

**Only these development templates exist.** Four development templates (T1 to T4) and five look-alike families (L1 to L5) for each
of the 12 typologies: 108 files in `aml_platform/generator/c6/templates_dev/`. No sealed template exists here.

## The 12 typologies

STRUCTURING, LAYERING, MONEY_MULE, FUNNEL_ACCOUNT, SHELL_COMPANY, TRADE_BASED, CASH_INTENSIVE, CRYPTO_CYCLING, REAL_ESTATE,
LUXURY_ASSET, HAWALA, SANCTIONS_EVASION (the exact list is read from the data model, `model.typologies()`).
Each has a name, a plain-words definition without numbers, and the kinds of evidence a story of that typology must leave.

## Template fields

`id` (T1 to T4 or L1 to L5), `typology`, `set` (DEVELOPMENT_TEMPLATE or DEVELOPMENT_FAMILY), `name`, `story`, `shape`,
`hides_by`, `customers`, `actors`, `steps`, `expect`; a look-alike family also has `resembles`.

- **shape** (the form of the money flow): single_account, fan_in, fan_out, gather_scatter, scatter_gather, cycle, chain,
  bipartite, ownership_graph, trade_triangle.
- **hides_by** (how it avoids notice): none, slow, split, blend.
- **resembles** (what a normal look-alike story has in common with a suspicious one): near_limit_cash, many_small_deposits,
  quick_pass_through, several_senders, foreign_wire, new_account, shared_device, company_young, price_far_from_usual, cash_heavy,
  crypto_conversion, large_purchase, money_service, similar_name, high_risk_country, round_trip, multi_account.

## Customers (who the story needs)

`customers` gives a `type`, a `count` (a number or a range) and optionally `window_days`. The type is one of these names, each
reusing a test the generator already has:

| Type | Meaning |
|---|---|
| any | any customer |
| person | an individual |
| company | a business customer |
| person_with_income | an individual with a declared income |
| modest_spender | an individual whose usual spending is small |
| recent_joiner | a customer who opened the account recently |
| multi_account | a customer with more than one account |
| shell_like | a company that looks like an empty shell |
| trader | a company that trades goods |
| cash_business | a company that takes in cash |
| sole_trader | a self-employed individual with business income: no company exists, and the account is the person's own |

## Actors (who and what takes part)

Each actor has a `kind`. Allowed kinds and their keys:

| Kind | Meaning | Optional keys |
|---|---|---|
| subject | one of the story's own customers | accounts, role, shareable, who |
| party | an outside party that already exists in the world | count, foreign, party_type, category, shareable, role |
| new_party | an outside party made for the story | party_type, country, category, business, history, shareable, role |
| wallet | a crypto wallet | category, owner, count, shareable, role |
| exchange | a crypto exchange | role, shareable |
| company | a company made for the story | country, industry, role, shareable |
| device | a phone or computer | shared_by, shareable |
| conductors | several people who carry out payments | count |
| places | several places or branches | count, different_regions |

- **party_type**: PERSON, BUSINESS, FINANCIAL_INSTITUTION.
- **category** of a party: REAL_ESTATE, LUXURY_GOODS, JEWELLERY, VEHICLES, ART, GENERAL_RETAIL, UTILITIES, PAYROLL,
  PROFESSIONAL_SERVICES, IMPORT_EXPORT, MONEY_SERVICES, CRYPTO_SERVICES, OTHER.
- **category** of a wallet: SELF_HOSTED, UNKNOWN, MIXING_SERVICE.
- **country** (a class, never a real country): home, foreign, medium_risk, high_risk.
- **industry** of a made company: CONVENIENCE_RETAIL, FOOD_SERVICE, VEHICLE_WASH, PARKING, MARKET_TRADING, IMPORT_EXPORT,
  WHOLESALE, CONSULTING, SOFTWARE, CONSTRUCTION, HOLDING_COMPANY, MONEY_SERVICES.
- **role** (the part an entity plays in the story, kept for later evaluation only): SUBJECT, CONTROLLER, SOURCE, CONDUCTOR,
  PASS_THROUGH, COLLECTOR, DESTINATION, FACILITATOR, SHARED_RESOURCE, SCREENED_PARTY.
- **shareable**: the outside entity may be used by a second scenario (see the sharing limit below). Only parties, companies,
  wallets and devices can be shared; a customer or an account never is.
- A reference to one member of a list is written `label[i]`.

## Steps (what happens, in order)

Each step has an `op`:

| Op | What it does |
|---|---|
| pay | one payment, or one per member with `each`, around a `ring`, with `decay` (each hop smaller) or `stagger` (spaced in time) |
| series | a run of `count` payments over a `span` of days; `each_under` and `ascending` shape the amounts |
| invoice | a trade invoice between a buyer and a seller, with a `price_factor` against the usual price and `goods` |
| shipment | the shipment of an invoice, in `fractions`, with from and to country classes |
| crypto_buy | cash to crypto at an exchange |
| crypto_move | crypto from one wallet to others, optionally a `chain` |
| crypto_swap | one asset to another in a wallet |
| crypto_sell | crypto back to cash at an exchange |
| list_entry | add a person or organisation to a watch list (`entry_type` PERSON or ORGANIZATION), optionally with the customer's identifier and a later removal |
| alias | an alternative name for a list entry |
| control_link | a person controls a company |
| ownership | an owner holds a percent of a company |

- **kind** of a payment: WIRE, ACH, CARD_PURCHASE, INTERNAL_TRANSFER, CHECK, CRYPTO_ONRAMP, CRYPTO_OFFRAMP, CASH_DEPOSIT,
  CASH_WITHDRAWAL. **asset** of a crypto step: SYNCOIN, SYNETH, SYNSTABLE.
- **goods** on an invoice: `random` or one of the synthetic goods codes 990101 to 990108.
- **Amounts** (`usd`) are written in one of these forms only: a constant, a range `[low, high]`, `{normal, hard}` (one amount
  for an ordinary build and a different one for a hard build), `share_of` another step, `declared_cash_multiple`,
  `income_multiple`, `invoice_total` with a `factor`, or `agreed` (one amount agreed for the whole story, such as a savings
  circle's contribution). Every payment amount is shown as ordinary payments are: with cents, except a small share of round
  figures; an invoice is paid for exactly what it says (D-151).
- **Time** is written as days from the start (`at`), at most 180 days, with an optional `hour`; a small random shift of under
  three quarters of an hour is added from the generator's seeded random numbers. A story with `hides_by: slow` runs at least
  60 days, and promises it in `expect.span_days`.

## Expect (what the finished story must contain)

`expect` lists what the story promises about itself, checked after it is played, payment by payment and in total:
`payments`, `accounts`, `counterparties`, `kinds`, `smallest_usd`, `largest_usd`, `total_usd`, `span_days`,
`own_account_transfers`, `foreign_payments`, `reversals`, `invoices`, `shipments`, `crypto_events`, `watchlist`. The evidence a
typology must leave (a payment, an invoice, a shipment, a crypto event, a list entry) is checked against the typology's
definition, so a story cannot be missing the thing that makes it that typology.

If a story cannot be told with these words without becoming artificial, the step stops and reports it instead of inventing
data.

## How the generator uses a template (step 5)

- **Customers** are of the kind the template asks for, one story each. Customers connected by a chain of shared device,
  network address, account, street address, owner or parent company play stories of one typology only (D-151). A story about new accounts (`recent_joiner`) starts 3
  to 30 days after the newest member's account was opened; every other story uses accounts at least 30 days old at its start.
- **Start day:** chosen so that the whole story fits inside the 365 monitored days, except for about one story in ten
  (laundering and look-alike alike, step 7, D-153), which is still running when the data ends: what would happen after the
  last day is simply not there. A story about new accounts, one shorter than 10 days, and one whose first money step has no
  fixed start are never chosen for this. The answer key marks them (`scenario_template.unfinished`) and their template's
  promises are not checked, because the story is cut short.
- **Calendar:** story payments follow the same rules as ordinary ones (C-082): a transfer or cheque designed for a closed
  day usually moves to the next working day, cash is handed in from 9 am to 5 pm, and money never leaves an account before
  it arrived because of such a move. `span_days` is measured on the designed days.
- **Goods prices:** an invoice is priced from the synthetic price range of its own issue day, times the template's
  `price_factor`.
- **Wallets:** a wallet a story gives to a customer is the customer's own wallet where they have one of that kind, and
  ordinary crypto payments may use any of a customer's wallets, so few wallets are used by stories only (about one in
  seven of the customer wallets stories use still are, see PHASE6C_STEP7_REPORT.md).
- **Outside parties:** a specialised party (import and export, professional services, property, luxury goods, jewellery,
  vehicles, art) and a party made for a story serve one typology only in their batch. Busy ordinary parties (shops,
  utilities, payroll firms, banks, exchanges, people) may serve any story.
- **List entries:** `identifier_from` writes the customer's own identifier of the right kind: a person's national number or a
  company's registration number. Every entry, ordinary ones included, carries a made-up programme.

## The signature (evaluation only)

`signature.py` turns a template into a short list of coarse words: shape, hides_by, a speed band, a customers band, an
outside-parties band, the ops, the kinds and the evidence. Two templates are compared by counting the words they share; the
result is only `none`, `partial` or `high` and a count, never the words. The template id and the signature are written only
to the evaluation table `scenario_template`. No input of detection, no Gold feature and no Bronze, Silver, Gold, detection,
quality or cloud code reads them or imports the c6 package (a test checks this).

## Sharing and capacity

At most 72 scenarios (36 pairs) of a development dataset may take part in a planned link: two scenarios of different
typologies using one company, device, wallet, new party or specialised party on purpose (an actor marked `shareable`).
The link is recorded only in the evaluation table `scenario_link`. `capacity.py` works out how many customers the 720 planned
scenarios need and whether the population has them; see `PHASE6C_CAPACITY_WORKSHEET.md`.
