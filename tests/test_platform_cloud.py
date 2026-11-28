"""The Databricks part of the platform, tested with a PRETEND Spark and a PRETEND Databricks.

These show the program's own logic: what it creates, refuses, skips and reports. They cannot show that
real Spark or Databricks accept any of it. That is first seen in a real, separately approved run.
"""

import json
import re
import socket
import sqlite3
import sys
import types
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.cloud import (
    DATASETS,
    LARGEST_APPROVED_CUSTOMERS,
    MARKER,
    RETIRED_CATALOGS,
    STEPS,
    canary,
    job,
    launch,
    objects,
    spark_checks,
)
from aml_platform.cloud.spark_sink import SparkSink
from aml_platform.generator import writer
from aml_platform.generator.config import HALF_PART, NORMAL_HALF, RECIPES, GeneratorConfig
from aml_platform.generator.storage import Layout, parquet_bytes, read_rows
from aml_platform.quality import checks, loader
from aml_platform.quality.report import run_checks, save_results
from aml_platform.quality.sql_rules import (
    one_pass_query,
    row_conditions,
    set_rule_queries,
    table_rule_queries,
)

PILOT = GeneratorConfig()
CATALOG = DATASETS["normal"]["catalog"]
ROOT = Path(__file__).resolve().parents[1]


# ── a pretend Spark ──
class Row(dict):
    def asDict(self):
        return dict(self)


class Result:
    def __init__(self, rows):
        self.rows = [Row(r) for r in rows]

    def collect(self):
        return self.rows


class Frame:
    def __init__(self, spark, data, columns):
        self.spark, self.data, self.columns, self.how = spark, data, columns, None
        self.write = self

    def coalesce(self, parts):
        assert parts == 1
        return self

    def mode(self, how):
        # The names real serverless Spark accepted. It refused "errorifexists" on the first run (C-038).
        if how not in ("append", "overwrite", "error", "ignore"):
            raise RuntimeError(f"[UNSUPPORTED_OPERATION] {how} is not supported.")
        assert how == "error", f"Spark was told to {how}: existing data must never be replaced"
        self.how = how
        return self

    def parquet(self, path):
        folder = Path(path)
        if self.how == "error" and folder.exists() and any(folder.iterdir()):
            raise RuntimeError("path already exists")
        folder.mkdir(parents=True, exist_ok=True)
        rows = [dict(zip(self.columns, values, strict=True)) for values in self.data]
        if self.spark.lose_a_row and rows:
            rows = rows[:-1]
        (folder / "part-00000-pretend-c000.snappy.parquet").write_bytes(
            parquet_bytes(rows, self.columns)
        )
        (folder / "_SUCCESS").write_bytes(b"")

    def createOrReplaceTempView(self, name):
        self.spark.incoming = list(self.data)


class FakeSpark:
    """Remembers every statement. Raises on any statement it does not know, so surprises fail a test."""

    version = "pretend"

    def __init__(self, volumes: Path, catalogs: dict | None = None):
        self.volumes, self.catalogs = volumes, dict(catalogs or {"workspace": "", "system": ""})
        self.tables, self.constraints, self.statements = {}, {}, []
        # failing: (view, text inside a condition or query) -> the number of failing rows to report
        self.incoming, self.failing, self.lose_a_row = [], {}, False
        self.view_folders, self.view_feeds, self.blind_to = {}, {}, set()
        self.canary = sqlite3.connect(":memory:")

    def _view_rows(self, view: str, folders: set[int] | None = None) -> int:
        """Rows of a pretend view, counted from the real files, optionally from some folders only."""
        base = Path(self.view_folders[self.view_feeds[view]])
        return sum(
            len(read_rows(path))
            for path in base.glob("batch=*/*.parquet")
            if folders is None or int(path.parent.name.split("=")[1]) in folders
        )

    def _planted(self, view: str, text: str) -> int:
        return next(
            (n for (where, part), n in self.failing.items() if where == view and part in text), 0
        )

    def _one_pass(self, statement: str):
        view = re.search(r" FROM (\w+)(?: WHERE .*)?$", statement)[1]
        chosen = re.search(r"WHERE `aml_batch` IN \(([\d, ]+)\)$", statement)
        folders = {int(n) for n in chosen[1].split(",")} if chosen else None
        row = {"rows_checked": self._view_rows(view, folders)}
        pattern = r"coalesce\(sum\(CASE WHEN (.*?) THEN 1 ELSE 0 END\), 0\) AS (r\d+)"
        for condition, name in re.findall(pattern, statement):
            row[name] = self._planted(view, condition)
        return Result([row])

    def _canary(self, statement: str):
        """The bad-row proof is REALLY run, in SQLite. Only the text-to-number step is imitated."""
        if statement.startswith("CREATE OR REPLACE TEMP VIEW canary_child"):
            self.canary.execute("DROP TABLE IF EXISTS canary_child")
            self.canary.execute("CREATE TABLE canary_child (id, code, parent_id, amount, aml_invalid)")
            for row_id, code, parent, text in canary.ROWS:
                number = float(text) if re.fullmatch(r"-?\d+(\.\d+)?", text) else None
                self.canary.execute(
                    "INSERT INTO canary_child VALUES (?, ?, ?, ?, ?)",
                    (row_id, code, parent, number, int(number is None)),
                )
            return Result([])
        if statement.startswith("CREATE OR REPLACE TEMP VIEW "):
            name = statement.split()[5]
            self.canary.execute(f"DROP VIEW IF EXISTS {name}")
            self.canary.execute(statement.replace("OR REPLACE TEMP ", ""))
            return Result([])
        cursor = self.canary.execute(statement)
        names = [column[0] for column in cursor.description]
        row = dict(zip(names, cursor.fetchone()))
        if statement.startswith("SELECT count(*) AS rows_checked"):
            _, rule_ids = canary.rule_queries()[0]
            for number, rule_id in enumerate(rule_ids):
                if rule_id in self.blind_to:
                    row[f"r{number}"] = 0
        else:
            for rule_id, query in canary.rule_queries()[1]:
                if rule_id in self.blind_to and query == statement:
                    row = {name: 0 for name in row}
        return Result([row])

    def createDataFrame(self, data, schema):
        return Frame(self, data, re.findall(r"`([^`]+)` STRING", schema))

    @staticmethod
    def _file_rows(folder: str) -> int:
        return sum(len(read_rows(p)) for p in Path(folder).rglob("*.parquet"))

    def sql(self, statement):
        self.statements.append(statement)
        if statement == "SHOW CATALOGS":
            return Result([{"catalog": name} for name in self.catalogs])
        if found := re.fullmatch(r"DESCRIBE CATALOG EXTENDED (\S+)", statement):
            return Result([{"info_name": "Comment", "info_value": self.catalogs[found[1]]}])
        if found := re.fullmatch(r"CREATE CATALOG (\S+) COMMENT '(.*)'", statement):
            assert found[1] not in self.catalogs
            self.catalogs[found[1]] = found[2]
            return Result([])
        if statement.startswith("CREATE SCHEMA IF NOT EXISTS "):
            return Result([])
        if found := re.fullmatch(r"CREATE VOLUME IF NOT EXISTS (\S+)", statement):
            self.volumes.joinpath(*found[1].split(".")).mkdir(parents=True, exist_ok=True)
            return Result([])
        if found := re.fullmatch(r"SHOW TABLES IN (\S+)", statement):
            return Result(
                [
                    {"tableName": t.rsplit(".", 1)[1]}
                    for t in self.tables
                    if t.rsplit(".", 1)[0] == found[1]
                ]
            )
        if found := re.match(r"CREATE TABLE (\S+) \(", statement):
            assert found[1] not in self.tables, "a table was created twice"
            self.tables[found[1]], self.constraints[found[1]] = set(), set()
            return Result([])
        if found := re.fullmatch(r"SHOW TBLPROPERTIES (\S+)", statement):
            return Result(
                [{"key": f"delta.constraints.{c}", "value": ""} for c in self.constraints[found[1]]]
            )
        if found := re.match(r"ALTER TABLE (\S+) ADD CONSTRAINT (\S+) CHECK \(", statement):
            self.constraints[found[1]].add(found[2])
            return Result([])
        if found := re.match(
            r"INSERT INTO (\S+) SELECT .* FROM parquet\.`([^`]+)` AS s WHERE NOT EXISTS",
            statement,
            re.DOTALL,
        ):
            self.tables[found[1]] |= {(found[2], n) for n in range(self._file_rows(found[2]))}
            return Result([])
        if found := re.match(
            r"INSERT INTO (\S+) SELECT .* FROM incoming_results s WHERE NOT EXISTS",
            statement,
            re.DOTALL,
        ):
            self.tables[found[1]] |= set(self.incoming)
            return Result([])
        if found := re.fullmatch(r"SELECT count\(\*\) AS n FROM parquet\.`([^`]+)`", statement):
            return Result([{"n": self._file_rows(found[1])}])
        if found := re.fullmatch(r"SELECT count\(\*\) AS n FROM (aml_platform\w*\.\S+)", statement):
            return Result([{"n": len(self.tables[found[1]])}])
        if found := re.fullmatch(r"DESCRIBE DETAIL (\S+)", statement):
            return Result([{"sizeInBytes": 100 + len(self.tables[found[1]])}])
        if "canary" in statement:
            return self._canary(statement)
        if found := re.fullmatch(
            r"CREATE OR REPLACE TEMP VIEW (raw_\w+) AS SELECT \* FROM parquet\.`([^`]+)`", statement
        ):
            self.view_folders[found[1]] = found[2]
            return Result([])
        if statement.startswith("CREATE OR REPLACE TEMP VIEW "):
            view = statement.split()[5]
            self.view_feeds[view] = re.search(r"FROM (raw_\w+) r", statement)[1]
            return Result([])
        if statement.startswith("SELECT count(*) AS rows_checked"):
            return self._one_pass(statement)
        if found := re.fullmatch(r"SELECT count\(\*\) FROM (silver_\w+|eval_\w+)", statement):
            return Result([{"count(1)": self._view_rows(found[1])}])
        if statement.startswith(("SELECT count(*) FROM ", "SELECT coalesce(sum(n - 1), 0)")):
            view = re.search(r"FROM ((?:silver|eval)_\w+)", statement)[1]
            return Result([{"count(1)": self._planted(view, statement)}])
        raise AssertionError(f"unexpected statement: {statement[:200]}")


