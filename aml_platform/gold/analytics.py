"""Numbers about past alerts and past cases, as they stood at each month end (stage 5B).

The history is that of a pretend older monitoring system (D-053). At a month end an alert or case
counts from the day it was raised or opened, and its result only from the day it was closed, so a
month never shows an outcome nobody knew yet (D-113). These are counts of the past, not a measure of
how good this platform is: it has raised no alerts of its own.
"""

from aml_platform.gold import LONGEST_WINDOW, Places, features, windows
from aml_platform.gold.profiles import MONEY, VERSION, money, number, ratio
from aml_platform.gold.spec import FIXED, cell, selected

HISTORY = "alert_history"
CASES = "investigation_case_history"


def _join(alias: str, kind: str) -> str:
    """Output: the condition joining a per-month-and-kind view (alias) to its row."""
    return f"{alias}.`as_of_date` = t.`as_of_date` AND {alias}.`{kind}` = t.`{kind}`"


def _grouped(kind: str, columns: str, source: str) -> str:
    """Output: one row for each month end and kind, with the columns worked out from the source."""
    return f"SELECT g.`as_of_date`, g.`{kind}`, {columns} {source} GROUP BY g.`as_of_date`, g.`{kind}`"


# The columns read, named one by one: the case history also holds investigators' free text, which
# Gold must never carry along (D-108).
ALERT_READ = ("alert_history_id", "primary_customer_id", "alert_reason", "raised_date", "closed_date", "outcome")
CASE_READ = ("case_id", "primary_customer_id", "case_type", "opened_date", "closed_date", "disposition")


def _by_month(places: Places, table: str, columns: tuple, started: str) -> str:
    """Output: each past alert or case once for every month end from the day it started."""
    listed = ", ".join(f"h.`{c}`" for c in columns)
    return (
        f"SELECT m.`month_end` AS `as_of_date`, {listed} FROM gold_month_ends m "
        f"JOIN {places.silver_table(table)} h ON h.`{started}` <= m.`month_end`"
    )


CLOSED = "g.`closed_date` <= g.`as_of_date`"
STILL_OPEN = "(g.`closed_date` IS NULL OR g.`closed_date` > g.`as_of_date`)"


def _recent(column: str, days: int) -> str:
    """Output: the condition that a date falls in the last so many days of the month end."""
    return f"g.`{column}` > date_add(g.`as_of_date`, -{days})"


def _as(column: str, value: str) -> str:
    """Output: the condition that a result was known at the month end: closed, with that value."""
    return f"{CLOSED} AND g.`{column}` = '{value}'"


def _days_to_close(started: str) -> str:
    """Output: SQL giving the middle number of days from start to closing, of those closed."""
    return f"median(CASE WHEN {CLOSED} THEN datediff(g.`closed_date`, g.`{started}`) END)"


ALERT_CELLS = (
    cell("as_of_date", "DATE", "t.`as_of_date`", "A month end; only what was known by it", HISTORY),
    cell("alert_reason", "STRING", "t.`alert_reason`", "Why the older system raised the alerts", HISTORY, timing=FIXED),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("raised_30d", "INT", "t.`raised_30d`", "Alerts raised", HISTORY, 30),
    cell("raised_90d", "INT", "t.`raised_90d`", "Alerts raised", HISTORY, 90),
    cell("raised_to_date", "INT", "t.`raised`", "Alerts raised by the month end", HISTORY),
    cell("open_at_date", "INT", "t.`still_open`", "Of those, not closed by it", HISTORY),
    cell("closed_to_date", "INT", "t.`closed`", "Of those, closed by it", HISTORY),
    cell("closed_no_action_to_date", "INT", "t.`no_action`", "Closed with no action", HISTORY),
    cell("escalated_to_date", "INT", "t.`escalated`", "Closed and sent to a case", HISTORY),
    cell("escalation_share", "DOUBLE", ratio("t.`escalated`", "t.`closed`"), "Share of closed alerts sent to a case", HISTORY, empty=True),
    cell("median_days_to_close", "DOUBLE", "t.`days`", "Middle number of days from raising to closing", HISTORY, empty=True),
    cell("customers_to_date", "INT", "t.`customers`", "Different customers alerted", HISTORY),
    cell("repeat_customers_to_date", "INT", number("r.`customers`"), "Customers alerted more than once for this reason", HISTORY),
    cell("payments_behind_to_date", "INT", number("p.`payments`"), "Different payments behind those alerts", "alert_history_transaction"),
    cell("amount_behind_usd_to_date", MONEY, money("p.`amount`"), "Their value", "alert_history_transaction, payment_transaction"),
)


