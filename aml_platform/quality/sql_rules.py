"""The table rules of the approved model as SQL: required values, unique keys, links and CHECK rules.

The same CONDITIONS run in SQLite on this computer and in Spark SQL in Databricks (D-067), so names
are quoted with backticks: Spark reads double quotes as text. The two ask in different ways: this
computer sends one query per rule; Databricks answers every row-by-row rule of a table in one pass
(D-077), because there each question costs time. Both forms also run in SQLite, in the tests.
"""


def table_name(full: str) -> str:
    """Input: 'schema.name'. Output: the name of the loaded table or temporary view."""
    return full.replace(".", "_")


def row_conditions(table: dict) -> list[tuple[str, str]]:
    """Input: one table of the model. Output: (rule id, condition that is true for a FAILING row).

    These rules look at one row at a time: required values, then CHECK rules.
    """
    required = [
        (f"required:{column['name']}", f"`{column['name']}` IS NULL")
        for column in table["columns"]
        if not column["nullable"]
    ]
    # Like Delta, a row passes only when the rule is TRUE (an unknown result also fails).
    checks = [
        (f"check:{number}", f"NOT coalesce(({rule}), false)")
        for number, rule in enumerate(table["checks"], 1)
    ]
    return required + checks


def set_rule_queries(full: str, table: dict, tables: dict[str, dict]) -> list[tuple[str, str]]:
    """Input: a table and all tables being checked. Output: (rule id, failing-row count query).

    These rules compare rows with other rows: unique keys and links. They must see all the data.
    """
    name, queries = table_name(full), []
    keys = [[c["name"] for c in table["columns"] if c["pk"]]]
    uniques = [[c["name"]] for c in table["columns"] if c["unique"]] + table["unique"]
    for kind, groups in (("primary_key", keys), ("unique", uniques)):
        for columns in groups:
            listed = ", ".join(f"`{c}`" for c in columns)
            present = " AND ".join(f"`{c}` IS NOT NULL" for c in columns)
            repeated = (
                f"SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) AS n FROM {name} WHERE {present} "
                f"GROUP BY {listed} HAVING count(*) > 1) AS repeated"
            )
            queries.append((f"{kind}:{'+'.join(columns)}", repeated))
    for column in table["columns"]:
        if not column["fk"]:
            continue
        target, key = column["fk"].rsplit(".", 1)
        if target in tables:
            orphans = (
                f"SELECT count(*) FROM {name} a WHERE a.`{column['name']}` IS NOT NULL AND NOT EXISTS "
                f"(SELECT 1 FROM {table_name(target)} b WHERE b.`{key}` = a.`{column['name']}`)"
            )
            queries.append((f"foreign_key:{column['name']}", orphans))
    return queries


def table_rule_queries(full: str, table: dict, tables: dict[str, dict]) -> list[tuple[str, str]]:
    """Input: one table of the model and all tables being checked. Output: (rule id, failing-row count query)."""
    one_by_one = {
        rule_id: f"SELECT count(*) FROM {table_name(full)} WHERE {condition}"
        for rule_id, condition in row_conditions(table)
    }
    return [
        *((i, q) for i, q in one_by_one.items() if i.startswith("required:")),
        *set_rule_queries(full, table, tables),
        *((i, q) for i, q in one_by_one.items() if i.startswith("check:")),
    ]


def one_pass_query(
    source: str,
    conditions: list[tuple[str, str]],
    where: str | None = None,
) -> tuple[str, list[str]]:
    """Input: a table or view, (rule id, failing condition) pairs and optionally which rows to judge.

    Output: one query answering them all, and the rule ids in the order of its columns r0, r1, ...
    The first column, rows_checked, is the number of rows judged.
    """
    counted = [
        f"coalesce(sum(CASE WHEN {condition} THEN 1 ELSE 0 END), 0) AS r{number}"
        for number, (_, condition) in enumerate(conditions)
    ]
    query = f"SELECT {', '.join(['count(*) AS rows_checked', *counted])} FROM {source}"
    if where:
        query += f" WHERE {where}"
    return query, [rule_id for rule_id, _ in conditions]
