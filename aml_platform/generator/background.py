"""Normal behaviour. It deliberately includes the things a laundering pattern also uses (cash near the
reporting limit, money sent abroad, crypto, invoices, shared devices, large purchases, quick spending),
so that no single one of them gives the answer away (design rule L6).

It fills each batch up to its exact number of payments. It knows nothing about planted patterns.
"""

from datetime import timedelta

from aml_platform.generator import prices, rhythm
from aml_platform.generator.activity import GenerationError, Ledger
from aml_platform.generator.population import (
    Account,
    Customer,
    account_facts,
    primary_account_index,
)
from aml_platform.generator.reference import COMMODITIES, HOME_COUNTRY, TRADE_INDUSTRIES
from aml_platform.generator.seeded import code, stream

ROUND_SHARE = 0.07  # of amounts are round figures, as real payments often are; the others have cents
LAST_ROW_ROOM = (
    2  # an event may add two payments, so near the quota only single-payment events are used
)


def neighbour_partner(rng, cfg, part: int, own_index: int) -> tuple[int, bool]:
    """Input: a random stream, the recipe, a part counted from 0 and a customer of that part.

    Output: (the other customer, True when the money comes FROM that customer). See D-082.
    Usually someone in the same part. Sometimes someone in the part just before, and then the money goes
    either way with equal chance. So neighbouring parts send each other about the same amount, and no
    part gains simply by being old. The new part writes both directions: older files never change.
    """
    first = part * cfg.customers
    if part and rng.random() < cfg.neighbour_share:
        return first - cfg.customers + rng.randrange(cfg.customers), rng.random() < 0.5
    index = first + rng.randrange(cfg.customers)
    if index == own_index:
        index = first + (index - first + 1) % cfg.customers
    return index, False


