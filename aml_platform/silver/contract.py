"""What the approved data model says about each Silver table, worked out once from model_spec.py.

A "unit" is one Bronze feed and the Silver tables filled from it: usually one, but customers and
counterparties also fill a restricted table that holds the personal details. A unit is read,
judged and written as one, so a row is either in all of its tables or in none of them.
"""

import re
from dataclasses import dataclass
from functools import lru_cache, partial

from aml_platform import model
from aml_platform.bronze import contract as bronze_contract

# Text columns that hold a country or currency code are trimmed and upper-cased; other text only trimmed.
CODE_COLUMN = re.compile(r"(^|_)country_code$|currency_code$|^from_currency$|^to_currency$")
DECIMAL = re.compile(r"DECIMAL\((\d+),(\d+)\)")
# What a Silver column holds that the source does not send, by table: it is worked out (D-098).
CASE_ORIGIN = "SYNTHETIC_HISTORY"
# A listed identifier is protected in the token domain of its TYPE (D-148): a national identity number on the list gets
# exactly the token of the same number on a customer (domain "national_id"), and a company registration number exactly
# the token of the same number on a company (domain "registration_identifier"), while the two kinds never share a domain.
# (table, column) -> (the raw column holding the type, the token domain of each type). An unknown or missing type gives no
# token, and the table's own CHECK rules then send the row to the quarantine.
TYPED_TOKENS = {
    ("silver.watchlist_entry", "identifier_token"): (
        "identifier_type",
        (("NATIONAL_ID", "national_id"), ("COMPANY_REGISTRATION", "registration_identifier")),
    ),
}


@dataclass(frozen=True)
class Col:
    """One Silver column. how: text, code, date, timestamp, decimal, int, bool, token or derived."""

    name: str
    kind: str
    nullable: bool
    how: str
    raw: str | None  # the raw column that fills it; None when Silver works it out
    pk: bool = False
    by: tuple | None = None  # for a token whose domain depends on a type column: see TYPED_TOKENS


@dataclass(frozen=True)
class Link:
    """A column that must point at a row of another table (or of its own table)."""

    column: str
    target: str  # the model table, such as 'silver.account'
    key: str


@dataclass(frozen=True)
class Part:
    """One Silver table of a unit."""

    full: str
    columns: tuple[Col, ...]
    checks: tuple[str, ...]
    key: tuple[str, ...]
    links: tuple[Link, ...]
    restricted: bool


@dataclass(frozen=True)
class Unit:
    """One feed with its Silver tables. The first table is the main one."""

    feed: str
    parts: tuple[Part, ...]

    @property
    def main(self) -> Part:
        """Output: the main table, the one the rest of the platform reads."""
        return self.parts[0]

    @property
    def self_linked(self) -> bool:
        """Output: whether a row can point at another row of the same table."""
        return any(link.target == self.main.full for link in self.main.links)

    def columns(self) -> list[Col]:
        """Output: every column of every table of the unit, each name once."""
        seen: dict[str, Col] = {}
        for part in self.parts:
            for col in part.columns:
                seen.setdefault(col.name, col)
        return list(seen.values())

    def links(self) -> list[Link]:
        """Output: the links to other units' tables, and a row's link to its own table, each once.

        A restricted table points at the main table of its own unit; they are written together, so
        that is not a link to wait for.
        """
        own = {part.full for part in self.parts}
        found: dict[tuple, Link] = {}
        for part in self.parts:
            for link in part.links:
                if link.target in own and part is not self.main:
                    continue
                found.setdefault((link.column, link.target, link.key), link)
        return list(found.values())


def _how(full: str, column: dict, data_model: str = model.DEFAULT_VERSION) -> tuple[str, str | None]:
    """Input: a table, a model column and the data model. Output: (how it is filled, its raw column or None)."""
    spec = model.spec()
    name, kind = column["name"], column["type"]
    if name in spec.DERIVED_COLUMNS.get(full, set()):
        return "derived", None
    raw = bronze_contract.raw_name(full, name, data_model)
    if raw != name:
        return "token", raw
    simple = {"DATE": "date", "TIMESTAMP": "timestamp", "INT": "int", "BOOLEAN": "bool"}
    if kind in simple:
        return simple[kind], raw
    if DECIMAL.fullmatch(kind):
        return "decimal", raw
    return ("code" if CODE_COLUMN.search(name) else "text"), raw


