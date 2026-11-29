"""What the approved data model says about each raw feed: its columns, required values, id and links.

All of it is worked out from docs/design/model_spec.py, so it is written down only once. The model
describes these for the future Silver tables; here they are translated back to the raw column names.
"""

from functools import lru_cache

from aml_platform import model


def feeds() -> dict[str, list[str]]:
    """Output: feed -> its raw columns, in order."""
    return model.feed_columns()


def raw_name(full: str, column: str) -> str:
    """Input: a Silver table and one of its columns. Output: the column's name in the raw file."""
    spec = model.spec()
    return spec.RAW_NAMES_BY_TABLE.get((full, column), spec.RAW_NAMES.get(column, column))


def _sent_columns(full: str, table: dict) -> list[dict]:
    """Output: the table's columns that a source file really sends (not the ones Silver works out)."""
    derived = model.spec().DERIVED_COLUMNS.get(full, set())
    return [c for c in table["columns"] if c["name"] not in derived]


def _source_tables() -> dict[str, dict]:
    """Output: the Silver tables that are filled from a feed."""
    return {full: t for full, t in model.tables().items() if t["source_feed"]}


@lru_cache(maxsize=1)
def required() -> dict[str, list[str]]:
    """Output: feed -> the raw columns that must hold a value."""
    found = {feed: set() for feed in feeds()}
    for full, table in _source_tables().items():
        found[table["source_feed"]].update(
            raw_name(full, c["name"]) for c in _sent_columns(full, table) if not c["nullable"]
        )
    return {feed: [c for c in feeds()[feed] if c in found[feed]] for feed in feeds()}


@lru_cache(maxsize=1)
def keys() -> dict[str, list[str]]:
    """Output: feed -> the raw columns that together identify one source row."""
    found = {}
    for full, table in _source_tables().items():
        # A feed filling two tables (an open one and a restricted one) has the same id in both.
        found.setdefault(
            table["source_feed"],
            [raw_name(full, c["name"]) for c in table["columns"] if c["pk"]],
        )
    return found


@lru_cache(maxsize=1)
def links() -> list[tuple[str, str, str, str]]:
    """Output: (feed, column, target feed, target column) for each link between two feeds."""
    tables, found = _source_tables(), []
    for full, table in tables.items():
        for column in _sent_columns(full, table):
            if not column["fk"]:
                continue
            target, key = column["fk"].rsplit(".", 1)
            if target not in tables:
                continue
            link = (
                table["source_feed"],
                raw_name(full, column["name"]),
                tables[target]["source_feed"],
                raw_name(target, key),
            )
            # A restricted table points back at its own feed's row: that cannot be broken.
            if (link[0], link[1]) != (link[2], link[3]) and link not in found:
                found.append(link)
    return found
