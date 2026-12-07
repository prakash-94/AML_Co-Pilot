"""Reference data shared by every batch: countries, typologies, places, exchange rates, goods and a made-up list.

Countries other than the home country are invented and use codes that the ISO standard leaves free for
private use (XA to XH), so no made-up risk rating is ever attached to a real country.
"""

from dataclasses import dataclass
from datetime import timedelta

from aml_platform.generator import names
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.seeded import code, opaque_id, stream

HOME_COUNTRY = "US"
COUNTRIES = (
    ("US", "United States", "North America", "LOW"),
    ("XA", "Aldemar (invented)", "North region", "LOW"),
    ("XB", "Brevia (invented)", "North region", "LOW"),
    ("XC", "Corvane (invented)", "East region", "LOW"),
    ("XD", "Deltora (invented)", "East region", "MEDIUM"),
    ("XE", "Estmark (invented)", "South region", "MEDIUM"),
    ("XF", "Ferrin (invented)", "South region", "MEDIUM"),
    ("XG", "Galdera (invented)", "West region", "HIGH"),
    ("XH", "Hesperine (invented)", "West region", "HIGH"),
)
FOREIGN_COUNTRIES = tuple(c[0] for c in COUNTRIES[1:])
RISK_BY_COUNTRY = {c[0]: c[3] for c in COUNTRIES}
US_REGIONS = ("Northeast", "Southeast", "Midwest", "Southwest", "West", "Northwest")

BASE_USD_RATE = {"USD": 1.0, "EUR": 1.09, "GBP": 1.27, "CAD": 0.73}

# code -> (does it normally handle cash?, share of businesses)
INDUSTRIES = {
    "CONVENIENCE_RETAIL": (True, 0.09),
    "FOOD_SERVICE": (True, 0.10),
    "VEHICLE_WASH": (True, 0.05),
    "PARKING": (True, 0.04),
    "MARKET_TRADING": (True, 0.07),
    "IMPORT_EXPORT": (False, 0.14),
    "WHOLESALE": (False, 0.12),
    "CONSULTING": (False, 0.12),
    "SOFTWARE": (False, 0.08),
    "CONSTRUCTION": (False, 0.09),
    "HOLDING_COMPANY": (False, 0.04),
    "MONEY_SERVICES": (False, 0.06),
}
TRADE_INDUSTRIES = ("IMPORT_EXPORT", "WHOLESALE")

# code -> (description, unit, typical price in US dollars)
COMMODITIES = {
    "990101": ("Synthetic goods A (machine parts)", "unit", 120.0),
    "990102": ("Synthetic goods B (textiles)", "roll", 45.0),
    "990103": ("Synthetic goods C (electronic parts)", "box", 260.0),
    "990104": ("Synthetic goods D (food ingredient)", "tonne", 900.0),
    "990105": ("Synthetic goods E (building stone)", "tonne", 150.0),
    "990106": ("Synthetic goods F (plastic pellets)", "tonne", 1100.0),
    "990107": ("Synthetic goods G (furniture)", "piece", 210.0),
    "990108": ("Synthetic goods H (chemicals)", "drum", 380.0),
}

TYPOLOGY_DOCUMENTS = {
    "STRUCTURING": "structuring.md",
    "LAYERING": "rapid_wire_transfers.md",
    "SHELL_COMPANY": "shell_companies.md",
    "CASH_INTENSIVE": "cash_intensive_business.md",
    "CRYPTO_CYCLING": "crypto_conversion_cycling.md",
    "REAL_ESTATE": "real_estate_integration.md",
    "LUXURY_ASSET": "real_estate_integration.md",
    "HAWALA": "hawala_informal_value_transfer.md",
}


@dataclass
class Location:
    """One branch, cash machine or online channel."""

    location_id: str
    location_type: str
    region: str | None


