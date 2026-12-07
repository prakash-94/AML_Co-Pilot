"""Loads the generated files into an in-memory SQLite database with the model's table shapes.

This is a LOCAL STAND-IN for the Silver pipeline (Phase 4), used only to check the data: it gives each
column its declared type and computes the few derived columns. The protected "token" columns here are a
plain fingerprint; the real pipeline must use a keyed one (D-047). SQLite is not Databricks SQL.
"""

import hashlib
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from aml_platform import model
from aml_platform.generator.storage import Layout, read_rows


def sql_name(table: str) -> str:
    """Input: 'schema.name'. Output: the SQLite table name."""
    return table.replace(".", "_")


@dataclass
class Dataset:
    """A loaded dataset."""

    db: sqlite3.Connection
    landing: dict[str, list[dict]]  # feed -> raw rows
    batch_of: dict[str, str] = field(default_factory=dict)  # customer id -> batch folder
    position_of: dict[str, int] = field(
        default_factory=dict
    )  # customer id -> row position in its file
    type_errors: Counter = field(default_factory=Counter)  # (table, column) -> bad values
    data_model: str = "DM1"  # which tables were loaded (DM2 for the c6 profile)

    def rows(self, statement: str, *values) -> list[sqlite3.Row]:
        """Input: a query. Output: its rows."""
        return self.db.execute(statement, values).fetchall()

    def one(self, statement: str, *values):
        """Input: a query returning one value. Output: that value."""
        return self.db.execute(statement, values).fetchone()[0]


def token(value: str | None) -> str | None:
    """Input: a raw protected value. Output: its stand-in token (equal values give equal tokens)."""
    return None if value is None else "tok_" + hashlib.sha256(value.encode()).hexdigest()[:24]


def convert(text: str | None, kind: str):
    """Input: a raw text value and its declared type. Output: the typed value. Raises ValueError when invalid."""
    if text is None:
        return None
    if kind == "STRING":
        return text
    if kind in ("INT", "BIGINT"):
        if not re.fullmatch(r"-?\d+", text):
            raise ValueError(text)
        return int(text)
    if kind == "BOOLEAN":
        if text not in ("true", "false"):
            raise ValueError(text)
        return 1 if text == "true" else 0
    if kind == "DATE":
        return date.fromisoformat(text).isoformat()
    if kind == "TIMESTAMP":
        if not text.endswith("Z") or len(text) != 20:
            raise ValueError(text)
        return datetime.fromisoformat(text[:-1]).strftime("%Y-%m-%d %H:%M:%S")
    decimal = re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", kind)
    if decimal:
        precision, scale = int(decimal[1]), int(decimal[2])
        try:
            number = Decimal(text)
        except InvalidOperation as error:
            raise ValueError(text) from error
        digits, exponent = number.as_tuple().digits, number.as_tuple().exponent
        if (
            not number.is_finite()
            or -min(exponent, 0) > scale
            or len(digits) + max(exponent, 0) + min(exponent, 0) > precision - scale
        ):
            raise ValueError(text)
        return float(number)
    raise ValueError(f"unsupported type {kind}")


def read_area(place, area: str) -> dict[str, list[tuple[str, int, dict]]]:
    """Output: name -> (batch folder, row position, row) for every file of an area."""
    found: dict[str, list] = {}
    layout = Layout.of(place)
    root = layout.landing if area == "landing" else layout.private / area
    for path in sorted(root.glob("*/batch=*/*.parquet")):
        name, batch = path.parts[-3], path.parts[-2]
        found.setdefault(name, []).extend(
            (batch, position, row) for position, row in enumerate(read_rows(path))
        )
    return found


def _raw_column(table: str, column: str, data_model: str = "DM1") -> str:
    """Output: the feed column that supplies a Silver column."""
    names = model.spec().RAW_NAMES
    if data_model == "DM2":
        names = {**names, **model.spec().RAW_NAMES_DM2}
    return model.spec().RAW_NAMES_BY_TABLE.get(
        (table, column), names.get(column, column)
    )


