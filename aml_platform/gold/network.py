"""network_edge_daily: one link between two things on one day, for following money and people.

PAYMENT links are dated by the day the bank recorded the payment. SHARED_DEVICE links appear on the
later session of two customers who used one device within SHARED_WINDOW_DAYS. SHARED_ADDRESS has no
history (only today's address exists), so it is dated when the later of the two joined. OWNERSHIP is
dated when it began. No token is copied: addresses are compared, never stored.
"""

from aml_platform.gold import SHARED_WINDOW_DAYS, Places

COLUMNS = (
    "edge_date",
    "edge_type",
    "source_node_type",
    "source_node_id",
    "target_node_type",
    "target_node_id",
    "event_count",
    "total_amount_usd",
)


def _edge(day: str, kind: str, source: tuple, target: tuple, count: str, amount: str) -> str:
    """Input: the SQL of each part of a link. Output: the SELECT list in the table's column order."""
    values = (day, f"'{kind}'", source[0], source[1], target[0], target[1], count, amount)
    return ", ".join(f"{value} AS `{name}`" for name, value in zip(COLUMNS, values))


def _grouped(day: str, source: tuple, target: tuple) -> str:
    """Output: the GROUP BY of a link: everything but its totals."""
    return ", ".join([day, source[0], source[1], target[0], target[1]])


def payments(places: Places) -> str:
    """Output: money moving from one party to another (both sides known)."""
    pay = places.silver_table("payment_transaction")
    side = lambda mine: (
        f"CASE WHEN `{mine}_account_id` IS NOT NULL THEN 'ACCOUNT' ELSE 'COUNTERPARTY' END",
        f"coalesce(`{mine}_account_id`, `{mine}_counterparty_id`)",
    )
    source, target, day = side("originator"), side("beneficiary"), "to_date(`posted_ts`)"
    present = " AND ".join(f"{part[1]} IS NOT NULL" for part in (source, target))
    return (
        f"SELECT {_edge(day, 'PAYMENT', source, target, 'count(*)', 'CAST(sum(`amount_usd`) AS DECIMAL(18,2))')} "
        f"FROM {pay} WHERE `posted_ts` IS NOT NULL AND `transaction_status` <> 'REJECTED' "
        f"AND `reversal_of_transaction_id` IS NULL AND {present} "
        f"GROUP BY {day}, {source[0]}, {source[1]}, {target[0]}, {target[1]}"
    )


def shared_devices(places: Places) -> str:
    """Output: one customer using a device another used within the window, on the later day."""
    sessions = places.silver_table("digital_session")
    source = ("'CUSTOMER'", "s.`customer_id`")
    target = ("'CUSTOMER'", "o.`customer_id`")
    return (
        f"SELECT {_edge('s.`session_date`', 'SHARED_DEVICE', source, target, 'count(DISTINCT s.`session_id`)', 'CAST(NULL AS DECIMAL(18,2))')} "
        f"FROM {sessions} s JOIN {sessions} o ON o.`device_id` = s.`device_id` "
        "AND o.`customer_id` <> s.`customer_id` AND o.`session_date` <= s.`session_date` "
        f"AND o.`session_date` > date_add(s.`session_date`, -{SHARED_WINDOW_DAYS}) "
        "GROUP BY s.`session_date`, s.`customer_id`, o.`customer_id`"
    )


def shared_addresses(places: Places) -> str:
    """Output: each pair of customers at one address, once, dated when the later one joined."""
    customers = places.silver_table("customer")
    source = ("'CUSTOMER'", "a.`customer_id`")
    target = ("'CUSTOMER'", "b.`customer_id`")
    day = "greatest(a.`onboarding_date`, b.`onboarding_date`)"
    return (
        f"SELECT {_edge(day, 'SHARED_ADDRESS', source, target, '1', 'CAST(NULL AS DECIMAL(18,2))')} "
        f"FROM {customers} a JOIN {customers} b ON b.`address_token` = a.`address_token` "
        "AND b.`customer_id` > a.`customer_id`"
    )


def ownership(places: Places) -> str:
    """Output: each owner (person or company) linked to the company, from the day it began."""
    owned = places.silver_table("business_ownership")
    source = (
        "CASE WHEN `owner_customer_id` IS NOT NULL THEN 'CUSTOMER' ELSE 'BUSINESS' END",
        "coalesce(`owner_customer_id`, `owner_business_id`)",
    )
    target = ("'BUSINESS'", "`business_id`")
    return (
        f"SELECT {_edge('`valid_from`', 'OWNERSHIP', source, target, 'count(*)', 'CAST(NULL AS DECIMAL(18,2))')} "
        f"FROM {owned} GROUP BY `valid_from`, {source[0]}, {source[1]}, `business_id`"
    )


def wallet_transfers(places: Places) -> str:
    """Output: crypto moving from one wallet to another."""
    events = places.silver_table("crypto_event")
    source = ("'WALLET'", "`from_wallet_id`")
    target = ("'WALLET'", "`to_wallet_id`")
    return (
        f"SELECT {_edge('`event_date`', 'WALLET_TRANSFER', source, target, 'count(*)', 'CAST(sum(`value_usd`) AS DECIMAL(18,2))')} "
        f"FROM {events} WHERE `event_type` = 'TRANSFER' AND `from_wallet_id` IS NOT NULL "
        "AND `to_wallet_id` IS NOT NULL GROUP BY `event_date`, `from_wallet_id`, `to_wallet_id`"
    )


def views(places: Places) -> tuple[list[tuple[str, str]], str]:
    """Output: ((view name, query), the view whose rows go into network_edge_daily)."""
    parts = (payments, shared_devices, shared_addresses, ownership, wallet_transfers)
    query = " UNION ALL ".join(part(places) for part in parts)
    return [("gold_network_new", query)], "gold_network_new"
