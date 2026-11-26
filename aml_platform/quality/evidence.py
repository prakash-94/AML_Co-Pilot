"""Checks, from the data itself, that every planted scenario really contains the behaviour it claims.

This code does not import the generator's pattern code. For each typology it lists indicators:
- a laundering scenario must show ALL of them;
- an innocent look-alike must show the surface behaviour (it really does resemble laundering) but
  FAIL at least one indicator.
Honest limits: by default only the payments the ANSWER KEY LISTS are judged, so passing shows that those
payments form the intended behaviour, nothing more. WholeAccountFacts judges every payment on the story's
accounts, and some stories then no longer match. The same author wrote the patterns and these checks.
Neither view shows that a detector would find a story, or that real laundering looks like this.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher

from aml_platform.quality.loader import Dataset

LUXURY = ("LUXURY_GOODS", "JEWELLERY", "VEHICLES", "ART")
NAME_MATCH = 0.85


@dataclass(frozen=True)
class Finding:
    """What the data shows for one scenario."""

    scenario_id: str
    typology: str
    illicit: bool
    surface: bool
    indicators: dict[str, bool]

    @property
    def full(self) -> bool:
        """True when the surface behaviour and every indicator of the laundering behaviour are present."""
        return self.surface and all(self.indicators.values())

    @property
    def correct(self) -> bool:
        """True when the data matches the answer key's claim."""
        return self.full if self.illicit else (self.surface and not self.full)


def when(text: str) -> datetime:
    """Input: a stored time. Output: it as a time value."""
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


class Facts:
    """The data about one scenario: its completed payments and the people and parties around them."""

    def __init__(self, data: Dataset, scenario_id: str):
        """Input: the dataset and one scenario. Loads its completed payments in time order."""
        self.data, self.id = data, scenario_id
        self.payments = [
            dict(r)
            for r in data.rows(
                "SELECT p.* FROM eval_scenario_record e JOIN silver_payment_transaction p ON p.transaction_id = e.record_id "
                "WHERE e.scenario_id = ? AND e.record_type = 'TRANSACTION' AND p.transaction_status = 'COMPLETED' ORDER BY p.event_ts",
                scenario_id,
            )
        ]
        for payment in self.payments:
            payment["ts"] = when(payment["event_ts"])

    def records(self, record_type: str, table: str, key: str) -> list[dict]:
        """Output: this scenario's records of one kind."""
        return [
            dict(r)
            for r in self.data.rows(
                f"SELECT t.* FROM eval_scenario_record e JOIN {table} t ON t.{key} = e.record_id "
                "WHERE e.scenario_id = ? AND e.record_type = ?",
                self.id,
                record_type,
            )
        ]

    def party(self, counterparty_id: str) -> dict:
        """Output: an outside party with its name."""
        return dict(
            self.data.rows(
                "SELECT c.*, p.display_name FROM silver_counterparty c JOIN silver_restricted_counterparty_pii p "
                "USING (counterparty_id) WHERE counterparty_id = ?",
                counterparty_id,
            )[0]
        )

    def owner(self, account_id: str) -> dict:
        """Output: the primary holder of an account."""
        return dict(
            self.data.rows(
                "SELECT c.* FROM silver_account_holder h JOIN silver_customer c USING (customer_id) "
                "WHERE h.account_id = ? AND h.holder_role = 'PRIMARY'",
                account_id,
            )[0]
        )

    def kyc(self, customer_id: str) -> dict:
        """Output: the current KYC version of a customer."""
        return dict(
            self.data.rows(
                "SELECT * FROM silver_kyc_profile WHERE customer_id = ? AND is_current = 1",
                customer_id,
            )[0]
        )

    def business(self, business_id: str) -> dict:
        """Output: a company with its (made-up) legal name."""
        return dict(
            self.data.rows("SELECT * FROM silver_business WHERE business_id = ?", business_id)[0]
        )

    def incoming(self) -> list[dict]:
        """Output: money arriving from outside or in cash (not moved between our own accounts)."""
        return [
            p
            for p in self.payments
            if p["beneficiary_account_id"] and not p["originator_account_id"]
        ]

    def outgoing(self) -> list[dict]:
        """Output: money leaving for an outside party."""
        return [
            p
            for p in self.payments
            if p["originator_account_id"] and p["beneficiary_counterparty_id"]
        ]

    def category(self, payment: dict) -> str | None:
        """Output: the category of the outside party on a payment, if any."""
        other = payment["beneficiary_counterparty_id"] or payment["originator_counterparty_id"]
        return self.party(other)["category_code"] if other else None


