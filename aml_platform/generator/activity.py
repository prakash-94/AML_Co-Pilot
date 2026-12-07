"""The ledger of one batch. Normal behaviour and planted patterns both write through here, so they obey
the same payment rules and look the same in the files (design rule L2).
"""

from datetime import datetime, time, timedelta

from aml_platform.generator import posting
from aml_platform.generator.population import Account, Cell, Counterparty, Customer, Device
from aml_platform.generator.reference import HOME_COUNTRY
from aml_platform.generator.seeded import code, opaque_id, stream

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
CASH_TYPES = ("CASH_DEPOSIT", "CASH_WITHDRAWAL")
ONLINE_CHANNELS = ("ONLINE", "MOBILE", "API")
ATM_DEPOSIT_SHARE = (
    1 / 3
)  # share of cash deposits made at a machine, for normal and planted cash alike
CHANNELS = {
    "WIRE": ("ONLINE", "ONLINE", "BRANCH"),
    "ACH": ("ONLINE", "API"),
    "CARD_PURCHASE": ("MOBILE", "ONLINE"),
    "INTERNAL_TRANSFER": ("MOBILE", "ONLINE"),
    "CHECK": ("BRANCH", "MOBILE"),
    "CRYPTO_ONRAMP": ("ONLINE", "MOBILE", "API"),
    "CRYPTO_OFFRAMP": ("ONLINE", "MOBILE", "API"),
    "CASH_DEPOSIT": ("BRANCH", "BRANCH", "ATM"),
    "CASH_WITHDRAWAL": ("ATM", "ATM", "BRANCH"),
}
ASSET_PRICES = {
    "SYNCOIN": 30000.0,
    "SYNETH": 2000.0,
    "SYNSTABLE": 1.0,
}  # invented assets with made-up prices
REFERENCE_TEXTS = (
    None,
    None,
    None,
    "invoice payment",
    "monthly payment",
    "thanks",
    "rent",
    "services",
    "deposit",
    "transfer",
    "order",
)


class GenerationError(RuntimeError):
    """The generator was asked to create something that would break the data rules."""


DAY_PEAK_HOUR = 13  # payments are most common early in the afternoon


def hour_of(share_of_day: float) -> float:
    """Input: a position within a day, 0 to 1. Output: an hour that follows the bank's daily rhythm.

    It never reorders two times on the same day. Normal and planted payments both use this rhythm, so the
    hour of a payment says nothing about whether it was planted.
    """
    if share_of_day < DAY_PEAK_HOUR / 24:
        return (share_of_day * 24 * DAY_PEAK_HOUR) ** 0.5
    return 24 - ((1 - share_of_day) * 24 * (24 - DAY_PEAK_HOUR)) ** 0.5


def stamp(moment: datetime) -> str:
    """Input: a time. Output: the text form used in the files (UTC)."""
    return moment.strftime(TIME_FORMAT)