@pytest.fixture(scope="module")
def local_pilot(tmp_path_factory):
    out = tmp_path_factory.mktemp("local")
    summary = writer.generate(PILOT, out)
    return out, summary["fingerprint"]


def split_layout(base: Path) -> Layout:
    return Layout(base / "landing_volume", base / "private_volume", atomic=False)


@pytest.fixture(scope="module")
def spark_pilot(tmp_path_factory):
    """The pilot written through the Spark writer into two separate places: stopped after 2 batches, then finished."""
    base = tmp_path_factory.mktemp("spark")
    spark, layout = FakeSpark(base / "volumes"), split_layout(base)
    first = writer.generate(PILOT, layout, stop_after=2, sink=SparkSink(spark))
    second = writer.generate(PILOT, layout, sink=SparkSink(spark))
    return layout, first, second


# ── the Spark writer and the two storage places ──
def test_the_spark_writer_gives_the_same_data_as_the_laptop_writer(local_pilot, spark_pilot):
    assert spark_pilot[2]["fingerprint"] == local_pilot[1]


def test_restarting_with_the_spark_writer_skips_finished_batches(spark_pilot):
    _, first, second = spark_pilot
    assert (first["status"], first["written"]) == ("PARTIAL", [0, 1])
    assert (second["status"], second["skipped"], second["written"]) == (
        "SUCCEEDED",
        [0, 1],
        [2, 3, 4],
    )


def test_the_input_volume_holds_only_the_feeds(spark_pilot):
    """Receipts and run settings say things about the answers, so they must be in the private place."""
    layout = spark_pilot[0]
    assert {p.name for p in layout.landing.iterdir()} == set(model.feed_columns())
    names = [
        p.relative_to(layout.landing).as_posix() for p in layout.landing.rglob("*") if p.is_file()
    ]
    assert not [
        n
        for n in names
        if re.search(r"scenario|receipt|run_config|eval|_checkpoints|monitoring", n)
    ]
    assert (layout.private / "run_config.json").is_file() and (
        layout.private / "_checkpoints"
    ).is_dir()
    assert {p.name for p in (layout.private / "eval").iterdir()} == set(model.ANSWER_TABLES)


def test_the_full_checker_works_on_the_two_places(spark_pilot):
    outcome = run_checks(spark_pilot[0])
    assert outcome.usable and not outcome.failed_rules and len(outcome.findings) == 144


def test_a_file_edited_in_a_volume_is_noticed(tmp_path):
    spark, layout = FakeSpark(tmp_path / "v"), split_layout(tmp_path)
    writer.generate(PILOT, layout, sink=SparkSink(spark))
    victim = next((layout.landing / "customer").glob("batch=0001/*.parquet"))
    victim.write_bytes(victim.read_bytes() + b"x")
    with pytest.raises(writer.OutputError, match="changed after it was written"):
        writer.verify_dataset(layout, PILOT)


def test_a_writer_that_loses_a_row_is_caught(tmp_path):
    spark, layout = FakeSpark(tmp_path / "v"), split_layout(tmp_path)
    spark.lose_a_row = True
    with pytest.raises(writer.OutputError, match="the files hold"):
        writer.generate(PILOT, layout, sink=SparkSink(spark))
    assert not writer.receipt_path(layout, 0).exists()


def test_input_files_that_are_not_ours_are_never_overwritten(tmp_path):
    layout = split_layout(tmp_path)
    layout.landing.mkdir(parents=True)
    (layout.landing / "someone_elses.txt").write_text("keep")
    with pytest.raises(writer.OutputError, match="not empty"):
        writer.generate(PILOT, layout, sink=SparkSink(FakeSpark(tmp_path / "v")))
    assert [p.name for p in layout.landing.iterdir()] == [
        "someone_elses.txt"
    ] and not layout.private.exists()


def test_the_pretend_spark_refuses_the_word_real_spark_refused(tmp_path):
    """The first real run failed here: the pretend Spark had required the very word real Spark refuses."""
    frame = FakeSpark(tmp_path).createDataFrame([("x",)], "`a` STRING")
    with pytest.raises(RuntimeError, match="errorifexists is not supported"):
        frame.mode("errorifexists")


def test_the_spark_writer_will_not_replace_a_folder_that_has_data(tmp_path):
    layout, sink = split_layout(tmp_path), SparkSink(FakeSpark(tmp_path / "v"))
    sink.write(layout, "landing/ref_country/batch=0000", [{"a": "1"}], ["a"])
    with pytest.raises(RuntimeError, match="already exists"):
        sink.write(layout, "landing/ref_country/batch=0000", [{"a": "2"}], ["a"])


