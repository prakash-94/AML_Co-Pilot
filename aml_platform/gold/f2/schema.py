"""The F2 group 4a tables: every column, what it means and how it is timed (D-161).

The meanings follow docs/platform/PHASE6C_GOLD_DATA_DICTIONARY.md sections A to C. Where this file differs from it, D-161
says so. The F2 catalog is written from these definitions, so it cannot say anything the tables do not hold.
"""

from functools import lru_cache

from aml_platform.gold import LINEAGE
from aml_platform.gold.f2 import FEATURE_SET_VERSION
from aml_platform.gold.spec import FIXED, POINT_IN_TIME, Column, Table
from aml_platform.gold.windows import MONEY

LOG_COLUMNS = (
    ("build", "INT", False),
    ("f1_build", "INT", False),
    ("fingerprint", "STRING", False),
    ("feature_set_version", "STRING", False),
    ("status", "STRING", False),
    ("at", "TIMESTAMP", False),
)
LOG_CHECKS = ("status IN ('STARTED','SUCCEEDED')", "build >= 1", "f1_build >= 1")
CATALOG_NAME = "feature_catalog_f2"
LOG_NAME = "build_log_f2"
SCRATCH_NAME = "proof_activity_f2"  # where the past-day proof keeps the activity it rebuilt (F1's proof table is not written to)
METRICS = ("IN_USD", "OUT_USD", "TX_COUNT", "CASH_USD", "NEW_PARTIES", "NEAR_LIMIT_CASH")


def c(name: str, kind: str, meaning: str, empty: bool = False, window: int | None = None, timing: str = POINT_IN_TIME) -> Column:
    """Output: one column. `empty` says whether the value may be missing."""
    return Column(name, kind, empty, meaning, "account_activity", window, timing)


def version() -> Column:
    """Output: the column telling which feature definitions made a row."""
    return Column("feature_set_version", "STRING", False, "Which feature definitions", "", None, FIXED)


def _unit(shares: tuple[str, ...]) -> tuple[str, ...]:
    """Output: a CHECK rule for each share: empty or between 0 and 1."""
    return tuple(f"{n} IS NULL OR ({n} >= 0 AND {n} <= 1)" for n in shares)


