"""The totals over 1, 7, 30 and 90 days that accounts and customers share, each defined once.

Each field's SQL is evaluated for one subject (k) and day over the activity rows (a) that may be
used then (features.usable). p is the payment (for the cash conductor), oc the other side's country,
and {others} is true when the other party is not one of the subject's own accounts.
"""

from dataclasses import dataclass

from aml_platform.gold import (
    DORMANT_DAYS,
    NEAR_THRESHOLD_LOW,
    PLACE_IDLE_DAYS,
    RAPID_HOURS,
    REPORTING_THRESHOLD,
    WINDOWS,
)

MONEY = "DECIMAL(18,2)"


@dataclass(frozen=True)
class Field:
    """One window total: its column, type, meaning, window, the patterns it serves and its SQL."""

    name: str
    kind: str
    nullable: bool
    meaning: str
    window: int | None
    typologies: str
    sql: str


def within(days: int) -> str:
    """Output: the condition that an activity row falls in the last so many days."""
    return f"a.`event_date` > date_add(k.`as_of_date`, -{days})"


def count_if(condition: str, value: str = "a.`transaction_id`") -> str:
    """Output: SQL counting the rows that meet a condition."""
    return f"count(CASE WHEN {condition} THEN {value} END)"


def distinct_if(condition: str, value: str) -> str:
    """Output: SQL counting the different values among rows that meet a condition."""
    return f"count(DISTINCT CASE WHEN {condition} THEN {value} END)"


def money_if(condition: str) -> str:
    """Output: SQL adding up the dollars of rows that meet a condition; no rows is zero."""
    return f"CAST(coalesce(sum(CASE WHEN {condition} THEN a.`amount_usd` END), 0) AS {MONEY})"


IN, OUT = "a.`direction` = 'IN'", "a.`direction` = 'OUT'"
DEPOSIT = "a.`transaction_type` = 'CASH_DEPOSIT'"
PARTY = "coalesce(a.`other_account_id`, a.`other_counterparty_id`)"


def _by_window() -> list[Field]:
    """Output: counts and money in and out for every window."""
    found = []
    for w in WINDOWS:
        found += [
            Field(f"tx_count_{w}d", "INT", False, f"Payments, last {w} day(s)", w, "LAYERING, FUNNEL_ACCOUNT", count_if(within(w))),
            Field(f"in_usd_{w}d", MONEY, False, f"Money in, last {w} day(s)", w, "LAYERING, FUNNEL_ACCOUNT", money_if(f"{IN} AND {within(w)}")),
            Field(f"out_usd_{w}d", MONEY, False, f"Money out, last {w} day(s)", w, "LAYERING", money_if(f"{OUT} AND {within(w)}")),
        ]
    return found


def _conductors() -> str:
    """Output: different people who handed in cash; nothing when nobody was recorded."""
    counted = distinct_if(f"{DEPOSIT} AND {within(30)}", "p.`conductor_token`")
    return f"CASE WHEN {counted} = 0 THEN NULL ELSE {counted} END"