# ── creating objects: only what the plan lists, never anything destructive ──
def runner(spark):
    return job.sql_runner(spark)


def test_a_new_workspace_gets_exactly_the_planned_objects(tmp_path):
    spark = FakeSpark(tmp_path)
    assert objects.provision(runner(spark), CATALOG, create_catalog=True) == "catalog created"
    assert spark.catalogs[CATALOG] == MARKER
    assert sorted(spark.tables) == sorted(
        f"{CATALOG}.{n}" for n in (*objects.ANSWER_TABLES, *objects.RESULT_TABLES)
    )
    assert [s for s in spark.statements if s.startswith("CREATE VOLUME")] == [
        f"CREATE VOLUME IF NOT EXISTS {CATALOG}.landing.files",
        f"CREATE VOLUME IF NOT EXISTS {CATALOG}.eval.generator_files",
    ]
    assert not any(".bronze" in s or ".silver." in s or ".gold" in s for s in spark.statements)
    for name in spark.tables:
        wanted = len(model.tables()[name.removeprefix(f"{CATALOG}.")]["checks"])
        assert len(spark.constraints[name]) == wanted


def test_running_setup_again_creates_nothing_twice(tmp_path):
    spark = FakeSpark(tmp_path)
    objects.provision(runner(spark), CATALOG, create_catalog=True)
    before = len(spark.statements)
    assert (
        objects.provision(runner(spark), CATALOG, create_catalog=False)
        == "catalog already made by this code"
    )
    again = spark.statements[before:]
    assert not any(s.startswith(("CREATE CATALOG", "CREATE TABLE", "ALTER TABLE")) for s in again)


def test_a_table_left_without_its_rules_gets_them(tmp_path):
    """A run can stop between creating a table and adding its CHECK rules."""
    spark = FakeSpark(tmp_path)
    objects.provision(runner(spark), CATALOG, create_catalog=True)
    name = f"{CATALOG}.eval.scenario"
    spark.constraints[name].clear()
    objects.provision(runner(spark), CATALOG, create_catalog=False)
    assert len(spark.constraints[name]) == len(model.tables()["eval.scenario"]["checks"])


@pytest.mark.parametrize(
    "catalogs, create, message",
    [
        ({CATALOG: "someone else's catalog"}, True, "was not created by this code"),
        ({"aml_platform_prod": ""}, True, "unexpected catalog"),
        ({"workspace": ""}, False, "does not exist"),
    ],
)
def test_setup_refuses_anything_that_is_not_ours(tmp_path, catalogs, create, message):
    spark = FakeSpark(tmp_path, catalogs)
    with pytest.raises(objects.ProvisionError, match=message):
        objects.provision(runner(spark), CATALOG, create_catalog=create)
    assert not any(s.startswith(("CREATE", "ALTER", "INSERT")) for s in spark.statements)


@pytest.mark.parametrize("name", [*RETIRED_CATALOGS, "workspace", "aml_platform_prod"])
def test_the_retired_catalog_and_foreign_catalogs_can_never_be_used(tmp_path, name):
    spark = FakeSpark(tmp_path, {name: MARKER})
    with pytest.raises(objects.ProvisionError, match="not a catalog this code may use"):
        objects.provision(runner(spark), name, create_catalog=True)
    assert spark.statements == []


def test_the_retired_catalog_may_exist_and_is_left_alone(tmp_path):
    spark = FakeSpark(tmp_path, {name: MARKER for name in RETIRED_CATALOGS})
    objects.provision(runner(spark), CATALOG, create_catalog=True)
    for name in RETIRED_CATALOGS:
        assert not [s for s in spark.statements if re.search(rf"{name}(?!\w)", s)], name


def test_the_three_earlier_test_catalogs_are_retired():
    assert set(RETIRED_CATALOGS) == {
        "aml_platform_dev",
        "aml_platform_dev2_parts",
        "aml_platform_dev2_whole",
    }
    assert CATALOG not in RETIRED_CATALOGS


# ── the whole job: the three steps ──
# Most tests run the steps on the small "half" TEST recipe, which is quick to make: what they test
# is how the job behaves. The real normal data goes through every step once, in normal_run below.
@pytest.fixture(scope="module")
def half_expected(tmp_path_factory):
    """Number of parts -> the data's fingerprint, made on 'this computer' (saved batch by batch)."""
    base = tmp_path_factory.mktemp("expected")
    return {
        parts: writer.generate(HALF_PART, base / str(parts), parts=parts)["fingerprint"]
        for parts in (1, 2, 3)
    }


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setitem(DATASETS["normal"], "recipe", "half")


def run_job(spark, volumes, step, fingerprint=None):
    options = ["--step", step, "--volumes-root", str(volumes), "--code-version", "abc1234"]
    if fingerprint:
        options += ["--expect-fingerprint", fingerprint]
    return job.main(options, spark=spark)


