"""Structuring, layering, money mule networks and funnel accounts: each with laundering variants and innocent look-alikes."""

from aml_platform.generator.population import RECENT_JOINERS
from aml_platform.generator.scenarios.base import Context, Pattern, anyone, split_amount


# ── structuring and smurfing ──
def structuring_illicit(ctx: Context) -> None:
    """A: one person, cash just under the limit at several branches. B: several people paying into one account."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    smurfs = ctx.slot.variant == "B"
    count = 4 if ctx.hard else ctx.rng.randint(5, 6 if smurfs else 8)
    span = ctx.rng.uniform(13, 18) if ctx.hard else ctx.rng.uniform(6, 12)
    places = ctx.cash_places(2 if smurfs else ctx.rng.randint(3, 4))
    people = ctx.conductors(ctx.rng.randint(3, 4)) if smurfs else [None]
    total, offset = 0.0, 0.0
    for number in range(count):
        offset = span * number / (count - 1)
        amount = ctx.rng.uniform(7600 if (smurfs or ctx.hard) else 8200, 9800 if smurfs else 9950)
        total += amount
        ctx.pay(
            ctx.at(offset, ctx.rng.randint(9, 16)),
            "CASH_DEPOSIT",
            amount,
            None,
            account,
            "placement",
            location=places[number % len(places)],
            conductor=people[number % len(people)],
        )
    destination = ctx.parties(1, party_type="FINANCIAL_INSTITUTION", role="DESTINATION")[0]
    ctx.pay(
        ctx.at(offset + ctx.rng.uniform(1.2, 4.5), 11),
        "WIRE",
        total * ctx.rng.uniform(0.75, 0.93),
        account,
        destination,
        "move_out",
    )


def structuring_lookalike(ctx: Context) -> None:
    """A trader who honestly banks takings, sometimes just under the limit, at the usual branch, and pays suppliers."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    places = ctx.cash_places(2 if ctx.hard else 1)
    count, span = ctx.rng.randint(4, 7), ctx.rng.uniform(26, 48)
    total = 0.0
    near = ctx.rng.randint(2, 4)
    for number in range(count):
        amount = ctx.rng.uniform(7100, 9900) if number < near else ctx.rng.uniform(2500, 6900)
        total += amount
        ctx.pay(
            ctx.at(span * number / (count - 1), ctx.rng.randint(9, 17)),
            "CASH_DEPOSIT",
            amount,
            None,
            account,
            "takings",
            location=places[number % len(places)],
        )
    payees = ctx.parties(ctx.rng.randint(3, 4), category="IMPORT_EXPORT") + ctx.parties(
        1, category="UTILITIES"
    )
    for payee, share in zip(
        payees, split_amount(ctx.rng, total * ctx.rng.uniform(0.5, 0.8), len(payees))
    ):
        ctx.pay(ctx.at(ctx.rng.uniform(4, span + 6)), "ACH", share, account, payee, "supplier")


# ── layering ──
def layering_illicit(ctx: Context) -> None:
    """A: a quick chain through three of our accounts, then abroad. B: the money is split, rejoined, then sent abroad."""
    first, second, third = ctx.people
    a = ctx.customer(first, "SOURCE")
    b = ctx.customer(second, "PASS_THROUGH")
    c = ctx.customer(third, "PASS_THROUGH")
    source = ctx.parties(1, party_type="FINANCIAL_INSTITUTION", foreign=True, role="SOURCE")[0]
    destination = ctx.parties(1, category="IMPORT_EXPORT", foreign=True, role="DESTINATION")[0]
    amount = ctx.rng.uniform(30000, 140000)
    gap = (
        (1.1, 1.5) if ctx.hard else (0.2, 1.0)
    )  # hard cases are slower, but every hop stays under two days
    when = 0.4
    ctx.pay(ctx.at(when, 9), "WIRE", amount, source, a, "inflow")

    def hop(source_side, target_side, value, step, kind="INTERNAL_TRANSFER"):
        """Moves the money one step later in time."""
        nonlocal when
        when += ctx.rng.uniform(*gap)
        ctx.pay(ctx.at(when, 10), kind, value, source_side, target_side, step)

    if ctx.slot.variant == "A":
        for sender, receiver in ((a, b), (b, c)):
            amount *= ctx.rng.uniform(0.94, 0.98)
            hop(sender, receiver, amount, "hop")
        hop(c, destination, amount * ctx.rng.uniform(0.94, 0.98), "exit", "WIRE")
        return
    left, right = amount * 0.49, amount * 0.48
    hop(a, b, left, "split")
    ctx.pay(
        ctx.at(when + ctx.rng.uniform(0.05, 0.15), 10), "INTERNAL_TRANSFER", right, a, c, "split"
    )
    when += 0.15
    hop(b, c, left * ctx.rng.uniform(0.96, 0.99), "rejoin")
    hop(c, destination, (left + right) * ctx.rng.uniform(0.93, 0.96), "exit", "WIRE")


