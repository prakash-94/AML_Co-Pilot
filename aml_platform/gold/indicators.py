"""The signs on each payment, and the values behind the twelve laundering patterns (stage 5B).

transaction_indicator holds one row for each side of a payment, as known at the end of the day the
payment was recorded. typology_indicator holds one row for each customer and month end, with a
column for each value a detector might read. Both are values and flags only: nothing here says that
a payment or a customer is suspicious, and no column is a score (D-113).
"""

from aml_platform.gold import (
    ASSET_CATEGORIES,
    DORMANT_DAYS,
    LONGEST_WINDOW,
    NEAR_THRESHOLD_LOW,
    OVERPAY_TOLERANCE,
    PLACE_IDLE_DAYS,
    RAPID_HOURS,
    REPORTING_THRESHOLD,
    Places,
    features,
    profiles,
    windows,
)
from aml_platform.gold.profiles import (
    EXACT,
    MONEY,
    ROLES,
    VERSION,
    money,
    number,
    of_build,
    on,
    ratio,
)
from aml_platform.gold.spec import (
    BY_ITS_DATE,
    CASH,
    CRY,
    FIXED,
    FUN,
    HAW,
    LAY,
    LUX,
    MULE,
    NO_HISTORY,
    REAL,
    SAN,
    SHELL,
    STR,
    TRADE,
    cell,
    selected,
)

ASSETS = ", ".join(f"'{c}'" for c in ASSET_CATEGORIES)

# ── payments ────────────────────────────────────────────────────────────────────────────────

