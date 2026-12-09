"""The month-end profiles of accounts, customers, other parties and businesses (stage 5B).

A profile row for a month end uses only what was recorded or dated by that day: an account or
customer must exist by then, a past alert's result counts only from its closing date, and a fact
that Silver keeps no history of is labelled so. No profile holds a score or a name (D-112).
"""

from aml_platform.gold import (
    FEATURE_SET_VERSION,
    LONGEST_WINDOW,
    OWNING_ROLES,
    Places,
    features,
    windows,
)
from aml_platform.gold.spec import (
    BY_ITS_DATE,
    CASH,
    FIXED,
    FUN,
    LAY,
    MULE,
    NO_HISTORY,
    SAN,
    SHELL,
    STR,
    TRADE,
    cell,
    selected,
)

MONEY = windows.MONEY
# A fraction is turned into this before adding up, so the sum is the same in any order (D-118).
EXACT = "DECIMAL(28,12)"
ROLES = ", ".join(f"'{r}'" for r in OWNING_ROLES)
VERSION = f"'{FEATURE_SET_VERSION}'"


def money(value: str) -> str:
    """Output: SQL giving dollars, zero when there was nothing to add."""
    return f"CAST(coalesce({value}, 0) AS {MONEY})"


def number(value: str) -> str:
    """Output: SQL giving a count, zero when there was nothing to count."""
    return f"coalesce({value}, 0)"


def ratio(top: str, bottom: str) -> str:
    """Output: SQL dividing two numbers; nothing when the bottom is zero or missing."""
    return f"CAST({top} AS DOUBLE) / nullif(CAST({bottom} AS DOUBLE), 0)"


def on(alias: str, key: str, subject: str = "s") -> str:
    """Output: the condition joining a per-subject-day view (alias) to its subject's row."""
    return f"{alias}.`{key}` = {subject}.`{key}` AND {alias}.`as_of_date` = {subject}.`as_of_date`"


def gathered(key: str, columns: str, source: str) -> str:
    """Output: one row for each subject-day, with the columns worked out from the source."""
    return f"SELECT k.`{key}`, k.`as_of_date`, {columns} {source} GROUP BY k.`{key}`, k.`as_of_date`"


def of_build(places: Places, table: str, build: int) -> str:
    """Output: a query for one build's rows of a Gold table."""
    return f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(build)}"


def complete() -> str:
    """Output: whether the data covers the whole longest window (st is the first day of data)."""
    return f"date_add(s.`as_of_date`, -{LONGEST_WINDOW - 1}) >= st.`first_day`"


def _open(alias: str, day: str) -> str:
    """Output: the condition that an account (alias) was open on a day."""
    return f"{alias}.`opened_date` <= {day} AND ({alias}.`closed_date` IS NULL OR {alias}.`closed_date` >= {day})"


def _still_open(alias: str, day: str) -> str:
    """Output: the condition that an alert or case (alias) had not been closed by a day."""
    return f"({alias}.`closed_date` IS NULL OR {alias}.`closed_date` > {day})"


def _closed_as(alias: str, column: str, value: str) -> str:
    """Output: the condition that a result was known on k's day: closed by then, with that value."""
    return f"{alias}.`closed_date` <= k.`as_of_date` AND {alias}.`{column}` = '{value}'"


def customer_months(places: Places) -> list[tuple[str, str]]:
    """Output: every customer's month ends from joining on, and the KYC facts in force on each.

    The sensitive KYC facts are not read here: only sensitive.py reads them (D-114).
    """
    subjects = (
        f"SELECT c.`customer_id`, m.`month_end` AS `as_of_date` FROM {places.silver_table('customer')} c "
        "JOIN gold_month_ends m ON c.`onboarding_date` <= m.`month_end`"
    )
    facts = (
        "max(v.`risk_rating`) AS `rating`, max(v.`expected_monthly_volume_usd`) AS `expected`, "
        "max(v.`last_reviewed_date`) AS `reviewed`"
    )
    source = (
        f"FROM gold_cm k LEFT JOIN {places.silver_table('kyc_profile')} v "
        f"ON v.`customer_id` = k.`customer_id` AND {features.valid('v', 'k.`as_of_date`')}"
    )
    return [("gold_cm", subjects), ("gold_kyc_at", gathered("customer_id", facts, source))]


# ── accounts ────────────────────────────────────────────────────────────────────────────────

