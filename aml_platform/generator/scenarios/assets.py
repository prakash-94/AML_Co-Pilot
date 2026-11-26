"""Crypto cycling, real estate, luxury goods, hawala and sanctions evasion: laundering variants and innocent look-alikes."""

from datetime import timedelta
from itertools import pairwise

from aml_platform.generator import names
from aml_platform.generator.reference import COMMODITIES, HOME_COUNTRY, RISK_BY_COUNTRY
from aml_platform.generator.scenarios.base import Context, Pattern, anyone, split_amount

HIGH_RISK = tuple(c for c, risk in RISK_BY_COUNTRY.items() if risk == "HIGH")
MEDIUM_RISK = tuple(c for c, risk in RISK_BY_COUNTRY.items() if risk == "MEDIUM")
LUXURY = ("LUXURY_GOODS", "JEWELLERY", "VEHICLES", "ART")


# ── cryptocurrency conversion and cycling ──
def _crypto_chain(
    ctx: Context, account, wallets: list, amount: float, start: float, gaps: tuple, exchange
) -> tuple:
    """Buys crypto with bank money and moves it along the wallets. Output: (day offset reached, last wallet)."""
    ctx.pay(ctx.at(start, 9), "CRYPTO_ONRAMP", amount, account, exchange, "onramp")
    onramp = ctx.ledger.payments[-1]["transaction_id"]
    venue = ctx.venue(exchange)
    ctx.ledger.crypto(
        ctx.at(start, 9) + timedelta(minutes=45),
        "BUY",
        venue,
        wallets[0],
        "SYNCOIN",
        amount,
        linked=onramp,
        step="buy",
    )
    when = start
    for number, (sender, receiver) in enumerate(pairwise(wallets)):
        when += ctx.rng.uniform(*gaps)
        ctx.ledger.crypto(
            ctx.at(when, 12),
            "TRANSFER",
            sender,
            receiver,
            "SYNCOIN",
            amount * (0.99 - 0.005 * number),
            step="move",
        )
    return when, wallets[-1]


def _sell(ctx: Context, wallet, exchange, target_account, value: float, when: float) -> None:
    """Sells crypto at an exchange and receives the money in a bank account."""
    ctx.pay(ctx.at(when, 14), "CRYPTO_OFFRAMP", value, exchange, target_account, "offramp")
    offramp = ctx.ledger.payments[-1]["transaction_id"]
    ctx.ledger.crypto(
        ctx.at(when, 13),
        "SELL",
        wallet,
        ctx.venue(exchange),
        "SYNSTABLE",
        value,
        linked=offramp,
        step="sell",
    )


def crypto_illicit(ctx: Context) -> None:
    """Bank money becomes crypto, jumps across wallets (A: through a mixing service) and returns within days."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SOURCE")
    target = account if len(ctx.people) == 1 else ctx.customer(ctx.people[1], "DESTINATION")
    exchange = ctx.parties(1, category="CRYPTO_SERVICES", role="FACILITATOR")[0]
    funder = ctx.parties(1, party_type="FINANCIAL_INSTITUTION", foreign=True, role="SOURCE")[0]
    amount = ctx.rng.uniform(16000, 68000)
    ctx.pay(ctx.at(0.3, 10), "WIRE", amount, funder, account, "funding")
    wallets = [
        ctx.new_wallet("SELF_HOSTED", owner, "PASS_THROUGH"),
        ctx.new_wallet("UNKNOWN", role="PASS_THROUGH"),
    ]
    if ctx.slot.variant == "A":
        wallets += [
            ctx.new_wallet("MIXING_SERVICE", role="FACILITATOR"),
            ctx.new_wallet("UNKNOWN", role="PASS_THROUGH"),
        ]
    else:
        wallets += [
            ctx.new_wallet("UNKNOWN", role="PASS_THROUGH"),
            ctx.new_wallet("SELF_HOSTED", role="PASS_THROUGH"),
        ]
    gaps = (1.4, 1.8) if ctx.hard else (0.4, 1.1)
    when, last = _crypto_chain(ctx, account, wallets, amount * 0.96, 0.9, gaps, exchange)
    ctx.ledger.crypto(
        ctx.at(when + 0.3, 12),
        "SWAP",
        last,
        last,
        "SYNCOIN",
        amount * 0.93,
        received_asset="SYNSTABLE",
        step="swap",
    )
    _sell(
        ctx,
        last,
        exchange,
        target,
        amount * ctx.rng.uniform(0.82, 0.92),
        when + ctx.rng.uniform(1.0, 1.8),
    )


def crypto_lookalike(ctx: Context) -> None:
    """A frequent trader: buys, moves coins between own wallets, trades, and sells weeks later."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    exchange = ctx.parties(1, category="CRYPTO_SERVICES")[0]
    amount = ctx.rng.uniform(5000, 60000)
    wallets = [ctx.new_wallet("SELF_HOSTED", owner) for _ in range(4 if ctx.hard else 2)]
    when, last = _crypto_chain(ctx, account, wallets, amount, 0.5, (0.5, 3.0), exchange)
    ctx.ledger.crypto(
        ctx.at(when + ctx.rng.uniform(2, 8), 12),
        "SWAP",
        last,
        last,
        "SYNCOIN",
        amount * 0.97,
        received_asset="SYNSTABLE",
        step="swap",
    )
    sold = ctx.rng.uniform(26, 44)
    value = amount * ctx.rng.uniform(0.75, 1.35)
    _sell(ctx, last, exchange, account, value, sold)
    if len(ctx.people) > 1:  # variant B: part of the proceeds goes to a relative afterwards
        relative = ctx.customer(ctx.people[1], "SUBJECT")
        ctx.pay(
            ctx.at(sold + ctx.rng.uniform(2, 6), 10),
            "INTERNAL_TRANSFER",
            value * ctx.rng.uniform(0.2, 0.5),
            account,
            relative,
            "family_gift",
        )