class WholeAccountFacts(Facts):
    """Every completed payment on the scenario's accounts around its dates, as a detector would see them.

    A detector is not told which payments belong to a story. Invoices, shipments and crypto events are
    still the listed ones.
    """

    def __init__(self, data: Dataset, scenario_id: str, margin_days: int):
        """Input: the dataset, one scenario and how many days to add before and after it."""
        super().__init__(data, scenario_id)
        accounts = [
            r[0]
            for r in data.rows(
                "SELECT DISTINCT entity_id FROM eval_scenario_entity WHERE scenario_id = ? AND entity_type = 'ACCOUNT'",
                scenario_id,
            )
        ]
        first, last = data.rows(
            "SELECT date(start_date, ?), date(end_date, ?) FROM eval_scenario WHERE scenario_id = ?",
            f"-{margin_days} days",
            f"+{margin_days} days",
            scenario_id,
        )[0]
        marks = ",".join("?" * len(accounts))
        self.payments = [
            dict(r)
            for r in data.rows(
                "SELECT * FROM silver_payment_transaction WHERE transaction_status = 'COMPLETED' AND event_date BETWEEN ? AND ? "
                f"AND (originator_account_id IN ({marks}) OR beneficiary_account_id IN ({marks})) ORDER BY event_ts",
                first,
                last,
                *accounts,
                *accounts,
            )
        ]
        for payment in self.payments:
            payment["ts"] = when(payment["event_ts"])


def usd(payments: list[dict]) -> float:
    """Output: the total in US dollars."""
    return sum(p["amount_usd"] for p in payments)


def source_of(payment: dict) -> str:
    """Output: who the money came from: an outside party, or the person who handed in cash."""
    return payment["originator_counterparty_id"] or payment["conductor_token"] or "the holder"


def most_within(payments: list[dict], days: int) -> list[dict]:
    """Output: the largest group of payments that fits inside a window of this many days."""
    best: list[dict] = []
    for first in payments:
        group = [
            p for p in payments if timedelta(0) <= p["ts"] - first["ts"] <= timedelta(days=days)
        ]
        best = group if len(group) > len(best) else best
    return best


def structuring(f: Facts) -> tuple[bool, dict]:
    """Repeated cash just under the limit, spread around, then moved out."""
    near = [
        p
        for p in f.payments
        if p["transaction_type"] == "CASH_DEPOSIT" and 7000 <= p["amount_usd"] < 10000
    ]
    places = {p["location_id"] for p in near}
    people = {p["conductor_token"] for p in near if p["conductor_token"]}
    moved = bool(near) and any(
        p["originator_account_id"] == near[-1]["beneficiary_account_id"]
        and timedelta(0) < p["ts"] - near[-1]["ts"] <= timedelta(days=7)
        and p["amount_usd"] >= 0.6 * usd(near)
        for p in f.payments
    )
    return len(near) >= 2, {
        "four_near_limit_deposits_in_21_days": len(most_within(near, 21)) >= 4,
        "spread_over_places_or_people": len(places) >= 3 or len(people) >= 3,
        "moved_out_within_7_days": moved,
    }


