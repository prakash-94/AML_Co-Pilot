"""Versioned, additive migrations for the tables stage 6C adds (D-141, stage 6C-4 step S2).

A migration says which new tables it creates and which nullable columns it adds to existing tables.
Nothing else: it never changes, renames or removes an existing column, row or table.

Order. The applied migrations are always the first N of the list. `apply_all` applies what is
pending, in list order. `apply_next` applies exactly one, and only when all earlier ones are
applied; it never applies them for you.

History. Every step is a new row in `schema_migration`, which is append-only and numbered, so that
order never depends on a clock: APPLY_STARTED before anything is created, APPLIED after the result
is checked, ROLLBACK_STARTED before anything is dropped, ROLLED_BACK after. An interrupted apply or
roll-back is finished by calling it again. A migration that was applied and then rolled back is
never applied again; one that never reached APPLIED may be. Retrying and rolling back both need the
definition the attempt was started with.

Ownership. Before anything is applied, every migration not yet started is checked: none of its
tables may already exist, and nothing is changed when one does. Then a migration records in
APPLY_STARTED the tables it is about to create. Retry and roll-back check each table against that
record, and only tables named there are ever dropped. Added columns stay after a roll-back.

One exception, approved for M004 and no other migration (D-167): rolling M004 back also removes
exactly the columns its APPLY_STARTED recorded adding, with what they hold. Any other migration that
asks for this is refused, and so is M004 asking it of a table no earlier migration of the list made.
It was tried on the local stand-in only; on Databricks, removing a column needs column mapping to be
on for the table.

Known limitations:
- A registry made by the earlier version of this module is not supported. It is recognised by its
  structure and protections (columns, append-only, rules), also when a `sequence` column was added
  by hand. Every operation refuses it before anything is written and leaves it as it is. It must
  not be edited by hand; recovery needs a controlled rebuild or recovery of the database. Removing
  only the registry is not enough, because the tables and columns it created would then be refused
  as not its own. Changing all of its protections by hand to look current is not detected.
- Concurrent runs are NOT supported: there is no lock. Two runs could repeat a sequence number,
  after which apply and roll-back are refused until the history is recovered. `events`, `history`
  and `status` do not check that the numbers run 1, 2, 3, and still show it.
- A table or column re-created by hand with the same name and shape cannot be told apart from one a
  migration created.
- Verification is PARTIAL. For the registry: column names, types and order, the append-only
  protection, and each rule's name and text. For the tables migrations create: column names, types
  and order, and the NAMES of rules only, not their text or the append-only protection. Whether a
  column may be empty is never checked.

run_sql is any function that takes one SQL statement and returns its rows as dictionaries.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field

from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import objects
from aml_platform.detection import record
from aml_platform.gold import Places
from aml_platform.gold import schema as gold_schema
from aml_platform.gold.tables import add_missing_columns

REGISTRY = "schema_migration"
REGISTRY_COLUMNS = [
    ("migration_id", "STRING", False),
    ("event", "STRING", False),
    ("checksum", "STRING", False),
    ("at", "TIMESTAMP", False),
    ("note", "STRING", True),
    ("sequence", "INT", False),
]
# The only migrations whose added columns go when they are rolled back. Adding a name here changes
# the general rule that added columns stay (D-141), so it needs the owner's decision (D-167).
MAY_REMOVE_COLUMNS = frozenset({"M004"})
APPLY_STARTED, APPLIED = "APPLY_STARTED", "APPLIED"
ROLLBACK_STARTED, ROLLED_BACK = "ROLLBACK_STARTED", "ROLLED_BACK"
REGISTRY_CHECKS = [
    "event IN ('APPLY_STARTED','APPLIED','ROLLBACK_STARTED','ROLLED_BACK')",
    "sequence >= 1",
]
Columns = list[tuple[str, str, bool]]

# The state of one migration. RETIRED: it was applied and rolled back, and is never applied again.
NEW, APPLYING, DONE, ROLLING_BACK, RETIRED = "NEW", "APPLYING", "DONE", "ROLLING_BACK", "RETIRED"

NAME = re.compile(r"[a-z_][a-z0-9_]*", re.ASCII)
KINDS = re.compile(r"STRING|INT|BIGINT|DOUBLE|BOOLEAN|DATE|TIMESTAMP|DECIMAL\([0-9]+,[0-9]+\)")


class MigrationError(RuntimeError):
    """A migration cannot be applied or rolled back safely."""


@dataclass(frozen=True)
class Migration:
    """One additive change. tables: new table name -> (columns, CHECK rules). added_columns: an
    existing table's name -> the nullable columns to add to it. append_only: those of `tables`
    that refuse updates and deletes. drop_added_on_rollback: rolling back removes the added
    columns too; only M004 may set it (D-167).
    """

    migration_id: str
    description: str
    tables: dict = field(default_factory=dict)
    added_columns: dict = field(default_factory=dict)
    append_only: tuple = ()
    drop_added_on_rollback: bool = False

    def checksum(self) -> str:
        """Output: a fingerprint of the definition: change it and the history no longer matches."""
        parts = [self.migration_id, self.description, self.tables, self.added_columns]
        if self.append_only:  # left out when unused, so that earlier migrations keep their checksum
            parts.append({"append_only": sorted(self.append_only)})
        if self.drop_added_on_rollback:  # left out when unused, for the same reason
            parts.append({"drop_added_on_rollback": True})
        text = json.dumps(parts, sort_keys=True, default=list)
        return hashlib.sha256(text.encode()).hexdigest()[:16]


# ── definitions ─────────────────────────────────────────────────────────────────────────────
def _gold_f1() -> set[str]:
    """Output: the names of the Gold tables that existed before stage 6C."""
    named = {t.name for t in gold_schema.tables()}
    return named | {gold_schema.proof_table().name, gold_schema.catalog_table().name, "build_log"}


def _protected() -> set[str]:
    """Output: the table names no migration may create or drop."""
    return _gold_f1() | {REGISTRY, "platform_event", *record.TABLES, *record.RECORDS}


def _check_columns(where: str, columns: Columns) -> None:
    """Raises MigrationError for a repeated or unusable column name or an unknown type."""
    names = [name for name, _, _ in columns]
    if len(set(names)) != len(names):
        raise MigrationError(f"{where}: a column is named twice")
    for name, kind, _ in columns:
        if not NAME.fullmatch(name) or not KINDS.fullmatch(kind):
            raise MigrationError(f"{where}.{name}: the name or the type {kind} is not allowed")


def _check_definitions(migrations: tuple) -> None:
    """Raises MigrationError for a list that could not be applied safely. Changes nothing."""
    ids = [m.migration_id for m in migrations]
    if len(set(ids)) != len(ids):
        raise MigrationError("two migrations have the same id")
    owned: set[str] = set()
    for migration in migrations:
        mid = migration.migration_id
        if migration.drop_added_on_rollback and mid not in MAY_REMOVE_COLUMNS:
            raise MigrationError(f"{mid}: only M004 may remove columns on roll-back (D-167)")
        if migration.drop_added_on_rollback and set(migration.added_columns) - owned:
            raise MigrationError(
                f"{mid}: columns may only be dropped from a table an earlier migration made"
            )
        for name, (columns, _) in migration.tables.items():
            if not NAME.fullmatch(name) or name in _protected() or name in owned:
                raise MigrationError(f"{mid} may not create a table named {name!r}")
            owned.add(name)
            _check_columns(f"{mid} {name}", columns)
        for name, columns in migration.added_columns.items():
            if not NAME.fullmatch(name) or name in _gold_f1() | {REGISTRY}:
                raise MigrationError(f"{mid} may not add columns to {name!r}")
            _check_columns(f"{mid} {name}", columns)
            if any(not nullable for _, _, nullable in columns):
                raise MigrationError(f"{mid} {name}: only nullable columns may be added (D-141)")
        if set(migration.append_only) - set(migration.tables):
            raise MigrationError(f"{mid}: append_only names a table it does not create")


# ── what is there ───────────────────────────────────────────────────────────────────────────
def _folder(places: Places) -> str:
    """Output: the schema that holds the registry and the tables migrations create."""
    return places.table(REGISTRY).rsplit(".", 1)[0]


def _present(run_sql, places: Places) -> set[str]:
    """Output: the names of the tables in that schema."""
    return {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {_folder(places)}")}


def _type(kind: str) -> str:
    """Output: a column type written one way, for comparing."""
    return str(kind).replace(" ", "").upper()


def _columns(run_sql, full: str) -> list[tuple[str, str]]:
    """Output: a table's (column, type) pairs in order."""
    found = []
    for row in run_sql(f"DESCRIBE TABLE {full}"):
        if not row.get("col_name") or str(row["col_name"]).startswith("#"):
            break
        found.append((str(row["col_name"]).lower(), _type(row["data_type"])))
    return found


