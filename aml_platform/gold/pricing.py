"""Dollar values and reference prices of invoices, with nothing guessed (D-160).

Rules fixed by the owner for every feature that reads invoices from Gold F2 on:
 * An invoice in dollars has the rate 1. It never needs a row in the exchange-rate table.
 * An invoice in another currency needs the exchange rate of its own issue date. If that row is missing the invoice is
   marked `fx_missing` and has no dollar value: the evidence is incomplete, never zero and never a nearby date's rate.
 * A reference price counts only if its range started by the day the evidence is judged AND covers the invoice's issue
   date. A range that starts later is a future price and is never used. If no range qualifies the invoice is marked
   `price_missing`; today's price is never substituted.

Gold F1 (frozen) still joins rates by exact date for every currency and reads the undated reference range of
`commodity`; those F1 values are not changed (C-070, D-160). These helpers only build SQL; no table is read here.
"""


def invoices_in_dollars(invoices: str, rates: str) -> str:
    """Input: the names of the invoice table and the exchange-rate table. Output: a query giving each invoice with
    `rate_used`, `total_usd`, `unit_usd` and `fx_missing` (1 when a needed rate is absent, so the values are empty).
    """
    return (
        "SELECT i.`invoice_id`, i.`issue_date`, i.`hs_code`, i.`currency_code`, "
        "CASE WHEN i.`currency_code` = 'USD' THEN 1.0 ELSE CAST(r.`rate` AS DOUBLE) END AS `rate_used`, "
        "CASE WHEN i.`currency_code` = 'USD' THEN CAST(i.`total_amount` AS DOUBLE) "
        "ELSE CAST(i.`total_amount` AS DOUBLE) * CAST(r.`rate` AS DOUBLE) END AS `total_usd`, "
        "CASE WHEN i.`currency_code` = 'USD' THEN CAST(i.`unit_price` AS DOUBLE) "
        "ELSE CAST(i.`unit_price` AS DOUBLE) * CAST(r.`rate` AS DOUBLE) END AS `unit_usd`, "
        "CASE WHEN i.`currency_code` <> 'USD' AND r.`rate` IS NULL THEN 1 ELSE 0 END AS `fx_missing` "
        f"FROM {invoices} i LEFT JOIN {rates} r ON i.`currency_code` <> 'USD' AND r.`rate_date` = i.`issue_date` "
        "AND r.`from_currency` = i.`currency_code` AND r.`to_currency` = 'USD'"
    )


def reference_prices(invoices: str, history: str, day: str) -> str:
    """Input: the invoice table, the dated price-range table and the day the evidence is judged (yyyy-mm-dd). Output: a
    query giving each invoice issued by that day with the range in force on its issue date as the bank knew it on the
    day (`price_low`, `price_typical`, `price_high`, `price_currency`) and `price_missing` (1 when none qualifies).
    """
    return (
        "SELECT i.`invoice_id`, i.`issue_date`, h.`price_low`, h.`price_typical`, h.`price_high`, "
        "h.`currency_code` AS `price_currency`, "
        "CASE WHEN h.`price_typical` IS NULL THEN 1 ELSE 0 END AS `price_missing` "
        f"FROM {invoices} i LEFT JOIN {history} h ON h.`hs_code` = i.`hs_code` AND h.`effective_from` <= i.`issue_date` "
        f"AND h.`effective_from` <= '{day}' AND (h.`effective_to` IS NULL OR h.`effective_to` >= i.`issue_date`) "
        f"WHERE i.`issue_date` <= '{day}'"
    )
