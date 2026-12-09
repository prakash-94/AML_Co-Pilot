"""The second calculator for the stage 5B tables: the same values worked out again in plain Python.

Like reference.py it shares no calculation with the SQL, only the definitions (the constants) and
the list of Silver tables Gold may read. It recalculates a sample of the profiles, payment signs and
pattern values on all their month ends, and the whole of the alert and case numbers. See D-109.
"""

import hashlib
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from aml_platform.gold import (
    ASSET_CATEGORIES,
    DORMANT_DAYS,
    LONGEST_WINDOW,
    NEAR_THRESHOLD_LOW,
    OVERPAY_TOLERANCE,
    OWNING_ROLES,
    RAPID_HOURS,
    REPORTING_THRESHOLD,
    Places,
)
from aml_platform.gold.reference import (
    CASH,
    SAMPLE,
    Side,
    World,
    _read,
    as_day,
    cents,
    compare,
    grouped,
    in_force,
    listed,
)
from aml_platform.quality.checks import Result

YEAR = 365.0
# For each sampled table, columns where a value above zero is rare: a few such subjects are added,
# so the sample is not all zeros.
RARE = {
    "account_profile": ("alerts_to_date", "cases_to_date"),
    "customer_profile": ("alerts_open", "reports_filed_to_date", "kyc_changes_90d"),
    "counterparty_profile": ("alerted_payments_to_date", "two_way_accounts_90d"),
    "business_profile": ("businesses_sharing_owner", "high_risk_owner_businesses", "same_address_businesses"),
    "typology_indicator": (
        "invoices_overpaid_90d", "invoices_priced_above_range_90d", "crypto_to_mixing_usd_90d",
        "real_estate_out_usd_90d", "money_service_out_usd_30d",
    ),
}
EXTRA = 3
SUBJECT = {
    "account_profile": "account_id",
    "customer_profile": "customer_id",
    "counterparty_profile": "counterparty_id",
    "business_profile": "business_id",
    "typology_indicator": "customer_id",
}


def amount(value) -> float | None:
    """Input: a stored number or None. Output: it as a float."""
    return None if value is None else float(value)


def divided(top, bottom) -> float | None:
    """Output: top over bottom, or None when either is missing or the bottom is zero."""
    return None if top is None or bottom is None or not bottom else float(top) / float(bottom)


def after(value, day: date, days: int) -> bool:
    """Output: whether a date falls in the last so many days ending on the day."""
    found = as_day(value)
    return found is not None and day - timedelta(days=days) < found <= day


def closed_by(row: dict, day: date) -> bool:
    """Output: whether an alert or case had been closed by the day."""
    return row["closed_date"] is not None and as_day(row["closed_date"]) <= day