def signal_account_daily() -> Table:
    """Output: one row for each account and each day the account has an F1 window row."""
    cols = (
        c("account_id", "STRING", "Account"),
        c("as_of_date", "DATE", "Day, by whose end the bank had recorded the facts"),
        version(),
        c("tx_count_3d", "INT", "Payments, last 3 days", window=3),
        c("tx_count_14d", "INT", "Payments, last 14 days", window=14),
        c("in_usd_3d", MONEY, "Money in, last 3 days", window=3),
        c("in_usd_14d", MONEY, "Money in, last 14 days", window=14),
        c("out_usd_3d", MONEY, "Money out, last 3 days", window=3),
        c("out_usd_14d", MONEY, "Money out, last 14 days", window=14),
        c("near_cash_count_3d", "INT", "Cash deposits just under the reporting limit, 3 days", window=3),
        c("near_cash_count_14d", "INT", "Cash deposits just under the reporting limit, 14 days", window=14),
        c("max_near_cash_in_any_7d_90d", "INT", "Most near-limit deposits inside any 7-day stretch of the last 90 days", window=90),
        c("tx_burst_ratio_7d_90d", "DOUBLE", "Payments in the last 7 days against an even week of the last 90", True, 90),
        c("in_burst_ratio_7d_90d", "DOUBLE", "Money in during the last 7 days against an even week of the last 90", True, 90),
        c("out_burst_ratio_7d_90d", "DOUBLE", "Money out during the last 7 days against an even week of the last 90", True, 90),
        c("peak_day_tx_count_30d", "INT", "Most payments on a single day in 30 days", window=30),
        c("active_days_30d", "INT", "Days with any payment in 30 days", window=30),
        c("cash_gap_cv_90d", "DOUBLE", "How regular the gaps between cash deposits are (spread over average); empty under 4 deposits", True, 90),
        c("round_amount_share_30d", "DOUBLE", "Share of payments whose amount is a multiple of 100 dollars", True, 30),
        c("forwarded_share_24h", "DOUBLE", "Share of money in (30 days) matched to money out within 24 hours", True, 30),
        c("forwarded_share_72h", "DOUBLE", "Share of money in (30 days) matched to money out within 72 hours", True, 30),
        c("forwarded_share_7d", "DOUBLE", "Share of money in (30 days) matched to money out within 7 days", True, 30),
        c("retained_share_30d", "DOUBLE", "Share of money in (30 days) not matched to money out within 7 days", True, 30),
        c("dwell_p25_hours_30d", "DOUBLE", "How long money stayed: 25th percentile, weighted by dollars", True, 30),
        c("dwell_p50_hours_30d", "DOUBLE", "How long money stayed: median, weighted by dollars", True, 30),
        c("dwell_p75_hours_30d", "DOUBLE", "How long money stayed: 75th percentile, weighted by dollars", True, 30),
        c("forwarded_to_top_party_share_30d", "DOUBLE", "Of the money matched onward, the share that went to one party", True, 30),
        c("net_flow_ratio_30d", "DOUBLE", "(in - out) / (in + out): -1 all out, +1 all in; empty if both are 0", True, 30),
        c("new_payee_value_share_30d", "DOUBLE", "Share of money out that went to parties first dealt with in the last 30 days", True, 30),
        c("new_payer_value_share_30d", "DOUBLE", "Share of money in that came from parties first dealt with in the last 30 days", True, 30),
        c("distinct_new_payees_7d", "INT", "Parties paid that were first dealt with in the last 7 days", window=7),
        c("distinct_new_payers_7d", "INT", "Parties paid by that were first dealt with in the last 7 days", window=7),
        c("first_time_payee_large_count_30d", "INT", "First payments to a payee that are large against the account's own history", window=30),
        c("bank_new_counterparty_share_30d", "DOUBLE", "Share of outside parties dealt with that the bank itself first saw within 30 days", True, 30),
        c("account_age_days", "INT", "Days since the account was opened", True),
        c("dormant_days_before_activity", "INT", "Quiet days before the activity recorded on this day", True),
        c("late_recorded_share_30d", "DOUBLE", "Share of payments recorded more than a day after they happened", True, 30),
        c("max_record_lag_days_30d", "INT", "The longest delay between a payment and its recording", True, 30),
        c("complete_30d", "BOOLEAN", "The 30-day window is fully covered by data"),
        c("complete_90d", "BOOLEAN", "The 90-day window is fully covered by data"),
    )
    shares = (
        "forwarded_share_24h", "forwarded_share_72h", "forwarded_share_7d", "retained_share_30d",
        "forwarded_to_top_party_share_30d", "new_payee_value_share_30d", "new_payer_value_share_30d",
        "bank_new_counterparty_share_30d", "round_amount_share_30d", "late_recorded_share_30d",
    )
    checks = (
        *_unit(shares),
        "net_flow_ratio_30d IS NULL OR (net_flow_ratio_30d >= -1 AND net_flow_ratio_30d <= 1)",
        "forwarded_share_24h IS NULL OR forwarded_share_24h <= forwarded_share_72h",
        "forwarded_share_72h IS NULL OR forwarded_share_72h <= forwarded_share_7d",
    )
    return Table("signal_account_daily", cols, ("account_id", "as_of_date", "feature_set_version"), checks)


