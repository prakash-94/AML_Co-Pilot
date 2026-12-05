"""account_activity: one row for each side of every payment that is one of our accounts.

Everything that needs to look at other payments (money in before money out, quiet spells, first
dealings, circles) is worked out here ONCE, and each such value records only what was known when
it was recorded, so a feature for an earlier day can never see the future (D-106).
"""

from aml_platform.gold import (
    CIRCLE_DAYS,
    DWELL_LIMIT_HOURS,
    Places,
)

CASH_TYPES = "'CASH_DEPOSIT','CASH_WITHDRAWAL'"
CASH_PLACE = " AND `is_cash` AND `location_id` IS NOT NULL"
# One more day than the longest match: the day column narrows the search, the hours decide.
DWELL_LIMIT_DAYS = DWELL_LIMIT_HOURS // 24 + 1


def reversals(places: Places) -> str:
    """Output: for each reversed payment, the first day a reversal of it was recorded."""
    return (
        "SELECT `reversal_of_transaction_id` AS `original`, min(to_date(`posted_ts`)) AS `reversed_on` "
        f"FROM {places.silver_table('payment_transaction')} "
        "WHERE `reversal_of_transaction_id` IS NOT NULL AND `transaction_status` <> 'REJECTED' "
        "GROUP BY `reversal_of_transaction_id`"
    )


def sides(places: Places) -> str:
    """Output: each payment once for the paying account and once for the receiving account."""
    pay = places.silver_table("payment_transaction")
    chosen = []
    for direction, mine, other in (("OUT", "originator", "beneficiary"), ("IN", "beneficiary", "originator")):
        chosen.append(
            f"SELECT p.`transaction_id`, p.`{mine}_account_id` AS `account_id`, '{direction}' AS `direction`, "
            "p.`event_ts`, p.`event_date`, p.`transaction_type`, p.`amount_usd`, "
            f"p.`{other}_account_id` AS `other_account_id`, p.`{other}_counterparty_id` AS `other_counterparty_id`, "
            f"p.`{other}_country_code` AS `other_country_code`, p.`{mine}_country_code` AS `own_country_code`, "
            f"p.`location_id`, p.`transaction_type` IN ({CASH_TYPES}) AS `is_cash`, p.`transaction_status`, "
            "p.`reversal_of_transaction_id` IS NOT NULL AS `is_reversal`, to_date(p.`posted_ts`) AS `recorded_date`, "
            "r.`reversed_on` AS `reversed_recorded_date` "
            f"FROM {pay} p LEFT JOIN gold_reversals r ON r.`original` = p.`transaction_id` "
            f"WHERE p.`{mine}_account_id` IS NOT NULL"
        )
    return " UNION ALL ".join(chosen)


def base() -> str:
    """Output: the sides, marking those a look-back may use and naming the other party."""
    return (
        "SELECT s.*, (s.`recorded_date` IS NOT NULL AND s.`transaction_status` <> 'REJECTED' "
        "AND NOT s.`is_reversal`) AS `real_payment`, "
        "coalesce(s.`other_account_id`, s.`other_counterparty_id`) AS `party` FROM gold_sides s"
    )


def money_in_before() -> str:
    """Output: for each real payment out, the latest money in that was known when it was recorded."""
    return (
        "SELECT o.`transaction_id` AS `t`, o.`account_id` AS `a`, max(i.`event_ts`) AS `last_in` "
        "FROM gold_base o JOIN gold_base i ON i.`account_id` = o.`account_id` "
        "AND i.`direction` = 'IN' AND i.`real_payment` AND i.`event_ts` <= o.`event_ts` "
        f"AND i.`event_date` >= date_add(o.`event_date`, -{DWELL_LIMIT_DAYS}) "
        "AND i.`recorded_date` <= o.`recorded_date` "
        "AND (i.`reversed_recorded_date` IS NULL OR i.`reversed_recorded_date` > o.`recorded_date`) "
        "WHERE o.`direction` = 'OUT' AND o.`real_payment` GROUP BY o.`transaction_id`, o.`account_id`"
    )