@dataclass
class Reference:
    """Reference rows for the files, plus the lookups the generator needs."""

    rows: dict[str, list[dict]]
    rates: dict[tuple, float]
    locations: list[Location]

    def rate(self, currency: str, day) -> float:
        """Input: a currency and a date. Output: US dollars for one unit. Raises KeyError when there is no rate."""
        return self.rates[(day, currency)]

    def places(self, location_type: str) -> list[Location]:
        """Input: a location type. Output: every location of that type."""
        return [x for x in self.locations if x.location_type == location_type]


def _locations(cfg: GeneratorConfig) -> tuple[list[dict], list[Location]]:
    """Output: location rows and objects: one online channel, then branches and cash machines across the regions."""
    rows, objects = [], []
    branches = cfg.locations * 2 // 5
    for number in range(cfg.locations):
        rng = stream(cfg.seed, "location", number)
        kind = "ONLINE" if number == 0 else ("BRANCH" if number <= branches else "ATM")
        region = None if kind == "ONLINE" else US_REGIONS[number % len(US_REGIONS)]
        location_id = opaque_id(cfg.seed, "LOC", number)
        label = {
            "ONLINE": "Online channel",
            "BRANCH": f"{names.word(rng)} Branch",
            "ATM": f"{names.word(rng)} Cash Machine",
        }[kind]
        rows.append(
            {
                "location_id": location_id,
                "location_type": kind,
                "location_name": label,
                "city": None if kind == "ONLINE" else names.city(rng),
                "region": region,
                "country_code": HOME_COUNTRY,
                "latitude": None if kind == "ONLINE" else f"{rng.uniform(30, 47):.6f}",
                "longitude": None if kind == "ONLINE" else f"{rng.uniform(-122, -72):.6f}",
            }
        )
        objects.append(Location(location_id, kind, region))
    return rows, objects


def _fx(cfg: GeneratorConfig) -> tuple[list[dict], dict]:
    """Output: one rate per day per currency (a gentle random walk; US dollars are always exactly 1)."""
    rows, rates = [], {}
    for currency, base in BASE_USD_RATE.items():
        rng, value = stream(cfg.seed, "fx", currency), base
        for offset in range(cfg.period_days):
            day = cfg.period_start + timedelta(days=offset)
            if currency != "USD":
                value = max(base * 0.9, min(base * 1.1, value * (1 + rng.gauss(0, 0.002))))
            stored = round(value, 8)
            rates[(day, currency)] = stored
            rows.append(
                {
                    "rate_date": day.isoformat(),
                    "from_currency": currency,
                    "to_currency": "USD",
                    "rate": f"{stored:.8f}",
                    "rate_source": "SYNTHETIC",
                }
            )
    return rows, rates


def watchlist_row(
    cfg: GeneratorConfig,
    key: tuple,
    name: str | None,
    entry_type: str,
    listed_day: int,
    country: str | None,
) -> dict:
    """Input: a naming key and the entry's facts. Output: one row of the made-up restricted-party list."""
    return {
        "watchlist_entry_id": opaque_id(cfg.seed, "WLE", *key),
        "list_name": "Synthetic restricted-party list",
        "entry_type": entry_type,
        "listed_name": name,
        "wallet_address": None,
        "country_code": country,
        "listed_date": cfg.day(listed_day).isoformat(),
        "delisted_date": None,
    }


# Made-up sanctions programmes (DM2). They name nothing real.
PROGRAMS = (("SYN-P1", "Synthetic programme one"), ("SYN-P2", "Synthetic programme two"), ("SYN-P3", "Synthetic programme three"))


def registration_identifier(cfg: GeneratorConfig, business_id: str) -> str:
    """Input: a recipe and a company's id. Output: its made-up registration number (DM2).

    Taken from its own random stream, so adding it changes nothing else that is generated.
    """
    return "SYN-REG-" + code(stream(cfg.seed, "registration", business_id), 10)


def list_facts(cfg: GeneratorConfig, row: dict) -> dict:
    """Input: a recipe and a restricted-party list row. Output: the row with a made-up programme added (DM2).

    Every entry gets one, ordinary or not, so having a programme says nothing about a story.
    """
    program = stream(cfg.seed, "programme", row["watchlist_entry_id"]).choice(PROGRAMS)
    row["program_code"], row["program_name"] = program
    return row


