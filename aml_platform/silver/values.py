"""Compares every Silver value with its Bronze text (D-104).

The other checks show that rows arrive, trace back, link up and obey the rules. This one shows that
each VALUE is what its Bronze text should become. It works out the expected value again with the
database's own functions, never with Silver's typing or token functions: a check must not repeat the
mistake it is looking for. Personal tokens cannot be worked out without the secret key (which must
never appear inside a statement), so they are checked for matching: empty exactly when the original
is empty, equal originals give equal tokens and different originals give different tokens.
"""

from aml_platform.bronze import contract as bronze_contract
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import one_pass_query
from aml_platform.silver import FX_MAX_AGE_DAYS, Places, contract

# The text fields whose capital letters mean nothing, as in the token function.
LOWER_FIELDS = ("email",)
ADDRESS = "address"  # the field label of the customer's address token
DECIMAL = "DECIMAL(38,18)"  # wide enough that a value rounded by mistake would not compare equal


def clean(ref: str) -> str:
    """Input: the SQL that reads a raw text. Output: it trimmed, with blank meaning missing."""
    return f"nullif(trim({ref}), '')"


def moment(ref: str) -> str:
    """Input: a raw time. Output: SQL for it as a moment in UTC, or nothing when it is not one."""
    return f"try_to_timestamp({clean(ref)})"


def expected(how: str, ref: str) -> str:
    """Input: how a column is filled and the raw text. Output: SQL for the value Silver must hold."""
    if how == "text":
        return clean(ref)
    if how == "code":
        return f"upper({clean(ref)})"
    if how == "date":
        return f"to_date({moment(ref)})"
    if how == "timestamp":
        return moment(ref)
    # try_cast: where Databricks is strict, a text that is not a number must count as a difference,
    # never stop the check with an error.
    if how == "decimal":
        return f"try_cast({clean(ref)} AS {DECIMAL})"
    if how == "int":
        return f"try_cast({clean(ref)} AS INT)"
    if how == "bool":
        return f"CASE lower({clean(ref)}) WHEN 'true' THEN true WHEN 'false' THEN false END"
    raise ValueError(f"no expected value for {how!r}")


def stored(how: str, ref: str) -> str:
    """Input: how a column is filled and the Silver column. Output: it in a comparable form."""
    return f"CAST({ref} AS {DECIMAL})" if how == "decimal" else ref


def differs(wanted: str, found: str) -> str:
    """Output: a condition that is true when two values differ; empty equals only empty."""
    return (
        f"(CASE WHEN ({wanted}) IS NULL AND ({found}) IS NULL THEN 0 "
        f"WHEN ({wanted}) IS NULL OR ({found}) IS NULL THEN 1 "
        f"WHEN ({wanted}) <> ({found}) THEN 1 ELSE 0 END) = 1"
    )


def address_text() -> str:
    """Output: SQL for the text a customer's address token is made from, read from Bronze (alias b)."""
    street, postal = clean("b.`street_address`"), clean("b.`postal_code`")
    return f"nullif(concat_ws('|', {street}, {postal}), '')"


def original(col: contract.Col) -> str:
    """Input: a token column. Output: SQL for the cleaned original its token is made from."""
    if col.how == "derived":  # the address
        return address_text()
    found = clean(f"b.`{col.raw}`")
    return f"lower({found})" if col.raw in LOWER_FIELDS else found


def is_token(col: contract.Col) -> bool:
    """Output: whether a column holds a token."""
    return col.how == "token" or col.name == "address_token"


def bronze_rows(places: Places, feed: str) -> str:
    """Output: the feed's Bronze rows, one for each distinct row, file and batch."""
    columns = ", ".join(f"`{c}`" for c in bronze_contract.feeds(places.data_model)[feed])
    return (
        f"(SELECT DISTINCT `record_hash`, `source_file`, `batch_id`, {columns} "
        f"FROM {places.bronze_table(feed)})"
    )


def source(places: Places, feed: str, part: contract.Part) -> str:
    """Output: each Silver row (s) beside the Bronze row it names (b)."""
    return (
        f"{places.table(part.full)} s LEFT JOIN {bronze_rows(places, feed)} b "
        "ON b.`record_hash` = s.`_record_hash` AND b.`source_file` = s.`_source_file` "
        "AND b.`batch_id` = s.`_batch_id`"
    )