def signal_customer_daily() -> Table:
    """Output: one row for each customer and each day the customer has an F1 window row."""
    cols = (
        c("customer_id", "STRING", "Customer"),
        c("as_of_date", "DATE", "Day, by whose end the bank had recorded the facts"),
        version(),
        c("own_accounts_active_7d", "INT", "Own accounts with activity in 7 days", window=7),
        c("new_accounts_30d", "INT", "Own accounts opened in the last 30 days", window=30),
        c("cross_account_forward_share_7d", "DOUBLE", "Share of money moved between own accounts (7 days) that then left to others", True, 7),
        c("cash_conductors_all_accounts_7d", "INT", "Different people who handed in cash across all own accounts, 7 days", True, 7),
        c("cash_conductors_all_accounts_30d", "INT", "Different people who handed in cash across all own accounts, 30 days", True, 30),
        c("cash_conductors_all_accounts_90d", "INT", "Different people who handed in cash across all own accounts, 90 days", True, 90),
        c("shared_conductor_customers_30d", "INT", "Other customers whose accounts took cash from the same person within 30 days", window=30),
        c("shared_device_customers_7d", "INT", "Other customers who used a device this customer used, 7 days", window=7),
        c("shared_device_customers_30d", "INT", "Other customers who used a device this customer used, 30 days", window=30),
        c("shared_device_customers_90d", "INT", "Other customers who used a device this customer used, 90 days", window=90),
        c("late_recorded_share_30d", "DOUBLE", "Share of payments recorded more than a day after they happened", True, 30),
        c("complete_30d", "BOOLEAN", "The 30-day window is fully covered by data"),
        c("complete_90d", "BOOLEAN", "The 90-day window is fully covered by data"),
    )
    checks = _unit(("cross_account_forward_share_7d", "late_recorded_share_30d"))
    return Table("signal_customer_daily", cols, ("customer_id", "as_of_date", "feature_set_version"), checks)


def baseline_metric_daily() -> Table:
    """Output: one row for each customer, day and metric."""
    cols = (
        c("customer_id", "STRING", "Customer"),
        c("as_of_date", "DATE", "Day, by whose end the bank had recorded the facts"),
        c("metric_code", "STRING", "Which measure"),
        version(),
        c("value_30d", "DOUBLE", "The customer's value of the measure over the last 30 days", window=30),
        c("base_median", "DOUBLE", "Middle value of the measure in 30-day windows of the baseline period", True, 180),
        c("base_mad", "DOUBLE", "Typical spread (median absolute deviation) of those windows", True, 180),
        c("baseline_windows", "INT", "How many 30-day windows the baseline holds", window=180),
        c("robust_z", "DOUBLE", "(value - median) / (1.4826 * spread), cut at plus and minus 10; empty when it cannot be judged", True),
        c("history_days", "INT", "Days of history before the 30-day window"),
        c("maturity", "STRING", "MATURE (90 or more history days), YOUNG (30 to 89) or NONE; YOUNG and NONE are never silently used"),
        c("peer_group_id", "STRING", "The peer group, at month ends", True),
        c("peer_z", "DOUBLE", "Deviation from the other members' middle, in their spread, cut at plus and minus 10; empty when there are under 20 of them or nothing can be said", True),
        c("peer_count", "INT", "Other customers in the peer group's category, never counting this one; at month ends", True),
        c("peer_median", "DOUBLE", "Middle of the other members' 30-day values; empty under 20 of them", True),
        c("peer_mad", "DOUBLE", "Typical spread of the other members' 30-day values; empty under 20 of them", True),
    )
    checks = (
        f"metric_code IN ({', '.join(repr(m) for m in METRICS)})",
        "maturity IN ('MATURE','YOUNG','NONE')",
        "robust_z IS NULL OR (robust_z >= -10 AND robust_z <= 10)",
        "history_days >= 0",
    )
    return Table("baseline_metric_daily", cols, ("customer_id", "as_of_date", "metric_code", "feature_set_version"), checks)