@pytest.fixture(scope="module")
def job_run(tmp_path_factory, half_expected):
    volumes = tmp_path_factory.mktemp("volumes")
    spark = FakeSpark(
        volumes, {"workspace": "", "system": "", **{name: MARKER for name in RETIRED_CATALOGS}}
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(DATASETS["normal"], "recipe", "half")
        done = {
            step: run_job(spark, volumes, step, half_expected[STEPS[step]["parts"]])
            for step in STEPS
        }
    return spark, job.layout_for(str(volumes), CATALOG), done


@pytest.mark.parametrize("step", ["normal1", "normal2", "normal3"])
def test_every_step_passes_and_gives_the_same_data_as_the_laptop(job_run, half_expected, step):
    found = job_run[2][step]
    assert launch.problems(step, found) == []
    assert found["same_data_as_laptop"] is True
    assert found["fingerprint"] == half_expected[STEPS[step]["parts"]]
    # 399 rules before, plus the three "no two customers share" rules
    assert found["full_checker"]["rules_passed"] == found["full_checker"]["rules_run"] == 402
    assert found["spark_checks"]["run"] == 358 and found["checks_can_fail"] is True
    assert found["bad_row_counts"] == canary.EXPECTED


@pytest.mark.parametrize("step, saves", [("normal1", 28), ("normal2", 23), ("normal3", 23)])
def test_each_table_is_saved_once_per_part(job_run, step, saves):
    """Batch by batch the same data took 98 saves for two groups of 500, and 92 for a later part."""
    assert job_run[2][step]["saves"] == saves


def test_adding_the_second_part_changes_no_earlier_file(job_run):
    first, second = job_run[2]["normal1"], job_run[2]["normal2"]
    assert first["earlier_files"] == 0 and second["earlier_files"] > 0
    assert second["earlier_files_unchanged"] is True
    assert (first["accepted_parts"], second["accepted_parts"]) == ([1], [1, 2])
    assert (second["written"], second["skipped"]) == ([3, 4], [0, 1, 2])


def test_adding_the_third_part_changes_no_file_of_the_first_two(job_run):
    second, third = job_run[2]["normal2"], job_run[2]["normal3"]
    assert third["earlier_files"] > second["earlier_files"]
    assert third["earlier_files_unchanged"] is True
    assert third["accepted_parts"] == [1, 2, 3]
    assert (third["written"], third["skipped"]) == ([5, 6], [0, 1, 2, 3, 4])
    assert third["spark_checks"]["row_rules_judged_folders"] == [5]
    assert third["spark_checks"]["data_questions"] == 121


def test_a_changed_earlier_file_is_reported_not_assumed_away(small, tmp_path, monkeypatch):
    """The claim "nothing old changed" must come from comparing, so a difference has to show up."""
    spark = FakeSpark(tmp_path)
    run_job(spark, tmp_path, "normal1")
    real, calls = job.frozen_files, []

    def second_look_differs(layout):
        found = real(layout)
        calls.append(1)
        if len(calls) == 2:
            found[next(iter(found))] = "a different fingerprint"
        return found

    monkeypatch.setattr(job, "frozen_files", second_look_differs)
    summary = run_job(spark, tmp_path, "normal2")
    assert summary["earlier_files_unchanged"] is False
    assert "adding the part changed an earlier file" in launch.problems("normal2", summary)


def test_the_files_watched_for_changes_include_data_receipts_and_acceptance(job_run):
    names = [name.replace("\\", "/") for name in job.frozen_files(job_run[1])]
    for wanted in ("/landing/files/", "/_checkpoints/", "/_accepted/", "/eval/", ".parquet"):
        assert any(wanted in name for name in names), wanted


def test_adding_a_part_judges_row_rules_on_the_new_rows_only(job_run):
    first, second = (job_run[2][s]["spark_checks"] for s in ("normal1", "normal2"))
    assert first["row_rules_judged_folders"] is None
    assert second["row_rules_judged_folders"] == [3]


def test_the_row_rules_really_judge_only_the_new_rows(job_run):
    """Checking what the job says it judged missed a filter that was never put into the query."""
    spark, layout = job_run[0], job_run[1]

    def judged(folders) -> int:
        results = spark_checks.run(runner(spark), layout, HALF_PART, 3, folders)
        assert [r for r in results if not r.passed] == []
        return next(
            r.rows_checked
            for r in results
            if (r.table, r.rule_id) == ("silver.payment_transaction", "check:1")
        )

    assert (judged(None), judged([3])) == (15000, 5000)


def test_the_checks_ask_far_fewer_questions_of_the_data(job_run):
    """30 one-pass questions, 88 for ids and links; adding a part counts 3 whole tables as well.
    Before step B the same 358 results took 381 questions."""
    assert job_run[2]["normal1"]["spark_checks"]["data_questions"] == 118
    assert job_run[2]["normal2"]["spark_checks"]["data_questions"] == 121


def test_every_stage_is_timed(job_run):
    found = job_run[2]["normal2"]
    assert set(found["writing_seconds"]) == {
        "build",
        "save",
        "measure_files",
        "spark_write",
        "read_back",
    }
    stages = {"create_objects", "write", "load_answers", "spark_checks", "full_checker"}
    assert stages <= set(found["stage_seconds"])
    assert set(found["peak_memory_mb"]) == set(found["stage_seconds"])
    assert found["customer_groups_written"] == 2 and found["seconds_per_customer_group"] >= 0


def test_peak_memory_is_read_where_the_system_can_tell(monkeypatch):
    reported = types.SimpleNamespace(ru_maxrss=2048 * 1024)  # Linux reports kilobytes
    fake = types.SimpleNamespace(RUSAGE_SELF=0, getrusage=lambda who: reported)
    monkeypatch.setitem(sys.modules, "resource", fake)
    assert job.peak_memory_mb() == 2048


def test_peak_memory_is_unknown_rather_than_made_up(monkeypatch):
    monkeypatch.setitem(sys.modules, "resource", None)  # importing it now fails
    assert job.peak_memory_mb() is None


def test_each_stage_writes_its_time_and_memory_to_the_log_as_it_ends(monkeypatch, capsys):
    """If a run stops for lack of memory, the log must show how far it got."""
    monkeypatch.setattr(job, "peak_memory_mb", lambda: 321)
    watch = job.Stopwatch()
    watch.time("write", lambda: None)
    assert watch.memory == {"write": 321}
    text = capsys.readouterr().out
    assert "stage write: " in text and "peak memory 321 MB" in text


def test_the_answers_of_every_part_are_loaded(job_run):
    loaded = [job_run[2][step]["answer_table_rows"]["eval.scenario"] for step in STEPS]
    assert loaded == [72, 144, 216]


def test_the_report_is_written_in_the_private_place(job_run):
    layout = job_run[1]
    for step in STEPS:
        report = (layout.private / "reports" / f"databricks_report_{step}.md").read_text(
            encoding="utf-8"
        )
        assert "inside Databricks" in report
    assert not list(layout.landing.rglob("*.md"))


def test_the_job_never_drops_deletes_overwrites_or_touches_the_retired_catalog(job_run):
    statements = [s.upper() for s in job_run[0].statements]
    assert len(statements) > 300
    for word in ("DROP ", "DELETE ", "TRUNCATE ", "OVERWRITE", "UPDATE ", "MERGE ", "VACUUM"):
        assert not [s for s in statements if word in s], word
    assert all("TEMP VIEW" in s for s in statements if "OR REPLACE" in s)
    written = [
        s for s in statements if s.startswith(("CREATE CATALOG", "CREATE TABLE", "INSERT", "ALTER"))
    ]
    assert all(CATALOG.upper() in s for s in written)
    for name in RETIRED_CATALOGS:
        assert not [s for s in statements if re.search(rf"{name.upper()}(?!\w)", s)], name


def test_different_data_is_reported_and_does_not_stop_the_run(small, tmp_path):
    found = run_job(FakeSpark(tmp_path), tmp_path, "normal1", "0" * 64)
    assert found["same_data_as_laptop"] is False


def test_a_failing_spark_check_is_reported_and_nothing_is_accepted(small, tmp_path):
    spark = FakeSpark(tmp_path)
    spark.failing = {("silver_account", "`account_id` IS NULL"): 3}
    summary = run_job(spark, tmp_path, "normal1")
    assert summary["spark_checks"]["failed"] == ["silver.account required:account_id: 3"]
    assert summary["spark_and_sqlite_disagree"] == [
        "silver.account required:account_id: Spark 3, SQLite 0"
    ]
    assert summary["accepted_parts"] == []


def test_a_second_part_is_refused_when_the_first_was_not_accepted(small, tmp_path):
    spark = FakeSpark(tmp_path)
    spark.failing = {("silver_account", "`account_id` IS NULL"): 3}
    run_job(spark, tmp_path, "normal1")
    layout = job.layout_for(str(tmp_path), CATALOG)
    before = job.frozen_files(layout)
    spark.failing = {}
    with pytest.raises(RuntimeError, match="has not been accepted"):
        run_job(spark, tmp_path, "normal2")
    assert job.frozen_files(layout) == before


def test_a_third_part_is_refused_when_the_second_is_missing(small, tmp_path):
    spark = FakeSpark(tmp_path)
    run_job(spark, tmp_path, "normal1")
    layout = job.layout_for(str(tmp_path), CATALOG)
    before = job.frozen_files(layout)
    with pytest.raises(RuntimeError, match="has not been accepted"):
        run_job(spark, tmp_path, "normal3")
    assert job.frozen_files(layout) == before


def test_a_second_part_is_refused_when_there_is_no_first(small, tmp_path):
    with pytest.raises(objects.ProvisionError, match="does not exist"):
        run_job(FakeSpark(tmp_path), tmp_path, "normal2")


@pytest.mark.parametrize("rule", sorted(canary.EXPECTED))
def test_a_check_that_cannot_fail_is_caught_by_the_bad_rows(tmp_path, rule):
    """Each kind of check, made blind in turn: the proof must notice every one."""
    spark = FakeSpark(tmp_path)
    spark.blind_to = {rule}
    proof = canary.self_test(runner(spark))
    assert proof["ok"] is False and proof["found"][rule] == 0


def test_a_run_whose_checks_cannot_fail_accepts_nothing(small, tmp_path):
    spark = FakeSpark(tmp_path)
    spark.blind_to = {"check:1"}
    summary = run_job(spark, tmp_path, "normal1")
    assert summary["checks_can_fail"] is False and summary["accepted_parts"] == []
    assert launch.problems("normal1", summary)


def test_answers_are_not_loaded_twice_and_a_wrong_count_is_refused(job_run):
    spark, layout = job_run[0], job_run[1]
    before = {k: len(v) for k, v in spark.tables.items()}
    objects.load_answers(runner(spark), CATALOG, layout)
    assert {k: len(v) for k, v in spark.tables.items()} == before
    name = f"{CATALOG}.eval.scenario"
    saved = set(spark.tables[name])
    try:
        spark.tables[name] = set(list(saved)[:5])
        assert objects.load_answers(runner(spark), CATALOG, layout)["eval.scenario"] == len(saved)
        spark.tables[name] = saved | {("a stranger's row", 1)}
        with pytest.raises(objects.ProvisionError, match="holds 217 rows"):
            objects.load_answers(runner(spark), CATALOG, layout)
    finally:
        spark.tables[name] = saved


def test_new_answer_rows_are_matched_by_their_full_key(job_run):
    statement = next(
        s
        for s in job_run[0].statements
        if s.startswith("INSERT INTO") and "eval.scenario_entity" in s
    )
    for key in ("scenario_id", "entity_type", "entity_id", "entity_role"):
        assert f"t.`{key}` = s.`{key}`" in statement


# ── saving a whole part at once ──
def by_part(tmp_path, cfg=HALF_PART, **options):
    return writer.generate(cfg, tmp_path / "p", save_by="part", **options)


def test_saving_by_part_gives_the_same_rows_with_fewer_saves(tmp_path, half_expected):
    summary = by_part(tmp_path, parts=2)
    assert (summary["fingerprint"], summary["saves"]) == (half_expected[2], 51)
    receipts = sorted(p.name for p in (tmp_path / "p" / writer.CHECKPOINTS).iterdir())
    assert receipts == ["batch=0000.json", "batch=0003.json"]
    writer.verify_dataset(tmp_path / "p", HALF_PART)
    assert run_checks(tmp_path / "p").usable


def test_a_stop_between_two_parts_then_restart_saving_by_part(tmp_path, half_expected):
    first = by_part(tmp_path, parts=2, stop_after=1)
    assert (first["status"], first["written"]) == ("PARTIAL", [0, 1, 2])
    second = by_part(tmp_path, parts=2)
    assert (second["written"], second["skipped"]) == ([3, 4], [0, 1, 2])
    assert second["fingerprint"] == half_expected[2]


def test_a_crash_before_a_part_receipt_redoes_the_whole_part(tmp_path, half_expected):
    by_part(tmp_path, parts=1)
    identity = writer.run_identity(HALF_PART, "part")
    with pytest.raises(KeyboardInterrupt):
        writer.write_unit(HALF_PART, tmp_path / "p", [3, 4], identity, fail_before_receipt=True)
    summary = by_part(tmp_path, parts=2)
    assert summary["written"] == [3, 4] and summary["fingerprint"] == half_expected[2]
    writer.verify_dataset(tmp_path / "p", HALF_PART)


def test_a_half_written_part_receipt_is_repaired(tmp_path, half_expected):
    by_part(tmp_path, parts=2)
    receipt = writer.receipt_path(tmp_path / "p", 3)
    receipt.write_text(receipt.read_text()[:40])
    summary = by_part(tmp_path, parts=2)
    assert summary["written"] == [3, 4] and summary["fingerprint"] == half_expected[2]


def test_an_accepted_part_saved_whole_is_never_rewritten(tmp_path):
    by_part(tmp_path)
    save_results(tmp_path / "p", run_checks(tmp_path / "p"))
    victim = next((tmp_path / "p" / "landing" / "customer").rglob("*.parquet"))
    victim.write_bytes(victim.read_bytes() + b"x")
    with pytest.raises(writer.OutputError, match="must never change"):
        by_part(tmp_path, parts=2)


def test_the_way_of_saving_cannot_change_for_an_existing_dataset(tmp_path):
    by_part(tmp_path)
    with pytest.raises(writer.OutputError, match="different settings or code"):
        writer.generate(HALF_PART, tmp_path / "p", parts=2, save_by="batch")


def test_an_unknown_way_of_saving_is_refused(tmp_path):
    with pytest.raises(writer.ConfigError, match="save_by must be one of"):
        writer.generate(HALF_PART, tmp_path / "p", save_by="table")


# ── the Spark SQL text ──
def test_the_rule_queries_use_backticks_so_spark_reads_names_as_names():
    """In Spark SQL, double quotes mean text: a quoted name would silently compare a constant."""
    tables = spark_checks.checked_tables()
    queries = [q for full, t in tables.items() for _, q in table_rule_queries(full, t, tables)]
    assert len(queries) > 200 and not [q for q in queries if '"' in q]


def spark_rules(full: str, table: dict, tables: dict) -> set[str]:
    _, one_pass = spark_checks.table_pass(full, table, None)
    return {*one_pass, *(rule for rule, _ in set_rule_queries(full, table, tables))}


def test_spark_and_this_computer_run_the_same_table_rules(local_pilot):
    data = loader.load(local_pilot[0])
    local = {(r.table, r.rule_id) for r in checks.table_rules(data)}
    tables = spark_checks.checked_tables()
    spark = {(full, rule) for full, t in tables.items() for rule in spark_rules(full, t, tables)}
    assert spark == local


def one_pass_counts(db, table: dict, view: str, where: str | None = None) -> dict:
    query, rule_ids = one_pass_query(view, row_conditions(table), where)
    cursor = db.execute(query)
    row = dict(zip([c[0] for c in cursor.description], cursor.fetchone()))
    return {"rows": row["rows_checked"], **{i: row[f"r{n}"] for n, i in enumerate(rule_ids)}}


@pytest.mark.parametrize("spoil", [False, True])
def test_the_one_pass_query_counts_exactly_what_one_query_per_rule_counts(local_pilot, spoil):
    """Both forms are REALLY run here, on the pilot's data, clean and with bad values put in."""
    data = loader.load(local_pilot[0])
    if spoil:
        data.db.execute("UPDATE silver_account SET account_type = 'NONSENSE' WHERE rowid <= 7")
        data.db.execute("UPDATE silver_account SET opened_date = NULL WHERE rowid <= 3")
        data.db.execute("UPDATE silver_payment_transaction SET amount = -5 WHERE rowid <= 4")
    tables, wrong = spark_checks.checked_tables(), 0
    for full, table in tables.items():
        found = one_pass_counts(data.db, table, full.replace(".", "_"))
        single = dict(table_rule_queries(full, table, tables))
        for rule_id, _ in row_conditions(table):
            assert found[rule_id] == data.one(single[rule_id]), (full, rule_id)
            wrong += found[rule_id]
    assert (wrong > 0) == spoil


def test_the_one_pass_query_judges_only_the_folders_asked_for():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE t (amount, aml_batch)")
    db.executemany("INSERT INTO t VALUES (?, ?)", [(-1, 1), (-1, 3), (5, 3), (-1, 4)])
    table = {"columns": [], "checks": ["amount > 0"]}
    assert one_pass_counts(db, table, "t") == {"rows": 4, "check:1": 3}
    assert one_pass_counts(db, table, "t", "`aml_batch` IN (3)") == {"rows": 2, "check:1": 1}
    assert one_pass_counts(db, table, "t", "`aml_batch` IN (9)") == {"rows": 0, "check:1": 0}


def test_every_checked_table_gets_a_view_with_all_its_columns(tmp_path):
    for full, table in spark_checks.checked_tables().items():
        statement = spark_checks.typed_view(full, table)
        assert statement.startswith("CREATE OR REPLACE TEMP VIEW ")
        assert all(f"AS `{c['name']}`" in statement for c in table["columns"]), full
        assert "AS `aml_invalid`" in statement and "r.`batch` AS INT) AS `aml_batch`" in statement
    raw = spark_checks.raw_views(split_layout(tmp_path))
    assert len(raw) == len(model.feed_columns()) + 3
    assert all(s.startswith("CREATE OR REPLACE TEMP VIEW raw_") for s in raw)


def test_no_data_column_has_a_name_the_checks_use_for_themselves():
    names = {c["name"] for t in model.tables().values() for c in t["columns"]}
    names |= {c for columns in model.feed_columns().values() for c in columns}
    assert not names & {"batch", "aml_batch", "aml_invalid"}


def test_view_columns_read_the_right_files_columns():
    tables = model.tables()

    def expression(full, name):
        return spark_checks.column_expression(
            full, next(c for c in tables[full]["columns"] if c["name"] == name)
        )

    assert expression("silver.crypto_wallet", "address_token") == spark_checks.token(
        "r.`wallet_address`"
    )
    assert expression("silver.ip_address", "ip_token") == spark_checks.token("r.`ip_address_text`")
    assert expression("silver.account", "opened_date") == "try_cast(r.`opened_date` AS DATE)"
    assert "fx.`rate`" in expression("silver.payment_transaction", "amount_usd")


def test_the_type_check_covers_typed_columns_only():
    tables = model.tables()
    condition = spark_checks.invalid_condition("silver.account", tables["silver.account"])
    assert "r.`opened_date` IS NOT NULL" in condition and "`account_id`" not in condition
    assert (
        spark_checks.invalid_condition("eval.scenario_record", tables["eval.scenario_record"])
        is None
    )


# ── the launcher: safe by default ──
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
    text = capsys.readouterr().out
    assert "<your own workspace folder>" in text and "disable_auto_optimization" in text


@pytest.mark.parametrize("step", ["normal1", "normal2", "normal3"])
def test_nothing_happens_without_the_confirmation_flag(no_network, tmp_path, capsys, step):
    record = tmp_path / "runs.json"
    assert launch.main(["run", "--step", step], client_factory=forbidden_client, record=record) == 2
    assert "Nothing was done" in capsys.readouterr().out and not record.exists()


def test_only_code_and_the_model_are_uploaded():
    files = launch.files_to_upload()
    assert "aml_platform/cloud/job.py" in files and "docs/design/model_spec.py" in files
    assert all(f.endswith(".py") for f in files)
    assert not [
        f for f in files if re.search(r"\.env|local_data|tests/|aml_copilot|\.parquet|\.pdf", f)
    ]


def test_the_run_request_is_one_time_without_retries_or_schedule():
    body = launch.run_request("/Workspace/x", "normal1", "abc", "f" * 64, 1, "standard")
    task = body["tasks"][0]
    assert task["disable_auto_optimization"] is True and task["max_retries"] == 0
    assert (
        body["environments"][0]["spec"] == {"environment_version": "2"}
        and body["timeout_seconds"] == 1800
    )
    assert body["performance_target"] == "STANDARD" and "schedule" not in json.dumps(body)
    assert "performance_target" not in launch.run_request("/w", "normal1", "a", "f", 1, "optimized")
    assert (
        body["idempotency_token"]
        != launch.run_request("/w", "normal1", "a", "f", 2, "standard")["idempotency_token"]
    )
    assert len(body["idempotency_token"]) <= 64


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


class FakeDatabricks:
    """Answers the few requests the launcher makes."""

    def __init__(self, state=("TERMINATED", "SUCCESS", ""), log="", fail_reads=False):
        self.state, self.log, self.fail_reads, self.requests = state, log, fail_reads, []
        self.made_with = writer.run_identity(NORMAL_HALF, "part")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, **kwargs):
        self.requests.append((method, path, kwargs))
        if path.endswith("/run_config.json"):
            return Answer(dict(self.made_with))
        if path.endswith("/Me"):
            return Answer({"userName": "someone@example.com"})
        if path.endswith("/submit"):
            return Answer({"run_id": 11})
        if path.endswith("/runs/get"):
            if self.fail_reads:
                raise ConnectionError("no answer")
            life, result, message = self.state
            return Answer(
                {
                    "state": {
                        "life_cycle_state": life,
                        "result_state": result,
                        "state_message": message,
                    },
                    "execution_duration": 1000,
                    "tasks": [{"run_id": 22}],
                }
            )
        if path.endswith("/get-output"):
            return Answer({"logs": self.log})
        return Answer({})

    def count(self, ending):
        return sum(path.endswith(ending) for _, path, _ in self.requests)


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setattr(launch, "expected_fingerprint", lambda step: "f" * 64)