# ── real estate and luxury goods ──
def _individual(cell, customer, variant) -> bool:
    """Eligibility: a person with a declared income."""
    return not customer.is_business and customer.income is not None


def _modest_spender(cell, customer, variant) -> bool:
    """Eligibility for luxury patterns: a person whose expected monthly activity is modest."""
    return _individual(cell, customer, variant) and customer.expected_monthly_volume <= 12000


def real_estate_illicit(ctx: Context) -> None:
    """Money from several unrelated companies (B: all abroad) pays for property far above declared income."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    price = max(60000.0, owner.income * ctx.rng.uniform(1.6, 3.4))
    seller = ctx.parties(1, category="REAL_ESTATE", role="DESTINATION")[0]
    count = 3 if ctx.hard else ctx.rng.randint(4, 5)
    if ctx.slot.variant == "A":
        pool = (
            ctx.cell.parties("PROFESSIONAL_SERVICES")
            + ctx.cell.parties("IMPORT_EXPORT")
            + ctx.cell.parties(party_type="FINANCIAL_INSTITUTION")
        )
    else:
        pool = ctx.cell.parties("IMPORT_EXPORT", foreign=True) + ctx.cell.parties(
            party_type="FINANCIAL_INSTITUTION", foreign=True
        )
    sources = ctx.rng.sample(pool, count)
    for source, share in zip(
        sources, split_amount(ctx.rng, price * ctx.rng.uniform(0.86, 1.03), count, 0.2)
    ):
        ctx.entity("COUNTERPARTY", source.counterparty_id, "SOURCE")
        ctx.pay(ctx.at(ctx.rng.uniform(1, 17)), "WIRE", share, source, account, "funding")
    ctx.pay(ctx.at(ctx.rng.uniform(21, 27), 11), "WIRE", price, account, seller, "purchase")


def real_estate_lookalike(ctx: Context) -> None:
    """A real purchase paid from savings, a family gift or the sale of another property."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    price = max(60000.0, owner.income * ctx.rng.uniform(1.6, 3.4))
    seller = ctx.parties(1, category="REAL_ESTATE")[0]
    story = ctx.rng.choice(("savings", "gift", "sale"))
    if story == "savings" and len(owner.accounts) < 2:
        story = "gift"
    if story == "savings":
        ctx.customer(owner, "SUBJECT", owner.accounts[1])
        ctx.pay(
            ctx.at(ctx.rng.uniform(8, 17)),
            "INTERNAL_TRANSFER",
            price * ctx.rng.uniform(0.7, 0.95),
            owner.accounts[1],
            account,
            "own_savings",
        )
    elif story == "gift":
        family = ctx.parties(2 if ctx.hard else 1, party_type="PERSON")
        for person, share in zip(
            family, split_amount(ctx.rng, price * ctx.rng.uniform(0.8, 1.0), len(family), 0.05)
        ):
            ctx.pay(ctx.at(ctx.rng.uniform(5, 17)), "WIRE", share, person, account, "family_gift")
    else:
        buyer_firm = ctx.parties(1, category="REAL_ESTATE")[0]
        ctx.pay(
            ctx.at(ctx.rng.uniform(5, 17)),
            "WIRE",
            price * ctx.rng.uniform(0.85, 1.15),
            buyer_firm,
            account,
            "property_sale",
        )
    ctx.pay(ctx.at(ctx.rng.uniform(21, 27), 11), "WIRE", price, account, seller, "purchase")