def _rules(run_sql, full: str) -> set[str]:
    """Output: the names of a table's CHECK rules."""
    keys = [str(row.get("key", "")).lower() for row in run_sql(f"SHOW TBLPROPERTIES {full}")]
    return {
        k.removeprefix("delta.constraints.") for k in keys if k.startswith("delta.constraints.")
    }


# ── history ─────────────────────────────────────────────────────────────────────────────────
def _unsupported(full: str, why: str) -> MigrationError:
    """Output: the refusal of a registry this module did not make and will not touch."""
    return MigrationError(
        f"{full} has an earlier, unsupported format ({why}). Do not edit it by hand. Recovery "
        "needs a controlled rebuild or recovery of the database."
    )


def _plain(rule: str) -> str:
    """Output: a rule's text for comparing: outside quoted values, spacing, back-quotes, brackets
    and letter case are ignored; quoted values are kept exactly.
    """
    return "".join(
        part if part.startswith("'") else re.sub(r"[\s`()]", "", part).lower()
        for part in re.split(r"('[^']*')", str(rule))
    )


def _checked_rows(run_sql, full: str) -> list[dict]:
    """Output: an existing registry's rows, only once its structure and protections show that it
    is a current one. It only reads. Raises MigrationError.

    A registry whose creation was interrupted (right columns, append-only, no row yet, a rule still
    to be added) is accepted: the next write adds the rule.
    """
    columns = _columns(run_sql, full)
    if "sequence" not in dict(columns):
        raise _unsupported(full, "no sequence numbers")
    if columns != [(name, _type(kind)) for name, kind, _ in REGISTRY_COLUMNS]:
        raise _unsupported(full, "its columns differ")
    shown = {
        str(row.get("key", "")).lower(): str(row.get("value", ""))
        for row in run_sql(f"SHOW TBLPROPERTIES {full}")
    }
    if shown.get("delta.appendonly", "").lower() != "true":
        raise _unsupported(full, "it is not append-only")
    wanted = {
        f"delta.constraints.{REGISTRY}_check_{n}": _plain(rule)
        for n, rule in enumerate(REGISTRY_CHECKS, 1)
    }
    held = {k: _plain(v) for k, v in shown.items() if k.startswith("delta.constraints.")}
    if any(wanted.get(name) != rule for name, rule in held.items()):
        raise _unsupported(full, "its rules differ")
    rows = run_sql(f"SELECT * FROM {full}")
    if rows and set(held) != set(wanted):
        raise _unsupported(full, "a rule is missing")
    if any(type(r["sequence"]) is not int or r["sequence"] < 1 for r in rows):
        raise MigrationError(
            f"{full} holds a sequence number that is blank or not a whole number. Do not edit it "
            "by hand. Recovery needs a controlled rebuild or recovery of the database."
        )
    return rows


