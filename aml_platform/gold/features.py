"""The daily features of accounts and customers, each as known by the end of its day (D-106).

First each subject's days are listed (days on which the bank recorded activity, plus every month
end), then the window totals are worked out once into account_window and customer_window, and the
designed and behaviour tables are made from those totals. Every statement reads only this build's
rows of account_activity.
"""

from aml_platform.gold import (
    FEATURE_SET_VERSION,
    LONGEST_WINDOW,
    OWNING_ROLES,
    SHARED_WINDOW_DAYS,
    Places,
    windows,
)

ROLES = ", ".join(f"'{r}'" for r in OWNING_ROLES)


def usable() -> str:
    """Output: the condition that an activity row (a) may be used for subject-day k.

    Recorded by then, not rejected, not itself a reversal, and not reversed by anything recorded by
    then. The latest transaction_status is deliberately not used for reversals: it knows the future.
    """
    return (
        "a.`recorded_date` <= k.`as_of_date` AND a.`transaction_status` <> 'REJECTED' "
        "AND NOT a.`is_reversal` AND (a.`reversed_recorded_date` IS NULL "
        "OR a.`reversed_recorded_date` > k.`as_of_date`)"
    )


def _in_window() -> str:
    """Output: the condition tying an activity row to the longest window of subject-day k."""
    return f"{windows.within(LONGEST_WINDOW)} AND a.`event_date` <= k.`as_of_date` AND {usable()}"


def valid(alias: str, day: str) -> str:
    """Output: the condition that a dated version (alias) was in force on a day."""
    return f"{alias}.`valid_from` <= {day} AND ({alias}.`valid_to` IS NULL OR {alias}.`valid_to` > {day})"


def _last_day_known(places: Places) -> str:
    """Output: the SQL for the last day the build knows. A build is as of its last recorded day. The past-day proof
    rebuilds as of a chosen day, which may itself have recorded nothing, so that day counts as known (C-088, D-160).
    """
    through = getattr(places, "through", "")
    return f"greatest(max(`recorded_date`), to_date('{through}'))" if through else "max(`recorded_date`)"


def shared_views(places: Places, build: int) -> list[tuple[str, str]]:
    """Output: this build's activity, its first day, its month ends and each account's days."""
    return [
        ("gold_act", f"SELECT * FROM {places.table('account_activity')} WHERE `_gold_build` = {int(build)}"),
        ("gold_start", "SELECT min(`event_date`) AS `first_day` FROM gold_act"),
        (
            "gold_month_ends",
            ("SELECT DISTINCT least(last_day(a.`recorded_date`), m.`last`) AS `month_end` FROM gold_act a "
            f"CROSS JOIN (SELECT {_last_day_known(places)} AS `last` FROM gold_act) m WHERE a.`recorded_date` IS NOT NULL"),
        ),
        (
            "gold_account_days",
            ("SELECT `account_id`, `recorded_date` AS `as_of_date` FROM gold_act WHERE `recorded_date` IS NOT NULL "
            "AND `transaction_status` <> 'REJECTED' "
            f"UNION SELECT a.`account_id`, m.`month_end` AS `as_of_date` FROM {places.silver_table('account')} a "
            "JOIN gold_month_ends m ON a.`opened_date` <= m.`month_end` "
            "AND (a.`closed_date` IS NULL OR a.`closed_date` >= m.`month_end`)"),
        ),
        (
            "gold_primary",
            ("SELECT k.`account_id`, k.`as_of_date`, max(c.`customer_type`) AS `customer_type`, "
            "max(h.`customer_id`) AS `customer_id` FROM gold_account_days k "
            f"LEFT JOIN {places.silver_table('account_holder')} h ON h.`account_id` = k.`account_id` "
            f"AND h.`holder_role` = 'PRIMARY' AND {valid('h', 'k.`as_of_date`')} "
            f"LEFT JOIN {places.silver_table('customer')} c ON c.`customer_id` = h.`customer_id` "
            "GROUP BY k.`account_id`, k.`as_of_date`"),
        ),
    ]


def _totals(subject: str, list_of: list, others: str) -> str:
    """Output: the SELECT list of the window totals, with the other-party rule filled in."""
    return ", ".join(f"{f.sql.replace('{others}', others)} AS `{f.name}`" for f in list_of)


