"""The Bronze layer, run in a stand-in that executes its SQL in SQLite (aml_platform/bronze/local.py).

These show the program's own logic: what it loads, refuses, skips, records and reports. They cannot
show that real Spark or Delta accept any statement. That is first seen in a separately approved run.
"""

import json
import re
import shutil
import socket
import sqlite3

import pytest

from aml_platform import model
from aml_platform.bronze import (
    METADATA,
    MISSING_REQUIRED,
    OK,
    SCHEMA_MISMATCH,
    STEPS,
    Places,
    audit,
    checks,
    contract,
    job,
    launch,
    loader,
    practice,
    release,
    tables,
)
from aml_platform.bronze.local import LocalSpark, StandInError
from aml_platform.cloud import DATASETS, MARKER, RETIRED_CATALOGS, VOLUMES, objects
from aml_platform.cloud import job as cloud_job
from aml_platform.cloud import launch as shared
from aml_platform.generator import writer
from aml_platform.generator.config import HALF_PART, NORMAL_HALF, RECIPES
from aml_platform.generator.storage import parquet_bytes, read_rows

CATALOG = DATASETS["normal"]["catalog"]
PLACES = Places(CATALOG)


# ── a small three-part dataset, laid out as Databricks holds it ──
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Three small parts, one save per table per part, each accepted. Copied by tests that need it."""
    base = tmp_path_factory.mktemp("made")
    layout = cloud_job.layout_for(str(base), CATALOG)
    writer.generate(HALF_PART, layout, parts=3, save_by="part")
    writer.accept_parts(layout, HALF_PART, 3, "CHK_TEST")
    return base


def dataset(tmp_path, made):
    """A private copy: (volumes folder, the dataset's places)."""
    volumes = tmp_path / "volumes"
    shutil.copytree(made, volumes)
    return volumes, cloud_job.layout_for(str(volumes), CATALOG)


def rows_of(layout, part: int | None = None) -> dict[str, int]:
    """Output: feed -> input rows the receipts list, up to a part."""
    parts = part or 3
    receipts = writer.receipts_for(
        layout, list(range(HALF_PART.batches * parts + 1))
    )
    found = dict.fromkeys(contract.feeds(), 0)
    for receipt in receipts:
        for name, facts in receipt["files"].items():
            if name.startswith("landing/"):
                found[name.split("/")[1]] += facts["rows"]
    return found


def runner(spark):
    return cloud_job.sql_runner(spark)


def one(spark, query: str):
    return next(iter(runner(spark)(query)[0].values()))


class Setup:
    """A stand-in with the Bronze objects made and a releases folder."""

    def __init__(self, tmp_path, made, parts: int = 3):
        self.volumes, self.layout = dataset(tmp_path, made)
        self.spark = LocalSpark(self.volumes)
        self.run_sql = runner(self.spark)
        self.releases = tmp_path / "releases"
        tables.provision(self.run_sql, PLACES, ["landing.releases"])
        if parts:
            release.publish(self.layout, HALF_PART, self.releases, parts)

    def load(self, **settings) -> dict:
        return loader.load(
            self.spark, self.run_sql, PLACES, self.layout.landing, self.releases, **settings
        )

    def checks(self) -> list:
        released = release.read_releases(self.releases)
        return checks.run(self.run_sql, PLACES, released, self.layout.landing)

    def count(self, feed: str = "customer") -> int:
        return one(self.spark, f"SELECT count(*) AS n FROM {PLACES.table(feed)}")

    def records(self, name: str) -> list[dict]:
        full = PLACES.events if name == "platform_event" else PLACES.record(name)
        return self.run_sql(f"SELECT * FROM {full}")


@pytest.fixture(scope="module")
def loaded(tmp_path_factory, made):
    """All three parts loaded once, with the load's summary and checks. Tests must not change it."""
    setup = Setup(tmp_path_factory.mktemp("loaded"), made)
    setup.first = setup.load(code_version="abc1234")
    setup.results = setup.checks()
    return setup


# ── what the design says about the feeds ──
def test_there_is_one_bronze_table_for_each_of_the_25_feeds():
    assert len(contract.feeds()) == 25
    assert set(contract.keys()) == set(contract.required()) == set(contract.feeds())


def test_ids_required_values_and_links_are_raw_columns_of_their_feed():
    for feed, columns in contract.feeds().items():
        assert set(contract.keys()[feed]) <= set(columns)
        assert set(contract.required()[feed]) <= set(columns)
    for feed, column, target, key in contract.links():
        assert column in contract.feeds()[feed] and key in contract.feeds()[target]


def test_protected_values_are_found_under_their_raw_names():
    """Silver will store a token; the file sends the raw value, and Bronze keeps it as sent."""
    assert "national_id" in contract.feeds()["customer"]
    assert "national_id_token" not in contract.feeds()["customer"]


def test_a_payment_needs_an_id_and_points_to_accounts():
    assert contract.keys()["payment_transaction"] == ["transaction_id"]
    assert "transaction_id" in contract.required()["payment_transaction"]
    assert ("payment_transaction", "originator_account_id", "account", "account_id") in (
        contract.links()
    )


def test_every_table_keeps_the_source_columns_as_text_and_adds_the_seven_metadata_columns():
    assert [m[0] for m in METADATA] == [
        "batch_id",
        "source_system",
        "source_file",
        "ingestion_timestamp",
        "ingestion_status",
        "record_hash",
        "rescued_data",
    ]
    for feed, columns in contract.feeds().items():
        described, rules, append_only = tables.bronze_table(feed)
        assert [c[0] for c in described] == [*columns, *(m[0] for m in METADATA)]
        assert all(kind == "STRING" and empty for _, kind, empty in described[: len(columns)])
        assert append_only and len(rules) == 1


def test_no_source_column_has_the_name_of_a_metadata_column():
    names = {m[0] for m in METADATA}
    assert not [f for f, columns in contract.feeds().items() if names & set(columns)]


def test_bronze_is_not_part_of_the_code_that_decides_what_the_data_contains():
    """Editing Bronze must not stop a dataset from accepting new parts, so the model file is not edited."""
    assert "ingestion_status" not in model.SPEC_PATH.read_text(encoding="utf-8")
    assert "_batch_id" in model.model()["bronze"]["metadata_columns"]  # the design is as approved


def test_bronze_never_names_the_answer_key():
    folder = model.SPEC_PATH.parents[2] / "aml_platform" / "bronze"
    for path in folder.glob("*.py"):
        if path.name == "local.py":
            continue  # the rehearsal tool copies a whole local dataset, as the data maker would
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"scenario|is_illicit|ANSWER_TABLES|\.eval\.|\"eval\"", text), path.name


# ── the release list ──
def test_a_release_names_only_input_files_with_their_facts(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    result = release.publish(layout, HALF_PART, tmp_path / "releases", 2)
    assert result["published"] == [1, 2]
    entries = release.read_releases(tmp_path / "releases")
    assert len(entries) == sum(result["files"].values())
    for entry in entries:
        file = layout.landing / entry["path"]
        assert writer.sha256_file(file) == entry["sha256"]
        assert len(read_rows(file)) == entry["rows"]
    text = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "releases").iterdir())
    assert not re.search(r"eval|scenario|illicit|check_run_id|content_sha256", text)