def go(tmp_path, client, step="normal1"):
    return launch.main(
        ["run", "--step", step, "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        sleep=lambda seconds: None,
    )


def test_a_run_is_submitted_once_and_its_summary_recorded(ready, tmp_path, capsys, job_run):
    client = FakeDatabricks(log="noise\n" + log_of(job_run[2]["normal1"]) + "\n")
    assert go(tmp_path, client) == 0
    assert client.count("/submit") == 1 and client.count("/workspace/import") == len(
        launch.files_to_upload()
    )
    entry = json.loads((tmp_path / "runs.json").read_text())[0]
    assert (entry["outcome"], entry["summary"]) == ("succeeded", job_run[2]["normal1"])
    paths = [k["json"]["path"] for _, p, k in client.requests if p.endswith("/import")]
    assert all(p.startswith("/Users/someone@example.com/aml_platform_normal/") for p in paths)
    assert "someone@example.com" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "state, outcome",
    [
        (("TERMINATED", "FAILED", "task failed"), "failed"),
        (("INTERNAL_ERROR", "FAILED", "Daily quota exceeded"), "quota"),
    ],
)
def test_a_failed_run_is_recorded_and_not_retried(ready, tmp_path, state, outcome):
    client = FakeDatabricks(state=state)
    assert go(tmp_path, client) == 1
    assert client.count("/submit") == 1
    assert json.loads((tmp_path / "runs.json").read_text())[0]["outcome"] == outcome


