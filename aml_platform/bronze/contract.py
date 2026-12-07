"""What the approved data model says about each raw feed: its columns, required values, id and links.

All of it is worked out from docs/design/model_spec.py, so it is written down only once. The model
describes these for the future Silver tables; here they are translated back to the raw column names.

Every function takes the data model (DM1, the frozen original, by default; DM2 for the c6 profile). DM2 only
adds optional columns and the feeds of its new tables (D-144).
"""

from functools import lru_cache

from aml_platform import model


def feeds(data_model: str = model.DEFAULT_VERSION) -> dict[str, list[str]]:
    """Input: the data model. Output: feed -> its raw columns, in order."""
    return model.feed_columns(data_model)


def raw_name(full: str, column: str, data_model: str = model.DEFAULT_VERSION) -> str:
    """Input: a Silver table, one of its columns and the data model. Output: the column's name in the raw file."""
    spec = model.spec()
    names = spec.RAW_NAMES if data_model == model.DEFAULT_VERSION else {**spec.RAW_NAMES, **spec.RAW_NAMES_DM2}
    return spec.RAW_NAMES_BY_TABLE.get((full, column), names.get(column, column))


def _sent_columns(full: str, table: dict) -> list[dict]:
    """Output: the table's columns that a source file really sends (not the ones Silver works out)."""
    derived = model.spec().DERIVED_COLUMNS.get(full, set())
    return [c for c in table["columns"] if c["name"] not in derived]


def _source_tables(data_model: str) -> dict[str, dict]:
    """Input: the data model. Output: the Silver tables that are filled from a feed."""
    return {full: t for full, t in model.tables(data_model).items() if t["source_feed"]}


@lru_cache(maxsize=2)
def required(data_model: str = model.DEFAULT_VERSION) -> dict[str, list[str]]:
    """Input: the data model. Output: feed -> the raw columns that must hold a value."""
    found = {feed: set() for feed in feeds(data_model)}
    for full, table in _source_tables(data_model).items():
        found[table["source_feed"]].update(
            raw_name(full, c["name"], data_model) for c in _sent_columns(full, table) if not c["nullable"]
        )
    return {feed: [c for c in feeds(data_model)[feed] if c in found[feed]] for feed in feeds(data_model)}


@lru_cache(maxsize=2)
def keys(data_model: str = model.DEFAULT_VERSION) -> dict[str, list[str]]:
    """Input: the data model. Output: feed -> the raw columns that together identify one source row."""
    found = {}
    for full, table in _source_tables(data_model).items():
        # A feed filling two tables (an open one and a restricted one) has the same id in both.
        found.setdefault(
            table["source_feed"],
            [raw_name(full, c["name"], data_model) for c in table["columns"] if c["pk"]],
        )
    return found


@lru_cache(maxsize=2)
def links(data_model: str = model.DEFAULT_VERSION) -> list[tuple[str, str, str, str]]:
    """Input: the data model. Output: (feed, column, target feed, target column) for each link between two feeds."""
    tables, found = _source_tables(data_model), []
    for full, table in tables.items():
        for column in _sent_columns(full, table):
            if not column["fk"]:
                continue
            target, key = column["fk"].rsplit(".", 1)
            if target not in tables:
                continue
            link = (
                table["source_feed"],
                raw_name(full, column["name"], data_model),
                tables[target]["source_feed"],
                raw_name(target, key, data_model),
            )
            # A restricted table points back at its own feed's row: that cannot be broken.
            if (link[0], link[1]) != (link[2], link[3]) and link not in found:
                found.append(link)
    return found