def used_days(place: bool, condition: str) -> str:
    """Input: whether to keep the cash place apart, and a further condition. Output: each day an
    account made real payments, with the first day the bank had recorded one of them.
    """
    named, grouped = ("`location_id` AS `place`, ", "`location_id`, ") if place else ("", "")
    return (
        f"SELECT `account_id` AS `a`, {named}`event_date` AS `d`, min(`recorded_date`) AS `known` "
        f"FROM gold_base WHERE `real_payment`{condition} GROUP BY `account_id`, {grouped}`event_date`"
    )


def quiet_spells() -> str:
    """Output: for each account, payment day and recording day, the quiet days since the previous
    active day that was already recorded then. A payment recorded later never changes it (D-115).
    """
    return (
        "SELECT t.`a`, t.`d`, t.`r`, datediff(t.`d`, max(p.`d`)) - 1 AS `quiet` "
        "FROM (SELECT DISTINCT `account_id` AS `a`, `event_date` AS `d`, `recorded_date` AS `r` "
        "FROM gold_base WHERE `real_payment`) t "
        "LEFT JOIN gold_active_days p ON p.`a` = t.`a` AND p.`d` < t.`d` AND p.`known` <= t.`r` "
        "GROUP BY t.`a`, t.`d`, t.`r`"
    )


def first_dealings() -> str:
    """Output: for each real payment, the earliest day of dealing with its other party among rows
    recorded up to this one.
    """
    return (
        "SELECT `transaction_id` AS `t`, `account_id` AS `a`, `direction` AS `way`, "
        "min(`event_date`) OVER (PARTITION BY `account_id`, `party` "
        "ORDER BY `recorded_date`, `event_date`, `transaction_id` "
        "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS `first_date` "
        "FROM gold_base WHERE `real_payment` AND `party` IS NOT NULL"
    )


def place_uses() -> str:
    """Output: for each account, cash place, payment day and recording day, the days since the
    account's previous use of that place that was already recorded then (D-115).
    """
    return (
        "SELECT t.`a`, t.`place`, t.`d`, t.`r`, datediff(t.`d`, max(p.`d`)) AS `idle` "
        "FROM (SELECT DISTINCT `account_id` AS `a`, `location_id` AS `place`, `event_date` AS `d`, "
        "`recorded_date` AS `r` FROM gold_base "
        f"WHERE `real_payment`{CASH_PLACE}) t "
        "LEFT JOIN gold_place_days p ON p.`a` = t.`a` AND p.`place` = t.`place` AND p.`d` < t.`d` "
        "AND p.`known` <= t.`r` GROUP BY t.`a`, t.`place`, t.`d`, t.`r`"
    )


def transfers() -> str:
    """Output: real payments between two of our accounts, seen from the payer."""
    return (
        "SELECT `transaction_id` AS `t`, `account_id` AS `src`, `other_account_id` AS `dst`, `event_ts`, "
        "`event_date`, `recorded_date`, `reversed_recorded_date` FROM gold_base "
        "WHERE `direction` = 'OUT' AND `real_payment` AND `other_account_id` IS NOT NULL"
    )


def _standing(leg: str, known: str) -> str:
    """Output: the condition that a transfer had not been reversed by the day the circle was known."""
    return f"({leg}.`reversed_recorded_date` IS NULL OR {leg}.`reversed_recorded_date` > {known})"