def layering(f: Facts) -> tuple[bool, dict]:
    """Money passed quickly through several of our accounts, then abroad."""
    own = {
        a
        for p in f.payments
        for a in (p["originator_account_id"], p["beneficiary_account_id"])
        if a
    }
    holders = {f.owner(a)["customer_id"] for a in own}
    hops = [
        p
        for p in f.payments
        if p["originator_account_id"] and p["transaction_type"] in ("WIRE", "INTERNAL_TRANSFER")
    ]
    quick = all(
        any(
            r["beneficiary_account_id"] == h["originator_account_id"]
            and timedelta(0) < h["ts"] - r["ts"] <= timedelta(hours=48)
            for r in f.payments
        )
        for h in hops
    )
    foreign_exit = [p for p in f.outgoing() if p["beneficiary_country_code"] != "US"]
    inflow = usd(f.incoming())
    short = bool(f.payments) and f.payments[-1]["ts"] - f.payments[0]["ts"] <= timedelta(days=9)
    return len(hops) >= 2, {
        "three_own_accounts": len(own) >= 3,
        "two_different_holders": len(holders) >= 2,
        "every_hop_within_48_hours": quick,
        "most_money_leaves_abroad": usd(foreign_exit) >= 0.8 * inflow,
        "finished_within_9_days": short,
    }


def money_mule(f: Facts) -> tuple[bool, dict]:
    """New accounts take money from several strangers and quickly send nearly all of it to one place."""
    if not f.payments:
        return False, {"payments_found": False}
    accounts = sorted(
        {p["beneficiary_account_id"] for p in f.incoming() if p["beneficiary_account_id"]}
    )
    first = f.payments[0]["ts"].date()
    opened = [
        f.data.one("SELECT opened_date FROM silver_account WHERE account_id = ?", a)
        for a in accounts
    ]
    targets, forwards, senders = [], [], []
    for account in accounts:
        arrivals = [p for p in f.incoming() if p["beneficiary_account_id"] == account]
        departures = [p for p in f.payments if p["originator_account_id"] == account]
        quick = [
            d
            for d in departures
            if any(timedelta(0) < d["ts"] - a["ts"] <= timedelta(hours=48) for a in arrivals)
        ]
        biggest = max(
            {d["beneficiary_counterparty_id"] for d in quick} or {None},
            key=lambda t: usd([d for d in quick if d["beneficiary_counterparty_id"] == t]),
        )
        targets.append({d["beneficiary_counterparty_id"] for d in quick})
        forwards.append(
            usd([d for d in quick if d["beneficiary_counterparty_id"] == biggest])
            >= 0.8 * usd(arrivals)
        )
        senders.append(len({source_of(a) for a in arrivals}) >= 2)
    common = set.intersection(*targets) - {None} if targets else set()
    new = all(
        (first - date.fromisoformat(o)).days <= 200 for o in opened
    )  # opened in about the last six months
    return len(accounts) >= 3, {
        "new_accounts": new,
        "several_unrelated_senders_each": bool(senders) and all(senders),
        "most_forwarded_within_48_hours": bool(forwards) and all(forwards),
        "one_common_destination": bool(common),
    }


def funnel(f: Facts) -> tuple[bool, dict]:
    """Many sources pay one account, which quickly sends nearly everything to one or two places."""
    if not f.incoming():
        return False, {"money_received": False}
    arrivals = f.incoming()
    leaving = [
        p for p in f.outgoing() if timedelta(0) < p["ts"] - arrivals[-1]["ts"] <= timedelta(days=3)
    ]
    cash = [p for p in arrivals if p["transaction_type"] == "CASH_DEPOSIT"]
    regions = {
        f.data.one("SELECT region FROM silver_location WHERE location_id = ?", p["location_id"])
        for p in cash
    }
    sources = {source_of(p) for p in arrivals}
    return len(arrivals) >= 6 and len(sources) >= 4, {
        "eight_receipts_within_14_days": len(most_within(arrivals, 14)) >= 8,
        "six_different_sources": len(sources) >= 6,
        "cash_from_three_regions_when_cash": not cash or len(regions) >= 3,
        "leaves_within_3_days": usd(leaving) >= 0.8 * usd(arrivals),
        "to_one_or_two_destinations": len({p["beneficiary_counterparty_id"] for p in f.outgoing()})
        <= 2,
    }