def baseline_peer_daily() -> Table:
    """Output: one row for each peer group, month end and metric."""
    cols = (
        c("peer_group_id", "STRING", "Peer group: customer type, with kind of business and how long a customer; widened for a customer with under 20 others"),
        c("as_of_date", "DATE", "Month end"),
        c("metric_code", "STRING", "Which measure"),
        version(),
        c("members", "INT", "Everyone in the group's category at that month end, narrower groups included"),
        c("peer_median", "DOUBLE", "Middle of the whole category's 30-day values: a description, not what a customer is compared with"),
        c("peer_mad", "DOUBLE", "Typical spread of the whole category's 30-day values: a description only"),
    )
    return Table("baseline_peer_daily", cols, ("peer_group_id", "as_of_date", "metric_code", "feature_set_version"), ("members >= 1",))


def flow_link() -> Table:
    """Output: one row for each piece of money out matched to money in."""
    cols = (
        c("account_id", "STRING", "The account that received the money and paid it on"),
        c("as_of_date", "DATE", "Day the payment out was recorded"),
        version(),
        c("in_transaction_id", "STRING", "The payment in"),
        c("out_transaction_id", "STRING", "The payment out"),
        c("matched_amount_usd", MONEY, "How much of the payment out is put down to this payment in"),
        c("delay_hours", "DOUBLE", "Hours from the payment in to the payment out"),
        c("out_party_type", "STRING", "ACCOUNT (one of ours), COUNTERPARTY (outside party) or NONE (cash or no party)"),
        c("out_party_id", "STRING", "Where the payment out went", True),
        c("matching_rule", "STRING", "FIFO_168H: oldest money in first, at most 168 hours old; no link if either of its two payments has a reversal recorded by the day the payment out was recorded; a reversal further up the chain does not disqualify it"),
    )
    checks = ("matched_amount_usd > 0", "delay_hours >= 0 AND delay_hours <= 168")
    return Table("flow_link", cols, ("account_id", "out_transaction_id", "in_transaction_id", "feature_set_version"), checks)


def flow_path() -> Table:
    """Output: one row for each path of two to four linked payments."""
    cols = (
        c("path_id", "STRING", "Derived from the payments on the path"),
        c("as_of_date", "DATE", "Day the last payment of the path was recorded; a path holding a payment reversed by this day is not written"),
        version(),
        c("origin_node_type", "STRING", "ACCOUNT, COUNTERPARTY or NONE (cash, nobody): where the first payment came from"),
        c("origin_node_id", "STRING", "Who paid the first payment", True),
        c("end_node_type", "STRING", "ACCOUNT, COUNTERPARTY or NONE (cash, nobody): where the last payment went"),
        c("end_node_id", "STRING", "Who received the last payment", True),
        c("hops", "INT", "Number of payments on the path, 2 to 4. Paths are counted from a starting payment, one that no link produced: the first 2, 3 and 4 payments of a chain from it are paths. Later stretches of the chain are not, and payments after the fourth are on no path of that chain"),
        c("start_ts", "TIMESTAMP", "When the first payment happened"),
        c("end_ts", "TIMESTAMP", "When the last payment happened"),
        c("total_hours", "DOUBLE", "Hours from first to last payment"),
        c("start_amount_usd", MONEY, "Amount of the first payment"),
        c("end_amount_usd", MONEY, "Amount of the last payment"),
        c("retained_share", "DOUBLE", "Share left behind on the way: 1 - last amount / first amount, not below 0"),
        c("distinct_customers", "INT", "People whose accounts the path crosses"),
        c("distinct_accounts", "INT", "Accounts of ours the path crosses"),
        c("crosses_border", "BOOLEAN", "Any payment changes country"),
        c("path_type", "STRING", "CYCLE, SPLIT, MERGE or CHAIN. SPLIT and MERGE count only links known on the path's day whose own two payments have no reversal recorded by then; a reversal further up the chain does not disqualify a link"),
        c("truncated", "BOOLEAN", "The 50th and last place for paths from this path's first payment was taken on this path's day (earlier places may have been taken on earlier days), so the list of them may be incomplete, even if no further path ever arrives. Places go by path day, then payment ids; rows of earlier days stay false"),
    )
    checks = (
        "hops >= 2 AND hops <= 4",
        "total_hours >= 0",
        "retained_share >= 0 AND retained_share <= 1",
        "path_type IN ('CHAIN','SPLIT','MERGE','CYCLE')",
    )
    return Table("flow_path", cols, ("path_id", "feature_set_version"), checks)