def events(run_sql, places: Places) -> list[dict]:
    """Output: every history row in the order written; [] where there is no registry. Creates
    nothing. Raises MigrationError for a registry that is not a current one: it is only read, never
    upgraded, changed or replaced.
    """
    if REGISTRY not in _present(run_sql, places):
        return []
    rows = _checked_rows(run_sql, places.table(REGISTRY))
    return sorted(rows, key=lambda r: r["sequence"])


def history(run_sql, places: Places) -> list[dict]:
    """Output: every completed apply and roll-back, oldest first. Creates nothing."""
    return [r for r in events(run_sql, places) if r["event"] in (APPLIED, ROLLED_BACK)]


def status(run_sql, places: Places) -> dict[str, dict]:
    """Output: migration id -> {'event': latest event, 'checksum': the checksum then}."""
    return {
        r["migration_id"]: {"event": r["event"], "checksum": r["checksum"]}
        for r in events(run_sql, places)
    }


def _replay(log: list[dict], migrations: tuple) -> dict[str, str]:
    """Input: the history in order and the migrations. Output: migration id -> state.

    Raises MigrationError when these rules could not have written the history, or when a definition
    changed after it was applied. At most one migration is part way at a time; the applied ones are
    the first of the list; only the next may start and only the highest may be rolled back.
    """
    if [int(r["sequence"]) for r in log] != list(range(1, len(log) + 1)):
        raise MigrationError("the history's sequence numbers are not 1, 2, 3 and so on")
    order = [m.migration_id for m in migrations]
    state = dict.fromkeys(order, NEW)
    applied_as: dict[str, str] = {}  # id -> the checksum it was applied with
    step: dict[str, str] = {}  # id -> the checksum of its latest event
    for row in log:
        mid, event, checksum = row["migration_id"], row["event"], row["checksum"]
        if mid not in state:
            raise MigrationError(f"the history names {mid}, which is not in the list")
        part_way = [i for i in order if state[i] in (APPLYING, ROLLING_BACK)]
        place, now = order.index(mid), state[mid]
        earlier_done = all(state[i] == DONE for i in order[:place])
        later_live = any(state[i] in (APPLYING, DONE) for i in order[place + 1 :])
        if part_way and part_way != [mid]:
            raise MigrationError(f"the history moves {mid} while {part_way[0]} is part way")
        if event == APPLY_STARTED and now == NEW and earlier_done:
            state[mid] = APPLYING
        elif event == APPLIED and now == APPLYING and checksum == step[mid]:
            state[mid], applied_as[mid] = DONE, checksum
        elif event == ROLLBACK_STARTED and now in (APPLYING, DONE) and not later_live:
            state[mid] = ROLLING_BACK
        elif event == ROLLED_BACK and now == ROLLING_BACK and checksum == step[mid]:
            state[mid] = RETIRED if mid in applied_as else NEW
        else:
            raise MigrationError(f"the history is not possible at {mid} {event}")
        step[mid] = checksum
    for migration in migrations:
        known = applied_as.get(migration.migration_id)
        if known and known != migration.checksum():
            raise MigrationError(f"{migration.migration_id} was changed after it was applied")
    return state


