"""One batch's people and things: customers, businesses, accounts, outside parties, devices and wallets.

Design rule L4: every fact here is decided BEFORE any pattern is planted, and no function in this file
knows which customers will be used in a pattern. The KYC risk rating comes from KYC facts only.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache

from aml_platform.generator import names, posting, reference
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.reference import (
    FOREIGN_COUNTRIES,
    HOME_COUNTRY,
    INDUSTRIES,
    RISK_BY_COUNTRY,
    Reference,
)
from aml_platform.generator.seeded import code, opaque_id, stream

KYC_RULE_VERSION = "kyc-rules-1"
ADULT_AGE_DAYS = 6580  # a little over 18 years, whatever leap days fall inside
RECENT_JOINERS = (-75, 60)  # joined, in days from the period start, for customers who count as new

# occupation -> (lowest, highest yearly income in US dollars, main source of funds)
OCCUPATIONS = {
    "Office worker": (32000, 90000, "Salary"),
    "Skilled trade": (35000, 85000, "Salary"),
    "Teacher": (40000, 75000, "Salary"),
    "Nurse": (48000, 95000, "Salary"),
    "Driver": (28000, 60000, "Salary"),
    "Engineer": (65000, 160000, "Salary"),
    "Shop worker": (22000, 45000, "Salary"),
    "Self-employed": (25000, 140000, "Business income"),
    "Student": (3000, 14000, "Family support"),
    "Retired": (18000, 65000, "Pension"),
    "Director": (90000, 450000, "Salary"),
}

# (party type, category, how many per batch, share based abroad, has a company record)
PARTY_MIX = (
    ("MERCHANT", "GENERAL_RETAIL", 34, 0.05, False),
    ("MERCHANT", "UTILITIES", 8, 0.0, False),
    ("BUSINESS", "PAYROLL", 8, 0.0, False),
    ("PERSON", None, 48, 0.12, False),
    ("BUSINESS", "PROFESSIONAL_SERVICES", 8, 0.1, True),
    ("BUSINESS", "IMPORT_EXPORT", 10, 0.8, True),
    ("BUSINESS", "REAL_ESTATE", 6, 0.2, True),
    ("MERCHANT", "LUXURY_GOODS", 3, 0.3, False),
    ("MERCHANT", "JEWELLERY", 2, 0.3, False),
    ("MERCHANT", "VEHICLES", 3, 0.0, False),
    ("MERCHANT", "ART", 2, 0.5, False),
    ("MONEY_SERVICE", "MONEY_SERVICES", 6, 0.7, False),
    ("CRYPTO_EXCHANGE", "CRYPTO_SERVICES", 3, 0.5, False),
    ("FINANCIAL_INSTITUTION", "OTHER", 6, 0.9, False),
    ("GOVERNMENT", None, 3, 0.0, False),
)


# The lean list: 125 per batch, so about 500 per 1,000 customers. Only import and export firms keep a
# company record, because the trade patterns need one; that keeps businesses near 100 per 1,000.
PARTY_MIX_LEAN = (
    ("MERCHANT", "GENERAL_RETAIL", 28, 0.05, False),
    ("MERCHANT", "UTILITIES", 7, 0.0, False),
    ("BUSINESS", "PAYROLL", 7, 0.0, False),
    ("PERSON", None, 40, 0.12, False),
    ("BUSINESS", "PROFESSIONAL_SERVICES", 7, 0.1, False),
    ("BUSINESS", "IMPORT_EXPORT", 9, 0.8, True),
    ("BUSINESS", "REAL_ESTATE", 4, 0.25, False),
    ("MERCHANT", "LUXURY_GOODS", 3, 0.3, False),
    ("MERCHANT", "JEWELLERY", 2, 0.3, False),
    ("MERCHANT", "VEHICLES", 3, 0.0, False),
    ("MERCHANT", "ART", 2, 0.5, False),
    ("MONEY_SERVICE", "MONEY_SERVICES", 5, 0.7, False),
    ("CRYPTO_EXCHANGE", "CRYPTO_SERVICES", 3, 0.5, False),
    ("FINANCIAL_INSTITUTION", "OTHER", 4, 0.9, False),
    ("GOVERNMENT", None, 1, 0.0, False),
)
# c6 (D-150): the lean list with more of the specialised kinds, and more of them abroad, because each specialised party
# serves one kind of story in a batch. kind -> (how many per batch, share based abroad).
C6_SPECIALISED = {
    "PROFESSIONAL_SERVICES": (16, 0.35),
    "IMPORT_EXPORT": (24, 0.75),
    "REAL_ESTATE": (10, 0.25),
    "LUXURY_GOODS": (5, 0.3),
    "JEWELLERY": (4, 0.3),
    "VEHICLES": (5, 0.0),
    "ART": (4, 0.5),
}
PARTY_MIX_C6 = tuple(
    (party_type, category, *C6_SPECIALISED.get(category, (count, abroad)), with_business)
    for party_type, category, count, abroad, with_business in PARTY_MIX_LEAN
)
PARTY_MIXES = {"standard": PARTY_MIX, "lean": PARTY_MIX_LEAN, "c6": PARTY_MIX_C6}

# c6 onboarding (D-150): customers keep joining through the whole period, some of them in campaign weeks. These numbers
# describe the bank's growth and are decided without knowing which customers any story will use.
C6_NEW_SHARE = 0.30  # of customers join between shortly before the period and shortly before its end
C6_CAMPAIGN_SHARE = 0.45  # of those join in a campaign
C6_CAMPAIGNS = 6  # per group of customers
C6_CAMPAIGN_DAYS = 18
C6_LAST_JOIN_MARGIN = 45  # days before the period end, so a newcomer can still be seen doing ordinary things


@dataclass
class Account:
    """One of the bank's accounts."""

    account_id: str
    index: int
    owner_index: int
    account_type: str
    currency: str
    opened_day: int
    status: str = "ACTIVE"
    home_location_id: str | None = None