def alias_row(cfg: GeneratorConfig, entry: dict, name: str, kind: str, number: int) -> dict:
    """Input: a list entry, another name, its kind and a running number. Output: one row of the alias table (DM2)."""
    entry["alias_group_id"] = opaque_id(cfg.seed, "ALG", entry["watchlist_entry_id"])
    return {
        "alias_id": opaque_id(cfg.seed, "WLA", entry["watchlist_entry_id"], number),
        "watchlist_entry_id": entry["watchlist_entry_id"],
        "alias_name": name,
        "alias_kind": kind,
    }


def base_list_extras(cfg: GeneratorConfig, rows: list[dict]) -> list[dict]:
    """Input: a recipe and the ordinary list entries (changed in place). Output: their alias rows (DM2).

    Ordinary entries also carry identifiers, programmes and other spellings, so none of these marks a planted one.
    """
    aliases = []
    for row in rows:
        list_facts(cfg, row)
        rng = stream(cfg.seed, "list-extras", row["watchlist_entry_id"])
        if rng.random() < 0.4:
            person = row["entry_type"] == "PERSON"
            row["identifier_type"] = "NATIONAL_ID" if person else "COMPANY_REGISTRATION"
            row["identifier_value"] = ("SYN-ID-" if person else "SYN-REG-") + code(rng, 10)
        if rng.random() < 0.3:
            taken = {row["listed_name"]}
            for number, kind in enumerate(rng.sample(("ALIAS", "SPELLING_VARIANT", "FORMER_NAME"), rng.randint(1, 2))):
                name = names.near_copy(rng, row["listed_name"])
                while name in taken:  # one entry never lists the same spelling twice
                    name = names.near_copy(rng, name)
                taken.add(name)
                aliases.append(alias_row(cfg, row, name, kind, number))
    return aliases


def _base_watchlist(cfg: GeneratorConfig) -> list[dict]:
    """Output: invented entries that no customer is built around, so the list is mostly unrelated names."""
    rows = []
    for number in range(40):
        rng = stream(cfg.seed, "watchlist", number)
        person = rng.random() < 0.5
        rows.append(
            watchlist_row(
                cfg,
                ("base", number),
                names.person(rng) if person else names.company(rng),
                "PERSON" if person else "ORGANIZATION",
                -rng.randint(10, 900),
                rng.choice(FOREIGN_COUNTRIES),
            )
        )
    return rows


def build(cfg: GeneratorConfig, typologies: list[tuple[str, str]]) -> Reference:
    """Input: settings and (code, name) pairs of the typologies from the approved model. Output: all reference data."""
    location_rows, locations = _locations(cfg)
    fx_rows, rates = _fx(cfg)
    commodity_rows = [
        {
            "hs_code": hs,
            "description": text,
            "unit": unit,
            "reference_unit_price_usd": f"{price:.4f}",
            "reference_price_low_usd": f"{price * 0.85:.4f}",
            "reference_price_high_usd": f"{price * 1.15:.4f}",
        }
        for hs, (text, unit, price) in COMMODITIES.items()
    ]
    rows = {
        "ref_country": [
            {"country_code": c, "country_name": n, "region": r, "jurisdiction_risk": risk}
            for c, n, r, risk in COUNTRIES
        ],
        "ref_typology": [
            {
                "typology_code": c,
                "typology_name": n,
                "description": f"Reference entry for: {n}",
                "document_name": TYPOLOGY_DOCUMENTS.get(c),
            }
            for c, n in typologies
        ],
        "location": location_rows,
        "fx_rate": fx_rows,
        "commodity": commodity_rows,
        "watchlist_entry": _base_watchlist(cfg),
    }
    return Reference(rows=rows, rates=rates, locations=locations)


def bank_identifier(rng) -> str:
    """Output: an invented bank code that cannot be a real one."""
    return "SYNBANK-" + code(rng, 8)
