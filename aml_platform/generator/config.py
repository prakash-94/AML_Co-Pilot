"""Settings for one generation run. Everything that changes the data is here or in the code, so a run can be repeated."""

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta

GENERATOR_VERSION = "0.1.0"
# The c6 profile (stage 6C, D-144) reports 0.2.0; every other recipe keeps reporting 0.1.0. The version is written into the
# planted-scenario rows of the answer key, and the dataset fingerprint covers those rows, so raising GENERATOR_VERSION itself
# would silently change the pilot's fingerprint (C-071). Always ask version_for(cfg).
GENERATOR_VERSION_C6 = "0.2.0"
# "v1" is the original behaviour and data model DM1 (the default). "c6" is stage 6C and data model DM2.
PROFILES = ("v1", "c6")
DEFAULT_PROFILE = "v1"
# party mix -> the number of outside parties its fixed list needs in every batch
MINIMUM_PARTIES = {"standard": 150, "lean": 125, "c6": 164}


class ConfigError(ValueError):
    """The settings cannot produce a valid dataset."""


@dataclass(frozen=True)
class GeneratorConfig:
    """The recipe of ONE PART of a dataset: its sizes and random seed.

    A dataset is one or more parts. The defaults are the Phase 2 pilot ("P0", D-057), which is one part.
    Nothing here says how many parts there are, so building a part cannot depend on that (D-074).
    """

    name: str = "pilot-p0"
    seed: int = 20261126
    customers: int = 1000
    accounts: int = 2000
    payments: int = 10000
    customers_per_batch: int = 250
    counterparties_per_batch: int = 150
    business_share: float = (
        0.20  # higher than the 5% assumed at full size, so business patterns have enough candidates
    )
    period_start: date = date(2026, 4, 1)
    period_days: int = 180
    history_days: int = (
        90  # past cases and alerts fall here; planted patterns come after it (design rule L5)
    )
    illicit_per_typology: int = 2
    lookalikes_per_illicit: int = 5
    past_cases: int = 50
    legacy_alerts: int = 150
    locations: int = 60
    # The four settings below default to how the test recipes work. The "normal" recipe changes them
    # (D-080 to D-082); the defaults leave every earlier recipe's data exactly as it was.
    transfers: str = "earlier"  # "earlier": any customer so far; "neighbour": nearby parts only
    neighbour_share: float = 0.2  # with "neighbour": how often the other side is in the part before
    exact_business_quota: bool = False  # True: every batch has exactly business_share companies
    party_mix: str = "standard"  # "lean": fewer outside parties, few of them with company records
    # "c6": stage 6C, data model DM2 (D-144). Left out of as_dict while it is "v1", so the saved settings and the
    # configuration hash of every earlier recipe stay exactly as they were.
    profile: str = DEFAULT_PROFILE
    # c6 only (D-150): which scenarios a part holds. "full": 20 laundering and 40 look-alike stories per typology over every
    # three parts. "templates": every development template once per part (the small dry run). Left out of as_dict while empty.
    scenario_plan: str = ""

    def validate(self) -> None:
        """Raise ConfigError when the sizes do not divide into equal batches or cannot work together."""
        if (
            self.customers <= 0
            or self.customers_per_batch <= 0
            or self.customers % self.customers_per_batch
        ):
            raise ConfigError("customers must be a positive multiple of customers_per_batch")
        if self.accounts < self.customers or (self.accounts - self.customers) % self.batches:
            raise ConfigError(
                "accounts must be at least customers, and the extra accounts must split evenly into batches"
            )
        if self.payments <= 0 or self.payments % self.batches:
            raise ConfigError("payments must split evenly into batches")
        if not 0 < self.history_days < self.period_days - 60:
            raise ConfigError("history_days must leave at least 60 days for the monitored period")
        if self.illicit_per_typology < 1 or self.lookalikes_per_illicit < 1:
            raise ConfigError(
                "every typology needs at least one illicit scenario and one look-alike"
            )
        if self.transfers not in ("earlier", "neighbour"):
            raise ConfigError("transfers must be 'earlier' or 'neighbour'")
        if not 0 <= self.neighbour_share < 1:
            raise ConfigError("neighbour_share must be at least 0 and below 1")
        if self.party_mix not in MINIMUM_PARTIES:
            raise ConfigError("party_mix must be 'standard' or 'lean'")
        if self.counterparties_per_batch < MINIMUM_PARTIES[self.party_mix]:
            raise ConfigError(
                f"counterparties_per_batch must be at least {MINIMUM_PARTIES[self.party_mix]} "
                "to hold every kind of outside party"
            )
        if self.locations < 20:
            raise ConfigError("locations must be at least 20")
        if self.profile not in PROFILES:
            raise ConfigError(f"profile must be one of {', '.join(PROFILES)}")
        if self.scenario_plan not in (("full", "templates") if self.profile == "c6" else ("",)):
            raise ConfigError("scenario_plan must be 'full' or 'templates' for c6, and empty for every other profile")

    @property
    def data_model(self) -> str:
        """The data model this recipe writes: DM2 for the c6 profile, DM1 (the frozen original) for every other."""
        return "DM2" if self.profile == "c6" else "DM1"

    @property
    def batches(self) -> int:
        """Number of customer batches in one part (the reference batch 0 is extra)."""
        return self.customers // self.customers_per_batch

    @property
    def extra_accounts_per_batch(self) -> int:
        """Accounts beyond one per customer, per batch."""
        return (self.accounts - self.customers) // self.batches

    @property
    def payments_per_batch(self) -> int:
        """Payments each batch must contain, exactly."""
        return self.payments // self.batches

    @property
    def period_end(self) -> date:
        """Last day of the data."""
        return self.period_start + timedelta(days=self.period_days - 1)

    def day(self, offset: int) -> date:
        """Input: days after the period start (may be negative). Output: the date."""
        return self.period_start + timedelta(days=offset)

    def share(self, total: int, batch: int) -> int:
        """Input: a per-part total and a batch number inside the part, from 1.

        Output: that batch's share; the shares of one part add up to the total.
        """
        base, remainder = divmod(total, self.batches)
        return base + (1 if batch <= remainder else 0)

    def locate(self, batch: int) -> tuple[int, int]:
        """Input: a customer batch number from 1, counted over all parts.

        Output: (which part, counted from 0; which batch inside that part, counted from 1).
        """
        part, local = divmod(batch - 1, self.batches)
        return part, local + 1

    def part_batches(self, part: int) -> range:
        """Input: a part number from 1. Output: its customer batches (batch 0, reference data, is extra)."""
        return range((part - 1) * self.batches + 1, part * self.batches + 1)

    def whole_dataset(self, parts: int) -> "GeneratorConfig":
        """Input: a number of parts. Output: the sizes of the whole dataset, FOR CHECKING ONLY.

        Never generate data with the result: it is a different recipe.
        """
        grows = (
            "customers",
            "accounts",
            "payments",
            "past_cases",
            "legacy_alerts",
            "illicit_per_typology",
        )
        return replace(self, **{name: getattr(self, name) * parts for name in grows})

    def as_dict(self) -> dict:
        """Output: the settings as plain values that can be saved as JSON."""
        values = {**asdict(self), "period_start": self.period_start.isoformat()}
        if self.profile == DEFAULT_PROFILE:
            del values["profile"]  # keeps every earlier recipe's saved settings and hash unchanged
        if not self.scenario_plan:
            del values["scenario_plan"]  # the same reason (D-150)
        return values

    @classmethod
    def from_dict(cls, values: dict) -> "GeneratorConfig":
        """Input: the output of as_dict. Output: the same settings."""
        return replace(
            cls(), **{**values, "period_start": date.fromisoformat(values["period_start"])}
        )

    def fingerprint(self) -> str:
        """Output: a short code that changes when any setting changes."""
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()[:16]