@dataclass
class Business:
    """One company, whether or not it is a customer."""

    business_id: str
    legal_name: str
    industry: str
    incorporated_day: int
    country: str
    address: str
    employees: int | None
    revenue: int | None
    expected_cash: int | None


@dataclass
class Device:
    """One phone or computer."""

    device_id: str
    device_type: str
    os_family: str
    first_seen_day: int


@dataclass
class Ip:
    """One network address (from a range reserved for documentation, so it can never be a real one)."""

    ip_id: str
    text: str
    country: str
    network_type: str
    anonymizer: bool


@dataclass
class Wallet:
    """One crypto wallet address."""

    wallet_id: str
    address: str
    chain: str
    owner_customer_id: str | None
    owner_counterparty_id: str | None
    category: str
    first_seen_day: int


@dataclass
class Customer:
    """One bank customer with the facts a bank would know before any activity."""

    customer_id: str
    index: int
    customer_type: str
    onboarding_day: int
    residence: str
    full_name: str
    address: str
    personal: dict
    business: Business | None = None
    occupation: str | None = None
    income: int | None = None
    expected_monthly_volume: int = 0
    source_of_funds: str = "Salary"
    is_pep: bool = False
    risk_rating: str = "LOW"
    kyc_rows: list[dict] = field(default_factory=list)
    accounts: list[Account] = field(default_factory=list)
    devices: list[Device] = field(default_factory=list)
    ips: list[Ip] = field(default_factory=list)
    wallets: list[Wallet] = field(default_factory=list)
    activity_weight: float = 1.0

    @property
    def primary(self) -> Account:
        """The customer's first account."""
        return self.accounts[0]

    @property
    def is_business(self) -> bool:
        """True for a business customer."""
        return self.customer_type == "BUSINESS"


@dataclass
class Counterparty:
    """One party outside the bank."""

    counterparty_id: str
    party_type: str
    category: str | None
    country: str
    name: str
    bank_identifier: str | None
    first_seen_day: int
    business: Business | None = None
    paid_from_day: int | None = None  # earliest day money moved to or from this party


