"""The plan of planted patterns and the tools the pattern writers share.

Fairness rule (L4): the illicit scenarios and the innocent look-alikes of one typology draw their
customers from the SAME eligible group, with the same number of customers, in random order. Customer
facts therefore cannot tell the two apart.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from aml_platform.generator import names
from aml_platform.generator.activity import ATM_DEPOSIT_SHARE, GenerationError, Ledger
from aml_platform.generator.config import GENERATOR_VERSION, GeneratorConfig
from aml_platform.generator.population import (
    Account,
    Business,
    Cell,
    Counterparty,
    Customer,
    Device,
    new_business,
    new_party,
    new_wallet,
)
from aml_platform.generator.reference import watchlist_row
from aml_platform.generator.seeded import code, opaque_id, stream

VARIANTS = ("A", "B")
SPLIT_BY_VARIANT = {
    "A": "DEVELOPMENT",
    "B": "HOLDOUT",
}  # variant B is held back and not used to tune detectors
LATEST_START_MARGIN = 62  # days before the period end, so the longest pattern still fits


@dataclass(frozen=True)
class Slot:
    """One scenario to be written: which typology, whether it is laundering, and which variant."""

    number: int
    typology: str
    illicit: bool
    variant: str
    difficulty: str


@dataclass(frozen=True)
class Pattern:
    """How one typology is planted."""

    code: str
    eligible: Callable[
        [Cell, Customer, str], bool
    ]  # (batch, customer, variant): never whether the scenario is illicit
    people: Callable[[str], int]  # how many customers, by variant only
    illicit: Callable[["Context"], None]
    lookalike: Callable[["Context"], None]


def plan(cfg: GeneratorConfig, typology_codes: list[str], part: int = 1) -> dict[int, list[Slot]]:
    """Input: a recipe, typology codes and a part number from 1.

    Output: batch number -> the scenarios that batch of that part must write. Every part gets the same
    number of every typology, and the result never depends on how many parts exist (D-074).
    Each typology's scenarios are shuffled before being dealt to batches, so the batch number cannot
    predict which scenarios are illicit.
    """
    numbers = cfg.part_batches(part)
    batches: dict[int, list[Slot]] = {b: [] for b in numbers}
    per_typology = cfg.illicit_per_typology * (1 + cfg.lookalikes_per_illicit)
    number = (part - 1) * len(typology_codes) * per_typology
    earlier_variants = (part - 1) * cfg.illicit_per_typology
    for position, typology in enumerate(typology_codes):
        slots = []
        for k in range(cfg.illicit_per_typology):
            # Counted over all parts, so a recipe with one story each still uses both variants.
            variant = VARIANTS[(earlier_variants + k) % len(VARIANTS)]
            for illicit in [True] + [False] * cfg.lookalikes_per_illicit:
                difficulty = stream(cfg.seed, "difficulty", number).choice(
                    ("EASY", "MEDIUM", "HARD")
                )
                slots.append(Slot(number, typology, illicit, variant, difficulty))
                number += 1
        # Part 1 keeps its original stream name, so existing data stays exactly the same.
        rng = stream(cfg.seed, "deal", typology, *(() if part == 1 else (part,)))
        rng.shuffle(slots)
        first = (position + rng.randrange(cfg.batches)) % cfg.batches
        for index, slot in enumerate(slots):
            batches[numbers[(first + index) % cfg.batches]].append(slot)
    return batches


class Context:
    """Everything a pattern writer needs for one scenario. Also fills the answer key."""

    def __init__(self, ledger: Ledger, slot: Slot, people: list[Customer]):
        """Input: the ledger, the planned scenario and the customers chosen for it. Picks the start day."""
        self.ledger, self.cell, self.cfg, self.slot, self.people = (
            ledger,
            ledger.cell,
            ledger.cfg,
            slot,
            people,
        )
        self.rng = stream(self.cfg.seed, "scenario", slot.number)
        self.id = opaque_id(self.cfg.seed, "SCN", slot.number)
        self.start = self.rng.randint(
            self.cfg.history_days + 2, self.cfg.period_days - LATEST_START_MARGIN
        )
        self.entities: list[dict] = []
        self._made = 0

    @property
    def hard(self) -> bool:
        """True when this scenario is meant to be harder to tell apart."""
        return self.slot.difficulty == "HARD"

    def at(self, days: float, hour: int | None = None) -> datetime:
        """Input: days after the scenario start (fractions allowed) and a rough hour. Output: a time.

        A whole number without an hour means "some time that day". The hour only shifts the position on the
        timeline; the clock time follows the same daily rhythm as normal payments.
        """
        if hour is None and days == int(days):
            return self.ledger.moment(self.start + int(days))
        return self.ledger.at_position(self.start + days + (hour or 0) / 24)

    def day(self, days: float) -> int:
        """Input: days after the scenario start. Output: the day number in the period."""
        return self.start + int(days)

    def pay(
        self,
        when: datetime,
        kind: str,
        usd: float,
        source=None,
        target=None,
        step: str | None = None,
        **extra,
    ) -> dict:
        """Output: one payment that belongs to this scenario."""
        extra.setdefault("status", "COMPLETED")
        return self.ledger.payment(when, kind, usd, source, target, step=step, **extra)

    def entity(self, entity_type: str, entity_id: str, role: str) -> None:
        """Adds one participant to the answer key (once per entity and role)."""
        row = {
            "scenario_id": self.id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "entity_role": role,
        }
        if row not in self.entities:
            self.entities.append(row)

    def customer(self, customer: Customer, role: str, *accounts: Account) -> Account:
        """Records a participating customer and the accounts used. Output: the first of those accounts."""
        used = accounts or (customer.primary,)
        self.entity("CUSTOMER", customer.customer_id, role)
        if customer.business:
            self.entity("BUSINESS", customer.business.business_id, role)
        for account in used:
            self.entity("ACCOUNT", account.account_id, role)
        return used[0]

    def parties(
        self,
        count: int,
        category: str | None = None,
        party_type: str | None = None,
        foreign: bool | None = None,
        role: str | None = None,
    ) -> list[Counterparty]:
        """Output: different outside parties of this batch matching the filters. Raises GenerationError if too few exist."""
        found = self.cell.parties(category, party_type, foreign)
        if len(found) < count:
            raise GenerationError(
                f"{self.slot.typology}: need {count} parties of {category or party_type}, have {len(found)}"
            )
        chosen = self.rng.sample(found, count)
        if role:
            for party in chosen:
                self.entity("COUNTERPARTY", party.counterparty_id, role)
        return chosen

    def new_party(
        self,
        party_type: str,
        category: str | None,
        country: str,
        first_day: int | None,
        role: str | None = None,
        name: str | None = None,
        with_business: bool = False,
    ) -> Counterparty:
        """Output: a new outside party. A first_day of None means "first seen at its first payment"."""
        self._made += 1
        party = new_party(
            self.cfg,
            self.rng,
            ("scenario", self.slot.number, self._made),
            party_type,
            category,
            country,
            self.cfg.period_days - 1 if first_day is None else first_day,
            with_business,
            name,
        )
        self.cell.counterparties.append(party)
        if party.business:
            self.cell.businesses.append(party.business)
        if role:
            self.entity("COUNTERPARTY", party.counterparty_id, role)
        return party

    def new_wallet(self, category: str, owner: Customer | None = None, role: str | None = None):
        """Output: a new wallet. Like other wallets it dates from before the period, so its age gives nothing away."""
        self._made += 1
        wallet = new_wallet(
            self.cfg,
            self.rng,
            ("scenario", self.slot.number, self._made),
            category,
            -self.rng.randint(1, 300),
            owner.customer_id if owner else None,
        )
        self.cell.wallets.append(wallet)
        if role:
            self.entity("WALLET", wallet.wallet_id, role)
        return wallet

    def cell_device_for(self, customers: list[Customer]) -> Device:
        """Output: one new device that all the given customers use (a shared family phone, or a controller's)."""
        device = Device(
            opaque_id(self.cfg.seed, "DEV", "scenario", self.slot.number),
            "PHONE",
            self.rng.choice(("OS-A", "OS-B", "OS-C")),
            -self.rng.randint(5, 600),
        )
        self.cell.devices.append(device)
        for customer in customers:
            customer.devices.append(device)
        self.entity("DEVICE", device.device_id, "SHARED_RESOURCE")
        return device

    def new_company(self, industry: str, country: str, name: str | None = None) -> Business:
        """Output: a new company that is not a customer, such as a parent company."""
        self._made += 1
        company = new_business(
            self.cfg,
            self.rng,
            ("scenario", self.slot.number, self._made),
            industry,
            country,
            [names.street(self.rng)],
        )
        company.legal_name = name or company.legal_name
        self.cell.businesses.append(company)
        return company

    def control_link(self, owned: Business, owner: Business) -> None:
        """Adds a "director of" link from one company to another (it carries no ownership share)."""
        self._made += 1
        self.cell.ownership.append(
            {
                "ownership_id": opaque_id(
                    self.cfg.seed, "OWN", "scenario", self.slot.number, self._made
                ),
                "business_id": owned.business_id,
                "owner_customer_id": None,
                "owner_business_id": owner.business_id,
                "role": "DIRECTOR",
                "ownership_percent": None,
                "valid_from": self.cfg.day(
                    max(owned.incorporated_day, owner.incorporated_day)
                ).isoformat(),
                "valid_to": None,
            }
        )

    def list_entry(self, name: str, entry_type: str, listed_day: int, country: str | None) -> None:
        """Adds a made-up restricted-party list entry for this batch."""
        self._made += 1
        self.ledger.watchlist.append(
            watchlist_row(
                self.cfg,
                ("scenario", self.slot.number, self._made),
                name,
                entry_type,
                listed_day,
                country,
            )
        )

    def venue(self, exchange: Counterparty):
        """Output: the wallet that belongs to an exchange."""
        return next(
            w for w in self.cell.wallets if w.owner_counterparty_id == exchange.counterparty_id
        )

    def conductors(self, count: int) -> list[str]:
        """Output: made-up identity numbers of people who hand in cash."""
        return ["SYN-CND-" + code(self.rng, 8) for _ in range(count)]

    def cash_places(self, count: int, different_regions: bool = False) -> list:
        """Output: different places that take cash, optionally each in a different region.

        Machines are chosen as often as normal depositors use them.
        """
        branches, machines = self.cell.ref.places("BRANCH"), self.cell.ref.places("ATM")
        self.rng.shuffle(branches)
        self.rng.shuffle(machines)
        found = []
        while branches or machines:
            use_machine = bool(machines) and (not branches or self.rng.random() < ATM_DEPOSIT_SHARE)
            found.insert(0, (machines if use_machine else branches).pop())
        found.reverse()
        if not different_regions:
            return found[:count]
        by_region = {}
        for place in found:
            by_region.setdefault(place.region, place)
        return list(by_region.values())[:count]

    def answer_rows(self) -> tuple[dict, list[dict], list[dict]]:
        """Output: the scenario row, its entities and its records. Raises GenerationError if nothing was written."""
        records = [r for r in self.ledger.records if r["scenario_id"] == self.id]
        mine = {r["record_id"] for r in records}
        days = [p["_day"] for p in self.ledger.payments if p["transaction_id"] in mine]
        if not days:
            raise GenerationError(f"scenario for {self.slot.typology} created no payments")
        row = {
            "scenario_id": self.id,
            "typology_code": self.slot.typology,
            "is_illicit": "true" if self.slot.illicit else "false",
            "variant": ("" if self.slot.illicit else "LOOKALIKE_") + self.slot.variant,
            "difficulty": self.slot.difficulty,
            "data_split": SPLIT_BY_VARIANT[self.slot.variant],
            "start_date": self.cfg.day(min(days)).isoformat(),
            "end_date": self.cfg.day(max(days)).isoformat(),
            "generator_version": GENERATOR_VERSION,
            "random_seed": str(self.cfg.seed),
        }
        return row, self.entities, records


def split_amount(rng, total: float, parts: int, spread: float = 0.25) -> list[float]:
    """Input: a total and how many parts. Output: uneven positive parts that add up to the total."""
    weights = [1 + rng.uniform(-spread, spread) for _ in range(parts)]
    return [round(total * w / sum(weights), 2) for w in weights]


def anyone(cell: Cell, customer: Customer, variant: str) -> bool:
    """Eligibility for patterns any customer can take part in. Currency is deliberately not a condition:
    requiring US dollars meant a foreign-currency payment was never planted, which gave answers away.
    """
    return True
