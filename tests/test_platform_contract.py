"""The finding contract (D-142): complete findings pass, incomplete ones are refused, rows are written
only for valid ones, and a case candidate carries no human decision.
"""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from aml_platform import migrations
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.detection import contract, local
from aml_platform.detection.contract import (
    Evidence,
    FindingBundle,
    FindingRefused,
    Reason,
    Relationship,
    Subject,
)
from aml_platform.gold import Places, load, practice, tables
from aml_platform.gold import local as gold_local
from aml_platform.migrations.versions import M001, MIGRATIONS

PLACES = Places.practice(DATASETS["normal"]["catalog"])
NOW = "2026-12-06T10:00:00Z"
DAY = date(2026, 5, 31)


def reason(code="forwarded", family="FLOW", points=40, counted=True, **more):
    """Output: one well-formed reason."""
    base = {"signal_code": code, "family": family, "bundle_code": code, "strength": 0.8, "points": points,
            "points_before_cap": points, "counted": counted, "plain_text": "Forwarded most of the money",
            "base_facts": ("rapid_out_usd_30d",), "values": {"share": 0.85}}
    return Reason(**{**base, **more})


def bundle(**more) -> FindingBundle:
    """Output: a complete finding (a money mule), with whatever is changed."""
    base = {
        "result_id": "FND_1", "typology_code": "MONEY_MULE", "detector_id": "MUL-X", "detector_version": "D6",
        "detection_confidence": 70.0, "window_start": date(2026, 5, 1), "window_end": DAY,
        "first_event_ts": datetime(2026, 5, 20, 9, tzinfo=UTC), "last_event_ts": datetime(2026, 5, 27, 12, tzinfo=UTC),
        "first_recorded_ts": datetime(2026, 5, 20, 10, tzinfo=UTC), "detected_asof_date": DAY,
        "subjects": (Subject("CUSTOMER", "C2", "PRIMARY", "C2", None), Subject("ACCOUNT", "A7", "PASS_THROUGH", "C2", "A7")),
        "evidence": (Evidence("TRANSACTION", "M1", "IN", date(2026, 5, 27)), Evidence("TRANSACTION", "M4", "OUT", date(2026, 5, 27))),
        "relationships": (Relationship("E1", "PAYS", "A7", "CP1", "destination"),),
        "reasons": (reason(points=40), reason("young", "NEWNESS", 30)),
    }
    return FindingBundle(**{**base, **more})


def test_a_complete_finding_passes():
    contract.validate(bundle())
    assert contract.problems(bundle()) == []


@pytest.mark.parametrize(
    "change, words",
    [
        ({"subjects": ()}, "no primary subject"),
        ({"subjects": (Subject("CUSTOMER", "C2", "MEMBER"),)}, "no primary subject"),
        ({"subjects": (Subject("DEVICE", "D1", "PRIMARY"),)}, "no customer or account"),
        ({"subjects": (Subject("CUSTOMER", "C2", "BOSS"),)}, "malformed"),
        ({"evidence": ()}, "no record is cited"),
        ({"evidence": (Evidence("PHOTO", "X", "IN", date(2026, 5, 1)),)}, "malformed"),
        ({"evidence": (Evidence("TRANSACTION", "M9", "IN", date(2026, 6, 1)),)}, "recorded after the detection day"),
        ({"reasons": ()}, "no reason"),
        ({"reasons": (reason(family="MAGIC"),)}, "malformed"),
        ({"reasons": (reason(base_facts=()),)}, "names no base facts"),
        ({"detection_confidence": 99.0}, "do not add up"),
        ({"window_end": date(2026, 4, 1)}, "window or a time order"),
        ({"detected_asof_date": date(2026, 5, 15)}, "before the window end"),
    ],
)
def test_a_finding_that_breaks_the_contract_is_refused_and_says_why(change, words):
    with pytest.raises(FindingRefused) as caught:
        contract.validate(bundle(**change))
    assert any(words in p for p in caught.value.problems), caught.value.problems


def test_points_not_counted_do_not_add_to_the_confidence():
    twice = (reason(points=40), reason("same_fact", points=0, counted=False, points_before_cap=40), reason("young", "NEWNESS", 30))
    contract.validate(bundle(reasons=twice))  # 40 + 30 = 70; the repeated fact adds nothing