def shell_company(f: Facts) -> tuple[bool, dict]:
    """A thin company that large sums pass straight through, with no running costs."""
    if not f.payments:
        return False, {"payments_found": False}
    accounts = {
        a
        for p in f.payments
        for a in (p["originator_account_id"], p["beneficiary_account_id"])
        if a
    }
    owners = [f.owner(a)["business_id"] for a in accounts]
    if not all(owners):
        return False, {"company_accounts_only": False}
    companies = [f.business(company) for company in owners]
    first = f.payments[0]["ts"].date()

    def thin(company: dict) -> bool:
        """Output: True for very few staff plus a young company or a shared address."""
        age = (first - date.fromisoformat(company["incorporation_date"])).days
        shared = f.data.one(
            "SELECT count(*) FROM silver_business WHERE registered_address_token = ?",
            company["registered_address_token"],
        )
        return company["employee_count"] <= 3 and (age <= 720 or shared >= 2)

    arrivals = [p for p in f.incoming() if p["amount_usd"] >= 15000]
    departures = [p for p in f.outgoing() if p["amount_usd"] >= 15000]
    quick = [
        d
        for d in departures
        if any(timedelta(0) < d["ts"] - a["ts"] <= timedelta(days=5) for a in arrivals)
    ]
    running = [p for p in f.outgoing() if f.category(p) in ("PAYROLL", "UTILITIES")]
    return all(thin(c) for c in companies), {
        "large_sums_in_and_out": len(arrivals) >= 2 and len(departures) >= 2,
        "passes_straight_through": usd(quick) >= 0.8 * usd(arrivals) > 0,
        "no_running_costs": not running,
    }


def trade_based(f: Facts) -> tuple[bool, dict]:
    """Invoices paid in full although the price is far too high or the goods did not move."""
    invoices = f.records("INVOICE", "silver_trade_invoice", "invoice_id")
    shipments = f.records("SHIPMENT", "silver_shipment", "shipment_id")
    paid, odd = 0, 0
    for invoice in invoices:
        total = usd([p for p in f.payments if p["invoice_id"] == invoice["invoice_id"]])
        high = f.data.one(
            "SELECT reference_price_high_usd FROM silver_commodity WHERE hs_code = ?",
            invoice["hs_code"],
        )
        delivered = sum(
            s["shipped_quantity"]
            for s in shipments
            if s["invoice_id"] == invoice["invoice_id"] and s["shipment_status"] == "DELIVERED"
        )
        mismatch = invoice["unit_price"] > 1.4 * high or delivered < 0.5 * invoice["quantity"]
        paid += total >= 0.9 * invoice["total_amount"]
        odd += mismatch and total >= 0.9 * invoice["total_amount"]
    return paid >= 1, {
        "two_invoices_paid_in_full": paid >= 2,
        "two_paid_with_price_or_goods_mismatch": odd >= 2,
    }


def cash_intensive(f: Facts) -> tuple[bool, dict]:
    """Far more cash than the business should take in, without matching purchases, then moved away."""
    if not any(p["transaction_type"] == "CASH_DEPOSIT" for p in f.payments):
        return False, {"cash_paid_in": False}
    cash = [p for p in f.payments if p["transaction_type"] == "CASH_DEPOSIT"]
    company = f.owner(cash[0]["beneficiary_account_id"])["business_id"]
    expected = f.business(company)["expected_monthly_cash_usd"] if company else None
    if expected is None:
        return False, {"business_that_expects_cash": False}
    month = usd(max((most_within(cash, 30), cash[:1]), key=len))
    supplier = usd(
        [p for p in f.outgoing() if f.category(p) in ("IMPORT_EXPORT", "GENERAL_RETAIL")]
    )
    other = usd(
        [
            p
            for p in f.outgoing()
            if f.category(p) not in ("IMPORT_EXPORT", "GENERAL_RETAIL", "PAYROLL", "UTILITIES")
        ]
    )
    return month >= 2 * expected, {
        "cash_two_and_a_half_times_expected": month >= 2.5 * expected,
        "purchases_do_not_follow_cash": supplier < 0.25 * usd(cash),
        "most_cash_moved_elsewhere": other >= 0.6 * usd(cash),
    }