PAYMENT_CELLS = (
    cell("transaction_id", "STRING", "t.`transaction_id`", "Payment", "account_activity", timing=FIXED),
    cell("account_id", "STRING", "t.`account_id`", "The account whose side this is", "account_activity", timing=FIXED),
    cell("direction", "STRING", "t.`direction`", "IN or OUT", "account_activity", timing=FIXED),
    cell("as_of_date", "DATE", "t.`recorded_date`", "Day the bank recorded it; only what was known by then", "account_activity"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("event_date", "DATE", "t.`event_date`", "Day it happened", "account_activity", timing=FIXED),
    cell("transaction_type", "STRING", "t.`transaction_type`", "Type", "account_activity", timing=FIXED),
    cell("amount_usd", MONEY, "t.`amount_usd`", "Amount in US dollars", "account_activity", timing=FIXED),
    cell("is_cash", "BOOLEAN", "t.`is_cash`", "Cash", "account_activity", timing=FIXED),
    cell("reversed_same_day", "BOOLEAN", "(t.`reversed_recorded_date` IS NOT NULL AND t.`reversed_recorded_date` <= t.`recorded_date`)", "A reversal of it was recorded the same day or earlier", "account_activity"),
    cell("is_near_threshold_cash", "BOOLEAN", f"(t.`transaction_type` = 'CASH_DEPOSIT' AND t.`amount_usd` >= {NEAR_THRESHOLD_LOW} AND t.`amount_usd` < {REPORTING_THRESHOLD})", "Cash deposit just under the reporting threshold", "account_activity", typologies=STR),
    cell("is_cross_border", "BOOLEAN", "(t.`other_country_code` <> t.`own_country_code`)", "The two sides are in different countries", "account_activity", typologies=f"{SAN}, {HAW}", empty=True),
    cell("is_high_risk_country", "BOOLEAN", "(co.`jurisdiction_risk` = 'HIGH')", "The other side's country is rated high risk", "country", typologies=SAN, timing=NO_HISTORY, empty=True),
    cell("other_party_type", "STRING", "x.`counterparty_type`", "Kind of outside party", "counterparty", typologies=HAW, timing=NO_HISTORY, empty=True),
    cell("other_party_category", "STRING", "x.`category_code`", "What the outside party deals in", "counterparty", typologies=f"{REAL}, {LUX}", timing=NO_HISTORY, empty=True),
    cell("days_since_party_first", "INT", "datediff(t.`event_date`, t.`party_first_date`)", "Days since the account first dealt with the other party", "account_activity", typologies=MULE, empty=True),
    cell("is_new_party", "BOOLEAN", "(t.`party_first_date` = t.`event_date`)", "First dealt with the other party on this payment's day", "account_activity", typologies=f"{MULE}, {FUN}", empty=True),
    cell("is_new_cash_place", "BOOLEAN", f"CASE WHEN t.`is_cash` AND t.`location_id` IS NOT NULL THEN (t.`location_idle_days` IS NULL OR t.`location_idle_days` > {PLACE_IDLE_DAYS}) END", f"Cash at a place never used before, or not for over {PLACE_IDLE_DAYS} days", "account_activity", typologies=STR, empty=True),
    cell("is_after_quiet_spell", "BOOLEAN", f"coalesce(t.`quiet_days_before` >= {DORMANT_DAYS}, FALSE)", f"Made on a day ending {DORMANT_DAYS} or more quiet days", "account_activity", typologies=MULE),
    cell("hours_since_inflow", "DOUBLE", "t.`hours_since_inflow`", "For money out: hours since the latest money in", "account_activity", typologies=f"{MULE}, {LAY}", empty=True),
    cell("is_rapid_out", "BOOLEAN", f"coalesce(t.`direction` = 'OUT' AND t.`hours_since_inflow` <= {RAPID_HOURS}, FALSE)", f"Money out within {RAPID_HOURS} hours of money in", "account_activity", typologies=f"{MULE}, {LAY}"),
    cell("is_own_account_transfer", "BOOLEAN", "(w.`transaction_id` IS NOT NULL)", "The other account belongs to this account's primary holder", "account_holder", typologies=LAY),
    cell("earlier_payments_90d", "INT", number("e.`payments`"), "The account's earlier payments in the 90 days before it", "account_activity", 90),
    cell("amount_vs_earlier_average", "DOUBLE", ratio("t.`amount_usd`", "e.`average`"), "This amount against the average of those", "account_activity", 90, f"{LAY}, {LUX}, {REAL}", empty=True),
    cell("is_anonymizer_session", "BOOLEAN", "se.`hidden`", "For money out: started through a proxy or VPN; empty with no session", "digital_session, ip_address", typologies=MULE, timing=NO_HISTORY, empty=True),
    cell("is_foreign_session", "BOOLEAN", "se.`abroad`", "For money out: started from another country; empty with no session", "digital_session, ip_address, customer", typologies=MULE, timing=NO_HISTORY, empty=True),
)


def _payment_key(alias: str) -> str:
    """Output: the condition joining a per-payment-side view (alias) to its base row."""
    return (
        f"{alias}.`transaction_id` = t.`transaction_id` AND {alias}.`account_id` = t.`account_id` "
        f"AND {alias}.`direction` = t.`direction`"
    )


def _per_side(columns: str, source: str) -> str:
    """Output: one row for each payment side, with the columns worked out from the source."""
    return (
        f"SELECT t.`transaction_id`, t.`account_id`, t.`direction`, {columns} {source} "
        "GROUP BY t.`transaction_id`, t.`account_id`, t.`direction`"
    )


def transaction_indicator_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into transaction_indicator)."""
    holders = places.silver_table("account_holder")
    base = (
        "SELECT * FROM gold_act WHERE `recorded_date` IS NOT NULL AND `transaction_status` <> 'REJECTED' "
        "AND NOT `is_reversal`"
    )
    earlier = _per_side(
        # exact sum first: an average of DOUBLEs depends on the order of adding (D-118)
        "count(e.`transaction_id`) AS `payments`, "
        "CAST(sum(e.`amount_usd`) AS DOUBLE) / count(e.`transaction_id`) AS `average`",
        "FROM gold_ti_base t JOIN gold_act e ON e.`account_id` = t.`account_id` "
        f"AND e.`event_date` > date_add(t.`event_date`, -{LONGEST_WINDOW}) AND e.`event_ts` < t.`event_ts` "
        "AND e.`recorded_date` <= t.`recorded_date` AND e.`transaction_status` <> 'REJECTED' "
        "AND NOT e.`is_reversal` AND (e.`reversed_recorded_date` IS NULL "
        "OR e.`reversed_recorded_date` > t.`recorded_date`)",
    )
    own = _per_side(
        "count(*) AS `links`",
        f"FROM gold_ti_base t JOIN {holders} h ON h.`account_id` = t.`account_id` AND h.`holder_role` = 'PRIMARY' "
        f"AND {features.valid('h', 't.`recorded_date`')} JOIN {holders} o ON o.`account_id` = t.`other_account_id` "
        f"AND o.`customer_id` = h.`customer_id` AND o.`holder_role` IN ({ROLES}) "
        f"AND {features.valid('o', 't.`recorded_date`')}",
    )
    session = (
        "SELECT t.`transaction_id`, t.`account_id`, t.`direction`, i.`is_anonymizer` AS `hidden`, "
        "(i.`ip_country_code` <> c.`residence_country_code`) AS `abroad` FROM gold_ti_base t "
        f"JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = t.`transaction_id` "
        f"JOIN {places.silver_table('digital_session')} s ON s.`session_id` = p.`session_id` "
        "AND s.`session_date` <= t.`recorded_date` "
        f"JOIN {places.silver_table('ip_address')} i ON i.`ip_id` = s.`ip_id` "
        f"JOIN {places.silver_table('customer')} c ON c.`customer_id` = s.`customer_id` "
        "WHERE t.`direction` = 'OUT'"
    )
    final = (
        f"SELECT {selected(PAYMENT_CELLS)} FROM gold_ti_base t "
        f"LEFT JOIN {places.silver_table('country')} co ON co.`country_code` = t.`other_country_code` "
        f"LEFT JOIN {places.silver_table('counterparty')} x ON x.`counterparty_id` = t.`other_counterparty_id` "
        f"LEFT JOIN gold_ti_earlier e ON {_payment_key('e')} "
        f"LEFT JOIN gold_ti_own w ON {_payment_key('w')} "
        f"LEFT JOIN gold_ti_session se ON {_payment_key('se')}"
    )
    steps = [
        *features.shared_views(places, build),
        ("gold_ti_base", base),
        ("gold_ti_earlier", earlier),
        ("gold_ti_own", own),
        ("gold_ti_session", session),
        ("gold_transaction_indicator_new", final),
    ]
    return steps, "gold_transaction_indicator_new"


# ── the twelve patterns ─────────────────────────────────────────────────────────────────────

# No payments in the window means nothing was paid: zero, not unknown.
ASSET_OUT = "CAST(coalesce(x.`real_estate`, 0) AS DOUBLE) + CAST(coalesce(x.`luxury`, 0) AS DOUBLE)"

TYPOLOGY_CELLS = (
    cell("customer_id", "STRING", "s.`customer_id`", "Customer", "customer_window", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "customer_window"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("customer_type", "STRING", "w.`customer_type`", "INDIVIDUAL or BUSINESS", "customer", timing=NO_HISTORY, empty=True),
    # structuring
    cell("near_threshold_cash_count_90d", "INT", "w.`near_cash_count_90d`", "Cash deposits just under the reporting threshold", "customer_window", 90, STR),
    cell("near_threshold_cash_count_30d", "INT", "w.`near_cash_count_30d`", "Cash deposits just under the reporting threshold, 30 days", "customer_window", 30, f"{STR}, {CASH}"),
    cell("near_threshold_cash_count_7d", "INT", "w.`near_cash_count_7d`", "Cash deposits just under the reporting threshold, 7 days", "customer_window", 7, STR),
    cell("cash_in_count_7d", "INT", "w.`cash_in_count_7d`", "Cash deposits", "customer_window", 7, STR),
    cell("cash_places_30d", "INT", "w.`cash_places_30d`", "Places used for cash", "customer_window", 30, f"{STR}, {FUN}"),
    cell("cash_conductors_30d", "INT", "w.`cash_conductors_30d`", "Different people handing in cash", "customer_window", 30, STR, empty=True),
    # layering
    cell("rapid_out_share_30d", "DOUBLE", "b.`rapid_out_share_30d`", "Share of money out that left soon after money came in", "customer_behaviour_daily", 30, f"{LAY}, {MULE}", empty=True),
    cell("out_in_ratio_30d", "DOUBLE", "b.`out_in_ratio_30d`", "Money out divided by money in", "customer_behaviour_daily", 30, f"{LAY}, {SHELL}", empty=True),
    cell("own_account_transfer_usd_30d", MONEY, "w.`own_transfer_usd_30d`", "Moved between own accounts", "customer_window", 30, LAY),
    cell("circles_2step_30d", "INT", "w.`circles_2step_30d`", "Transfers that came back in two transfers", "customer_window", 30, LAY),
    cell("circles_3step_30d", "INT", "w.`circles_3step_30d`", "Transfers that came back in three transfers", "customer_window", 30, LAY),
    # money mules
    cell("newest_account_age_days", "INT", "cp.`newest_account_age_days`", "Age of the newest own account", "customer_profile", typologies=MULE, empty=True),
    cell("median_pass_through_hours_30d", "DOUBLE", "w.`median_dwell_hours_30d`", "Typical hours money stayed", "customer_window", 30, MULE, empty=True),
    cell("shared_device_customers_30d", "INT", "f.`shared_device_customer_count_30d`", "Other customers on the same devices", "customer_features_daily", 30, MULE),
    cell("dormant_returns_30d", "INT", "w.`dormant_returns_30d`", "Days ending a long quiet spell", "customer_window", 30, MULE),
    cell("foreign_sessions_30d", "INT", "b.`foreign_sessions_30d`", "Sessions from another country", "customer_behaviour_daily", 30, MULE, NO_HISTORY),
    cell("new_parties_30d", "INT", "w.`new_parties_30d`", "Parties first dealt with in the window", "customer_window", 30, f"{MULE}, {FUN}"),
    # funnel accounts
    cell("senders_30d", "INT", "w.`senders_30d`", "Different payers", "customer_window", 30, FUN),
    cell("cash_regions_30d", "INT", number("x.`regions`"), "Different regions where cash was deposited", "account_activity, location", 30, FUN),
    # shell companies
    cell("business_age_days", "INT", "z.`age_days`", "Age of the customer's company", "business_profile", typologies=SHELL, empty=True),
    cell("business_employee_count", "INT", "z.`employee_count`", "Its declared employees", "business_profile", typologies=SHELL, timing=NO_HISTORY, empty=True),
    cell("same_address_businesses", "INT", "z.`same_address_businesses`", "Other companies at its address", "business_profile", typologies=SHELL, timing=NO_HISTORY, empty=True),
    cell("owner_businesses", "INT", "z.`owner_businesses`", "Companies that own part of it", "business_profile", typologies=f"{SHELL}, {SAN}", empty=True),
    cell("top_recipient_share_30d", "DOUBLE", "b.`top_recipient_share_30d`", "Share of money out to the largest payee", "customer_behaviour_daily", 30, f"{SHELL}, {LAY}", empty=True),
    # trade
    cell("invoiced_payments_usd_90d", MONEY, money("x.`invoiced`"), "Money on its accounts paying invoices", "account_activity, payment_transaction", 90, TRADE),
    cell("invoices_90d", "INT", number("tr.`invoices`"), "Invoices of its company, as seller or buyer", "trade_invoice", 90, TRADE, BY_ITS_DATE),
    cell("invoices_priced_above_range_90d", "INT", number("tr.`above`"), "Those priced above the normal range for the goods", "trade_invoice, commodity", 90, TRADE, NO_HISTORY),
    cell("invoices_priced_below_range_90d", "INT", number("tr.`below`"), "Those priced below it", "trade_invoice, commodity", 90, TRADE, NO_HISTORY),
    cell("max_price_to_reference_ratio_90d", "DOUBLE", "tr.`highest`", "The highest price against the usual price", "trade_invoice, commodity", 90, TRADE, NO_HISTORY, empty=True),
    cell("shipped_to_invoiced_ratio_90d", "DOUBLE", "tr.`shipped`", "Average share of each invoiced quantity shipped by the day", "trade_invoice, shipment", 90, TRADE, BY_ITS_DATE, empty=True),
    cell("invoices_overpaid_90d", "INT", number("ov.`invoices`"), "Invoices it paid or was paid on that have received more than their value", "payment_transaction, trade_invoice", 90, TRADE, BY_ITS_DATE),
    # cash-intensive
    cell("cash_share_30d", "DOUBLE", "b.`cash_share_30d`", "Share of money moved that was cash", "customer_behaviour_daily", 30, CASH, empty=True),
    cell("cash_vs_business_expected_ratio", "DOUBLE", "f.`cash_vs_business_expected_ratio`", "Cash against what the company is expected to handle", "customer_features_daily", 30, CASH, NO_HISTORY, empty=True),
    # crypto
    cell("crypto_bought_usd_90d", MONEY, money("cr.`bought`"), "Crypto bought into its own wallets", "crypto_event, crypto_wallet", 90, CRY, BY_ITS_DATE),
    cell("crypto_sold_usd_90d", MONEY, money("cr.`sold`"), "Crypto sold from its own wallets", "crypto_event, crypto_wallet", 90, CRY, BY_ITS_DATE),
    cell("crypto_swaps_90d", "INT", number("cr.`swaps`"), "Swaps from one asset to another", "crypto_event, crypto_wallet", 90, CRY, BY_ITS_DATE),
    cell("crypto_sent_out_usd_90d", MONEY, money("cr.`sent`"), "Crypto sent to wallets that are not its own", "crypto_event, crypto_wallet", 90, CRY, BY_ITS_DATE),
    cell("crypto_to_mixing_usd_90d", MONEY, money("cr.`mixed`"), "Crypto sent to a wallet a vendor calls a mixing service", "crypto_event, crypto_wallet", 90, f"{CRY}, {SAN}", NO_HISTORY),
    # real estate and luxury goods
    cell("real_estate_out_usd_90d", MONEY, money("x.`real_estate`"), "Paid to property businesses", "account_activity, counterparty", 90, REAL, NO_HISTORY),
    cell("luxury_out_usd_90d", MONEY, money("x.`luxury`"), "Paid to sellers of luxury goods, jewellery, vehicles or art", "account_activity, counterparty", 90, LUX, NO_HISTORY),
    cell("asset_out_vs_expected_ratio", "DOUBLE", ratio(ASSET_OUT, "cp.`kyc_expected_monthly_volume_usd` * 3"), "Those two against three months of expected activity", "account_activity, kyc_profile", 90, f"{REAL}, {LUX}", NO_HISTORY, empty=True),
    # hawala
    cell("money_service_in_usd_30d", MONEY, money("x.`service_in`"), "Received from money service businesses", "account_activity, counterparty", 30, HAW, NO_HISTORY),
    cell("money_service_out_usd_30d", MONEY, money("x.`service_out`"), "Paid to money service businesses", "account_activity, counterparty", 30, HAW, NO_HISTORY),
    cell("recipients_30d", "INT", "w.`recipients_30d`", "Different payees", "customer_window", 30, HAW),
    cell("cash_in_usd_30d", MONEY, "w.`cash_in_usd_30d`", "Cash deposited", "customer_window", 30, f"{HAW}, {STR}"),
    # sanctions
    cell("high_risk_out_usd_30d", MONEY, "w.`high_risk_out_usd_30d`", "Sent to high-risk countries", "customer_window", 30, SAN, NO_HISTORY),
    cell("cross_border_out_usd_30d", MONEY, "w.`cross_border_out_usd_30d`", "Sent to other countries", "customer_window", 30, f"{SAN}, {HAW}"),
    cell("high_risk_owner_businesses", "INT", "z.`high_risk_owner_businesses`", "Owners of its company registered in high-risk countries", "business_profile", typologies=SAN, timing=NO_HISTORY, empty=True),
    cell("complete_90d", "BOOLEAN", "b.`complete_90d`", "The data covers the whole 90 days", "customer_behaviour_daily", 90),
)


def _wallet_events(places: Places) -> str:
    """Output: each crypto movement once for each side whose wallet belongs to a customer."""
    events, wallets = places.silver_table("crypto_event"), places.silver_table("crypto_wallet")
    return " UNION ALL ".join(
        f"SELECT mine.`owner_customer_id` AS `customer_id`, '{side}' AS `side`, e.`crypto_event_id`, "
        "e.`event_date`, e.`event_type`, e.`value_usd`, theirs.`owner_customer_id` AS `other_customer`, "
        f"theirs.`service_category` AS `other_category` FROM {events} e "
        f"JOIN {wallets} mine ON mine.`wallet_id` = e.`{near}_wallet_id` "
        f"LEFT JOIN {wallets} theirs ON theirs.`wallet_id` = e.`{far}_wallet_id` "
        "WHERE mine.`owner_customer_id` IS NOT NULL"
        for side, near, far in (("FROM", "from", "to"), ("TO", "to", "from"))
    )


def _recent(column: str) -> str:
    """Output: the condition that a dated row falls in the longest window of subject-day k."""
    return f"{column} > date_add(k.`as_of_date`, -{LONGEST_WINDOW}) AND {column} <= k.`as_of_date`"


def _crypto(places: Places) -> list[tuple[str, str]]:
    """Output: each customer's wallet movements and their totals by month end."""
    out = "e.`side` = 'FROM'"
    values = (
        ("bought", "e.`side` = 'TO' AND e.`event_type` = 'BUY'"),
        ("sold", f"{out} AND e.`event_type` = 'SELL'"),
        (
            "sent",
            (f"{out} AND e.`event_type` = 'TRANSFER' AND (e.`other_customer` IS NULL "
            "OR e.`other_customer` <> k.`customer_id`)"),
        ),
        ("mixed", f"{out} AND e.`other_category` = 'MIXING_SERVICE'"),
    )
    sums = ", ".join(f"sum(CASE WHEN {condition} THEN e.`value_usd` END) AS `{name}`" for name, condition in values)
    swapped = windows.count_if(f"{out} AND e.`event_type` = 'SWAP'", "e.`crypto_event_id`")
    totals = profiles.gathered(
        "customer_id",
        f"{sums}, {swapped} AS `swaps`",
        "FROM gold_ty_subjects k JOIN gold_wallet_events e ON e.`customer_id` = k.`customer_id` "
        f"AND {_recent('e.`event_date`')}",
    )
    return [("gold_wallet_events", _wallet_events(places)), ("gold_ty_crypto", totals)]