def version_for(cfg: GeneratorConfig) -> str:
    """Input: a recipe. Output: the generator version it reports: 0.2.0 for the c6 profile, 0.1.0 for every other recipe (C-071)."""
    return GENERATOR_VERSION_C6 if cfg.profile == "c6" else GENERATOR_VERSION


# Half the pilot, with the same amount of everything per group of 250 customers. Two of these parts are
# the size of the pilot, so adding a part can be tried without going above the approved size.
HALF_PART = GeneratorConfig(
    name="half-part",
    customers=500,
    accounts=1000,
    payments=5000,
    illicit_per_typology=1,
    past_cases=25,
    legacy_alerts=75,
)

# The "normal" recipe uses the owner's planned mix per 1,000 customers: 2,000 accounts, 20,000
# payments, about 100 businesses, about 500 outside parties and 50 past cases (D-080). Devices are NOT
# set to the planned 500: see D-081. Every part has all 12 patterns once, each with 5 look-alikes.
# A part is 4,000 customers (D-084): with 1,000, one batch could need all 12 of its companies for the
# patterns, so some data could not be built, and suspicious activity was not rare.
NORMAL = GeneratorConfig(
    name="normal",
    customers=4000,
    accounts=8000,
    payments=80000,
    past_cases=200,
    legacy_alerts=600,
    counterparties_per_batch=125,
    business_share=0.05,
    exact_business_quota=True,
    party_mix="lean",
    transfers="neighbour",
    illicit_per_typology=1,
)
# Half of it. Two of these parts have the sizes of one NORMAL part, to try adding a part. Its
# suspicious activity is twice as common, because each part still holds all 12 patterns.
NORMAL_HALF = replace(
    NORMAL,
    name="normal-half",
    customers=2000,
    accounts=4000,
    payments=40000,
    past_cases=100,
    legacy_alerts=300,
)
# Stage 6C recipes (D-144, D-150). A part is 2,000 customers over 545 days: 180 days of history, then 365 days that are
# monitored. 12.5% of customers are companies. The payments per part keep the normal recipe's rate per month (D-080: 20,000
# per 1,000 customers per 180 days), so a longer period does not make accounts quieter. The development datasets are three
# parts of c6-dev: 6C-A with seed 61000001 (the default) and 6C-B with --seed 62000001. The sealed datasets are never made
# from here: their seeds are in the vault.
C6_DEV = replace(
    NORMAL_HALF,
    name="c6-dev",
    seed=61000001,
    profile="c6",
    period_days=545,
    history_days=180,
    business_share=0.125,
    payments=121120,
    counterparties_per_batch=164,
    party_mix="c6",
    scenario_plan="full",
)
# A small run-through only; its seed is not a dataset's. Every development template once in 500 customers. Its payments per
# customer are far fewer than c6-dev's, so it says nothing about volumes (it is there to try the machinery). 10,000
# payments, no more than the pilot: with 5,000, a few outside parties had too few ordinary users to judge sharing (D-153).
C6_DRY = replace(
    HALF_PART,
    name="c6-dry",
    seed=60000001,
    profile="c6",
    payments=10000,
    period_days=545,
    history_days=180,
    business_share=0.125,
    exact_business_quota=True,
    counterparties_per_batch=164,
    party_mix="c6",
    transfers="neighbour",
    scenario_plan="templates",
)
RECIPES = {
    "pilot": GeneratorConfig(),
    "half": HALF_PART,
    "normal": NORMAL,
    "normal-half": NORMAL_HALF,
    "c6-dev": C6_DEV,
    "c6-dry": C6_DRY,
}