def _derived(table: str, column: str, raw: dict, rates: dict):
    """Output: the value the Silver pipeline would compute for a derived column."""
    if column in ("event_date", "session_date"):
        source = raw.get("session_ts" if column == "session_date" else "event_ts")
        return source[:10] if source else None
    if column in ("amount_usd", "fx_rate_date"):
        day = (raw.get("event_ts") or "")[:10]
        rate = rates.get((day, raw.get("currency_code")))
        if rate is None:
            return None
        if column == "fx_rate_date":
            return day
        return str(
            (Decimal(raw["amount"]) * Decimal(rate)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        )
    if column == "is_current":
        return "true" if raw.get("valid_to") is None else "false"
    if column == "address_token":
        return token(raw.get("street_address"))
    if column == "case_origin":
        return "SYNTHETIC_HISTORY"
    raise ValueError(f"no rule to derive {table}.{column}")


def load(place, data_model: str = "DM1") -> Dataset:
    """Input: a dataset folder or Layout and its data model. Output: its tables in SQLite, with every type problem counted."""
    landing_files = read_area(place, "landing")
    data = Dataset(
        db=sqlite3.connect(":memory:"),
        landing={n: [r for _, _, r in rows] for n, rows in landing_files.items()},
        data_model=data_model,
    )
    data.db.row_factory = sqlite3.Row
    data.db.create_function("to_date", 1, lambda value: None if value is None else str(value)[:10])
    data.db.create_function(
        "size",
        1,
        lambda value: -1 if value is None else len([x for x in str(value).split(",") if x]),
    )
    for batch, position, row in landing_files.get("customer", []):
        data.batch_of[row["customer_id"]], data.position_of[row["customer_id"]] = batch, position
    rates = {
        (r["rate_date"], r["from_currency"]): r["rate"] for r in data.landing.get("fx_rate", [])
    }
    answers = {n: [r for _, _, r in rows] for n, rows in read_area(place, "eval").items()}
    derived = model.spec().DERIVED_COLUMNS
    for full, table in model.tables(data_model).items():
        if full.startswith("eval.") and table["name"] in model.answer_tables(data_model):
            source = answers.get(table["name"], [])
        elif table["source_feed"]:
            source = data.landing.get(table["source_feed"], [])
        else:
            continue
        _load_table(data, full, table, source, derived.get(full, set()), rates)
    data.db.commit()  # SQLite waits forever when asked to copy a database that has unsaved changes
    return data


def _load_table(
    data: Dataset, full: str, table: dict, source: list[dict], derived: set, rates: dict
) -> None:
    """Creates one SQLite table and fills it."""
    names = [c["name"] for c in table["columns"]]
    quoted = ", ".join('"' + n + '"' for n in names)
    data.db.execute(f"CREATE TABLE {sql_name(full)} ({quoted})")
    protected = {c["name"] for c in table["columns"] if c["name"].endswith("_token")}
    values = []
    for raw in source:
        record = []
        for column in table["columns"]:
            name = column["name"]
            if name in derived:
                text = _derived(full, name, raw, rates)
            else:
                text = raw.get(_raw_column(full, name, data.data_model) if table["source_feed"] else name)
                if name in protected:
                    text = token(text)
            try:
                record.append(
                    convert(
                        text, "STRING" if column["type"].startswith("ARRAY") else column["type"]
                    )
                )
            except ValueError:
                data.type_errors[(full, name)] += 1
                record.append(text)
        values.append(record)
    data.db.executemany(
        f"INSERT INTO {sql_name(full)} VALUES ({', '.join('?' * len(names))})", values
    )
    for column in table["columns"]:
        if column["pk"] or column["fk"]:
            data.db.execute(
                f'CREATE INDEX ix_{sql_name(full)}_{column["name"]} ON {sql_name(full)} ("{column["name"]}")'
            )