def _trade(places: Places) -> list[tuple[str, str]]:
    """Output: what a customer's company invoiced, and invoices paid beyond their value."""
    months = "(SELECT `month_end` AS `as_of_date` FROM gold_month_ends) k"
    shipped = (
        "SELECT k.`as_of_date`, h.`invoice_id`, CAST(sum(h.`shipped_quantity`) AS DOUBLE) AS `quantity` "
        f"FROM {months} JOIN {places.silver_table('shipment')} h ON h.`ship_date` <= k.`as_of_date` "
        "AND h.`shipment_status` <> 'CANCELLED' GROUP BY k.`as_of_date`, h.`invoice_id`"
    )
    own = profiles.gathered(
        "customer_id",
        "count(DISTINCT i.`invoice_id`) AS `invoices`, "
        f"{windows.distinct_if('i.`unit_usd` > m.`reference_price_high_usd`', 'i.`invoice_id`')} AS `above`, "
        f"{windows.distinct_if('i.`unit_usd` < m.`reference_price_low_usd`', 'i.`invoice_id`')} AS `below`, "
        f"max({ratio('i.`unit_usd`', 'm.`reference_unit_price_usd`')}) AS `highest`, "
        f"CAST(avg(CAST({ratio('coalesce(g.`quantity`, 0)', 'i.`quantity`')} AS {EXACT})) AS DOUBLE) AS `shipped`",
        f"FROM gold_ty_subjects k JOIN {places.silver_table('customer')} c ON c.`customer_id` = k.`customer_id` "
        f"JOIN gold_invoice_party i ON i.`business_id` = c.`business_id` AND {_recent('i.`issue_date`')} "
        f"JOIN {places.silver_table('commodity')} m ON m.`hs_code` = i.`hs_code` "
        "LEFT JOIN gold_shipped g ON g.`invoice_id` = i.`invoice_id` AND g.`as_of_date` = k.`as_of_date`",
    )
    linked = (
        "SELECT a.*, p.`invoice_id` FROM gold_act a "
        f"JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = a.`transaction_id` "
        "WHERE p.`invoice_id` IS NOT NULL"
    )
    # Each payment once: a payment between two of our accounts has two rows, one on each side.
    paid = (
        "SELECT k.`as_of_date`, a.`invoice_id`, CAST(sum(a.`amount_usd`) AS DOUBLE) AS `total` "
        f"FROM {months} JOIN gold_invoice_act a ON {features.usable()} "
        "AND (a.`direction` = 'OUT' OR a.`other_account_id` IS NULL) GROUP BY k.`as_of_date`, a.`invoice_id`"
    )
    over = profiles.gathered(
        "customer_id",
        "count(DISTINCT a.`invoice_id`) AS `invoices`",
        "FROM gold_ty_owned k JOIN gold_invoice_act a ON a.`account_id` = k.`account_id` "
        f"AND {windows.within(LONGEST_WINDOW)} AND a.`event_date` <= k.`as_of_date` AND {features.usable()} "
        "JOIN gold_invoice_usd i ON i.`invoice_id` = a.`invoice_id` "
        "JOIN gold_invoice_paid d ON d.`invoice_id` = a.`invoice_id` AND d.`as_of_date` = k.`as_of_date` "
        f"WHERE d.`total` > i.`total_usd` * {1 + OVERPAY_TOLERANCE}",
    )
    return [
        *profiles.invoice_views(places),
        ("gold_shipped", shipped),
        ("gold_ty_trade", own),
        ("gold_invoice_act", linked),
        ("gold_invoice_paid", paid),
        ("gold_ty_over", over),
    ]


