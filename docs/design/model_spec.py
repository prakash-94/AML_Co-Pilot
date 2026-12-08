"""The AML platform data model (Phase 1 DESIGN). This file is the single source of truth.

It creates no data and no database tables. Running it checks the design and rewrites data_model.json,
DATA_DICTIONARY.md and ER_DIAGRAMS.md (the frozen data model DM1) and DM2_ADDITIONS.md (what data model DM2 adds):

    python docs/design/model_spec.py

Column line format:  name | TYPE | flags | description
  flags: pk, null (may be empty), uq (unique), fk=schema.table.column, pii=DIRECT|QUASI|SENSITIVE, untrusted
Decisions behind the design: D-039 to D-052 in DECISIONS.md. DM2 (stage 6C, D-144) only adds to DM1; see the DM2 section.
"""

import copy
import json
import pathlib
import re
import sys

TABLES: list[dict] = []

# Why an alert or case was opened. Deliberately NOT typology names, so history cannot name the answer. See D-055.
ALERT_REASONS = ("CASH_ACTIVITY", "FUNDS_MOVEMENT", "KYC_REVIEW", "SCREENING_REVIEW", "TRADE_DOCUMENT_REVIEW",
                 "DIGITAL_ASSET_ACTIVITY", "LARGE_PURCHASE", "EXTERNAL_REFERRAL")
# What part an entity plays in a planted scenario (answer key only). See D-055.
ENTITY_ROLES = ("SUBJECT", "CONTROLLER", "SOURCE", "CONDUCTOR", "PASS_THROUGH", "COLLECTOR", "DESTINATION",
                "FACILITATOR", "SHARED_RESOURCE", "SCREENED_PARTY")


def one_of(column: str, values: tuple[str, ...]) -> str:
    """Input: a column name and its allowed values. Output: the CHECK rule text."""
    return f"{column} IN (" + ",".join(f"'{v}'" for v in values) + ")"


def in_words(values: tuple[str, ...]) -> str:
    """Input: allowed values. Output: 'A, B or C' for a column description."""
    return ", ".join(values[:-1]) + " or " + values[-1]


def _parse_columns(name, columns):
    """Input: a table name and its column lines. Output: the column dicts. Raises ValueError on a bad line or an unknown flag."""
    cols = []
    for line in columns.strip().splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 4:
            raise ValueError(f"{name}: bad column line {line!r}")
        col = {"name": parts[0], "type": parts[1], "pk": False, "nullable": False, "unique": False, "fk": None, "pii": None,
               "untrusted": False, "description": parts[3]}
        for flag in parts[2].split():
            if flag == "pk":
                col["pk"] = True
            elif flag == "null":
                col["nullable"] = True
            elif flag == "uq":
                col["unique"] = True
            elif flag.startswith("fk="):
                col["fk"] = flag[3:]
            elif flag.startswith("pii="):
                col["pii"] = flag[4:]
            elif flag == "untrusted":
                col["untrusted"] = True
            else:
                raise ValueError(f"{name}: unknown flag {flag}")
        cols.append(col)
    return cols


def _make_table(schema, name, group, grain, columns, *, checks=(), cluster=(), unique=(), rows=None, source=None, restricted=False,
                append_only=False):
    """Input: a table's schema, name, area, one-row meaning and column lines. Output: the table dict. Raises ValueError on an unknown flag."""
    return {"schema": schema, "name": name, "group": group, "grain": grain, "columns": _parse_columns(name, columns),
            "checks": list(checks), "cluster_by": list(cluster), "unique": [list(u) for u in unique], "rows_at_full_scale": rows,
            "source_feed": source, "restricted": restricted, "append_only": append_only}


def table(schema, name, group, grain, columns, **options):
    """Register one DM1 table. Input: its schema, name, area, one-row meaning and column lines (options as _make_table). Raises ValueError on an unknown flag."""
    TABLES.append(_make_table(schema, name, group, grain, columns, **options))


# ───────────────────────────── silver: reference ─────────────────────────────
table("silver", "country", "reference", "one country", """
country_code | STRING | pk | Two-letter country code
country_name | STRING | | Name
region | STRING | | World region
jurisdiction_risk | STRING | | LOW, MEDIUM or HIGH (made-up reference rating, not an official list)
""", checks=["jurisdiction_risk IN ('LOW','MEDIUM','HIGH')", "length(country_code) = 2"], rows="about 250 (assumption)", source="ref_country")

table("silver", "typology_catalog", "reference", "one laundering typology", """
typology_code | STRING | pk | Stable code, for example STRUCTURING
typology_name | STRING | | Name shown to people
description | STRING | | What the pattern looks like
document_name | STRING | null | Typology document used by RAG, if one exists
""", rows="12", source="ref_typology")

table("silver", "location", "locations", "one branch, ATM, online channel or external place", """
location_id | STRING | pk | Opaque id
location_type | STRING | | BRANCH, ATM, ONLINE or EXTERNAL
location_name | STRING | | Name
city | STRING | null | City
region | STRING | null | State or region
country_code | STRING | fk=silver.country.country_code | Country
latitude | DECIMAL(9,6) | null | Latitude
longitude | DECIMAL(9,6) | null | Longitude
""", checks=["location_type IN ('BRANCH','ATM','ONLINE','EXTERNAL')", "latitude IS NULL OR latitude BETWEEN -90 AND 90", "longitude IS NULL OR longitude BETWEEN -180 AND 180"], rows="2,000 (assumption)", source="location")

table("silver", "fx_rate", "fx", "one exchange rate per day and currency pair", """
rate_date | DATE | pk | Day the rate applies
from_currency | STRING | pk | Currency converted from
to_currency | STRING | pk | Currency converted to (USD for reporting)
rate | DECIMAL(18,8) | | Units of to_currency for one from_currency
rate_source | STRING | | Where the rate came from (synthetic)
""", checks=["rate > 0", "length(from_currency) = 3", "length(to_currency) = 3"], rows="about 3,600 (180 days x 20 currencies, assumption)", source="fx_rate")

# ───────────────────────────── silver: parties and accounts ─────────────────────────────
table("silver", "business", "businesses", "one organization, customer or not", """
business_id | STRING | pk | Opaque id
legal_name | STRING | pii=QUASI | Made-up company name. For a business customer this is the customer's name: views for models must leave it out
industry_code | STRING | | Industry classification
incorporation_date | DATE | | Date the company was formed
registration_country_code | STRING | fk=silver.country.country_code | Country of registration
registered_address_token | STRING | null | Protected form of the address, to find companies sharing one
employee_count | INT | null | Declared employees
declared_annual_revenue_usd | DECIMAL(18,2) | null | Declared yearly revenue
expected_monthly_cash_usd | DECIMAL(18,2) | null | Cash the business is expected to handle
""", checks=["employee_count IS NULL OR employee_count >= 0", "declared_annual_revenue_usd IS NULL OR declared_annual_revenue_usd >= 0"], rows="100,000 (target)", source="business")

table("silver", "customer", "customers", "one bank customer", """
customer_id | STRING | pk | Opaque id
customer_type | STRING | | INDIVIDUAL or BUSINESS
business_id | STRING | null uq fk=silver.business.business_id | The company, when the customer is a business
onboarding_date | DATE | | Date the relationship started
onboarding_location_id | STRING | null fk=silver.location.location_id | Where the customer joined
residence_country_code | STRING | fk=silver.country.country_code | Country of residence or operation
address_token | STRING | null pii=QUASI | Keyed token of the address (not readable), to find shared addresses
customer_status | STRING | | ACTIVE, DORMANT or CLOSED
""", checks=["customer_type IN ('INDIVIDUAL','BUSINESS')", "(customer_type = 'BUSINESS') = (business_id IS NOT NULL)", "customer_status IN ('ACTIVE','DORMANT','CLOSED')"], cluster=["customer_id"], rows="1,000,000 (target)", source="customer")

table("silver_restricted", "customer_pii", "customers", "personal details of one customer", """
customer_id | STRING | pk fk=silver.customer.customer_id | Customer
full_name | STRING | pii=DIRECT | Made-up name
date_of_birth | DATE | null pii=DIRECT | For individuals
national_id_token | STRING | null pii=DIRECT | Irreversible token, never the raw number
email_token | STRING | null pii=DIRECT | Irreversible token (allows matching)
phone_token | STRING | null pii=DIRECT | Irreversible token (allows matching)
street_address | STRING | null pii=DIRECT | Made-up address
postal_code | STRING | null pii=QUASI | Postal code
""", rows="1,000,000", source="customer", restricted=True)

table("silver", "kyc_profile", "customers", "one version of a customer's KYC facts", """
kyc_profile_id | STRING | pk | Opaque id of this version
customer_id | STRING | fk=silver.customer.customer_id | Customer
valid_from | DATE | | First day this version applied
valid_to | DATE | null | Day it stopped applying; empty for the current one
is_current | BOOLEAN | | True for the current version
occupation | STRING | null pii=QUASI | Occupation (individuals)
declared_annual_income_usd | DECIMAL(18,2) | null pii=SENSITIVE | Declared yearly income
expected_monthly_volume_usd | DECIMAL(18,2) | null | Activity expected at onboarding or review
source_of_funds | STRING | null | Declared source of funds
risk_rating | STRING | | LOW, MEDIUM or HIGH, set by KYC rules from KYC facts only
risk_rating_rule_version | STRING | | Version of the KYC rating rules
is_pep | BOOLEAN | pii=SENSITIVE | Politically exposed person
last_reviewed_date | DATE | | Last KYC review
""", checks=["risk_rating IN ('LOW','MEDIUM','HIGH')", "valid_to IS NULL OR valid_to > valid_from", "is_current = (valid_to IS NULL)"], unique=[["customer_id", "valid_from"]], cluster=["customer_id"], rows="about 1,300,000 (1.3 versions per customer, assumption)", source="kyc_profile")

table("silver", "business_ownership", "businesses", "one ownership or control link over time", """
ownership_id | STRING | pk | Opaque id
business_id | STRING | fk=silver.business.business_id | The owned or controlled company
owner_customer_id | STRING | null fk=silver.customer.customer_id | Owner, when a bank customer
owner_business_id | STRING | null fk=silver.business.business_id | Owner, when another company
role | STRING | | OWNER, DIRECTOR or SIGNATORY
ownership_percent | DECIMAL(5,2) | null | Share owned
valid_from | DATE | | Start
valid_to | DATE | null | End
""", checks=["role IN ('OWNER','DIRECTOR','SIGNATORY')", "(owner_customer_id IS NULL) <> (owner_business_id IS NULL)", "ownership_percent IS NULL OR ownership_percent BETWEEN 0 AND 100", "owner_business_id IS NULL OR owner_business_id <> business_id", "valid_to IS NULL OR valid_to > valid_from"], rows="about 150,000 (assumption)", source="business_ownership")

table("silver", "account", "accounts", "one bank account", """
account_id | STRING | pk | Opaque id that says nothing about behaviour
account_type | STRING | | CHECKING, SAVINGS, BUSINESS or CARD
currency_code | STRING | | Account currency
opened_date | DATE | | Opening date
closed_date | DATE | null | Closing date
account_status | STRING | | ACTIVE, DORMANT, FROZEN or CLOSED
home_location_id | STRING | null fk=silver.location.location_id | Home branch
""", checks=["account_type IN ('CHECKING','SAVINGS','BUSINESS','CARD')", "account_status IN ('ACTIVE','DORMANT','FROZEN','CLOSED')", "closed_date IS NULL OR closed_date >= opened_date", "length(currency_code) = 3"], cluster=["account_id"], rows="2,000,000 (target)", source="account")