def circles(steps: int) -> str:
    """Input: 2 or 3 transfers. Output: for each first transfer of a circle, the day it became known.

    A circle is money returning to the account it left, each transfer later than the one before,
    within CIRCLE_DAYS of the first. It is known only when its last transfer has been recorded.
    """
    legs = ["o", "m", "r"] if steps == 3 else ["o", "r"]
    known = f"greatest({', '.join(f'{leg}.`recorded_date`' for leg in legs)})"
    joins = ["FROM gold_transfers o"]
    before = "o"
    for leg in legs[1:]:
        condition = (
            f"{leg}.`src` = {before}.`dst` AND {leg}.`event_ts` > {before}.`event_ts` "
            f"AND {leg}.`event_date` <= date_add(o.`event_date`, {CIRCLE_DAYS})"
        )
        if leg == "r":
            condition += " AND r.`dst` = o.`src`"
        else:
            condition += " AND m.`dst` <> o.`src` AND m.`dst` <> o.`dst`"
        joins.append(f"JOIN gold_transfers {leg} ON {condition}")
        before = leg
    standing = " AND ".join(_standing(leg, known) for leg in legs)
    return f"SELECT o.`t`, min({known}) AS `known` {' '.join(joins)} WHERE {standing} GROUP BY o.`t`"


def final() -> str:
    """Output: the activity rows with every once-worked-out value attached."""
    out = "b.`direction` = 'OUT'"
    hours = "CAST(unix_timestamp(b.`event_ts`) - unix_timestamp(i.`last_in`) AS DOUBLE) / 3600.0"
    columns = [
        *(
            f"b.`{name}`"
            for name in (
                "transaction_id",
                "account_id",
                "direction",
                "event_ts",
                "event_date",
                "transaction_type",
                "amount_usd",
                "other_account_id",
                "other_counterparty_id",
                "other_country_code",
                "location_id",
                "is_cash",
                "transaction_status",
                "is_reversal",
                "own_country_code",
                "recorded_date",
                "reversed_recorded_date",
            )
        ),
        f"CASE WHEN {hours} <= {DWELL_LIMIT_HOURS} THEN {hours} END AS `hours_since_inflow`",
        "CASE WHEN b.`real_payment` THEN q.`quiet` END AS `quiet_days_before`",
        "p.`first_date` AS `party_first_date`",
        "CASE WHEN b.`real_payment` AND b.`is_cash` THEN l.`idle` END AS `location_idle_days`",
        f"CASE WHEN {out} THEN c2.`known` END AS `circle2_known_date`",
        f"CASE WHEN {out} THEN c3.`known` END AS `circle3_known_date`",
    ]
    match = lambda alias: (
        f"{alias}.`t` = b.`transaction_id` AND {alias}.`a` = b.`account_id` AND {alias}.`way` = b.`direction`"
    )
    return (
        f"SELECT {', '.join(columns)} FROM gold_base b "
        f"LEFT JOIN gold_money_in i ON i.`t` = b.`transaction_id` AND i.`a` = b.`account_id` AND {out} "
        "LEFT JOIN gold_quiet q ON q.`a` = b.`account_id` AND q.`d` = b.`event_date` "
        "AND q.`r` = b.`recorded_date` "
        f"LEFT JOIN gold_first_party p ON {match('p')} "
        "LEFT JOIN gold_place_uses l ON l.`a` = b.`account_id` AND l.`place` = b.`location_id` "
        "AND l.`d` = b.`event_date` AND l.`r` = b.`recorded_date` "
        "LEFT JOIN gold_circle2 c2 ON c2.`t` = b.`transaction_id` "
        "LEFT JOIN gold_circle3 c3 ON c3.`t` = b.`transaction_id`"
    )


def views(places: Places) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query) in order, the view whose rows go into account_activity)."""
    steps = [
        ("gold_reversals", reversals(places)),
        ("gold_sides", sides(places)),
        ("gold_base", base()),
        ("gold_money_in", money_in_before()),
        ("gold_active_days", used_days(False, "")),
        ("gold_quiet", quiet_spells()),
        ("gold_first_party", first_dealings()),
        ("gold_place_days", used_days(True, CASH_PLACE)),
        ("gold_place_uses", place_uses()),
        ("gold_transfers", transfers()),
        ("gold_circle2", circles(2)),
        ("gold_circle3", circles(3)),
        ("gold_activity_new", final()),
    ]
    return steps, "gold_activity_new"
