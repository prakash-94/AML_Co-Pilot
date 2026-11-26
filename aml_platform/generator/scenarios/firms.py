"""Shell companies, trade-based laundering and cash-intensive businesses: laundering variants and innocent look-alikes."""

from math import ceil

from aml_platform.generator.reference import (
    COMMODITIES,
    FOREIGN_COUNTRIES,
    HOME_COUNTRY,
    TRADE_INDUSTRIES,
)
from aml_platform.generator.scenarios.base import Context, Pattern, split_amount


# ── shell companies ──
def _shell_like(cell, customer, variant) -> bool:
    """Eligibility: a company with very few staff that is also new or shares its address. Innocent firms match too."""
    company = customer.business
    if company is None or company.employees > 3:
        return False
    return (
        company.incorporated_day >= -540
        or sum(b.address == company.address for b in cell.businesses) >= 2
    )


def _shared_parent(ctx: Context) -> None:
    """Variant B: both companies get the same parent company."""
    if len(ctx.people) > 1:
        parent = ctx.new_company("HOLDING_COMPANY", ctx.rng.choice(FOREIGN_COUNTRIES))
        for customer in ctx.people:
            ctx.control_link(customer.business, parent)


def shell_illicit(ctx: Context) -> None:
    """Large sums pass straight through one company, or two linked ones, with no sign of real operations."""
    accounts = [ctx.customer(p, "PASS_THROUGH") for p in ctx.people]
    _shared_parent(ctx)
    source, destination = ctx.parties(2, category="IMPORT_EXPORT", foreign=True)
    ctx.entity("COUNTERPARTY", source.counterparty_id, "SOURCE")
    ctx.entity("COUNTERPARTY", destination.counterparty_id, "DESTINATION")
    rounds = 2 if (ctx.hard or len(accounts) > 1) else 3
    for number in range(rounds):
        base, amount = number * 11 + 0.4, ctx.rng.uniform(25000, 115000)
        ctx.pay(ctx.at(base, 10), "WIRE", amount, source, accounts[0], "inflow")
        when = base
        if len(accounts) > 1:
            when += ctx.rng.uniform(0.8, 1.9)
            amount *= ctx.rng.uniform(0.94, 0.97)
            ctx.pay(
                ctx.at(when, 11),
                "INTERNAL_TRANSFER",
                amount,
                accounts[0],
                accounts[1],
                "between_companies",
            )
        when += ctx.rng.uniform(1.0, 3.5) if len(accounts) == 1 else ctx.rng.uniform(0.8, 1.9)
        share = ctx.rng.uniform(0.87, 0.91) if ctx.hard else ctx.rng.uniform(0.93, 0.97)
        ctx.pay(ctx.at(when, 12), "WIRE", amount * share, accounts[-1], destination, "outflow")


def shell_lookalike(ctx: Context) -> None:
    """A young or holding company that receives funding and then pays real running costs over several weeks."""
    accounts = [ctx.customer(p, "SUBJECT") for p in ctx.people]
    _shared_parent(ctx)
    investor = ctx.parties(1, category="PROFESSIONAL_SERVICES")[0]
    amount = ctx.rng.uniform(25000, 115000)
    ctx.pay(ctx.at(0.4, 10), "WIRE", amount, investor, accounts[0], "funding")
    if len(accounts) > 1:
        ctx.pay(
            ctx.at(ctx.rng.uniform(3, 9), 11),
            "INTERNAL_TRANSFER",
            amount * ctx.rng.uniform(0.2, 0.45),
            accounts[0],
            accounts[1],
            "intercompany",
        )
    if ctx.hard:  # a holding company passes a dividend on quickly, but also pays its running costs
        ctx.pay(
            ctx.at(ctx.rng.uniform(1.0, 3.0), 12),
            "WIRE",
            amount * ctx.rng.uniform(0.55, 0.7),
            accounts[0],
            ctx.parties(1, party_type="FINANCIAL_INSTITUTION")[0],
            "dividend",
        )
    for account, company_owner in zip(accounts, ctx.people):
        staffed = bool(
            company_owner.business.employees
        )  # a company with no employees pays no wages
        costs = (
            ctx.parties(1, category="PAYROLL" if staffed else "GENERAL_RETAIL")[0],
            ctx.parties(1, category="UTILITIES")[0],
            ctx.parties(1, category="PROFESSIONAL_SERVICES")[0],
        )
        for week, payee in enumerate(costs):
            ctx.pay(
                ctx.at(8 + week * 9 + ctx.rng.uniform(0, 4)),
                "ACH",
                amount * ctx.rng.uniform(0.03, 0.09),
                account,
                payee,
                "running_cost",
            )


# ── trade-based laundering ──
def _trader(cell, customer, variant) -> bool:
    """Eligibility: a company in import, export or wholesale."""
    return customer.business is not None and customer.business.industry in TRADE_INDUSTRIES


def _invoice_order(
    ctx: Context,
    account,
    partner,
    day_offset: float,
    price_factor: float,
    delivered_parts: tuple,
    instalments: tuple,
) -> None:
    """Writes one invoice from a foreign seller, its shipments and the payments for it."""
    hs_code = ctx.rng.choice(list(COMMODITIES))
    price = (
        COMMODITIES[hs_code][2] * 1.15 * price_factor
    )  # 1.15 x typical is the top of the normal range
    quantity = max(2.0, round(ctx.rng.uniform(12000, 55000) / price))
    invoice = ctx.ledger.invoice(
        ctx.day(day_offset),
        partner.business.business_id,
        account[1].business.business_id,
        hs_code,
        quantity,
        price,
        "invoice",
    )
    for number, part in enumerate(delivered_parts):
        ctx.ledger.shipment(
            invoice,
            ctx.day(day_offset + 2 + 4 * number),
            quantity * part,
            partner.country,
            HOME_COUNTRY,
            step="shipment",
        )
    for number, part in enumerate(instalments):
        ctx.pay(
            ctx.at(day_offset + 5 + 7 * number, 11),
            "WIRE",
            float(invoice["total_amount"]) * part,
            account[0],
            partner,
            "invoice_payment",
            invoice=invoice["invoice_id"],
        )