table("silver", "account_holder", "accounts", "one customer's role on one account", """
account_id | STRING | pk fk=silver.account.account_id | Account
customer_id | STRING | pk fk=silver.customer.customer_id | Customer
holder_role | STRING | pk | PRIMARY, JOINT or AUTHORIZED
valid_from | DATE | pk | Start of the role
valid_to | DATE | null | End of the role
""", checks=["holder_role IN ('PRIMARY','JOINT','AUTHORIZED')", "valid_to IS NULL OR valid_to > valid_from"], cluster=["customer_id", "account_id"], rows="about 2,200,000 (10% extra holders, assumption)", source="account_holder")

# ───────────────────────────── silver: counterparties ─────────────────────────────
table("silver", "counterparty", "counterparties", "one party outside the bank", """
counterparty_id | STRING | pk | Opaque id
counterparty_type | STRING | | PERSON, BUSINESS, FINANCIAL_INSTITUTION, MERCHANT, MONEY_SERVICE, CRYPTO_EXCHANGE or GOVERNMENT
business_id | STRING | null fk=silver.business.business_id | Company record, when known
category_code | STRING | null | What they deal in (fixed list in the CHECK rule), for example REAL_ESTATE or LUXURY_GOODS
country_code | STRING | null fk=silver.country.country_code | Country
bank_identifier_token | STRING | null | Protected id of their bank
first_seen_date | DATE | | First time the bank saw them
""", checks=["category_code IS NULL OR category_code IN ('REAL_ESTATE','LUXURY_GOODS','JEWELLERY','VEHICLES','ART','GENERAL_RETAIL','UTILITIES','PAYROLL','PROFESSIONAL_SERVICES','IMPORT_EXPORT','MONEY_SERVICES','CRYPTO_SERVICES','OTHER')", "counterparty_type IN ('PERSON','BUSINESS','FINANCIAL_INSTITUTION','MERCHANT','MONEY_SERVICE','CRYPTO_EXCHANGE','GOVERNMENT')"], cluster=["counterparty_id"], rows="500,000 (target)", source="counterparty")

table("silver_restricted", "counterparty_pii", "counterparties", "name of one counterparty", """
counterparty_id | STRING | pk fk=silver.counterparty.counterparty_id | Counterparty
display_name | STRING | pii=DIRECT | Made-up name as seen on payments
""", rows="500,000", source="counterparty", restricted=True)

# ───────────────────────────── silver: devices and sessions ─────────────────────────────
table("silver", "device", "devices_ip", "one device", """
device_id | STRING | pk | Opaque id (a made-up device fingerprint)
device_type | STRING | | PHONE, TABLET, COMPUTER or OTHER
os_family | STRING | null | Operating system family
first_seen_at | TIMESTAMP | | First appearance, UTC
""", checks=["device_type IN ('PHONE','TABLET','COMPUTER','OTHER')"], rows="500,000 (target)", source="device")

table("silver", "ip_address", "devices_ip", "one network address", """
ip_id | STRING | pk | Opaque id
ip_token | STRING | uq pii=QUASI | Irreversible token of the address
ip_country_code | STRING | null fk=silver.country.country_code | Country the address maps to
network_type | STRING | | RESIDENTIAL, MOBILE, BUSINESS, HOSTING or UNKNOWN
is_anonymizer | BOOLEAN | | Proxy or VPN indicator (also true for many innocent users)
""", checks=["network_type IN ('RESIDENTIAL','MOBILE','BUSINESS','HOSTING','UNKNOWN')"], rows="about 800,000 (assumption)", source="ip_address")

table("silver", "digital_session", "devices_ip", "one online or mobile event", """
session_id | STRING | pk | Opaque id
customer_id | STRING | fk=silver.customer.customer_id | Customer
account_id | STRING | null fk=silver.account.account_id | Account, when relevant
device_id | STRING | fk=silver.device.device_id | Device used
ip_id | STRING | fk=silver.ip_address.ip_id | Network address used
session_ts | TIMESTAMP | | When, UTC
session_date | DATE | | Date of session_ts
channel | STRING | | ONLINE, MOBILE or API
event_type | STRING | | LOGIN, PAYMENT_START or PROFILE_CHANGE
""", checks=["event_type IN ('LOGIN','PAYMENT_START','PROFILE_CHANGE')", "channel IN ('ONLINE','MOBILE','API')", "session_date = to_date(session_ts)"], cluster=["customer_id", "session_date"], rows="about 10,000,000 (assumption)", source="digital_session")

# ───────────────────────────── silver: money movement ─────────────────────────────
table("silver", "payment_transaction", "transactions", "one movement of money, with both sides on one row", """
transaction_id | STRING | pk | Opaque id
event_ts | TIMESTAMP | | When it happened, UTC
event_date | DATE | | Date of event_ts
posted_ts | TIMESTAMP | null | When it was booked
transaction_type | STRING | | CASH_DEPOSIT, CASH_WITHDRAWAL, WIRE, ACH, CARD_PURCHASE, INTERNAL_TRANSFER, CHECK, CRYPTO_ONRAMP or CRYPTO_OFFRAMP
channel | STRING | | BRANCH, ATM, ONLINE, MOBILE or API
amount | DECIMAL(18,2) | | Amount in the original currency
currency_code | STRING | | Original currency
amount_usd | DECIMAL(18,2) | | Amount converted to US dollars
fx_rate_date | DATE | | Day of the exchange rate used (fx_rate: this date, currency_code, USD)
originator_account_id | STRING | null fk=silver.account.account_id | Paying account, if it is ours
originator_counterparty_id | STRING | null fk=silver.counterparty.counterparty_id | Paying party, if outside
beneficiary_account_id | STRING | null fk=silver.account.account_id | Receiving account, if ours
beneficiary_counterparty_id | STRING | null fk=silver.counterparty.counterparty_id | Receiving party, if outside
originator_country_code | STRING | null fk=silver.country.country_code | Country money came from
beneficiary_country_code | STRING | null fk=silver.country.country_code | Country money went to
location_id | STRING | null fk=silver.location.location_id | Branch, ATM or place
conductor_token | STRING | null pii=QUASI | For cash: keyed token of the person who handed it in or took it out, when recorded
session_id | STRING | null fk=silver.digital_session.session_id | Online session that started it
invoice_id | STRING | null fk=silver.trade_invoice.invoice_id | Trade invoice it pays
reference_text | STRING | null untrusted | Free text from the payer; untrusted input
transaction_status | STRING | | COMPLETED, REVERSED or REJECTED
reversal_of_transaction_id | STRING | null fk=silver.payment_transaction.transaction_id | The payment this reverses
""", checks=["transaction_type <> 'INTERNAL_TRANSFER' OR (originator_account_id IS NOT NULL AND beneficiary_account_id IS NOT NULL)", "originator_account_id IS NULL OR beneficiary_account_id IS NULL OR originator_account_id <> beneficiary_account_id", "channel IN ('BRANCH','ATM','ONLINE','MOBILE','API')", "transaction_type NOT IN ('CASH_DEPOSIT','CASH_WITHDRAWAL') OR location_id IS NOT NULL", "conductor_token IS NULL OR transaction_type IN ('CASH_DEPOSIT','CASH_WITHDRAWAL')", 
    "amount > 0", "amount_usd > 0", "length(currency_code) = 3", "event_date = to_date(event_ts)",
    "originator_account_id IS NULL OR originator_counterparty_id IS NULL",
    "beneficiary_account_id IS NULL OR beneficiary_counterparty_id IS NULL",
    "originator_account_id IS NOT NULL OR beneficiary_account_id IS NOT NULL",
    "transaction_type <> 'CASH_DEPOSIT' OR (beneficiary_account_id IS NOT NULL AND originator_account_id IS NULL AND originator_counterparty_id IS NULL)",
    "transaction_type <> 'CASH_WITHDRAWAL' OR (originator_account_id IS NOT NULL AND beneficiary_account_id IS NULL AND beneficiary_counterparty_id IS NULL)",
    "transaction_type IN ('CASH_DEPOSIT','CASH_WITHDRAWAL') OR ((originator_account_id IS NOT NULL OR originator_counterparty_id IS NOT NULL) AND (beneficiary_account_id IS NOT NULL OR beneficiary_counterparty_id IS NOT NULL))",
    "transaction_type IN ('CASH_DEPOSIT','CASH_WITHDRAWAL','WIRE','ACH','CARD_PURCHASE','INTERNAL_TRANSFER','CHECK','CRYPTO_ONRAMP','CRYPTO_OFFRAMP')",
    "transaction_status IN ('COMPLETED','REVERSED','REJECTED')",
], cluster=["event_date", "originator_account_id", "beneficiary_account_id"], rows="20,000,000 (target)", source="payment_transaction")

# ───────────────────────────── silver: trade ─────────────────────────────
table("silver", "commodity", "trade", "one traded goods type", """
hs_code | STRING | pk | Goods classification code
description | STRING | | Goods
unit | STRING | | Unit of quantity
reference_unit_price_usd | DECIMAL(18,4) | | Typical price per unit (synthetic)
reference_price_low_usd | DECIMAL(18,4) | | Low end of the normal range
reference_price_high_usd | DECIMAL(18,4) | | High end of the normal range
""", checks=["reference_price_low_usd <= reference_unit_price_usd AND reference_unit_price_usd <= reference_price_high_usd", "reference_price_low_usd >= 0"], rows="500 (assumption)", source="commodity")

table("silver", "trade_invoice", "trade", "one invoice", """
invoice_id | STRING | pk | Opaque id
invoice_number | STRING | | Number printed by the seller
issue_date | DATE | | Invoice date
seller_business_id | STRING | fk=silver.business.business_id | Seller
buyer_business_id | STRING | fk=silver.business.business_id | Buyer
hs_code | STRING | fk=silver.commodity.hs_code | Goods
quantity | DECIMAL(18,3) | | Invoiced quantity
unit_price | DECIMAL(18,4) | | Price per unit
total_amount | DECIMAL(18,2) | | Invoice total
currency_code | STRING | | Invoice currency
""", checks=["quantity > 0", "unit_price >= 0", "total_amount >= 0", "seller_business_id <> buyer_business_id"], rows="about 100,000 (assumption)", source="trade_invoice")

table("silver", "shipment", "trade", "one shipment against an invoice (an invoice may have none or several)", """
shipment_id | STRING | pk | Opaque id
invoice_id | STRING | fk=silver.trade_invoice.invoice_id | Invoice
bill_of_lading_ref | STRING | null | Transport document reference
ship_date | DATE | null | Sent
arrival_date | DATE | null | Arrived
origin_country_code | STRING | fk=silver.country.country_code | From
destination_country_code | STRING | fk=silver.country.country_code | To
transport_mode | STRING | | SEA, AIR, ROAD or RAIL
shipped_quantity | DECIMAL(18,3) | | Quantity moved
declared_value_usd | DECIMAL(18,2) | | Value declared for the shipment
shipment_status | STRING | | BOOKED, IN_TRANSIT, DELIVERED or CANCELLED
""", checks=["shipment_status IN ('BOOKED','IN_TRANSIT','DELIVERED','CANCELLED')", "shipped_quantity >= 0", "arrival_date IS NULL OR ship_date IS NULL OR arrival_date >= ship_date", "transport_mode IN ('SEA','AIR','ROAD','RAIL')"], rows="about 110,000 (assumption)", source="shipment")