def crypto_cycling(f: Facts) -> tuple[bool, dict]:
    """Bank money into crypto, across several wallets, and back within days."""
    on = [p for p in f.payments if p["transaction_type"] == "CRYPTO_ONRAMP"]
    off = [p for p in f.payments if p["transaction_type"] == "CRYPTO_OFFRAMP"]
    if not on or not off:
        return False, {"bought_and_sold": False}
    events = f.records("CRYPTO_EVENT", "silver_crypto_event", "crypto_event_id")
    wallet_ids = {w for e in events for w in (e["from_wallet_id"], e["to_wallet_id"]) if w}
    kinds = {
        w: f.data.one("SELECT service_category FROM silver_crypto_wallet WHERE wallet_id = ?", w)
        for w in wallet_ids
    }
    moves = sum(e["event_type"] == "TRANSFER" for e in events)
    return True, {
        "back_within_12_days": off[-1]["ts"] - on[0]["ts"] <= timedelta(days=12),
        "most_money_returns": usd(off) >= 0.7 * usd(on),
        "two_or_more_non_exchange_wallets": sum(k != "EXCHANGE" for k in kinds.values()) >= 2,
        "mixer_or_three_moves": "MIXING_SERVICE" in kinds.values() or moves >= 3,
    }


def real_estate(f: Facts) -> tuple[bool, dict]:
    """Property far above declared income, paid for by several unrelated outside sources."""
    buys = [p for p in f.outgoing() if f.category(p) == "REAL_ESTATE"]
    if not buys:
        return False, {"property_bought": False}
    purchase = buys[-1]
    income = f.kyc(f.owner(purchase["originator_account_id"])["customer_id"])[
        "declared_annual_income_usd"
    ]
    funds = [
        p
        for p in f.incoming()
        if timedelta(0) < purchase["ts"] - p["ts"] <= timedelta(days=30)
        and f.category(p) != "REAL_ESTATE"
    ]
    by_source = {
        s: usd([p for p in funds if source_of(p) == s]) for s in {source_of(p) for p in funds}
    }
    return purchase["amount_usd"] >= income, {
        "three_or_more_sources": len(by_source) >= 3,
        "no_single_main_source": bool(by_source) and max(by_source.values()) < 0.7 * usd(funds),
        "sources_cover_most_of_the_price": usd(funds) >= 0.7 * purchase["amount_usd"],
    }


def luxury_asset(f: Facts) -> tuple[bool, dict]:
    """Several high-value purchases far above expected activity, funded just before by cash or third parties."""
    buys = [p for p in f.outgoing() if f.category(p) in LUXURY]
    if not buys:
        return False, {"goods_bought": False}
    volume = f.kyc(f.owner(buys[0]["originator_account_id"])["customer_id"])[
        "expected_monthly_volume_usd"
    ]
    before = [
        p for p in f.incoming() if timedelta(0) < buys[0]["ts"] - p["ts"] <= timedelta(days=14)
    ]
    cash = [p for p in before if p["transaction_type"] == "CASH_DEPOSIT"]
    others = [p for p in before if p["originator_counterparty_id"]]
    unusual = usd(cash) + (usd(others) if len({source_of(p) for p in others}) >= 2 else 0)
    return usd(buys) >= 3 * volume, {
        "two_purchases_within_21_days": len(most_within(buys, 21)) >= 2,
        "funded_by_cash_or_third_parties": unusual >= 0.6 * usd(buys),
    }


def hawala(f: Facts) -> tuple[bool, dict]:
    """Repeated rounds of collecting from many people and sending about the same total abroad, without trade papers."""
    settlements = [
        p
        for p in f.outgoing()
        if p["beneficiary_country_code"] != "US"
        and f.category(p) in ("MONEY_SERVICES", "IMPORT_EXPORT")
    ]
    rounds, previous = 0, datetime.min.replace(tzinfo=UTC)
    for payment in settlements:
        collected = [
            p
            for p in f.incoming()
            if previous < p["ts"] < payment["ts"] and payment["ts"] - p["ts"] <= timedelta(days=7)
        ]
        if (
            len({source_of(p) for p in collected}) >= 4
            and payment["ts"] - collected[-1]["ts"] <= timedelta(days=3)
            and 0.8 <= payment["amount_usd"] / usd(collected) <= 1.05
        ):
            rounds += 1
        previous = payment["ts"]
    surface = len({source_of(p) for p in f.incoming()}) >= 4 and bool(
        [p for p in f.payments if p["originator_account_id"]]
    )
    return surface, {
        "two_collect_and_send_rounds": rounds >= 2,
        "no_trade_documents": not any(p["invoice_id"] for p in f.payments),
    }


