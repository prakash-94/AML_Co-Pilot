"""Made-up price history of the traded goods (stage 6C-2 step 7, D-153). Used by the c6 profile only.

For each goods type there is one price range for each month of the data: the typical price drifts a little from month
to month, and now and then one month holds a market shock. Trade invoices, ordinary ones and stories' alike, are priced
from the range in force on their issue date. Everything comes from the recipe's seed, from its own random stream.
"""

from datetime import date, timedelta
from functools import lru_cache

from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.reference import COMMODITIES
from aml_platform.generator.seeded import opaque_id, stream

SOURCE = "SYNTHETIC-PRICE-DESK"
DRIFT = 0.03  # the most the typical price moves from one month to the next
BAND = 0.15  # half-width of the ordinary range around the typical price (as the fixed reference range)
SHOCK_UP, SHOCK_DOWN = (1.2, 1.35), (0.72, 0.82)
BASELINE, SHOCK = "SYNTHETIC_BASELINE", "SYNTHETIC_SHOCK"


def _months(start: date, end: date) -> list[tuple[date, date]]:
    """Output: (first day, last day) of every month the period touches, cut to the period."""
    found, first = [], start
    while first <= end:
        following = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        found.append((first, min(following - timedelta(days=1), end)))
        first = following
    return found


@lru_cache(maxsize=8)
def ranges(cfg: GeneratorConfig) -> dict[str, tuple[tuple, ...]]:
    """Input: a recipe. Output: goods code -> its monthly (from, to, low, typical, high, provenance), in time order.

    Covers a little before the period too, so an invoice dated on its first day has a range.
    """
    months = _months(cfg.period_start.replace(day=1), cfg.period_end)
    found = {}
    for code, (_, _, base) in COMMODITIES.items():
        rng = stream(cfg.seed, "prices", code)
        shocks = set(rng.sample(range(1, len(months)), rng.randint(1, 2)))
        level, rows = 1.0, []
        for number, (first, last) in enumerate(months):
            level *= 1 + rng.uniform(-DRIFT, DRIFT)
            shock = number in shocks
            factor = level * (rng.uniform(*rng.choice((SHOCK_UP, SHOCK_DOWN))) if shock else 1.0)
            typical = round(base * factor, 4)
            rows.append((first, last, round(typical * (1 - BAND), 4), typical, round(typical * (1 + BAND), 4), SHOCK if shock else BASELINE))
        found[code] = tuple(rows)
    return found


def typical_on(cfg: GeneratorConfig, code: str, day: date) -> float:
    """Input: a recipe, a goods code and a date inside the data. Output: the typical price in force that day.

    Raises KeyError for a date the history does not cover, so a missing price is never replaced by a guess (D-006).
    """
    for first, last, _, typical, _, _ in ranges(cfg)[code]:
        if first <= day <= last:
            return typical
    raise KeyError(f"no price for {code} on {day}")


def history_rows(cfg: GeneratorConfig) -> list[dict]:
    """Input: a recipe. Output: the rows of the price-history input file (DM2)."""
    return [
        {
            "price_history_id": opaque_id(cfg.seed, "PRH", code, number),
            "hs_code": code,
            "effective_from": first.isoformat(),
            "effective_to": last.isoformat(),
            "currency_code": "USD",
            "price_low": f"{low:.4f}",
            "price_typical": f"{typical:.4f}",
            "price_high": f"{high:.4f}",
            "source": SOURCE,
            "provenance": provenance,
        }
        for code, found in ranges(cfg).items()
        for number, (first, last, low, typical, high, provenance) in enumerate(found)
    ]