def _part(full: str, table: dict, data_model: str = model.DEFAULT_VERSION) -> Part:
    """Input: a model table and the data model. Output: its description for the pipeline."""
    columns = tuple(
        Col(c["name"], c["type"], c["nullable"], *_how(full, c, data_model), pk=c["pk"], by=TYPED_TOKENS.get((full, c["name"])))
        for c in table["columns"]
    )
    links = tuple(
        Link(c["name"], c["fk"].rsplit(".", 1)[0], c["fk"].rsplit(".", 1)[1])
        for c in table["columns"]
        if c["fk"]
    )
    return Part(
        full,
        columns,
        tuple(table["checks"]),
        tuple(c.name for c in columns if c.pk),
        links,
        bool(table["restricted"]),
    )


def _order(units: dict[str, Unit], data_model: str = model.DEFAULT_VERSION) -> list[str]:
    """Output: the feeds, each after every feed it points at. Raises ValueError on a loop."""
    # DM1 keeps the one-argument lookup (a test replaces it); another data model binds its own.
    feed_of = _feed_of if data_model == model.DEFAULT_VERSION else partial(_feed_of, data_model=data_model)
    needs = {
        feed: {
            target
            for link in unit.links()
            for target in [feed_of(link.target)]
            if target != feed
        }
        for feed, unit in units.items()
    }
    ordered: list[str] = []
    while needs:
        ready = sorted(f for f, wanted in needs.items() if wanted <= set(ordered))
        if not ready:
            raise ValueError(f"the tables point at each other in a loop: {sorted(needs)}")
        for feed in ready:
            ordered.append(feed)
            del needs[feed]
    return ordered


def _feed_of(full: str, data_model: str = model.DEFAULT_VERSION) -> str:
    """Input: a model table and the data model. Output: the feed that fills it."""
    return model.tables(data_model)[full]["source_feed"]


@lru_cache(maxsize=2)
def units(data_model: str = model.DEFAULT_VERSION) -> tuple[Unit, ...]:
    """Input: the data model (DM1, the frozen original, by default). Output: every unit, parents before the units that point at them."""
    found: dict[str, list[Part]] = {}
    for full, table in model.tables(data_model).items():
        if table["source_feed"]:
            found.setdefault(table["source_feed"], []).append(_part(full, table, data_model))
    built = {
        feed: Unit(feed, tuple(sorted(parts, key=lambda p: p.restricted)))
        for feed, parts in found.items()
    }
    return tuple(built[feed] for feed in _order(built, data_model))


def unit(feed: str, data_model: str = model.DEFAULT_VERSION) -> Unit:
    """Input: a feed and the data model. Output: its unit."""
    return next(u for u in units(data_model) if u.feed == feed)


def tables(data_model: str = model.DEFAULT_VERSION) -> list[Part]:
    """Input: the data model. Output: every Silver table that is filled from a feed, in load order."""
    return [part for u in units(data_model) for part in u.parts]


def decimals(data_model: str = model.DEFAULT_VERSION) -> list[tuple[int, int]]:
    """Input: the data model. Output: each (precision, scale) that any Silver column uses."""
    return sorted(
        {
            tuple(map(int, DECIMAL.fullmatch(col.kind).groups()))
            for part in tables(data_model)
            for col in part.columns
            if col.how == "decimal"
        }
    )


def description(full: str, data_model: str = model.DEFAULT_VERSION) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: any model table and the data model. Output: (columns, CHECK rules, append-only) as the design has them."""
    table = model.tables(data_model)[full]
    columns = [(c["name"], c["type"], c["nullable"]) for c in table["columns"]]
    return columns, list(table["checks"]), bool(table["append_only"])
