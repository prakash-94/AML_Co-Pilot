"""The Databricks part of the platform, tested with a PRETEND Spark and a PRETEND Databricks.

These show the program's own logic: what it creates, refuses, skips and reports. They cannot show that
real Spark or Databricks accept any of it. That is first seen in a real, separately approved run.
"""

import json
import re
import socket
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.cloud import CATALOG, MARKER, job, launch, objects, spark_checks
from aml_platform.cloud.spark_sink import SparkSink
from aml_platform.generator import writer
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.storage import Layout, parquet_bytes, read_rows
from aml_platform.quality import checks, loader
from aml_platform.quality.report import run_checks
from aml_platform.quality.sql_rules import table_rule_queries

PILOT = GeneratorConfig()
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
        self.incoming, self.failing, self.lose_a_row = [], {}, False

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
            r"INSERT INTO (\S+) SELECT .* FROM parquet\.`([^`]+)`$", statement, re.DOTALL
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
        if found := re.fullmatch(rf"SELECT count\(\*\) AS n FROM ({CATALOG}\.\S+)", statement):
            return Result([{"n": len(self.tables[found[1]])}])
        if statement.startswith("CREATE OR REPLACE TEMP VIEW "):
            return Result([])
        if found := re.fullmatch(r"DESCRIBE DETAIL (\S+)", statement):
            return Result([{"sizeInBytes": 100 + len(self.tables[found[1]])}])
        if found := re.fullmatch(
            r"SELECT count\(\*\) FROM silver_(customer|account|payment_transaction)", statement
        ):
            feed = self.volumes / CATALOG / "landing" / "files" / found[1]
            return Result([{"count(1)": self._file_rows(str(feed))}])
        if statement.startswith(("SELECT count(*) FROM ", "SELECT coalesce(sum(n - 1), 0)")):
            return Result(
                [
                    {
                        "count(1)": next(
                            (n for text, n in self.failing.items() if text in statement), 0
                        )
                    }
                ]
            )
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
    assert objects.provision(runner(spark), create_catalog=True) == "catalog created"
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
    objects.provision(runner(spark), create_catalog=True)
    before = len(spark.statements)
    assert (
        objects.provision(runner(spark), create_catalog=False)
        == "catalog already made by this code"
    )
    again = spark.statements[before:]
    assert not any(s.startswith(("CREATE CATALOG", "CREATE TABLE", "ALTER TABLE")) for s in again)


def test_a_table_left_without_its_rules_gets_them(tmp_path):
    """A run can stop between creating a table and adding its CHECK rules."""
    spark = FakeSpark(tmp_path)
    objects.provision(runner(spark), create_catalog=True)
    name = f"{CATALOG}.eval.scenario"
    spark.constraints[name].clear()
    objects.provision(runner(spark), create_catalog=False)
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
        objects.provision(runner(spark), create_catalog=create)
    assert not any(s.startswith(("CREATE", "ALTER", "INSERT")) for s in spark.statements)


# ── the whole job, both steps ──
@pytest.fixture(scope="module")
def job_run(tmp_path_factory, local_pilot):
    volumes = tmp_path_factory.mktemp("volumes")
    spark = FakeSpark(volumes)
    options = [
        "--volumes-root",
        str(volumes),
        "--code-version",
        "abc1234",
        "--expect-fingerprint",
        local_pilot[1],
    ]
    first = job.main(["--step", "first", *options], spark=spark)
    second = job.main(["--step", "resume", *options], spark=spark)
    return spark, job.layout_for(str(volumes)), first, second


def test_the_first_step_stops_on_purpose_after_two_batches(job_run):
    first = job_run[2]
    assert (first["status"], first["written"], first["catalog"]) == (
        "PARTIAL",
        [0, 1],
        "catalog created",
    )
    assert "fingerprint" not in first


def test_the_second_step_finishes_proves_restart_and_compares_the_data(job_run, local_pilot):
    second = job_run[3]
    assert second["status"] == "SUCCEEDED" and second["restart_skipped_finished_batches"] is True
    assert second["same_data_as_laptop"] is True and second["fingerprint"] == local_pilot[1]
    assert second["spark_checks"]["failed"] == [] and second["spark_and_sqlite_disagree"] == []
    assert second["full_checker"]["rules_passed"] == second["full_checker"]["rules_run"] == 399
    assert (
        set(second["file_bytes"]) == {"landing", "answers", "receipts"}
        and len(second["table_bytes"]) == 6
    )