def _flows(places: Places) -> str:
    """Output: what each customer's own accounts did with certain kinds of party, by month end."""
    month = windows.within(30)
    service = "x.`counterparty_type` = 'MONEY_SERVICE'"
    deposits = windows.distinct_if(f"{windows.DEPOSIT} AND {month}", "l.`region`")
    estate = f"{windows.OUT} AND x.`category_code` = 'REAL_ESTATE'"
    luxury = f"{windows.OUT} AND x.`category_code` IN ({ASSETS})"
    totals = (
        f"{deposits} AS `regions`, {windows.money_if(estate)} AS `real_estate`, "
        f"{windows.money_if(luxury)} AS `luxury`, "
        f"{windows.money_if(f'{windows.IN} AND {service} AND {month}')} AS `service_in`, "
        f"{windows.money_if(f'{windows.OUT} AND {service} AND {month}')} AS `service_out`, "
        f"{windows.money_if('p.`invoice_id` IS NOT NULL')} AS `invoiced`"
    )
    return profiles.gathered(
        "customer_id",
        totals,
        "FROM gold_ty_owned k JOIN gold_act a ON a.`account_id` = k.`account_id` "
        f"AND {windows.within(LONGEST_WINDOW)} AND a.`event_date` <= k.`as_of_date` AND {features.usable()} "
        f"LEFT JOIN {places.silver_table('counterparty')} x ON x.`counterparty_id` = a.`other_counterparty_id` "
        f"LEFT JOIN {places.silver_table('location')} l ON l.`location_id` = a.`location_id` "
        f"LEFT JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = a.`transaction_id`",
    )