class _Background:
    """Writes normal events for one batch."""

    def __init__(self, ledger: Ledger):
        """Input: the ledger to write into."""
        self.ledger, self.cell, self.cfg = ledger, ledger.cell, ledger.cfg
        self.rng = stream(self.cfg.seed, "background", self.cell.batch)
        self.parties = {}
        self.turns: dict[tuple, int] = {}  # (customer, kind of regular payment) -> how many have been written (c6)

    # ── helpers ──
    def party(
        self,
        category: str | None = None,
        party_type: str | None = None,
        foreign: bool | None = None,
    ):
        """Output: a random outside party of this batch that matches the filters."""
        key = (category, party_type, foreign)
        if key not in self.parties:
            self.parties[key] = self.cell.parties(category, party_type, foreign)
        return self.rng.choice(self.parties[key])

    def account(self, customer: Customer) -> Account:
        """Output: one of the customer's accounts, usually the first."""
        return customer.primary if self.rng.random() < 0.75 else self.rng.choice(customer.accounts)

    def day(self, *accounts: Account) -> int:
        """Output: a random day in the period on which every given account is open."""
        first = max(0, *(a.opened_day for a in accounts))
        return self.rng.randint(first, self.cfg.period_days - 1)

    def money(self, low: float, high: float, typical: float) -> float:
        """Output: an amount between low and high, usually near typical. Some are round, as real payments often are."""
        amount = self.rng.triangular(low, high, typical)
        if self.rng.random() < ROUND_SHARE:
            return float(max(10, round(amount, -1)))
        return round(amount, 2)

    def pay(self, kind: str, usd: float, source=None, target=None, on: int | None = None, **extra):
        """Output: one payment on a random day when the accounts involved are open (or on the day given)."""
        accounts = [s for s in (source, target) if isinstance(s, Account)]
        day = self.day(*accounts) if on is None else on
        hour = None
        if self.cfg.profile == "c6":  # the bank's calendar rhythm: when, never how many (D-153)
            if on is None:
                day = rhythm.settle(self.cfg, self.rng, kind, day, max(0, *(a.opened_day for a in accounts)), self.cfg.period_days - 1)
            personal = isinstance(source, Account) and source.account_type != "BUSINESS"
            hour = rhythm.hour(self.rng, kind, personal)
        return self.ledger.payment(self.ledger.moment(day, hour), kind, usd, source, target, **extra)

    def regular(self, c: Customer, what: str) -> int | None:
        """Input: a customer and a kind of monthly payment. Output: the day of the next one under c6 (None for DM1 data).

        Months are taken in turn, so one customer's pay or bills spread over the months their account is open.
        """
        if self.cfg.profile != "c6":
            return None
        first, last = max(0, c.primary.opened_day), self.cfg.period_days - 1
        found = rhythm.months(self.cfg, first, last)
        turn = self.turns.get((c.index, what), c.index % len(found))
        self.turns[(c.index, what)] = turn + 1
        for step in range(len(found)):
            month = found[(turn + step) % len(found)]
            if what == "bill":
                own = stream(self.cfg.seed, "bill-day", c.index).randint(*rhythm.BILL_DAYS)
                day = rhythm.bill_day(self.cfg, month, own, first, last)
            else:
                day = rhythm.pay_day(self.cfg, self.rng, month, first, last)
            if day is not None:
                return day
        return None

    # ── events ──
    def salary(self, c: Customer):
        """Pay or pension arriving."""
        monthly = (c.income or c.expected_monthly_volume * 12) / 12
        self.pay("ACH", monthly * self.rng.uniform(0.9, 1.05), self.party("PAYROLL"), c.primary, on=self.regular(c, "salary"))

    def bill(self, c: Customer):
        """A utility or similar bill."""
        amount, account, biller = self.money(25, 450, 110), self.account(c), self.party("UTILITIES")
        day = self.regular(c, "bill")
        if day is not None and day < account.opened_day:
            account = c.primary  # a later second account cannot pay a bill dated before it opened
        self.pay("ACH", amount, account, biller, on=day)

    def card(self, c: Customer):
        """A shop purchase."""
        self.pay(
            "CARD_PURCHASE", self.money(4, 650, 45), self.account(c), self.party("GENERAL_RETAIL")
        )

    def from_person(self, c: Customer):
        """Money from another person."""
        self.pay("ACH", self.money(20, 3500, 180), self.party(party_type="PERSON"), self.account(c))

    def to_person(self, c: Customer):
        """Money to another person."""
        self.pay("ACH", self.money(20, 3000, 150), self.account(c), self.party(party_type="PERSON"))

    def to_customer(self, c: Customer):
        """A transfer to another customer of the bank, possibly in another batch.

        Only customers of this part or an earlier one: later parts may not exist yet, and earlier data
        must never change when a part is added (D-074).
        """
        part, _ = self.cfg.locate(self.cell.batch)
        incoming = False
        if self.cfg.transfers == "neighbour":
            index, incoming = neighbour_partner(self.rng, self.cfg, part, c.index)
        else:
            known = (part + 1) * self.cfg.customers
            index = self.rng.randrange(known)
            if index == c.index:
                index = (index + 1) % known
        target = account_facts(self.cfg, primary_account_index(self.cfg, index))
        amount, mine = self.money(20, 6000, 250), self.account(c)
        other = self.cell.accounts.get(target.account_id, target)
        source, destination = (other, mine) if incoming else (mine, other)
        self.pay("INTERNAL_TRANSFER", amount, source, destination)

    def own_transfer(self, c: Customer):
        """Money moved between the customer's own accounts; sometimes moved back soon after."""
        if len(c.accounts) < 2:
            self.card(c)
            return
        source, target = self.rng.sample(c.accounts, 2)
        self.pay("INTERNAL_TRANSFER", self.money(100, 20000, 900), source, target)

    def cash_in(self, c: Customer):
        """Cash paid in. A few innocent deposits are just under the 10,000 reporting limit."""
        if self.rng.random() < 0.07:
            amount = self.money(7000, 9990, 8800)
        elif c.business and c.business.expected_cash:
            amount = self.money(300, 9500, min(9000, c.business.expected_cash / 4))
        else:
            amount = self.money(20, 4000, 200)
        conductor = (
            "SYN-CND-" + code(self.rng, 8) if c.is_business and self.rng.random() < 0.3 else None
        )
        self.pay("CASH_DEPOSIT", amount, None, c.primary, conductor=conductor)

    def cash_out(self, c: Customer):
        """Cash taken out."""
        self.pay("CASH_WITHDRAWAL", self.money(20, 900, 100), self.account(c), None)

    def cheque(self, c: Customer):
        """A cheque paid out."""
        self.pay(
            "CHECK", self.money(40, 4000, 350), self.account(c), self.party(party_type="PERSON")
        )

    def abroad(self, c: Customer):
        """An ordinary wire to or from another country."""
        other = self.party(
            party_type=self.rng.choice(("PERSON", "FINANCIAL_INSTITUTION")), foreign=True
        )
        amount = self.money(200, 40000 if c.is_business else 12000, 1500)
        source, target = (
            (self.account(c), other) if self.rng.random() < 0.6 else (other, self.account(c))
        )
        self.pay("WIRE", amount, source, target)

    def remittance(self, c: Customer):
        """Money sent through a money service business."""
        self.pay("WIRE", self.money(100, 3500, 400), self.account(c), self.party("MONEY_SERVICES"))

    def large_item(self, c: Customer):
        """A genuine large purchase: property, a car, jewellery or art."""
        category = self.rng.choice(
            ("REAL_ESTATE", "VEHICLES", "VEHICLES", "LUXURY_GOODS", "JEWELLERY", "ART")
        )
        high = 250000 if category == "REAL_ESTATE" else 60000
        self.pay("WIRE", self.money(1500, high, high / 8), c.primary, self.party(category))

    def large_receipt(self, c: Customer):
        """A genuine large inflow: a sale, a gift or a business transfer."""
        source = self.party(
            self.rng.choice(("REAL_ESTATE", "PROFESSIONAL_SERVICES", "OTHER", None))
        )
        self.pay("WIRE", self.money(3000, 90000, 12000), source, c.primary)

    def crypto(self, c: Customer):
        """An ordinary crypto buy or sale through an exchange, sometimes with a transfer afterwards."""
        if not c.wallets:
            self.card(c)
            return
        # c6: any of the customer's wallets, so one a story gave them is used like their others (D-153)
        wallet = self.rng.choice(c.wallets) if self.cfg.profile == "c6" else c.wallets[0]
        exchange = self.party("CRYPTO_SERVICES")
        venue = next(
            w for w in self.cell.wallets if w.owner_counterparty_id == exchange.counterparty_id
        )
        selling = self.rng.random() < 0.3
        amount, asset = self.money(100, 15000, 700), self.rng.choice(("SYNCOIN", "SYNETH"))
        moment = self.ledger.moment(self.day(c.primary))
        if selling:
            payment = self.ledger.payment(moment, "CRYPTO_OFFRAMP", amount, exchange, c.primary)
            self.ledger.crypto(
                moment, "SELL", wallet, venue, asset, amount, linked=payment["transaction_id"]
            )
            return
        payment = self.ledger.payment(moment, "CRYPTO_ONRAMP", amount, c.primary, exchange)
        self.ledger.crypto(
            moment + timedelta(minutes=20),
            "BUY",
            venue,
            wallet,
            asset,
            amount,
            linked=payment["transaction_id"],
        )
        later = moment + timedelta(days=self.rng.randint(1, 20))
        if self.rng.random() < 0.5 and self.ledger.day_of(later) < self.cfg.period_days:
            # A few innocent users send to other wallets, now and then to a mixing service.
            category = (
                "MIXING_SERVICE"
                if self.rng.random() < 0.08
                else self.rng.choice(("UNKNOWN", "EXCHANGE"))
            )
            other = self.rng.choice([w for w in self.cell.wallets if w.category == category])
            self.ledger.crypto(
                later,
                self.rng.choice(("TRANSFER", "TRANSFER", "SWAP")),
                wallet,
                other,
                asset,
                amount * 0.9,
                received_asset="SYNSTABLE",
            )

    def customer_receipt(self, c: Customer):
        """A business being paid by its customers."""
        typical = max(60, (c.business.revenue or 100000) / 600)
        self.pay(
            self.rng.choice(("ACH", "ACH", "WIRE", "CHECK")),
            self.money(30, typical * 8, typical),
            self.party(party_type="PERSON"),
            self.account(c),
        )

    def card_takings(self, c: Customer):
        """Card takings paid in by a payment processor."""
        self.pay("ACH", self.money(200, 12000, 1500), self.party("OTHER"), c.primary)

    def supplier(self, c: Customer):
        """A business paying a supplier or adviser."""
        category = self.rng.choice(
            ("IMPORT_EXPORT", "IMPORT_EXPORT", "PROFESSIONAL_SERVICES", "GENERAL_RETAIL")
        )
        self.pay(
            self.rng.choice(("ACH", "WIRE")),
            self.money(200, 25000, 2200),
            self.account(c),
            self.party(category),
        )

    def payroll(self, c: Customer):
        """A business paying wages through a payroll firm."""
        monthly = max(1500, c.business.employees * 2800)
        self.pay(
            "ACH",
            min(150000, monthly) * self.rng.uniform(0.85, 1.1),
            c.primary,
            self.party("PAYROLL"),
            on=self.regular(c, "payroll"),
        )

    def trade(self, c: Customer):
        """Ordinary invoiced trade: fair prices, with real price swings, part shipments and instalments."""
        partner = self.party("IMPORT_EXPORT")
        buying = self.rng.random() < 0.75
        hs_code = self.rng.choice(list(COMMODITIES))
        price = COMMODITIES[hs_code][2] * (
            self.rng.uniform(1.15, 1.35)
            if self.rng.random() < 0.05
            else self.rng.uniform(0.9, 1.12)
        )
        value = self.money(2000, 45000, 9000)
        quantity = max(1, round(value / price))
        day = self.rng.randint(max(0, c.primary.opened_day), self.cfg.period_days - 31)
        if self.cfg.profile == "c6":  # priced from the range in force that day, with the same spread around it (D-153)
            price *= prices.typical_on(self.cfg, hs_code, self.cfg.day(day)) / COMMODITIES[hs_code][2]
            quantity = max(1, round(value / price))
        seller, buyer = (partner.business, c.business) if buying else (c.business, partner.business)
        invoice = self.ledger.invoice(
            day, seller.business_id, buyer.business_id, hs_code, quantity, price
        )
        origin, destination = (
            (partner.country, HOME_COUNTRY) if buying else (HOME_COUNTRY, partner.country)
        )
        parts = (0.6, 0.4) if self.rng.random() < 0.15 else (1.0,)
        for number, part in enumerate(parts):
            in_transit = self.rng.random() < 0.05
            self.ledger.shipment(
                invoice,
                day + 2 + number * 7,
                quantity * part,
                origin,
                destination,
                "IN_TRANSIT" if in_transit else "DELIVERED",
            )
        instalments = (0.5, 0.5) if self.rng.random() < 0.25 else (1.0,)
        for number, part in enumerate(instalments):
            due = day + 5 + number * 14
            if self.cfg.profile == "c6":
                due = rhythm.settle(self.cfg, self.rng, "WIRE", due, day, self.cfg.period_days - 1)
            moment = self.ledger.moment(due)
            source, target = (c.primary, partner) if buying else (partner, c.primary)
            self.ledger.payment(
                moment,
                "WIRE",
                float(invoice["total_amount"]) * part,
                source,
                target,
                invoice=invoice["invoice_id"],
            )

    def reversal(self, c: Customer):
        """A payment that is later undone."""
        merchant = self.party("GENERAL_RETAIL")
        day = self.rng.randint(max(0, c.primary.opened_day), self.cfg.period_days - 8)
        original = self.ledger.payment(
            self.ledger.moment(day), "CARD_PURCHASE", self.money(10, 500, 60), c.primary, merchant
        )
        self.ledger.reverse(original, self.ledger.moment(day + self.rng.randint(1, 6)))

    def rejected(self, c: Customer):
        """A payment the bank refused."""
        self.pay(
            "ACH",
            self.money(20, 3000, 200),
            self.account(c),
            self.party(party_type="PERSON"),
            status="REJECTED",
        )

    # ── mix ──
    def events_for(self, c: Customer) -> list[tuple]:
        """Output: (event, weight) pairs that fit this customer."""
        common = [
            (self.to_customer, 6),
            (self.own_transfer, 4),
            (self.abroad, 3),
            (self.large_item, 0.7),
            (self.large_receipt, 1.4),
            (self.crypto, 14 if c.wallets else 0),
            (self.reversal, 0.8),
            (self.rejected, 0.5),
        ]
        if not c.is_business:
            cash = 9 if c.occupation == "Self-employed" else 4
            card = 40 if c.occupation == "Student" else 24
            return common + [
                (self.salary, 14),
                (self.bill, 13),
                (self.card, card),
                (self.from_person, 8),
                (self.to_person, 7),
                (self.cash_in, cash),
                (self.cash_out, 6),
                (self.cheque, 2),
                (self.remittance, 1.5),
            ]
        industry = c.business.industry
        return common + [
            (self.customer_receipt, 22),
            (self.card_takings, 10),
            (self.supplier, 14),
            (self.payroll, 6 if c.business.employees else 0),
            (self.bill, 5),
            (self.cash_in, 24 if c.business.expected_cash else 2),
            (self.cash_out, 1),
            (self.trade, 16 if industry in TRADE_INDUSTRIES else 0),
            (self.remittance, 18 if industry == "MONEY_SERVICES" else 0.3),
            (self.from_person, 20 if industry == "MONEY_SERVICES" else 2),
        ]

    def fill(self, quota: int) -> None:
        """Adds normal events until the batch has exactly this many payments. Raises GenerationError when already past it."""
        if len(self.ledger.payments) > quota:
            raise GenerationError(
                f"batch {self.cell.batch}: the planted patterns alone need {len(self.ledger.payments)} payments, "
                f"more than this batch's share of {quota}. Ask for more payments."
            )
        customers = self.cell.customers
        weights = [c.activity_weight * (2.0 if c.is_business else 1.0) for c in customers]
        if self.cfg.profile == "c6":
            # A newcomer must not squeeze a whole period of payments into a few weeks: weigh by the time open (D-150).
            period = self.cfg.period_days
            weights = [w * max(period - max(0, c.primary.opened_day), 1) / period for w, c in zip(weights, customers, strict=True)]
        menus = {c.index: self.events_for(c) for c in customers}
        while len(self.ledger.payments) < quota:
            customer = self.rng.choices(customers, weights=weights)[0]
            events, chances = zip(*menus[customer.index])
            event = self.rng.choices(events, weights=chances)[0]
            if quota - len(self.ledger.payments) < LAST_ROW_ROOM and event in (
                self.reversal,
                self.trade,
            ):
                event = self.card
            event(customer)

    def sign_ins(self, per_customer: float = 2.0) -> None:
        """Adds ordinary sign-ins that are not tied to a payment."""
        for customer in self.cell.customers:
            first = max(0, customer.primary.opened_day)
            for _ in range(self.rng.randint(0, int(per_customer * 2))):
                moment = self.ledger.moment(self.rng.randint(first, self.cfg.period_days - 1))
                event = "PROFILE_CHANGE" if self.rng.random() < 0.04 else "LOGIN"
                self.ledger.session(
                    moment, customer, None, event, self.rng.choice(("ONLINE", "MOBILE"))
                )


def add_background(ledger: Ledger, quota: int) -> None:
    """Input: a ledger and the batch's payment quota. Fills the ledger with normal activity."""
    writer = _Background(ledger)
    writer.fill(quota)
    writer.sign_ins()