def alert_analytics_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into alert_analytics)."""
    reason = "alert_reason"
    one = "g.`alert_history_id`"
    totals = _grouped(
        reason,
        f"{windows.count_if(_recent('raised_date', 30), one)} AS `raised_30d`, "
        f"{windows.count_if(_recent('raised_date', LONGEST_WINDOW), one)} AS `raised_90d`, "
        f"count({one}) AS `raised`, {windows.count_if(STILL_OPEN, one)} AS `still_open`, "
        f"{windows.count_if(CLOSED, one)} AS `closed`, "
        f"{windows.count_if(_as('outcome', 'CLOSED_NO_ACTION'), one)} AS `no_action`, "
        f"{windows.count_if(_as('outcome', 'ESCALATED_TO_CASE'), one)} AS `escalated`, "
        f"{_days_to_close('raised_date')} AS `days`, count(DISTINCT g.`primary_customer_id`) AS `customers`",
        "FROM gold_al g",
    )
    repeats = _grouped(
        reason,
        "count(*) AS `customers`",
        "FROM (SELECT `as_of_date`, `alert_reason`, `primary_customer_id` FROM gold_al "
        "GROUP BY `as_of_date`, `alert_reason`, `primary_customer_id` HAVING count(*) > 1) g",
    )
    behind = _grouped(
        reason,
        "count(*) AS `payments`, sum(g.`amount_usd`) AS `amount`",
        "FROM (SELECT DISTINCT a.`as_of_date`, a.`alert_reason`, p.`transaction_id`, p.`amount_usd` "
        f"FROM gold_al a JOIN {places.silver_table('alert_history_transaction')} t "
        "ON t.`alert_history_id` = a.`alert_history_id` "
        f"JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = t.`transaction_id` "
        "AND to_date(p.`posted_ts`) <= a.`as_of_date`) g",  # a payment counts from the day it was recorded, D-159
    )
    final = (
        f"SELECT {selected(ALERT_CELLS)} FROM gold_al_totals t "
        f"LEFT JOIN gold_al_repeats r ON {_join('r', reason)} "
        f"LEFT JOIN gold_al_behind p ON {_join('p', reason)}"
    )
    steps = [
        *features.shared_views(places, build),
        ("gold_al", _by_month(places, HISTORY, ALERT_READ, "raised_date")),
        ("gold_al_totals", totals),
        ("gold_al_repeats", repeats),
        ("gold_al_behind", behind),
        ("gold_alert_analytics_new", final),
    ]
    return steps, "gold_alert_analytics_new"


CASE_CELLS = (
    cell("as_of_date", "DATE", "t.`as_of_date`", "A month end; only what was known by it", CASES),
    cell("case_type", "STRING", "t.`case_type`", "Why the cases were opened", CASES, timing=FIXED),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("opened_90d", "INT", "t.`opened_90d`", "Cases opened", CASES, 90),
    cell("opened_to_date", "INT", "t.`opened`", "Cases opened by the month end", CASES),
    cell("open_at_date", "INT", "t.`still_open`", "Of those, not closed by it", CASES),
    cell("closed_to_date", "INT", "t.`closed`", "Of those, closed by it", CASES),
    cell("false_positive_to_date", "INT", "t.`false_alarms`", "Closed as false alarms", CASES),
    cell("insufficient_evidence_to_date", "INT", "t.`unproven`", "Closed for lack of evidence", CASES),
    cell("escalated_to_date", "INT", "t.`escalated`", "Closed and sent higher", CASES),
    cell("reports_filed_to_date", "INT", "t.`reports`", "Closed with a report filed", CASES),
    cell("report_share", "DOUBLE", ratio("t.`reports`", "t.`closed`"), "Share of closed cases with a report filed", CASES, empty=True),
    cell("median_days_to_close", "DOUBLE", "t.`days`", "Middle number of days from opening to closing", CASES, empty=True),
    cell("customers_to_date", "INT", "t.`customers`", "Different main subjects", CASES),
    cell("accounts_to_date", "INT", number("a.`accounts`"), "Different accounts involved", "investigation_case_account"),
    cell("from_alerts_to_date", "INT", number("f.`cases`"), "Cases that a closed past alert led to", "alert_history"),
)


def investigation_analytics_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into investigation_analytics)."""
    kind, one = "case_type", "g.`case_id`"
    totals = _grouped(
        kind,
        f"{windows.count_if(_recent('opened_date', LONGEST_WINDOW), one)} AS `opened_90d`, "
        f"count({one}) AS `opened`, {windows.count_if(STILL_OPEN, one)} AS `still_open`, "
        f"{windows.count_if(CLOSED, one)} AS `closed`, "
        f"{windows.count_if(_as('disposition', 'FALSE_POSITIVE'), one)} AS `false_alarms`, "
        f"{windows.count_if(_as('disposition', 'INSUFFICIENT_EVIDENCE'), one)} AS `unproven`, "
        f"{windows.count_if(_as('disposition', 'ESCALATED'), one)} AS `escalated`, "
        f"{windows.count_if(_as('disposition', 'REPORT_FILED'), one)} AS `reports`, "
        f"{_days_to_close('opened_date')} AS `days`, count(DISTINCT g.`primary_customer_id`) AS `customers`",
        "FROM gold_in g",
    )
    accounts = _grouped(
        kind,
        "count(DISTINCT x.`account_id`) AS `accounts`",
        f"FROM gold_in g JOIN {places.silver_table('investigation_case_account')} x ON x.`case_id` = g.`case_id`",
    )
    alerted = _grouped(
        kind,
        "count(DISTINCT g.`case_id`) AS `cases`",
        f"FROM gold_in g JOIN {places.silver_table(HISTORY)} h ON h.`case_id` = g.`case_id` "
        "AND h.`closed_date` <= g.`as_of_date`",
    )
    final = (
        f"SELECT {selected(CASE_CELLS)} FROM gold_in_totals t "
        f"LEFT JOIN gold_in_accounts a ON {_join('a', kind)} "
        f"LEFT JOIN gold_in_alerted f ON {_join('f', kind)}"
    )
    steps = [
        *features.shared_views(places, build),
        ("gold_in", _by_month(places, CASES, CASE_READ, "opened_date")),
        ("gold_in_totals", totals),
        ("gold_in_accounts", accounts),
        ("gold_in_alerted", alerted),
        ("gold_investigation_analytics_new", final),
    ]
    return steps, "gold_investigation_analytics_new"