def test_the_report_is_written_in_the_private_place(job_run):
    layout = job_run[1]
    report = (layout.private / "reports" / "databricks_report.md").read_text(encoding="utf-8")
    assert "inside Databricks" in report and not list(layout.landing.rglob("*.md"))


def test_the_job_never_drops_deletes_or_overwrites(job_run):
    statements = [s.upper() for s in job_run[0].statements]
    assert len(statements) > 300
    for word in ("DROP ", "DELETE ", "TRUNCATE ", "OVERWRITE", "UPDATE ", "MERGE ", "VACUUM"):
        assert not [s for s in statements if word in s], word
    assert all("TEMP VIEW" in s for s in statements if "OR REPLACE" in s)
    written = [
        s for s in statements if s.startswith(("CREATE CATALOG", "CREATE TABLE", "INSERT", "ALTER"))
    ]
    assert all(CATALOG.upper() in s for s in written)


def test_different_data_is_reported_and_does_not_stop_the_run(tmp_path):
    spark = FakeSpark(tmp_path)
    options = ["--volumes-root", str(tmp_path), "--expect-fingerprint", "0" * 64]
    job.main(["--step", "first", *options], spark=spark)
    assert job.main(["--step", "resume", *options], spark=spark)["same_data_as_laptop"] is False


def test_a_failing_spark_check_and_a_disagreement_are_reported(tmp_path):
    spark = FakeSpark(tmp_path)
    spark.failing = {"FROM silver_account WHERE `account_id` IS NULL": 3}
    job.main(["--step", "first", "--volumes-root", str(tmp_path)], spark=spark)
    summary = job.main(["--step", "resume", "--volumes-root", str(tmp_path)], spark=spark)
    assert summary["spark_checks"]["failed"] == ["silver.account required:account_id: 3"]
    assert summary["spark_and_sqlite_disagree"] == [
        "silver.account required:account_id: Spark 3, SQLite 0"
    ]


def test_answers_are_not_loaded_twice_and_a_wrong_count_is_refused(job_run):
    spark, layout = job_run[0], job_run[1]
    before = {k: len(v) for k, v in spark.tables.items()}
    inserts = len([s for s in spark.statements if s.startswith("INSERT")])
    objects.load_answers(runner(spark), layout)
    assert len([s for s in spark.statements if s.startswith("INSERT")]) == inserts
    assert {k: len(v) for k, v in spark.tables.items()} == before
    name = f"{CATALOG}.eval.scenario"
    saved = set(spark.tables[name])
    spark.tables[name] = set(list(saved)[:5])
    try:
        with pytest.raises(objects.ProvisionError, match="holds 5 rows"):
            objects.load_answers(runner(spark), layout)
    finally:
        spark.tables[name] = saved


# ── the Spark SQL text ──
def test_the_rule_queries_use_backticks_so_spark_reads_names_as_names():
    """In Spark SQL, double quotes mean text: a quoted name would silently compare a constant."""
    tables = spark_checks.checked_tables()
    queries = [q for full, t in tables.items() for _, q in table_rule_queries(full, t, tables)]
    assert len(queries) > 200 and not [q for q in queries if '"' in q]


def test_spark_and_this_computer_run_the_same_table_rules(local_pilot):
    data = loader.load(local_pilot[0])
    local = {(r.table, r.rule_id) for r in checks.table_rules(data)}
    tables = spark_checks.checked_tables()
    spark = {
        (full, rule)
        for full, t in tables.items()
        for rule, _ in table_rule_queries(full, t, tables)
    }
    assert spark | {(full, "valid_types") for full in tables} == local


