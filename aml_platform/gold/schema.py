"""The Gold tables: every column, what it means, where it comes from and how it is timed.

The four designed tables keep the approved design's columns (docs/design/model_spec.py is not edited,
D-105); Gold adds columns of its own there and defines the other tables here and, for stage 5B,
beside their SQL. The feature catalog is written from these definitions, so it cannot say anything
the tables do not hold.
"""

from dataclasses import replace
from functools import lru_cache

from aml_platform import model
from aml_platform.gold import (
    FEATURE_SET_VERSION,
    LINEAGE,
    PLACE_IDLE_DAYS,
    SHARED_WINDOW_DAYS,
    WINDOWS,
    analytics,
    indicators,
    profiles,
    sensitive,
    windows,
)
from aml_platform.gold.spec import (
    ACTIVITY,
    CASH,
    FIXED,
    FROM_PROFILE,
    FUN,
    HAW,
    LAY,
    LUX,
    MULE,
    NO_HISTORY,
    POINT_IN_TIME,
    REAL,
    SAN,
    SHELL,
    STR,
    Cell,
    Column,
    Table,
    table_of,
)

USES_PROFILE = ("inflow_vs_expected_ratio", "cash_vs_business_expected_ratio", "shared_address_customers", "foreign_sessions_30d")
# A stage 5B column worked out with one of these is marked as using profile facts.
PROFILE_SOURCES = ("kyc_profile", "customer", "business", "business_ownership", "business_profile", "customer_profile")


def _designed(name: str, extras: tuple[Column, ...], notes: dict[str, tuple]) -> Table:
    """Input: a designed Gold table, columns Gold adds and notes per designed column.

    Output: the table. A designed column without notes raises KeyError, so none goes undescribed.
    """
    table = model.tables()[f"gold.{name}"]
    columns = []
    for c in table["columns"]:
        sources, window, timing, typologies = notes[c["name"]]
        columns.append(
            Column(
                c["name"], c["type"], c["nullable"], c["description"], sources, window, timing, typologies
            )
        )
    key = tuple(c["name"] for c in table["columns"] if c["pk"])
    return Table(name, (*columns, *extras), key, tuple(table["checks"]), designed=True)


def _plain(sources: str, window: int | None = None, typologies: str = "") -> tuple:
    """Output: notes for a column that is known as of its day."""
    return (sources, window, POINT_IN_TIME, typologies)


def activity_table() -> Table:
    """Output: one side of one payment, seen from one of our accounts."""
    pay = "payment_transaction"
    notes = {
        name: _plain(pay)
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
            "is_reversal",
        )
    }
    # The design keeps Silver's status "in step": it is the LATEST status, which is future
    # information for an earlier day. No feature filters on it for reversals (D-106).
    notes["transaction_status"] = (pay, None, "latest status: never used to look back", "")
    extras = (
        Column("own_country_code", "STRING", True, "Country on this account's side", pay),
        Column("recorded_date", "DATE", True, "Day the bank recorded the payment; empty if never", pay),
        Column("reversed_recorded_date", "DATE", True, "Day a reversal of it was recorded", pay),
        Column(
            "hours_since_inflow",
            "DOUBLE",
            True,
            "For money out: hours since the latest money in, known when this was recorded",
            pay,
            typologies=f"{MULE}, {LAY}",
        ),
        Column(
            "quiet_days_before",
            "INT",
            True,
            "Quiet days since the previous active day the bank had recorded by then",
            pay,
            typologies=MULE,
        ),
        Column("party_first_date", "DATE", True, "First day this account dealt with the other party", pay),
        Column("location_idle_days", "INT", True, "For cash: days since the last use of this place recorded by then; empty if none", pay),
        Column(
            "circle2_known_date",
            "DATE",
            True,
            "Day a two-transfer return of this money became known",
            pay,
            typologies=LAY,
        ),
        Column(
            "circle3_known_date",
            "DATE",
            True,
            "Day a three-transfer return of this money became known",
            pay,
            typologies=LAY,
        ),
    )
    return _designed("account_activity", extras, notes)


def network_table() -> Table:
    """Output: one link between two things on one day."""
    sources = "payment_transaction, digital_session, customer, business_ownership, crypto_event"
    notes = {
        name: _plain(sources, typologies=f"{LAY}, {MULE}, {SHELL}")
        for name in (
            "edge_date",
            "edge_type",
            "source_node_type",
            "source_node_id",
            "target_node_type",
            "target_node_id",
            "event_count",
            "total_amount_usd",
        )
    }
    return _designed("network_edge_daily", (), notes)