# ───────────────────────────── silver: crypto ─────────────────────────────
table("silver", "crypto_wallet", "crypto", "one wallet address", """
wallet_id | STRING | pk | Opaque id
address_token | STRING | uq | Token of the wallet address
blockchain | STRING | | Network name
owner_customer_id | STRING | null fk=silver.customer.customer_id | Our customer, when known
owner_counterparty_id | STRING | null fk=silver.counterparty.counterparty_id | Outside owner, when known
service_category | STRING | | EXCHANGE, SELF_HOSTED, MIXING_SERVICE or UNKNOWN, as a vendor-style (imperfect) attribution
first_seen_at | TIMESTAMP | | First appearance, UTC
""", checks=["owner_customer_id IS NULL OR owner_counterparty_id IS NULL", "service_category IN ('EXCHANGE','SELF_HOSTED','MIXING_SERVICE','UNKNOWN')"], rows="about 100,000 (assumption)", source="crypto_wallet")

table("silver", "crypto_event", "crypto", "one crypto movement or conversion", """
crypto_event_id | STRING | pk | Opaque id
event_ts | TIMESTAMP | | When, UTC
event_date | DATE | | Date of event_ts
event_type | STRING | | TRANSFER, SWAP, BUY or SELL
from_wallet_id | STRING | null fk=silver.crypto_wallet.wallet_id | Sending wallet
to_wallet_id | STRING | null fk=silver.crypto_wallet.wallet_id | Receiving wallet
asset_symbol | STRING | | Asset sent
quantity | DECIMAL(38,18) | | Amount of the asset
received_asset_symbol | STRING | null | For swaps: asset received
received_quantity | DECIMAL(38,18) | null | For swaps: amount received
value_usd | DECIMAL(18,2) | | Value in US dollars at the time
chain_tx_token | STRING | null | Token of the network transaction id
linked_transaction_id | STRING | null fk=silver.payment_transaction.transaction_id | The bank payment, for buys and sells
""", checks=["quantity > 0", "value_usd >= 0", "from_wallet_id IS NOT NULL OR to_wallet_id IS NOT NULL", "event_type IN ('TRANSFER','SWAP','BUY','SELL')", "event_date = to_date(event_ts)"], cluster=["event_date", "from_wallet_id"], rows="about 500,000 (assumption)", source="crypto_event")

# ───────────────────────────── silver: screening list and history ─────────────────────────────
table("silver", "watchlist_entry", "watchlist", "one entry on a MADE-UP sanctions-style list", """
watchlist_entry_id | STRING | pk | Opaque id
list_name | STRING | | Name of the synthetic list
entry_type | STRING | | PERSON, ORGANIZATION, WALLET or COUNTRY
listed_name | STRING | null | Made-up name (never a real person or company)
wallet_address_token | STRING | null | For wallet entries
country_code | STRING | null fk=silver.country.country_code | Country
listed_date | DATE | | Added
delisted_date | DATE | null | Removed
""", checks=["entry_type IN ('PERSON','ORGANIZATION','WALLET','COUNTRY')", "delisted_date IS NULL OR delisted_date >= listed_date"], rows="about 5,000 (assumption)", source="watchlist_entry")

table("silver", "investigation_case_history", "cases", "one closed past investigation", f"""
case_id | STRING | pk | Opaque id
primary_customer_id | STRING | fk=silver.customer.customer_id | Main subject
case_type | STRING | | Why it was opened: {in_words(ALERT_REASONS)}
opened_date | DATE | | Opened
closed_date | DATE | | Closed
disposition | STRING | | FALSE_POSITIVE, INSUFFICIENT_EVIDENCE, ESCALATED or REPORT_FILED
summary_text | STRING | null untrusted pii=SENSITIVE | Investigator notes; untrusted input
case_origin | STRING | | SYNTHETIC_HISTORY or SYNCED_FROM_CASE_SYSTEM
""", checks=[one_of("case_type", ALERT_REASONS), "closed_date >= opened_date", "disposition IN ('FALSE_POSITIVE','INSUFFICIENT_EVIDENCE','ESCALATED','REPORT_FILED')", "case_origin IN ('SYNTHETIC_HISTORY','SYNCED_FROM_CASE_SYSTEM')"], cluster=["primary_customer_id"], rows="50,000 (target)", source="investigation_case_history")

table("silver", "investigation_case_account", "cases", "one account involved in a past case", """
case_id | STRING | pk fk=silver.investigation_case_history.case_id | Case
account_id | STRING | pk fk=silver.account.account_id | Account
""", rows="about 80,000 (assumption)", source="investigation_case_account")

# Alerts raised in the past by a pretend OLDER monitoring system. gold.alert stays this platform's own detection output. See D-053.
table("silver", "alert_history", "alert_history", "one past alert from the older monitoring system", f"""
alert_history_id | STRING | pk | Opaque id
primary_customer_id | STRING | fk=silver.customer.customer_id | Main subject
primary_account_id | STRING | null fk=silver.account.account_id | Main account
alert_reason | STRING | | Why it was raised: {in_words(ALERT_REASONS)}
raised_date | DATE | | Raised
closed_date | DATE | | Closed
outcome | STRING | | CLOSED_NO_ACTION or ESCALATED_TO_CASE
case_id | STRING | null fk=silver.investigation_case_history.case_id | The past case it led to, when escalated
""", checks=[one_of("alert_reason", ALERT_REASONS), "outcome IN ('CLOSED_NO_ACTION','ESCALATED_TO_CASE')", "closed_date >= raised_date",
             "(outcome = 'ESCALATED_TO_CASE') = (case_id IS NOT NULL)"], cluster=["primary_customer_id"],
      rows="about 150,000 (3 per past case, assumption)", source="legacy_alert")

table("silver", "alert_history_transaction", "alert_history", "one payment behind a past alert", """
alert_history_id | STRING | pk fk=silver.alert_history.alert_history_id | Past alert
transaction_id | STRING | pk fk=silver.payment_transaction.transaction_id | Payment
""", rows="about 300,000 (assumption)", source="legacy_alert_transaction")

table("silver_restricted", "quarantine_record", "data_quality", "one rejected input row and why", """
quarantine_id | STRING | pk | Opaque id
feed_name | STRING | | Which feed
source_batch_id | STRING | fk=monitoring.ingest_batch.batch_id | Batch it arrived in
record_hash | STRING | | Fingerprint of the raw row
rule_id | STRING | | Which quality rule failed
reason | STRING | | Plain-language reason
raw_payload | STRING | pii=DIRECT untrusted | The raw row as received
quarantined_at | TIMESTAMP | | When
resolution_status | STRING | | OPEN, FIXED or DISCARDED
""", checks=["resolution_status IN ('OPEN','FIXED','DISCARDED')"], restricted=True, rows="depends on the bad records generated")

# ───────────────────────────── gold ─────────────────────────────
table("gold", "account_activity", "activity", "one side of one payment, seen from one of our accounts", """
transaction_id | STRING | pk fk=silver.payment_transaction.transaction_id | Payment
account_id | STRING | pk fk=silver.account.account_id | The account whose view this is
direction | STRING | pk | IN or OUT
event_ts | TIMESTAMP | | When, UTC
event_date | DATE | | Date
transaction_type | STRING | | Type
amount_usd | DECIMAL(18,2) | | Amount in US dollars
other_account_id | STRING | null fk=silver.account.account_id | Other side, if ours
other_counterparty_id | STRING | null fk=silver.counterparty.counterparty_id | Other side, if outside
other_country_code | STRING | null fk=silver.country.country_code | Other side's country
location_id | STRING | null fk=silver.location.location_id | Place
is_cash | BOOLEAN | | Cash movement
transaction_status | STRING | | COMPLETED, REVERSED or REJECTED, kept in step with Silver
is_reversal | BOOLEAN | | True when this payment undoes an earlier one
""", checks=["transaction_status IN ('COMPLETED','REVERSED','REJECTED')", "direction IN ('IN','OUT')", "amount_usd > 0"], cluster=["account_id", "event_date"], rows="up to 40,000,000 (two sides of 20,000,000)")

table("gold", "account_features_daily", "features", "behaviour of one account as of one day, for one feature version", """
account_id | STRING | pk fk=silver.account.account_id | Account
as_of_date | DATE | pk | Uses only activity up to and including this day
feature_set_version | STRING | pk | Which feature definitions
cash_in_count_7d | INT | | Cash deposits, 7 days
cash_in_usd_30d | DECIMAL(18,2) | | Cash deposited, 30 days
near_threshold_cash_count_90d | INT | | Cash deposits just under the reporting threshold, 90 days
distinct_cash_locations_30d | INT | | Places used for cash
distinct_cash_conductors_30d | INT | null | Different people who handed in cash; empty when not recorded
inflow_usd_30d | DECIMAL(18,2) | | Money in
outflow_usd_30d | DECIMAL(18,2) | | Money out
distinct_senders_30d | INT | | Different payers
distinct_recipients_30d | INT | | Different payees
median_pass_through_hours_30d | DOUBLE | null | Typical time money stays before leaving
cross_border_out_usd_30d | DECIMAL(18,2) | | Money sent abroad
inflow_vs_expected_ratio | DOUBLE | null | Actual against KYC-expected volume
window_complete | BOOLEAN | | False when the data does not cover the whole window
""", cluster=["account_id", "as_of_date"], rows="only active account-days (assumption: up to 40,000,000)")

table("gold", "customer_features_daily", "features", "behaviour of one customer across all their accounts, as of one day", """
customer_id | STRING | pk fk=silver.customer.customer_id | Customer
as_of_date | DATE | pk | Point in time
feature_set_version | STRING | pk | Feature definitions
active_account_count | INT | | Accounts with activity
near_threshold_cash_count_90d | INT | | Across all accounts
inflow_usd_30d | DECIMAL(18,2) | | Money in
outflow_usd_30d | DECIMAL(18,2) | | Money out
own_account_transfer_usd_30d | DECIMAL(18,2) | | Moved between their own accounts
shared_device_customer_count_30d | INT | | Other customers seen on the same devices
cash_vs_business_expected_ratio | DOUBLE | null | For businesses: cash against expectation
window_complete | BOOLEAN | | Whole window covered
""", cluster=["customer_id", "as_of_date"], rows="only active customer-days")