def test_a_release_leaves_later_parts_out(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    release.publish(layout, HALF_PART, tmp_path / "releases", 1)
    assert {e["part"] for e in release.read_releases(tmp_path / "releases")} == {1}


def test_publishing_again_changes_nothing_and_adds_only_the_next_part(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    folder = tmp_path / "releases"
    release.publish(layout, HALF_PART, folder, 2)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    again = release.publish(layout, HALF_PART, folder, 3)
    assert again["published"] == [3]
    assert {p.name: p.read_bytes() for p in folder.iterdir() if p.name in before} == before


def test_a_part_that_was_not_accepted_is_not_released(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    (layout.private / writer.ACCEPTED / "part=0002.json").unlink()
    with pytest.raises(release.ReleaseError, match="part 2 has not passed"):
        release.publish(layout, HALF_PART, tmp_path / "releases", 2)
    assert not (tmp_path / "releases").exists()


@pytest.mark.parametrize("change", ["edit", "remove"])
def test_a_file_changed_after_acceptance_is_not_released(tmp_path, made, change):
    _, layout = dataset(tmp_path, made)
    file = next(layout.landing.glob("customer/batch=0000/*.parquet"))
    file.unlink() if change == "remove" else file.write_bytes(file.read_bytes() + b"x")
    with pytest.raises(release.ReleaseError, match="missing or changed"):
        release.publish(layout, HALF_PART, tmp_path / "releases", 1)
    assert not (tmp_path / "releases").exists()


def test_receipts_that_differ_from_what_was_accepted_are_not_released(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    record = layout.private / writer.ACCEPTED / "part=0001.json"
    accepted = json.loads(record.read_text())
    record.write_text(json.dumps({**accepted, "files_sha256": "0" * 64}))
    with pytest.raises(release.ReleaseError, match="no longer matches"):
        release.publish(layout, HALF_PART, tmp_path / "releases", 1)


def test_an_existing_release_that_says_otherwise_is_never_rewritten(tmp_path, made):
    _, layout = dataset(tmp_path, made)
    folder = tmp_path / "releases"
    release.publish(layout, HALF_PART, folder, 1)
    listed = folder / "part=0001.json"
    listed.write_text(listed.read_text().replace('"rows": ', '"rows": 1'))
    changed = listed.read_bytes()
    with pytest.raises(release.ReleaseError, match="never rewritten"):
        release.publish(layout, HALF_PART, folder, 2)
    assert listed.read_bytes() == changed and not (folder / "part=0002.json").exists()


def entry(**changes) -> dict:
    good = {
        "path": "customer/batch=0001/part-0.parquet",
        "feed": "customer",
        "rows": 1,
        "bytes": 2,
        "sha256": "a" * 64,
    }
    return {**good, **changes}


@pytest.mark.parametrize(
    "changes",
    [
        {"path": "../eval/scenario/batch=0001/part-0.parquet", "feed": "eval"},
        {"path": "customer/batch=0001/../../x.parquet"},
        {"path": "scenario/batch=0001/part-0.parquet", "feed": "scenario"},
        {"path": "customer/batch=0001/a`; DROP TABLE x.parquet"},
        {"path": "customer/batch=0001/a'.parquet"},
        {"path": "account/batch=0001/part-0.parquet"},
        {"rows": "1"},
        {"rows": -1},
        {"sha256": "short"},
        {"extra": 1},
    ],
)
def test_an_unsafe_release_entry_is_refused(changes):
    release.check_entry(entry())
    with pytest.raises(release.ReleaseError):
        release.check_entry(entry(**changes))


def write_release(folder, number, entries, form=1):
    folder.mkdir(exist_ok=True)
    body = {"release_format": form, "part": number, "source_files": entries}
    (folder / f"part={number:04d}.json").write_text(json.dumps(body))


@pytest.mark.parametrize(
    "build, message",
    [
        (lambda f: write_release(f, 2, [entry()]), "none missing"),
        (lambda f: write_release(f, 1, []), "empty"),
        (lambda f: write_release(f, 1, [entry()], form=9), "empty or is not"),
        (lambda f: write_release(f, 1, [entry(), entry()]), "released twice"),
        (
            lambda f: (f.mkdir(), (f / "part=0001.json").write_text("{half")),
            "cannot be read",
        ),
    ],
)
def test_a_release_folder_that_cannot_be_trusted_is_refused(tmp_path, build, message):
    folder = tmp_path / "releases"
    build(folder)
    with pytest.raises(release.ReleaseError, match=message):
        release.read_releases(folder)


def test_loading_with_nothing_released_is_not_a_success(tmp_path, made):
    setup = Setup(tmp_path, made, parts=0)
    with pytest.raises(loader.LoadError, match="not a success"):
        setup.load()
    assert setup.count() == 0


# ── the load ──
def test_every_released_row_arrives_exactly_once(loaded):
    expected = rows_of(loaded.layout)
    assert {feed: loaded.count(feed) for feed in expected} == expected
    assert loaded.first["status"] == "SUCCEEDED" and loaded.first["refused"] == []
    assert loaded.first["rows_loaded"] == sum(expected.values())


def test_all_checks_pass_on_clean_data(loaded):
    assert checks.failed(loaded.results) == []
    assert sum(r.severity == "BLOCK" for r in loaded.results) == 25 * 4 + 1
    assert {r.severity for r in loaded.results} == {"BLOCK", "WARN"}


def test_the_values_are_exactly_the_ones_in_the_files(loaded):
    """Raw values preserved: nothing converted, trimmed, tokenized or dropped."""
    columns = contract.feeds()["customer"]
    source = [
        row
        for path in loaded.layout.landing.glob("customer/batch=*/*.parquet")
        for row in read_rows(path)
    ]
    listed = ", ".join(f"`{c}`" for c in columns)
    stored = loaded.run_sql(f"SELECT {listed} FROM {PLACES.table('customer')}")
    as_text = lambda rows: sorted(json.dumps([r[c] for c in columns]) for r in rows)
    assert as_text(stored) == as_text(source)


def test_each_row_says_where_it_came_from_and_when(loaded):
    rows = loaded.run_sql(f"SELECT * FROM {PLACES.table('customer')}")
    assert {r["ingestion_status"] for r in rows} == {OK}
    assert {r["source_system"] for r in rows} == {"synthetic_generator"}
    assert all(r["batch_id"].startswith("BAT_") for r in rows)
    assert len({r["batch_id"] for r in rows}) == 1
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r["ingestion_timestamp"]) for r in rows)
    assert all(re.fullmatch(r"[0-9a-f]{64}", r["record_hash"]) for r in rows)
    assert {r["rescued_data"] for r in rows} == {None}
    for row in rows[:50]:
        ids = [r["customer_id"] for r in read_rows(loaded.layout.landing / row["source_file"])]
        assert row["customer_id"] in ids


def test_past_alerts_come_from_the_older_system(loaded):
    found = loaded.run_sql(
        f"SELECT DISTINCT source_system FROM {PLACES.table('legacy_alert')}"
    )
    assert found == [{"source_system": "synthetic_legacy_monitoring"}]


def test_the_fingerprint_tells_rows_apart():
    """An empty value, a missing one and values that would join to the same text must differ."""
    db = sqlite3.connect(":memory:")
    db.create_function("sha2", 2, LocalSpark._sha2)
    db.create_function("concat", -1, LocalSpark._concat)
    db.create_function("concat_ws", -1, LocalSpark._concat_ws)

    def fingerprint(a, b):
        sql = loader.hash_expression([("a", "?1"), ("b", "?2")])
        return db.execute(f"SELECT {sql}", (a, b)).fetchone()[0]

    pairs = [
        ("x", ""),
        ("x", None),
        ("x", "y"),
        ("", "x"),
        (None, "x"),
        ("x|b=1:y", None),
        # Without each value's length, these two would join to the same text.
        ("x|y", "z"),
        ("x", "y|z"),
        # A value that looks like the mark for "missing" is not a missing value.
        ("-", "q"),
        (None, "q"),
    ]
    seen = [fingerprint(*pair) for pair in pairs]
    assert len(set(seen)) == len(seen)
    assert fingerprint("x", "y") == fingerprint("x", "y")


def test_loading_again_adds_nothing(tmp_path, made):
    setup = Setup(tmp_path, made)
    first = setup.load()
    before = job.snapshot(setup.run_sql, PLACES)
    again = setup.load()
    assert (again["status"], again["rows_loaded"], again["new_files"]) == ("SUCCEEDED", 0, 0)
    assert job.snapshot(setup.run_sql, PLACES) == before
    assert len(setup.records("ingest_batch")) == first["batches"]
    assert [r["rows_out"] for r in setup.records("pipeline_run")] == [first["rows_loaded"], 0]


def test_files_with_no_rows_are_not_loaded_again_and_do_not_fail_the_check(tmp_path, made):
    """Found by the rehearsal: an empty file leaves no row, so it looked new on every load."""
    setup = Setup(tmp_path, made, parts=1)
    empty = setup.layout.landing / "watchlist_entry" / "batch=0099" / "empty.parquet"
    empty.parent.mkdir(parents=True)
    columns = contract.feeds()["watchlist_entry"]
    empty.write_bytes(parquet_bytes([], columns))
    listed = setup.releases / "part=0001.json"
    body = json.loads(listed.read_text())
    body["source_files"].append(
        entry(
            path="watchlist_entry/batch=0099/empty.parquet",
            feed="watchlist_entry",
            rows=0,
            bytes=empty.stat().st_size,
            sha256=writer.sha256_file(empty),
        )
    )
    listed.write_text(json.dumps(body))
    first, again = setup.load(), setup.load()
    assert first["status"] == "SUCCEEDED" and (again["new_files"], again["rows_loaded"]) == (0, 0)
    assert checks.failed(setup.checks()) == []


def test_a_new_part_adds_only_its_own_rows(tmp_path, made):
    setup = Setup(tmp_path, made, parts=2)
    first = setup.load()
    before = job.snapshot(setup.run_sql, PLACES)
    unreleased = first["unreleased_files"]
    release.publish(setup.layout, HALF_PART, setup.releases, 3)
    third = setup.load()
    three, two = rows_of(setup.layout, 3), rows_of(setup.layout, 2)
    assert unreleased > 0 and third["unreleased_files"] == 0
    assert first["rows_loaded"] == sum(two.values())
    assert third["rows_loaded"] == sum(three.values()) - sum(two.values())
    after = job.snapshot(setup.run_sql, PLACES)
    assert all(after[k] == v for k, v in before.items())
    assert checks.failed(setup.checks()) == []


def test_a_stop_part_way_is_finished_by_running_again(tmp_path, made):
    setup = Setup(tmp_path, made)
    real = setup.spark._insert

    def stop_at_payments(full, statement):
        if full.endswith("bronze.payment_transaction_raw"):
            raise KeyboardInterrupt("the run was stopped")
        return real(full, statement)

    setup.spark._insert = stop_at_payments
    with pytest.raises(KeyboardInterrupt):
        setup.load()
    assert setup.count("payment_transaction") == 0 and setup.count("customer") > 0
    assert [r["run_status"] for r in setup.records("pipeline_run")] == ["FAILED"]
    # The tables finished before the stop have their records already, not only after a later load.
    finished = [r for r in setup.records("ingest_batch") if r["batch_status"] == "SUCCEEDED"]
    assert "customer" in {r["feed_name"] for r in finished}
    assert "FEED_LOADED" in {r["event_type"] for r in setup.records("platform_event")}
    setup.spark._insert = real
    again = setup.load()
    assert again["status"] == "SUCCEEDED"
    assert {f: setup.count(f) for f in contract.feeds()} == rows_of(setup.layout)
    assert checks.failed(setup.checks()) == []


def test_rows_whose_record_was_lost_get_their_record_on_the_next_load(tmp_path, made):
    """The program can die after the rows arrived and before their record was written."""
    setup = Setup(tmp_path, made, parts=1)
    real = loader.Load.flush

    def die_before_the_last_write(self):
        if self.records["ingest_batch"]:
            raise KeyboardInterrupt("stopped before the records were written")
        real(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(loader.Load, "flush", die_before_the_last_write)
        with pytest.raises(KeyboardInterrupt):
            setup.load()
    assert setup.records("ingest_batch") == [] and setup.count() > 0
    again = setup.load()
    written = setup.records("ingest_batch")
    assert again["rows_loaded"] == 0 and again["recovered_batch_records"] == len(written) > 0
    assert sum(r["rows_loaded"] for r in written) == sum(rows_of(setup.layout, 1).values())
    events = [r["event_type"] for r in setup.records("platform_event")]
    assert events.count("BATCH_RECORD_RECOVERED") == len(written)
    assert setup.load()["recovered_batch_records"] == 0


# ── files that must not be loaded ──
def damage(setup, change) -> str:
    """Applies a change to one released customer file. Output: its release path."""
    path = next(setup.layout.landing.glob("customer/batch=*/*.parquet"))
    change(path)
    return path.relative_to(setup.layout.landing).as_posix()


@pytest.mark.parametrize(
    "change, kind",
    [
        (lambda p: p.unlink(), "MISSING_FILE"),
        (lambda p: p.write_bytes(p.read_bytes() + b"x"), "SIZE_MISMATCH"),
        (lambda p: p.write_bytes(p.read_bytes()[::-1]), "CHECKSUM_MISMATCH"),
    ],
)
def test_a_file_that_differs_from_its_release_is_refused_and_the_load_is_not_a_success(
    tmp_path, made, change, kind
):
    setup = Setup(tmp_path, made, parts=1)
    source = damage(setup, change)
    found = setup.load()
    assert found["status"] == "PARTIAL"
    assert found["refused"] == [{"source_file": source, "error_type": kind}]
    assert setup.count() == 0 and setup.count("account") > 0
    (error,) = setup.records("ingest_error")
    assert (error["source_file"], error["error_type"]) == (source, kind)
    assert error["message"] == loader.REASONS[kind]
    (batch,) = [r for r in setup.records("ingest_batch") if r["feed_name"] == "customer"]
    assert batch["batch_status"] == "FAILED"
    assert batch["rows_received"] > 0 and batch["rows_loaded"] == 0
    assert setup.records("pipeline_run")[0]["run_status"] == "PARTIAL"
    failed = checks.failed(setup.checks())
    assert any("bronze.customer_raw row_count" in line for line in failed)


def test_a_failing_load_statement_is_recorded_and_never_reported_as_success(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    real = setup.spark._insert

    def fail_for_accounts(full, statement):
        if full.endswith("bronze.account_raw"):
            raise RuntimeError("secret-host.internal said no")
        return real(full, statement)

    setup.spark._insert = fail_for_accounts
    found = setup.load()
    assert found["status"] == "PARTIAL" and setup.count("account") == 0
    assert {r["error_type"] for r in found["refused"]} == {"LOAD_FAILED"}
    assert "secret-host" not in json.dumps(setup.records("ingest_error"))


def test_a_statement_that_loads_the_wrong_number_of_rows_is_noticed(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    real = setup.spark._insert

    def lose_a_branch(full, statement):
        if full.endswith("bronze.customer_raw"):
            statement += " LIMIT 5"
        return real(full, statement)

    setup.spark._insert = lose_a_branch
    found = setup.load()
    assert found["status"] == "PARTIAL"
    assert found["refused"] == [
        {"source_file": "customer/", "error_type": "LOADED_COUNT_MISMATCH"}
    ]


@pytest.mark.parametrize(
    "names, kind",
    [
        (["bad name"], "UNSAFE_COLUMN_NAME"),
        (["x`y"], "UNSAFE_COLUMN_NAME"),
        (["Customer_ID"], "UNSAFE_COLUMN_NAME"),
        (["extra", "EXTRA"], "UNSAFE_COLUMN_NAME"),
        (["extra"], None),
    ],
)
def test_column_names_from_a_file_are_checked_before_they_reach_sql(tmp_path, names, kind):
    columns = [*contract.feeds()["customer"], *names]
    file = tmp_path / "customer" / "batch=0001" / "a.parquet"
    file.parent.mkdir(parents=True)
    file.write_bytes(parquet_bytes([dict.fromkeys(columns, "v")], columns))
    facts = entry(
        path="customer/batch=0001/a.parquet",
        bytes=file.stat().st_size,
        sha256=writer.sha256_file(file),
    )
    assert loader.verify_file(facts, tmp_path)[1] == kind


# ── every stored value equals its source file (review finding F1, D-095) ──
def alter(setup, statement: str, feed: str = "location") -> None:
    """Changes stored rows behind the table's back, as a faulty load would have stored them."""
    table = PLACES.table(feed)
    for change in ("UPDATE", "DELETE"):
        setup.spark.db.execute(f'DROP TRIGGER "{table} no {change}"')
    setup.spark.db.execute(statement.replace("TABLE", f'"{table}"'))


def value_results(setup, feed: str = "location") -> tuple[int, list[str]]:
    """Output: the feed's failing rows by the value check, and every other blocking check that failed."""
    results = [r for r in setup.checks() if r.table == f"bronze.{feed}_raw"]
    (mine,) = [r for r in results if r.rule_id == "values_match_source"]
    others = [r.rule_id for r in results if r.severity == "BLOCK" and not r.passed]
    return mine.rows_failed, [r for r in others if r != "values_match_source"]


def test_clean_data_matches_its_source_and_every_row_is_compared(loaded):
    found = [r for r in loaded.results if r.rule_id == "values_match_source"]
    assert len(found) == 25 and all(r.passed and r.severity == "BLOCK" for r in found)
    assert sum(r.rows_checked for r in found) == sum(rows_of(loaded.layout).values())


FIRST = "rowid = (SELECT min(rowid) FROM TABLE)"


@pytest.mark.parametrize(
    "statement, wrong",
    [
        (f"UPDATE TABLE SET city = 'someone changed this' WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET city = city || ' ' WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET city = upper(city) WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET city = '' WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET city = NULL WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET latitude = latitude || '0' WHERE {FIRST}", 1),
        (f"UPDATE TABLE SET rescued_data = 'invented' WHERE {FIRST}", 1),
    ],
    ids=["changed", "space-added", "capitals", "emptied", "removed", "number-text", "rescued"],
)
def test_a_stored_value_that_differs_from_its_file_is_caught(tmp_path, made, statement, wrong):
    """Before D-095 none of these was noticed: counts and shape stay the same."""
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    assert value_results(setup) == (0, [])
    alter(setup, statement)
    assert value_results(setup) == (wrong, [])


def test_two_rows_that_swap_a_value_are_caught(tmp_path, made):
    """Every column still holds the same values and no count changes: only whole rows show it."""
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    table = f'"{PLACES.table("location")}"'
    query = f"SELECT location_name FROM {table} WHERE rowid IN (1, 2) ORDER BY rowid"
    first, second = (row[0] for row in setup.spark.db.execute(query))
    assert first != second
    alter(setup, f"UPDATE TABLE SET location_name = '{second}' WHERE rowid = 1")
    setup.spark.db.execute(f"UPDATE {table} SET location_name = ? WHERE rowid = 2", (first,))
    assert [row[0] for row in setup.spark.db.execute(query)] == [second, first]
    assert value_results(setup) == (2, [])


def test_one_row_lost_and_another_repeated_is_caught(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    columns = ", ".join(f"`{c[0]}`" for c in tables.bronze_table("location")[0])
    table = PLACES.table("location")
    setup.run_sql(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table} LIMIT 1")
    alter(setup, "DELETE FROM TABLE WHERE rowid = (SELECT max(rowid) - 1 FROM TABLE)")
    failed, others = value_results(setup)
    assert failed == 1 and "row_count" not in others


def test_a_row_that_names_the_wrong_file_is_caught(tmp_path, made):
    setup = Setup(tmp_path, made, parts=2)
    setup.load()
    sources = [
        r["source_file"]
        for r in setup.run_sql(
            f"SELECT DISTINCT source_file FROM {PLACES.table('customer')} ORDER BY source_file"
        )
    ]
    alter(
        setup,
        f"UPDATE TABLE SET source_file = '{sources[1]}' WHERE source_file = '{sources[0]}' "
        f"AND rowid = (SELECT min(rowid) FROM TABLE)",
        "customer",
    )
    assert value_results(setup, "customer")[0] == 1


def test_rows_whose_source_can_no_longer_be_verified_are_not_called_correct(tmp_path, made):
    """A comparison that cannot be made must never pass (D-006)."""
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    file = next(setup.layout.landing.glob("location/batch=*/*.parquet"))
    held = setup.count("location")
    file.write_bytes(file.read_bytes() + b"x")
    assert value_results(setup)[0] == held > 0


def test_the_comparison_does_not_reuse_the_loaders_expressions(tmp_path, made, monkeypatch):
    """A loader that stores the wrong value must not be agreed with by the check."""
    setup = Setup(tmp_path, made, parts=1)
    real = loader.file_select

    def stores_trimmed_names(entry_, columns, files, batch_id, loaded_at):
        sql = real(entry_, columns, files, batch_id, loaded_at)
        return sql.replace("`location_name` AS `location_name`", "upper(`location_name`) AS `location_name`")

    monkeypatch.setattr(loader, "file_select", stores_trimmed_names)
    setup.load()
    assert value_results(setup)[0] == setup.count("location") > 0


def test_the_proof_counts_exactly_the_planted_differences(tmp_path):
    spark = LocalSpark(tmp_path)
    found = checks.value_check_proof(runner(spark))
    assert found == {"ok": True, "expected": {"missing": 3, "extra": 2}, "found": {"missing": 3, "extra": 2}}
    assert spark.columns == {}  # nothing was created or saved


@pytest.mark.parametrize(
    "blind",
    [
        "SELECT 0 AS missing, 0 AS extra",
        None,  # a comparison that treats a missing value and an empty one as the same
    ],
    ids=["never-differs", "blank-equals-missing"],
)
def test_a_comparison_that_cannot_fail_is_caught_by_the_proof(tmp_path, monkeypatch, blind):
    real = checks.difference_query

    def broken(sent, kept, columns):
        if blind:
            return blind
        soften = lambda q: f"SELECT v1, coalesce(v2, '') AS v2, source_file FROM ({q}) AS s"
        return real(soften(sent), soften(kept), columns)

    monkeypatch.setattr(checks, "difference_query", broken)
    assert checks.value_check_proof(runner(LocalSpark(tmp_path)))["ok"] is False


# ── the audit trail and records ──
def test_the_audit_trail_tells_what_happened_without_personal_data(loaded):
    events = sorted(loaded.records("platform_event"), key=lambda r: r["sequence_number"])
    assert [e["sequence_number"] for e in events] == list(range(1, len(events) + 1))
    assert events[0]["event_type"] == "LOAD_STARTED"
    assert events[-1]["event_type"] == "LOAD_FINISHED"
    assert events[0]["previous_hash"] == audit.START
    assert {(e["actor_id"], e["actor_type"]) for e in events} == {("bronze_loader", "SERVICE")}
    assert not re.search(r"@|SYN-ID|SYN-PH", json.dumps(events))
    assert audit.verify(loaded.run_sql, PLACES) == (len(events), 0)


@pytest.mark.parametrize(
    "change",
    [
        "SET details_json = '{}' WHERE sequence_number = 2",
        "SET actor_id = 'someone else' WHERE sequence_number = 3",
        "SET sequence_number = 99 WHERE sequence_number = 2",
    ],
)
def test_a_changed_audit_event_breaks_the_chain(tmp_path, made, change):
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    table = f'"{PLACES.events}"'
    setup.spark.db.execute(f'DROP TRIGGER "{PLACES.events} no UPDATE"')
    setup.spark.db.execute(f"UPDATE {table} {change}")
    assert audit.verify(setup.run_sql, PLACES)[1] > 0
    assert any("audit_chain_intact" in line for line in checks.failed(setup.checks()))


@pytest.mark.parametrize(
    "table, column",
    [("bronze.customer_raw", "batch_id"), ("audit.platform_event", "actor_id")],
)
def test_loaded_rows_and_audit_events_cannot_be_changed_or_removed(loaded, table, column):
    quoted = f'"{CATALOG}.{table}"'
    for statement in (f"UPDATE {quoted} SET {column} = 'x'", f"DELETE FROM {quoted}"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            loaded.spark.db.execute(statement)


def test_the_load_records_what_it_did(loaded):
    batches = loaded.records("ingest_batch")
    assert {r["batch_status"] for r in batches} == {"SUCCEEDED"}
    assert sum(r["rows_loaded"] for r in batches) == loaded.first["rows_loaded"]
    assert all(r["rows_quarantined"] == 0 for r in batches)
    (run,) = loaded.records("pipeline_run")
    assert (run["layer"], run["run_status"], run["code_version"]) == (
        "BRONZE",
        "SUCCEEDED",
        "abc1234",
    )
    assert run["rows_in"] == run["rows_out"] == loaded.first["rows_loaded"]
    assert loaded.records("ingest_error") == []


def test_the_stand_in_refuses_a_row_that_breaks_a_table_rule(loaded):
    """So a rule that real Delta would enforce cannot be broken unnoticed in these tests."""
    full = PLACES.record("ingest_batch")
    before = len(loaded.records("ingest_batch"))
    with pytest.raises(StandInError, match="CHECK rule"):
        loaded.run_sql(
            f"INSERT INTO {full} (batch_id, feed_name, source_system, source_uri, rows_received, "
            f"rows_loaded, rows_quarantined, started_at, batch_status) "
            f"SELECT 'x', 'x', 'x', 'x', -1, 0, 0, 'x', 'SUCCEEDED'"
        )
    assert len(loaded.records("ingest_batch")) == before


def test_check_results_fit_the_quality_table(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    run_id = setup.load()["run_id"]
    # Load one file twice: more rows than expected must still fit the table's own rules.
    table = PLACES.table("customer")
    setup.run_sql(f"INSERT INTO {table} SELECT * FROM {table}")
    setup.run_sql(f"INSERT INTO {table} SELECT * FROM {table}")
    results = setup.checks()
    tables.record(
        setup.spark,
        setup.run_sql,
        PLACES,
        "data_quality_result",
        checks.as_records(results, run_id),
    )
    assert len(setup.records("data_quality_result")) == len(results)


def test_a_file_loaded_twice_is_caught(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    table = PLACES.table("customer")
    setup.run_sql(f"INSERT INTO {table} SELECT * FROM {table}")
    failed = " | ".join(checks.failed(setup.checks()))
    for rule in ("row_count", "each_released_file_loaded_once", "repeated_source_id"):
        assert f"bronze.customer_raw {rule}" in failed
    assert "bronze.customer_raw identical_source_rows" in failed


def test_a_table_of_another_shape_is_caught(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    setup.spark.columns[PLACES.table("device")][0] = ("device_id", "BIGINT")
    assert any("bronze.device_raw schema: 1" in line for line in checks.failed(setup.checks()))


def test_a_broken_link_is_counted_and_the_row_is_kept(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    setup.load()
    table = PLACES.table("account_holder")
    columns = ", ".join(f"`{c[0]}`" for c in tables.bronze_table("account_holder")[0])
    chosen = columns.replace("`account_id`", "'ACC_NOBODY' AS `account_id`")
    setup.run_sql(f"INSERT INTO {table} ({columns}) SELECT {chosen} FROM {table} LIMIT 1")
    found = [r for r in setup.checks() if r.rule_id == "link:account_id->account" and not r.passed]
    assert [(r.table, r.rows_failed, r.severity) for r in found] == [
        ("bronze.account_holder_raw", 1, "WARN")
    ]


# ── the practice area ──
def practice_run(tmp_path, spark=None):
    spark = spark or LocalSpark(tmp_path / "v")
    places = Places.practice(CATALOG)
    tables.provision(runner(spark), places, practice.VOLUMES, practice.FEEDS)
    base = tmp_path / "v" / CATALOG / "bronze_test"
    return spark, places, practice.self_test(
        spark, runner(spark), places, base / "files", base / "releases", True
    )


def test_the_practice_catches_exactly_the_planted_faults(tmp_path):
    _, _, tried = practice_run(tmp_path)
    assert tried["found"] == practice.EXPECTED and tried["ok"]
    assert len(tried["found"]["refused"]) == 6
    assert tried["found"]["statuses"] == {OK: 4, MISSING_REQUIRED: 2, SCHEMA_MISMATCH: 2}


def test_running_the_practice_again_gives_the_same_answer(tmp_path):
    spark, _, first = practice_run(tmp_path)
    _, _, second = practice_run(tmp_path, spark)
    assert first["ok"] and second["ok"]


def test_the_practice_touches_only_its_own_schema(tmp_path):
    spark, _, _ = practice_run(tmp_path)
    written = [s for s in spark.statements if s.startswith(("INSERT", "CREATE TABLE", "UPDATE", "ALTER"))]
    assert written and all(f"{CATALOG}.bronze_test." in s.split(" SELECT ")[0] for s in written)
    assert not [t for t in spark.columns if ".bronze." in t or ".monitoring." in t]


@pytest.mark.parametrize(
    "blind",
    [
        lambda p: p.setattr(loader, "verify_file", lambda e, f: (contract.feeds()[e["feed"]], None)),
        lambda p: p.setattr(checks, "duplicates", lambda *a: []),
        lambda p: p.setattr(checks, "links", lambda *a: []),
        lambda p: p.setattr(checks, "required_values", lambda *a: []),
        lambda p: p.setattr(practice, "_refuses_changes", lambda *a: False),
    ],
    ids=["files-not-verified", "no-repeat-check", "no-link-check", "no-required-check", "updatable"],
)
def test_a_blind_loader_or_check_fails_the_practice(tmp_path, blind):
    with pytest.MonkeyPatch.context() as patch:
        blind(patch)
        try:
            ok = practice_run(tmp_path)[2]["ok"]
        except Exception:  # noqa: BLE001 - blowing up also means it did not pass
            ok = False
    assert not ok


# ── creating the objects ──
def test_provision_creates_bronze_records_and_audit_without_replacing_anything(tmp_path):
    spark = LocalSpark(tmp_path)
    first = tables.provision(runner(spark), PLACES, ["landing.releases"])
    assert first == {"tables": 30, "created": 30}
    assert tables.provision(runner(spark), PLACES, ["landing.releases"])["created"] == 0
    created = [s for s in spark.statements if s.startswith("CREATE TABLE")]
    assert len(created) == 30 and len(set(created)) == 30
    appendonly = [s for s in created if "delta.appendOnly" in s]
    assert len(appendonly) == 26  # 25 Bronze tables and the audit trail
    assert not [s for s in spark.statements if re.search(r"\b(DROP|REPLACE|TRUNCATE)\b", s)]


def test_provision_never_creates_a_catalog_or_uses_one_that_is_not_ours(tmp_path):
    spark = LocalSpark(tmp_path)
    spark.catalogs[CATALOG] = "someone else's"
    with pytest.raises(objects.ProvisionError, match="not created by this code"):
        tables.provision(runner(spark), PLACES, [])
    del spark.catalogs[CATALOG]
    with pytest.raises(objects.ProvisionError, match="does not exist"):
        tables.provision(runner(spark), PLACES, [])
    for name in RETIRED_CATALOGS:
        with pytest.raises(objects.ProvisionError, match="may not|not a catalog"):
            tables.provision(runner(spark), Places(name), [])
    assert not [s for s in spark.statements if s.startswith(("CREATE", "INSERT", "ALTER"))]


def test_record_values_travel_as_data_not_as_sql(tmp_path):
    spark = LocalSpark(tmp_path)
    tables.provision(runner(spark), PLACES, [])
    nasty = "x'); DROP TABLE y; --"
    audit.append(spark, runner(spark), PLACES, [("LOAD_STARTED", {"note": nasty})])
    assert not [s for s in spark.statements if "DROP TABLE y" in s]
    assert nasty in runner(spark)(f"SELECT details_json FROM {PLACES.events}")[0]["details_json"]


# ── the whole job: both steps ──
SMALL_STEPS = {
    "bronze1": {"parts": 2, "after": None, "loads": True},
    "bronze2": {"parts": 3, "after": "bronze1", "loads": True},
    "verify": {"parts": 3, "after": "bronze2", "loads": False},
}


def small_steps(patch, layout):
    """The real numbers belong to the real data; the small test data has its own."""
    two, three = rows_of(layout, 2), rows_of(layout, 3)
    for step, rows in {"bronze1": two, "bronze2": three, "verify": three}.items():
        patch.setitem(
            STEPS,
            step,
            {
                **SMALL_STEPS[step],
                "rows": sum(rows.values()),
                "payments": rows["payment_transaction"],
            },
        )


def run_job(spark, volumes, step):
    return job.main(
        ["--step", step, "--volumes-root", str(volumes), "--code-version", "abc1234"], spark=spark
    )


@pytest.fixture(scope="module")
def job_run(tmp_path_factory, made):
    volumes, layout = dataset(tmp_path_factory.mktemp("job"), made)
    spark = LocalSpark(volumes)
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(DATASETS["normal"], "recipe", "half")
        small_steps(patch, layout)
        done = {step: run_job(spark, volumes, step) for step in STEPS}
        wrong = {step: launch.problems(step, done[step]) for step in STEPS}
        wanted = {step: dict(STEPS[step]) for step in STEPS}
    return spark, layout, done, wrong, wanted


@pytest.mark.parametrize("step", ["bronze1", "bronze2"])
def test_both_steps_pass(job_run, step):
    found = job_run[2][step]
    assert job_run[3][step] == []
    assert found["status"] == "SUCCEEDED" and found["checks"]["failed"] == []
    assert found["second_load"]["rows_loaded"] == 0 and found["input_files_unchanged"] is True
    assert found["tables"] == 25 and found["total_rows"] == job_run[4][step]["rows"]


def test_the_second_step_adds_only_the_third_part(job_run):
    first, second = job_run[2]["bronze1"], job_run[2]["bronze2"]
    assert (first["published"], second["published"]) == ([1, 2], [3])
    wanted = job_run[4]
    assert second["rows_before"] == wanted["bronze1"]["rows"]
    assert second["load"]["rows_loaded"] == wanted["bronze2"]["rows"] - wanted["bronze1"]["rows"]
    assert second["earlier_batches"] > 0 and second["earlier_rows_unchanged"] is True
    assert second["audit_events"] > first["audit_events"]
    assert "practice_ok" not in second


def test_checking_only_loads_nothing_and_compares_every_row(job_run):
    found = job_run[2]["verify"]
    wanted = job_run[4]["verify"]
    assert job_run[3]["verify"] == []
    assert found["status"] == "SUCCEEDED" and found["proof_ok"] is True
    assert found["rows_compared"] == found["total_rows"] == wanted["rows"]
    assert found["bronze_rows_unchanged"] is True and found["input_files_unchanged"] is True
    assert "load" not in found and "published" not in found
    assert found["audit_events"] == job_run[2]["bronze2"]["audit_events"] + 1


def test_checking_only_adds_nothing_but_its_own_records(job_run):
    statements = job_run[0].statements
    start = max(i for i, s in enumerate(statements) if "aml_side" in s and "'f' AS `source_file`" in s)
    during = [s for s in statements[start:] if not s.startswith(("SELECT ", "DESCRIBE ", "SHOW "))]
    assert len(during) == 3
    for table in ("monitoring.data_quality_result", "monitoring.pipeline_run", "audit.platform_event"):
        assert sum(s.startswith(f"INSERT INTO {CATALOG}.{table} ") for s in during) == 1, table


def checked_after_loading(tmp_path, made, monkeypatch):
    volumes, layout = dataset(tmp_path, made)
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")
    small_steps(monkeypatch, layout)
    spark = LocalSpark(volumes)
    run_job(spark, volumes, "bronze1")
    run_job(spark, volumes, "bronze2")
    return spark, volumes


def test_checking_only_reports_a_changed_value_and_is_not_a_success(tmp_path, made, monkeypatch):
    spark, volumes = checked_after_loading(tmp_path, made, monkeypatch)
    table = PLACES.table("payment_transaction")
    spark.db.execute(f'DROP TRIGGER "{table} no UPDATE"')
    spark.db.execute(f'UPDATE "{table}" SET amount = amount || \'1\' WHERE rowid = 7')
    found = run_job(spark, volumes, "verify")
    assert found["status"] == "CHECKS_FAILED"
    assert found["checks"]["failed"] == [
        f"BLOCK bronze.payment_transaction_raw values_match_source: 1 of {found['payments']}"
    ]
    assert launch.problems("verify", found)
    runs = runner(spark)(f"SELECT run_status, pipeline_name FROM {PLACES.record('pipeline_run')}")
    assert {"run_status": "FAILED", "pipeline_name": "bronze_verification"} in runs


def test_checking_only_stops_when_the_comparison_cannot_fail(tmp_path, made, monkeypatch):
    spark, volumes = checked_after_loading(tmp_path, made, monkeypatch)
    monkeypatch.setattr(checks, "difference_query", lambda *a: "SELECT 0 AS missing, 0 AS extra")
    already = len(spark.statements)
    found = run_job(spark, volumes, "verify")
    assert found["status"] == "PROOF_FAILED" and launch.problems("verify", found)
    assert not [s for s in spark.statements[already:] if s.startswith("INSERT")]


@pytest.mark.parametrize(
    "key, value",
    [
        ("status", "CHECKS_FAILED"),
        ("proof_ok", False),
        ("proof_ok", "missing"),
        ("total_rows", 1),
        ("expected_rows", 1),
        ("payments", 1),
        ("tables", 24),
        ("rows_compared", 1),
        ("rows_compared", "missing"),
        ("checks", {"run": 352, "failed": ["BLOCK x values_match_source: 1 of 2"]}),
        ("checks", "missing"),
        ("bronze_rows_unchanged", False),
        ("earlier_batches", 0),
        ("input_files_unchanged", False),
        ("audit_events", 0),
    ],
)
def test_a_bad_or_missing_verification_result_is_not_a_success(job_run, monkeypatch, key, value):
    monkeypatch.setitem(STEPS, "verify", job_run[4]["verify"])
    summary = dict(job_run[2]["verify"])
    assert launch.problems("verify", summary) == []
    if value == "missing":
        del summary[key]
    else:
        summary[key] = value
    assert launch.problems("verify", summary)


def test_the_job_never_touches_the_answers_or_changes_what_exists(job_run):
    statements = job_run[0].statements
    assert len(statements) > 100
    assert not [s for s in statements if re.search(r"\.eval\.|/eval/|scenario", s)]
    for word in ("DROP ", "DELETE ", "TRUNCATE ", "OVERWRITE", "MERGE ", "VACUUM"):
        assert not [s for s in statements if word in s.upper()], word
    updates = [s for s in statements if s.startswith("UPDATE ")]
    assert len(updates) == 1 and f"{CATALOG}.bronze_test." in updates[0]
    for name in RETIRED_CATALOGS:
        assert not [s for s in statements if re.search(rf"{name}(?!\w)", s)]


def test_the_job_asks_for_each_tables_state_in_one_question(job_run):
    """Each question to Databricks takes seconds, so 25 tables are asked about at once."""
    combined = [s for s in job_run[0].statements if s.count(" UNION ALL SELECT '") == 24]
    assert len(combined) == 10  # each load step: 2 snapshots and 2 loads; checking only: 2 snapshots


def test_a_later_step_is_refused_when_the_earlier_one_is_missing(tmp_path, made, monkeypatch):
    volumes, layout = dataset(tmp_path, made)
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")
    small_steps(monkeypatch, layout)
    spark = LocalSpark(volumes)
    with pytest.raises((RuntimeError, release.ReleaseError), match="not complete|numbered"):
        run_job(spark, volumes, "bronze2")
    assert one(spark, f"SELECT count(*) AS n FROM {PLACES.table('customer')}") == 0


def stopped_then_finished(tmp_path, made, monkeypatch, step):
    """Runs the steps, stopping `step` while it loads payments, then runs that step again."""
    volumes, layout = dataset(tmp_path, made)
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")
    small_steps(monkeypatch, layout)
    spark = LocalSpark(volumes)
    if step == "bronze2":
        run_job(spark, volumes, "bronze1")
    real = spark._insert

    def stop_at_payments(full, statement):
        if full == PLACES.table("payment_transaction"):
            raise KeyboardInterrupt("the daily allowance ran out")
        return real(full, statement)

    spark._insert = stop_at_payments
    with pytest.raises(KeyboardInterrupt):
        run_job(spark, volumes, step)
    spark._insert = real
    return run_job(spark, volumes, step)


@pytest.mark.parametrize("step", ["bronze1", "bronze2"])
def test_a_step_that_stopped_part_way_can_be_run_again_and_passes(
    tmp_path, made, monkeypatch, step
):
    """Found in review: the second step refused to finish, and the first was judged as failed."""
    found = stopped_then_finished(tmp_path, made, monkeypatch, step)
    assert launch.problems(step, found) == []
    assert found["rows_before"] > (STEPS["bronze1"]["rows"] if step == "bronze2" else 0)
    assert found["load"]["rows_loaded"] > 0 and found["earlier_rows_unchanged"] is True


def test_the_second_step_is_refused_when_an_earlier_file_is_only_partly_there(
    tmp_path, made, monkeypatch
):
    volumes, layout = dataset(tmp_path, made)
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")
    small_steps(monkeypatch, layout)
    spark = LocalSpark(volumes)
    run_job(spark, volumes, "bronze1")
    table = f'"{PLACES.table("customer")}"'
    spark.db.execute(f'DROP TRIGGER "{PLACES.table("customer")} no DELETE"')
    spark.db.execute(f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} LIMIT 1)")
    with pytest.raises(RuntimeError, match="not complete"):
        run_job(spark, volumes, "bronze2")


def test_a_load_whose_records_cannot_be_written_is_recorded_as_failed(tmp_path, made):
    setup = Setup(tmp_path, made, parts=1)
    real = loader.Load.record

    def no_batch_records(self, name, rows):
        if name == "ingest_batch" and rows:
            raise RuntimeError("the table refused the rows")
        real(self, name, rows)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(loader.Load, "record", no_batch_records)
        with pytest.raises(RuntimeError, match="refused the rows"):
            setup.load()
    assert [r["run_status"] for r in setup.records("pipeline_run")] == ["FAILED"]


def test_a_failed_practice_stops_before_any_real_data_is_loaded(tmp_path, made, monkeypatch):
    volumes, layout = dataset(tmp_path, made)
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")
    small_steps(monkeypatch, layout)
    monkeypatch.setattr(practice, "_refuses_changes", lambda *a: False)
    spark = LocalSpark(volumes)
    found = run_job(spark, volumes, "bronze1")
    assert found["status"] == "PRACTICE_FAILED" and found["practice_ok"] is False
    assert one(spark, f"SELECT count(*) AS n FROM {PLACES.table('customer')}") == 0
    assert not list((volumes / CATALOG / "landing" / "releases").glob("*.json"))
    assert launch.problems("bronze1", found)


def test_the_steps_hold_the_real_sizes_of_the_normal_data():
    """These numbers judge the real run; they come from the data accepted in Databricks."""
    assert list(STEPS) == ["bronze1", "bronze2", "verify"]
    assert STEPS["bronze1"] == {
        "parts": 2, "after": None, "rows": 160_363, "payments": 80_000, "loads": True
    }
    assert STEPS["bronze2"] == {
        "parts": 3, "after": "bronze1", "rows": 240_363, "payments": 120_000, "loads": True
    }
    assert STEPS["verify"] == {
        "parts": 3, "after": "bronze2", "rows": 240_363, "payments": 120_000, "loads": False
    }
    assert RECIPES[DATASETS["normal"]["recipe"]] == NORMAL_HALF
    assert STEPS["bronze2"]["payments"] == NORMAL_HALF.payments * STEPS["bronze2"]["parts"]
    assert VOLUMES["landing"] == "files"


# ── the launcher ──
@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def forbidden_client():
    raise AssertionError("a Databricks client was created")


def test_showing_the_plan_uses_no_network_and_no_secret(no_network, capsys):
    assert launch.main(["show"], client_factory=forbidden_client) == 0
    assert "bronze/job.py" in capsys.readouterr().out


@pytest.mark.parametrize("step", ["bronze1", "bronze2", "verify"])
def test_nothing_happens_without_the_confirmation_flag(no_network, tmp_path, capsys, step):
    record = tmp_path / "runs.json"
    assert launch.main(["run", "--step", step], client_factory=forbidden_client, record=record) == 2
    assert "Nothing was done" in capsys.readouterr().out and not record.exists()


def test_the_run_request_is_one_time_without_retries_and_starts_the_bronze_job():
    body = launch.run_request("/Workspace/x", "bronze1", "abc", 1, "standard")
    task = body["tasks"][0]
    assert task["max_retries"] == 0 and task["disable_auto_optimization"] is True
    assert task["spark_python_task"]["python_file"] == "/Workspace/x/aml_platform/bronze/job.py"
    assert task["spark_python_task"]["parameters"] == [
        "--root", "/Workspace/x", "--step", "bronze1", "--code-version", "abc"
    ]
    assert "schedule" not in json.dumps(body) and body["timeout_seconds"] == 1800
    assert len(body["idempotency_token"]) <= 64
    assert "aml_platform/bronze/job.py" in shared.files_to_upload()


def test_bronze_keeps_its_own_record_of_runs():
    assert launch.RECORD.name == "databricks_bronze_runs.json"
    assert launch.RECORD != shared.RECORD


class FakeDatabricks:
    def __init__(self, log="", state=("TERMINATED", "SUCCESS", "")):
        self.log, self.state, self.requests = log, state, []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, **kwargs):
        self.requests.append((method, path, kwargs))
        body = {}
        if path.endswith("/Me"):
            body = {"userName": "someone@example.com"}
        elif path.endswith("/submit"):
            body = {"run_id": 11}
        elif path.endswith("/runs/get"):
            life, result, message = self.state
            body = {
                "state": {"life_cycle_state": life, "result_state": result, "state_message": message},
                "tasks": [{"run_id": 22}],
            }
        elif path.endswith("/get-output"):
            body = {"logs": self.log}
        return type("Answer", (), {"status_code": 200, "json": lambda self: body})()

    def count(self, ending):
        return sum(path.endswith(ending) for _, path, _ in self.requests)


def go(tmp_path, client, step="bronze1"):
    return launch.main(
        ["run", "--step", step, "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        sleep=lambda seconds: None,
    )


def log_of(summary) -> str:
    return f"AML_SUMMARY_BEGIN\n{json.dumps(summary)}\nAML_SUMMARY_END"


def test_a_good_run_is_submitted_once_and_recorded(tmp_path, job_run, monkeypatch, capsys):
    monkeypatch.setitem(STEPS, "bronze1", job_run[4]["bronze1"])
    client = FakeDatabricks(log=log_of(job_run[2]["bronze1"]))
    assert go(tmp_path, client) == 0
    assert client.count("/submit") == 1
    (saved,) = shared.read_record(tmp_path / "runs.json")
    assert (saved["step"], saved["outcome"]) == ("bronze1", "succeeded")
    paths = [k["json"]["path"] for _, p, k in client.requests if p.endswith("/import")]
    assert all(p.startswith("/Users/someone@example.com/aml_platform_bronze/") for p in paths)
    assert "someone@example.com" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "step, key, value",
    [
        ("bronze1", "status", "PARTIAL"),
        ("bronze1", "status", "PRACTICE_FAILED"),
        ("bronze1", "practice_ok", False),
        ("bronze1", "practice_ok", "missing"),
        ("bronze1", "load", "missing"),
        ("bronze1", "second_load", {"status": "SUCCEEDED", "rows_loaded": 5, "new_files": 1}),
        ("bronze1", "second_load", "missing"),
        ("bronze1", "total_rows", 1),
        ("bronze1", "expected_rows", 1),
        ("bronze1", "payments", 1),
        ("bronze1", "tables", 24),
        ("bronze1", "rows_before", 7),
        ("bronze1", "rows_compared", 1),
        ("bronze2", "rows_compared", "missing"),
        ("bronze1", "rows_before", "missing"),
        ("bronze1", "checks", {"run": 327, "failed": ["BLOCK x row_count: 1 of 1"]}),
        ("bronze1", "checks", {"run": 0, "failed": []}),
        ("bronze1", "checks", "missing"),
        ("bronze1", "input_files_unchanged", False),
        ("bronze1", "input_files", 0),
        ("bronze1", "audit_events", 0),
        ("bronze2", "earlier_rows_unchanged", False),
        ("bronze2", "earlier_batches", 0),
    ],
)
def test_a_bad_or_missing_result_is_not_a_success(job_run, monkeypatch, step, key, value):
    monkeypatch.setitem(STEPS, step, job_run[4][step])
    summary = dict(job_run[2][step])
    assert launch.problems(step, summary) == []
    if value == "missing":
        del summary[key]
    else:
        summary[key] = value
    assert launch.problems(step, summary)


def test_a_run_with_failed_checks_blocks_the_next_one(tmp_path, job_run, monkeypatch):
    monkeypatch.setitem(STEPS, "bronze1", job_run[4]["bronze1"])
    bad = {**job_run[2]["bronze1"], "total_rows": 1}
    assert go(tmp_path, FakeDatabricks(log=log_of(bad))) == 1
    second = FakeDatabricks()
    assert go(tmp_path, second) == 2 and second.requests == []


@pytest.mark.parametrize(
    "history, step, message",
    [
        ([], "bronze2", "before 'bronze2'"),
        ([{"step": "bronze1", "outcome": "succeeded"}], "verify", "before 'verify'"),
        ([{"step": "bronze1", "outcome": "succeeded"}], "bronze1", "already succeeded"),
        ([{"step": "bronze1", "outcome": "failed"}] * 2, "bronze1", "limit"),
        ([{"step": "bronze1", "outcome": "quota"}], "bronze1", "usage quota"),
        ([{"step": "bronze1", "outcome": "unknown"}], "bronze1", "could not be followed"),
    ],
)
def test_the_limits_and_order_are_enforced_before_anything_is_sent(
    tmp_path, capsys, history, step, message
):
    (tmp_path / "runs.json").write_text(json.dumps(history))
    client = FakeDatabricks()
    assert go(tmp_path, client, step) == 2
    assert message in capsys.readouterr().out and client.requests == []


def test_the_rehearsal_refuses_to_write_over_a_folder(tmp_path):
    from aml_platform.bronze import local

    with pytest.raises(StandInError, match="already exists"):
        local.rehearse(tmp_path / "data", tmp_path)


def test_the_marker_of_our_catalog_is_what_the_stand_in_uses(tmp_path):
    assert LocalSpark(tmp_path).catalogs[CATALOG] == MARKER