def _log(spark, run_sql, places: Places, migration: Migration, event: str, now: str, note: str):
    """Appends one numbered row of history, making the append-only registry first if needed."""
    full = places.table(REGISTRY)
    description = (REGISTRY_COLUMNS, REGISTRY_CHECKS, True)
    bronze_tables.ensure(run_sql, full, description, _present(run_sql, places))
    last = run_sql(f"SELECT max(`sequence`) AS n FROM {full}")[0]["n"]
    row = {
        "migration_id": migration.migration_id,
        "event": event,
        "checksum": migration.checksum(),
        "at": now,
        "note": note,
        "sequence": int(last or 0) + 1,
    }
    record.append(spark, run_sql, full, REGISTRY_COLUMNS, [row])


# ── ownership ───────────────────────────────────────────────────────────────────────────────
def _ownership(migration: Migration) -> dict:
    """Output: what APPLY_STARTED records: the tables to be created and the columns to be added."""
    tables = {
        name: {
            "columns": [[column.lower(), _type(kind)] for column, kind, _ in columns],
            "rules": [f"{name}_check_{n}" for n in range(1, len(checks) + 1)],
        }
        for name, (columns, checks) in migration.tables.items()
    }
    added = {
        name: [[column.lower(), _type(kind)] for column, kind, _ in columns]
        for name, columns in migration.added_columns.items()
    }
    return {"tables": tables, "added": added}


def _noted_columns(log: list[dict], table: str, migration_id: str | None = None) -> dict[str, str]:
    """Output: column -> type that started attempts (of one migration, or of any) recorded adding to
    a table.
    """
    found: dict[str, str] = {}
    for row in log:
        if row["event"] == APPLY_STARTED and migration_id in (None, row["migration_id"]):
            found.update(dict(json.loads(row["note"]).get("added", {}).get(table, [])))
    return found


def _check_name(name: str) -> None:
    """Raises MigrationError for a recorded name that no migration may own, before it is used."""
    if not NAME.fullmatch(name) or name in _protected():
        raise MigrationError(f"{name!r} is not a table a migration may own")