ACCOUNT_CELLS = (
    cell("account_id", "STRING", "s.`account_id`", "Account", "account", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "account"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("account_type", "STRING", "ac.`account_type`", "Kind of account", "account", timing=FIXED),
    cell("currency_code", "STRING", "ac.`currency_code`", "Currency", "account", timing=FIXED),
    cell("customer_id", "STRING", "pr.`customer_id`", "Primary holder on the day", "account_holder", empty=True),
    cell("customer_type", "STRING", "pr.`customer_type`", "INDIVIDUAL or BUSINESS", "customer", timing=NO_HISTORY, empty=True),
    cell("holders_count", "INT", number("h.`holders`"), "Customers with any role on the account", "account_holder"),
    cell("authorized_users_count", "INT", number("h.`authorized`"), "Customers allowed to use it", "account_holder", typologies=MULE),
    cell("age_days", "INT", "datediff(s.`as_of_date`, ac.`opened_date`)", "Days since opening", "account", typologies=MULE),
    cell("home_country_code", "STRING", "lo.`country_code`", "Country of the home branch", "account, location", timing=NO_HISTORY, empty=True),
    cell("first_activity_date", "DATE", "hi.`first_seen`", "Day of the first payment in the data", "account_activity", empty=True),
    cell("last_activity_date", "DATE", "hi.`latest`", "Day of the latest payment", "account_activity", empty=True),
    cell("days_since_activity", "INT", "datediff(s.`as_of_date`, hi.`latest`)", "Days since the latest payment", "account_activity", typologies=MULE, empty=True),
    cell("payments_since_start", "INT", number("hi.`payments`"), "Payments since the data starts", "account_activity"),
    cell("in_usd_since_start", MONEY, money("hi.`money_in`"), "Money in since the data starts", "account_activity"),
    cell("out_usd_since_start", MONEY, money("hi.`money_out`"), "Money out since the data starts", "account_activity"),
    cell("parties_since_start", "INT", number("hi.`parties`"), "Different parties since the data starts", "account_activity", typologies=FUN),
    cell("countries_since_start", "INT", number("hi.`countries`"), "Different countries on the other side", "account_activity", typologies=SAN),
    cell("tx_count_90d", "INT", "w.`tx_count_90d`", "Payments, last 90 days", "account_window", 90),
    cell("in_usd_90d", MONEY, "w.`in_usd_90d`", "Money in, last 90 days", "account_window", 90),
    cell("out_usd_90d", MONEY, "w.`out_usd_90d`", "Money out, last 90 days", "account_window", 90),
    cell("near_threshold_cash_count_90d", "INT", "w.`near_cash_count_90d`", "Cash deposits just under the reporting threshold", "account_window", 90, STR),
    cell("kyc_risk_rating", "STRING", "ky.`rating`", "Primary holder's KYC rating on the day", "kyc_profile", empty=True),
    cell("alerts_to_date", "INT", number("al.`raised`"), "Past alerts naming this account, raised by the day", "alert_history"),
    cell("alerts_open", "INT", number("al.`still_open`"), "Those not closed by the day", "alert_history"),
    cell("cases_to_date", "INT", number("cs.`opened`"), "Past cases involving the account, opened by the day", "investigation_case_account, investigation_case_history"),
    cell("cases_open", "INT", number("cs.`still_open`"), "Those not closed by the day", "investigation_case_history"),
    cell("reports_filed_to_date", "INT", number("cs.`reports`"), "Cases closed by the day with a report filed", "investigation_case_history"),
    cell("complete_90d", "BOOLEAN", complete(), "The data covers the whole 90 days", "account_activity", 90),
)


def account_profile_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into account_profile)."""
    accounts = places.silver_table("account")
    subjects = (
        f"SELECT a.`account_id`, m.`month_end` AS `as_of_date` FROM {accounts} a "
        f"JOIN gold_month_ends m ON {_open('a', 'm.`month_end`')}"
    )
    holders = gathered(
        "account_id",
        "count(DISTINCT h.`customer_id`) AS `holders`, "
        "count(DISTINCT CASE WHEN h.`holder_role` = 'AUTHORIZED' THEN h.`customer_id` END) AS `authorized`",
        f"FROM gold_ap_subjects k JOIN {places.silver_table('account_holder')} h "
        f"ON h.`account_id` = k.`account_id` AND {features.valid('h', 'k.`as_of_date`')}",
    )
    history = gathered(
        "account_id",
        "min(a.`event_date`) AS `first_seen`, max(a.`event_date`) AS `latest`, "
        "count(a.`transaction_id`) AS `payments`, "
        f"sum(CASE WHEN {windows.IN} THEN a.`amount_usd` END) AS `money_in`, "
        f"sum(CASE WHEN {windows.OUT} THEN a.`amount_usd` END) AS `money_out`, "
        f"count(DISTINCT {windows.PARTY}) AS `parties`, count(DISTINCT a.`other_country_code`) AS `countries`",
        "FROM gold_ap_subjects k JOIN gold_act a ON a.`account_id` = k.`account_id` "
        f"AND a.`event_date` <= k.`as_of_date` AND {features.usable()}",
    )
    alerts = gathered(
        "account_id",
        f"count(*) AS `raised`, {windows.count_if(_still_open('h', 'k.`as_of_date`'), 'h.`alert_history_id`')} AS `still_open`",
        f"FROM gold_ap_subjects k JOIN {places.silver_table('alert_history')} h "
        "ON h.`primary_account_id` = k.`account_id` AND h.`raised_date` <= k.`as_of_date`",
    )
    cases = gathered(
        "account_id",
        f"count(*) AS `opened`, {windows.count_if(_still_open('c', 'k.`as_of_date`'), 'c.`case_id`')} AS `still_open`, "
        f"{windows.count_if(_closed_as('c', 'disposition', 'REPORT_FILED'), 'c.`case_id`')} AS `reports`",
        f"FROM gold_ap_subjects k JOIN {places.silver_table('investigation_case_account')} x "
        f"ON x.`account_id` = k.`account_id` JOIN {places.silver_table('investigation_case_history')} c "
        "ON c.`case_id` = x.`case_id` AND c.`opened_date` <= k.`as_of_date`",
    )
    final = (
        f"SELECT {selected(ACCOUNT_CELLS)} FROM gold_ap_subjects s CROSS JOIN gold_start st "
        f"LEFT JOIN {accounts} ac ON ac.`account_id` = s.`account_id` "
        f"LEFT JOIN {places.silver_table('location')} lo ON lo.`location_id` = ac.`home_location_id` "
        f"LEFT JOIN gold_primary pr ON {on('pr', 'account_id')} "
        f"LEFT JOIN gold_ap_holders h ON {on('h', 'account_id')} "
        f"LEFT JOIN gold_ap_history hi ON {on('hi', 'account_id')} "
        f"LEFT JOIN gold_ap_window w ON {on('w', 'account_id')} "
        "LEFT JOIN gold_kyc_at ky ON ky.`customer_id` = pr.`customer_id` AND ky.`as_of_date` = s.`as_of_date` "
        f"LEFT JOIN gold_ap_alerts al ON {on('al', 'account_id')} "
        f"LEFT JOIN gold_ap_cases cs ON {on('cs', 'account_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        *customer_months(places),
        ("gold_ap_subjects", subjects),
        ("gold_ap_holders", holders),
        ("gold_ap_history", history),
        ("gold_ap_window", of_build(places, "account_window", build)),
        ("gold_ap_alerts", alerts),
        ("gold_ap_cases", cases),
        ("gold_account_profile_new", final),
    ]
    return steps, "gold_account_profile_new"


# ── customers ───────────────────────────────────────────────────────────────────────────────

CUSTOMER_CELLS = (
    cell("customer_id", "STRING", "s.`customer_id`", "Customer", "customer", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "customer"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("customer_type", "STRING", "c.`customer_type`", "INDIVIDUAL or BUSINESS", "customer", timing=FIXED),
    cell("business_id", "STRING", "c.`business_id`", "The company, for a business customer", "customer", timing=FIXED, empty=True),
    cell("tenure_days", "INT", "datediff(s.`as_of_date`, c.`onboarding_date`)", "Days as a customer", "customer", typologies=MULE),
    cell("residence_country_code", "STRING", "c.`residence_country_code`", "Country of residence", "customer", timing=NO_HISTORY),
    cell("residence_country_risk", "STRING", "co.`jurisdiction_risk`", "That country's rating", "country", typologies=SAN, timing=NO_HISTORY, empty=True),
    cell("kyc_risk_rating", "STRING", "ky.`rating`", "KYC rating in force on the day", "kyc_profile", empty=True),
    cell("kyc_expected_monthly_volume_usd", MONEY, "ky.`expected`", "Activity KYC expected on the day", "kyc_profile", typologies=CASH, empty=True),
    cell("kyc_days_since_review", "INT", "datediff(s.`as_of_date`, ky.`reviewed`)", "Days since the KYC review in force", "kyc_profile", empty=True),
    cell("kyc_versions_to_date", "INT", number("kh.`versions`"), "KYC versions started by the day", "kyc_profile"),
    cell("kyc_changes_90d", "INT", number("kh.`changes`"), "KYC versions replacing an earlier one, last 90 days", "kyc_profile", 90),
    cell("accounts_open", "INT", number("ac.`owned`"), "Own accounts (primary or joint) open on the day", "account_holder, account", typologies=LAY),
    cell("accounts_authorized", "INT", number("ac.`authorized`"), "Accounts of others the customer may use", "account_holder", typologies=MULE),
    cell("newest_account_age_days", "INT", "ac.`newest_age`", "Age of the newest own open account", "account", typologies=MULE, empty=True),
    cell("businesses_owned", "INT", number("ob.`owned`"), "Companies the customer owns on the day", "business_ownership", typologies=SHELL),
    cell("tx_count_90d", "INT", "w.`tx_count_90d`", "Payments, last 90 days; empty with no own account", "customer_window", 90, empty=True),
    cell("in_usd_90d", MONEY, "w.`in_usd_90d`", "Money in, last 90 days; empty with no own account", "customer_window", 90, empty=True),
    cell("out_usd_90d", MONEY, "w.`out_usd_90d`", "Money out, last 90 days; empty with no own account", "customer_window", 90, empty=True),
    cell("shared_device_customers_30d", "INT", "f.`shared_device_customer_count_30d`", "Other customers on the same devices", "customer_features_daily", 30, MULE, empty=True),
    cell("shared_address_customers", "INT", "b.`shared_address_customers`", "Other customers at the same address", "customer_behaviour_daily", typologies=SHELL, timing=NO_HISTORY, empty=True),
    cell("alerts_to_date", "INT", number("al.`raised`"), "Past alerts on the customer, raised by the day", "alert_history"),
    cell("alerts_90d", "INT", number("al.`recent`"), "Past alerts raised in the last 90 days", "alert_history", 90),
    cell("alerts_open", "INT", number("al.`still_open`"), "Past alerts not closed by the day", "alert_history"),
    cell("alerts_escalated_to_date", "INT", number("al.`escalated`"), "Alerts closed by the day and sent to a case", "alert_history"),
    cell("cases_to_date", "INT", number("cs.`opened`"), "Past cases on the customer, opened by the day", "investigation_case_history"),
    cell("cases_open", "INT", number("cs.`still_open`"), "Past cases not closed by the day", "investigation_case_history"),
    cell("reports_filed_to_date", "INT", number("cs.`reports`"), "Cases closed by the day with a report filed", "investigation_case_history"),
    cell("false_positive_cases_to_date", "INT", number("cs.`false_alarms`"), "Cases closed by the day as false alarms", "investigation_case_history"),
    cell("complete_90d", "BOOLEAN", complete(), "The data covers the whole 90 days", "account_activity", 90),
)


def customer_profile_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into customer_profile)."""
    kyc, holders = places.silver_table("kyc_profile"), places.silver_table("account_holder")
    first = f"SELECT `customer_id`, min(`valid_from`) AS `first_from` FROM {kyc} GROUP BY `customer_id`"
    recent = f"v.`valid_from` > date_add(k.`as_of_date`, -{LONGEST_WINDOW}) AND v.`valid_from` > f.`first_from`"
    changes = gathered(
        "customer_id",
        f"count(*) AS `versions`, {windows.count_if(recent, 'v.`kyc_profile_id`')} AS `changes`",
        f"FROM gold_cm k JOIN {kyc} v ON v.`customer_id` = k.`customer_id` AND v.`valid_from` <= k.`as_of_date` "
        "JOIN gold_kyc_first f ON f.`customer_id` = k.`customer_id`",
    )
    own = f"h.`holder_role` IN ({ROLES})"
    accounts = gathered(
        "customer_id",
        f"count(DISTINCT CASE WHEN {own} THEN h.`account_id` END) AS `owned`, "
        "count(DISTINCT CASE WHEN h.`holder_role` = 'AUTHORIZED' THEN h.`account_id` END) AS `authorized`, "
        f"min(CASE WHEN {own} THEN datediff(k.`as_of_date`, a.`opened_date`) END) AS `newest_age`",
        f"FROM gold_cm k JOIN {holders} h ON h.`customer_id` = k.`customer_id` "
        f"AND {features.valid('h', 'k.`as_of_date`')} JOIN {places.silver_table('account')} a "
        f"ON a.`account_id` = h.`account_id` AND {_open('a', 'k.`as_of_date`')}",
    )
    owned = gathered(
        "customer_id",
        "count(DISTINCT o.`business_id`) AS `owned`",
        f"FROM gold_cm k JOIN {places.silver_table('business_ownership')} o ON o.`owner_customer_id` = k.`customer_id` "
        f"AND o.`role` = 'OWNER' AND {features.valid('o', 'k.`as_of_date`')}",
    )
    alerts = gathered(
        "customer_id",
        f"count(*) AS `raised`, "
        f"{windows.count_if(f'h.`raised_date` > date_add(k.`as_of_date`, -{LONGEST_WINDOW})', 'h.`alert_history_id`')} AS `recent`, "
        f"{windows.count_if(_still_open('h', 'k.`as_of_date`'), 'h.`alert_history_id`')} AS `still_open`, "
        f"{windows.count_if(_closed_as('h', 'outcome', 'ESCALATED_TO_CASE'), 'h.`alert_history_id`')} AS `escalated`",
        f"FROM gold_cm k JOIN {places.silver_table('alert_history')} h "
        "ON h.`primary_customer_id` = k.`customer_id` AND h.`raised_date` <= k.`as_of_date`",
    )
    cases = gathered(
        "customer_id",
        f"count(*) AS `opened`, {windows.count_if(_still_open('c', 'k.`as_of_date`'), 'c.`case_id`')} AS `still_open`, "
        f"{windows.count_if(_closed_as('c', 'disposition', 'REPORT_FILED'), 'c.`case_id`')} AS `reports`, "
        f"{windows.count_if(_closed_as('c', 'disposition', 'FALSE_POSITIVE'), 'c.`case_id`')} AS `false_alarms`",
        f"FROM gold_cm k JOIN {places.silver_table('investigation_case_history')} c "
        "ON c.`primary_customer_id` = k.`customer_id` AND c.`opened_date` <= k.`as_of_date`",
    )
    final = (
        f"SELECT {selected(CUSTOMER_CELLS)} FROM gold_cm s CROSS JOIN gold_start st "
        f"LEFT JOIN {places.silver_table('customer')} c ON c.`customer_id` = s.`customer_id` "
        f"LEFT JOIN {places.silver_table('country')} co ON co.`country_code` = c.`residence_country_code` "
        f"LEFT JOIN gold_kyc_at ky ON {on('ky', 'customer_id')} "
        f"LEFT JOIN gold_pc_kyc kh ON {on('kh', 'customer_id')} "
        f"LEFT JOIN gold_pc_accounts ac ON {on('ac', 'customer_id')} "
        f"LEFT JOIN gold_pc_businesses ob ON {on('ob', 'customer_id')} "
        f"LEFT JOIN gold_pc_window w ON {on('w', 'customer_id')} "
        f"LEFT JOIN gold_pc_features f ON {on('f', 'customer_id')} "
        f"LEFT JOIN gold_pc_behaviour b ON {on('b', 'customer_id')} "
        f"LEFT JOIN gold_pc_alerts al ON {on('al', 'customer_id')} "
        f"LEFT JOIN gold_pc_cases cs ON {on('cs', 'customer_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        *customer_months(places),
        ("gold_kyc_first", first),
        ("gold_pc_kyc", changes),
        ("gold_pc_accounts", accounts),
        ("gold_pc_businesses", owned),
        ("gold_pc_window", of_build(places, "customer_window", build)),
        ("gold_pc_features", of_build(places, "customer_features_daily", build)),
        ("gold_pc_behaviour", of_build(places, "customer_behaviour_daily", build)),
        ("gold_pc_alerts", alerts),
        ("gold_pc_cases", cases),
        ("gold_customer_profile_new", final),
    ]
    return steps, "gold_customer_profile_new"


