"""When the bank records a payment, and what arrives late (stage 6C-2 step 6, D-152). Used by the c6 profile only.

`event_ts` is when a payment happened; `posted_ts` is when the bank recorded it. About 85% are recorded the same day,
12% one to three days later and 3% four to fifteen days later (D-146, within 3 points). Events on weekends and
holidays are delayed more often, and a delayed payment is recorded on a business day. Payments with parties served by
two slow outside feeds are always two to five days late. One further feed is connected late: its recent incoming
payments are all recorded together just after the data's cut-off.

Every draw comes from its own random stream, named after the payment or party, so it changes nothing else.
"""

from datetime import date, datetime, time, timedelta
from functools import lru_cache

from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.seeded import stream

SAME_DAY, SHORT, LONG = 0.85, 0.12, 0.03  # the approved mixture
SHORT_DAYS, LONG_DAYS, SLOW_DAYS = (1, 3), (4, 15), (2, 5)
NON_BUSINESS_WEIGHT = 2.0  # an event on a weekend or holiday is this many times likelier to be recorded late
HOLIDAYS = ((1, 1), (5, 1), (7, 4), (12, 25))  # made-up bank holidays (month, day)
SLOW_BANKS = ("SYNBANK-SLOWFEED1", "SYNBANK-SLOWFEED2")
NEW_FEED_BANK = "SYNBANK-NEWFEED1"
SLOW_PARTY_SHARE, NEW_FEED_PARTY_SHARE = 0.02, 0.02  # of outside parties
SLOW_PAYMENT_SHARE = 0.012  # of payments, as measured: taken out of the ordinary draws so the whole keeps the mixture
BACKFILL_DAYS = 60  # the late-connected feed sends this many days of history at once


def business_day(day: date) -> bool:
    """Output: True when banks work that day."""
    return day.weekday() < 5 and (day.month, day.day) not in HOLIDAYS


def feed_bank(cfg: GeneratorConfig, counterparty_id: str) -> str | None:
    """Input: a recipe and an outside party's id. Output: the special feed that serves the party, or None for most.

    Which parties these are depends on their id alone, never on what any story does with them.
    """
    draw = stream(cfg.seed, "feed", counterparty_id).random()
    if draw < SLOW_PARTY_SHARE:
        return SLOW_BANKS[int(draw / SLOW_PARTY_SHARE * len(SLOW_BANKS))]
    return NEW_FEED_BANK if draw < SLOW_PARTY_SHARE + NEW_FEED_PARTY_SHARE else None


@lru_cache(maxsize=8)
def _calendar_factor(start: date, days: int) -> float:
    """Output: what the weekday chance is multiplied by so that, with weekends and holidays weighted, the whole is unchanged."""
    closed = sum(not business_day(start + timedelta(days=d)) for d in range(days)) / days
    return 1 / (1 - closed + closed * NON_BUSINESS_WEIGHT)


def delay_chances(cfg: GeneratorConfig, day: date) -> tuple[float, float]:
    """Input: a recipe and an event's date. Output: the chance of a short and of a long delay for an ordinary payment."""
    weight = _calendar_factor(cfg.period_start, cfg.period_days) * (1 if business_day(day) else NON_BUSINESS_WEIGHT)
    # the slow feeds' payments are 2 to 5 days late: half of them fall in the short band and half in the long one
    return (SHORT - SLOW_PAYMENT_SHARE / 2) * weight, (LONG - SLOW_PAYMENT_SHARE / 2) * weight


def posted(cfg: GeneratorConfig, transaction_id: str, event: datetime, same_day: datetime, slow: bool) -> datetime:
    """Input: a recipe, a payment's id, when it happened, when it would be recorded that day and whether a slow feed
    serves it. Output: when the bank records it. Never earlier than the event.
    """
    rng = stream(cfg.seed, "posting", transaction_id)
    short, long = delay_chances(cfg, event.date())
    draw = rng.random()
    if slow:
        band = SLOW_DAYS
    elif draw < long:
        band = LONG_DAYS
    elif draw < long + short:
        band = SHORT_DAYS
    else:
        return max(event, min(same_day, datetime.combine(event.date(), time(23, 59, 59))))
    days = [event.date() + timedelta(days=d) for d in range(band[0], band[1] + 1)]
    open_days = [d for d in days if business_day(d)] or days
    return datetime.combine(rng.choice(open_days), time(rng.randint(6, 17), rng.randrange(60), rng.randrange(60)))


def cut_off(cfg: GeneratorConfig) -> date:
    """Output: the last day whose records a part's ordinary files hold."""
    return cfg.period_end


def split_late(cfg: GeneratorConfig, ledger, referenced: set[str]) -> tuple[list[dict], list[dict]]:
    """Input: a recipe, a finished batch ledger and the payment ids other records point to.

    Output: (payments recorded by the cut-off, payments that arrive afterwards). Incoming payments of the late-connected
    feed from the last 60 days are held back whatever their delay, and recorded together the day after the cut-off;
    one that anything else points to is left where it is, so no record is separated from what it refers to.
    """
    last = cut_off(cfg)
    first_held = last - timedelta(days=BACKFILL_DAYS - 1)
    catch_up = f"{(last + timedelta(days=1)).isoformat()}T06:00:00Z"
    on_time, late = [], []
    for row in ledger.payments:
        source, target = row["_source"], row["_target"]
        held = (
            getattr(source, "bank_identifier", None) == NEW_FEED_BANK
            and hasattr(target, "account_id")
            and row["transaction_status"] == "COMPLETED"
            and row["session_id"] is None
            and row["invoice_id"] is None
            and row["transaction_id"] not in referenced
            and first_held <= date.fromisoformat(row["event_ts"][:10]) <= last
        )
        if held:
            row["posted_ts"] = catch_up
            late.append(row)
        elif row["posted_ts"] is not None and date.fromisoformat(row["posted_ts"][:10]) > last:
            late.append(row)
        else:
            on_time.append(row)
    return on_time, late


def lateness(rows: list[dict]) -> dict[str, int]:
    """Input: payment rows. Output: transaction id -> days between the event and its recording (rejected ones are absent)."""
    return {
        r["transaction_id"]: (date.fromisoformat(r["posted_ts"][:10]) - date.fromisoformat(r["event_ts"][:10])).days
        for r in rows
        if r["posted_ts"] is not None
    }
