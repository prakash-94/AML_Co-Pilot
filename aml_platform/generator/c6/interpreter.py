"""Turns a declarative template into banking activity (D-149).

`run(ctx, template)` plays a template step by step through the same `Context` and `Ledger` the existing scenario
writers use, so the accounts, payments, invoices, shipments, crypto events, list entries and answer-key
entities it makes are of exactly the same kind. Every random choice comes from `ctx.rng`, so a template, a seed and
a scenario number always give the same activity. The interpreter holds no knowledge of any typology: what happens
is in the template; how it is found is nowhere here.

Nothing in the rows it makes names the template, its identifier or its signature (those go to the evaluation-only
table `scenario_template`, see `signature.py`).
"""

from dataclasses import dataclass, field
from datetime import timedelta
from itertools import pairwise

from aml_platform.generator import names, prices, rhythm
from aml_platform.generator.activity import GenerationError
from aml_platform.generator.background import ROUND_SHARE
from aml_platform.generator.c6 import vocabulary
from aml_platform.generator.c6.sharing import Claims
from aml_platform.generator.reference import (
    COMMODITIES,
    FOREIGN_COUNTRIES,
    HOME_COUNTRY,
    RISK_BY_COUNTRY,
    alias_row,
    list_facts,
    registration_identifier,
    watchlist_row,
)
from aml_platform.generator.scenarios.base import Context, split_amount
from aml_platform.generator.seeded import opaque_id, stream

RISK_COUNTRIES = {
    "medium_risk": tuple(c for c, risk in RISK_BY_COUNTRY.items() if risk == "MEDIUM"),
    "high_risk": tuple(c for c, risk in RISK_BY_COUNTRY.items() if risk == "HIGH"),
}


@dataclass
class Outcome:
    """What one template run made. The rows are the ledger's own (input-file rows), plus the DM2 rows kept apart."""

    payments: list[dict] = field(default_factory=list)
    invoices: list[dict] = field(default_factory=list)
    shipments: list[dict] = field(default_factory=list)
    crypto_events: list[dict] = field(default_factory=list)
    watchlist: list[dict] = field(default_factory=list)
    aliases: list[dict] = field(default_factory=list)  # rows for the new watchlist_alias table (DM2)
    ownership: list[dict] = field(default_factory=list)  # ownership rows the template added
    accounts: set = field(default_factory=set)
    counterparties: set = field(default_factory=set)
    shared: dict = field(default_factory=dict)  # actor label -> the outside entity another scenario may be linked to


def choose_people(cell, template: dict, rng, used: set = frozenset()) -> list:
    """Input: a batch, a template, a random stream and customers already taken. Output: the customers for one scenario.

    They are of the kind the template asks for, and (when it asks) all joined within a window of days. Raises
    GenerationError when the batch has too few.
    """
    spec = template["customers"]
    low, high = vocabulary.people_range(template)
    count = rng.randint(low, high)
    rule = vocabulary.ELIGIBILITY[spec["type"]]
    pool = [c for c in cell.customers if c.index not in used and rule(cell, c, "A")]
    window = spec.get("window_days")
    if window:
        rng.shuffle(pool)
        for seed in pool:
            near = [c for c in pool if 0 <= c.primary.opened_day - seed.primary.opened_day <= window]
            if len(near) >= count:
                return rng.sample(near, count)
        raise GenerationError(f"{template['typology']}: no {count} customers who joined within {window} days of each other")
    if len(pool) < count:
        raise GenerationError(f"{template['typology']}: need {count} {spec['type']} customers, have {len(pool)}")
    return rng.sample(pool, count)