def _check_owned(
    run_sql, places: Places, name: str, noted: dict, log: list[dict], complete: bool, empty: bool
) -> None:
    """Checks an existing table against what was recorded when it was to be created. `complete`:
    every recorded rule must be there. `empty`: it must hold no row. Raises MigrationError.
    """
    _check_name(name)
    full = f"{_folder(places)}.{name}"
    held = _columns(run_sql, full)
    expected = [tuple(pair) for pair in noted["columns"]]
    later = _noted_columns(log, name)  # a later migration may have added columns to it
    extra = held[len(expected) :]
    if held[: len(expected)] != expected or any(later.get(c) != kind for c, kind in extra):
        raise MigrationError(f"{name}: its columns are not those recorded when it was to be made")
    rules, wanted = _rules(run_sql, full), set(noted["rules"])
    if rules - wanted or (complete and rules != wanted):
        raise MigrationError(f"{name}: a rule is missing or was not recorded: {sorted(rules)}")
    if empty and int(run_sql(f"SELECT count(*) AS n FROM {full}")[0]["n"]):
        raise MigrationError(f"{name} holds rows, though its migration was never applied")


def _check_added_columns(run_sql, places: Places, migration: Migration, log: list[dict]) -> None:
    """Checks every column a migration adds before any is added: one that is there already must have
    the declared type and have been recorded by an attempt of this migration. Raises
    MigrationError.
    """
    present = _present(run_sql, places)
    for table, columns in migration.added_columns.items():
        if table not in present:
            if table in record.TABLES:
                continue  # made with the finding tables, without these columns
            raise MigrationError(f"{migration.migration_id}: {table} does not exist")
        held = dict(_columns(run_sql, f"{_folder(places)}.{table}"))
        noted = _noted_columns(log, table, migration.migration_id)
        for column, kind, _ in columns:
            name = column.lower()
            if name not in held:
                continue
            if held[name] != _type(kind):
                raise MigrationError(f"{table}.{name} has type {held[name]}, not {_type(kind)}")
            if name not in noted:
                raise MigrationError(f"{table}.{name} is already there and was not added here")


def _removable(run_sql, places: Places, recorded: dict) -> dict[str, list[str]]:
    """Input: table -> the (column, type) pairs APPLY_STARTED recorded adding. Output: table -> those
    of them that are there now. Raises MigrationError for one whose type is not the recorded one, so
    that nothing is removed which is not as it was added.
    """
    present, found = _present(run_sql, places), {}
    for table, columns in recorded.items():
        _check_name(table)
        if table not in present:
            continue
        held = dict(_columns(run_sql, f"{_folder(places)}.{table}"))
        for name, kind in columns:
            if name in held and held[name] != kind:
                raise MigrationError(f"{table}.{name} has type {held[name]}, not {kind}")
        there = [name for name, _ in columns if name in held]
        if there:
            found[table] = there
    return found


def _remove_columns(run_sql, places: Places, found: dict[str, list[str]]) -> None:
    """Removes the columns, one statement for each table. Raises MigrationError when one is left."""
    for table, names in found.items():
        full = f"{_folder(places)}.{table}"
        listed = ", ".join(f"`{name}`" for name in names)
        run_sql(f"ALTER TABLE {full} DROP COLUMNS ({listed})")
        left = sorted(set(names) & {name for name, _ in _columns(run_sql, full)})
        if left:
            raise MigrationError(f"{table}: still there after removing: {', '.join(left)}")


# ── apply and roll back ─────────────────────────────────────────────────────────────────────
def _prepare(run_sql, places: Places, migrations: tuple) -> None:
    """The checks every apply starts with: the definitions, then that the catalog is this project's
    own. Raises MigrationError or objects.ProvisionError.
    """
    _check_definitions(migrations)
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    run_sql(f"CREATE SCHEMA IF NOT EXISTS {_folder(places)}")


def _refuse_unfinished_roll_back(state: dict[str, str]) -> None:
    """Raises MigrationError while a roll-back is part way."""
    for mid, found in state.items():
        if found == ROLLING_BACK:
            raise MigrationError(f"the roll-back of {mid} is unfinished: finish it with roll_back")


