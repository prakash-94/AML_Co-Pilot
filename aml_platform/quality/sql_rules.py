"""The table rules of the approved model as SQL: required values, unique keys, links and CHECK rules.

Each query returns the NUMBER of failing rows. The same text runs in SQLite on this computer and in
Spark SQL in Databricks (D-067), so names are quoted with backticks: Spark reads double quotes as text.
"""


def table_name(full: str) -> str:
    """Input: 'schema.name'. Output: the name of the loaded table or temporary view."""
    return full.replace(".", "_")


def table_rule_queries(full: str, table: dict, tables: dict[str, dict]) -> list[tuple[str, str]]:
    """Input: one table of the model and all tables being checked. Output: (rule id, failing-row count query)."""
    name, queries = table_name(full), []
    for column in table["columns"]:
        if not column["nullable"]:
            queries.append(
                (
                    f"required:{column['name']}",
                    f"SELECT count(*) FROM {name} WHERE `{column['name']}` IS NULL",
                )
            )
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
    for number, rule in enumerate(table["checks"], 1):
        # Like Delta, a row passes only when the rule is TRUE (an unknown result also fails).
        queries.append(
            (
                f"check:{number}",
                f"SELECT count(*) FROM {name} WHERE NOT coalesce(({rule}), false)",
            )
        )
    return queries