table("gold", "network_edge_daily", "network", "one link between two things on one day", """
edge_date | DATE | pk | Day
edge_type | STRING | pk | PAYMENT, SHARED_DEVICE, SHARED_ADDRESS, OWNERSHIP or WALLET_TRANSFER
source_node_type | STRING | pk | ACCOUNT, CUSTOMER, BUSINESS, COUNTERPARTY or WALLET
source_node_id | STRING | pk | Start of the link
target_node_type | STRING | pk | Same kinds
target_node_id | STRING | pk | End of the link
event_count | BIGINT | | How many events
total_amount_usd | DECIMAL(18,2) | null | Money moved, for payment links
""", checks=["edge_type IN ('PAYMENT','SHARED_DEVICE','SHARED_ADDRESS','OWNERSHIP','WALLET_TRANSFER')", "source_node_type IN ('ACCOUNT','CUSTOMER','BUSINESS','COUNTERPARTY','WALLET')", "target_node_type IN ('ACCOUNT','CUSTOMER','BUSINESS','COUNTERPARTY','WALLET')", "event_count > 0"], cluster=["source_node_id", "edge_date"], rows="up to about 25,000,000 (assumption)")

table("gold", "risk_score", "risk", "one explainable score for one transaction, account or customer at one time", """
score_id | STRING | pk | Id
subject_type | STRING | | TRANSACTION, ACCOUNT or CUSTOMER
subject_id | STRING | | Which one (checked by the pipeline, because the target table depends on subject_type)
as_of_ts | TIMESTAMP | | Point in time
score | INT | | 0 to 100
tier | STRING | | LOW, MEDIUM or HIGH
reasons | ARRAY<STRUCT<code:STRING,text:STRING,points:INT>> | | Why
scoring_version | STRING | | Rule or model version
inputs_complete | BOOLEAN | | False if any input was missing or cut off
incomplete_reasons | ARRAY<STRING> | | What was missing
run_id | STRING | fk=monitoring.pipeline_run.run_id | Run that produced it
""", checks=["score BETWEEN 0 AND 100", "tier IN ('LOW','MEDIUM','HIGH')", "subject_type IN ('TRANSACTION','ACCOUNT','CUSTOMER')", "inputs_complete OR size(incomplete_reasons) > 0"], unique=[["subject_type", "subject_id", "as_of_ts", "scoring_version"]], cluster=["subject_id", "as_of_ts"], rows="depends on scoring frequency")

table("gold", "typology_result", "detection", "one detector finding for one subject and time window", """
result_id | STRING | pk | Id
typology_code | STRING | fk=silver.typology_catalog.typology_code | Pattern the detector looks for
subject_type | STRING | | ACCOUNT, CUSTOMER, BUSINESS or NETWORK
subject_id | STRING | | Which one (checked by the pipeline)
window_start | DATE | | Start of the period examined
window_end | DATE | | End of the period examined
signal_strength | DECIMAL(5,2) | | 0 to 100
detector_id | STRING | | Detector
detector_version | STRING | | Version
explanation | STRING | | Plain-language reason
inputs_complete | BOOLEAN | | False if a search was cut off or a source was missing
incomplete_reasons | ARRAY<STRING> | | What was missing
run_id | STRING | fk=monitoring.pipeline_run.run_id | Run
created_ts | TIMESTAMP | | When
""", checks=["subject_type IN ('ACCOUNT','CUSTOMER','BUSINESS','NETWORK')", "window_end >= window_start", "signal_strength BETWEEN 0 AND 100", "inputs_complete OR size(incomplete_reasons) > 0"], unique=[["typology_code", "subject_type", "subject_id", "window_start", "window_end", "detector_version"]], rows="output of detection")

table("gold", "typology_evidence", "detection", "one record supporting one finding", """
result_id | STRING | pk fk=gold.typology_result.result_id | Finding
evidence_type | STRING | pk | TRANSACTION, SESSION, INVOICE, SHIPMENT, CRYPTO_EVENT or WATCHLIST
evidence_id | STRING | pk | The record (checked by the pipeline)
evidence_role | STRING | null | What part it plays
""", checks=["evidence_type IN ('TRANSACTION','SESSION','INVOICE','SHIPMENT','CRYPTO_EVENT','WATCHLIST')"], rows="several per finding")

table("gold", "screening_match", "watchlist", "one possible match against the made-up list", """
match_id | STRING | pk | Id
watchlist_entry_id | STRING | fk=silver.watchlist_entry.watchlist_entry_id | List entry
subject_type | STRING | | CUSTOMER, BUSINESS, COUNTERPARTY or WALLET
subject_id | STRING | | Which one (checked by the pipeline)
match_score | DECIMAL(5,2) | | How close
match_basis | STRING | | What matched
run_id | STRING | fk=monitoring.pipeline_run.run_id | Run
""", checks=["subject_type IN ('CUSTOMER','BUSINESS','COUNTERPARTY','WALLET')", "match_score BETWEEN 0 AND 100"], rows="output of screening")

table("gold", "alert", "alerts", "one detection fact sent to people; its working status lives in the case system", """
alert_id | STRING | pk | Id
alert_key | STRING | uq | Repeatable key from subject, typology, window and detector version; stops duplicates
typology_code | STRING | fk=silver.typology_catalog.typology_code | Main pattern
primary_customer_id | STRING | fk=silver.customer.customer_id | Main subject
primary_account_id | STRING | null fk=silver.account.account_id | Main account
window_start | DATE | | Start
window_end | DATE | | End
priority | INT | | 1 (highest) to 4
risk_score | INT | | Score when raised
priority_rule_version | STRING | | How priority was decided
inputs_complete | BOOLEAN | | Carried from the findings
incomplete_reasons | ARRAY<STRING> | | What was missing
run_id | STRING | fk=monitoring.pipeline_run.run_id | Run
created_ts | TIMESTAMP | | When raised
""", checks=["inputs_complete OR size(incomplete_reasons) > 0", "priority BETWEEN 1 AND 4", "risk_score BETWEEN 0 AND 100", "window_end >= window_start"], rows="output; capacity to be set in Phase 7")

table("gold", "alert_result", "alerts", "findings behind an alert (several can be merged into one)", """
alert_id | STRING | pk fk=gold.alert.alert_id | Alert
result_id | STRING | pk fk=gold.typology_result.result_id | Finding
""")

table("gold", "alert_transaction", "alerts", "payments behind an alert", """
alert_id | STRING | pk fk=gold.alert.alert_id | Alert
transaction_id | STRING | pk fk=silver.payment_transaction.transaction_id | Payment
""")

table("gold", "customer_risk_profile", "risk", "latest combined view of one customer on one day", """
customer_id | STRING | pk fk=silver.customer.customer_id | Customer
as_of_date | DATE | pk | Day
overall_risk_score | INT | | 0 to 100
overall_tier | STRING | | LOW, MEDIUM or HIGH
kyc_risk_rating | STRING | | From KYC at that date
behaviour_risk_score | INT | | From activity
alerts_last_90d | INT | | Alerts raised
inputs_complete | BOOLEAN | | False if anything was missing
incomplete_reasons | ARRAY<STRING> | | What was missing
run_id | STRING | fk=monitoring.pipeline_run.run_id | Run
""", checks=["inputs_complete OR size(incomplete_reasons) > 0", "overall_risk_score BETWEEN 0 AND 100", "overall_tier IN ('LOW','MEDIUM','HIGH')"], cluster=["customer_id"], rows="1,000,000 per kept snapshot day")

# ───────────────────────────── eval (ground truth) ─────────────────────────────
table("eval", "scenario", "ground_truth", "one planted pattern, illicit or an innocent look-alike", """
scenario_id | STRING | pk | Id
typology_code | STRING | fk=silver.typology_catalog.typology_code | Pattern it is, or resembles
is_illicit | BOOLEAN | | True for a laundering scenario; false for an innocent look-alike
variant | STRING | | Which way of doing it
difficulty | STRING | | EASY, MEDIUM or HARD
data_split | STRING | | DEVELOPMENT or HOLDOUT (holdout is not used to tune detectors)
start_date | DATE | | First activity
end_date | DATE | | Last activity
generator_version | STRING | | Generator code version
random_seed | BIGINT | | Seed that recreates it
""", checks=["data_split IN ('DEVELOPMENT','HOLDOUT')", "difficulty IN ('EASY','MEDIUM','HARD')", "end_date >= start_date"], restricted=True, rows="a setting (the share of planted patterns)")

table("eval", "scenario_entity", "ground_truth", "one entity's part in a scenario", f"""
scenario_id | STRING | pk fk=eval.scenario.scenario_id | Scenario
entity_type | STRING | pk | CUSTOMER, ACCOUNT, BUSINESS, COUNTERPARTY, DEVICE or WALLET
entity_id | STRING | pk | Which one
entity_role | STRING | pk | Part played: {in_words(ENTITY_ROLES)}
""", checks=["entity_type IN ('CUSTOMER','ACCOUNT','BUSINESS','COUNTERPARTY','DEVICE','WALLET')", one_of("entity_role", ENTITY_ROLES)], restricted=True)

table("eval", "scenario_record", "ground_truth", "one event that belongs to a scenario", """
scenario_id | STRING | pk fk=eval.scenario.scenario_id | Scenario
record_type | STRING | pk | TRANSACTION, SESSION, INVOICE, SHIPMENT or CRYPTO_EVENT
record_id | STRING | pk | Which one
step_role | STRING | null | Step in the pattern
""", checks=["record_type IN ('TRANSACTION','SESSION','INVOICE','SHIPMENT','CRYPTO_EVENT')"], restricted=True)

table("eval", "detection_metric", "ground_truth", "one measured quality number", """
eval_run_id | STRING | pk | Evaluation run
detector_version | STRING | pk | Detector or pipeline version
typology_code | STRING | pk fk=silver.typology_catalog.typology_code | Pattern
data_split | STRING | pk | DEVELOPMENT or HOLDOUT
unit_level | STRING | pk | SCENARIO, CUSTOMER, ACCOUNT or TRANSACTION
true_positives | BIGINT | | Correctly found
false_positives | BIGINT | | Flagged but innocent
false_negatives | BIGINT | | Missed
precision | DOUBLE | null | Share of flags that were right
recall | DOUBLE | null | Share of cases found
measured_at | TIMESTAMP | | When
""", checks=["data_split IN ('DEVELOPMENT','HOLDOUT')", "unit_level IN ('SCENARIO','CUSTOMER','ACCOUNT','TRANSACTION')", "precision IS NULL OR precision BETWEEN 0 AND 1", "recall IS NULL OR recall BETWEEN 0 AND 1"], restricted=True)

table("eval", "leakage_check", "ground_truth", "one test that data does not give away the answer", """
check_run_id | STRING | pk | Run
check_name | STRING | pk | Which test
feature_name | STRING | pk | Field or simple rule tested
metric_name | STRING | | What was measured
metric_value | DOUBLE | | Result
max_allowed | DOUBLE | | Limit
passed | BOOLEAN | | Within the limit
""", restricted=True)

# ───────────────────────────── monitoring ─────────────────────────────
table("monitoring", "ingest_batch", "monitoring", "one load of one feed", """
batch_id | STRING | pk | Id
feed_name | STRING | | Feed
source_system | STRING | | Origin
source_uri | STRING | | Folder or file location
rows_received | BIGINT | | Rows in the input
rows_loaded | BIGINT | | Rows stored in Bronze
rows_quarantined | BIGINT | | Rows rejected later in Silver
started_at | TIMESTAMP | | Start
finished_at | TIMESTAMP | null | End
batch_status | STRING | | RUNNING, SUCCEEDED or FAILED
""", checks=["rows_received >= 0", "rows_loaded >= 0", "batch_status IN ('RUNNING','SUCCEEDED','FAILED')"])