def _top_party(subject: str, source: str, others: str) -> str:
    """Output: for each subject-day, the money out to its largest payee in 30 days."""
    return (
        f"SELECT `{subject}`, `as_of_date`, max(`total`) AS `top` FROM ("
        f"SELECT k.`{subject}`, k.`as_of_date`, {windows.PARTY} AS `party`, "
        f"CAST(sum(a.`amount_usd`) AS {windows.MONEY}) AS `total` {source} "
        f"WHERE {windows.OUT} AND {windows.within(30)} AND {windows.PARTY} IS NOT NULL AND {others} "
        f"GROUP BY k.`{subject}`, k.`as_of_date`, {windows.PARTY}) x GROUP BY `{subject}`, `as_of_date`"
    )


def account_window_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into account_window)."""
    joined = f"FROM gold_account_days k JOIN gold_act a ON a.`account_id` = k.`account_id` AND {_in_window()}"
    totals = (
        f"SELECT k.`account_id`, k.`as_of_date`, {_totals('account_id', windows.fields(), '1 = 1')} "
        "FROM gold_account_days k "
        f"LEFT JOIN gold_act a ON a.`account_id` = k.`account_id` AND {_in_window()} "
        f"LEFT JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = a.`transaction_id` "
        f"LEFT JOIN {places.silver_table('country')} oc ON oc.`country_code` = a.`other_country_code` "
        "GROUP BY k.`account_id`, k.`as_of_date`"
    )
    names = ", ".join(f"t.`{f.name}`" for f in windows.fields())
    final = (
        f"SELECT t.`account_id`, t.`as_of_date`, pr.`customer_type`, {names}, "
        f"x.`top` AS `{windows.TOP_PARTY.name}` FROM gold_account_totals t "
        "LEFT JOIN gold_primary pr ON pr.`account_id` = t.`account_id` AND pr.`as_of_date` = t.`as_of_date` "
        "LEFT JOIN gold_account_top x ON x.`account_id` = t.`account_id` AND x.`as_of_date` = t.`as_of_date`"
    )
    steps = [
        *shared_views(places, build),
        ("gold_account_totals", totals),
        ("gold_account_top", _top_party("account_id", joined, "1 = 1")),
        ("gold_account_window_new", final),
    ]
    return steps, "gold_account_window_new"


def _own_join() -> str:
    """Output: the join telling whether the other side of a row is one of the customer's own accounts."""
    return (
        "LEFT JOIN gold_owned own2 ON own2.`customer_id` = k.`customer_id` "
        "AND own2.`as_of_date` = k.`as_of_date` AND own2.`account_id` = a.`other_account_id`"
    )


def customer_window_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into customer_window)."""
    holders = places.silver_table("account_holder")
    owner_days = (
        f"SELECT DISTINCT h.`customer_id`, k.`as_of_date` FROM gold_account_days k JOIN {holders} h "
        f"ON h.`account_id` = k.`account_id` AND h.`holder_role` IN ({ROLES}) AND {valid('h', 'k.`as_of_date`')}"
    )
    owned = (
        f"SELECT DISTINCT d.`customer_id`, d.`as_of_date`, h.`account_id` FROM gold_owner_days d JOIN {holders} h "
        f"ON h.`customer_id` = d.`customer_id` AND h.`holder_role` IN ({ROLES}) AND {valid('h', 'd.`as_of_date`')}"
    )
    rows = (
        "FROM gold_owner_days k "
        "LEFT JOIN gold_owned w ON w.`customer_id` = k.`customer_id` AND w.`as_of_date` = k.`as_of_date` "
        f"LEFT JOIN gold_act a ON a.`account_id` = w.`account_id` AND {_in_window()} "
        f"{_own_join()}"
    )
    every = [*windows.fields(), *windows.customer_only()]
    others = "own2.`account_id` IS NULL"
    totals = (
        f"SELECT k.`customer_id`, k.`as_of_date`, {_totals('customer_id', every, others)} {rows} "
        f"LEFT JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = a.`transaction_id` "
        f"LEFT JOIN {places.silver_table('country')} oc ON oc.`country_code` = a.`other_country_code` "
        "GROUP BY k.`customer_id`, k.`as_of_date`"
    )
    names = ", ".join(f"t.`{f.name}`" for f in every)
    final = (
        f"SELECT t.`customer_id`, t.`as_of_date`, c.`customer_type`, {names}, "
        f"x.`top` AS `{windows.TOP_PARTY.name}` FROM gold_customer_totals t "
        f"LEFT JOIN {places.silver_table('customer')} c ON c.`customer_id` = t.`customer_id` "
        "LEFT JOIN gold_customer_top x ON x.`customer_id` = t.`customer_id` AND x.`as_of_date` = t.`as_of_date`"
    )
    steps = [
        *shared_views(places, build),
        ("gold_owner_days", owner_days),
        ("gold_owned", owned),
        ("gold_customer_totals", totals),
        ("gold_customer_top", _top_party("customer_id", rows, others)),
        ("gold_customer_window_new", final),
    ]
    return steps, "gold_customer_window_new"


def _window_of(places: Places, table: str, build: int) -> tuple[str, str]:
    """Output: the view of this build's rows of a window table."""
    return ("gold_totals", f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(build)}")