def _refuse_clashes(run_sql, places: Places, migrations: tuple, state: dict[str, str]) -> None:
    """Raises MigrationError when a migration of the list that has not started would find a table
    of its own already there. It only reads, and it runs before anything is applied, so a refusal
    leaves the database and the registry as they were.

    The history tells which tables are expected, not their shape: the tables of an applied or
    part-way migration are recorded as theirs, and every other table of a not-started migration,
    such as an F2 table made before M003 existed, is refused and never adopted.
    """
    present = _present(run_sql, places)
    clashes = [
        f"{m.migration_id}: {', '.join(sorted(set(m.tables) & present))} already exist, "
        "so are not its own"
        for m in migrations
        if state[m.migration_id] == NEW and set(m.tables) & present
    ]
    if clashes:
        raise MigrationError("; ".join(clashes) + ". Nothing was changed")


def _apply_one(spark, run_sql, places: Places, migration: Migration, state: str, now: str) -> None:
    """Applies one migration that is NEW, or finishes one that is APPLYING.
    Raises MigrationError.
    """
    mid, folder = migration.migration_id, _folder(places)
    log = events(run_sql, places)
    if state == NEW:
        there = sorted(set(migration.tables) & _present(run_sql, places))
        if there:
            raise MigrationError(f"{mid}: {', '.join(there)} already exist, so are not its own")
        _check_added_columns(run_sql, places, migration, log)
        _log(
            spark,
            run_sql,
            places,
            migration,
            APPLY_STARTED,
            now,
            json.dumps(_ownership(migration), sort_keys=True),
        )
    else:
        started = [r for r in log if r["migration_id"] == mid and r["event"] == APPLY_STARTED][-1]
        if started["checksum"] != migration.checksum():
            raise MigrationError(f"{mid} was changed since it was started")
        present = _present(run_sql, places)
        for name, noted in json.loads(started["note"])["tables"].items():
            if name in present:
                _check_owned(run_sql, places, name, noted, log, complete=False, empty=True)
        _check_added_columns(run_sql, places, migration, log)
    if set(migration.added_columns) & set(record.TABLES):
        record.provision(run_sql, places)  # the finding tables that columns are added to
    present = _present(run_sql, places)
    for name, (columns, checks) in migration.tables.items():
        description = (columns, checks, name in migration.append_only)
        bronze_tables.ensure(run_sql, f"{folder}.{name}", description, present)
    for name, columns in migration.added_columns.items():
        add_missing_columns(run_sql, f"{folder}.{name}", columns)
    _verify_applied(run_sql, places, migration)
    note = "created " + ", ".join(migration.tables) if migration.tables else "added columns"
    _log(spark, run_sql, places, migration, APPLIED, now, note)


def _verify_applied(run_sql, places: Places, migration: Migration) -> None:
    """Raises MigrationError unless every table, rule name and added column is there."""
    log, present = events(run_sql, places), _present(run_sql, places)
    for name, noted in _ownership(migration)["tables"].items():
        if name not in present:
            raise MigrationError(f"{migration.migration_id}: {name} was not created")
        _check_owned(run_sql, places, name, noted, log, complete=True, empty=False)
    for table, columns in migration.added_columns.items():
        held = dict(_columns(run_sql, f"{_folder(places)}.{table}"))
        wrong = [c for c, kind, _ in columns if held.get(c.lower()) != _type(kind)]
        if wrong:
            raise MigrationError(f"{table}: columns not added as declared: {', '.join(wrong)}")


def apply_all(spark, run_sql, places: Places, migrations: tuple, now: str) -> list[str]:
    """Input: a session, a SQL runner, the places, the migrations in order and the time.

    Output: the ids applied now (none when everything is already applied). A migration part way
    through applying is finished first. Raises MigrationError when the history or a definition is
    not as it must be, a table or column is in the way, a roll-back is unfinished, or the next
    pending migration was rolled back after it had been applied.
    """
    _prepare(run_sql, places, migrations)
    state = _replay(events(run_sql, places), migrations)
    _refuse_unfinished_roll_back(state)
    _refuse_clashes(run_sql, places, migrations, state)
    done = []
    for migration in migrations:
        mid = migration.migration_id
        if state[mid] == DONE:
            continue
        if state[mid] == RETIRED:
            raise MigrationError(f"{mid} was applied and rolled back; it is not applied again")
        _apply_one(spark, run_sql, places, migration, state[mid], now)
        done.append(mid)
    return done