table("monitoring", "pipeline_run", "monitoring", "one run of one processing step", """
run_id | STRING | pk | Id
pipeline_name | STRING | | Step
layer | STRING | | GENERATION, BRONZE, SILVER, GOLD, DETECTION or ALERTING
code_version | STRING | | Git commit that ran
config_hash | STRING | | Fingerprint of the settings
started_at | TIMESTAMP | | Start
finished_at | TIMESTAMP | null | End
run_status | STRING | | RUNNING, SUCCEEDED, FAILED or PARTIAL
rows_in | BIGINT | null | Rows read
rows_out | BIGINT | null | Rows written
""", checks=["layer IN ('GENERATION','BRONZE','SILVER','GOLD','DETECTION','ALERTING')", "run_status IN ('RUNNING','SUCCEEDED','FAILED','PARTIAL')"])

table("monitoring", "data_quality_result", "monitoring", "one quality rule's result in one run", """
run_id | STRING | pk fk=monitoring.pipeline_run.run_id | Run
table_name | STRING | pk | Table checked
rule_id | STRING | pk | Rule
severity | STRING | | BLOCK or WARN
rows_checked | BIGINT | | Checked
rows_failed | BIGINT | | Failed
passed | BOOLEAN | | Result
""", checks=["severity IN ('BLOCK','WARN')", "rows_failed <= rows_checked"])

table("monitoring", "completeness_gap", "monitoring", "something a detector could not finish checking", """
run_id | STRING | pk fk=monitoring.pipeline_run.run_id | Run
detector_id | STRING | pk | Detector
gap_reason | STRING | pk | SOURCE_FAILED, HOP_LIMIT, NODE_LIMIT, ROW_LIMIT, DATA_WINDOW_SHORT or MISSING_REFERENCE
subjects_affected | BIGINT | | How many
""", checks=["gap_reason IN ('SOURCE_FAILED','HOP_LIMIT','NODE_LIMIT','ROW_LIMIT','DATA_WINDOW_SHORT','MISSING_REFERENCE')"])

table("monitoring", "latency_measure", "monitoring", "measured delay for one stage of one run", """
run_id | STRING | pk fk=monitoring.pipeline_run.run_id | Run
stage | STRING | pk | Stage
measured_from | STRING | pk | EVENT_TIME or INGEST_TIME
record_count | BIGINT | | Records measured
p50_seconds | DOUBLE | | Middle delay
p95_seconds | DOUBLE | | 95th percentile
max_seconds | DOUBLE | | Worst
""", checks=["measured_from IN ('EVENT_TIME','INGEST_TIME')"])

table("monitoring", "model_usage", "monitoring", "one language-model call", """
usage_id | STRING | pk | Id
run_id | STRING | null fk=monitoring.pipeline_run.run_id | Pipeline run, if any
case_ref | STRING | null | Case in the case system, if any
step_name | STRING | | Which agent or step
provider | STRING | | Provider
model | STRING | | Model
input_tokens | BIGINT | | Tokens sent
output_tokens | BIGINT | | Tokens returned
estimated_cost_usd | DECIMAL(12,6) | | Estimate from listed prices
duration_seconds | DOUBLE | | Time taken
called_at | TIMESTAMP | | When
""")

# ───────────────────────────── audit ─────────────────────────────
table("audit", "platform_event", "audit", "one thing that happened, never changed afterwards", """
event_id | STRING | pk | Id
stream_id | STRING | | The chain it belongs to (for example one alert)
sequence_number | BIGINT | | Position in the chain, from 1
event_type | STRING | | What happened
actor_id | STRING | | Who or what
actor_type | STRING | | PERSON, SERVICE or AGENT
occurred_at | TIMESTAMP | | When
details_json | STRING | | Facts, without personal data or secrets
previous_hash | STRING | | Fingerprint of the event before
event_hash | STRING | | Fingerprint of this event
""", checks=["sequence_number >= 1", "actor_type IN ('PERSON','SERVICE','AGENT')"], unique=[["stream_id", "sequence_number"]], append_only=True)

table("audit", "tool_access_log", "audit", "one tool request by a person or agent", """
access_id | STRING | pk | Id
requested_at | TIMESTAMP | | When
actor_id | STRING | | Who or what
tool_name | STRING | | Tool
case_ref | STRING | null | Case it served
parameters_json | STRING | | What was asked, without secrets
decision | STRING | | ALLOWED or DENIED
rows_returned | BIGINT | null | How much came back
""", checks=["decision IN ('ALLOWED','DENIED')"], append_only=True)

# ───────────────────────────── typology coverage ─────────────────────────────
# ───────────────────────────── DM2 additions (stage 6C; D-144) ─────────────────────────────
# DM1 (everything above) is frozen: nothing in it changes. DM2 is DM1 plus ONLY what is listed here. Every added column is
# optional (it may be empty), so data made under DM1 stays valid. A DM1 reader never sees any of this: build_model("DM1")
# is the default and returns exactly what it always returned (pinned by tests/test_platform_versions.py).
DATA_MODEL_VERSIONS = ("DM1", "DM2")
LIST_IDENTIFIER_TYPES = ("NATIONAL_ID", "COMPANY_REGISTRATION")  # the only kinds that can make an authoritative match (SBP-1)
ALIAS_KINDS = ("ALIAS", "SPELLING_VARIANT", "FORMER_NAME")
PRICE_PROVENANCE = ("SYNTHETIC_BASELINE", "SYNTHETIC_SHOCK")
TEMPLATE_SETS = ("DEVELOPMENT_TEMPLATE", "HELDOUT_TEMPLATE", "DEVELOPMENT_FAMILY", "HELDOUT_FAMILY")
LINK_ENTITY_TYPES = ("BUSINESS", "COUNTERPARTY", "DEVICE", "WALLET")  # never CUSTOMER or ACCOUNT: a customer is in one scenario only
DM2_EXTENSIONS: dict[str, dict] = {}  # 'schema.table' -> {"columns": [...], "checks": [...]} added to a DM1 table
DM2_TABLES: list[dict] = []  # tables that exist only in DM2
# The raw feed name of each new protected column (Silver keeps the token, Bronze holds the value as the feed sent it).
RAW_NAMES_DM2 = {"identifier_token": "identifier_value", "registration_id_token": "registration_identifier"}


def extend_dm1(full, columns, checks=()):
    """Add optional columns (and CHECK rules) to a DM1 table in DM2 only. Input: 'schema.table', column lines, rules. Raises ValueError on a bad line."""
    DM2_EXTENSIONS[full] = {"columns": _parse_columns(full, columns), "checks": list(checks)}


def table_dm2(schema, name, group, grain, columns, **options):
    """Register a table that exists only in DM2. Input: as table(). Raises ValueError on an unknown flag."""
    DM2_TABLES.append(_make_table(schema, name, group, grain, columns, **options))


extend_dm1("silver.watchlist_entry", """
identifier_type | STRING | null | NATIONAL_ID or COMPANY_REGISTRATION: the only kinds of identifier that can make an authoritative match (empty when the entry has none)
identifier_token | STRING | null pii=QUASI | Keyed token of the listed identifier (not readable); the feed sends it as identifier_value
alias_group_id | STRING | null | Entries for the same listed party share this id
program_code | STRING | null | Made-up sanctions program code
program_name | STRING | null | Made-up sanctions program name
""", checks=["identifier_type IS NULL OR " + one_of("identifier_type", LIST_IDENTIFIER_TYPES),
             "(identifier_type IS NULL) = (identifier_token IS NULL)", "(program_code IS NULL) = (program_name IS NULL)"])

extend_dm1("silver.business", """
registration_id_token | STRING | null pii=QUASI | Keyed token of the company registration number (not readable); the feed sends it as registration_identifier
""")

extend_dm1("eval.scenario_record", """
arrived_late | BOOLEAN | null | True when the bank recorded the event days after it happened (empty for events that are not payments)
late_days | INT | null | Days between the event and the bank's record of it (empty for events that are not payments)
""", checks=["late_days IS NULL OR late_days >= 0", "(arrived_late IS NULL) = (late_days IS NULL)"])

table_dm2("silver", "watchlist_alias", "watchlist", "one other name or spelling of a listed party", """
alias_id | STRING | pk | Opaque id
watchlist_entry_id | STRING | fk=silver.watchlist_entry.watchlist_entry_id | The list entry this name belongs to
alias_name | STRING | | Made-up other name or spelling of the listed party (never a real person or company)
alias_kind | STRING | | ALIAS, SPELLING_VARIANT or FORMER_NAME
""", checks=[one_of("alias_kind", ALIAS_KINDS)], unique=[("watchlist_entry_id", "alias_name")], rows="about 10,000 (assumption)",
           source="watchlist_alias")

table_dm2("silver", "commodity_price_history", "trade", "one price range of one goods type over a period", """
price_history_id | STRING | pk | Opaque id
hs_code | STRING | fk=silver.commodity.hs_code | Goods type the range is for
effective_from | DATE | | First day this price range applies
effective_to | DATE | null | Last day it applies; empty while it is the current range
currency_code | STRING | | Currency the prices are quoted in
price_low | DECIMAL(18,4) | | Low end of the normal range, in that currency
price_typical | DECIMAL(18,4) | | Typical price per unit, in that currency
price_high | DECIMAL(18,4) | | High end of the normal range, in that currency
source | STRING | | Made-up name of the price source
provenance | STRING | | SYNTHETIC_BASELINE (an ordinary range) or SYNTHETIC_SHOCK (a made-up market move)
""", checks=["price_low >= 0", "price_low <= price_typical AND price_typical <= price_high",
             "effective_to IS NULL OR effective_to >= effective_from", "length(currency_code) = 3", one_of("provenance", PRICE_PROVENANCE)],
           unique=[("hs_code", "effective_from")], rows="about 5,000 (assumption)", source="commodity_price_history")

table_dm2("eval", "scenario_template", "ground_truth", "which template or look-alike family a scenario was made from", """
scenario_id | STRING | pk fk=eval.scenario.scenario_id | Scenario
template_code | STRING | | Template or look-alike family it came from (for example T3 or L2)
template_set | STRING | | DEVELOPMENT_TEMPLATE, HELDOUT_TEMPLATE, DEVELOPMENT_FAMILY or HELDOUT_FAMILY
signature | STRING | | The template's signature (shape, speed, number of accounts, how it hides) as JSON text
unfinished | BOOLEAN | | True when the story was still running at the end of the data, so only its earlier part is there
""", checks=[one_of("template_set", TEMPLATE_SETS)], restricted=True)

table_dm2("eval", "scenario_link", "ground_truth", "one entity shared on purpose by two scenarios of different patterns", """
link_id | STRING | pk | Id
scenario_id | STRING | fk=eval.scenario.scenario_id | One scenario of the pair
linked_scenario_id | STRING | fk=eval.scenario.scenario_id | The other scenario of the pair
link_entity_type | STRING | | BUSINESS, COUNTERPARTY, DEVICE or WALLET: what the two share
link_entity_id | STRING | | Which one
""", checks=[one_of("link_entity_type", LINK_ENTITY_TYPES), "scenario_id <> linked_scenario_id"],
           unique=[("scenario_id", "linked_scenario_id", "link_entity_type", "link_entity_id")], restricted=True)