def sanctions_evasion(f: Facts) -> tuple[bool, dict]:
    """A party resembling a listed name, plus a switch to a front party or a listed-like controller using a go-between."""
    if not any(p["originator_account_id"] for p in f.payments):
        return False, {"money_paid_out": False}
    listed = [
        dict(r)
        for r in f.data.rows("SELECT * FROM silver_watchlist_entry WHERE listed_name IS NOT NULL")
    ]
    last = f.payments[-1]["event_date"]

    def listings(name: str) -> list[str]:
        """Every date on which a similar name was listed. An unrelated list entry can look alike by chance."""
        return [
            e["listed_date"]
            for e in listed
            if e["listed_date"] <= last
            and SequenceMatcher(None, name.lower(), e["listed_name"].lower()).ratio() >= NAME_MATCH
        ]

    paid = {
        p["beneficiary_counterparty_id"]: f.party(p["beneficiary_counterparty_id"])
        for p in f.outgoing()
    }
    dates = {
        pid: [p["event_date"] for p in f.outgoing() if p["beneficiary_counterparty_id"] == pid]
        for pid in paid
    }
    paying = next(p["originator_account_id"] for p in f.payments if p["originator_account_id"])
    company = f.owner(paying)["business_id"]
    controllers = [
        f.business(r[0])
        for r in f.data.rows(
            "SELECT owner_business_id FROM silver_business_ownership WHERE business_id = ? AND owner_business_id IS NOT NULL",
            company,
        )
    ]
    switched, similar = False, False
    for party_id, party in paid.items():
        for on in listings(party["display_name"]):
            similar = True
            stopped = any(d < on for d in dates[party_id]) and not any(
                d > on for d in dates[party_id]
            )
            front = any(
                pid != party_id
                and other["bank_identifier_token"] == party["bank_identifier_token"]
                and min(dates[pid]) > on
                for pid, other in paid.items()
            )
            switched = switched or (stopped and front)
    controlled = False
    for controller in controllers:
        for on in listings(controller["legal_name"]):
            similar = True
            risky = [
                p
                for p in f.outgoing()
                if p["event_date"] > on
                and not p["invoice_id"]
                and f.data.one(
                    "SELECT jurisdiction_risk FROM silver_country WHERE country_code = ?",
                    p["beneficiary_country_code"],
                )
                == "HIGH"
            ]
            controlled = controlled or len(risky) >= 2
    return similar, {"switched_to_a_front_or_uses_a_go_between": switched or controlled}


CHECKS = {
    "STRUCTURING": structuring,
    "LAYERING": layering,
    "MONEY_MULE": money_mule,
    "FUNNEL_ACCOUNT": funnel,
    "SHELL_COMPANY": shell_company,
    "TRADE_BASED": trade_based,
    "CASH_INTENSIVE": cash_intensive,
    "CRYPTO_CYCLING": crypto_cycling,
    "REAL_ESTATE": real_estate,
    "LUXURY_ASSET": luxury_asset,
    "HAWALA": hawala,
    "SANCTIONS_EVASION": sanctions_evasion,
}


def examine(data: Dataset, margin_days: int | None = None) -> list[Finding]:
    """Input: a loaded dataset with its answer key. Output: one finding per scenario.

    With margin_days None each story is judged on the payments the answer key lists. With a number, on
    every payment of the story's accounts from that many days before it to that many days after.
    """
    findings = []
    for row in data.rows(
        "SELECT scenario_id, typology_code, is_illicit FROM eval_scenario ORDER BY typology_code, scenario_id"
    ):
        facts = (
            Facts(data, row["scenario_id"])
            if margin_days is None
            else WholeAccountFacts(data, row["scenario_id"], margin_days)
        )
        surface, indicators = CHECKS[row["typology_code"]](facts)
        findings.append(
            Finding(
                row["scenario_id"],
                row["typology_code"],
                bool(row["is_illicit"]),
                surface,
                indicators,
            )
        )
    return findings