class Ledger:
    """Collects the money movements and related events of one batch.

    Keys starting with an underscore are working notes; they are dropped before anything is written.
    """

    def __init__(self, cell: Cell):
        """Input: the batch's people and things. Starts with no activity."""
        self.cell, self.cfg = cell, cell.cfg
        self.rng = stream(cell.cfg.seed, "ledger", cell.batch)
        self.payments: list[dict] = []
        self.sessions: list[dict] = []
        self.invoices: list[dict] = []
        self.shipments: list[dict] = []
        self.crypto_events: list[dict] = []
        self.watchlist: list[dict] = []
        self.records: list[dict] = []  # answer key: which records belong to which planted scenario
        self.scenario_id: str | None = None
        self.by_account: dict[str, list[dict]] = {}

    def moment(self, day: int, hour: int | None = None) -> datetime:
        """Input: days from the period start and an optional hour. Output: a time on that day, mostly in daytime."""
        if hour is None:
            return self.at_position(day + self.rng.random())
        clock = time(min(hour, 23), self.rng.randrange(60), self.rng.randrange(60))
        return datetime.combine(self.cfg.day(day), clock)

    def at_position(self, position: float) -> datetime:
        """Input: a point on the timeline in days (2.5 is halfway through day 2). Output: the matching time.

        A later position never gives an earlier time.
        """
        day = int(position)
        seconds = int(min(hour_of(position - day), 23.999) * 3600)
        return datetime.combine(self.cfg.day(day), time(0)) + timedelta(seconds=seconds)

    def day_of(self, moment: datetime) -> int:
        """Input: a time. Output: its day number from the period start."""
        return (moment.date() - self.cfg.period_start).days

    def _record(self, record_type: str, record_id: str, step: str | None) -> None:
        """Adds a record to the answer key when a planted scenario is being written."""
        if self.scenario_id:
            self.records.append(
                {
                    "scenario_id": self.scenario_id,
                    "record_type": record_type,
                    "record_id": record_id,
                    "step_role": step,
                }
            )

    def session(
        self,
        moment: datetime,
        customer: Customer,
        account: Account | None,
        event: str,
        channel: str,
        device: Device | None = None,
        step: str | None = None,
    ) -> dict:
        """Input: who, when and how. Output: one online session row."""
        row = {
            "session_id": opaque_id(self.cfg.seed, "SES", self.cell.batch, len(self.sessions)),
            "customer_id": customer.customer_id,
            "account_id": account.account_id if account else None,
            "device_id": (device or self.rng.choice(customer.devices)).device_id,
            "ip_id": self.rng.choice(customer.ips).ip_id,
            "session_ts": stamp(moment),
            "channel": channel if channel in ONLINE_CHANNELS else "ONLINE",
            "event_type": event,
        }
        self.sessions.append(row)
        self._record("SESSION", row["session_id"], step)
        return row

    def _check_account(self, account: Account, day: int) -> None:
        """Raises GenerationError when money would move on an account before it was opened."""
        if day < account.opened_day:
            raise GenerationError(
                f"payment on day {day} for an account opened on day {account.opened_day}"
            )

    def payment(
        self,
        moment: datetime,
        kind: str,
        usd: float,
        source=None,
        target=None,
        *,
        channel: str | None = None,
        location=None,
        conductor: str | None = None,
        invoice: str | None = None,
        status: str = "COMPLETED",
        reversal_of: str | None = None,
        session: bool | None = None,
        device: Device | None = None,
        step: str | None = None,
        amount_text: str | None = None,
    ) -> dict:
        """Records one movement of money.

        Input: time, type, US-dollar size, and the two sides (an Account, a Counterparty or None for cash).
        Output: the payment row. Raises GenerationError for a time outside the period or before an account opened.
        """
        day = self.day_of(moment)
        if not 0 <= day < self.cfg.period_days:
            raise GenerationError(f"payment on day {day} is outside the period")
        ours = [side for side in (source, target) if isinstance(side, Account)]
        for account in ours:
            self._check_account(account, day)
        currency = ours[0].currency
        amount = (
            amount_text
            or f"{max(0.01, round(usd / self.cell.ref.rate(currency, moment.date()), 2)):.2f}"
        )
        channel = channel or self.rng.choice(CHANNELS[kind])
        if kind in CASH_TYPES and location is None:
            location = self.rng.choice(
                self.cell.ref.places("ATM" if channel == "ATM" else "BRANCH")
            )
        if kind in CASH_TYPES:
            channel = location.location_type
        # Drawn here, before the row's other random values: the order of draws is part of every earlier dataset.
        hours = None if status == "REJECTED" else self.rng.randint(0, 6)
        row = {
            "transaction_id": opaque_id(self.cfg.seed, "TXN", self.cell.batch, len(self.payments)),
            "event_ts": stamp(moment),
            "posted_ts": None,  # set below: how long recording takes depends on the profile
            "transaction_type": kind,
            "channel": channel,
            "amount": amount,
            "currency_code": currency,
            "originator_account_id": source.account_id if isinstance(source, Account) else None,
            "originator_counterparty_id": source.counterparty_id
            if isinstance(source, Counterparty)
            else None,
            "beneficiary_account_id": target.account_id if isinstance(target, Account) else None,
            "beneficiary_counterparty_id": target.counterparty_id
            if isinstance(target, Counterparty)
            else None,
            "originator_country_code": self._country(source),
            "beneficiary_country_code": self._country(target),
            "location_id": location.location_id if location else None,
            "conductor_id_number": conductor,
            "session_id": None,
            "invoice_id": invoice,
            "reference_text": self.rng.choice(REFERENCE_TEXTS),
            "transaction_status": status,
            "reversal_of_transaction_id": reversal_of,
            "_day": day,
            "_moment": moment,
            "_source": source,
            "_target": target,
            "_usd": usd,
        }
        if hours is not None:
            soon = moment + timedelta(hours=hours)
            if self.cfg.profile == "c6":  # realistic, sometimes late, recording (D-152)
                slow = any(getattr(side, "bank_identifier", None) in posting.SLOW_BANKS for side in (source, target))
                recorded = posting.posted(self.cfg, row["transaction_id"], moment, soon, slow)
            else:
                recorded = min(soon, datetime.combine(self.cfg.period_end, time(23, 59, 59)))
            row["posted_ts"] = stamp(recorded)
        online = (
            channel in ONLINE_CHANNELS
            and isinstance(source, Account)
            and source.account_id in self.cell.accounts
        )
        if (
            online
            and reversal_of is None
            and (
                device is not None or (session if session is not None else self.rng.random() < 0.55)
            )
        ):
            before = max(
                moment - timedelta(minutes=self.rng.randint(1, 15)),
                datetime.combine(moment.date(), time(0)),
            )
            row["session_id"] = self.session(
                before, self.cell.owner_of(source), source, "PAYMENT_START", channel, device, step
            )["session_id"]
        for side in (source, target):
            if isinstance(side, Counterparty):
                side.paid_from_day = (
                    day if side.paid_from_day is None else min(day, side.paid_from_day)
                )
        self.payments.append(row)
        for account in ours:
            self.by_account.setdefault(account.account_id, []).append(row)
        self._record("TRANSACTION", row["transaction_id"], step)
        return row

    @staticmethod
    def _country(side) -> str | None:
        """Input: a payment side. Output: its country (our accounts are held in the home country)."""
        if side is None:
            return None
        return side.country if isinstance(side, Counterparty) else HOME_COUNTRY

    def reverse(self, original: dict, moment: datetime) -> dict:
        """Input: an earlier non-cash payment and a later time. Output: the payment that undoes it."""
        original["transaction_status"] = "REVERSED"
        undo = self.payment(
            moment,
            original["transaction_type"],
            original["_usd"],
            original["_target"],
            original["_source"],
            reversal_of=original["transaction_id"],
            amount_text=original["amount"],
        )
        if self.cfg.profile == "c6" and original["posted_ts"] and undo["posted_ts"] < original["posted_ts"]:
            undo["posted_ts"] = original["posted_ts"]  # the bank cannot record the undoing before the payment itself
        return undo

    def invoice(
        self,
        day: int,
        seller_id: str,
        buyer_id: str,
        hs_code: str,
        quantity: float,
        unit_price: float,
        step: str | None = None,
    ) -> dict:
        """Input: who sold what to whom. Output: one trade invoice row, in US dollars."""
        row = {
            "invoice_id": opaque_id(self.cfg.seed, "INV", self.cell.batch, len(self.invoices)),
            "invoice_number": "SYN-INV-" + code(self.rng, 8),
            "issue_date": self.cfg.day(day).isoformat(),
            "seller_business_id": seller_id,
            "buyer_business_id": buyer_id,
            "hs_code": hs_code,
            "quantity": f"{quantity:.3f}",
            "unit_price": f"{unit_price:.4f}",
            "total_amount": f"{round(quantity, 3) * round(unit_price, 4):.2f}",
            "currency_code": "USD",
        }
        self.invoices.append(row)
        self._record("INVOICE", row["invoice_id"], step)
        return row

    def shipment(
        self,
        invoice: dict,
        ship_day: int,
        quantity: float,
        origin: str,
        destination: str,
        status: str = "DELIVERED",
        step: str | None = None,
    ) -> dict:
        """Input: an invoice and what was moved. Output: one shipment row. Arrival is empty until delivered."""
        arrival = min(ship_day + self.rng.randint(3, 25), self.cfg.period_days - 1)
        row = {
            "shipment_id": opaque_id(self.cfg.seed, "SHP", self.cell.batch, len(self.shipments)),
            "invoice_id": invoice["invoice_id"],
            "bill_of_lading_ref": "SYN-BL-" + code(self.rng, 8),
            "ship_date": self.cfg.day(ship_day).isoformat(),
            "arrival_date": self.cfg.day(max(arrival, ship_day)).isoformat()
            if status == "DELIVERED"
            else None,
            "origin_country_code": origin,
            "destination_country_code": destination,
            "transport_mode": self.rng.choice(("SEA", "SEA", "AIR", "ROAD", "RAIL")),
            "shipped_quantity": f"{quantity:.3f}",
            "declared_value_usd": f"{quantity * float(invoice['unit_price']):.2f}",
            "shipment_status": status,
        }
        self.shipments.append(row)
        self._record("SHIPMENT", row["shipment_id"], step)
        return row

    def crypto(
        self,
        moment: datetime,
        kind: str,
        from_wallet,
        to_wallet,
        asset: str,
        value_usd: float,
        *,
        received_asset: str | None = None,
        linked: str | None = None,
        step: str | None = None,
    ) -> dict:
        """Input: a crypto movement or conversion and its US-dollar value. Output: one crypto event row."""
        row = {
            "crypto_event_id": opaque_id(
                self.cfg.seed, "CRY", self.cell.batch, len(self.crypto_events)
            ),
            "event_ts": stamp(moment),
            "event_type": kind,
            "from_wallet_id": from_wallet.wallet_id if from_wallet else None,
            "to_wallet_id": to_wallet.wallet_id if to_wallet else None,
            "asset_symbol": asset,
            "quantity": f"{value_usd / ASSET_PRICES[asset]:.18f}",
            "received_asset_symbol": received_asset,
            "received_quantity": f"{value_usd * 0.995 / ASSET_PRICES[received_asset]:.18f}"
            if received_asset
            else None,
            "value_usd": f"{value_usd:.2f}",
            "chain_tx_hash": "SYNTX-" + code(self.rng, 24),
            "linked_transaction_id": linked,
        }
        self.crypto_events.append(row)
        self._record("CRYPTO_EVENT", row["crypto_event_id"], step)
        return row
