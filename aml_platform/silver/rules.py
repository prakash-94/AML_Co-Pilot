"""The rules a row must pass to enter Silver, as SQL conditions with a plain-language reason.

Each rule has an id, a condition that is true when the row FAILS, and a reason in words. The first
rule a row fails decides its quarantine id, in a fixed order: Bronze status, wrong type, empty
required value, missing exchange rate, a table rule from the design, a conflicting repeat, and then
the links to other tables (a row whose parent is not there yet is waiting, not rejected for good).
The table rules are the CHECK rules of docs/design/model_spec.py, used as they are.
"""

from dataclasses import dataclass

from aml_platform.silver import FX_MAX_AGE_DAYS, WAITING, Places, contract

# A payment with no exchange rate yet waits for it, like a row waiting for its parent: the rate can
# arrive in a later part, and a row rejected for good would never be looked at again (review finding).
NO_RATE = f"{WAITING}:fx_rate"


@dataclass(frozen=True)
class Rule:
    """One way a row can fail: its id, the SQL condition true when it fails, and why."""

    id: str
    when: str
    reason: str


def sql_text(value: str) -> str:
    """Input: any text. Output: it as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def _short(full: str) -> str:
    """Input: 'silver.account'. Output: 'account'."""
    return full.split(".")[1]


def local_rules(unit: contract.Unit) -> list[Rule]:
    """Output: the rules that need only the row itself, in the order they are applied (alias s)."""
    sent = [c for c in unit.columns() if c.how != "derived"]
    rules = [
        Rule(
            "BRONZE_STATUS",
            "s.`_status` <> 'OK'",
            "Bronze marked this row as incomplete or not matching the agreed columns",
        )
    ]
    for col in sent:
        if col.how == "timestamp":
            rules.append(
                Rule(
                    f"TIMESTAMP_NO_ZONE:{col.name}",
                    f"s.`_nozone_{col.name}` = 1",
                    f"{col.name} has a date and time but no time zone, so it cannot be put in UTC",
                )
            )
        if col.how in ("date", "timestamp", "decimal", "int", "bool"):
            rules.append(
                Rule(
                    f"TYPE_CAST:{col.name}",
                    f"s.`_bad_{col.name}` = 1",
                    f"{col.name} is not a valid {col.kind.lower()} value",
                )
            )
    for col in sent:
        if col.by is not None:  # a listed identifier whose type is missing or unknown cannot be protected (D-148)
            rules.append(
                Rule(
                    f"TOKEN_DOMAIN:{col.name}",
                    f"s.`_bad_{col.name}` = 1",
                    f"{col.name}: an identifier is present but its type is missing or unknown, so it cannot be protected",
                )
            )
    rules += [
        Rule(f"REQUIRED:{c.name}", f"s.`{c.name}` IS NULL", f"{c.name} must have a value but is empty")
        for c in sent
        if not c.nullable
    ]
    if unit.feed == "payment_transaction":
        rules.append(
            Rule(
                NO_RATE,
                "s.`amount_usd` IS NULL",
                f"no exchange rate for the currency within {FX_MAX_AGE_DAYS} days before the payment "
                "(looked at again when a rate arrives)",
            )
        )
    rules += [
        Rule(f"REQUIRED:{c.name}", f"s.`{c.name}` IS NULL", f"{c.name} must have a value but is empty")
        for c in unit.columns()
        if c.how == "derived" and not c.nullable and c.name not in ("amount_usd", "fx_rate_date")
    ]
    for part in unit.parts:
        for number, check in enumerate(part.checks, 1):
            rules.append(
                Rule(
                    f"CHECK:{_short(part.full)}:{number}",
                    f"NOT ({check})",
                    f"the row breaks the rule of {_short(part.full)}: {check}",
                )
            )
    rules.append(
        Rule(
            "DUPLICATE_KEY_CONFLICT",
            "s.`_lo` <> s.`_hi`",
            "another row in this load has the same key but different values",
        )
    )
    return rules


def linked_rules(unit: contract.Unit, places: Places) -> tuple[list[str], list[Rule]]:
    """Input: a unit and the places. Output: (joins, rules) for what needs other tables.

    The joins are the table x (the main table, to find a row that already holds this key) and
    l0, l1, ... (the table each link points at).
    """
    main = places.table(unit.main.full)
    on = " AND ".join(f"x.`{k}` = s.`{k}`" for k in unit.main.key)
    joins = [f"LEFT JOIN {main} x ON {on}"]
    rules = [
        Rule(
            "DUPLICATE_KEY_CONFLICT",
            "x.`_record_hash` IS NOT NULL AND x.`_record_hash` <> s.`_record_hash`",
            "a row with this key is already in Silver with different values",
        )
    ]
    for number, link in enumerate(unit.links()):
        joins.append(
            f"LEFT JOIN {places.table(link.target)} l{number} ON l{number}.`{link.key}` = s.`{link.column}`"
        )
        rules.append(
            Rule(
                f"{WAITING}:{link.column}",
                f"s.`{link.column}` IS NOT NULL AND l{number}.`{link.key}` IS NULL",
                f"{link.column} points at a {_short(link.target)} that does not exist (yet)",
            )
        )
    return joins, rules


def case_sql(rules: list[Rule]) -> str:
    """Input: rules. Output: a CASE giving the id of the first rule that fails, or nothing."""
    parts = " ".join(f"WHEN {r.when} THEN {sql_text(r.id)}" for r in rules)
    return f"CASE {parts} END"


def reason_sql(rules: list[Rule], column: str) -> str:
    """Input: rules and the column holding a rule id. Output: a CASE giving the reason in words."""
    parts = " ".join(f"WHEN {sql_text(r.id)} THEN {sql_text(r.reason)}" for r in rules)
    return f"CASE {column} {parts} END"