def rate_join(places: Places) -> str:
    """Output: a join giving, for each payment (alias d), the exchange rate day it should have used."""
    day = f"to_date({moment('p.`event_ts`')})"
    rates = places.table("silver.fx_rate")
    return (
        f"LEFT JOIN (SELECT p.`record_hash` AS h, max(f.`rate_date`) AS `day` "
        f"FROM {places.bronze_table('payment_transaction')} p JOIN {rates} f "
        f"ON f.`from_currency` = upper({clean('p.`currency_code`')}) AND f.`to_currency` = 'USD' "
        f"AND f.`rate_date` <= {day} AND f.`rate_date` >= date_add({day}, -{FX_MAX_AGE_DAYS}) "
        f"GROUP BY p.`record_hash`) d ON d.h = s.`_record_hash` "
        f"LEFT JOIN {rates} r ON r.`from_currency` = upper({clean('b.`currency_code`')}) "
        "AND r.`to_currency` = 'USD' AND r.`rate_date` = d.`day`"
    )


def derived_condition(feed: str, col: contract.Col) -> str:
    """Input: a worked-out column. Output: a condition true when its value is wrong."""
    found = f"s.`{col.name}`"
    if col.name in ("event_date", "session_date"):
        raw = "event_ts" if col.name == "event_date" else "session_ts"
        return differs(f"to_date({moment(f'b.`{raw}`')})", found)
    if col.name == "is_current":
        return differs(f"{clean('b.`valid_to`')} IS NULL", found)
    if col.name == "case_origin":
        return differs(f"'{contract.CASE_ORIGIN}'", found)
    if col.name == "fx_rate_date":
        return differs("d.`day`", found)
    if col.name == "amount_usd":
        amount = f"try_cast({clean('b.`amount`')} AS DECIMAL(18,2))"
        wanted = f"CAST(round({amount} * r.`rate`, 2) AS {DECIMAL})"
        return differs(wanted, f"CAST({found} AS {DECIMAL})")
    raise ValueError(f"no expected value for the worked-out column {feed}.{col.name}")


def conditions(feed: str, part: contract.Part) -> list[tuple[str, str]]:
    """Output: (rule id, condition true when wrong) for every column of one table that has a source."""
    found = [("row_has_its_bronze_row", "b.`record_hash` IS NULL")]
    for col in part.columns:
        if is_token(col):
            empty = f"({original(col)} IS NULL) <> (s.`{col.name}` IS NULL)"
            found.append((f"empty_matches:{col.name}", empty))
        elif col.how == "derived":
            found.append((f"value:{col.name}", derived_condition(feed, col)))
        else:
            wanted = expected(col.how, f"b.`{col.raw}`")
            found.append((f"value:{col.name}", differs(wanted, stored(col.how, f"s.`{col.name}`"))))
    return found


def table_values(run_sql, places: Places, feed: str, part: contract.Part) -> list[Result]:
    """Output: for one table, how many rows hold a wrong value in each column, in one question."""
    rows = source(places, feed, part)
    if part.full == "silver.payment_transaction":
        rows = f"{rows} {rate_join(places)}"
    query, ids = one_pass_query(rows, conditions(feed, part))
    found = run_sql(query)[0]
    return [
        Result(part.full, rule, int(found["rows_checked"]), int(found[f"r{n}"]))
        for n, rule in enumerate(ids)
    ]


def token_fields(feeds: tuple | None = None, data_model: str = "DM1") -> dict[str, list[tuple]]:
    """Output: field label -> every (feed, table, column, condition) holding a token made from that field.

    The condition is empty, except for a listed identifier: it is filed under the domain of each of its types
    (national_id, registration_identifier), so that its tokens are checked together with the customers' and
    the companies' tokens of the same domain (D-148).
    """
    found: dict[str, list] = {}
    for unit in contract.units(data_model):
        if feeds is not None and unit.feed not in feeds:
            continue
        for part in unit.parts:
            for col in part.columns:
                if not is_token(col):
                    continue
                if col.by is not None:
                    type_column, domains = col.by
                    for kind, domain in domains:
                        found.setdefault(domain, []).append((unit.feed, part, col, f"s.`{type_column}` = '{kind}'"))
                else:
                    label = ADDRESS if col.how == "derived" else col.raw
                    found.setdefault(label, []).append((unit.feed, part, col, None))
    return found


def mapping_query(pairs: str) -> str:
    """Input: a query giving (v original, t token) pairs. Output: how many pairs, and how many
    originals with two tokens plus tokens with two originals.
    """
    two_tokens = f"SELECT v FROM ({pairs}) a GROUP BY v HAVING count(DISTINCT t) > 1"
    two_originals = f"SELECT t FROM ({pairs}) b GROUP BY t HAVING count(DISTINCT v) > 1"
    return (
        f"SELECT (SELECT count(*) FROM ({pairs}) n) AS pairs, "
        f"(SELECT count(*) FROM ({two_tokens}) x) + (SELECT count(*) FROM ({two_originals}) y) AS clashes"
    )