@dataclass
class Cell:
    """Everything that belongs to one customer batch."""

    cfg: GeneratorConfig
    ref: Reference
    batch: int
    customers: list[Customer]
    counterparties: list[Counterparty]
    accounts: dict[str, Account]
    holders: list[dict]
    businesses: list[Business]
    ownership: list[dict]
    devices: list[Device]
    ips: list[Ip]
    wallets: list[Wallet]

    def parties(
        self,
        category: str | None = None,
        party_type: str | None = None,
        foreign: bool | None = None,
    ) -> list[Counterparty]:
        """Input: filters. Output: this batch's outside parties that match every filter given."""
        found = [
            p
            for p in self.counterparties
            if (category is None or p.category == category)
            and (party_type is None or p.party_type == party_type)
        ]
        if foreign is not None:
            found = [p for p in found if (p.country != HOME_COUNTRY) == foreign]
        return found

    def owner_of(self, account: Account) -> Customer:
        """Input: an account of this batch. Output: its primary holder."""
        return self.customers[account.owner_index - self.customers[0].index]


@cache
def _business_places(seed: int, group: int, size: int, count: int) -> frozenset[int]:
    """Output: which places of a group of customers are companies, when the number is fixed."""
    return frozenset(stream(seed, "business-places", group).sample(range(size), count))


def customer_is_business(cfg: GeneratorConfig, index: int) -> bool:
    """Input: a customer position. Output: True when that customer is a company. Works without building the batch."""
    if cfg.exact_business_quota:
        # With few companies, chance alone can leave a batch too few for the patterns that need one.
        group, place = divmod(index, cfg.customers_per_batch)
        count = round(cfg.customers_per_batch * cfg.business_share)
        if cfg.profile == "c6":
            # 12.5% of 250 is 31.25: three batches get 31 and the fourth 32, so the share is exact (D-150).
            wanted = cfg.customers_per_batch * cfg.business_share
            count = int((group + 1) * wanted) - int(group * wanted)
        return place in _business_places(cfg.seed, group, cfg.customers_per_batch, count)
    return stream(cfg.seed, "customer-type", index).random() < cfg.business_share


def onboarding_day(cfg: GeneratorConfig, index: int) -> int:
    """Input: a customer position. Output: the day they joined (days from the period start; usually long before it)."""
    rng = stream(cfg.seed, "onboarding", index)
    if cfg.profile == "c6":
        return _c6_onboarding_day(cfg, index, rng)
    return rng.randint(*RECENT_JOINERS) if rng.random() < 0.15 else rng.randint(-2900, -150)


def _c6_onboarding_day(cfg: GeneratorConfig, index: int, rng) -> int:
    """Input: a recipe, a customer position and its random stream. Output: the day that customer joined (c6, D-150).

    Most joined long before the period. The rest join steadily through it, or in one of their group's campaign weeks.
    """
    if rng.random() >= C6_NEW_SHARE:
        return rng.randint(-2900, -150)
    last = cfg.period_days - C6_LAST_JOIN_MARGIN
    if rng.random() >= C6_CAMPAIGN_SHARE:
        return rng.randint(RECENT_JOINERS[0], last)
    group = index // cfg.customers_per_batch
    campaigns = stream(cfg.seed, "campaigns", group)
    # one campaign in each equal slice of the period, so they never all fall together
    width = (last - C6_CAMPAIGN_DAYS - RECENT_JOINERS[0]) // C6_CAMPAIGNS
    starts = [RECENT_JOINERS[0] + k * width + campaigns.randrange(width) for k in range(C6_CAMPAIGNS)]
    return rng.choice(starts) + rng.randrange(C6_CAMPAIGN_DAYS)


def primary_account_index(cfg: GeneratorConfig, customer_index: int) -> int:
    """Input: a customer position. Output: the position of that customer's first account."""
    part, local = divmod(customer_index, cfg.customers)
    return part * cfg.accounts + local


