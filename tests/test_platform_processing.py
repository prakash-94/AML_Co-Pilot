"""Processing state and late-arrival classification (D-142)."""

from datetime import date

import pytest

from aml_platform import migrations
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import local, processing
from aml_platform.gold import Places, load, practice, tables
from aml_platform.gold import local as gold_local
from aml_platform.migrations.versions import MIGRATIONS

PLACES = Places.practice(DATASETS["normal"]["catalog"])
NOW = "2026-12-06T10:00:00Z"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A saved stand-in with the practice Gold, the migrations applied, and the build number."""
    folder = tmp_path_factory.mktemp("processing_world")
    spark = local.DetectionSpark(folder / "volumes")
    run_sql = cloud_job.sql_runner(spark)
    tables.provision(run_sql, PLACES, practice.SILVER)
    practice.insert_rows(spark, run_sql, PLACES)
    number = load.build(spark, run_sql, PLACES, "GLD_PRO", NOW)["build"]
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, NOW)
    gold_local.save(spark, folder)
    return folder, number


@pytest.fixture
def session(world, tmp_path):
    """Output: (session, SQL runner, build) on a private copy."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, world[0])
    return spark, cloud_job.sql_runner(spark), world[1]


def run_once(spark, run_sql, run_id, target, ok=True, fingerprint="F1", code="D6", at="2026-12-06T10:01:00Z"):
    """Starts and ends one run."""
    processing.start(spark, run_sql, PLACES, run_id, target, code, "F2", fingerprint, at)
    processing.finish(spark, run_sql, PLACES, run_id, ok, 10, 5, 1.5, "2026-12-06T10:02:00Z")


def test_the_watermark_moves_only_when_a_run_succeeds(session):
    spark, run_sql, _ = session
    assert processing.watermark(run_sql, PLACES) is None
    run_once(spark, run_sql, "R1", date(2026, 5, 10))
    assert processing.watermark(run_sql, PLACES) == date(2026, 5, 10)
    run_once(spark, run_sql, "R2", date(2026, 5, 20), ok=False, fingerprint="F2")
    assert processing.watermark(run_sql, PLACES) == date(2026, 5, 10)  # a failed run moves nothing
    processing.start(spark, run_sql, PLACES, "R3", date(2026, 5, 25), "D6", "F2", "F3", "2026-12-06T10:03:00Z")
    assert processing.watermark(run_sql, PLACES) == date(2026, 5, 10)  # a run that never ended moves nothing either
    run_once(spark, run_sql, "R4", date(2026, 5, 31), fingerprint="F4")
    assert processing.watermark(run_sql, PLACES) == date(2026, 5, 31)
    assert {r["status"] for r in processing.current(run_sql, PLACES).values()} == {"SUCCEEDED", "FAILED", "STARTED"}


def test_repeating_a_run_with_the_same_input_and_code_is_recognised(session):
    spark, run_sql, _ = session
    run_once(spark, run_sql, "R1", date(2026, 5, 10))
    assert processing.already_done(run_sql, PLACES, "F1", "D6")
    assert not processing.already_done(run_sql, PLACES, "F1", "D7")  # other code: a full rebuild is needed
    assert not processing.already_done(run_sql, PLACES, "OTHER", "D6")  # other input
    run_once(spark, run_sql, "R2", date(2026, 5, 10), ok=False, fingerprint="F9")
    assert not processing.already_done(run_sql, PLACES, "F9", "D6")  # a failed run is not done


def test_finishing_a_run_that_never_started_is_refused(session):
    spark, run_sql, _ = session
    with pytest.raises(KeyError):
        processing.finish(spark, run_sql, PLACES, "NOPE", True, 1, 1, 0.1, NOW)


@pytest.mark.parametrize("lag, kind", [(0, "ON_TIME"), (1, "ON_TIME"), (2, "LATE"), (30, "LATE"), (31, "BACKFILL"), (400, "BACKFILL")])
def test_a_payment_is_on_time_late_or_a_backfill_by_its_lag(lag, kind):
    assert processing.classify(lag) == kind


def test_late_payments_are_found_after_the_watermark_with_their_lag_and_never_dropped(session):
    _, run_sql, number = session
    found = processing.find_late(run_sql, PLACES, number, date(2026, 5, 1))
    by_id = {r["transaction_id"]: r for r in found}
    # the practice world holds a deposit made on 10 May and recorded on 14 May
    assert by_id["Q01"]["lag_days"] == 4 and by_id["Q01"]["kind"] == "LATE" and by_id["Q01"]["accounts"] == ["A3"]
    assert all(r["lag_days"] > 1 for r in found)
    assert all(r["recorded_date"] > date(2026, 5, 1) for r in found)
    after = processing.find_late(run_sql, PLACES, number, date(2026, 5, 14))
    assert "Q01" not in {r["transaction_id"] for r in after}  # already behind the watermark
    far = processing.find_late(run_sql, PLACES, number, date(2026, 5, 1), horizon=2)
    assert {r["transaction_id"]: r["kind"] for r in far}["Q01"] == "BACKFILL"  # beyond the horizon: flagged, not dropped