# ── other parties ───────────────────────────────────────────────────────────────────────────

COUNTERPARTY_CELLS = (
    cell("counterparty_id", "STRING", "s.`counterparty_id`", "Party outside the bank", "counterparty", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "counterparty"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("counterparty_type", "STRING", "x.`counterparty_type`", "Kind of party", "counterparty", timing=NO_HISTORY),
    cell("category_code", "STRING", "x.`category_code`", "What they deal in", "counterparty", typologies="REAL_ESTATE, LUXURY_ASSET", timing=NO_HISTORY, empty=True),
    cell("country_code", "STRING", "x.`country_code`", "Their country", "counterparty", timing=NO_HISTORY, empty=True),
    cell("country_risk", "STRING", "co.`jurisdiction_risk`", "That country's rating", "country", typologies=SAN, timing=NO_HISTORY, empty=True),
    cell("days_known", "INT", "datediff(s.`as_of_date`, x.`first_seen_date`)", "Days since the bank first saw them", "counterparty"),
    cell("payments_30d", "INT", number("f.`payments_30d`"), "Payments with our accounts, 30 days", "account_activity", 30),
    cell("payments_90d", "INT", number("f.`payments_90d`"), "Payments with our accounts, 90 days", "account_activity", 90),
    cell("received_from_us_usd_30d", MONEY, money("f.`paid_30d`"), "Money our accounts paid them, 30 days", "account_activity", 30, LAY),
    cell("received_from_us_usd_90d", MONEY, money("f.`paid_90d`"), "Money our accounts paid them, 90 days", "account_activity", 90, LAY),
    cell("sent_to_us_usd_30d", MONEY, money("f.`got_30d`"), "Money they paid our accounts, 30 days", "account_activity", 30, FUN),
    cell("sent_to_us_usd_90d", MONEY, money("f.`got_90d`"), "Money they paid our accounts, 90 days", "account_activity", 90, FUN),
    cell("our_accounts_90d", "INT", number("f.`accounts`"), "Our accounts dealing with them, 90 days", "account_activity", 90, FUN),
    cell("our_customers_90d", "INT", number("o.`customers`"), "Their primary holders", "account_activity, account_holder", 90, FUN),
    cell("new_accounts_30d", "INT", number("f.`new_accounts`"), "Our accounts that first dealt with them in the window", "account_activity", 30, MULE),
    cell("two_way_accounts_90d", "INT", number("p.`two_way`"), "Our accounts that both paid and were paid", "account_activity", 90, LAY),
    cell("top_account_share_90d", "DOUBLE", "p.`top_share`", "Share of the money that is with one account", "account_activity", 90, SHELL, empty=True),
    cell("alerted_payments_to_date", "INT", number("al.`payments`"), "Their payments behind past alerts raised by the day", "alert_history_transaction, alert_history"),
    cell("complete_90d", "BOOLEAN", complete(), "The data covers the whole 90 days", "account_activity", 90),
)


def counterparty_activity() -> tuple[str, str]:
    """Output: the view of this build's activity with a party outside the bank."""
    return ("gold_cpty_act", "SELECT * FROM gold_act WHERE `other_counterparty_id` IS NOT NULL")


def counterparty_profile_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into counterparty_profile)."""
    parties = places.silver_table("counterparty")
    subjects = (
        f"SELECT x.`counterparty_id`, m.`month_end` AS `as_of_date` FROM {parties} x "
        "JOIN gold_month_ends m ON x.`first_seen_date` <= m.`month_end`"
    )
    joined = (
        "FROM gold_xp_subjects k JOIN gold_cpty_act a ON a.`other_counterparty_id` = k.`counterparty_id` "
        f"AND {windows.within(LONGEST_WINDOW)} AND a.`event_date` <= k.`as_of_date` AND {features.usable()}"
    )
    month = windows.within(30)
    new = f"a.`party_first_date` > date_add(k.`as_of_date`, -30) AND {month}"
    flows = gathered(
        "counterparty_id",
        f"{windows.count_if(month)} AS `payments_30d`, count(a.`transaction_id`) AS `payments_90d`, "
        f"{windows.money_if(f'{windows.OUT} AND {month}')} AS `paid_30d`, "
        f"{windows.money_if(windows.OUT)} AS `paid_90d`, "
        f"{windows.money_if(f'{windows.IN} AND {month}')} AS `got_30d`, "
        f"{windows.money_if(windows.IN)} AS `got_90d`, "
        "count(DISTINCT a.`account_id`) AS `accounts`, "
        f"{windows.distinct_if(new, 'a.`account_id`')} AS `new_accounts`",
        joined,
    )
    per_account = (
        "SELECT k.`counterparty_id`, k.`as_of_date`, a.`account_id`, sum(a.`amount_usd`) AS `total`, "
        f"{windows.count_if(windows.IN)} AS `ins`, {windows.count_if(windows.OUT)} AS `outs` {joined} "
        "GROUP BY k.`counterparty_id`, k.`as_of_date`, a.`account_id`"
    )
    shares = gathered(
        "counterparty_id",
        f"{windows.count_if('k.`ins` > 0 AND k.`outs` > 0', 'k.`account_id`')} AS `two_way`, "
        f"{ratio('max(k.`total`)', 'sum(k.`total`)')} AS `top_share`",
        "FROM gold_xp_account k",
    )
    customers = gathered(
        "counterparty_id",
        "count(DISTINCT h.`customer_id`) AS `customers`",
        f"FROM gold_xp_account k JOIN {places.silver_table('account_holder')} h ON h.`account_id` = k.`account_id` "
        f"AND h.`holder_role` = 'PRIMARY' AND {features.valid('h', 'k.`as_of_date`')}",
    )
    alerted = (
        "SELECT coalesce(p.`originator_counterparty_id`, p.`beneficiary_counterparty_id`) AS `counterparty_id`, "
        "p.`transaction_id`, h.`raised_date`, to_date(p.`posted_ts`) AS `recorded_date` "
        f"FROM {places.silver_table('alert_history_transaction')} t "
        f"JOIN {places.silver_table('alert_history')} h ON h.`alert_history_id` = t.`alert_history_id` "
        f"JOIN {places.silver_table('payment_transaction')} p ON p.`transaction_id` = t.`transaction_id` "
        "WHERE coalesce(p.`originator_counterparty_id`, p.`beneficiary_counterparty_id`) IS NOT NULL"
    )
    alerts = gathered(
        "counterparty_id",
        "count(DISTINCT h.`transaction_id`) AS `payments`",
        "FROM gold_xp_subjects k JOIN gold_alerted_party h ON h.`counterparty_id` = k.`counterparty_id` "
        "AND h.`raised_date` <= k.`as_of_date` AND h.`recorded_date` <= k.`as_of_date`",  # See D-159
    )
    final = (
        f"SELECT {selected(COUNTERPARTY_CELLS)} FROM gold_xp_subjects s CROSS JOIN gold_start st "
        f"LEFT JOIN {parties} x ON x.`counterparty_id` = s.`counterparty_id` "
        f"LEFT JOIN {places.silver_table('country')} co ON co.`country_code` = x.`country_code` "
        f"LEFT JOIN gold_xp_flows f ON {on('f', 'counterparty_id')} "
        f"LEFT JOIN gold_xp_shares p ON {on('p', 'counterparty_id')} "
        f"LEFT JOIN gold_xp_customers o ON {on('o', 'counterparty_id')} "
        f"LEFT JOIN gold_xp_alerts al ON {on('al', 'counterparty_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        counterparty_activity(),
        ("gold_xp_subjects", subjects),
        ("gold_xp_flows", flows),
        ("gold_xp_account", per_account),
        ("gold_xp_shares", shares),
        ("gold_xp_customers", customers),
        ("gold_alerted_party", alerted),
        ("gold_xp_alerts", alerts),
        ("gold_counterparty_profile_new", final),
    ]
    return steps, "gold_counterparty_profile_new"


# ── businesses ──────────────────────────────────────────────────────────────────────────────

REVENUE_DAYS = f"CAST(b.`declared_annual_revenue_usd` AS DOUBLE) * {LONGEST_WINDOW}.0 / 365.0"

BUSINESS_CELLS = (
    cell("business_id", "STRING", "s.`business_id`", "Company, customer or not", "business", timing=FIXED),
    cell("as_of_date", "DATE", "s.`as_of_date`", "A month end; only what was known by it", "business"),
    cell("feature_set_version", "STRING", VERSION, "Which feature definitions", "", timing=FIXED),
    cell("industry_code", "STRING", "b.`industry_code`", "Industry", "business", typologies=CASH, timing=NO_HISTORY),
    cell("registration_country_code", "STRING", "b.`registration_country_code`", "Country of registration", "business", timing=NO_HISTORY),
    cell("registration_country_risk", "STRING", "co.`jurisdiction_risk`", "That country's rating", "country", typologies=SAN, timing=NO_HISTORY, empty=True),
    cell("age_days", "INT", "datediff(s.`as_of_date`, b.`incorporation_date`)", "Days since it was formed", "business", typologies=SHELL),
    cell("employee_count", "INT", "b.`employee_count`", "Declared employees", "business", typologies=SHELL, timing=NO_HISTORY, empty=True),
    cell("declared_annual_revenue_usd", MONEY, "b.`declared_annual_revenue_usd`", "Declared yearly revenue", "business", typologies=SHELL, timing=NO_HISTORY, empty=True),
    cell("expected_monthly_cash_usd", MONEY, "b.`expected_monthly_cash_usd`", "Cash it is expected to handle", "business", typologies=CASH, timing=NO_HISTORY, empty=True),
    cell("customer_id", "STRING", "c.`customer_id`", "Its customer record, if it is a customer by the day", "customer", empty=True),
    cell("is_counterparty", "BOOLEAN", "coalesce(cp.`records` > 0, FALSE)", "Also known as a party outside the bank", "counterparty"),
    cell("owner_people", "INT", number("ow.`people`"), "Customers who own part of it on the day", "business_ownership", typologies=SHELL),
    cell("owner_businesses", "INT", number("ow.`companies`"), "Companies that own part of it on the day", "business_ownership", typologies=f"{SHELL}, {SAN}"),
    cell("high_risk_owner_businesses", "INT", number("ow.`risky`"), "Owning companies registered in a high-risk country", "business_ownership, business, country", typologies=SAN, timing=NO_HISTORY),
    cell("directors", "INT", number("ow.`directors`"), "Directors on record on the day", "business_ownership", typologies=SHELL),
    cell("declared_ownership_percent", "DECIMAL(9,2)", "ow.`percent`", "Ownership accounted for", "business_ownership", typologies=SHELL, empty=True),
    cell("businesses_owned", "INT", number("sub.`owned`"), "Companies it owns part of", "business_ownership", typologies=SHELL),
    cell("same_address_businesses", "INT", number("ad.`others`"), "Other companies at the same address (protected form compared)", "business", typologies=SHELL, timing=NO_HISTORY),
    cell("businesses_sharing_owner", "INT", number("sib.`others`"), "Other companies with one of the same owners", "business_ownership", typologies=SHELL),
    cell("own_in_usd_90d", MONEY, "w.`in_usd_90d`", "Money into its own accounts, 90 days", "customer_window", 90, f"{CASH}, {SHELL}", empty=True),
    cell("own_out_usd_90d", MONEY, "w.`out_usd_90d`", "Money out of its own accounts, 90 days", "customer_window", 90, SHELL, empty=True),
    cell("own_cash_in_usd_30d", MONEY, "w.`cash_in_usd_30d`", "Cash it deposited, 30 days", "customer_window", 30, CASH, empty=True),
    cell("paid_by_us_usd_90d", MONEY, "CASE WHEN cp.`records` > 0 THEN " + money("fl.`paid`") + " END", "Money our accounts paid it as an outside party", "account_activity, counterparty", 90, LAY, empty=True),
    cell("paid_to_us_usd_90d", MONEY, "CASE WHEN cp.`records` > 0 THEN " + money("fl.`got`") + " END", "Money it paid our accounts as an outside party", "account_activity, counterparty", 90, FUN, empty=True),
    cell("revenue_ratio_90d", "DOUBLE", ratio("w.`in_usd_90d`", REVENUE_DAYS), "Money in against declared revenue for the same days", "customer_window, business", 90, f"{CASH}, {SHELL}", NO_HISTORY, empty=True),
    cell("invoices_sold_90d", "INT", number("iv.`sold`"), "Invoices it issued as seller, 90 days", "trade_invoice", 90, TRADE, BY_ITS_DATE),
    cell("invoices_bought_90d", "INT", number("iv.`bought`"), "Invoices naming it as buyer, 90 days", "trade_invoice", 90, TRADE, BY_ITS_DATE),
    cell("invoiced_usd_90d", MONEY, money("iv.`total`"), "Value of those invoices", "trade_invoice, fx_rate", 90, TRADE, BY_ITS_DATE),
    cell("complete_90d", "BOOLEAN", complete(), "The data covers the whole 90 days", "account_activity", 90),
)


def invoice_views(places: Places) -> list[tuple[str, str]]:
    """Output: invoices with their values in dollars, and each invoice once for each of its sides."""
    usd = (
        "SELECT i.`invoice_id`, i.`issue_date`, i.`seller_business_id`, i.`buyer_business_id`, i.`hs_code`, "
        "CAST(i.`quantity` AS DOUBLE) AS `quantity`, "
        "CAST(i.`total_amount` AS DOUBLE) * CAST(r.`rate` AS DOUBLE) AS `total_usd`, "
        "CAST(i.`unit_price` AS DOUBLE) * CAST(r.`rate` AS DOUBLE) AS `unit_usd` "
        f"FROM {places.silver_table('trade_invoice')} i LEFT JOIN {places.silver_table('fx_rate')} r "
        "ON r.`rate_date` = i.`issue_date` AND r.`from_currency` = i.`currency_code` AND r.`to_currency` = 'USD'"
    )
    parties = " UNION ALL ".join(
        f"SELECT `{side}_business_id` AS `business_id`, '{side.upper()}' AS `side`, `invoice_id`, `issue_date`, "
        "`hs_code`, `quantity`, `total_usd`, `unit_usd` FROM gold_invoice_usd"
        for side in ("seller", "buyer")
    )
    return [("gold_invoice_usd", usd), ("gold_invoice_party", parties)]


def _ownership_views(places: Places) -> list[tuple[str, str]]:
    """Output: each business-day's owners, the companies it owns and those sharing an owner."""
    links = places.silver_table("business_ownership")
    owner, director = "o.`role` = 'OWNER'", "o.`role` = 'DIRECTOR'"
    risky = f"{owner} AND co.`jurisdiction_risk` = 'HIGH'"
    owners = gathered(
        "business_id",
        f"{windows.distinct_if(owner, 'o.`owner_customer_id`')} AS `people`, "
        f"{windows.distinct_if(owner, 'o.`owner_business_id`')} AS `companies`, "
        f"{windows.distinct_if(risky, 'o.`owner_business_id`')} AS `risky`, "
        f"{windows.count_if(director, 'o.`ownership_id`')} AS `directors`, "
        f"sum(CASE WHEN {owner} THEN o.`ownership_percent` END) AS `percent`",
        f"FROM gold_bz_subjects k JOIN {links} o ON o.`business_id` = k.`business_id` "
        f"AND {features.valid('o', 'k.`as_of_date`')} "
        f"LEFT JOIN {places.silver_table('business')} ob ON ob.`business_id` = o.`owner_business_id` "
        f"LEFT JOIN {places.silver_table('country')} co ON co.`country_code` = ob.`registration_country_code`",
    )
    owned = gathered(
        "business_id",
        "count(DISTINCT o.`business_id`) AS `owned`",
        f"FROM gold_bz_subjects k JOIN {links} o ON o.`owner_business_id` = k.`business_id` AND {owner} "
        f"AND {features.valid('o', 'k.`as_of_date`')}",
    )
    siblings = gathered(
        "business_id",
        "count(DISTINCT t.`business_id`) AS `others`",
        f"FROM gold_bz_subjects k JOIN {links} o ON o.`business_id` = k.`business_id` AND {owner} "
        f"AND {features.valid('o', 'k.`as_of_date`')} JOIN {links} t ON t.`owner_customer_id` = o.`owner_customer_id` "
        f"AND t.`role` = 'OWNER' AND t.`business_id` <> k.`business_id` AND {features.valid('t', 'k.`as_of_date`')}",
    )
    return [("gold_bz_owners", owners), ("gold_bz_owned", owned), ("gold_bz_siblings", siblings)]