def account_features_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into account_features_daily)."""
    kyc = places.silver_table("kyc_profile")
    expected = (
        "SELECT pr.`account_id`, pr.`as_of_date`, max(k.`expected_monthly_volume_usd`) AS `expected` "
        f"FROM gold_primary pr LEFT JOIN {kyc} k ON k.`customer_id` = pr.`customer_id` "
        f"AND {valid('k', 'pr.`as_of_date`')} GROUP BY pr.`account_id`, pr.`as_of_date`"
    )
    final = (
        f"SELECT t.`account_id`, t.`as_of_date`, '{FEATURE_SET_VERSION}' AS `feature_set_version`, "
        "t.`cash_in_count_7d`, t.`cash_in_usd_30d`, t.`near_cash_count_90d` AS `near_threshold_cash_count_90d`, "
        "t.`cash_places_30d` AS `distinct_cash_locations_30d`, "
        "t.`cash_conductors_30d` AS `distinct_cash_conductors_30d`, t.`in_usd_30d` AS `inflow_usd_30d`, "
        "t.`out_usd_30d` AS `outflow_usd_30d`, t.`senders_30d` AS `distinct_senders_30d`, "
        "t.`recipients_30d` AS `distinct_recipients_30d`, "
        "t.`median_dwell_hours_30d` AS `median_pass_through_hours_30d`, "
        "t.`cross_border_out_usd_30d` AS `cross_border_out_usd_30d`, "
        "CAST(t.`in_usd_30d` AS DOUBLE) / nullif(CAST(e.`expected` AS DOUBLE), 0) AS `inflow_vs_expected_ratio`, "
        f"date_add(t.`as_of_date`, -{LONGEST_WINDOW - 1}) >= s.`first_day` AS `window_complete` "
        "FROM gold_totals t CROSS JOIN gold_start s "
        "LEFT JOIN gold_expected e ON e.`account_id` = t.`account_id` AND e.`as_of_date` = t.`as_of_date`"
    )
    steps = [
        *shared_views(places, build),
        _window_of(places, "account_window", build),
        ("gold_expected", expected),
        ("gold_account_features_new", final),
    ]
    return steps, "gold_account_features_new"


def _peers(subject: str) -> list[tuple[str, str]]:
    """Output: the peer average of money out at each month end, and each subject-day's latest one.

    Peers are the open subjects of the same customer type. A day is compared with the latest month
    end up to that day, never a later one.
    """
    return [
        (
            "gold_peer_months",
            ("SELECT t.`as_of_date` AS `month_end`, t.`customer_type`, "
            # exact sum first: an average of DOUBLEs depends on the order of adding (D-118)
            "CAST(sum(t.`out_usd_30d`) AS DOUBLE) / count(t.`out_usd_30d`) AS `peer_out` "
            "FROM gold_totals t JOIN gold_month_ends m ON m.`month_end` = t.`as_of_date` "
            "GROUP BY t.`as_of_date`, t.`customer_type`"),
        ),
        (
            "gold_peer",
            (f"SELECT `{subject}`, `as_of_date`, `peer_out` FROM (SELECT t.`{subject}`, t.`as_of_date`, p.`peer_out`, "
            f"row_number() OVER (PARTITION BY t.`{subject}`, t.`as_of_date` ORDER BY p.`month_end` DESC) AS `latest` "
            "FROM gold_totals t JOIN gold_peer_months p ON p.`customer_type` = t.`customer_type` "
            "AND p.`month_end` <= t.`as_of_date`) x WHERE `latest` = 1"),
        ),
    ]


def _behaviour_select(subject: str) -> list[str]:
    """Output: the behaviour columns in table order, read from the totals (t), peers and first day."""
    number = lambda value: f"CAST({value} AS DOUBLE)"
    ratio = lambda top, bottom, name: f"{number(top)} / nullif({number(bottom)}, 0) AS `{name}`"
    today = "t.`in_usd_1d` + t.`out_usd_1d`"
    earlier = f"t.`in_usd_90d` + t.`out_usd_90d` - ({today})"
    month = "t.`in_usd_30d` + t.`out_usd_30d`"
    columns = [f"t.`{subject}`", "t.`as_of_date`", f"'{FEATURE_SET_VERSION}' AS `feature_set_version`", "t.`customer_type`"]
    columns += [f"t.`{prefix}_{w}d`" for prefix in ("tx_count", "in_usd", "out_usd") for w in (1, 7, 30, 90)]
    columns += [
        f"{number('t.`tx_count_1d`')} / nullif({number('t.`tx_count_30d`')} / 30.0, 0) AS `velocity_ratio_1d`",
        f"{number(today)} / nullif({number(earlier)} / {LONGEST_WINDOW - 1}.0, 0) AS `amount_deviation_1d`",
        ratio("t.`out_usd_30d`", "peer.`peer_out`", "peer_out_ratio_30d"),
        "t.`cash_in_usd_7d`",
        ratio("t.`cash_usd_30d`", month, "cash_share_30d"),
        "t.`rapid_out_usd_30d`",
        ratio("t.`rapid_out_usd_30d`", "t.`out_usd_30d`", "rapid_out_share_30d"),
        ratio("t.`out_usd_30d`", "t.`in_usd_30d`", "out_in_ratio_30d"),
        "t.`senders_7d`",
        "t.`recipients_7d`",
        "t.`new_parties_30d`",
        ratio("t.`top_party_out_usd_30d`", "t.`out_usd_30d`", "top_recipient_share_30d"),
        "t.`dormant_returns_30d`",
        "t.`high_risk_out_usd_30d`",
        "t.`new_cash_places_30d`",
        "t.`circles_2step_30d`",
        "t.`circles_3step_30d`",
        "date_add(t.`as_of_date`, -29) >= s.`first_day` AS `complete_30d`",
        f"date_add(t.`as_of_date`, -{LONGEST_WINDOW - 1}) >= s.`first_day` AS `complete_90d`",
    ]
    return columns


def _behaviour_from(subject: str) -> str:
    """Output: the FROM of a behaviour table."""
    return (
        "FROM gold_totals t CROSS JOIN gold_start s "
        f"LEFT JOIN gold_peer peer ON peer.`{subject}` = t.`{subject}` AND peer.`as_of_date` = t.`as_of_date`"
    )


def account_behaviour_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into account_behaviour_daily)."""
    final = f"SELECT {', '.join(_behaviour_select('account_id'))} {_behaviour_from('account_id')}"
    steps = [
        *shared_views(places, build),
        _window_of(places, "account_window", build),
        *_peers("account_id"),
        ("gold_account_behaviour_new", final),
    ]
    return steps, "gold_account_behaviour_new"