def token_mapping(run_sql, places: Places, feeds: tuple | None = None) -> list[Result]:
    """Output: for each protected field, across every table using it, tokens that do not match one to one."""
    results = []
    for label, uses in token_fields(feeds, places.data_model).items():
        pairs = " UNION ALL ".join(
            f"SELECT {original(col)} AS v, s.`{col.name}` AS t FROM {source(places, feed, part)} "
            f"WHERE s.`{col.name}` IS NOT NULL" + (f" AND {where}" if where else "")
            for feed, part, col, where in uses
        )
        found = run_sql(mapping_query(pairs))[0]
        checked = int(found["pairs"])
        results.append(
            Result("silver.tokens", f"token_mapping:{label}", checked, min(int(found["clashes"]), checked))
        )
    return results


def run(run_sql, places: Places, feeds: tuple | None = None) -> list[Result]:
    """Input: a SQL runner, the places and optionally which feeds. Output: every value check's result."""
    results = []
    for unit in contract.units(places.data_model):
        if feeds is not None and unit.feed not in feeds:
            continue
        for part in unit.parts:
            results += table_values(run_sql, places, unit.feed, part)
    return results + token_mapping(run_sql, places, feeds)


def rows_compared(results: list[Result]) -> int:
    """Output: the Silver rows that were looked at value by value."""
    return sum(r.rows_checked for r in results if r.rule_id == "row_has_its_bronze_row")


# ── a proof, on made-up values, that the comparison counts exactly what is wrong ──
# (how, raw text, SQL for the Silver value, whether it is wrong)
PROOF = (
    ("text", "'  a '", "'a'", 0),
    ("text", "'a'", "'b'", 1),
    ("text", "''", "CAST(NULL AS STRING)", 0),
    ("text", "'a'", "CAST(NULL AS STRING)", 1),
    ("code", "' usd '", "'USD'", 0),
    ("code", "'usd'", "'GBP'", 1),
    ("date", "'2026-06-18'", "to_date('2026-06-18')", 0),
    ("date", "'2026-06-18'", "to_date('2026-06-19')", 1),
    ("timestamp", "'2026-06-18T08:00:00+02:00'", "try_to_timestamp('2026-06-18T06:00:00Z')", 0),
    ("timestamp", "'2026-06-18T06:00:00Z'", "try_to_timestamp('2026-06-18T07:00:00Z')", 1),
    ("decimal", "'12.50'", "CAST('12.5' AS DECIMAL(18,2))", 0),
    ("decimal", "'12.505'", "CAST('12.51' AS DECIMAL(18,2))", 1),
    ("int", "'7'", "7", 0),
    ("int", "'7'", "8", 1),
    ("bool", "'TRUE'", "true", 0),
    ("bool", "'false'", "true", 1),
)
# (original, token): 'a' has two tokens, and 't3' stands for two originals: two clashes.
PROOF_PAIRS = (("a", "t1"), ("a", "t2"), ("b", "t3"), ("c", "t3"), ("d", "t4"), ("d", "t4"))
PROOF_CLASHES = 2


def proof(run_sql) -> dict:
    """Input: a SQL runner. Output: {"ok", "expected", "found"}. Nothing is saved.

    ok only when, for every kind of value, exactly the planted wrong values are counted, and the
    token pairs show exactly the planted clashes.
    """
    wanted, found = {}, {}
    for number, (how, raw, silver, wrong) in enumerate(PROOF):
        key = f"{number}:{how}"
        row = run_sql(
            f"SELECT CASE WHEN {differs(expected(how, 'p.`raw`'), stored(how, 'p.`got`'))} "
            f"THEN 1 ELSE 0 END AS wrong FROM (SELECT {raw} AS `raw`, {silver} AS `got`) p"
        )[0]
        wanted[key], found[key] = wrong, int(row["wrong"])
    pairs = " UNION ALL ".join(f"SELECT '{v}' AS v, '{t}' AS t" for v, t in PROOF_PAIRS)
    wanted["tokens"] = PROOF_CLASHES
    found["tokens"] = int(run_sql(mapping_query(pairs))[0]["clashes"])
    return {"ok": found == wanted, "expected": wanted, "found": found}