def _subject_notes(names: tuple, special: dict) -> dict:
    """Output: notes for a designed feature table: special ones given, the rest the id columns."""
    return {name: special.get(name, ("account, customer", None, FIXED, "")) for name in names}


def account_features_table() -> Table:
    """Output: the approved account columns, as of one day."""
    pay = "account_activity"
    special = {
        "as_of_date": _plain(pay),
        "feature_set_version": ("", None, FIXED, ""),
        "cash_in_count_7d": _plain(pay, 7, STR),
        "cash_in_usd_30d": _plain(pay, 30, f"{STR}, {HAW}"),
        "near_threshold_cash_count_90d": _plain(pay, 90, STR),
        "distinct_cash_locations_30d": _plain(pay, 30, f"{STR}, {FUN}"),
        "distinct_cash_conductors_30d": _plain(f"{pay}, payment_transaction", 30, STR),
        "inflow_usd_30d": _plain(pay, 30, f"{LAY}, {FUN}"),
        "outflow_usd_30d": _plain(pay, 30, LAY),
        "distinct_senders_30d": _plain(pay, 30, FUN),
        "distinct_recipients_30d": _plain(pay, 30, HAW),
        "median_pass_through_hours_30d": _plain(pay, 30, MULE),
        "cross_border_out_usd_30d": _plain(pay, 30, f"{SAN}, {HAW}"),
        "inflow_vs_expected_ratio": _plain(f"{pay}, account_holder, kyc_profile", 30, CASH),
        "window_complete": _plain(pay, 90),
    }
    names = tuple(c["name"] for c in model.tables()["gold.account_features_daily"]["columns"])
    return _designed("account_features_daily", (), _subject_notes(names, special))


def customer_features_table() -> Table:
    """Output: the approved customer columns, as of one day."""
    pay = "account_activity, account_holder"
    special = {
        "as_of_date": _plain(pay),
        "feature_set_version": ("", None, FIXED, ""),
        "active_account_count": _plain(pay, 30),
        "near_threshold_cash_count_90d": _plain(pay, 90, STR),
        "inflow_usd_30d": _plain(pay, 30, LAY),
        "outflow_usd_30d": _plain(pay, 30, LAY),
        "own_account_transfer_usd_30d": _plain(pay, 30, LAY),
        "shared_device_customer_count_30d": _plain("digital_session", SHARED_WINDOW_DAYS, MULE),
        "cash_vs_business_expected_ratio": (
            "account_activity, customer, business",
            30,
            NO_HISTORY,
            CASH,
        ),
        "window_complete": _plain(pay, 90),
    }
    names = tuple(c["name"] for c in model.tables()["gold.customer_features_daily"]["columns"])
    return _designed("customer_features_daily", (), _subject_notes(names, special))


def _windowed(prefix: str, kind: str, meaning: str, sources: str, typologies: str) -> list[Column]:
    """Output: one column for each time window."""
    return [
        Column(f"{prefix}_{w}d", kind, False, f"{meaning}, last {w} day(s)", sources, w, typologies=typologies)
        for w in WINDOWS
    ]


