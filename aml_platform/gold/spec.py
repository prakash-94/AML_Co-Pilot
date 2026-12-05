"""The words a Gold table is described in: a column, a table and the facts recorded about them.

Stage 5B keeps each column's SQL beside its description (a Cell), so what the catalog says and
what the table holds are written in one place.
"""

from dataclasses import dataclass

# How a value depends on time.
POINT_IN_TIME = "as known by the end of the day"
NO_HISTORY = "uses a fact with no history (today's value)"
FIXED = "does not change with time"
BY_ITS_DATE = "known from its own date; when the bank received it is not recorded"

# How sensitive a value is. No Gold column holds a name or an address.
ACTIVITY = "ACTIVITY"  # worked out from payments, sessions and links
FROM_PROFILE = "FROM_PROFILE"  # also uses a customer's profile, or protected personal data
SENSITIVE = "SENSITIVE"  # a sensitive KYC fact, or worked out from one: only in gold_sensitive

# Typology codes, shortened for the catalog.
STR, LAY, MULE, FUN = "STRUCTURING", "LAYERING", "MONEY_MULE", "FUNNEL_ACCOUNT"
SHELL, TRADE, CASH, CRY = "SHELL_COMPANY", "TRADE_BASED", "CASH_INTENSIVE", "CRYPTO_CYCLING"
REAL, LUX, HAW, SAN = "REAL_ESTATE", "LUXURY_ASSET", "HAWALA", "SANCTIONS_EVASION"


@dataclass(frozen=True)
class Column:
    """One Gold column and the facts the catalog records about it."""

    name: str
    kind: str
    nullable: bool
    meaning: str
    sources: str = ""
    window_days: int | None = None
    timing: str = POINT_IN_TIME
    typologies: str = ""
    sensitivity: str = ""  # empty: decided from the column's name (schema.sensitivity)


@dataclass(frozen=True)
class Table:
    """One Gold table: its columns, its key and the CHECK rules it carries."""

    name: str
    columns: tuple[Column, ...]
    key: tuple[str, ...]
    checks: tuple[str, ...] = ()
    designed: bool = False


@dataclass(frozen=True)
class Cell:
    """A column together with the SQL that gives its value."""

    column: Column
    sql: str


def cell(
    name: str,
    kind: str,
    sql: str,
    meaning: str,
    sources: str,
    window: int | None = None,
    typologies: str = "",
    timing: str = POINT_IN_TIME,
    empty: bool = False,
    sensitivity: str = "",
) -> Cell:
    """Output: one column with its SQL. empty says whether the value may be missing."""
    return Cell(
        Column(name, kind, empty, meaning, sources, window, timing, typologies, sensitivity), sql
    )


def selected(cells: tuple[Cell, ...]) -> str:
    """Output: the SELECT list giving every cell under its column's name, in order."""
    return ", ".join(f"{c.sql} AS `{c.column.name}`" for c in cells)


def table_of(name: str, cells: tuple[Cell, ...], key: tuple[str, ...], checks: tuple = ()) -> Table:
    """Output: the table these cells fill."""
    return Table(name, tuple(c.column for c in cells), key, checks)