PIPELINE_RULES_DM2 = {
    "silver.watchlist_entry": ["identifier_token is made with the same key and method as customer_pii.national_id_token and business.registration_id_token, so equal identifiers give equal tokens; Silver keeps only the token (Bronze holds the value as the feed sent it)"],
    "silver.commodity_price_history": ["Price ranges of one goods type never overlap in time"],
    "eval.scenario_template": ["One row per scenario; never read by detection, Gold or any model input (D-045, D-145)"],
    "eval.scenario_link": ["The two scenarios differ in pattern and both exist; the shared entity exists; at most 10% of a dataset's scenarios take part in a link, counting both sides (D-147); never read by detection, Gold or any model input"],
}
DIAGRAMS_DM2 = [
    ("6. List aliases and commodity price history (DM2)", ["silver.watchlist_entry", "silver.watchlist_alias", "silver.commodity", "silver.commodity_price_history"]),
    ("7. Scenario templates and links (DM2, answer key only)", ["eval.scenario", "eval.scenario_template", "eval.scenario_link"]),
]

T = "silver.payment_transaction."
COVERAGE = [
    ("STRUCTURING", "Structuring and smurfing", "good", [T + "amount_usd", T + "location_id", T + "conductor_token", "silver.account_holder.customer_id", "gold.account_features_daily.distinct_cash_conductors_30d", "gold.customer_features_daily.near_threshold_cash_count_90d"], "Shops and market traders who deposit cash often, including amounts near the limit"),
    ("LAYERING", "Layering", "good for chains inside the data", [T + "originator_account_id", T + "beneficiary_account_id", T + "event_ts", "gold.network_edge_daily.edge_type"], "Salary, supplier and family transfer chains; moving one's own savings"),
    ("MONEY_MULE", "Money mule networks", "good", ["silver.digital_session.device_id", "silver.account.opened_date", "gold.account_features_daily.median_pass_through_hours_30d", "gold.customer_features_daily.shared_device_customer_count_30d"], "Families sharing a device; students who receive and quickly spend money"),
    ("FUNNEL_ACCOUNT", "Funnel accounts", "good", [T + "location_id", "gold.account_features_daily.distinct_senders_30d", "gold.account_features_daily.distinct_cash_locations_30d", "silver.location.region"], "Clubs, landlords and online sellers collecting many small payments"),
    ("SHELL_COMPANY", "Shell companies", "partial", ["silver.business.employee_count", "silver.business.registered_address_token", "silver.business.incorporation_date", "silver.business_ownership.owner_business_id"], "New start-ups and holding companies with few staff; shared office addresses"),
    ("TRADE_BASED", "Trade-based laundering", "partial: only invoiced trade", ["silver.trade_invoice.unit_price", "silver.commodity.reference_price_high_usd", "silver.shipment.shipped_quantity", T + "invoice_id"], "Real price swings, part shipments, instalment payments"),
    ("CASH_INTENSIVE", "Cash-intensive business laundering", "partial", ["silver.business.expected_monthly_cash_usd", "silver.business.industry_code", "gold.customer_features_daily.cash_vs_business_expected_ratio"], "Seasonal peaks and growing businesses"),
    ("CRYPTO_CYCLING", "Cryptocurrency conversion and cycling", "partial: only wallets the data knows", ["silver.crypto_event.event_type", "silver.crypto_event.linked_transaction_id", "silver.crypto_wallet.service_category", "silver.crypto_wallet.owner_customer_id"], "Frequent traders who move between exchanges and own wallets"),
    ("REAL_ESTATE", "Real estate integration", "limited: seen only through payments", ["silver.counterparty.category_code", T + "amount_usd", "silver.kyc_profile.declared_annual_income_usd", "silver.kyc_profile.source_of_funds"], "Genuine house purchases funded by savings, family or a sale"),
    ("LUXURY_ASSET", "Luxury asset integration", "limited: seen only through payments", ["silver.counterparty.category_code", T + "amount_usd", "silver.kyc_profile.expected_monthly_volume_usd"], "Wealthy customers buying cars, jewellery or art"),
    ("HAWALA", "Hawala and informal value transfer", "limited: the informal transfer itself is invisible", ["silver.counterparty.counterparty_type", "gold.account_features_daily.distinct_recipients_30d", "gold.account_features_daily.cash_in_usd_30d", "gold.network_edge_daily.total_amount_usd"], "Community savings groups and ordinary remittance businesses"),
    ("SANCTIONS_EVASION", "Sanctions evasion", "partial: against a made-up list only", ["silver.watchlist_entry.listed_name", "gold.screening_match.match_score", "silver.business_ownership.owner_business_id", "silver.country.jurisdiction_risk"], "Common names that look like a listed name; lawful trade with higher-risk countries"),
]

REQUIRED = {  # the owner's Step 1 list -> the tables that satisfy it
    "Customers and KYC": ["silver.customer", "silver_restricted.customer_pii", "silver.kyc_profile"],
    "Accounts": ["silver.account", "silver.account_holder"],
    "Transactions": ["silver.payment_transaction", "gold.account_activity"],
    "Counterparties": ["silver.counterparty", "silver_restricted.counterparty_pii"],
    "Businesses": ["silver.business", "silver.business_ownership"],
    "Devices and IP addresses": ["silver.device", "silver.ip_address", "silver.digital_session"],
    "Locations and branches": ["silver.location", "silver.country"],
    "FX rates": ["silver.fx_rate"],
    "Trade invoices and shipments": ["silver.trade_invoice", "silver.shipment", "silver.commodity"],
    "Crypto wallets and events": ["silver.crypto_wallet", "silver.crypto_event"],
    "Alerts": ["silver.alert_history", "silver.alert_history_transaction", "gold.alert", "gold.alert_result", "gold.alert_transaction"],
    "Historical investigation cases": ["silver.investigation_case_history", "silver.investigation_case_account"],
    "Ground-truth evaluation labels": ["eval.scenario", "eval.scenario_entity", "eval.scenario_record"],
}


# ───────────────────────────── rules that span rows or tables ─────────────────────────────
# A CHECK sees one row only, so these are tests the Silver and Gold pipelines must run. See D-043.
GLOBAL_PIPELINE_RULES = [
    "Every primary key and every unique column is unique across the WHOLE table, not only within the dates being loaded.",
    "Every foreign key value exists in the table it points to; a row whose parent has not arrived is retried, then quarantined.",
    "Session time zone is UTC wherever a date is derived from a time.",
]
PIPELINE_RULES = {
    "silver.customer": ["Every customer has exactly one customer_pii row and at least one kyc_profile row.", "Every INDIVIDUAL customer has a date_of_birth."],
    "silver.kyc_profile": ["Exactly one current version per customer.", "Version periods of one customer do not overlap."],
    "silver.account": ["Every account has at least one holder."],
    "silver.account_holder": ["Exactly one PRIMARY holder per account at any time.", "Periods for the same account, customer and role do not overlap."],
    "silver.business_ownership": ["Current OWNER percentages of one business total at most 100."],
    "silver.alert_history": ["Linked payments are dated before raised_date and involve one of the customer's accounts."],
    "silver.fx_rate": ["A rate exists for every day and currency used by a payment, including USD to USD with rate 1."],
    "silver.payment_transaction": [
        "A rate exists in fx_rate for (fx_rate_date, currency_code, 'USD'), and amount_usd equals amount times that rate within rounding.",
        "No payment before an account's opening date or after its closing date.",
        "A reversal points to an earlier payment with the same amount and currency.",
        "transaction_id is unique across all dates: a merge limited to changed dates must not create a second copy."],
    "gold.account_activity": [
        "One row for each side of every Silver payment that is one of our accounts; row counts reconcile with Silver.",
        "Totals and features count only COMPLETED rows that are not reversals; a payment later marked REVERSED stops counting and the affected days are recalculated."],
    "gold.account_features_daily": [
        "A row is produced for every (account, as_of_date) that detection evaluates, including days without activity; an older row is NEVER carried forward, because its time windows would be out of date.",
        "Uses only data up to and including as_of_date.",
        "A late or reversed payment dated D recalculates every as_of_date from D to D plus the longest window (90 days)."],
    "gold.customer_features_daily": ["The same three rules as account_features_daily."],
    "gold.risk_score": ["subject_id exists in the table named by subject_type."],
    "gold.typology_result": ["subject_id exists in the table named by subject_type."],
    "gold.typology_evidence": ["evidence_id exists in the table named by evidence_type."],
    "gold.screening_match": ["subject_id exists in the table named by subject_type."],
    "gold.network_edge_daily": ["Both node ids exist in the tables named by their node types."],
    "gold.alert": ["Every alert has at least one row in alert_result."],
    "eval.scenario_entity": ["entity_id exists in the table named by entity_type."],
    "eval.scenario_record": ["record_id exists in the table named by record_type."],
}

# ───────────────────────────── what each Bronze feed delivers ─────────────────────────────
# Silver columns the pipeline computes: a source feed does not send them.
DERIVED_COLUMNS = {
    "silver.payment_transaction": {"event_date", "amount_usd", "fx_rate_date"},
    "silver.digital_session": {"session_date"},
    "silver.crypto_event": {"event_date"},
    "silver.kyc_profile": {"is_current"},
    "silver.customer": {"address_token"},
    "silver.investigation_case_history": {"case_origin"},
}
# Protected Silver columns and the raw value the feed sends instead (Bronze is restricted; Silver makes the token).
RAW_NAMES = {
    "national_id_token": "national_id", "email_token": "email", "phone_token": "phone_number",
    "registered_address_token": "registered_address", "ip_token": "ip_address_text", "conductor_token": "conductor_id_number",
    "bank_identifier_token": "bank_identifier", "chain_tx_token": "chain_tx_hash", "wallet_address_token": "wallet_address",
}
RAW_NAMES_BY_TABLE = {("silver.crypto_wallet", "address_token"): "wallet_address"}
# Columns whose allowed values are deliberately open for now (none since D-055).
OPEN_LISTS: set[str] = set()
NOT_VALUE_WORDS = {"UTC", "KYC", "RAG", "ATM", "ACH", "PK", "FK", "USD", "AUC", "VPN", "IP", "NEVER", "ARE", "NOT"}