def _shared_devices(places: Places) -> list[tuple[str, str]]:
    """Output: pairs of customers on one device near in time, and each customer-day's count."""
    sessions = places.silver_table("digital_session")
    near = (
        f"o.`session_date` > date_add(s.`session_date`, -{SHARED_WINDOW_DAYS}) "
        f"AND o.`session_date` < date_add(s.`session_date`, {SHARED_WINDOW_DAYS})"
    )
    return [
        (
            "gold_device_pairs",
            ("SELECT DISTINCT s.`customer_id` AS `mine`, o.`customer_id` AS `theirs`, s.`session_date` AS `d1`, "
            f"o.`session_date` AS `d2` FROM {sessions} s JOIN {sessions} o ON o.`device_id` = s.`device_id` "
            f"AND o.`customer_id` <> s.`customer_id` AND {near}"),
        ),
        (
            "gold_shared",
            ("SELECT t.`customer_id`, t.`as_of_date`, count(DISTINCT p.`theirs`) AS `others` FROM gold_totals t "
            "JOIN gold_device_pairs p ON p.`mine` = t.`customer_id` "
            f"AND p.`d1` > date_add(t.`as_of_date`, -{SHARED_WINDOW_DAYS}) AND p.`d1` <= t.`as_of_date` "
            f"AND p.`d2` > date_add(t.`as_of_date`, -{SHARED_WINDOW_DAYS}) AND p.`d2` <= t.`as_of_date` "
            "GROUP BY t.`customer_id`, t.`as_of_date`"),
        ),
    ]


