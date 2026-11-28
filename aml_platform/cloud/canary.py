"""Proof that the checks can FAIL where they run: a few deliberately bad rows (D-077).

A check that never fails looks the same as a check that cannot fail. Before judging real data, the
same query builders judge four made-up rows with known faults, and must count each fault exactly.
These rows exist only as temporary views: nothing is saved, and they are not part of any dataset.
"""

from aml_platform.cloud import spark_checks
from aml_platform.cloud.objects import first_value
from aml_platform.quality.sql_rules import one_pass_query, row_conditions, set_rule_queries

PARENT, CHILD = "canary.parent", "canary.child"
COLUMNS = ("id", "code", "parent_id", "amount")
AMOUNT_TYPE = "DECIMAL(18,2)"
# Row 1 is good. Row 2 repeats row 1's id and code and links to a parent that does not exist.
# Row 3 has no id and an amount below zero. Row 4 has an amount that is not a number.
ROWS = (
    ("a", "x", "p1", "5.00"),
    ("a", "x", "nobody", "7.00"),
    (None, "y", "p1", "-1.00"),
    ("d", "z", None, "abc"),
)
# Rule id -> the number of rows each check must report as failing.
EXPECTED = {
    "valid_types": 1,
    "required:id": 1,
    "check:1": 2,  # the amount below zero, and the amount that became blank
    "primary_key:id": 1,
    "unique:code": 1,
    "foreign_key:parent_id": 1,
}


def _column(name: str, **settings) -> dict:
    """Output: one column description in the shape of the data model."""
    return {
        "name": name,
        "type": "STRING",
        "nullable": True,
        "pk": False,
        "unique": False,
        "fk": None,
        **settings,
    }


def tables() -> dict[str, dict]:
    """Output: the two made-up tables, described like tables of the model."""
    return {
        PARENT: {
            "columns": [_column("parent_id", nullable=False, pk=True)],
            "unique": [],
            "checks": [],
        },
        CHILD: {
            "columns": [
                _column("id", nullable=False, pk=True),
                _column("code", unique=True),
                _column("parent_id", fk=f"{PARENT}.parent_id"),
                _column("amount", type=AMOUNT_TYPE),
            ],
            "unique": [],
            "checks": ["amount > 0"],
        },
    }


def _text(value: str | None) -> str:
    """Output: a value as a SQL text literal. Only the fixed values of this file are passed in."""
    return "CAST(NULL AS STRING)" if value is None else f"'{value}'"


def view_statements() -> list[str]:
    """Output: the statements that create the made-up tables as temporary views."""
    rows = " UNION ALL ".join(
        "SELECT " + ", ".join(f"{_text(v)} AS `{c}`" for c, v in zip(COLUMNS, row)) for row in ROWS
    )
    typed = ", ".join(
        f"try_cast(r.`{c}` AS {AMOUNT_TYPE}) AS `{c}`" if c == "amount" else f"r.`{c}` AS `{c}`"
        for c in COLUMNS
    )
    wrong = spark_checks.value_is_wrong("r.`amount`", AMOUNT_TYPE)
    child = (
        f"CREATE OR REPLACE TEMP VIEW canary_child AS SELECT {typed}, "
        f"coalesce(({wrong}), true) AS `{spark_checks.INVALID}` FROM aml_canary_rows r"
    )
    return [
        "CREATE OR REPLACE TEMP VIEW canary_parent AS SELECT 'p1' AS `parent_id`",
        f"CREATE OR REPLACE TEMP VIEW aml_canary_rows AS {rows}",
        child,
    ]


def rule_queries() -> tuple[tuple[str, list[str]], list[tuple[str, str]]]:
    """Output: the one-pass query of the made-up table, and its queries for unique ids and links."""
    child = tables()[CHILD]
    conditions = [("valid_types", f"`{spark_checks.INVALID}`"), *row_conditions(child)]
    return one_pass_query("canary_child", conditions), set_rule_queries(CHILD, child, tables())


def self_test(run_sql) -> dict:
    """Input: a SQL runner. Output: {"ok": bool, "expected": {...}, "found": {...}}.

    ok is True only when every kind of check counted exactly the planted faults.
    """
    for statement in view_statements():
        run_sql(statement)
    (query, rule_ids), others = rule_queries()
    row = run_sql(query)[0]
    found = {rule_id: int(row[f"r{number}"]) for number, rule_id in enumerate(rule_ids)}
    found.update({rule_id: int(first_value(run_sql(q))) for rule_id, q in others})
    return {"ok": found == EXPECTED, "expected": EXPECTED, "found": found}