def trade_illicit(ctx: Context) -> None:
    """A: prices far above the normal range. B: paid in full, but little or nothing is shipped."""
    owner = ctx.people[0]
    account = (ctx.customer(owner, "SUBJECT"), owner)
    partner = ctx.parties(1, category="IMPORT_EXPORT", foreign=True, role="DESTINATION")[0]
    for number in range(2 if ctx.hard else 3):
        if ctx.slot.variant == "A":
            factor = ctx.rng.uniform(1.45, 1.7) if ctx.hard else ctx.rng.uniform(1.8, 3.2)
            _invoice_order(ctx, account, partner, number * 13, factor, (1.0,), (1.0,))
        else:
            shipped = ctx.rng.choice(((), (ctx.rng.uniform(0.1, 0.4),)))
            _invoice_order(
                ctx, account, partner, number * 13, ctx.rng.uniform(0.82, 0.98), shipped, (1.0,)
            )


def trade_lookalike(ctx: Context) -> None:
    """Real price swings, part shipments that add up, and payment by instalments."""
    owner = ctx.people[0]
    account = (ctx.customer(owner, "SUBJECT"), owner)
    partner = ctx.parties(1, category="IMPORT_EXPORT", foreign=True)[0]
    for number in range(ctx.rng.randint(2, 3)):
        spike = ctx.hard and number == 0  # one unusual price, once
        factor = ctx.rng.uniform(1.5, 1.8) if spike else ctx.rng.uniform(0.82, 1.14)
        parts = ctx.rng.choice(((1.0,), (0.6, 0.4), (0.5, 0.5)))
        _invoice_order(
            ctx, account, partner, number * 13, factor, parts, ctx.rng.choice(((1.0,), (0.5, 0.5)))
        )


# ── cash-intensive businesses ──
def _cash_business(cell, customer, variant) -> bool:
    """Eligibility: a company that is expected to handle cash."""
    return customer.business is not None and bool(customer.business.expected_cash)


def _deposits(ctx: Context, account, total: float, rising: bool) -> float:
    """Writes cash takings over about four weeks, all under the reporting limit. Output: the day offset of the last one."""
    count = max(10, ceil(total / 7500) + ctx.rng.randint(1, 3))
    amounts = split_amount(ctx.rng, total, count, 0.12)
    if rising:
        amounts.sort()
    place, span = ctx.cash_places(1)[0], ctx.rng.uniform(24, 28)
    for number, amount in enumerate(amounts):
        ctx.pay(
            ctx.at(span * number / (count - 1), ctx.rng.randint(9, 18)),
            "CASH_DEPOSIT",
            amount,
            None,
            account,
            "takings",
            location=place,
        )
    return span


def cash_illicit(ctx: Context) -> None:
    """Cash far above what the business should take in, without matching purchases, then moved away."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "COLLECTOR")
    factor = ctx.rng.uniform(2.75, 3.0) if ctx.hard else ctx.rng.uniform(3.2, 4.4)
    total = owner.business.expected_cash * factor
    last = _deposits(ctx, account, total, rising=ctx.slot.variant == "B")
    destination = ctx.parties(
        1,
        party_type="PERSON" if ctx.slot.variant == "B" else "FINANCIAL_INSTITUTION",
        foreign=True,
        role="DESTINATION",
    )[0]
    for share in split_amount(ctx.rng, total * ctx.rng.uniform(0.68, 0.88), 2, 0.1):
        ctx.pay(
            ctx.at(last + ctx.rng.uniform(1.0, 5.0), 11),
            "WIRE",
            share,
            account,
            destination,
            "move_out",
        )
    ctx.pay(
        ctx.at(ctx.rng.uniform(3, 20)),
        "ACH",
        total * ctx.rng.uniform(0.02, 0.07),
        account,
        ctx.parties(1, category="IMPORT_EXPORT")[0],
        "token_purchase",
    )


def cash_lookalike(ctx: Context) -> None:
    """A busy season or a growing business: much more cash, and supplier purchases that rise with it."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    factor = ctx.rng.uniform(3.0, 4.0) if ctx.hard else ctx.rng.uniform(2.2, 3.4)
    total = owner.business.expected_cash * factor
    last = _deposits(ctx, account, total, rising=ctx.slot.variant == "B")
    suppliers = ctx.parties(3, category="IMPORT_EXPORT")
    for payee, share in zip(
        suppliers, split_amount(ctx.rng, total * ctx.rng.uniform(0.52, 0.72), len(suppliers))
    ):
        ctx.pay(ctx.at(ctx.rng.uniform(6, last + 6)), "ACH", share, account, payee, "supplier")
    if owner.business.employees:
        ctx.pay(
            ctx.at(ctx.rng.uniform(10, last + 6)),
            "ACH",
            total * ctx.rng.uniform(0.08, 0.15),
            account,
            ctx.parties(1, category="PAYROLL")[0],
            "wages",
        )


PATTERNS = (
    Pattern(
        "SHELL_COMPANY",
        _shell_like,
        lambda variant: 2 if variant == "B" else 1,
        shell_illicit,
        shell_lookalike,
    ),
    Pattern("TRADE_BASED", _trader, lambda variant: 1, trade_illicit, trade_lookalike),
    Pattern("CASH_INTENSIVE", _cash_business, lambda variant: 1, cash_illicit, cash_lookalike),
)