def layering_lookalike(ctx: Context) -> None:
    """A supplier chain, a family passing money on, or one person moving their own savings."""
    first, second, third = ctx.people
    story = ctx.rng.choice(("supplier_chain", "household", "own_savings"))
    if story == "own_savings" and len(first.accounts) < 2:
        story = "household"
    a = ctx.customer(first, "SUBJECT")
    if story == "own_savings":
        other = first.accounts[1]
        ctx.customer(first, "SUBJECT", other)
        amount, when = ctx.rng.uniform(15000, 80000), 0.4
        ctx.pay(
            ctx.at(when, 9),
            "WIRE",
            amount,
            ctx.parties(1, party_type="FINANCIAL_INSTITUTION")[0],
            a,
            "own_funds",
        )
        for number, (sender, receiver) in enumerate(((a, other), (other, a), (a, other))):
            when += ctx.rng.uniform(0.3, 2.0)
            ctx.pay(
                ctx.at(when, 12),
                "INTERNAL_TRANSFER",
                amount * (1 - 0.01 * number),
                sender,
                receiver,
                "own_move",
            )
        return
    b = ctx.customer(second, "SUBJECT")
    c = ctx.customer(third, "SUBJECT")
    business_sized = story == "supplier_chain"
    amount = ctx.rng.uniform(25000, 90000) if business_sized else ctx.rng.uniform(1500, 9000)
    source = ctx.parties(1, category="PROFESSIONAL_SERVICES" if business_sized else "PAYROLL")[0]
    ctx.pay(ctx.at(0.4, 9), "WIRE" if business_sized else "ACH", amount, source, a, "income")
    # Hard cases move just as fast as laundering does, but each person keeps a large part.
    gap = (0.3, 1.5) if ctx.hard else (4.0, 11.0)
    when = 0.4
    for sender, receiver in ((a, b), (b, c)):
        when += ctx.rng.uniform(*gap)
        amount *= ctx.rng.uniform(0.35, 0.65)
        ctx.pay(ctx.at(when, 14), "INTERNAL_TRANSFER", amount, sender, receiver, "payment_on")
    ctx.pay(
        ctx.at(when + ctx.rng.uniform(3, 12)),
        "ACH",
        amount * ctx.rng.uniform(0.2, 0.5),
        c,
        ctx.parties(1, category="GENERAL_RETAIL")[0],
        "spend",
    )


# ── money mule networks ──
def _new_account_holder(cell, customer, variant) -> bool:
    """Eligibility: a person whose first account was opened recently (part of the signal, so look-alikes share it)."""
    return not customer.is_business and customer.primary.opened_day >= RECENT_JOINERS[0]


def mule_illicit(ctx: Context) -> None:
    """New account holders receive money from strangers and pass nearly all of it on to one common destination."""
    accounts = [ctx.customer(p, "PASS_THROUGH") for p in ctx.people]
    shared = None
    if ctx.slot.variant == "A":
        destination = ctx.parties(1, party_type="PERSON", foreign=True, role="DESTINATION")[0]
        shared = ctx.cell_device_for(ctx.people)
    else:
        destination = ctx.parties(1, category="CRYPTO_SERVICES", role="DESTINATION")[0]
    for number, account in enumerate(accounts):
        senders = ctx.parties(ctx.rng.randint(2, 3), party_type="PERSON")
        offset = 0.5 + number * ctx.rng.uniform(0.4, 2.0)
        for sender in senders:
            amount = ctx.rng.uniform(600, 3800)
            offset += ctx.rng.uniform(0.1, 1.0)
            ctx.pay(ctx.at(offset, 10), "ACH", amount, sender, account, "collect")
            share = ctx.rng.uniform(0.82, 0.88) if ctx.hard else ctx.rng.uniform(0.87, 0.96)
            kind = "WIRE" if ctx.slot.variant == "A" else "CRYPTO_ONRAMP"
            ctx.pay(
                ctx.at(offset + ctx.rng.uniform(0.15, 1.3), 15),
                kind,
                amount * share,
                account,
                destination,
                "forward",
                device=shared,
                channel="MOBILE" if shared else None,
            )