def _behaviour_columns(subject: str, sources: str) -> list[Column]:
    """Output: the behaviour columns accounts and customers share. Input: the subject's word."""
    columns = [
        *_windowed("tx_count", "INT", "Payments", sources, f"{LAY}, {FUN}"),
        *_windowed("in_usd", "DECIMAL(18,2)", "Money in", sources, f"{LAY}, {FUN}"),
        *_windowed("out_usd", "DECIMAL(18,2)", "Money out", sources, LAY),
    ]
    one = lambda name, kind, empty, meaning, window, typologies, timing=POINT_IN_TIME, src=sources: Column(
        name, kind, empty, meaning, src, window, timing, typologies
    )
    columns += [
        one("velocity_ratio_1d", "DOUBLE", True, "Payments today against the daily average of 30 days", 30, MULE),
        one("amount_deviation_1d", "DOUBLE", True, f"Money moved today against this {subject}'s earlier daily average", 90, f"{LAY}, {LUX}, {REAL}"),
        one("peer_out_ratio_30d", "DOUBLE", True, f"Money out against the average {subject} of the same customer type", 30, f"{CASH}, {SHELL}"),
        one("cash_in_usd_7d", "DECIMAL(18,2)", False, "Cash deposited", 7, STR),
        one("cash_share_30d", "DOUBLE", True, "Share of money moved that was cash", 30, CASH),
        one("rapid_out_usd_30d", "DECIMAL(18,2)", False, "Money out soon after money came in", 30, f"{MULE}, {LAY}"),
        one("rapid_out_share_30d", "DOUBLE", True, "That as a share of all money out", 30, f"{MULE}, {LAY}"),
        one("out_in_ratio_30d", "DOUBLE", True, "Money out divided by money in", 30, f"{MULE}, {LAY}"),
        one("senders_7d", "INT", False, "Different payers (fan in)", 7, FUN),
        one("recipients_7d", "INT", False, "Different payees (fan out)", 7, f"{LAY}, {HAW}"),
        one("new_parties_30d", "INT", False, "Parties first dealt with in the window", 30, f"{MULE}, {FUN}"),
        one("top_recipient_share_30d", "DOUBLE", True, "Share of money out to the largest payee", 30, f"{SHELL}, {LAY}"),
        one("dormant_returns_30d", "INT", False, "Days that ended a long quiet spell", 30, MULE),
        one("high_risk_out_usd_30d", "DECIMAL(18,2)", False, "Money out to a high-risk country", 30, SAN, NO_HISTORY, f"{sources}, country"),
        one("new_cash_places_30d", "INT", False, f"Cash places used, never before or not for over {PLACE_IDLE_DAYS} days", 30, STR),
        one("circles_2step_30d", "INT", False, "Transfers that came back in two transfers", 30, LAY),
        one("circles_3step_30d", "INT", False, "Transfers that came back in three transfers", 30, LAY),
        one("complete_30d", "BOOLEAN", False, "The data covers the whole 30 days", 30, ""),
        one("complete_90d", "BOOLEAN", False, "The data covers the whole 90 days", 90, ""),
    ]
    return columns


def _identity(name: str, meaning: str) -> list[Column]:
    """Output: the key columns of a daily feature table."""
    return [
        Column(name, "STRING", False, meaning, timing=FIXED),
        Column("as_of_date", "DATE", False, "Uses only what was recorded by the end of this day"),
        Column("feature_set_version", "STRING", False, "Which feature definitions", timing=FIXED),
        Column("customer_type", "STRING", True, "Peer group: INDIVIDUAL or BUSINESS", "customer", timing=NO_HISTORY),
    ]


def account_behaviour_table() -> Table:
    """Output: an account's behaviour over 1, 7, 30 and 90 days, as of one day."""
    columns = _identity("account_id", "Account") + _behaviour_columns("account", "account_activity")
    return Table("account_behaviour_daily", tuple(columns), ("account_id", "as_of_date", "feature_set_version"))


def customer_behaviour_table() -> Table:
    """Output: a customer's behaviour across their own accounts, as of one day."""
    columns = _identity("customer_id", "Customer") + _behaviour_columns("customer", "account_activity, account_holder")
    columns += [
        Column("foreign_sessions_30d", "INT", False, "Online sessions from a country other than residence", "digital_session, ip_address, customer", 30, NO_HISTORY, MULE),
        Column("shared_address_customers", "INT", False, "Other customers at the same address (protected form compared)", "customer", None, NO_HISTORY, f"{SHELL}, {MULE}"),
    ]
    return Table("customer_behaviour_daily", tuple(columns), ("customer_id", "as_of_date", "feature_set_version"))


def window_table(subject: str) -> Table:
    """Input: 'account' or 'customer'. Output: its working totals, from which the feature tables are made."""
    key = f"{subject}_id"
    found = windows.fields() + (windows.customer_only() if subject == "customer" else [])
    columns = [
        Column(key, "STRING", False, subject.capitalize(), timing=FIXED),
        Column("as_of_date", "DATE", False, "Uses only what was recorded by the end of this day"),
        Column("customer_type", "STRING", True, "Peer group: INDIVIDUAL or BUSINESS", "customer", timing=NO_HISTORY),
        *(
            Column(
                f.name, f.kind, f.nullable, f.meaning, "account_activity", f.window,
                NO_HISTORY if "high risk today" in f.meaning else POINT_IN_TIME, f.typologies,
            )
            for f in [*found, windows.TOP_PARTY]
        ),
    ]
    return Table(f"{subject}_window", tuple(columns), (key, "as_of_date"))


def _profiled(name: str, cells: tuple[Cell, ...], key: tuple[str, ...], checks: tuple = ()) -> Table:
    """Input: a stage 5B table's cells. Output: the table, with columns that use profile facts marked."""
    found = table_of(name, cells, key, checks)
    marked = tuple(
        replace(c, sensitivity=FROM_PROFILE)
        if not c.sensitivity and any(s.strip() in PROFILE_SOURCES for s in c.sources.split(","))
        else c
        for c in found.columns
    )
    return replace(found, columns=marked)