def account_facts(cfg: GeneratorConfig, index: int) -> Account:
    """Input: an account position. Output: the account, computed from the position alone.

    This lets one batch pay an account that belongs to another batch without building that batch.
    Each part owns one block of positions: first one account per customer, then the extra accounts.
    Positions never depend on how many parts exist (D-074).
    """
    rng = stream(cfg.seed, "account", index)
    part, local = divmod(index, cfg.accounts)
    first_customer = part * cfg.customers
    if local < cfg.customers:
        owner = first_customer + local
        opened = onboarding_day(cfg, owner)
        kind = "BUSINESS" if customer_is_business(cfg, owner) else "CHECKING"
    else:
        extra = local - cfg.customers
        owner = (
            first_customer
            + (extra // cfg.extra_accounts_per_batch) * cfg.customers_per_batch
            + rng.randrange(cfg.customers_per_batch)
        )
        recent = rng.random() < 0.06
        opened = max(
            onboarding_day(cfg, owner), rng.randint(-60, 60) if recent else rng.randint(-2000, -150)
        )
        choices = (
            ("BUSINESS", "SAVINGS")
            if customer_is_business(cfg, owner)
            else ("SAVINGS", "CHECKING", "CARD")
        )
        kind = rng.choice(choices)
    currency = "USD" if rng.random() < 0.93 else rng.choice(("EUR", "GBP", "CAD"))
    # Every account stays ACTIVE: accounts marked DORMANT once still made payments.
    return Account(opaque_id(cfg.seed, "ACC", index), index, owner, kind, currency, opened)


def kyc_rating(residence: str, is_pep: bool, industry: str | None) -> str:
    """Input: KYC facts only. Output: LOW, MEDIUM or HIGH (rule version kyc-rules-1)."""
    if is_pep or RISK_BY_COUNTRY[residence] == "HIGH":
        return "HIGH"
    cash = industry is not None and (INDUSTRIES[industry][0] or industry == "MONEY_SERVICES")
    if RISK_BY_COUNTRY[residence] == "MEDIUM" or cash:
        return "MEDIUM"
    return "LOW"


def customer_company_traits(cfg: GeneratorConfig, batch: int) -> dict[int, tuple[str, bool, bool]]:
    """Output: customer position -> (industry, small or young, shares an office) for this batch's companies.

    Dealt as exact shares, not by chance: random draws once left a batch with no eligible trading company.
    """
    first = (batch - 1) * cfg.customers_per_batch
    companies = [
        i for i in range(first, first + cfg.customers_per_batch) if customer_is_business(cfg, i)
    ]
    count, rng = len(companies), stream(cfg.seed, "company-traits", batch)
    exact = {
        name: count * share / sum(s for _, s in INDUSTRIES.values())
        for name, (_, share) in INDUSTRIES.items()
    }
    quota = {name: int(value) for name, value in exact.items()}
    for name in sorted(exact, key=lambda n: exact[n] - quota[n], reverse=True)[
        : count - sum(quota.values())
    ]:
        quota[name] += 1  # largest remainders get the places left over
    industries = [name for name, number in quota.items() for _ in range(number)]
    rng.shuffle(industries)
    small = round(count * 0.45)
    shapes = [(True, True)] * round(small * 0.75) + [(True, False)] * (small - round(small * 0.75))
    shapes += [(False, rng.random() < 0.05) for _ in range(count - small)]
    rng.shuffle(shapes)
    return {
        index: (industry, *shape) for index, industry, shape in zip(companies, industries, shapes)
    }


def paired_offices(traits: dict[int, tuple[str, bool, bool]], offices: list[str]) -> dict[int, str]:
    """Input: a batch's company traits and its office addresses.

    Output: company position -> office, for the small companies that share an office. They are dealt
    two to an office. Left to chance, a batch with few companies sometimes put each at its own office,
    so none of them shared one and the shell company pattern had no company to use (D-086).
    """
    sharing = sorted(i for i, (_, small, shared) in traits.items() if small and shared)
    pairs = max(1, len(sharing) // 2)
    return {index: offices[(number % pairs) % len(offices)] for number, index in enumerate(sharing)}


def new_business(
    cfg: GeneratorConfig,
    rng,
    key: tuple,
    industry: str,
    country: str,
    offices: list[str],
    shape: tuple[bool, bool] | None = None,
) -> Business:
    """Output: a company. Nearly half are small or young, and many of those share an office address (normal)."""
    small = shape[0] if shape else rng.random() < 0.45
    employees = rng.randint(0, 3) if small else rng.randint(4, 120)
    incorporated = rng.randint(-540, -90) if small else rng.randint(-6000, -600)
    shared = shape[1] if shape else rng.random() < (0.75 if small else 0.05)
    cash = rng.randrange(4000, 16001, 250) if INDUSTRIES[industry][0] else None
    revenue = int(rng.uniform(40_000, 300_000) if small else rng.uniform(150_000, 4_000_000))
    return Business(
        opaque_id(cfg.seed, "BUS", *key),
        names.company(rng),
        industry,
        incorporated,
        country,
        rng.choice(offices) if shared else names.street(rng),
        employees,
        revenue,
        cash,
    )


def birth_date(cfg: GeneratorConfig, rng, joined_day: int, student: bool) -> date:
    """Output: a birth date that makes the person at least 18 on the day they joined.

    A review found 33 customers who had joined as children.
    """
    latest = cfg.day(joined_day) - timedelta(days=ADULT_AGE_DAYS)
    earliest = latest - timedelta(days=9 * 365) if student else date(1945, 1, 1)
    return earliest + timedelta(days=rng.randrange((latest - earliest).days + 1))


def _customer(
    cfg: GeneratorConfig, ref: Reference, index: int, offices: list[str], traits: dict
) -> Customer:
    """Output: one customer with personal and KYC facts."""
    rng = stream(cfg.seed, "customer", index)
    joined = onboarding_day(cfg, index)
    residence = HOME_COUNTRY if rng.random() < 0.93 else rng.choice(FOREIGN_COUNTRIES)
    business, occupation, income = None, None, None
    if index in traits:
        industry, *shape = traits[index]
        business = new_business(
            cfg, rng, ("customer", index), industry, residence, offices, tuple(shape)
        )
        business.incorporated_day = min(business.incorporated_day, joined - 30)
        name, volume, funds = (
            business.legal_name,
            int(business.revenue / 12 * rng.uniform(0.7, 1.3)),
            "Business income",
        )
    else:
        occupation = rng.choices(
            list(OCCUPATIONS), weights=(18, 11, 6, 6, 6, 6, 10, 12, 11, 12, 2)
        )[0]
        low, high, funds = OCCUPATIONS[occupation]
        income = int(rng.uniform(low, high))
        name, volume = names.person(rng), int(income / 12 * rng.uniform(0.6, 1.4))
    student = occupation == "Student"
    birth = None if business else birth_date(cfg, rng, joined, student).isoformat()
    personal = {
        "date_of_birth": birth,
        "national_id": None if business else "SYN-ID-" + code(rng, 10),
        "email": f"{name.split()[0]}.{code(rng, 6)}@example.com".lower(),
        "phone_number": "SYN-PH-" + code(rng, 8),
        "street_address": business.address if business else names.street(rng),
        "postal_code": f"SYN-{rng.randint(100, 999)}",
    }
    customer = Customer(
        opaque_id(cfg.seed, "CUS", index),
        index,
        "BUSINESS" if business else "INDIVIDUAL",
        joined,
        residence,
        name,
        personal["street_address"],
        personal,
        business=business,
        occupation=occupation,
        income=income,
        expected_monthly_volume=volume,
        source_of_funds=funds,
        is_pep=rng.random() < 0.012,
        activity_weight=rng.lognormvariate(0, 0.9),
    )
    customer.risk_rating = kyc_rating(
        residence, customer.is_pep, business.industry if business else None
    )
    customer.kyc_rows = _kyc_rows(cfg, rng, customer)
    return customer


def _kyc_rows(cfg: GeneratorConfig, rng, customer: Customer) -> list[dict]:
    """Output: one KYC version, or two when the customer was reviewed during the history window."""
    joined = customer.onboarding_day
    earliest = max(joined + 30, -400)
    review = (
        rng.randint(earliest, cfg.history_days - 10)
        if rng.random() < 0.25 and earliest < cfg.history_days - 10
        else None
    )
    periods = [(joined, review)] + ([(review, None)] if review is not None else [])
    rows = []
    for number, (start, end) in enumerate(periods):
        factor = 1.0 if end is None else rng.uniform(0.9, 1.0)
        rows.append(
            {
                "kyc_profile_id": opaque_id(cfg.seed, "KYC", customer.index, number),
                "customer_id": customer.customer_id,
                "valid_from": cfg.day(start).isoformat(),
                "valid_to": None if end is None else cfg.day(end).isoformat(),
                "occupation": customer.occupation,
                "declared_annual_income_usd": None
                if customer.income is None
                else f"{customer.income * factor:.2f}",
                "expected_monthly_volume_usd": f"{customer.expected_monthly_volume * factor:.2f}",
                "source_of_funds": customer.source_of_funds,
                "risk_rating": customer.risk_rating,
                "risk_rating_rule_version": KYC_RULE_VERSION,
                "is_pep": "true" if customer.is_pep else "false",
                "last_reviewed_date": cfg.day(start).isoformat(),
            }
        )
    return rows


def _device(cfg: GeneratorConfig, rng, key: tuple, first_day: int) -> Device:
    """Output: one device."""
    kind = rng.choices(("PHONE", "COMPUTER", "TABLET", "OTHER"), weights=(62, 28, 9, 1))[0]
    return Device(
        opaque_id(cfg.seed, "DEV", *key),
        kind,
        rng.choice(("OS-A", "OS-B", "OS-C", "OS-D")),
        min(first_day, -1),
    )


def _ip(cfg: GeneratorConfig, rng, key: tuple, country: str) -> Ip:
    """Output: one network address. Some innocent addresses use a proxy, so that alone proves nothing."""
    anonymizer = rng.random() < 0.06
    kind = "HOSTING" if anonymizer else rng.choice(("RESIDENTIAL", "MOBILE", "BUSINESS"))
    text = (
        f"2001:db8:{rng.randrange(65536):x}:{rng.randrange(65536):x}::{rng.randrange(1, 65536):x}"
    )
    return Ip(opaque_id(cfg.seed, "IPA", *key), text, country, kind, anonymizer)


def new_wallet(
    cfg: GeneratorConfig,
    rng,
    key: tuple,
    category: str,
    first_day: int,
    customer_id: str | None = None,
    counterparty_id: str | None = None,
) -> Wallet:
    """Output: one invented wallet address."""
    return Wallet(
        opaque_id(cfg.seed, "WAL", *key),
        "SYNWALLET-" + code(rng, 28),
        rng.choice(("CHAIN-A", "CHAIN-B")),
        customer_id,
        counterparty_id,
        category,
        first_day,
    )


def new_party(
    cfg: GeneratorConfig,
    rng,
    key: tuple,
    party_type: str,
    category: str | None,
    country: str,
    first_day: int,
    with_business: bool = False,
    name: str | None = None,
) -> Counterparty:
    """Output: one outside party, with a company record when asked for."""
    business = None
    if with_business:
        industry = (
            "IMPORT_EXPORT"
            if category == "IMPORT_EXPORT"
            else rng.choice(("CONSULTING", "CONSTRUCTION", "WHOLESALE"))
        )
        business = new_business(cfg, rng, ("party", *key), industry, country, [names.street(rng)])
    if name is None:
        name = (
            names.person(rng)
            if party_type == "PERSON"
            else (business.legal_name if business else names.company(rng))
        )
    elif business:
        business.legal_name = name
    identifier = None if party_type == "CRYPTO_EXCHANGE" else reference.bank_identifier(rng)
    party_id = opaque_id(cfg.seed, "CPY", *key)
    if cfg.profile == "c6" and identifier is not None:
        identifier = posting.feed_bank(cfg, party_id) or identifier  # a few parties sit behind a slow or late feed (D-152)
    return Counterparty(
        party_id,
        party_type,
        category,
        country,
        name,
        identifier,
        first_day,
        business,
    )


def _counterparties(cfg: GeneratorConfig, batch: int) -> list[Counterparty]:
    """Output: this batch's outside parties, with every kind guaranteed to be present."""
    plan = []
    for party_type, category, count, abroad, with_business in PARTY_MIXES[cfg.party_mix]:
        # An exact number are based abroad: drawn by chance, a batch could end up with none.
        foreign = max(1, round(count * abroad)) if abroad else 0
        plan += [(party_type, category, number < foreign, with_business) for number in range(count)]
    plan += [("PERSON", None, False, False)] * (cfg.counterparties_per_batch - len(plan))
    parties = []
    for number, (party_type, category, is_foreign, with_business) in enumerate(plan):
        rng = stream(cfg.seed, "counterparty", batch, number)
        country = rng.choice(FOREIGN_COUNTRIES) if is_foreign else HOME_COUNTRY
        # Some parties are first seen during the period: a "new payee" is normal, not a signal.
        first = (
            rng.randint(0, cfg.period_days - 40) if rng.random() < 0.10 else rng.randint(-1500, -30)
        )
        parties.append(
            new_party(
                cfg, rng, (batch, number), party_type, category, country, first, with_business
            )
        )
    return parties


def _accounts(
    cfg: GeneratorConfig, ref: Reference, batch: int, customers: list[Customer]
) -> dict[str, Account]:
    """Output: this batch's accounts, attached to their owners (primary account first)."""
    first_customer = customers[0].index
    part, local = cfg.locate(batch)
    start_extra = part * cfg.accounts + cfg.customers + (local - 1) * cfg.extra_accounts_per_batch
    indexes = [primary_account_index(cfg, c.index) for c in customers] + list(
        range(start_extra, start_extra + cfg.extra_accounts_per_batch)
    )
    branches, accounts = ref.places("BRANCH"), {}
    for index in indexes:
        account = account_facts(cfg, index)
        account.home_location_id = (
            stream(cfg.seed, "home-branch", index).choice(branches).location_id
        )
        customers[account.owner_index - first_customer].accounts.append(account)
        accounts[account.account_id] = account
    return accounts


def _holders(cfg: GeneratorConfig, batch: int, customers: list[Customer]) -> list[dict]:
    """Output: who holds each account: one primary holder, and sometimes a second person."""
    rows, people = [], [c for c in customers if not c.is_business]
    rng = stream(cfg.seed, "holders", batch)
    for customer in customers:
        for account in customer.accounts:
            opened = cfg.day(account.opened_day).isoformat()
            rows.append(
                {
                    "account_id": account.account_id,
                    "customer_id": customer.customer_id,
                    "holder_role": "PRIMARY",
                    "valid_from": opened,
                    "valid_to": None,
                }
            )
            if rng.random() < 0.10:
                other = rng.choice([p for p in people if p is not customer])
                start = cfg.day(max(account.opened_day, other.onboarding_day)).isoformat()
                rows.append(
                    {
                        "account_id": account.account_id,
                        "customer_id": other.customer_id,
                        "holder_role": rng.choice(("JOINT", "AUTHORIZED")),
                        "valid_from": start,
                        "valid_to": None,
                    }
                )
    return rows


def _ownership(
    cfg: GeneratorConfig, batch: int, customers: list[Customer], offices: list[str]
) -> tuple[list[dict], list[Business]]:
    """Output: who owns each business customer, plus parent companies that are not customers."""
    rng = stream(cfg.seed, "ownership", batch)
    people = [c for c in customers if not c.is_business]
    rows, parents = [], []
    for number, customer in enumerate(c for c in customers if c.is_business):
        link = {
            "ownership_id": opaque_id(cfg.seed, "OWN", batch, number),
            "business_id": customer.business.business_id,
            "owner_customer_id": None,
            "owner_business_id": None,
            "role": "OWNER",
            "ownership_percent": f"{rng.choice((100, 75, 60, 51))}.00",
            "valid_from": cfg.day(customer.business.incorporated_day).isoformat(),
            "valid_to": None,
        }
        if rng.random() < 0.15:
            parent = new_business(
                cfg,
                rng,
                ("parent", batch, number),
                "HOLDING_COMPANY",
                rng.choice((HOME_COUNTRY,) * 4 + FOREIGN_COUNTRIES),
                offices,
            )
            parent.incorporated_day = min(
                parent.incorporated_day, customer.business.incorporated_day
            )
            parents.append(parent)
            link["owner_business_id"] = parent.business_id
        else:
            owner = rng.choice(people)
            link["owner_customer_id"] = owner.customer_id
            adult_on = date.fromisoformat(owner.personal["date_of_birth"]) + timedelta(
                days=ADULT_AGE_DAYS
            )
            link["valid_from"] = max(
                cfg.day(customer.business.incorporated_day), adult_on
            ).isoformat()
        rows.append(link)
        if rng.random() < 0.08:  # some ordinary companies also have a company as director
            director = new_business(
                cfg,
                rng,
                ("director", batch, number),
                "HOLDING_COMPANY",
                rng.choice((HOME_COUNTRY,) * 3 + FOREIGN_COUNTRIES),
                offices,
            )
            director.incorporated_day = min(
                director.incorporated_day, customer.business.incorporated_day
            )
            parents.append(director)
            rows.append(
                {
                    **link,
                    "ownership_id": opaque_id(cfg.seed, "OWN", batch, "director", number),
                    "role": "DIRECTOR",
                    "owner_customer_id": None,
                    "owner_business_id": director.business_id,
                    "ownership_percent": None,
                }
            )
    return rows, parents


def _equipment(
    cfg: GeneratorConfig, batch: int, customers: list[Customer]
) -> tuple[list[Device], list[Ip]]:
    """Gives each customer devices and network addresses; some households share them (normal). Output: the lists."""
    devices, ips = [], []
    for position, customer in enumerate(customers):
        rng = stream(cfg.seed, "equipment", customer.index)
        if position and rng.random() < 0.05:
            relative = customers[rng.randrange(position)]
            customer.devices.append(relative.devices[0])
            customer.ips.append(relative.ips[0])
        for number in range(2 if rng.random() < 0.3 else 1):
            device = _device(cfg, rng, (customer.index, number), rng.randint(-700, -5))
            devices.append(device)
            customer.devices.append(device)
        for number in range(2):
            ip = _ip(cfg, rng, (customer.index, number), customer.residence)
            ips.append(ip)
            customer.ips.append(ip)
    return devices, ips


def _wallets(
    cfg: GeneratorConfig, batch: int, customers: list[Customer], parties: list[Counterparty]
) -> list[Wallet]:
    """Output: exchange wallets, a few wallets of mixing services or unknown owners, and some customers' own wallets."""
    rng = stream(cfg.seed, "wallets", batch)
    wallets = [
        new_wallet(
            cfg,
            rng,
            (batch, "exchange", p.counterparty_id),
            "EXCHANGE",
            -800,
            counterparty_id=p.counterparty_id,
        )
        for p in parties
        if p.party_type == "CRYPTO_EXCHANGE"
    ]
    wallets += [new_wallet(cfg, rng, (batch, "mixer", n), "MIXING_SERVICE", -300) for n in range(2)]
    wallets += [new_wallet(cfg, rng, (batch, "unknown", n), "UNKNOWN", -200) for n in range(10)]
    for customer in customers:
        if stream(cfg.seed, "has-wallet", customer.index).random() < 0.07:
            wallet = new_wallet(
                cfg,
                rng,
                (batch, "own", customer.index),
                "SELF_HOSTED",
                -rng.randint(5, 400),
                customer.customer_id,
            )
            customer.wallets.append(wallet)
            wallets.append(wallet)
    return wallets


def build_cell(cfg: GeneratorConfig, ref: Reference, batch: int) -> Cell:
    """Input: settings, reference data and a batch number from 1. Output: that batch's people and things.

    The same input always gives the same output. No money moves yet.
    """
    offices = [names.street(stream(cfg.seed, "office", batch, n)) for n in range(4)]
    first = (batch - 1) * cfg.customers_per_batch
    traits = customer_company_traits(cfg, batch)
    # With an exact, small number of companies, who shares an office is decided, not left to chance.
    placed = paired_offices(traits, offices) if cfg.exact_business_quota else {}
    customers = [
        _customer(cfg, ref, index, [placed[index]] if index in placed else offices, traits)
        for index in range(first, first + cfg.customers_per_batch)
    ]
    accounts = _accounts(cfg, ref, batch, customers)
    parties = _counterparties(cfg, batch)
    ownership, parents = _ownership(cfg, batch, customers, offices)
    devices, ips = _equipment(cfg, batch, customers)
    businesses = (
        [c.business for c in customers if c.business]
        + [p.business for p in parties if p.business]
        + parents
    )
    return Cell(
        cfg,
        ref,
        batch,
        customers,
        parties,
        accounts,
        _holders(cfg, batch, customers),
        businesses,
        ownership,
        devices,
        ips,
        _wallets(cfg, batch, customers, parties),
    )