def _luxury_total(ctx: Context, owner) -> float:
    """Output: a spending total far above the customer's expected monthly activity, for either kind of scenario."""
    return min(60000.0, max(40000.0, owner.expected_monthly_volume * ctx.rng.uniform(3.6, 6.0)))


def _buy_luxury(ctx: Context, account, total: float, count: int, role: str | None) -> None:
    """Writes the purchases."""
    shops = [
        ctx.rng.choice(ctx.cell.parties(category)) for category in ctx.rng.sample(LUXURY, count)
    ]
    for number, (shop, share) in enumerate(zip(shops, split_amount(ctx.rng, total, count, 0.2))):
        if role:
            ctx.entity("COUNTERPARTY", shop.counterparty_id, role)
        ctx.pay(
            ctx.at(ctx.rng.uniform(11, 13) + number * ctx.rng.uniform(2, 7), 15),
            "WIRE",
            share,
            account,
            shop,
            "purchase",
        )


def luxury_illicit(ctx: Context) -> None:
    """Cash (A) or money from third parties (B) arrives and is quickly turned into high-value goods."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    total = _luxury_total(ctx, owner)
    funding = (
        total * ctx.rng.uniform(0.65, 0.75) if ctx.hard else total * ctx.rng.uniform(0.82, 1.0)
    )
    if ctx.slot.variant == "A":
        for share in split_amount(ctx.rng, funding, int(funding // 7200) + 1, 0.12):
            ctx.pay(ctx.at(ctx.rng.uniform(0, 9)), "CASH_DEPOSIT", share, None, account, "funding")
    else:
        sources = ctx.parties(ctx.rng.randint(2, 3), party_type="PERSON", role="SOURCE")
        for source, share in zip(sources, split_amount(ctx.rng, funding, len(sources), 0.2)):
            ctx.pay(ctx.at(ctx.rng.uniform(0, 8)), "WIRE", share, source, account, "funding")
    _buy_luxury(ctx, account, total, 2 if ctx.hard else 3, "DESTINATION")


def luxury_lookalike(ctx: Context) -> None:
    """A large purchase paid from one clear source: an employer bonus or the buyer's own savings."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    total = _luxury_total(ctx, owner)
    if len(owner.accounts) > 1 and ctx.rng.random() < 0.5:
        ctx.customer(owner, "SUBJECT", owner.accounts[1])
        ctx.pay(
            ctx.at(ctx.rng.uniform(2, 8)),
            "INTERNAL_TRANSFER",
            total * ctx.rng.uniform(0.9, 1.05),
            owner.accounts[1],
            account,
            "own_savings",
        )
    else:
        employer = ctx.parties(1, category="PAYROLL")[0]
        ctx.pay(
            ctx.at(ctx.rng.uniform(2, 8)),
            "ACH",
            total * ctx.rng.uniform(0.9, 1.1),
            employer,
            account,
            "bonus",
        )
    _buy_luxury(ctx, account, total, 2 if ctx.hard else 1, None)


# ── hawala and informal value transfer ──
def _hawala_eligible(cell, customer, variant) -> bool:
    """Eligibility: variant A uses people, variant B uses companies."""
    return customer.is_business == (variant == "B")


