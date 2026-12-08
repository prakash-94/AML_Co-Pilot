"""The bank's calendar rhythm (stage 6C-2 step 7, D-153). Used by the c6 profile only.

Pay and payroll fall at the end of a month, bills near the start, bank transfers and cheques mostly on working days,
cash deposits in business hours and some personal online payments in the evening. Only WHEN a payment happens is
decided here, never how many there are or how large they are. Ordinary activity and stories use the same rules.
"""

from datetime import date, timedelta

from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.posting import business_day

# payment type -> how often one drawn on a weekend or holiday stays there; other types happen on any day
CLOSED_KEEP = {"ACH": 0.25, "WIRE": 0.15, "CHECK": 0.3, "INTERNAL_TRANSFER": 0.7}
CASH_HOURS = (9, 16)  # when cash is handed in
EVENING_HOURS, EVENING_SHARE = (18, 22), 0.35  # of personal online payments
EVENING_KINDS = ("ACH", "CARD_PURCHASE")
PAY_FROM_DAY = 24  # pay and payroll fall on a working day from this day of the month on
BILL_DAYS = (1, 10)  # each customer's bills fall on their own day in this range


def settle(cfg: GeneratorConfig, rng, kind: str, day: int, first: int, last: int) -> int:
    """Input: a recipe, a random stream, a payment type, the day drawn and the first and last day allowed.

    Output: the day it happens: the same, or for a transfer drawn on a closed day, usually the next working day.
    """
    keep = CLOSED_KEEP.get(kind)
    if keep is None or business_day(cfg.day(day)) or rng.random() < keep:
        return day
    for step in (*range(1, 5), *range(-1, -5, -1)):
        if first <= day + step <= last and business_day(cfg.day(day + step)):
            return day + step
    return day


def months(cfg: GeneratorConfig, first: int, last: int) -> list[tuple[int, int]]:
    """Output: (year, month) of every month the days first..last touch."""
    start, end = cfg.day(first), cfg.day(last)
    count = (end.year - start.year) * 12 + end.month - start.month + 1
    return [(start.year + (start.month - 1 + k) // 12, (start.month - 1 + k) % 12 + 1) for k in range(count)]


def _working_day(cfg: GeneratorConfig, candidates: list[date], first: int, last: int) -> int | None:
    """Output: the first candidate that is a working day inside the allowed days, as a day number."""
    for found in candidates:
        number = (found - cfg.period_start).days
        if first <= number <= last and business_day(found):
            return number
    return None


def pay_day(cfg: GeneratorConfig, rng, month: tuple[int, int], first: int, last: int) -> int | None:
    """Input: a month and the days allowed. Output: a working day near that month's end (None when none is allowed)."""
    year, number = month
    end = date(year + number // 12, number % 12 + 1, 1) - timedelta(days=1)
    candidates = [date(year, number, d) for d in range(PAY_FROM_DAY, end.day + 1)]
    rng.shuffle(candidates)
    return _working_day(cfg, candidates, first, last)


def bill_day(cfg: GeneratorConfig, month: tuple[int, int], own_day: int, first: int, last: int) -> int | None:
    """Input: a month and the customer's own bill day. Output: that day, or the next working one (None when not allowed)."""
    year, number = month
    start = date(year, number, own_day)
    return _working_day(cfg, [start + timedelta(days=k) for k in range(6)], first, last)


def hour(rng, kind: str, personal_account: bool) -> int | None:
    """Input: a payment type and whether a person's own account pays. Output: an hour, or None for the usual daytime."""
    if kind == "CASH_DEPOSIT":
        return rng.randint(*CASH_HOURS)
    if personal_account and kind in EVENING_KINDS and rng.random() < EVENING_SHARE:
        return rng.randint(*EVENING_HOURS)
    return None