def stage_b_tables() -> tuple[Table, ...]:
    """Output: the tables stage 5B adds, in the order they are built."""
    by_subject = lambda name, key, cells, checks=(): _profiled(name, cells, (key, "as_of_date", "feature_set_version"), checks)
    return (
        _profiled(
            "transaction_indicator",
            indicators.PAYMENT_CELLS,
            ("transaction_id", "account_id", "direction"),
            ("direction IN ('IN','OUT')", "amount_usd > 0"),
        ),
        by_subject("account_profile", "account_id", profiles.ACCOUNT_CELLS, ("age_days >= 0", "alerts_open <= alerts_to_date")),
        by_subject("customer_profile", "customer_id", profiles.CUSTOMER_CELLS, ("tenure_days >= 0", "cases_open <= cases_to_date")),
        by_subject("counterparty_profile", "counterparty_id", profiles.COUNTERPARTY_CELLS, ("days_known >= 0",)),
        by_subject("business_profile", "business_id", profiles.BUSINESS_CELLS, ("age_days >= 0",)),
        by_subject("typology_indicator", "customer_id", indicators.TYPOLOGY_CELLS),
        by_subject(
            "alert_analytics",
            "alert_reason",
            analytics.ALERT_CELLS,
            ("open_at_date + closed_to_date = raised_to_date", "closed_no_action_to_date + escalated_to_date = closed_to_date"),
        ),
        by_subject(
            "investigation_analytics",
            "case_type",
            analytics.CASE_CELLS,
            (
                "open_at_date + closed_to_date = opened_to_date",
                "false_positive_to_date + insufficient_evidence_to_date + escalated_to_date + reports_filed_to_date = closed_to_date",
            ),
        ),
        by_subject("customer_sensitive_profile", "customer_id", sensitive.CELLS),
    )


def catalog_table() -> Table:
    """Output: the table describing every Gold column."""
    words = (
        ("table_name", False, "Gold table"),
        ("column_name", False, "Column"),
        ("data_type", False, "Type"),
        ("meaning", False, "What it holds"),
        ("sources", True, "Where it comes from"),
        ("window_days", True, "Time window in days"),
        ("timing", False, "How it depends on time"),
        ("typologies", True, "Laundering patterns it serves"),
        ("sensitivity", False, "How sensitive the value is"),
        ("feature_set_version", False, "Which definitions"),
    )
    columns = tuple(
        Column(n, "INT" if n == "window_days" else "STRING", empty, m, timing=FIXED) for n, empty, m in words
    )
    return Table("feature_catalog", columns, ("table_name", "column_name", "feature_set_version"))


@lru_cache(maxsize=1)
def tables() -> tuple[Table, ...]:
    """Output: the Gold tables, in the order they are built."""
    return (
        activity_table(),
        network_table(),
        window_table("account"),
        account_features_table(),
        account_behaviour_table(),
        window_table("customer"),
        customer_features_table(),
        customer_behaviour_table(),
        *stage_b_tables(),
        catalog_table(),
    )


def proof_table() -> Table:
    """Output: where the cut-off proof keeps the activity it rebuilt without the future.

    Not a data product: it is kept so the rebuilt activity is worked out once, not once for every
    statement that reads it. Rows are only added, one set for each proof (D-109).
    """
    return Table("proof_activity", activity_table().columns, ("transaction_id", "account_id", "direction"))


def table(name: str) -> Table:
    """Input: a Gold table's name. Output: its definition."""
    return next(t for t in (*tables(), proof_table()) if t.name == name)


def description(name: str) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: a Gold table's name. Output: (columns with lineage, CHECK rules, append-only: never)."""
    found = table(name)
    columns = [(c.name, c.kind, c.nullable) for c in found.columns]
    return [*columns, *LINEAGE], list(found.checks), False


def catalog_rows() -> list[dict]:
    """Output: one row for every column of every Gold table, for gold.feature_catalog."""
    return [
        {
            "table_name": t.name,
            "column_name": c.name,
            "data_type": c.kind,
            "meaning": c.meaning,
            "sources": c.sources or None,
            "window_days": c.window_days,
            "timing": c.timing,
            "typologies": c.typologies or None,
            "sensitivity": c.sensitivity or (FROM_PROFILE if c.name in USES_PROFILE else ACTIVITY),
            "feature_set_version": FEATURE_SET_VERSION,
        }
        for t in tables()
        if t.name != "feature_catalog"
        for c in t.columns
    ]