def hawala_illicit(ctx: Context) -> None:
    """Repeated rounds: many people pay in, and almost the same total goes abroad to the same few parties."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "COLLECTOR")
    settlers = ctx.cell.parties("MONEY_SERVICES", foreign=True) or ctx.cell.parties(
        "IMPORT_EXPORT", foreign=True
    )
    settler = ctx.rng.choice(settlers)
    ctx.entity("COUNTERPARTY", settler.counterparty_id, "DESTINATION")
    pool = ctx.parties(12, party_type="PERSON")
    for cycle in range(2 if ctx.hard else 3):
        base, collected = cycle * 11, 0.0
        last = base
        for number, sender in enumerate(ctx.rng.sample(pool, ctx.rng.randint(4, 6))):
            amount = ctx.rng.uniform(300, 2400)
            collected += amount
            last = base + 0.3 + number * 0.6
            ctx.pay(ctx.at(last, 10), "ACH", amount, sender, account, "collect")
        share = ctx.rng.uniform(0.85, 0.9) if ctx.hard else ctx.rng.uniform(0.9, 0.99)
        ctx.pay(
            ctx.at(last + ctx.rng.uniform(1.2, 2.6), 12),
            "WIRE",
            collected * share,
            account,
            settler,
            "settle",
        )


def hawala_lookalike(ctx: Context) -> None:
    """A: a community savings group paying one member in turn. B: a trader collecting orders and paying a supplier on invoice."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    members = ctx.parties(ctx.rng.randint(4, 6), party_type="PERSON")
    cycles = ctx.rng.randint(2, 3)
    fixed = float(ctx.rng.randrange(300, 1500, 50))
    supplier = (
        ctx.parties(1, category="IMPORT_EXPORT", foreign=True)[0]
        if ctx.slot.variant == "B"
        else None
    )
    for cycle in range(cycles):
        base, collected, last = cycle * 11, 0.0, 0.0
        for number, member in enumerate(members):
            amount = fixed if supplier is None else ctx.rng.uniform(300, 2400)
            collected += amount
            last = base + 0.3 + number * 0.6
            ctx.pay(ctx.at(last, 10), "ACH", amount, member, account, "collect")
        settle = last + ctx.rng.uniform(1.2, 2.6)
        if supplier is None:
            ctx.pay(
                ctx.at(settle, 12),
                "ACH",
                collected,
                account,
                members[cycle % len(members)],
                "payout",
            )
            continue
        hs_code = ctx.rng.choice(list(COMMODITIES))
        price = COMMODITIES[hs_code][2] * ctx.rng.uniform(0.9, 1.1)
        invoice = ctx.ledger.invoice(
            ctx.day(settle - 1),
            supplier.business.business_id,
            owner.business.business_id,
            hs_code,
            max(1.0, collected * 0.95 / price),
            price,
            "invoice",
        )
        ctx.ledger.shipment(
            invoice,
            ctx.day(settle),
            float(invoice["quantity"]),
            supplier.country,
            HOME_COUNTRY,
            step="shipment",
        )
        ctx.pay(
            ctx.at(settle, 12),
            "WIRE",
            float(invoice["total_amount"]),
            account,
            supplier,
            "supplier_payment",
            invoice=invoice["invoice_id"],
        )


# ── sanctions evasion (against an entirely made-up list) ──
def _company(cell, customer, variant) -> bool:
    """Eligibility: any company customer."""
    return customer.is_business


def _payments(ctx: Context, account, party, offsets: tuple, step: str, **extra) -> None:
    """Writes one payment to a party at each day offset."""
    for offset in offsets:
        ctx.pay(
            ctx.at(offset + ctx.rng.uniform(0, 1.5), 11),
            "WIRE",
            ctx.rng.uniform(8000, 42000),
            account,
            party,
            step,
            **extra,
        )


def _traded_payments(ctx: Context, account, owner, party, offsets: tuple) -> None:
    """Lawful trade: every payment has an invoice and a delivered shipment."""
    for offset in offsets:
        hs_code = ctx.rng.choice(list(COMMODITIES))
        price = COMMODITIES[hs_code][2] * ctx.rng.uniform(0.9, 1.1)
        invoice = ctx.ledger.invoice(
            ctx.day(offset),
            party.business.business_id,
            owner.business.business_id,
            hs_code,
            max(1.0, ctx.rng.uniform(8000, 42000) / price),
            price,
            "invoice",
        )
        ctx.ledger.shipment(
            invoice,
            ctx.day(offset + 1),
            float(invoice["quantity"]),
            party.country,
            HOME_COUNTRY,
            step="shipment",
        )
        ctx.pay(
            ctx.at(offset + 3, 11),
            "WIRE",
            float(invoice["total_amount"]),
            account,
            party,
            "trade_payment",
            invoice=invoice["invoice_id"],
        )