def flow_path_hop() -> Table:
    """Output: one row for each payment of each path."""
    cols = (
        c("path_id", "STRING", "The path"),
        c("hop_index", "INT", "Position of the payment on the path, from 1"),
        version(),
        c("transaction_id", "STRING", "The payment (a Silver payment_transaction id)"),
        c("from_node_id", "STRING", "Who paid", True),
        c("to_node_id", "STRING", "Who received", True),
        c("amount_usd", MONEY, "Amount"),
        c("delay_hours_from_previous", "DOUBLE", "Hours since the previous payment on the path", True),
        c("event_ts", "TIMESTAMP", "When it happened"),
        c("recorded_ts", "TIMESTAMP", "When the bank recorded it"),
    )
    return Table("flow_path_hop", cols, ("path_id", "hop_index", "feature_set_version"), ("hop_index >= 1 AND hop_index <= 4",))


# Columns whose value rests on how many payments there are or how much money moves (D-160). Scenario customers have more
# payments than ordinary ones in datasets A and B, so a detection evaluation must also be run with these left out (the
# volume-signal ablation) and the two results shown side by side.
VOLUME_COLUMNS = {
    "signal_account_daily": (
        "tx_count_3d", "tx_count_14d", "in_usd_3d", "in_usd_14d", "out_usd_3d", "out_usd_14d", "tx_burst_ratio_7d_90d",
        "in_burst_ratio_7d_90d", "out_burst_ratio_7d_90d", "peak_day_tx_count_30d", "active_days_30d", "net_flow_ratio_30d",
    ),
    "signal_customer_daily": ("own_accounts_active_7d",),
    "baseline_metric_daily": (  # the IN_USD, OUT_USD, TX_COUNT and CASH_USD rows
        "value_30d", "base_median", "base_mad", "robust_z",
        "peer_z", "peer_count", "peer_median", "peer_mad",  # the peer comparison leaves as a whole (D-167)
    ),
    "baseline_peer_daily": ("peer_median", "peer_mad"),
}


@lru_cache(maxsize=1)
def tables() -> tuple[Table, ...]:
    """Output: the F2 group 4a tables, in the order they are built."""
    return (
        flow_link(), flow_path(), flow_path_hop(), signal_account_daily(), signal_customer_daily(),
        baseline_metric_daily(), baseline_peer_daily(),
    )


def table(name: str) -> Table:
    """Input: an F2 table's name. Output: its definition."""
    return next(t for t in tables() if t.name == name)


def description(name: str) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: an F2 table's name. Output: (columns with lineage, CHECK rules, append-only: never)."""
    found = table(name)
    return [*((col.name, col.kind, col.nullable) for col in found.columns), *LINEAGE], list(found.checks), False


def catalog_columns() -> tuple[Column, ...]:
    """Output: the columns of the F2 catalog table."""
    words = (
        ("table_name", False, "F2 table"), ("column_name", False, "Column"), ("data_type", False, "Type"),
        ("meaning", False, "What it holds"), ("window_days", True, "Time window in days"),
        ("timing", False, "How it depends on time"), ("feature_set_version", False, "Which definitions"),
    )
    return tuple(Column(n, "INT" if n == "window_days" else "STRING", empty, m, timing=FIXED) for n, empty, m in words)


def catalog_rows() -> list[dict]:
    """Output: one row for every column of every F2 table."""
    return [
        {"table_name": t.name, "column_name": col.name, "data_type": col.kind, "meaning": col.meaning,
         "window_days": col.window_days, "timing": col.timing, "feature_set_version": FEATURE_SET_VERSION}
        for t in tables() for col in t.columns
    ]