class More(World):
    """World, plus what only the stage 5B tables need."""

    def __init__(self, run_sql, places: Places):
        """Input: a SQL runner and the places. Reads only allowed Silver tables."""
        super().__init__(run_sql, places)
        read = lambda table, columns: _read(run_sql, places, table, columns)
        self.payments = {
            r["transaction_id"]: r
            for r in read(
                "payment_transaction",
                "`transaction_id`, `session_id`, `invoice_id`, `originator_counterparty_id`, "
                "`beneficiary_counterparty_id`, `amount_usd`, to_date(`posted_ts`) AS `recorded`",
            )
        }
        columns = "`account_id`, `account_type`, `currency_code`, `home_location_id`"
        self.account_facts = {r["account_id"]: r for r in read("account", columns)}
        self.places = {r["location_id"]: r for r in read("location", "`location_id`, `country_code`, `region`")}
        self.country_risk = {r["country_code"]: r["jurisdiction_risk"] for r in read("country", "`country_code`, `jurisdiction_risk`")}
        self.reviews = grouped(
            read("kyc_profile", "`customer_id`, `valid_from`, `valid_to`, `risk_rating`, `expected_monthly_volume_usd`, `last_reviewed_date`"),
            "customer_id",
        )
        self.secrets = grouped(
            read("kyc_profile", "`customer_id`, `valid_from`, `valid_to`, `is_pep`, `occupation`, `declared_annual_income_usd`, `source_of_funds`"),
            "customer_id",
        )
        columns = "`counterparty_id`, `counterparty_type`, `business_id`, `category_code`, `country_code`, `first_seen_date`"
        self.parties = {r["counterparty_id"]: r for r in read("counterparty", columns)}
        self.records_of = grouped([r for r in self.parties.values() if r["business_id"]], "business_id")
        columns = (
            "`business_id`, `industry_code`, `incorporation_date`, `registration_country_code`, `employee_count`, "
            "`declared_annual_revenue_usd`, `expected_monthly_cash_usd`, `registered_address_token`"
        )
        self.firms = {r["business_id"]: r for r in read("business", columns)}
        columns = "`business_id`, `owner_customer_id`, `owner_business_id`, `role`, `ownership_percent`, `valid_from`, `valid_to`"
        links = read("business_ownership", columns)
        self.owners_of = grouped(links, "business_id")
        self.owned_by_firm = grouped([r for r in links if r["owner_business_id"]], "owner_business_id")
        self.owned_by_person = grouped([r for r in links if r["owner_customer_id"]], "owner_customer_id")
        self.customer_of_firm = {r["business_id"]: r for r in self.customers.values() if r["business_id"]}
        self.sessions = {r["session_id"]: r for rows in self.sessions_of.values() for r in rows}
        self.hidden = {r["ip_id"]: r["is_anonymizer"] for r in read("ip_address", "`ip_id`, `is_anonymizer`")}
        columns = "`alert_history_id`, `primary_customer_id`, `primary_account_id`, `alert_reason`, `raised_date`, `closed_date`, `outcome`, `case_id`"
        self.alerts = read("alert_history", columns)
        self.alerts_of_customer = grouped(self.alerts, "primary_customer_id")
        self.alerts_of_account = grouped([r for r in self.alerts if r["primary_account_id"]], "primary_account_id")
        self.behind = grouped(read("alert_history_transaction", "`alert_history_id`, `transaction_id`"), "alert_history_id")
        columns = "`case_id`, `primary_customer_id`, `case_type`, `opened_date`, `closed_date`, `disposition`"
        self.cases = {r["case_id"]: r for r in read("investigation_case_history", columns)}
        self.cases_of_customer = grouped(self.cases.values(), "primary_customer_id")
        involved = read("investigation_case_account", "`case_id`, `account_id`")
        self.cases_of_account = grouped(involved, "account_id")
        self.accounts_of_case = grouped(involved, "case_id")
        rates = read("fx_rate", "`rate_date`, `from_currency`, `to_currency`, `rate`")
        rate = {(as_day(r["rate_date"]), r["from_currency"]): float(r["rate"]) for r in rates if r["to_currency"] == "USD"}
        columns = "`invoice_id`, `issue_date`, `seller_business_id`, `buyer_business_id`, `hs_code`, `quantity`, `unit_price`, `total_amount`, `currency_code`"
        self.invoices = {}
        for r in read("trade_invoice", columns):
            at = rate.get((as_day(r["issue_date"]), r["currency_code"]))
            self.invoices[r["invoice_id"]] = {
                **r,
                "total_usd": None if at is None else float(r["total_amount"]) * at,
                "unit_usd": None if at is None else float(r["unit_price"]) * at,
            }
        self.invoices_of = defaultdict(list)
        for r in self.invoices.values():
            for side in ("seller", "buyer"):
                self.invoices_of[r[f"{side}_business_id"]].append((side, r))
        columns = "`invoice_id`, `ship_date`, `shipped_quantity`, `shipment_status`"
        self.shipments = grouped(read("shipment", columns), "invoice_id")
        columns = "`hs_code`, `reference_unit_price_usd`, `reference_price_low_usd`, `reference_price_high_usd`"
        self.goods = {r["hs_code"]: r for r in read("commodity", columns)}
        self.wallets = {r["wallet_id"]: r for r in read("crypto_wallet", "`wallet_id`, `owner_customer_id`, `service_category`")}
        self.moves_of = defaultdict(list)
        columns = "`crypto_event_id`, `event_date`, `event_type`, `from_wallet_id`, `to_wallet_id`, `value_usd`"
        for r in read("crypto_event", columns):
            for side, near, far in (("FROM", "from", "to"), ("TO", "to", "from")):
                mine = self.wallets.get(r[f"{near}_wallet_id"])
                if mine and mine["owner_customer_id"]:
                    theirs = self.wallets.get(r[f"{far}_wallet_id"]) or {}
                    self.moves_of[mine["owner_customer_id"]].append((side, r, theirs))
        every = [s for rows in self.sides.values() for s in rows]
        self.with_party = grouped_by([s for s in every if s.party and not s.other_account], lambda s: s.party)
        self.on_invoice = grouped_by(
            [s for s in every if self.payments[s.transaction]["invoice_id"]],
            lambda s: self.payments[s.transaction]["invoice_id"],
        )
        self.account_day_totals = self.account_days()
        self.customer_day_totals = self.customer_days(self.account_day_totals)

    # Helpers.

    def version(self, versions: dict, customer: str, day: date) -> dict:
        """Output: a customer's dated version in force on the day, or an empty row."""
        return next((v for v in versions.get(customer, ()) if in_force(v, day)), {})

    def open_on(self, account: str, day: date) -> bool:
        """Output: whether an account was open on a day."""
        row = self.accounts[account]
        opened, closed = as_day(row["opened_date"]), as_day(row["closed_date"])
        return opened <= day and (closed is None or closed >= day)

    def joined(self, customer: str, day: date) -> bool:
        """Output: whether someone was a customer by the day."""
        return as_day(self.customers[customer]["onboarding_date"]) <= day

    def window_of(self, customer: str, day: date) -> dict | None:
        """Output: the customer's window totals on a day, or None when there is no row."""
        if day not in self.customer_day_totals.get(customer, ()):
            return None
        own = self.owned(customer, day)
        return self.totals(sorted(own), day, own)

    # The tables.

    def account_profile(self, account: str, day: date) -> dict:
        """Output: the values account_profile should hold."""
        facts = self.account_facts[account]
        primary = self.holders(account, day, ("PRIMARY",))
        customer = max(primary) if primary else None
        roles = [h for h in self.holders_of.get(account, ()) if in_force(h, day)]
        ever = [s for s in self.sides.get(account, ()) if s.day <= day and s.usable(day)]
        latest = max((s.day for s in ever), default=None)
        totals = self.totals([account], day, None)
        alerts = [a for a in self.alerts_of_account.get(account, ()) if as_day(a["raised_date"]) <= day]
        cases = [self.cases[x["case_id"]] for x in self.cases_of_account.get(account, ())]
        cases = [c for c in cases if as_day(c["opened_date"]) <= day]
        kyc = self.version(self.reviews, customer, day) if customer and self.joined(customer, day) else {}
        home = self.places.get(facts["home_location_id"]) or {}
        return {
            "account_type": facts["account_type"],
            "currency_code": facts["currency_code"],
            "customer_id": customer,
            "customer_type": self.account_type(account, day),
            "holders_count": len({h["customer_id"] for h in roles}),
            "authorized_users_count": len({h["customer_id"] for h in roles if h["holder_role"] == "AUTHORIZED"}),
            "age_days": (day - as_day(self.accounts[account]["opened_date"])).days,
            "home_country_code": home.get("country_code"),
            "first_activity_date": str(min(s.day for s in ever)) if ever else None,
            "last_activity_date": str(latest) if latest else None,
            "days_since_activity": (day - latest).days if latest else None,
            "payments_since_start": len(ever),
            "in_usd_since_start": sum(s.cents for s in ever if s.direction == "IN") / 100,
            "out_usd_since_start": sum(s.cents for s in ever if s.direction == "OUT") / 100,
            "parties_since_start": len({s.party for s in ever if s.party}),
            "countries_since_start": len({s.other_country for s in ever if s.other_country}),
            "tx_count_90d": totals["tx_count_90d"],
            "in_usd_90d": totals["in_usd_90d"],
            "out_usd_90d": totals["out_usd_90d"],
            "near_threshold_cash_count_90d": totals["near_cash_count_90d"],
            "kyc_risk_rating": kyc.get("risk_rating"),
            "alerts_to_date": len(alerts),
            "alerts_open": sum(not closed_by(a, day) for a in alerts),
            "cases_to_date": len(cases),
            "cases_open": sum(not closed_by(c, day) for c in cases),
            "reports_filed_to_date": sum(closed_by(c, day) and c["disposition"] == "REPORT_FILED" for c in cases),
            "complete_90d": self.complete(day, LONGEST_WINDOW),
        }

    def customer_profile(self, customer: str, day: date) -> dict:
        """Output: the values customer_profile should hold."""
        row = self.customers[customer]
        kyc = self.version(self.reviews, customer, day)
        begun = [v for v in self.reviews.get(customer, ()) if as_day(v["valid_from"]) <= day]
        first = min((as_day(v["valid_from"]) for v in self.reviews.get(customer, ())), default=None)
        held = [
            h for h in self.holdings_of.get(customer, ())
            if in_force(h, day) and self.open_on(h["account_id"], day)
        ]
        own = {h["account_id"] for h in held if h["holder_role"] in OWNING_ROLES}
        ages = [(day - as_day(self.accounts[a]["opened_date"])).days for a in own]
        window = self.window_of(customer, day)
        features, behaviour = {}, {}
        if window is not None:
            rows = self.customer_rows(customer, day, {})
            features, behaviour = rows["customer_features_daily"], rows["customer_behaviour_daily"]
        alerts = [a for a in self.alerts_of_customer.get(customer, ()) if as_day(a["raised_date"]) <= day]
        cases = [c for c in self.cases_of_customer.get(customer, ()) if as_day(c["opened_date"]) <= day]
        ended = lambda value: sum(closed_by(c, day) and c["disposition"] == value for c in cases)
        reviewed = as_day(kyc.get("last_reviewed_date"))
        return {
            "customer_type": row["customer_type"],
            "business_id": row["business_id"],
            "tenure_days": (day - as_day(row["onboarding_date"])).days,
            "residence_country_code": row["residence_country_code"],
            "residence_country_risk": self.country_risk.get(row["residence_country_code"]),
            "kyc_risk_rating": kyc.get("risk_rating"),
            "kyc_expected_monthly_volume_usd": amount(kyc.get("expected_monthly_volume_usd")),
            "kyc_days_since_review": (day - reviewed).days if reviewed else None,
            "kyc_versions_to_date": len(begun),
            "kyc_changes_90d": sum(after(v["valid_from"], day, LONGEST_WINDOW) and as_day(v["valid_from"]) > first for v in begun),
            "accounts_open": len(own),
            "accounts_authorized": len({h["account_id"] for h in held if h["holder_role"] == "AUTHORIZED"}),
            "newest_account_age_days": min(ages) if ages else None,
            "businesses_owned": len({o["business_id"] for o in self.owned_by_person.get(customer, ()) if o["role"] == "OWNER" and in_force(o, day)}),
            "tx_count_90d": window["tx_count_90d"] if window else None,
            "in_usd_90d": window["in_usd_90d"] if window else None,
            "out_usd_90d": window["out_usd_90d"] if window else None,
            "shared_device_customers_30d": features.get("shared_device_customer_count_30d"),
            "shared_address_customers": behaviour.get("shared_address_customers"),
            "alerts_to_date": len(alerts),
            "alerts_90d": sum(after(a["raised_date"], day, LONGEST_WINDOW) for a in alerts),
            "alerts_open": sum(not closed_by(a, day) for a in alerts),
            "alerts_escalated_to_date": sum(closed_by(a, day) and a["outcome"] == "ESCALATED_TO_CASE" for a in alerts),
            "cases_to_date": len(cases),
            "cases_open": sum(not closed_by(c, day) for c in cases),
            "reports_filed_to_date": ended("REPORT_FILED"),
            "false_positive_cases_to_date": ended("FALSE_POSITIVE"),
            "complete_90d": self.complete(day, LONGEST_WINDOW),
        }

    def alerted_payments(self, party: str, day: date) -> int:
        """Output: different payments with a party that sit behind alerts raised by the day."""
        found = set()
        for a in self.alerts:
            if as_day(a["raised_date"]) <= day:
                for link in self.behind.get(a["alert_history_id"], ()):
                    p = self.payments[link["transaction_id"]]
                    if p["recorded"] is not None and as_day(p["recorded"]) <= day and party == (
                        p["originator_counterparty_id"] or p["beneficiary_counterparty_id"]
                    ):  # recorded by the day, D-159
                        found.add(link["transaction_id"])
        return len(found)

    def party_flows(self, parties: list[str], day: date) -> list[Side]:
        """Output: our accounts' usable payment sides with these outside parties, last 90 days."""
        return [
            s for p in parties for s in self.with_party.get(p, ())
            if after(s.day, day, LONGEST_WINDOW) and s.usable(day)
        ]

    def counterparty_profile(self, party: str, day: date) -> dict:
        """Output: the values counterparty_profile should hold."""
        row = self.parties[party]
        every = self.party_flows([party], day)
        month = [s for s in every if after(s.day, day, 30)]
        # Money OUT of our account is money the party received from us.
        total = lambda rows, way: sum(s.cents for s in rows if s.direction == way) / 100
        accounts = {s.account for s in every}
        per_account = {a: sum(s.cents for s in every if s.account == a) for a in accounts}
        two_way = sum({s.direction for s in every if s.account == a} == {"IN", "OUT"} for a in accounts)
        new = {
            s.account for s in month
            if self.first_seen(s.account, s.recorded, lambda o: o.party == party) > day - timedelta(days=30)
        }
        return {
            "counterparty_type": row["counterparty_type"],
            "category_code": row["category_code"],
            "country_code": row["country_code"],
            "country_risk": self.country_risk.get(row["country_code"]),
            "days_known": (day - as_day(row["first_seen_date"])).days,
            "payments_30d": len(month),
            "payments_90d": len(every),
            "received_from_us_usd_30d": total(month, "OUT"),
            "received_from_us_usd_90d": total(every, "OUT"),
            "sent_to_us_usd_30d": total(month, "IN"),
            "sent_to_us_usd_90d": total(every, "IN"),
            "our_accounts_90d": len(accounts),
            "our_customers_90d": len({c for a in accounts for c in self.holders(a, day, ("PRIMARY",))}),
            "new_accounts_30d": len(new),
            "two_way_accounts_90d": two_way,
            "top_account_share_90d": max(per_account.values()) / sum(per_account.values()) if per_account else None,
            "alerted_payments_to_date": self.alerted_payments(party, day),
            "complete_90d": self.complete(day, LONGEST_WINDOW),
        }

    def business_profile(self, firm: str, day: date) -> dict:
        """Output: the values business_profile should hold."""
        row = self.firms[firm]
        links = [o for o in self.owners_of.get(firm, ()) if in_force(o, day)]
        owners = [o for o in links if o["role"] == "OWNER"]
        companies = {o["owner_business_id"] for o in owners if o["owner_business_id"]}
        risky = {c for c in companies if self.country_risk.get(self.firms[c]["registration_country_code"]) == "HIGH"}
        shares = [float(o["ownership_percent"]) for o in owners if o["ownership_percent"] is not None]
        siblings = {
            t["business_id"]
            for o in owners if o["owner_customer_id"]
            for t in self.owned_by_person.get(o["owner_customer_id"], ())
            if t["role"] == "OWNER" and t["business_id"] != firm and in_force(t, day)
        }
        incorporated = lambda other: as_day(self.firms[other]["incorporation_date"]) <= day
        same_address = [
            other for other, facts in self.firms.items()
            if other != firm and row["registered_address_token"]
            and facts["registered_address_token"] == row["registered_address_token"] and incorporated(other)
        ]
        customer = self.customer_of_firm.get(firm)
        if customer is not None and as_day(customer["onboarding_date"]) > day:
            customer = None
        window = self.window_of(customer["customer_id"], day) if customer else None
        records = [r["counterparty_id"] for r in self.records_of.get(firm, ()) if as_day(r["first_seen_date"]) <= day]
        flows = self.party_flows(records, day)
        invoices = [(side, i) for side, i in self.invoices_of.get(firm, ()) if after(i["issue_date"], day, LONGEST_WINDOW)]
        revenue = amount(row["declared_annual_revenue_usd"])
        money_in = window["in_usd_90d"] if window else None
        return {
            "industry_code": row["industry_code"],
            "registration_country_code": row["registration_country_code"],
            "registration_country_risk": self.country_risk.get(row["registration_country_code"]),
            "age_days": (day - as_day(row["incorporation_date"])).days,
            "employee_count": row["employee_count"],
            "declared_annual_revenue_usd": revenue,
            "expected_monthly_cash_usd": amount(row["expected_monthly_cash_usd"]),
            "customer_id": customer["customer_id"] if customer else None,
            "is_counterparty": bool(records),
            "owner_people": len({o["owner_customer_id"] for o in owners if o["owner_customer_id"]}),
            "owner_businesses": len(companies),
            "high_risk_owner_businesses": len(risky),
            "directors": sum(o["role"] == "DIRECTOR" for o in links),
            "declared_ownership_percent": sum(shares) if shares else None,
            "businesses_owned": len({o["business_id"] for o in self.owned_by_firm.get(firm, ()) if o["role"] == "OWNER" and in_force(o, day)}),
            "same_address_businesses": len(same_address),
            "businesses_sharing_owner": len(siblings),
            "own_in_usd_90d": money_in,
            "own_out_usd_90d": window["out_usd_90d"] if window else None,
            "own_cash_in_usd_30d": window["cash_in_usd_30d"] if window else None,
            "paid_by_us_usd_90d": sum(s.cents for s in flows if s.direction == "OUT") / 100 if records else None,
            "paid_to_us_usd_90d": sum(s.cents for s in flows if s.direction == "IN") / 100 if records else None,
            "revenue_ratio_90d": divided(money_in, None if revenue is None else revenue * LONGEST_WINDOW / YEAR),
            "invoices_sold_90d": sum(side == "seller" for side, _ in invoices),
            "invoices_bought_90d": sum(side == "buyer" for side, _ in invoices),
            "invoiced_usd_90d": round(sum(i["total_usd"] or 0 for _, i in invoices), 2),
            "complete_90d": self.complete(day, LONGEST_WINDOW),
        }

    def invoice_paid(self, invoice: str, day: date) -> float:
        """Output: dollars paid on an invoice as known on the day, each payment once."""
        once = [s for s in self.on_invoice.get(invoice, ()) if s.usable(day) and (s.direction == "OUT" or not s.other_account)]
        return sum(s.cents for s in once) / 100

    def asset_flows(self, own: set, day: date) -> dict:
        """Output: what a customer's own accounts did with certain kinds of party."""
        every = self.usable_sides(sorted(own), day, LONGEST_WINDOW)
        month = [s for s in every if after(s.day, day, 30)]
        kind = lambda s, column: (self.parties.get(s.party) or {}).get(column) if not s.other_account else None
        total = lambda rows: sum(s.cents for s in rows) / 100
        return {
            "regions": len({
                region for s in month if s.kind == "CASH_DEPOSIT" and s.location
                if (region := self.places[s.location]["region"])
            }),
            "real_estate": total(s for s in every if s.direction == "OUT" and kind(s, "category_code") == "REAL_ESTATE"),
            "luxury": total(s for s in every if s.direction == "OUT" and kind(s, "category_code") in ASSET_CATEGORIES),
            "service_in": total(s for s in month if s.direction == "IN" and kind(s, "counterparty_type") == "MONEY_SERVICE"),
            "service_out": total(s for s in month if s.direction == "OUT" and kind(s, "counterparty_type") == "MONEY_SERVICE"),
            "invoiced": total(s for s in every if self.payments[s.transaction]["invoice_id"]),
        }

    def trade(self, customer: str, own: set, day: date) -> dict:
        """Output: what the customer's company invoiced, and invoices paid beyond their value."""
        firm = self.customers[customer]["business_id"]
        issued = [i for _, i in self.invoices_of.get(firm, ()) if after(i["issue_date"], day, LONGEST_WINDOW)]
        issued = [i for i in issued if i["hs_code"] in self.goods]
        priced = [(i, self.goods[i["hs_code"]]) for i in issued if i["unit_usd"] is not None]
        highest = [i["unit_usd"] / float(g["reference_unit_price_usd"]) for i, g in priced]
        shipped = [
            sum(
                float(h["shipped_quantity"]) for h in self.shipments.get(i["invoice_id"], ())
                if h["ship_date"] is not None and as_day(h["ship_date"]) <= day and h["shipment_status"] != "CANCELLED"
            ) / float(i["quantity"])
            for i in issued
        ]
        linked = {
            self.payments[s.transaction]["invoice_id"]
            for s in self.usable_sides(sorted(own), day, LONGEST_WINDOW)
            if self.payments[s.transaction]["invoice_id"]
        }
        over = [
            n for n in linked
            if self.invoices[n]["total_usd"] is not None
            and self.invoice_paid(n, day) > self.invoices[n]["total_usd"] * (1 + OVERPAY_TOLERANCE)
        ]
        return {
            "invoices_90d": len(issued),
            "invoices_priced_above_range_90d": sum(i["unit_usd"] > float(g["reference_price_high_usd"]) for i, g in priced),
            "invoices_priced_below_range_90d": sum(i["unit_usd"] < float(g["reference_price_low_usd"]) for i, g in priced),
            "max_price_to_reference_ratio_90d": max(highest) if highest else None,
            "shipped_to_invoiced_ratio_90d": sum(shipped) / len(shipped) if shipped else None,
            "invoices_overpaid_90d": len(over),
        }

    def crypto(self, customer: str, day: date) -> dict:
        """Output: the customer's wallet movements of the last 90 days."""
        moves = [m for m in self.moves_of.get(customer, ()) if after(m[1]["event_date"], day, LONGEST_WINDOW)]
        total = lambda keep: sum(cents(e["value_usd"]) for side, e, other in moves if keep(side, e, other)) / 100
        return {
            "crypto_bought_usd_90d": total(lambda side, e, _: side == "TO" and e["event_type"] == "BUY"),
            "crypto_sold_usd_90d": total(lambda side, e, _: side == "FROM" and e["event_type"] == "SELL"),
            "crypto_swaps_90d": sum(side == "FROM" and e["event_type"] == "SWAP" for side, e, _ in moves),
            "crypto_sent_out_usd_90d": total(
                lambda side, e, other: side == "FROM" and e["event_type"] == "TRANSFER"
                and other.get("owner_customer_id") != customer
            ),
            "crypto_to_mixing_usd_90d": total(
                lambda side, _, other: side == "FROM" and other.get("service_category") == "MIXING_SERVICE"
            ),
        }

    def typology(self, customer: str, day: date) -> dict:
        """Output: the values typology_indicator should hold."""
        rows = self.customer_rows(customer, day, {})
        window, features = rows["customer_window"], rows["customer_features_daily"]
        behaviour = rows["customer_behaviour_daily"]
        own = self.owned(customer, day)
        profile = self.customer_profile(customer, day)
        firm = self.customers[customer]["business_id"]
        company = (
            self.business_profile(firm, day)
            if firm and as_day(self.firms[firm]["incorporation_date"]) <= day
            else {}
        )
        flows = self.asset_flows(own, day)
        expected = profile["kyc_expected_monthly_volume_usd"]
        copied = (
            "cash_in_count_7d", "cash_places_30d", "cash_conductors_30d", "circles_2step_30d", "circles_3step_30d",
            "dormant_returns_30d", "new_parties_30d", "senders_30d", "recipients_30d", "cash_in_usd_30d",
            "high_risk_out_usd_30d", "cross_border_out_usd_30d",
        )
        return {
            **{name: window[name] for name in copied},
            "customer_type": window["customer_type"],
            "near_threshold_cash_count_90d": window["near_cash_count_90d"],
            "near_threshold_cash_count_30d": window["near_cash_count_30d"],
            "near_threshold_cash_count_7d": window["near_cash_count_7d"],
            "own_account_transfer_usd_30d": window["own_transfer_usd_30d"],
            "median_pass_through_hours_30d": window["median_dwell_hours_30d"],
            "rapid_out_share_30d": behaviour["rapid_out_share_30d"],
            "out_in_ratio_30d": behaviour["out_in_ratio_30d"],
            "top_recipient_share_30d": behaviour["top_recipient_share_30d"],
            "cash_share_30d": behaviour["cash_share_30d"],
            "foreign_sessions_30d": behaviour["foreign_sessions_30d"],
            "complete_90d": behaviour["complete_90d"],
            "shared_device_customers_30d": features["shared_device_customer_count_30d"],
            "cash_vs_business_expected_ratio": features["cash_vs_business_expected_ratio"],
            "newest_account_age_days": profile["newest_account_age_days"],
            "cash_regions_30d": flows["regions"],
            "business_age_days": company.get("age_days"),
            "business_employee_count": company.get("employee_count"),
            "same_address_businesses": company.get("same_address_businesses"),
            "owner_businesses": company.get("owner_businesses"),
            "high_risk_owner_businesses": company.get("high_risk_owner_businesses"),
            "invoiced_payments_usd_90d": flows["invoiced"],
            **self.trade(customer, own, day),
            **self.crypto(customer, day),
            "real_estate_out_usd_90d": flows["real_estate"],
            "luxury_out_usd_90d": flows["luxury"],
            "asset_out_vs_expected_ratio": divided(
                flows["real_estate"] + flows["luxury"], None if expected is None else expected * 3
            ),
            "money_service_in_usd_30d": flows["service_in"],
            "money_service_out_usd_30d": flows["service_out"],
        }

    def sensitive(self, customer: str, day: date) -> dict:
        """Output: the values customer_sensitive_profile should hold."""
        facts = self.version(self.secrets, customer, day)
        income = amount(facts.get("declared_annual_income_usd"))
        window = self.window_of(customer, day)
        days = None if income is None else income * LONGEST_WINDOW / YEAR
        assets = None
        if window is not None and day in self.month_ends:
            flows = self.asset_flows(self.owned(customer, day), day)
            assets = flows["real_estate"] + flows["luxury"]
        pep = facts.get("is_pep")
        return {
            "is_pep": None if pep is None else bool(pep),
            "occupation": facts.get("occupation"),
            "declared_annual_income_usd": income,
            "source_of_funds": facts.get("source_of_funds"),
            "inflow_90d_vs_income_ratio": divided(window["in_usd_90d"] if window else None, days),
            "asset_out_90d_vs_income_ratio": divided(assets, days),
        }

    def payment(self, side: Side) -> dict:
        """Output: the values transaction_indicator should hold for a payment side."""
        day = side.recorded
        payment = self.payments[side.transaction]
        outside = {} if side.other_account else self.parties.get(side.party) or {}
        first = None
        if side.party:
            first = min(
                s.day for s in self.sides[side.account]
                if s.real and s.party == side.party and (s.recorded, s.day, s.transaction) <= (day, side.day, side.transaction)
            )
        quiet = self.quiet_days_before(side)
        hours = self.hours_since_inflow(side)
        earlier = [
            s.cents for s in self.sides[side.account]
            if s.day > side.day - timedelta(days=LONGEST_WINDOW) and s.second < side.second and s.usable(day)
        ]
        primary = self.holders(side.account, day, ("PRIMARY",))
        mine = bool(side.other_account) and any(side.other_account in self.owned(c, day) for c in primary)
        session = self.sessions.get(payment["session_id"]) if side.direction == "OUT" else None
        if session is not None and as_day(session["session_date"]) > day:
            session = None
        hidden = abroad = None
        if session is not None:
            hidden = bool(self.hidden[session["ip_id"]])
            home = self.customers[session["customer_id"]]["residence_country_code"]
            from_country = self.ip_country.get(session["ip_id"])
            abroad = from_country != home if from_country and home else None
        average = sum(earlier) / len(earlier) / 100 if earlier else None
        return {
            "event_date": str(side.day),
            "transaction_type": side.kind,
            "amount_usd": side.cents / 100,
            "is_cash": side.kind in CASH,
            "reversed_same_day": side.reversed_on is not None and side.reversed_on <= day,
            "is_near_threshold_cash": side.kind == "CASH_DEPOSIT" and NEAR_THRESHOLD_LOW * 100 <= side.cents < REPORTING_THRESHOLD * 100,
            "is_cross_border": side.other_country != side.own_country if side.other_country and side.own_country else None,
            "is_high_risk_country": side.other_country in self.high_risk if side.other_country else None,
            "other_party_type": outside.get("counterparty_type"),
            "other_party_category": outside.get("category_code"),
            "days_since_party_first": (side.day - first).days if first else None,
            "is_new_party": first == side.day if first else None,
            "is_new_cash_place": self.place_was_new(side) if side.kind in CASH and side.location else None,
            "is_after_quiet_spell": quiet is not None and quiet >= DORMANT_DAYS,
            "hours_since_inflow": hours,
            "is_rapid_out": side.direction == "OUT" and hours is not None and hours <= RAPID_HOURS,
            "is_own_account_transfer": mine,
            "earlier_payments_90d": len(earlier),
            "amount_vs_earlier_average": divided(side.cents / 100, average),
            "is_anonymizer_session": hidden,
            "is_foreign_session": abroad,
        }

    def alert_numbers(self) -> dict:
        """Output: (reason, month end) -> the values alert_analytics should hold."""
        found = {}
        for month in self.month_ends:
            for reason in {a["alert_reason"] for a in self.alerts if as_day(a["raised_date"]) <= month}:
                rows = [a for a in self.alerts if a["alert_reason"] == reason and as_day(a["raised_date"]) <= month]
                closed = [a for a in rows if closed_by(a, month)]
                escalated = sum(a["outcome"] == "ESCALATED_TO_CASE" for a in closed)
                days = [(as_day(a["closed_date"]) - as_day(a["raised_date"])).days for a in closed]
                customers = defaultdict(int)
                for a in rows:
                    customers[a["primary_customer_id"]] += 1
                behind = {
                    link["transaction_id"]
                    for a in rows
                    for link in self.behind.get(a["alert_history_id"], ())
                    if self.payments[link["transaction_id"]]["recorded"] is not None
                    and as_day(self.payments[link["transaction_id"]]["recorded"]) <= month  # D-159
                }
                found[(reason, month)] = {
                    "raised_30d": sum(after(a["raised_date"], month, 30) for a in rows),
                    "raised_90d": sum(after(a["raised_date"], month, LONGEST_WINDOW) for a in rows),
                    "raised_to_date": len(rows),
                    "open_at_date": len(rows) - len(closed),
                    "closed_to_date": len(closed),
                    "closed_no_action_to_date": sum(a["outcome"] == "CLOSED_NO_ACTION" for a in closed),
                    "escalated_to_date": escalated,
                    "escalation_share": divided(escalated, len(closed)),
                    "median_days_to_close": median(days) if days else None,
                    "customers_to_date": len(customers),
                    "repeat_customers_to_date": sum(n > 1 for n in customers.values()),
                    "payments_behind_to_date": len(behind),
                    "amount_behind_usd_to_date": sum(cents(self.payments[t]["amount_usd"]) for t in behind) / 100,
                }
        return found

    def case_numbers(self) -> dict:
        """Output: (case type, month end) -> the values investigation_analytics should hold."""
        found = {}
        for month in self.month_ends:
            begun = [c for c in self.cases.values() if as_day(c["opened_date"]) <= month]
            for kind in {c["case_type"] for c in begun}:
                rows = [c for c in begun if c["case_type"] == kind]
                closed = [c for c in rows if closed_by(c, month)]
                ended = Counter(c["disposition"] for c in closed)
                days = [(as_day(c["closed_date"]) - as_day(c["opened_date"])).days for c in closed]
                alerted = {a["case_id"] for a in self.alerts if a["case_id"] and closed_by(a, month)}
                found[(kind, month)] = {
                    "opened_90d": sum(after(c["opened_date"], month, LONGEST_WINDOW) for c in rows),
                    "opened_to_date": len(rows),
                    "open_at_date": len(rows) - len(closed),
                    "closed_to_date": len(closed),
                    "false_positive_to_date": ended["FALSE_POSITIVE"],
                    "insufficient_evidence_to_date": ended["INSUFFICIENT_EVIDENCE"],
                    "escalated_to_date": ended["ESCALATED"],
                    "reports_filed_to_date": ended["REPORT_FILED"],
                    "report_share": divided(ended["REPORT_FILED"], len(closed)),
                    "median_days_to_close": median(days) if days else None,
                    "customers_to_date": len({c["primary_customer_id"] for c in rows}),
                    "accounts_to_date": len({
                        x["account_id"] for c in rows for x in self.accounts_of_case.get(c["case_id"], ())
                    }),
                    "from_alerts_to_date": sum(c["case_id"] in alerted for c in rows),
                }
        return found