def sanctions_illicit(ctx: Context) -> None:
    """A: payments move to a new front party once the old one is listed. B: a listed-like controller pays through a go-between."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    listed = names.company(ctx.rng)
    if ctx.slot.variant == "A":
        country = ctx.rng.choice(MEDIUM_RISK)
        old = ctx.new_party(
            "BUSINESS",
            "IMPORT_EXPORT",
            country,
            -ctx.rng.randint(200, 800),
            "SCREENED_PARTY",
            names.near_copy(ctx.rng, listed),
            with_business=True,
        )
        _payments(ctx, account, old, (0.3, 4.0), "before_listing")
        ctx.list_entry(listed, "ORGANIZATION", ctx.day(8), country)
        front = ctx.new_party(
            "BUSINESS", "IMPORT_EXPORT", country, None, "FACILITATOR", with_business=True
        )
        front.bank_identifier = old.bank_identifier
        _payments(
            ctx, account, front, (11.0, 18.0) if ctx.hard else (11.0, 18.0, 25.0), "after_listing"
        )
        return
    country = ctx.rng.choice(HIGH_RISK)
    controller = ctx.new_company("HOLDING_COMPANY", country, names.near_copy(ctx.rng, listed))
    ctx.control_link(owner.business, controller)
    ctx.entity("BUSINESS", controller.business_id, "CONTROLLER")
    ctx.list_entry(listed, "ORGANIZATION", ctx.start - ctx.rng.randint(5, 40), country)
    middle = ctx.new_party(
        "BUSINESS", "PROFESSIONAL_SERVICES", country, None, "FACILITATOR", with_business=True
    )
    _payments(ctx, account, middle, (1.0, 9.0) if ctx.hard else (1.0, 9.0, 17.0), "after_listing")


def sanctions_lookalike(ctx: Context) -> None:
    """A: a supplier's name merely resembles a listed one. B: lawful, documented trade with a higher-risk country."""
    owner = ctx.people[0]
    account = ctx.customer(owner, "SUBJECT")
    listed = names.company(ctx.rng)
    if ctx.slot.variant == "A":
        country = ctx.rng.choice(MEDIUM_RISK)
        supplier = ctx.new_party(
            "BUSINESS",
            "IMPORT_EXPORT",
            country,
            -ctx.rng.randint(200, 800),
            None,
            names.near_copy(ctx.rng, listed),
            with_business=True,
        )
        ctx.entity("COUNTERPARTY", supplier.counterparty_id, "SCREENED_PARTY")
        _payments(ctx, account, supplier, (0.3, 4.0), "before_listing")
        ctx.list_entry(listed, "ORGANIZATION", ctx.day(8), country)
        _payments(
            ctx, account, supplier, (11.0, 18.0, 25.0), "after_listing"
        )  # the same supplier carries on openly
        if ctx.hard:
            other = ctx.new_party(
                "BUSINESS", "IMPORT_EXPORT", country, None, None, with_business=True
            )
            _payments(ctx, account, other, (14.0, 22.0), "new_supplier")
        return
    country = ctx.rng.choice(HIGH_RISK)
    controller = ctx.new_company("HOLDING_COMPANY", country, names.near_copy(ctx.rng, listed))
    ctx.control_link(owner.business, controller)
    ctx.entity("BUSINESS", controller.business_id, "SCREENED_PARTY")
    ctx.list_entry(listed, "ORGANIZATION", ctx.start - ctx.rng.randint(5, 40), country)
    partner = ctx.new_party("BUSINESS", "IMPORT_EXPORT", country, None, None, with_business=True)
    _traded_payments(ctx, account, owner, partner, (1.0, 12.0, 23.0))


PATTERNS = (
    Pattern(
        "CRYPTO_CYCLING",
        anyone,
        lambda variant: 2 if variant == "B" else 1,
        crypto_illicit,
        crypto_lookalike,
    ),
    Pattern(
        "REAL_ESTATE", _individual, lambda variant: 1, real_estate_illicit, real_estate_lookalike
    ),
    Pattern("LUXURY_ASSET", _modest_spender, lambda variant: 1, luxury_illicit, luxury_lookalike),
    Pattern("HAWALA", _hawala_eligible, lambda variant: 1, hawala_illicit, hawala_lookalike),
    Pattern(
        "SANCTIONS_EVASION", _company, lambda variant: 1, sanctions_illicit, sanctions_lookalike
    ),
)