def typology_indicator_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into typology_indicator).

    The rows are the customers that have a month-end row in customer_window.
    """
    subjects = (
        "SELECT w.`customer_id`, w.`as_of_date` FROM gold_ty_window w "
        "JOIN gold_month_ends m ON m.`month_end` = w.`as_of_date`"
    )
    owned = (
        "SELECT DISTINCT k.`customer_id`, k.`as_of_date`, h.`account_id` FROM gold_ty_subjects k "
        f"JOIN {places.silver_table('account_holder')} h ON h.`customer_id` = k.`customer_id` "
        f"AND h.`holder_role` IN ({ROLES}) AND {features.valid('h', 'k.`as_of_date`')}"
    )
    company = (
        f"LEFT JOIN {places.silver_table('customer')} c ON c.`customer_id` = s.`customer_id` "
        "LEFT JOIN gold_ty_business z ON z.`business_id` = c.`business_id` AND z.`as_of_date` = s.`as_of_date` "
    )
    final = (
        f"SELECT {selected(TYPOLOGY_CELLS)} FROM gold_ty_subjects s "
        f"LEFT JOIN gold_ty_window w ON {on('w', 'customer_id')} "
        f"LEFT JOIN gold_ty_behaviour b ON {on('b', 'customer_id')} "
        f"LEFT JOIN gold_ty_features f ON {on('f', 'customer_id')} "
        f"LEFT JOIN gold_ty_profile cp ON {on('cp', 'customer_id')} "
        f"{company}"
        f"LEFT JOIN gold_ty_flows x ON {on('x', 'customer_id')} "
        f"LEFT JOIN gold_ty_trade tr ON {on('tr', 'customer_id')} "
        f"LEFT JOIN gold_ty_over ov ON {on('ov', 'customer_id')} "
        f"LEFT JOIN gold_ty_crypto cr ON {on('cr', 'customer_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        ("gold_ty_window", of_build(places, "customer_window", build)),
        ("gold_ty_behaviour", of_build(places, "customer_behaviour_daily", build)),
        ("gold_ty_features", of_build(places, "customer_features_daily", build)),
        ("gold_ty_profile", of_build(places, "customer_profile", build)),
        ("gold_ty_business", of_build(places, "business_profile", build)),
        ("gold_ty_subjects", subjects),
        ("gold_ty_owned", owned),
        ("gold_ty_flows", _flows(places)),
        *_trade(places),
        *_crypto(places),
        ("gold_typology_indicator_new", final),
    ]
    return steps, "gold_typology_indicator_new"