def test_a_run_that_cannot_be_followed_is_never_started_again(ready, tmp_path):
    client = FakeDatabricks(fail_reads=True)
    assert go(tmp_path, client) == 1
    assert client.count("/submit") == 1 and client.count("/runs/get") == launch.MAX_POLL_ERRORS
    assert json.loads((tmp_path / "runs.json").read_text())[0]["outcome"] == "unknown"


@pytest.mark.parametrize(
    "history, step, message",
    [
        ([{"step": "normal1", "outcome": "failed"}] * 2, "normal1", "which is the limit"),
        ([{"step": "normal1", "outcome": "quota"}], "normal2", "usage quota"),
        ([{"step": "normal1", "outcome": "submitted"}], "normal1", "no recorded result"),
        ([], "normal2", "before 'normal2'"),
        ([{"step": "normal1", "outcome": "succeeded"}], "normal3", "before 'normal3'"),
        ([{"step": "normal1", "outcome": "succeeded"}], "normal1", "already succeeded"),
    ],
)
def test_the_limits_and_the_order_are_enforced_before_anything_is_sent(
    ready, tmp_path, capsys, history, step, message
):
    (tmp_path / "runs.json").write_text(json.dumps(history))
    client = FakeDatabricks()
    assert go(tmp_path, client, step) == 2
    assert message in capsys.readouterr().out and client.requests == []