def grouped_by(rows, key) -> dict:
    """Output: rows gathered by what a function says of each."""
    found = defaultdict(list)
    for row in rows:
        found[key(row)].append(row)
    return found


def subject_days(world: More) -> dict[str, dict]:
    """Output: profile table -> subject -> the month ends it should have a row for."""
    months = world.month_ends
    typology = {
        c: {d for d in days if d in months} for c, days in world.customer_day_totals.items()
    }
    found = {
        "account_profile": {a: {m for m in months if world.open_on(a, m)} for a in world.accounts},
        "customer_profile": {c: {m for m in months if world.joined(c, m)} for c in world.customers},
        "counterparty_profile": {p: {m for m in months if as_day(r["first_seen_date"]) <= m} for p, r in world.parties.items()},
        "business_profile": {b: {m for m in months if as_day(r["incorporation_date"]) <= m} for b, r in world.firms.items()},
        "typology_indicator": typology,
    }
    return {table: {s: days for s, days in held.items() if days} for table, held in found.items()}


def chosen(run_sql, places: Places, build: int, table: str, held: dict, size: int) -> list[str]:
    """Output: the subjects to recalculate: a fixed scramble of all, plus some with rare facts."""
    found = sorted(held, key=lambda s: hashlib.sha256(s.encode()).hexdigest())[:size]
    for column in RARE[table]:
        rows = run_sql(
            f"SELECT DISTINCT `{SUBJECT[table]}` AS `s` FROM {places.table(table)} "
            f"WHERE `_gold_build` = {int(build)} AND `{column}` > 0 ORDER BY `s` LIMIT {EXTRA}"
        )
        found += [r["s"] for r in rows]
    return sorted(set(found) & set(held))