def apply_next(
    spark, run_sql, places: Places, migrations: tuple, migration_id: str, now: str
) -> list[str]:
    """Applies exactly the named migration, only when every earlier one is applied.

    Output: [its id], or [] when it was applied already. Raises MigrationError, naming the missing
    earlier ones.
    """
    _prepare(run_sql, places, migrations)
    order = [m.migration_id for m in migrations]
    if migration_id not in order:
        raise MigrationError(f"{migration_id} is not in the list")
    state = _replay(events(run_sql, places), migrations)
    _refuse_unfinished_roll_back(state)
    if state[migration_id] == DONE:
        return []
    if state[migration_id] == RETIRED:
        raise MigrationError(f"{migration_id} was applied and rolled back; it is not applied again")
    place = order.index(migration_id)
    missing = [i for i in order[:place] if state[i] != DONE]
    if missing:
        raise MigrationError(f"{migration_id} cannot be applied: apply {', '.join(missing)} first")
    _refuse_clashes(run_sql, places, migrations, state)
    _apply_one(spark, run_sql, places, migrations[place], state[migration_id], now)
    return [migration_id]


def roll_back(
    spark, run_sql, places: Places, migrations: tuple, migration_id: str, now: str
) -> list[str]:
    """Undoes the highest applied or half-applied migration, which must be the one named, or
    finishes its roll-back. Output: the names of the tables it owned, now dropped.

    The definition must be the one this attempt was started with. Only tables recorded when it
    started are dropped, and all are checked before the first goes. Added columns stay, unless the
    migration drops them, and then only those recorded when it started. Raises MigrationError.
    """
    _check_definitions(migrations)
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    log = events(run_sql, places)
    state = _replay(log, migrations)
    live = [m for m in migrations if state[m.migration_id] in (APPLYING, DONE, ROLLING_BACK)]
    if not live or live[-1].migration_id != migration_id:
        raise MigrationError(f"{migration_id} is not the last applied migration")
    migration = live[-1]
    mine = [r for r in log if r["migration_id"] == migration_id]
    start = max(n for n, r in enumerate(mine) if r["event"] == APPLY_STARTED)
    attempt = mine[start:]
    # attempt[0] is this attempt's APPLY_STARTED. A half-applied migration has no APPLIED row for
    # _replay to compare its definition with, so it is compared here.
    if attempt[0]["checksum"] != migration.checksum():
        raise MigrationError(
            f"{migration_id} was changed since it was started: restore that definition to "
            "roll it back"
        )
    was_applied = any(r["event"] == APPLIED for r in attempt)
    again = state[migration_id] == ROLLING_BACK
    if again and attempt[-1]["checksum"] != migration.checksum():
        raise MigrationError(f"{migration_id} was changed since its roll-back was started")
    recorded = json.loads(attempt[0]["note"])
    owned = recorded["tables"]
    # Checked here, with the tables, so that nothing has gone when one of the columns is not right.
    columns = (
        _removable(run_sql, places, recorded["added"]) if migration.drop_added_on_rollback else {}
    )
    present = _present(run_sql, places)
    for name in owned:
        _check_name(name)  # every recorded name, there or not, before any goes into a command
    for name, noted in owned.items():
        if name in present:
            _check_owned(run_sql, places, name, noted, log, was_applied, empty=not was_applied)
    if not again:
        _log(spark, run_sql, places, migration, ROLLBACK_STARTED, now, "dropping its own tables")
    _remove_columns(run_sql, places, columns)
    for name in owned:
        run_sql(f"DROP TABLE IF EXISTS {_folder(places)}.{name}")
    left = sorted(set(owned) & _present(run_sql, places))
    if left:
        raise MigrationError(f"{migration_id}: still there after dropping: {', '.join(left)}")
    note = "dropped " + ", ".join(owned) if owned else "no table to drop"
    if migration.added_columns and not migration.drop_added_on_rollback:
        note += "; added columns left in place"
    elif migration.drop_added_on_rollback:
        removed = (
            f"{table}: {', '.join(name for name, _ in pairs)}"
            for table, pairs in recorded["added"].items()
        )
        note = "removed " + "; ".join(removed)
    _log(spark, run_sql, places, migration, ROLLED_BACK, now, note)
    return list(owned)