def test_an_error_from_databricks_does_not_show_the_address(ready, tmp_path, capsys):
    class Refusing(FakeDatabricks):
        def request(self, method, path, **kwargs):
            return Answer({"message": "not allowed"}, status=403)

    assert go(tmp_path, Refusing()) == 2
    text = capsys.readouterr().out
    assert "403" in text and "not allowed" in text and "https://" not in text


def test_a_step_that_needs_no_other_may_run_first(ready, tmp_path):
    assert go(tmp_path, FakeDatabricks(log="AML_SUMMARY_BEGIN {} AML_SUMMARY_END")) == 1
    assert launch.read_record(tmp_path / "runs.json")[0]["step"] == "normal1"


# ── added by the review of the Databricks part (D-071, D-072) ──
class Altering(FakeSpark):
    """Saves a different value in one row while keeping the number of rows."""

    def createDataFrame(self, data, schema):
        if data:
            data = [("CHANGED", *data[0][1:]), *data[1:]]
        return super().createDataFrame(data, schema)


def test_a_writer_that_changes_a_value_is_caught(tmp_path):
    """Counting rows missed this: the fingerprint is made from the rows before Spark saves them."""
    spark, layout = Altering(tmp_path / "v"), split_layout(tmp_path)
    with pytest.raises(writer.OutputError, match="values that differ"):
        writer.generate(PILOT, layout, sink=SparkSink(spark))
    assert not writer.receipt_path(layout, 0).exists()


@pytest.mark.parametrize("outcome", ["unknown", "unverified", "checks_failed"])
def test_a_doubtful_earlier_run_blocks_every_further_run(ready, tmp_path, outcome):
    """A run that could not be followed may still be writing: a second one must not start beside it."""
    (tmp_path / "runs.json").write_text(json.dumps([{"step": "normal1", "outcome": outcome}]))
    client = FakeDatabricks()
    assert go(tmp_path, client) == 2 and client.requests == []


class Breaking(FakeDatabricks):
    """Raises or refuses on one kind of request."""

    def __init__(self, ending, error=None, status=None, **kwargs):
        super().__init__(**kwargs)
        self.ending, self.error, self.status = ending, error, status

    def request(self, method, path, **kwargs):
        if not path.endswith(self.ending):
            return super().request(method, path, **kwargs)
        self.requests.append((method, path, kwargs))
        if self.error:
            raise self.error
        return Answer({"message": "no"}, status=self.status)


def outcomes(tmp_path) -> list[str]:
    return [r["outcome"] for r in launch.read_record(tmp_path / "runs.json")]


@pytest.mark.parametrize(
    "broken",
    # An address the second safety layer does not know, so only "never show the error's text" hides it.
    [{"error": ConnectionError("lost at secret-host.internal")}, {"status": 500}],
)
def test_a_start_request_with_no_clear_answer_stays_on_record_and_blocks(
    ready, tmp_path, capsys, broken
):
    assert go(tmp_path, Breaking("/submit", **broken)) == 2
    assert outcomes(tmp_path) == ["submitted"]
    assert "secret-host" not in capsys.readouterr().out
    second = FakeDatabricks()
    assert go(tmp_path, second) == 2 and second.requests == []


def test_a_start_request_that_was_refused_leaves_no_record(ready, tmp_path):
    assert go(tmp_path, Breaking("/submit", status=400)) == 2
    assert outcomes(tmp_path) == []


def test_a_log_that_cannot_be_read_does_not_count_as_success(ready, tmp_path):
    assert go(tmp_path, Breaking("/get-output", status=503)) == 1
    assert outcomes(tmp_path) == ["unverified"]


def log_of(summary) -> str:
    return f"AML_SUMMARY_BEGIN\n{json.dumps(summary)}\nAML_SUMMARY_END"


def after_first(tmp_path):
    (tmp_path / "runs.json").write_text(json.dumps([{"step": "normal1", "outcome": "succeeded"}]))


@pytest.mark.parametrize("log", ["", "AML_SUMMARY_BEGIN\n{cut off\nAML_SUMMARY_END"])
def test_a_run_without_readable_results_does_not_count_as_success(ready, tmp_path, log):
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log), "normal2") == 1
    assert outcomes(tmp_path)[-1] == "unverified"


def test_the_summary_the_job_really_prints_counts_as_success(ready, tmp_path, job_run):
    """Ties the launcher's checks to what the job produces, so their field names cannot drift apart."""
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log_of(job_run[2]["normal2"])), "normal2") == 0
    assert outcomes(tmp_path)[-1] == "succeeded"


@pytest.mark.parametrize(
    "key, value",
    [
        ("status", "PARTIAL"),
        ("same_data_as_laptop", False),
        ("same_data_as_laptop", None),
        ("spark_checks", {"run": 358, "failed": ["silver.account check:1: 3"]}),
        ("spark_checks", {"run": 0, "failed": []}),
        ("spark_and_sqlite_disagree", ["silver.account check:1"]),
        ("full_checker", {"usable": False}),
        ("earlier_files_unchanged", False),
        ("earlier_files", 0),
        ("checks_can_fail", False),
        ("checks_can_fail", "missing"),
        ("accepted_parts", [1]),
        ("spark_checks", "missing"),
        ("full_checker", "missing"),
        ("spark_and_sqlite_disagree", "missing"),
    ],
)
def test_a_finished_run_with_a_bad_or_missing_result_is_not_a_success(
    ready, tmp_path, capsys, job_run, key, value
):
    summary = dict(job_run[2]["normal2"])
    if value == "missing":
        del summary[key]
    else:
        summary[key] = value
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log_of(summary)), "normal2") == 1
    assert outcomes(tmp_path)[-1] == "checks_failed"
    assert "problem:" in capsys.readouterr().out


def after_second(tmp_path):
    done = [{"step": step, "outcome": "succeeded"} for step in ("normal1", "normal2")]
    (tmp_path / "runs.json").write_text(json.dumps(done))


def test_the_third_step_succeeds_only_with_all_three_parts_accepted(ready, tmp_path, job_run):
    assert launch.problems("normal3", job_run[2]["normal3"]) == []
    after_second(tmp_path)
    short = {**job_run[2]["normal3"], "accepted_parts": [1, 2]}
    assert go(tmp_path, FakeDatabricks(log=log_of(short)), "normal3") == 1
    assert outcomes(tmp_path)[-1] == "checks_failed"