def _stored(run_sql, places: Places, build: int, table: str, key, where: str = "") -> dict:
    """Output: key -> this build's stored row. Raises RuntimeError when a key has two rows."""
    rows = run_sql(f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(build)}{where}")
    found = {key(r): r for r in rows}
    if len(found) != len(rows):
        raise RuntimeError(f"{table}: a key has two rows")
    return found


def check_profiles(run_sql, places: Places, build: int, world: More, size: int, examples: list) -> list[Result]:
    """Output: the results for the sampled profiles and pattern values, and the sensitive table."""
    held = subject_days(world)
    work = {
        "account_profile": world.account_profile,
        "customer_profile": world.customer_profile,
        "counterparty_profile": world.counterparty_profile,
        "business_profile": world.business_profile,
        "typology_indicator": world.typology,
        "customer_sensitive_profile": world.sensitive,
    }
    results = []
    for table, calculate in work.items():
        likeness = "customer_profile" if table == "customer_sensitive_profile" else table
        name = SUBJECT[likeness]
        subjects = chosen(run_sql, places, build, likeness, held[likeness], size)
        expected = {(s, day): calculate(s, day) for s in subjects for day in held[likeness][s]}
        where = f" AND `{name}` IN ({listed(subjects)})"
        stored = _stored(run_sql, places, build, table, lambda r, name=name: (r[name], as_day(r["as_of_date"])), where)
        results.append(compare(table, stored, expected, examples))
    return results