def test_a_shell_finding_must_cite_a_relationship():
    with pytest.raises(FindingRefused, match="relationship"):
        contract.validate(bundle(typology_code="SHELL_COMPANY", relationships=()))
    contract.validate(bundle(typology_code="SHELL_COMPANY"))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A saved stand-in holding the practice Gold, with the migrations applied."""
    folder = tmp_path_factory.mktemp("contract_world")
    spark = local.DetectionSpark(folder / "volumes")
    run_sql = cloud_job.sql_runner(spark)
    tables.provision(run_sql, PLACES, practice.SILVER)
    practice.insert_rows(spark, run_sql, PLACES)
    load.build(spark, run_sql, PLACES, "GLD_CON", NOW)
    migrations.apply_all(spark, run_sql, PLACES, MIGRATIONS, NOW)
    gold_local.save(spark, folder)
    return folder


@pytest.fixture
def session(world, tmp_path):
    """Output: (session, SQL runner) on a private copy."""
    spark = local.DetectionSpark(tmp_path)
    gold_local.restore(spark, world)
    return spark, cloud_job.sql_runner(spark)


def test_a_valid_finding_writes_every_part_and_can_be_read_back(session):
    spark, run_sql = session
    assert contract.write(spark, run_sql, PLACES, bundle(), "RUN1") == {
        "finding_subject": 2, "typology_evidence": 2, "finding_relationship": 1, "finding_reason": 2,
    }
    reasons = run_sql(f"SELECT * FROM {PLACES.table('finding_reason')} ORDER BY `reason_no`")
    assert [(r["reason_no"], r["signal_code"], r["family"], r["points"]) for r in reasons] == [(1, "forwarded", "FLOW", 40), (2, "young", "NEWNESS", 30)]
    subjects = {(r["subject_type"], r["subject_id"], r["role"]) for r in run_sql(f"SELECT * FROM {PLACES.table('finding_subject')}")}
    assert subjects == {("CUSTOMER", "C2", "PRIMARY"), ("ACCOUNT", "A7", "PASS_THROUGH")}
    cited = {(r["evidence_type"], r["evidence_id"]) for r in run_sql(f"SELECT * FROM {PLACES.table('typology_evidence')}")}
    assert cited == {("TRANSACTION", "M1"), ("TRANSACTION", "M4")}


def test_an_incomplete_finding_writes_nothing(session):
    spark, run_sql = session
    with pytest.raises(FindingRefused):
        contract.write(spark, run_sql, PLACES, replace(bundle(), evidence=()), "RUN1")
    for name in ("finding_subject", "finding_reason", "finding_relationship", "typology_evidence"):
        assert run_sql(f"SELECT count(*) AS n FROM {PLACES.table(name)}")[0]["n"] == 0


def test_the_database_itself_refuses_a_reason_with_an_unknown_kind_of_evidence(session):
    spark, run_sql = session
    odd = bundle()
    rows = contract.rows_for(odd, "RUN1")
    rows["finding_reason"][0]["family"] = "MAGIC"
    from aml_platform.detection import record

    with pytest.raises(Exception, match="CHECK|check|broken"):
        record.append(spark, run_sql, PLACES.table("finding_reason"), M001.tables["finding_reason"][0], rows["finding_reason"])


def test_a_case_candidate_carries_no_owner_review_status_or_decision():
    columns = {c[0] for c in M001.tables["finding_group"][0]} | {c[0] for c in M001.tables["finding_group_member"][0]}
    forbidden = {"assigned_to", "owner", "analyst", "reviewer", "decision", "disposition", "accepted", "escalated",
                 "closed", "outcome", "sar_filed", "reviewer_decision_id", "case_id", "investigation_id"}
    assert not columns & forbidden
    checks = " ".join(M001.tables["finding_group"][1])
    assert "'OPEN_CANDIDATE','UPDATED','MERGED','SUPERSEDED'" in checks
    assert not any(word in checks for word in ("ACCEPTED", "ESCALATED", "CLOSED", "CONFIRMED"))


def test_detection_never_writes_to_the_investigation_case_tables():
    from aml_platform.cloud import launch as shared

    root = shared.ROOT / "aml_platform" / "detection"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "investigation_case_history" not in text or path.name == "__init__.py", path.name
        assert not __import__("re").search(r"(INSERT INTO|append\(.*)investigation_case", text), path.name