def business_profile_views(places: Places, build: int) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into business_profile)."""
    firms, parties = places.silver_table("business"), places.silver_table("counterparty")
    subjects = (
        f"SELECT b.`business_id`, m.`month_end` AS `as_of_date` FROM {firms} b "
        "JOIN gold_month_ends m ON b.`incorporation_date` <= m.`month_end`"
    )
    customer = gathered(
        "business_id",
        "max(c.`customer_id`) AS `customer_id`",
        f"FROM gold_bz_subjects k JOIN {places.silver_table('customer')} c ON c.`business_id` = k.`business_id` "
        "AND c.`onboarding_date` <= k.`as_of_date`",
    )
    known = (
        f"FROM gold_bz_subjects k JOIN {parties} x ON x.`business_id` = k.`business_id` "
        "AND x.`first_seen_date` <= k.`as_of_date`"
    )
    records = gathered("business_id", "count(*) AS `records`", known)
    flows = gathered(
        "business_id",
        f"{windows.money_if(windows.OUT)} AS `paid`, {windows.money_if(windows.IN)} AS `got`",
        f"{known} JOIN gold_cpty_act a ON a.`other_counterparty_id` = x.`counterparty_id` "
        f"AND {windows.within(LONGEST_WINDOW)} AND a.`event_date` <= k.`as_of_date` AND {features.usable()}",
    )
    address = gathered(
        "business_id",
        "count(DISTINCT o.`business_id`) AS `others`",
        f"FROM gold_bz_subjects k JOIN {firms} b ON b.`business_id` = k.`business_id` "
        f"JOIN {firms} o ON o.`registered_address_token` = b.`registered_address_token` "
        "AND o.`business_id` <> b.`business_id` AND o.`incorporation_date` <= k.`as_of_date`",
    )
    seller, buyer = "i.`side` = 'SELLER'", "i.`side` = 'BUYER'"
    invoices = gathered(
        "business_id",
        f"{windows.count_if(seller, 'i.`invoice_id`')} AS `sold`, "
        f"{windows.count_if(buyer, 'i.`invoice_id`')} AS `bought`, "
        f"sum(CAST(i.`total_usd` AS {EXACT})) AS `total`",
        "FROM gold_bz_subjects k JOIN gold_invoice_party i ON i.`business_id` = k.`business_id` "
        f"AND i.`issue_date` > date_add(k.`as_of_date`, -{LONGEST_WINDOW}) AND i.`issue_date` <= k.`as_of_date`",
    )
    final = (
        f"SELECT {selected(BUSINESS_CELLS)} FROM gold_bz_subjects s CROSS JOIN gold_start st "
        f"LEFT JOIN {firms} b ON b.`business_id` = s.`business_id` "
        f"LEFT JOIN {places.silver_table('country')} co ON co.`country_code` = b.`registration_country_code` "
        f"LEFT JOIN gold_bz_customer c ON {on('c', 'business_id')} "
        f"LEFT JOIN gold_bz_party cp ON {on('cp', 'business_id')} "
        f"LEFT JOIN gold_bz_flows fl ON {on('fl', 'business_id')} "
        f"LEFT JOIN gold_bz_owners ow ON {on('ow', 'business_id')} "
        f"LEFT JOIN gold_bz_owned sub ON {on('sub', 'business_id')} "
        f"LEFT JOIN gold_bz_siblings sib ON {on('sib', 'business_id')} "
        f"LEFT JOIN gold_bz_address ad ON {on('ad', 'business_id')} "
        "LEFT JOIN gold_bz_window w ON w.`customer_id` = c.`customer_id` AND w.`as_of_date` = s.`as_of_date` "
        f"LEFT JOIN gold_bz_invoices iv ON {on('iv', 'business_id')}"
    )
    steps = [
        *features.shared_views(places, build),
        counterparty_activity(),
        *invoice_views(places),
        ("gold_bz_subjects", subjects),
        ("gold_bz_customer", customer),
        ("gold_bz_party", records),
        ("gold_bz_flows", flows),
        *_ownership_views(places),
        ("gold_bz_address", address),
        ("gold_bz_window", of_build(places, "customer_window", build)),
        ("gold_bz_invoices", invoices),
        ("gold_business_profile_new", final),
    ]
    return steps, "gold_business_profile_new"