def mule_lookalike(ctx: Context) -> None:
    """A family sharing one device, or students who receive money from a parent and spend it quickly."""
    accounts = [ctx.customer(p, "SUBJECT") for p in ctx.people]
    if ctx.slot.variant == "A":
        shared = ctx.cell_device_for(ctx.people)
        for account in accounts:
            employer = ctx.parties(1, category="PAYROLL")[0]
            for week in range(ctx.rng.randint(2, 3)):
                amount = ctx.rng.uniform(700, 3200)
                ctx.pay(
                    ctx.at(1 + week * 12 + ctx.rng.uniform(0, 3), 9),
                    "ACH",
                    amount,
                    employer,
                    account,
                    "income",
                )
                for payee in ctx.parties(2, category="GENERAL_RETAIL"):
                    ctx.pay(
                        ctx.at(2 + week * 12 + ctx.rng.uniform(0, 8), 18),
                        "CARD_PURCHASE",
                        amount * ctx.rng.uniform(0.1, 0.35),
                        account,
                        payee,
                        "spend",
                        device=shared,
                        channel="MOBILE",
                    )
        return
    parent = ctx.parties(1, party_type="PERSON", role="SOURCE")[0]
    landlord = ctx.parties(1, party_type="PERSON", role="DESTINATION")[0] if ctx.hard else None
    for number, account in enumerate(accounts):
        offset = 1 + number
        for _ in range(ctx.rng.randint(2, 3)):
            amount = ctx.rng.uniform(500, 2500)
            offset += ctx.rng.uniform(6, 11)
            ctx.pay(ctx.at(offset, 9), "ACH", amount, parent, account, "support")
            if (
                landlord
            ):  # Hard case: everyone quickly pays the same landlord, but the money has ONE sender.
                ctx.pay(
                    ctx.at(offset + ctx.rng.uniform(0.2, 1.0), 12),
                    "ACH",
                    amount * ctx.rng.uniform(0.82, 0.9),
                    account,
                    landlord,
                    "rent",
                )
            else:
                for shop in ctx.parties(3, category="GENERAL_RETAIL"):
                    ctx.pay(
                        ctx.at(offset + ctx.rng.uniform(0.1, 2.0), 19),
                        "CARD_PURCHASE",
                        amount * ctx.rng.uniform(0.1, 0.3),
                        account,
                        shop,
                        "spend",
                    )


# ── funnel accounts ──
def funnel_illicit(ctx: Context) -> None:
    """A: many people pay cash in across regions. B: many people send transfers. Both: it leaves abroad almost at once."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "COLLECTOR")
    cash = ctx.slot.variant == "A"
    span = ctx.rng.uniform(10, 13) if ctx.hard else ctx.rng.uniform(6, 10)
    count = ctx.rng.randint(9, 11) if ctx.hard else ctx.rng.randint(11, 16)
    total = 0.0
    places = ctx.cash_places(4, different_regions=True) if cash else []
    sources = (
        ctx.conductors(ctx.rng.randint(6, 8))
        if cash
        else ctx.parties(ctx.rng.randint(8, 10), party_type="PERSON", role="SOURCE")
    )
    for number in range(count):
        when = ctx.at(span * number / (count - 1), ctx.rng.randint(9, 17))
        if cash:
            amount = ctx.rng.uniform(900, 4500)
            ctx.pay(
                when,
                "CASH_DEPOSIT",
                amount,
                None,
                account,
                "collect",
                location=places[number % len(places)],
                conductor=sources[number % len(sources)],
            )
        else:
            amount = ctx.rng.uniform(300, 3000)
            ctx.pay(when, "ACH", amount, sources[number % len(sources)], account, "collect")
        total += amount
    destination = ctx.parties(
        1, party_type="FINANCIAL_INSTITUTION", foreign=True, role="DESTINATION"
    )[0]
    for share in split_amount(
        ctx.rng, total * ctx.rng.uniform(0.85, 0.95), ctx.rng.randint(1, 2), 0.1
    ):
        ctx.pay(
            ctx.at(span + ctx.rng.uniform(0.6, 2.2), 11),
            "WIRE",
            share,
            account,
            destination,
            "move_out",
        )


def funnel_lookalike(ctx: Context) -> None:
    """A club treasurer, online seller or landlord: many small payments in, many different payments out."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    sources = ctx.parties(ctx.rng.randint(8, 10), party_type="PERSON")
    span = ctx.rng.uniform(5, 8) if ctx.hard else ctx.rng.uniform(26, 44)
    count, total = ctx.rng.randint(10, 14), 0.0
    for number in range(count):
        amount = ctx.rng.uniform(250, 2200)
        total += amount
        ctx.pay(
            ctx.at(span * number / (count - 1)),
            "ACH",
            amount,
            sources[number % len(sources)],
            account,
            "collect",
        )
    payees = (
        ctx.parties(3, category="GENERAL_RETAIL")
        + ctx.parties(1, category="UTILITIES")
        + ctx.parties(1, category="PROFESSIONAL_SERVICES")
    )
    for payee, share in zip(
        payees, split_amount(ctx.rng, total * ctx.rng.uniform(0.5, 0.75), len(payees))
    ):
        ctx.pay(
            ctx.at(ctx.rng.uniform(span * 0.4, span + 12)), "ACH", share, account, payee, "spend"
        )


PATTERNS = (
    Pattern("STRUCTURING", anyone, lambda variant: 1, structuring_illicit, structuring_lookalike),
    Pattern("LAYERING", anyone, lambda variant: 3, layering_illicit, layering_lookalike),
    Pattern("MONEY_MULE", _new_account_holder, lambda variant: 3, mule_illicit, mule_lookalike),
    Pattern("FUNNEL_ACCOUNT", anyone, lambda variant: 1, funnel_illicit, funnel_lookalike),
)