def test_the_third_step_asks_first_whether_the_data_can_be_added_to(ready, tmp_path, job_run):
    after_second(tmp_path)
    client = FakeDatabricks(log=log_of(job_run[2]["normal3"]))
    client.made_with = {**client.made_with, "code": "other-code"}
    assert go(tmp_path, client, "normal3") == 2 and client.count("/submit") == 0
    client.made_with = writer.run_identity(NORMAL_HALF, "part")
    assert go(tmp_path, client, "normal3") == 0
    assert client.count("/submit") == 1


def test_a_quota_named_only_in_the_task_error_stops_further_runs(ready, tmp_path):
    class Quota(FakeDatabricks):
        def request(self, method, path, **kwargs):
            if path.endswith("/get-output"):
                return Answer({"logs": "", "error": "Daily quota exceeded"})
            return super().request(method, path, **kwargs)

    assert go(tmp_path, Quota(state=("TERMINATED", "FAILED", "task failed"))) == 1
    assert outcomes(tmp_path) == ["quota"]


def test_a_failed_run_does_not_print_the_users_address_or_the_workspace(ready, tmp_path, capsys):
    secret = "/Workspace/Users/someone@example.com/x.py at dbc-1.cloud.databricks.com"

    class Talkative(FakeDatabricks):
        def request(self, method, path, **kwargs):
            if path.endswith("/get-output"):
                return Answer({"logs": secret, "error": secret})
            return super().request(method, path, **kwargs)

    assert go(tmp_path, Talkative(state=("TERMINATED", "FAILED", secret))) == 1
    text = capsys.readouterr().out
    assert "someone@example.com" not in text and "dbc-1" not in text and "<a user>" in text


# ── the real normal data through every step (D-087, D-088) ──
# The data as made on a laptop. Like the pilot's fingerprint, these change only when the data is meant
# to change.
NORMAL_FINGERPRINTS = {
    "normal1": "143bd008375ac09a03f2d28af2eb3636d14a592bfa3b05a3d6decde64113469b",
    "normal2": "fa73ca614a70ded64eab3e712e70d6b25f101e5df1ce4cc085da8359f27fc3d8",
    "normal3": "c25d0cc31645c6f7539af7cb3d1f6365099c78a952a1cc6c0dccf8d8d50e25b3",
}


@pytest.fixture(scope="module")
def normal_run(tmp_path_factory):
    """Every step in the pretend Databricks on the real recipe: 2,000 customers each."""
    volumes = tmp_path_factory.mktemp("normal_volumes")
    spark = FakeSpark(volumes)
    done = {step: run_job(spark, volumes, step, NORMAL_FINGERPRINTS[step]) for step in STEPS}
    return job.layout_for(str(volumes), CATALOG), done


@pytest.mark.parametrize("step, saves", [("normal1", 28), ("normal2", 23), ("normal3", 23)])
def test_the_normal_data_passes_every_check_and_matches_the_laptop(normal_run, step, saves):
    summary = normal_run[1][step]
    assert launch.problems(step, summary) == []
    assert summary["fingerprint"] == NORMAL_FINGERPRINTS[step]
    assert summary["same_data_as_laptop"] is True and summary["saves"] == saves
    assert summary["full_checker"]["rules_passed"] == summary["full_checker"]["rules_run"] == 402
    assert summary["spark_checks"]["run"] == 358 and summary["checks_can_fail"] is True


def test_adding_the_second_normal_part_keeps_the_first_and_judges_only_new_rows(normal_run):
    second = normal_run[1]["normal2"]
    assert second["earlier_files_unchanged"] is True and second["accepted_parts"] == [1, 2]
    checks_run = second["spark_checks"]
    assert checks_run["row_rules_judged_folders"] == [9]  # part 2 begins at batch 9
    assert checks_run["data_questions"] == 121


def test_the_three_steps_make_exactly_the_planned_data(normal_run):
    layout = normal_run[0]
    receipts = writer.receipts_for(layout, list(range(3 * NORMAL_HALF.batches + 1)))
    files = [(name, facts["rows"]) for r in receipts for name, facts in r["files"].items()]
    total = lambda feed: sum(n for name, n in files if name.startswith(f"landing/{feed}/"))
    assert len(receipts) == 3 and sum(n for _, n in files) == 244_062
    assert (total("customer"), total("account"), total("payment_transaction")) == (
        6000,
        12_000,
        120_000,
    )


def test_adding_the_third_normal_part_keeps_the_first_two(normal_run):
    third = normal_run[1]["normal3"]
    assert third["earlier_files_unchanged"] is True and third["accepted_parts"] == [1, 2, 3]
    assert third["spark_checks"]["row_rules_judged_folders"] == [17]  # part 3 begins at batch 17


@pytest.mark.parametrize("step", ["normal1", "normal2", "normal3"])
def test_the_expected_data_of_each_step_is_made_fresh_on_this_computer(step):
    assert launch.expected_fingerprint(step) == NORMAL_FINGERPRINTS[step]


def test_no_step_goes_beyond_the_approved_target():
    """A larger step must be a new decision, not a quiet change of a number."""
    largest = max(
        RECIPES[DATASETS[s["dataset"]]["recipe"]].customers * s["parts"] for s in STEPS.values()
    )
    assert largest == LARGEST_APPROVED_CUSTOMERS == 6000
    assert list(STEPS) == ["normal1", "normal2", "normal3"]
    assert [d["recipe"] for d in DATASETS.values()] == ["normal-half"]


def test_a_step_of_an_earlier_test_can_no_longer_be_started(no_network):
    """Their catalogs are retired, and their data came from earlier code."""
    for step in ("part1", "part2", "whole", "grow"):
        with pytest.raises(SystemExit):
            launch.main(
                ["run", "--step", step, "--yes-use-databricks"], client_factory=forbidden_client
            )
        with pytest.raises(SystemExit):
            job.parser().parse_args(["--step", step])


def test_this_test_keeps_its_own_record_of_runs():
    """Earlier records must neither count against the new limit of failed runs nor be written to."""
    assert launch.RECORD.name == "databricks_normal_runs.json"
    assert launch.RECORD.name not in ("databricks_runs.json", "databricks_speed_runs.json")


def after_part1(tmp_path):
    done = [{"step": "normal1", "outcome": "succeeded"}]
    (tmp_path / "runs.json").write_text(json.dumps(done))


@pytest.mark.parametrize(
    "key, value",
    [("code", "other-code"), ("settings", {"seed": 1}), ("save_by", "batch"), ("python", "3.12")],
)
def test_nothing_starts_when_the_data_cannot_be_added_to(ready, tmp_path, capsys, key, value):
    """Found before the run, so no quota and none of the allowed failures are used."""
    after_part1(tmp_path)
    client = FakeDatabricks()
    client.made_with = {**client.made_with, key: value}
    assert go(tmp_path, client, "normal2") == 2
    assert client.count("/submit") == 0 and client.count("/workspace/import") == 0
    assert f"a different {key}" in capsys.readouterr().out
    assert [r["step"] for r in launch.read_record(tmp_path / "runs.json")] == ["normal1"]


def test_nothing_starts_when_the_existing_datas_settings_cannot_be_read(ready, tmp_path):
    after_part1(tmp_path)
    client = Breaking("/run_config.json", status=404)
    assert go(tmp_path, client, "normal2") == 2 and client.count("/submit") == 0


def test_the_question_about_existing_data_is_asked_only_when_adding(ready, tmp_path, job_run):
    client = FakeDatabricks(log=log_of(job_run[2]["normal1"]))
    assert go(tmp_path, client) == 0
    assert client.count("/run_config.json") == 0