def test_every_checked_table_gets_a_view_with_all_its_columns(tmp_path):
    for full, table in spark_checks.checked_tables().items():
        statement = spark_checks.typed_view(full, table)
        assert statement.startswith("CREATE OR REPLACE TEMP VIEW ")
        assert all(f"AS `{c['name']}`" in statement for c in table["columns"]), full
    raw = spark_checks.raw_views(split_layout(tmp_path))
    assert len(raw) == len(model.feed_columns()) + 3
    assert all(s.startswith("CREATE OR REPLACE TEMP VIEW raw_") for s in raw)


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
    query = spark_checks.invalid_values_query("silver.account", tables["silver.account"])
    assert (
        "`opened_date` IS NOT NULL" in query and "`account_id`" not in query and query.endswith(")")
    )
    assert (
        spark_checks.invalid_values_query("eval.scenario_record", tables["eval.scenario_record"])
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


@pytest.mark.parametrize("step", ["first", "resume"])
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
    body = launch.run_request("/Workspace/x", "first", "abc", "f" * 64, 1, "standard")
    task = body["tasks"][0]
    assert task["disable_auto_optimization"] is True and task["max_retries"] == 0
    assert (
        body["environments"][0]["spec"] == {"environment_version": "2"}
        and body["timeout_seconds"] == 1800
    )
    assert body["performance_target"] == "STANDARD" and "schedule" not in json.dumps(body)
    assert "performance_target" not in launch.run_request("/w", "first", "a", "f", 1, "optimized")
    assert (
        body["idempotency_token"]
        != launch.run_request("/w", "first", "a", "f", 2, "standard")["idempotency_token"]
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

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, **kwargs):
        self.requests.append((method, path, kwargs))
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
    monkeypatch.setattr(launch, "expected_fingerprint", lambda: "f" * 64)


def go(tmp_path, client, step="first"):
    return launch.main(
        ["run", "--step", step, "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        sleep=lambda seconds: None,
    )


def test_a_run_is_submitted_once_and_its_summary_recorded(ready, tmp_path, capsys):
    client = FakeDatabricks(
        log='noise\nAML_SUMMARY_BEGIN\n{"status": "PARTIAL"}\nAML_SUMMARY_END\n'
    )
    assert go(tmp_path, client) == 0
    assert client.count("/submit") == 1 and client.count("/workspace/import") == len(
        launch.files_to_upload()
    )
    entry = json.loads((tmp_path / "runs.json").read_text())[0]
    assert (entry["outcome"], entry["summary"]) == ("succeeded", {"status": "PARTIAL"})
    paths = [k["json"]["path"] for _, p, k in client.requests if p.endswith("/import")]
    assert all(p.startswith("/Users/someone@example.com/aml_platform_pilot/") for p in paths)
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
        ([{"step": "first", "outcome": "failed"}] * 3, "first", "which is the limit"),
        ([{"step": "first", "outcome": "quota"}], "first", "usage quota"),
        ([{"step": "first", "outcome": "submitted"}], "first", "no recorded result"),
        ([], "resume", "before 'resume'"),
        ([{"step": "first", "outcome": "succeeded"}], "first", "already succeeded"),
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


def test_a_local_pilot_made_with_other_code_is_refused(tmp_path, monkeypatch):
    writer.generate(PILOT, tmp_path / "p")
    assert launch.expected_fingerprint(tmp_path / "p")
    monkeypatch.setattr(writer, "code_fingerprint", lambda: "changed")
    with pytest.raises(launch.LaunchError, match="made with other code"):
        launch.expected_fingerprint(tmp_path / "p")
    with pytest.raises(launch.LaunchError):
        launch.expected_fingerprint(tmp_path / "nothing")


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
    (tmp_path / "runs.json").write_text(json.dumps([{"step": "first", "outcome": outcome}]))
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
    (tmp_path / "runs.json").write_text(json.dumps([{"step": "first", "outcome": "succeeded"}]))


@pytest.mark.parametrize("log", ["", "AML_SUMMARY_BEGIN\n{cut off\nAML_SUMMARY_END"])
def test_a_run_without_readable_results_does_not_count_as_success(ready, tmp_path, log):
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log), "resume") == 1
    assert outcomes(tmp_path)[-1] == "unverified"


def test_the_summary_the_job_really_prints_counts_as_success(ready, tmp_path, job_run):
    """Ties the launcher's checks to what the job produces, so their field names cannot drift apart."""
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log_of(job_run[3])), "resume") == 0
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
        ("restart_skipped_finished_batches", False),
        ("spark_checks", "missing"),
        ("full_checker", "missing"),
        ("spark_and_sqlite_disagree", "missing"),
    ],
)
def test_a_finished_run_with_a_bad_or_missing_result_is_not_a_success(
    ready, tmp_path, capsys, job_run, key, value
):
    summary = dict(job_run[3])
    if value == "missing":
        del summary[key]
    else:
        summary[key] = value
    after_first(tmp_path)
    assert go(tmp_path, FakeDatabricks(log=log_of(summary)), "resume") == 1
    assert outcomes(tmp_path)[-1] == "checks_failed"
    assert "problem:" in capsys.readouterr().out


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