DIAGRAMS = [
    ("1. Customers, businesses and accounts", ["silver.customer", "silver_restricted.customer_pii", "silver.kyc_profile", "silver.business", "silver.business_ownership", "silver.account", "silver.account_holder", "silver.location", "silver.country"]),
    ("2. Payments, counterparties, devices and FX", ["silver.payment_transaction", "silver.account", "silver.counterparty", "silver_restricted.counterparty_pii", "silver.digital_session", "silver.device", "silver.ip_address", "silver.location", "silver.fx_rate", "gold.account_activity"]),
    ("3. Trade, crypto, screening, past cases and past alerts", ["silver.alert_history", "silver.alert_history_transaction", "silver.trade_invoice", "silver.shipment", "silver.commodity", "silver.payment_transaction", "silver.business", "silver.crypto_wallet", "silver.crypto_event", "silver.watchlist_entry", "gold.screening_match", "silver.investigation_case_history", "silver.investigation_case_account", "silver.customer", "silver.account"]),
    ("4. Features, findings, risk and alerts (Gold)", ["silver.customer", "silver.account", "silver.payment_transaction", "silver.typology_catalog", "gold.account_features_daily", "gold.customer_features_daily", "gold.risk_score", "gold.typology_result", "gold.typology_evidence", "gold.alert", "gold.alert_result", "gold.alert_transaction", "gold.customer_risk_profile", "monitoring.pipeline_run"]),
    ("5. Ground truth, monitoring and audit", ["eval.scenario", "eval.scenario_entity", "eval.scenario_record", "eval.detection_metric", "eval.leakage_check", "silver.typology_catalog", "monitoring.ingest_batch", "monitoring.pipeline_run", "monitoring.data_quality_result", "monitoring.completeness_gap", "monitoring.latency_measure", "monitoring.model_usage", "silver_restricted.quarantine_record", "audit.platform_event", "audit.tool_access_log", "gold.network_edge_daily"]),
]
LINEAGE_BRONZE = [("_batch_id", "STRING", "Load this row arrived in"), ("_source_system", "STRING", "Origin"), ("_source_file", "STRING", "File or object it came from"),
                  ("_ingested_at", "TIMESTAMP", "When it was loaded, UTC"), ("_record_hash", "STRING", "Fingerprint of the raw row"), ("_rescued_data", "STRING", "Values or columns that did not fit, kept as text (empty when all fit)")]
LINEAGE_SILVER = [("_batch_id", "STRING", "Bronze batch the row came from"), ("_loaded_at", "TIMESTAMP", "When Silver wrote it")]
SCHEMAS = ("silver", "silver_restricted", "gold", "eval", "monitoring", "audit")


def full_name(table_dict: dict) -> str:
    """Input: a table definition. Output: 'schema.name'."""
    return f"{table_dict['schema']}.{table_dict['name']}"


def bronze_feeds(tables: list[dict], raw_names: dict | None = None) -> dict[str, list[str]]:
    """Input: table definitions and (for DM2) the raw-name map to use. Output: feed name -> the raw column names that feed must deliver (all stored as text)."""
    names = RAW_NAMES if raw_names is None else raw_names
    feeds: dict[str, list[str]] = {}
    for t in tables:
        if not t["source_feed"]:
            continue
        columns = feeds.setdefault(t["source_feed"], [])
        for c in t["columns"]:
            if c["name"] in DERIVED_COLUMNS.get(full_name(t), set()):
                continue
            raw = RAW_NAMES_BY_TABLE.get((full_name(t), c["name"]), names.get(c["name"], c["name"]))
            if raw not in columns:
                columns.append(raw)
    return dict(sorted(feeds.items()))


def _apply_dm2(tables: list[dict]) -> list[dict]:
    """Input: copies of the DM1 tables. Output: the DM2 tables: DM1's columns and rules first and unchanged, then only what DM2 adds."""
    by_name = {full_name(t): t for t in tables}
    for full, extra in DM2_EXTENSIONS.items():
        base = by_name[full]
        base["columns"] = base["columns"] + copy.deepcopy(extra["columns"])
        base["checks"] = base["checks"] + list(extra["checks"])
    added = copy.deepcopy(DM2_TABLES)
    for t in added:
        if full_name(t) in by_name:
            raise ValueError(f"DM2 table {full_name(t)} already exists in DM1")
    return tables + added


def build_model(version: str = "DM1") -> dict:
    """Input: the data model version, DM1 (the default, frozen) or DM2. Output: the whole design as plain data (a fresh copy each call, safe to change in tests). Raises ValueError for another version."""
    if version not in DATA_MODEL_VERSIONS:
        raise ValueError(f"unknown data model version {version!r}; choose one of {DATA_MODEL_VERSIONS}")
    tables = copy.deepcopy(TABLES)
    raw_names = RAW_NAMES
    if version == "DM2":
        tables = _apply_dm2(tables)
        raw_names = {**RAW_NAMES, **RAW_NAMES_DM2}
    for t in tables:
        t["pipeline_rules"] = PIPELINE_RULES.get(full_name(t), []) + (PIPELINE_RULES_DM2.get(full_name(t), []) if version == "DM2" else [])
    model = {
        "status": "DESIGN ONLY - nothing has been created", "phase": 1, "version": "0.3",
        "global_pipeline_rules": GLOBAL_PIPELINE_RULES,
        "bronze": {"rule": "every source column as STRING, plus metadata columns", "metadata_columns": [m[0] for m in LINEAGE_BRONZE],
                   "feeds": {f"bronze.{feed}_raw": cols for feed, cols in bronze_feeds(tables, raw_names).items()}},
        "silver_lineage_columns": [m[0] for m in LINEAGE_SILVER], "tables": tables,
        "typology_coverage": [{"code": c, "name": n, "visibility": v, "needs": needs, "innocent_look_alikes": look} for c, n, v, needs, look in COVERAGE],
        "required_entities": REQUIRED,
    }
    if version == "DM2":
        model["data_model_version"] = "DM2"
    return model


def check_model(model: dict) -> list[str]:
    """Input: a model from build_model. Output: every design error found (empty list means the checks pass).

    These checks prove internal consistency only. They do not prove the design works on Databricks.
    """
    tables = model["tables"]
    by_name = {full_name(t): t for t in tables}
    errors: list[str] = []
    if len(by_name) != len(tables):
        errors.append("duplicate table names")
    for full, t in by_name.items():
        names = [c["name"] for c in t["columns"]]
        if len(set(names)) != len(names):
            errors.append(f"{full}: duplicate column")
        if not any(c["pk"] for c in t["columns"]):
            errors.append(f"{full}: no primary key")
        for c in t["columns"]:
            where = f"{full}.{c['name']}"
            if c["pk"] and c["nullable"]:
                errors.append(f"{where}: primary key may not be nullable")
            if c["fk"]:
                errors.extend(_check_foreign_key(by_name, t, c, where))
            if c["pii"] == "DIRECT" and t["schema"] != "silver_restricted":
                errors.append(f"{where}: direct personal data outside silver_restricted")
            if t["restricted"] and t["schema"] not in ("silver_restricted", "eval"):
                errors.append(f"{full}: restricted table in a schema that others can be granted")
            if t["schema"] != "eval" and re.search(r"ground_truth|label|is_illicit|is_suspicious|scenario", c["name"]):
                errors.append(f"{where}: answer-like column outside eval")
            if _lists_values_without_rule(t, c) and where not in OPEN_LISTS:
                errors.append(f"{where}: lists allowed values but has no CHECK rule")
        if "inputs_complete" in names and not any("inputs_complete" in r and "incomplete_reasons" in r for r in t["checks"]):
            errors.append(f"{full}: inputs_complete can be False without a stated reason")
        for key in t["cluster_by"] + [x for u in t["unique"] for x in u]:
            if key not in names:
                errors.append(f"{full}: unknown column {key} in cluster/unique")
        if len(t["cluster_by"]) > 3:
            errors.append(f"{full}: more than 3 clustering columns")
        for rule in t["checks"]:
            if rule.count("(") != rule.count(")") or rule.count("'") % 2:
                errors.append(f"{full}: unbalanced check: {rule}")
            for c in t["columns"]:
                if c["nullable"] and re.search(rf"\b{c['name']}\b", rule) and f"{c['name']} IS" not in rule:
                    errors.append(f"{full}: CHECK on optional column {c['name']} does not say what happens when it is empty")
    for full in PIPELINE_RULES:
        if full not in by_name:
            errors.append(f"pipeline rule for unknown table {full}")
    for item, needed in model["required_entities"].items():
        errors.extend(f"required entity '{item}' is missing {n}" for n in needed if n not in by_name)
    if len(model["typology_coverage"]) != 12:
        errors.append("typology coverage must list 12 typologies")
    for entry in model["typology_coverage"]:
        for ref in entry["needs"]:
            table_name, column = ref.rsplit(".", 1)
            if table_name not in by_name or column not in [c["name"] for c in by_name[table_name]["columns"]]:
                errors.append(f"coverage {entry['code']}: {ref} does not exist")
    return errors


def _check_foreign_key(by_name: dict, t: dict, c: dict, where: str) -> list[str]:
    """Input: tables by name, one table and one of its linking columns. Output: errors about that link."""
    target_table, target_col = c["fk"].rsplit(".", 1)
    target = by_name.get(target_table)
    if target is None:
        return [f"{where}: unknown table {target_table}"]
    errors = []
    keys = [x for x in target["columns"] if x["pk"]]
    if [x["name"] for x in keys] != [target_col]:
        errors.append(f"{where}: {c['fk']} is not the single primary key of {target_table}")
    elif keys[0]["type"] != c["type"]:
        errors.append(f"{where}: type {c['type']} differs from {c['fk']} {keys[0]['type']}")
    if target_table.startswith("eval.") and t["schema"] != "eval":
        errors.append(f"{where}: a non-eval table links INTO the ground truth")
    return errors


def _lists_values_without_rule(t: dict, c: dict) -> bool:
    """Input: a table and column. Output: True if the description names allowed values that no CHECK enforces."""
    if c["type"] != "STRING":
        return False
    values = [v for v in re.findall(r"\b[A-Z][A-Z_]{1,}\b", c["description"]) if v not in NOT_VALUE_WORDS]
    if len(values) < 2 or not re.search(r"\bor\b", c["description"]):
        return False
    return not any(re.search(rf"\b{c['name']}\b[^;]*?(IN \(|=|<>)", rule) for rule in t["checks"])


def render_dictionary(model: dict) -> str:
    """Input: the model. Output: the data dictionary as Markdown."""
    tables = model["tables"]
    counts = {s: sum(1 for t in tables if t["schema"] == s) for s in SCHEMAS}
    columns_total = sum(len(t["columns"]) for t in tables)
    fk_total = sum(1 for t in tables for c in t["columns"] if c["fk"])
    checks_total = sum(len(t["checks"]) for t in tables)
    feeds = model["bronze"]["feeds"]
    out = ["# DATA_DICTIONARY.md - every table and column (DESIGN ONLY)", "",
           f"**Nothing here has been created.** Generated by `model_spec.py` (version {model['version']}). Do not edit by hand. Types are Databricks SQL types.",
           "", "How to read it: **PK** = primary key, the column(s) that identify one row. **FK** = foreign key, a value that must match a key in another table. **Required** = may not be empty.",
           "Databricks records PK, FK and unique rules but **does not enforce** them; the pipeline must test them. `NOT NULL` and CHECK rules are enforced.",
           "**Personal data:** DIRECT identifies a person; QUASI can help identify one; SENSITIVE needs extra care. **Untrusted** = free text that must never be treated as an instruction to a model.",
           "", f"**Totals:** {len(tables)} tables (" + ", ".join(f"{s} {counts[s]}" for s in SCHEMAS) + f"), {columns_total} columns, {fk_total} foreign keys, {checks_total} CHECK rules, plus {len(feeds)} Bronze tables.",
           "", "## Rules every table follows (tested by the pipeline, not by the database)"]
    out += [f"- {r}" for r in model["global_pipeline_rules"]]
    out += ["", "## Bronze (one table per feed)", "Each Bronze table holds the feed's columns **as text (STRING)**, exactly as received, plus:", "", "| Column | Type | Meaning |", "|---|---|---|"]
    out += [f"| {n} | {ty} | {d} |" for n, ty, d in LINEAGE_BRONZE]
    out += ["", "**Feed contract** (the Phase 2 generator must deliver these columns; raw personal values are tokenized later, in Silver):", "", "| Bronze table | Source columns |", "|---|---|"]
    out += [f"| `{name}` | {', '.join(cols)} |" for name, cols in feeds.items()]
    out += ["", "Every Silver table also has these lineage columns (not repeated below):", "", "| Column | Type | Meaning |", "|---|---|---|"]
    out += [f"| {n} | {ty} | {d} |" for n, ty, d in LINEAGE_SILVER]
    for schema in SCHEMAS:
        out += ["", f"## Schema `{schema}`"]
        for t in [x for x in tables if x["schema"] == schema]:
            out += _render_table(t)
    return "\n".join(out) + "\n"