class Player:
    """Plays one template in one context. Keeps what the steps need to refer to each other."""

    def __init__(self, ctx: Context, template: dict, claims: Claims | None = None, bound: dict | None = None, offered: frozenset = frozenset()):
        """Input: the scenario context, a valid template, the batch's claims on outside entities, the actors that must be
        another scenario's entity, and the actors whose entity a later scenario will share (both are planned links)."""
        self.ctx, self.template, self.rng = ctx, template, ctx.rng
        self.unfinished = getattr(ctx, "unfinished", False)
        # the calendar has its own stream, so following it never changes a story's amounts or choices (D-153)
        self.clock = stream(ctx.cfg.seed, "c6-clock", ctx.id)
        self.arrivals: dict[str, list] = {}  # account id -> (planned time, real time) of the money it received
        self.last_paid = None
        self.claims, self.bound, self.offered = claims if claims is not None else Claims(), bound or {}, offered
        self.actors: dict = {}
        self.owners: dict = {}  # a subject actor's label -> the customer
        self.ends: dict[str, float] = {}  # tag -> the latest day offset used
        self.totals: dict[str, float] = {}  # tag -> US dollars paid so far
        self.invoices: dict[str, dict] = {}
        self.entries: dict[str, dict] = {}
        self.agreed: dict[tuple, float] = {}  # a range -> the one amount this story agreed on
        self.taken_wallets: set[str] = set()  # the customer's wallets this story already uses
        self.out = Outcome()

    # ---- numbers and time ----
    def num(self, spec):
        """Input: a number form. Output: one value drawn from it (integers give whole numbers)."""
        if isinstance(spec, dict) and "normal" in spec:
            return self.num(spec["hard"] if self.ctx.hard and "hard" in spec else spec["normal"])
        if isinstance(spec, list):
            low, high = spec
            return self.rng.randint(low, high) if isinstance(low, int) and isinstance(high, int) else self.rng.uniform(low, high)
        return spec

    def offset(self, step: dict) -> float:
        """Input: a step. Output: its day offset from the scenario start."""
        at = step.get("at", 0)
        if isinstance(at, dict):
            return self.ends.get(at["after"], 0.0) + self.num(at["days"])
        return self.num(at)

    def when(self, offset: float, step: dict):
        """Input: a day offset and a step. Output: the time of the event."""
        hour = self.num(step["hour"]) if "hour" in step else None
        if hour is None:
            return self.ctx.at(offset)
        # a little jitter, so that two events at "the same hour" do not get the same minute of the day
        return self.ctx.at(offset + self.rng.uniform(-0.02, 0.02), int(hour))

    def money(self, value: float, low: float | None = None, high: float | None = None) -> float:
        """Input: an amount and optionally the range it must stay in. Output: the amount as a payment would show it.

        The same rule as ordinary payments (D-151): cents, except a small share of round figures. Without it a story's
        amounts were whole numbers far more often than anyone else's, which gave the answer away.
        """
        shown = float(max(10, round(value, -1))) if self.rng.random() < ROUND_SHARE else round(value, 2)
        if low is not None:
            shown = max(shown, float(low))
        return shown if high is None else min(shown, float(high))

    def amount(self, spec, count: int = 1) -> float:
        """Input: an amount form (and how many payments share it). Output: US dollars for ONE payment."""
        if isinstance(spec, dict):
            if "normal" in spec:
                return self.amount(spec["hard"] if self.ctx.hard and "hard" in spec else spec["normal"], count)
            if "share_of" in spec:
                return self.money(self.totals.get(spec["share_of"], 0.0) * self.num(spec["of"]) / count)
            if "declared_cash_multiple" in spec:
                declared = self.ctx.people[0].business.expected_cash or 0
                return declared * self.num(spec["declared_cash_multiple"]) / count
            if "income_multiple" in spec:
                return (self.ctx.people[0].income or 0) * self.num(spec["income_multiple"]) / count
            if "agreed" in spec:
                key = tuple(spec["agreed"])
                if key not in self.agreed:
                    self.agreed[key] = self.amount(spec["agreed"])
                return self.agreed[key]
            if "invoice_total" in spec:
                factor = self.num(spec["factor"]) if "factor" in spec else 1.0
                # not rounded: an invoice is paid for what it says, as ordinary trade payments are
                invoice = self.invoices[spec["invoice_total"]]
                return float(invoice["total_amount"]) * factor / count if invoice else 0.0
        if isinstance(spec, list):
            low, high = spec
            return self.money(self.rng.uniform(low, high), low, high)
        return self.money(float(spec))

    # ---- actors ----
    def country(self, word: str) -> str:
        """Input: a country class. Output: a country code."""
        if word == "home":
            return HOME_COUNTRY
        if word == "foreign":
            return self.rng.choice(FOREIGN_COUNTRIES)
        return self.rng.choice(RISK_COUNTRIES[word])

    def choose_parties(self, count: int, category: str | None, party_type: str | None, foreign: bool | None, role: str | None, fresh: bool = False) -> list:
        """Output: outside parties of this batch that no story of another typology has claimed (with `fresh`: that no story
        has used at all). Raises GenerationError if too few."""
        found = [
            p for p in self.ctx.cell.parties(category, party_type, foreign)
            if self.claims.free(p.counterparty_id, self.template["typology"]) and not (fresh and p.counterparty_id in self.claims.used)
        ]
        if len(found) < count:
            raise GenerationError(f"{self.template['typology']}: need {count} unclaimed parties of {category or party_type}, have {len(found)}")
        chosen = self.rng.sample(found, count)
        for party in chosen:
            self.claims.take_pooled(party.counterparty_id, self.template["typology"], party.category)
            if role:
                self.ctx.entity("COUNTERPARTY", party.counterparty_id, role)
        return chosen

    def adopt(self, label: str, actor: dict, entity) -> None:
        """Input: an actor that a planned link fills with another scenario's entity. Records it for this scenario too."""
        kind, role = actor["kind"], actor.get("role")
        if kind == "device":
            who = actor.get("shared_by", "all")
            for person in self.ctx.people if who == "all" else [self.ctx.people[i] for i in who]:
                person.devices.append(entity)
            self.ctx.entity("DEVICE", entity.device_id, "SHARED_RESOURCE")
        else:
            name = {"COUNTERPARTY": "counterparty_id", "BUSINESS": "business_id", "WALLET": "wallet_id"}[vocabulary.LINK_TYPE[kind]]
            default = "FACILITATOR" if kind == "exchange" else "SHARED_RESOURCE"
            self.ctx.entity(vocabulary.LINK_TYPE[kind], getattr(entity, name), role or default)
        self.actors[label] = entity

    def own_wallet(self, owner, category: str, role: str | None):
        """Output: a wallet of the customer's own: one they already hold that this story has not used, else a new one.

        It stays theirs afterwards, so their ordinary crypto activity uses it like their other wallets (D-153).
        """
        for wallet in owner.wallets:
            if wallet.category == category and wallet.wallet_id not in self.taken_wallets:
                self.taken_wallets.add(wallet.wallet_id)
                if role:
                    self.ctx.entity("WALLET", wallet.wallet_id, role)
                return wallet
        wallet = self.ctx.new_wallet(category, owner, role)
        self.taken_wallets.add(wallet.wallet_id)
        owner.wallets.append(wallet)
        return wallet

    def make(self, label: str, actor: dict) -> None:
        """Input: an actor's label and definition. Creates it and remembers it."""
        ctx, kind = self.ctx, actor["kind"]
        role = actor.get("role")
        if label in self.bound:
            self.adopt(label, actor, self.bound[label])
            self.out.shared[label] = self.bound[label]
            return
        if kind == "subject":
            who = actor.get("who", 0)
            people = {"others": ctx.people[1:], "rest": ctx.people[2:], "all": ctx.people}.get(who) or [ctx.people[who] if isinstance(who, int) else None]
            found = []
            for person in people:
                use = person.accounts[: actor["accounts"]] if "accounts" in actor else ()
                if "accounts" in actor and len(use) < actor["accounts"]:
                    raise GenerationError(f"{self.template['typology']}: a customer needs {actor['accounts']} accounts")
                first = ctx.customer(person, role or "SUBJECT", *use)
                found.extend(use if use else [first])
                self.owners[label] = person if len(people) == 1 else people
            self.actors[label] = found if (who in ("all", "others", "rest") or "accounts" in actor) else found[0]
        elif kind == "party":
            count = int(self.num(actor.get("count", 1)))
            found = self.choose_parties(count, actor.get("category"), actor.get("party_type"), actor.get("foreign"), role, fresh=label in self.offered)
            self.actors[label] = found if "count" in actor else found[0]
        elif kind == "new_party":
            first_day = -self.rng.randint(200, 800) if actor.get("history", "new") == "old" else None
            self.actors[label] = ctx.new_party(
                actor["party_type"], actor.get("category"), self.country(actor["country"]), first_day, role, with_business=actor.get("business", False)
            )
            self.claims.take(self.actors[label].counterparty_id, self.template["typology"])
        elif kind == "wallet":
            owner = ctx.people[actor["owner"]] if "owner" in actor else None
            count = int(self.num(actor.get("count", 1)))
            wallets = [self.own_wallet(owner, actor["category"], role) if owner else ctx.new_wallet(actor["category"], None, role) for _ in range(count)]
            self.actors[label] = wallets if "count" in actor else wallets[0]
        elif kind == "exchange":
            self.actors[label] = self.choose_parties(1, "CRYPTO_SERVICES", None, None, role or "FACILITATOR")[0]
        elif kind == "company":
            company = ctx.new_company(actor["industry"], self.country(actor["country"]))
            if role:
                ctx.entity("BUSINESS", company.business_id, role)
            self.actors[label] = company
        elif kind == "device":
            who = actor.get("shared_by", "all")
            sharing = ctx.people if who == "all" else [ctx.people[i] for i in who]
            self.actors[label] = ctx.cell_device_for(sharing)
        elif kind == "conductors":
            self.actors[label] = ctx.conductors(int(self.num(actor["count"])))
        elif kind == "places":
            self.actors[label] = ctx.cash_places(int(self.num(actor["count"])), actor.get("different_regions", False))
        if actor.get("shareable") and "count" not in actor:
            self.out.shared[label] = self.actors[label]
        if label in self.offered and kind in ("party", "new_party"):
            self.claims.reserved.add(self.actors[label].counterparty_id)

    def side(self, ref):
        """Input: an actor reference ('me', or 'accounts[0]' for one element of a list) or None. Output: the actor (None means cash)."""
        if ref is None:
            return None
        if ref in self.actors:
            return self.actors[ref]
        label, index = ref[:-1].split("[")
        return self.actors[label][int(index)]

    # ---- steps ----
    def remember(self, step: dict, offset: float, usd: float = 0.0) -> None:
        """Records the latest offset and the dollars of a step's tag."""
        tag = step.get("tag")
        if tag:
            self.ends[tag] = max(self.ends.get(tag, 0.0), offset)
            self.totals[tag] = self.totals.get(tag, 0.0) + usd

    def after_the_end(self, day: int) -> bool:
        """Output: True when an unfinished story's event would fall after the data ends, so it is not written."""
        return self.unfinished and day > self.ctx.cfg.period_days - 1

    def pay_one(self, step: dict, offset: float, source, target, usd: float, place=None, conductor=None) -> dict | None:
        """Writes one payment of a step. Output: the payment row, or None when it falls after the end of the data (or, in
        an unfinished story, follows money that never arrived)."""
        if isinstance(source, list) or isinstance(target, list):
            raise GenerationError(f"{self.template['typology']}: a list of accounts or parties cannot be one side of a single payment")
        extra = {}
        if place is not None:
            extra["location"] = place
        if conductor is not None:
            extra["conductor"] = conductor
        invoice = self.invoices[step["invoice"]] if "invoice" in step else None
        if invoice is not None:
            extra["invoice"] = invoice["invoice_id"]
        if "status" in step:
            extra["status"] = step["status"]
        planned = self.when(offset, step)
        moment = self.in_rhythm(step["kind"], source, planned)
        # steps that come "after" this one count from the day it really happens
        offset += self.ctx.ledger.day_of(moment) - self.ctx.ledger.day_of(planned)
        missing = "invoice" in step and invoice is None  # an unfinished story's invoice that was never issued
        if self.unfinished and (missing or usd <= 0 or self.after_the_end(self.ctx.ledger.day_of(moment))):
            self.remember(step, offset)
            return None
        row = self.ctx.pay(moment, step["kind"], usd, source, target, step.get("tag"), **extra)
        row["_planned_day"] = self.ctx.ledger.day_of(planned)  # kept in memory only, for the template's promises
        if hasattr(target, "account_id"):
            self.arrivals.setdefault(target.account_id, []).append((planned, moment))
        self.last_paid = moment
        self.remember(step, offset, usd)
        return row

    def in_rhythm(self, kind: str, source, planned):
        """Input: a payment type, who pays and the time the template gives. Output: the time under the bank's calendar.

        The same rules as ordinary payments (D-153): without them every cash deposit outside business hours, and most
        transfers on a closed day, belonged to a story. A day only ever moves forward, and money never leaves an account
        before it arrived when the template had it arrive first.
        """
        cfg = self.ctx.cfg
        day = self.ctx.ledger.day_of(planned)
        settled = rhythm.settle(cfg, self.clock, kind, day, day, cfg.period_days - 1) if day < cfg.period_days else day
        shown = planned + timedelta(days=settled - day)
        hour = rhythm.hour(self.clock, kind, getattr(source, "account_type", "BUSINESS") != "BUSINESS")
        if hour is not None:
            shown = shown.replace(hour=hour)
        for was, arrived in self.arrivals.get(getattr(source, "account_id", None), []):
            if was <= planned and shown <= arrived:
                shown = arrived + timedelta(minutes=self.clock.randint(5, 90))
        return shown

    def do_pay(self, step: dict) -> None:
        """Plays a 'pay' step: one payment, or (with 'each') one for each element of a list-valued side.

        'ring' makes each element pay the next one; 'decay' makes each payment a fraction of the one before.
        """
        source, target = self.side(step.get("from")), self.side(step.get("to"))
        offset = self.offset(step)
        listed = [s for s in (source, target) if isinstance(s, list)]
        places, conductors = self.actors.get(step.get("places")), self.actors.get(step.get("conductors"))
        if (step.get("each") or step.get("ring")) and listed:
            size, usd = len(listed[0]), None
            for number in range(size):
                here = offset + number * self.num(step.get("stagger", 0))
                one = source[number] if isinstance(source, list) else source
                two = (target[(number + 1) % size] if step.get("ring") else target[number]) if isinstance(target, list) else target
                usd = self.money(usd * self.num(step["decay"])) if (usd is not None and "decay" in step) else self.amount(step["usd"], size)
                self.pay_one(step, here, one, two, usd, places[number % len(places)] if places else None,
                             conductors[number % len(conductors)] if conductors else None)
            return
        self.pay_one(step, offset, source, target, self.amount(step["usd"]), places[0] if places else None, conductors[0] if conductors else None)

    def do_series(self, step: dict) -> None:
        """Plays a 'series' step: several payments spread evenly over a span, cycling through lists of accounts, places and people."""
        count, span = max(int(self.num(step["count"])), 1), self.num(step["span"])
        start = self.offset(step)
        source, target = self.side(step.get("from")), self.side(step.get("to"))
        places, conductors = self.actors.get(step.get("places")), self.actors.get(step.get("conductors"))
        usd = step["usd"]
        total_form = isinstance(usd, dict) and any(k in usd for k in ("declared_cash_multiple", "income_multiple"))
        parts = None
        if total_form:
            total = self.amount(usd, 1)
            if "each_under" in step:  # enough payments that each stays under the size given
                count = max(count, int(total // self.num(step["each_under"])) + 1)
            parts = split_amount(self.rng, total, count, 0.12)
            limit = self.num(step["each_under"]) if "each_under" in step else None
            shown = [self.money(part) for part in parts]
            # rounding never lifts a part over the size it was meant to stay under
            parts = [part if limit is not None and part < limit <= new else new for part, new in zip(parts, shown, strict=True)]
            if step.get("ascending"):
                parts.sort()
        for number in range(count):
            here = start + (span * number / (count - 1) if count > 1 else 0.0)
            amount = parts[number] if parts else self.amount(usd, count)
            one = source[number % len(source)] if isinstance(source, list) else source
            two = target[number % len(target)] if isinstance(target, list) else target
            self.pay_one(step, here, one, two, amount,
                         places[number % len(places)] if places else None, conductors[number % len(conductors)] if conductors else None)

    def party_business_id(self, actor) -> str:
        """Input: a party, a company or a customer's account owner. Output: its business id. Raises GenerationError if it has none."""
        business = getattr(actor, "business", None) or (actor if hasattr(actor, "business_id") else None)
        if business is None:
            raise GenerationError(f"{self.template['typology']}: an invoice side has no company record")
        return business.business_id

    def do_invoice(self, step: dict) -> None:
        """Plays an 'invoice' step: an invoice for goods at a price that is a multiple of the usual price."""
        goods = step.get("goods", "random")
        hs_code = self.rng.choice(list(COMMODITIES)) if goods == "random" else goods
        factor = float(self.num(step.get("price_factor", 1.0)))
        value = self.amount(step["usd"])
        offset = self.offset(step)
        if self.after_the_end(self.ctx.day(offset)):
            self.invoices[step["tag"]] = None
            self.remember(step, offset)
            return
        # the factor is against the price in force on the invoice's day, as ordinary trade is priced (D-153)
        price = prices.typical_on(self.ctx.cfg, hs_code, self.ctx.cfg.day(self.ctx.day(offset))) * factor
        quantity = max(2.0, round(value / price))
        seller, buyer = self.actors[step["seller"]], self.actors[step["buyer"]]
        seller_id = self.party_business_id(self.owners.get(step["seller"]) if step["seller"] in self.owners else seller)
        buyer_id = self.party_business_id(self.owners.get(step["buyer"]) if step["buyer"] in self.owners else buyer)
        row = self.ctx.ledger.invoice(self.ctx.day(offset), seller_id, buyer_id, hs_code, quantity, price, step["tag"])
        row["_seller"], row["_buyer"] = seller, buyer
        self.invoices[step["tag"]] = row
        self.remember(step, offset)

    def do_shipment(self, step: dict) -> None:
        """Plays a 'shipment' step: one shipment for each fraction of the invoice's quantity (none at all for an empty list)."""
        invoice = self.invoices[step["invoice"]]
        offset = self.offset(step)
        if invoice is None:
            return
        seller, buyer = invoice["_seller"], invoice["_buyer"]

        def country(word: str) -> str:
            """Input: 'seller', 'buyer' or 'home'. Output: that side's country (a customer's account is at home)."""
            side = {"seller": seller, "buyer": buyer}.get(word)
            return getattr(side, "country", None) or HOME_COUNTRY

        quantity = float(invoice["quantity"])
        for number, fraction in enumerate(step["fractions"]):
            if self.after_the_end(self.ctx.day(offset + 2 + 4 * number)):
                continue
            self.ctx.ledger.shipment(
                invoice, self.ctx.day(offset + 2 + 4 * number), quantity * fraction,
                country(step.get("from_country", "seller")), country(step.get("to_country", "home")),
                step.get("status", "DELIVERED"), "shipment",
            )

    def do_crypto(self, step: dict) -> None:
        """Plays the crypto steps: buy (on-ramp and purchase), move, swap and sell (sale and off-ramp)."""
        ctx, op = self.ctx, step["op"]
        if op == "crypto_buy":
            account, exchange, wallet = self.side(step["from"]), self.side(step["exchange"]), self.side(step["to"])
            count = max(int(self.num(step.get("count", 1))), 1)
            start, span = self.offset(step), self.num(step.get("span", 0))
            for number in range(count):
                here = start + (span * number / (count - 1) if count > 1 else 0.0)
                usd = self.amount(step["usd"])
                paid = self.pay_one({"kind": "CRYPTO_ONRAMP", "tag": step.get("tag"), "hour": step.get("hour", 9)}, here, account, exchange, usd)
                target = wallet[number % len(wallet)] if isinstance(wallet, list) else wallet
                if paid is None:
                    continue
                # the coins are bought after the money for them has been paid
                moment = max(self.when(here, step) + timedelta(minutes=45), self.last_paid + timedelta(minutes=5))
                if self.after_the_end(ctx.ledger.day_of(moment)):
                    continue
                ctx.ledger.crypto(moment, "BUY", ctx.venue(exchange), target, "SYNCOIN", usd, linked=paid["transaction_id"], step="buy")
            return
        offset = self.offset(step)
        usd = self.amount(step["usd"])
        if op == "crypto_move" and (step.get("chain") or step.get("each")):
            wallets, last = self.side(step["from"]), usd
            pairs = list(pairwise(wallets)) if step.get("chain") else [(w, self.side(step["to"])) for w in wallets]
            for number, (one, two) in enumerate(pairs):
                last = last * self.num(step["decay"]) if (number and "decay" in step) else (usd if step.get("chain") else self.amount(step["usd"], len(pairs)))
                here = offset + number * self.num(step.get("stagger", 0))
                moment = self.when(here, step)
                if not self.after_the_end(ctx.ledger.day_of(moment)):
                    ctx.ledger.crypto(moment, "TRANSFER", one, two, step.get("asset", "SYNCOIN"), last, step="move")
                self.ends[step["tag"]] = max(self.ends.get(step.get("tag"), 0.0), here) if step.get("tag") else 0.0
        elif op in ("crypto_move", "crypto_swap"):
            moment = self.when(offset, step)
            if self.after_the_end(ctx.ledger.day_of(moment)):
                pass
            elif op == "crypto_move":
                ctx.ledger.crypto(moment, "TRANSFER", self.side(step["from"]), self.side(step["to"]), step.get("asset", "SYNCOIN"), usd, step="move")
            else:
                wallet = self.side(step["wallet"])
                ctx.ledger.crypto(moment, "SWAP", wallet, wallet, step["asset"], usd, received_asset=step["received_asset"], step="swap")
        else:  # crypto_sell
            exchange, wallet = self.side(step["exchange"]), self.side(step["wallet"])
            paid = self.pay_one({"kind": "CRYPTO_OFFRAMP", "tag": step.get("tag"), "hour": 14}, offset, exchange, self.side(step["to"]), usd)
            if paid is not None:
                ctx.ledger.crypto(ctx.at(offset, 13), "SELL", wallet, ctx.venue(exchange), "SYNSTABLE", usd, linked=paid["transaction_id"], step="sell")
        self.remember(step, offset, 0.0)

    def named(self, source) -> str:
        """Input: 'random_company', 'random_person' or an actor label, or {'near_copy_of': label}. Output: a name."""
        if isinstance(source, dict):
            return names.near_copy(self.rng, self.named(source["near_copy_of"]))
        if source == "random_company":
            return names.company(self.rng)
        if source == "random_person":
            return names.person(self.rng)
        actor = self.actors[source]
        return getattr(actor, "legal_name", None) or actor.name

    def do_list_entry(self, step: dict) -> None:
        """Plays a 'list_entry' step: adds a made-up restricted-party list entry (optionally carrying a customer's identifier)."""
        offset = self.offset(step)
        if self.after_the_end(self.ctx.day(offset)):
            self.entries[step.get("tag", "")] = None
            return
        country = step["country"]
        code = self.country(country) if country in vocabulary.COUNTRY_CLASSES else self.actors[country[3:]].country
        self.ctx._made += 1
        row = watchlist_row(self.ctx.cfg, ("scenario", self.ctx.slot.number, self.ctx._made), self.named(step["name_from"]), step["entry_type"], self.ctx.day(offset), code)
        if self.ctx.cfg.data_model == "DM2":
            list_facts(self.ctx.cfg, row)
        if "identifier_from" in step:
            # the identifier of the right kind for what the customer legally is: a person's number or a company's
            customer = self.ctx.people[step["identifier_from"]]
            if customer.business:
                row["identifier_type"], row["identifier_value"] = "COMPANY_REGISTRATION", registration_identifier(self.ctx.cfg, customer.business.business_id)
            else:
                row["identifier_type"], row["identifier_value"] = "NATIONAL_ID", customer.personal["national_id"]
        if "delisted_after" in step:
            row["delisted_date"] = self.ctx.cfg.day(self.ctx.day(offset) + int(self.num(step["delisted_after"]))).isoformat()
        self.ctx.ledger.watchlist.append(row)
        self.entries[step.get("tag", f"entry{self.ctx._made}")] = row

    def do_alias(self, step: dict) -> None:
        """Plays an 'alias' step: another spelling of a list entry's name, for the new alias table."""
        entry = self.entries[step["entry"]]
        if entry is None:
            return
        self.ctx._made += 1
        taken = {entry["listed_name"]} | {a["alias_name"] for a in self.out.aliases if a["watchlist_entry_id"] == entry["watchlist_entry_id"]}
        name = names.near_copy(self.rng, entry["listed_name"])
        while name in taken:  # one entry never lists the same spelling twice
            name = names.near_copy(self.rng, name)
        self.out.aliases.append(alias_row(self.ctx.cfg, entry, name, step["kind"], self.ctx._made))

    def business_of(self, ref):
        """Input: a customer index, or the label of a company, party or customer actor. Output: its Business record."""
        if isinstance(ref, int):
            return self.ctx.people[ref].business
        label = ref.split("[")[0]
        if label in self.owners:
            owner = self.owners[label]
            return (owner[0] if isinstance(owner, list) else owner).business
        actor = self.actors[label]
        return getattr(actor, "business", None) or actor

    def do_link(self, step: dict) -> None:
        """Plays a 'control_link' or 'ownership' step between two companies (a customer's, a new one, or a party's)."""
        owned, owner = self.business_of(step["owned"]), self.business_of(step["owner"])
        if step["op"] == "control_link":
            self.ctx.control_link(owned, owner)
            return
        self.ctx._made += 1
        percent = float(f"{self.num(step['percent']):.2f}")
        # Whoever already owns the company keeps what is left: a company is never owned more than once over.
        for earlier in self.ctx.cell.ownership:
            if earlier["business_id"] == owned.business_id and earlier["role"] == "OWNER" and earlier["valid_to"] is None:
                earlier["ownership_percent"] = f"{min(float(earlier['ownership_percent']), 100 - percent):.2f}"
        row = {
            "ownership_id": opaque_id(self.ctx.cfg.seed, "OWN", "scenario", self.ctx.slot.number, self.ctx._made),
            "business_id": owned.business_id, "owner_customer_id": None, "owner_business_id": owner.business_id,
            "role": "OWNER", "ownership_percent": f"{percent:.2f}",
            "valid_from": self.ctx.cfg.day(max(owned.incorporated_day, owner.incorporated_day)).isoformat(), "valid_to": None,
        }
        self.ctx.cell.ownership.append(row)
        self.out.ownership.append(row)

    def play(self) -> Outcome:
        """Output: what the template made. Creates the actors in order, then plays the steps in order."""
        ledger = self.ctx.ledger
        before = [len(x) for x in (ledger.payments, ledger.invoices, ledger.shipments, ledger.crypto_events, ledger.watchlist)]
        for label, actor in self.template["actors"].items():
            self.make(label, actor)
        handlers = {"pay": self.do_pay, "series": self.do_series, "invoice": self.do_invoice, "shipment": self.do_shipment,
                    "list_entry": self.do_list_entry, "alias": self.do_alias, "control_link": self.do_link, "ownership": self.do_link}
        for step in self.template["steps"]:
            handlers.get(step["op"], self.do_crypto)(step)
        out = self.out
        out.payments = ledger.payments[before[0]:]
        out.invoices, out.shipments = ledger.invoices[before[1]:], ledger.shipments[before[2]:]
        out.crypto_events, out.watchlist = ledger.crypto_events[before[3]:], ledger.watchlist[before[4]:]
        for row in out.payments:
            for side in (row["_source"], row["_target"]):
                if hasattr(side, "account_id"):
                    out.accounts.add(side.account_id)
                elif hasattr(side, "counterparty_id"):
                    out.counterparties.add(side.counterparty_id)
        return out


def run(ctx: Context, template: dict, claims: Claims | None = None, bound: dict | None = None, offered: frozenset = frozenset()) -> Outcome:
    """Input: a scenario context, a valid template, the batch's claims and the actors of planned links.

    Output: what the template made (the ledger holds the rows too).
    """
    return Player(ctx, template, claims, bound, offered).play()


def check(out: Outcome, expect: dict) -> list[str]:
    """Input: what a template made and the evidence it promised. Output: every promise not kept (empty when all are).

    The checks are about the data (counts, sizes, days, kinds), never about how anyone would find it.
    """
    problems = []
    usd = [p["_usd"] for p in out.payments]
    # a story's length is what its template designed; a closed day may move a payment a few days from there (D-153)
    days = [p.get("_planned_day", p["_day"]) for p in out.payments]

    def within(name: str, value: float) -> None:
        """Adds a problem when a measured value is outside the promised range."""
        if name in expect and not expect[name][0] <= value <= expect[name][1]:
            problems.append(f"{name}: {value:.2f} not in {expect[name]}")

    within("payments", len(out.payments))
    within("accounts", len(out.accounts))
    within("counterparties", len(out.counterparties))
    within("span_days", max(days) - min(days) if days else 0)
    within("total_usd", sum(usd))
    within("largest_usd", max(usd) if usd else 0)
    within("smallest_usd", min(usd) if usd else 0)
    within("invoices", len(out.invoices))
    within("shipments", len(out.shipments))
    within("crypto_events", len(out.crypto_events))
    within("watchlist", len(out.watchlist))
    within("foreign_payments", sum(1 for p in out.payments if any(c not in (None, HOME_COUNTRY) for c in (p["originator_country_code"], p["beneficiary_country_code"]))))
    within("reversals", sum(1 for p in out.payments if p["reversal_of_transaction_id"]))
    within("own_account_transfers", sum(1 for p in out.payments if p["transaction_type"] == "INTERNAL_TRANSFER"))
    if "kinds" in expect and {p["transaction_type"] for p in out.payments} != set(expect["kinds"]):
        problems.append(f"kinds: {sorted({p['transaction_type'] for p in out.payments})} is not {sorted(expect['kinds'])}")
    return problems