def check_payments(run_sql, places: Places, build: int, world: More, size: int, examples: list) -> Result:
    """Output: the result for the payment signs of the sampled accounts."""
    scrambled = sorted(world.sides, key=lambda s: hashlib.sha256(s.encode()).hexdigest())[:size]
    expected = {
        (s.transaction, s.account, s.direction, s.recorded): world.payment(s)
        for account in scrambled
        for s in world.sides[account]
        if s.real
    }
    key = lambda r: (r["transaction_id"], r["account_id"], r["direction"], as_day(r["as_of_date"]))
    where = f" AND `account_id` IN ({listed(scrambled)})"
    return compare("transaction_indicator", _stored(run_sql, places, build, "transaction_indicator", key, where), expected, examples)


def run(run_sql, places: Places, build: int, size: int = SAMPLE) -> tuple[list[Result], list[str]]:
    """Input: a SQL runner, the places, a build and the sample size.

    Output: (a result for each stage 5B table, examples of any differences). Writes nothing.
    """
    world = More(run_sql, places)
    examples: list[str] = []
    results = check_profiles(run_sql, places, build, world, size, examples)
    results.append(check_payments(run_sql, places, build, world, size, examples))
    for table, column, expected in (
        ("alert_analytics", "alert_reason", world.alert_numbers()),
        ("investigation_analytics", "case_type", world.case_numbers()),
    ):
        key = lambda r, column=column: (r[column], as_day(r["as_of_date"]))
        results.append(compare(table, _stored(run_sql, places, build, table, key), expected, examples))
    return results, examples