def fields() -> list[Field]:
    """Output: every window total, in column order."""
    near = f"{DEPOSIT} AND a.`amount_usd` >= {NEAR_THRESHOLD_LOW} AND a.`amount_usd` < {REPORTING_THRESHOLD}"
    other = "{others}"
    return [
        *_by_window(),
        Field("cash_in_count_7d", "INT", False, "Cash deposits, 7 days", 7, "STRUCTURING", count_if(f"{DEPOSIT} AND {within(7)}")),
        Field("cash_in_usd_7d", MONEY, False, "Cash deposited, 7 days", 7, "STRUCTURING", money_if(f"{DEPOSIT} AND {within(7)}")),
        Field("cash_in_usd_30d", MONEY, False, "Cash deposited, 30 days", 30, "STRUCTURING, HAWALA", money_if(f"{DEPOSIT} AND {within(30)}")),
        Field("cash_usd_30d", MONEY, False, "Cash in and out, 30 days", 30, "CASH_INTENSIVE", money_if(f"a.`is_cash` AND {within(30)}")),
        Field("near_cash_count_90d", "INT", False, "Cash deposits just under the reporting threshold, 90 days", 90, "STRUCTURING", count_if(f"{near} AND {within(90)}")),
        # Added after D-133 found that 90 days is too long to tell a burst of near-limit deposits from a
        # shop's routine ones. Same definition over shorter windows; nothing existing changes (D-135).
        Field("near_cash_count_30d", "INT", False, "Cash deposits just under the reporting threshold, 30 days", 30, "STRUCTURING, CASH_INTENSIVE", count_if(f"{near} AND {within(30)}")),
        Field("near_cash_count_7d", "INT", False, "Cash deposits just under the reporting threshold, 7 days", 7, "STRUCTURING", count_if(f"{near} AND {within(7)}")),
        Field("cash_places_30d", "INT", False, "Places used for cash, 30 days", 30, "STRUCTURING, FUNNEL_ACCOUNT", distinct_if(f"a.`is_cash` AND {within(30)}", "a.`location_id`")),
        Field("cash_conductors_30d", "INT", True, "Different people who handed in cash, 30 days", 30, "STRUCTURING", _conductors()),
        Field("senders_30d", "INT", False, "Different payers, 30 days", 30, "FUNNEL_ACCOUNT", distinct_if(f"{IN} AND NOT a.`is_cash` AND {within(30)} AND {other}", PARTY)),
        Field("recipients_30d", "INT", False, "Different payees, 30 days", 30, "HAWALA", distinct_if(f"{OUT} AND NOT a.`is_cash` AND {within(30)} AND {other}", PARTY)),
        Field("senders_7d", "INT", False, "Different payers, 7 days", 7, "FUNNEL_ACCOUNT", distinct_if(f"{IN} AND NOT a.`is_cash` AND {within(7)} AND {other}", PARTY)),
        Field("recipients_7d", "INT", False, "Different payees, 7 days", 7, "LAYERING, HAWALA", distinct_if(f"{OUT} AND NOT a.`is_cash` AND {within(7)} AND {other}", PARTY)),
        Field("median_dwell_hours_30d", "DOUBLE", True, "Typical hours money stayed before leaving, 30 days", 30, "MONEY_MULE", f"median(CASE WHEN {OUT} AND {within(30)} THEN a.`hours_since_inflow` END)"),
        Field("cross_border_out_usd_30d", MONEY, False, "Money sent to another country, 30 days", 30, "SANCTIONS_EVASION, HAWALA", money_if(f"{OUT} AND {within(30)} AND a.`other_country_code` <> a.`own_country_code`")),
        Field("rapid_out_usd_30d", MONEY, False, f"Money out within {RAPID_HOURS} hours of money in, 30 days", 30, "MONEY_MULE, LAYERING", money_if(f"{OUT} AND {within(30)} AND a.`hours_since_inflow` <= {RAPID_HOURS}")),
        Field("new_parties_30d", "INT", False, "Parties an account first dealt with in the window", 30, "MONEY_MULE, FUNNEL_ACCOUNT", distinct_if(f"{within(30)} AND a.`party_first_date` > date_add(k.`as_of_date`, -30) AND {other}", PARTY)),
        Field("new_cash_places_30d", "INT", False, f"Cash places used in the window, never before or not for over {PLACE_IDLE_DAYS} days", 30, "STRUCTURING", distinct_if(f"{within(30)} AND a.`is_cash` AND (a.`location_idle_days` IS NULL OR a.`location_idle_days` > {PLACE_IDLE_DAYS})", "a.`location_id`")),
        Field("dormant_returns_30d", "INT", False, f"Days that ended a quiet spell of {DORMANT_DAYS} or more days", 30, "MONEY_MULE", distinct_if(f"{within(30)} AND a.`quiet_days_before` >= {DORMANT_DAYS}", "a.`event_date`")),
        Field("high_risk_out_usd_30d", MONEY, False, "Money out to a country rated high risk today, 30 days", 30, "SANCTIONS_EVASION", money_if(f"{OUT} AND {within(30)} AND oc.`jurisdiction_risk` = 'HIGH'")),
        Field("circles_2step_30d", "INT", False, "Transfers known to have come back in two transfers, 30 days", 30, "LAYERING", count_if(f"{OUT} AND {within(30)} AND a.`circle2_known_date` <= k.`as_of_date`")),
        Field("circles_3step_30d", "INT", False, "Transfers known to have come back in three transfers, 30 days", 30, "LAYERING", count_if(f"{OUT} AND {within(30)} AND a.`circle3_known_date` <= k.`as_of_date`")),
    ]


def customer_only() -> list[Field]:
    """Output: the window totals only a customer has."""
    own = "own2.`account_id` IS NOT NULL"
    return [
        Field("active_account_count", "INT", False, "Own accounts with activity, 30 days", 30, "", distinct_if(within(30), "a.`account_id`")),
        Field("own_transfer_usd_30d", MONEY, False, "Moved between own accounts, 30 days", 30, "LAYERING", money_if(f"{OUT} AND {within(30)} AND {own}")),
    ]


# The largest single payee's share needs its own grouping, so it is worked out apart (features.py).
TOP_PARTY = Field("top_party_out_usd_30d", MONEY, True, "Money out to the largest payee, 30 days", 30, "SHELL_COMPANY, LAYERING", "")