def customer_features_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into customer_features_daily)."""
    final = (
        f"SELECT t.`customer_id`, t.`as_of_date`, '{FEATURE_SET_VERSION}' AS `feature_set_version`, "
        "t.`active_account_count`, t.`near_cash_count_90d` AS `near_threshold_cash_count_90d`, "
        "t.`in_usd_30d` AS `inflow_usd_30d`, t.`out_usd_30d` AS `outflow_usd_30d`, "
        "t.`own_transfer_usd_30d` AS `own_account_transfer_usd_30d`, "
        "coalesce(d.`others`, 0) AS `shared_device_customer_count_30d`, "
        "CAST(t.`cash_in_usd_30d` AS DOUBLE) / nullif(CAST(b.`expected_monthly_cash_usd` AS DOUBLE), 0) "
        "AS `cash_vs_business_expected_ratio`, "
        f"date_add(t.`as_of_date`, -{LONGEST_WINDOW - 1}) >= s.`first_day` AS `window_complete` "
        "FROM gold_totals t CROSS JOIN gold_start s "
        "LEFT JOIN gold_shared d ON d.`customer_id` = t.`customer_id` AND d.`as_of_date` = t.`as_of_date` "
        f"LEFT JOIN {places.silver_table('customer')} c ON c.`customer_id` = t.`customer_id` "
        f"LEFT JOIN {places.silver_table('business')} b ON b.`business_id` = c.`business_id`"
    )
    steps = [
        *shared_views(places, build),
        _window_of(places, "customer_window", build),
        *_shared_devices(places),
        ("gold_customer_features_new", final),
    ]
    return steps, "gold_customer_features_new"


def customer_behaviour_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into customer_behaviour_daily)."""
    customers = places.silver_table("customer")
    foreign = (
        "SELECT t.`customer_id`, t.`as_of_date`, count(DISTINCT s.`session_id`) AS `sessions` FROM gold_totals t "
        f"JOIN {places.silver_table('digital_session')} s ON s.`customer_id` = t.`customer_id` "
        "AND s.`session_date` > date_add(t.`as_of_date`, -30) AND s.`session_date` <= t.`as_of_date` "
        f"JOIN {places.silver_table('ip_address')} i ON i.`ip_id` = s.`ip_id` "
        f"JOIN {customers} c ON c.`customer_id` = t.`customer_id` "
        "WHERE i.`ip_country_code` <> c.`residence_country_code` GROUP BY t.`customer_id`, t.`as_of_date`"
    )
    address = (
        "SELECT t.`customer_id`, t.`as_of_date`, count(DISTINCT o.`customer_id`) AS `others` FROM gold_totals t "
        f"JOIN {customers} c ON c.`customer_id` = t.`customer_id` AND c.`onboarding_date` <= t.`as_of_date` "
        f"JOIN {customers} o ON o.`address_token` = c.`address_token` AND o.`customer_id` <> c.`customer_id` "
        "AND o.`onboarding_date` <= t.`as_of_date` GROUP BY t.`customer_id`, t.`as_of_date`"
    )
    columns = [
        *_behaviour_select("customer_id"),
        "coalesce(f.`sessions`, 0) AS `foreign_sessions_30d`",
        "coalesce(g.`others`, 0) AS `shared_address_customers`",
    ]
    final = (
        f"SELECT {', '.join(columns)} {_behaviour_from('customer_id')} "
        "LEFT JOIN gold_foreign f ON f.`customer_id` = t.`customer_id` AND f.`as_of_date` = t.`as_of_date` "
        "LEFT JOIN gold_address g ON g.`customer_id` = t.`customer_id` AND g.`as_of_date` = t.`as_of_date`"
    )
    steps = [
        *shared_views(places, build),
        _window_of(places, "customer_window", build),
        *_peers("customer_id"),
        ("gold_foreign", foreign),
        ("gold_address", address),
        ("gold_customer_behaviour_new", final),
    ]
    return steps, "gold_customer_behaviour_new"