def _render_table(t: dict) -> list[str]:
    """Input: one table definition. Output: its Markdown lines."""
    flags = [f for f, on in (("RESTRICTED ACCESS", t["restricted"]), ("APPEND-ONLY", t["append_only"])) if on]
    out = ["", f"### {full_name(t)}" + (f" ({', '.join(flags)})" if flags else ""), f"One row = {t['grain']}."]
    extra = []
    if t["rows_at_full_scale"]:
        extra.append(f"Rows at full scale: {t['rows_at_full_scale']}.")
    if t["cluster_by"]:
        extra.append("Clustering: " + ", ".join(t["cluster_by"]) + ".")
    if t["unique"]:
        extra.append("Also unique: " + "; ".join("(" + ", ".join(u) + ")" for u in t["unique"]) + ".")
    if extra:
        out.append(" ".join(extra))
    out += ["", "| Column | Type | Required | Key | Personal data | Meaning |", "|---|---|---|---|---|---|"]
    for c in t["columns"]:
        key = "; ".join(x for x in ("PK" if c["pk"] else "", f"FK to {c['fk']}" if c["fk"] else "", "unique" if c["unique"] else "") if x)
        mark = " ".join(x for x in (c["pii"] or "", "(untrusted)" if c["untrusted"] else "") if x)
        out.append(f"| {c['name']} | `{c['type']}` | {'no' if c['nullable'] else 'yes'} | {key} | {mark} | {c['description']} |")
    if t["checks"]:
        out += ["", "CHECK rules: " + "; ".join(f"`{x}`" for x in t["checks"])]
    if t["pipeline_rules"]:
        out += ["", "Pipeline rules (span rows or tables):"] + [f"- {r}" for r in t["pipeline_rules"]]
    return out


def _entity(full: str) -> str:
    """Input: 'schema.name'. Output: the box name used in ER diagrams."""
    schema, name = full.split(".")
    return (name if schema in ("silver", "silver_restricted") else f"{schema}_{name}").upper()


def _mermaid_type(type_name: str) -> str:
    """Input: a SQL type. Output: the single word Mermaid accepts."""
    return re.sub(r"[^A-Za-z0-9_]", "", type_name.split("(")[0].split("<")[0]).lower()


def _er_block(by_name: dict, boxes: list[str], links: list[tuple[str, dict]]) -> list[str]:
    """Input: tables, the boxes to draw and (child table, column) links. Output: one Mermaid erDiagram block."""
    out = ["```mermaid", "erDiagram"]
    for child, c in links:
        parent = c["fk"].rsplit(".", 1)[0]
        left = "|o" if c["nullable"] else "||"
        out.append(f"    {_entity(parent)} {left}--o{{ {_entity(child)} : \"{c['name']}\"")
    for full in boxes:
        out.append(f"    {_entity(full)} {{")
        for c in by_name[full]["columns"]:
            if c["pk"] or c["fk"]:
                keys = ", ".join(x for x, on in (("PK", c["pk"]), ("FK", bool(c["fk"]))) if on)
                out.append(f"        {_mermaid_type(c['type'])} {c['name']} {keys}")
        out.append("    }")
    out.append("```")
    return out


def render_er(model: dict) -> str:
    """Input: the model. Output: ER diagrams in Markdown. Every foreign key is drawn at least once."""
    by_name = {full_name(t): t for t in model["tables"]}
    out = ["# ER_DIAGRAMS.md - entity relationship diagrams (DESIGN ONLY)", "",
           "Generated by `model_spec.py`. Do not edit by hand. An ER diagram shows tables and how they link. It is split into pictures to stay readable, and each box lists only its key columns; all columns are in DATA_DICTIONARY.md.",
           "Reading a line: `||--o{` means one row on the left has zero or many on the right. `|o--o{` means the link is optional. Names without a prefix are Silver tables (including the three in silver_restricted).",
           "Links that go to different tables depending on a type column (subject, evidence, network node and eval member ids) cannot be drawn as fixed links; the pipeline rules in the dictionary cover them. The exchange-rate lookup uses three columns and is not drawn."]
    drawn: set[tuple[str, str]] = set()
    shown: set[str] = set()
    diagrams = DIAGRAMS + (DIAGRAMS_DM2 if model.get("data_model_version") == "DM2" else [])
    for title, members in diagrams:
        links = [(full, c) for full in members for c in by_name[full]["columns"] if c["fk"] and c["fk"].rsplit(".", 1)[0] in members]
        drawn.update((child, c["name"]) for child, c in links)
        shown.update(members)
        out += ["", f"## {title}", ""] + _er_block(by_name, members, links)
    rest = [(full, c) for full, t in by_name.items() for c in t["columns"] if c["fk"] and (full, c["name"]) not in drawn]
    if rest:
        boxes = sorted({full for full, _ in rest} | {c["fk"].rsplit(".", 1)[0] for _, c in rest})
        shown.update(boxes)
        out += ["", f"## {len(diagrams) + 1}. Links between the areas above", ""] + _er_block(by_name, boxes, rest)
    missing = sorted(set(by_name) - shown)
    if missing:
        raise ValueError(f"tables not in any diagram: {missing}")
    return "\n".join(out) + "\n"


def render_json(model: dict) -> str:
    """Input: the model. Output: the machine-readable JSON text."""
    return json.dumps(model, indent=1) + "\n"


def outputs(model: dict) -> dict[str, str]:
    """Input: the DM1 model. Output: file name -> file text for every generated DM1 file."""
    return {"data_model.json": render_json(model), "DATA_DICTIONARY.md": render_dictionary(model), "ER_DIAGRAMS.md": render_er(model)}


def _size(model: dict) -> tuple[int, int, int]:
    """Input: a model. Output: its number of tables, columns and Bronze feeds."""
    return len(model["tables"]), sum(len(t["columns"]) for t in model["tables"]), len(model["bronze"]["feeds"])


def render_dm2_additions(base: dict, extended: dict) -> str:
    """Input: the DM1 and the DM2 model. Output: Markdown that lists exactly what DM2 adds to DM1 and nothing else."""
    by_base = {full_name(t): t for t in base["tables"]}
    by_ext = {full_name(t): t for t in extended["tables"]}
    new_tables = [t for full, t in by_ext.items() if full not in by_base]
    out = ["# DM2_ADDITIONS.md - what data model DM2 adds to DM1 (DESIGN ONLY)", "",
           "Generated by `model_spec.py`. Do not edit by hand. DM1 (DATA_DICTIONARY.md, ER_DIAGRAMS.md, data_model.json) is frozen and unchanged; DM2 is DM1 **plus only what is listed here** (stage 6C, D-144). Every added column is optional, so data made under DM1 stays valid. Nothing here has been created in any database.",
           "", "**Totals:** DM1 has {} tables, {} columns and {} Bronze feeds; DM2 has {} tables, {} columns and {} Bronze feeds.".format(*_size(base), *_size(extended)),
           "", "## Columns added to existing tables (all optional; appended after DM1's columns)", "",
           "| Table | Column | Type | Required | Personal data | Meaning |", "|---|---|---|---|---|---|"]
    for full, t in by_ext.items():
        if full in by_base:
            for c in t["columns"][len(by_base[full]["columns"]):]:
                out.append(f"| {full} | {c['name']} | `{c['type']}` | {'no' if c['nullable'] else 'yes'} | {c['pii'] or ''} | {c['description']} |")
    out += ["", "## CHECK rules added to existing tables", ""]
    for full, t in by_ext.items():
        if full in by_base and len(t["checks"]) > len(by_base[full]["checks"]):
            out.append(f"- `{full}`: " + "; ".join(f"`{x}`" for x in t["checks"][len(by_base[full]["checks"]):]))
    out += ["", "## New tables"]
    for t in new_tables:
        out += _render_table(t)
    out += ["", "## Bronze feed changes", "", "| Feed | Change |", "|---|---|"]
    for feed, cols in extended["bronze"]["feeds"].items():
        old = base["bronze"]["feeds"].get(feed)
        if old is None:
            out.append(f"| `{feed}` | new feed: {', '.join(cols)} |")
        elif cols != old:
            out.append(f"| `{feed}` | adds {', '.join(cols[len(old):])} after the DM1 columns |")
    out += ["", "A feed that is not listed is unchanged. The raw value of a protected identifier is sent in the feed column named above; Silver keeps only its token.",
            "", "## What DM2 does not change", "",
            "No DM1 table loses, renames or retypes a column; no DM1 CHECK rule changes; no DM1 table is dropped. The default data model stays DM1."]
    by_name = by_ext
    for title, members in DIAGRAMS_DM2:
        links = [(full, c) for full in members for c in by_name[full]["columns"] if c["fk"] and c["fk"].rsplit(".", 1)[0] in members]
        out += ["", f"## Picture {title}", ""] + _er_block(by_name, members, links)
    return "\n".join(out) + "\n"


def outputs_dm2(base: dict, extended: dict) -> dict[str, str]:
    """Input: the DM1 and the DM2 model. Output: file name -> file text for every generated DM2 file."""
    return {"DM2_ADDITIONS.md": render_dm2_additions(base, extended)}


def main() -> int:
    """Check the design and rewrite the generated files. Returns 1 (and writes nothing) if a check fails."""
    model = build_model()
    extended = build_model("DM2")
    errors = check_model(model) + [f"DM2: {e}" for e in check_model(extended)]
    if errors:
        sys.stdout.write("\n".join(errors) + f"\n{len(errors)} design error(s); nothing written\n")
        return 1
    folder = pathlib.Path(__file__).resolve().parent
    for name, text in {**outputs(model), **outputs_dm2(model, extended)}.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    tables = model["tables"]
    sys.stdout.write(f"OK: {len(tables)} tables, {sum(len(t['columns']) for t in tables)} columns, "
                     f"{sum(1 for t in tables for c in t['columns'] if c['fk'])} foreign keys, "
                     f"{sum(len(t['checks']) for t in tables)} CHECK rules, {len(model['bronze']['feeds'])} bronze feeds\n"
                     f"DM2 adds {len(extended['tables']) - len(tables)} tables and "
                     f"{sum(len(t['columns']) for t in extended['tables']) - sum(len(t['columns']) for t in tables)} columns "
                     f"(of which {sum(len(t['columns']) for t in extended['tables'] if full_name(t) not in {full_name(x) for x in tables})} are in new tables)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
