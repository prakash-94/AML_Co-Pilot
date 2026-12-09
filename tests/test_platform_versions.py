"""Data-model versions (D-144): DM1 stays exactly as it was, and DM2 is DM1 plus only the approved additions.

These tests read the design file only. No data is made, no database table is created and nothing runs in
Databricks. The frozen DM1 numbers below were recorded in step 0A of stage 6C-2 from the tagged baseline
(`gen-v0.1.0-pilot`, commit 5b1440e). Change them only with a decision in DECISIONS.md.
"""

import hashlib
import json
import re
from pathlib import Path

import pytest

from aml_platform import model
from aml_platform.generator import writer

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs" / "design"
BASELINE = json.loads((Path(__file__).parent / "dm1_baseline.json").read_text(encoding="utf-8"))

# The DM1 hashes recorded in the tag message (the script that makes them is in docs/platform/GENERATOR_VERSIONS.md).
DM1_VIEW_SHA256 = "c5eec6629b04b30f4fc11e1640a9b5df8558c537aa49bdee1ac7dd1fa72b9ef9"
DM1_FULL_MODEL_SHA256 = "0e65e1aef18f081ad22d40037c2fe0122a2d29d02716cdfdb63e29a7073eb843"
# The three generated DM1 documents, with Unix line endings, as they are in the tagged baseline.
DM1_DOCUMENT_SHA256 = {
    "data_model.json": "3f79489d4aa72ee34a3d6a9073a53164932b5ea49323710393e31bad647235cf",
    "DATA_DICTIONARY.md": "e947e417d9076abd8b415b929adbad2a66ebde7688b253130bf8ebb69288923b",
    "ER_DIAGRAMS.md": "ef59871584621580b6ed80e912156a4520bae8d3608ca144786367748e53bef4",
}

# Exactly what DM2 may add (the owner's approval of the stage 6C-2 design). Anything else makes these tests fail.
APPROVED_ADDED_COLUMNS = {
    "silver.watchlist_entry": ["identifier_type", "identifier_token", "alias_group_id", "program_code", "program_name"],
    "silver.business": ["registration_id_token"],
    "eval.scenario_record": ["arrived_late", "late_days"],
}
APPROVED_NEW_TABLES = {
    "silver.watchlist_alias": ["alias_id", "watchlist_entry_id", "alias_name", "alias_kind"],
    "silver.commodity_price_history": [
        "price_history_id", "hs_code", "effective_from", "effective_to", "currency_code", "price_low", "price_typical",
        "price_high", "source", "provenance",
    ],
    "eval.scenario_template": ["scenario_id", "template_code", "template_set", "signature", "unfinished"],  # unfinished: D-153
    "eval.scenario_link": ["link_id", "scenario_id", "linked_scenario_id", "link_entity_type", "link_entity_id"],
}
APPROVED_NEW_FEEDS = {"watchlist_alias", "commodity_price_history"}


def sha(text: str) -> str:
    """Output: the sha256 of the text with Unix line endings."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def column_row(c: dict) -> list:
    """Output: the parts of a column that the frozen baseline records."""
    return [c["name"], c["type"], c["pk"], c["nullable"], c["unique"], c["fk"], c["pii"], c["untrusted"]]


@pytest.fixture(scope="module")
def spec():
    """Output: the design file as a module."""
    return model.spec()


# ---------- DM1 is the default and is exactly what it was ----------


def test_dm1_is_the_default_everywhere(spec):
    assert model.DEFAULT_VERSION == "DM1"
    assert model.DATA_MODEL_VERSIONS == ("DM1", "DM2")
    assert model.model() is model.model("DM1")
    assert model.tables() == model.tables("DM1")
    assert model.feed_columns() == model.feed_columns("DM1")
    assert spec.build_model() == spec.build_model("DM1")
    assert model.answer_tables() == model.ANSWER_TABLES == model.answer_tables("DM1")


def test_the_dm1_view_hashes_are_the_recorded_ones():
    view = {
        "tables": model.tables(),
        "feed_columns": model.feed_columns(),
        "answer_columns": {t: model.answer_columns(t) for t in model.ANSWER_TABLES},
    }
    text = json.dumps(view, sort_keys=True, separators=(",", ":"), default=str)
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == DM1_VIEW_SHA256
    full = json.dumps(model.model(), sort_keys=True, separators=(",", ":"), default=str)
    assert hashlib.sha256(full.encode("utf-8")).hexdigest() == DM1_FULL_MODEL_SHA256


def test_every_dm1_table_column_rule_and_feed_matches_the_frozen_baseline():
    tables = model.tables()
    assert [f"{t['schema']}.{t['name']}" for t in model.model()["tables"]] == BASELINE["table_order"]
    different = []
    for full, columns in BASELINE["columns"].items():
        if [column_row(c) for c in tables[full]["columns"]] != columns:
            different.append(f"{full}: columns")
        if tables[full]["checks"] != BASELINE["checks"][full]:
            different.append(f"{full}: CHECK rules")
    assert different == []
    assert model.feed_columns() == BASELINE["feeds"]
    assert {t: model.answer_columns(t) for t in model.ANSWER_TABLES} == BASELINE["answer_columns"]


@pytest.mark.parametrize("name", sorted(DM1_DOCUMENT_SHA256))
def test_the_three_dm1_documents_are_byte_for_byte_the_baseline(name):
    assert sha((DESIGN / name).read_text(encoding="utf-8")) == DM1_DOCUMENT_SHA256[name]


def test_the_default_generator_still_writes_the_dm1_columns():
    """The generator reads the default view, so DM1 output cannot gain a DM2 column."""
    for feed, columns in BASELINE["feeds"].items():
        assert writer.columns_for("landing", feed) == columns
    for table, columns in BASELINE["answer_columns"].items():
        assert writer.columns_for("eval", table) == columns


def test_nothing_outside_the_model_reader_asks_for_dm2_yet():
    """Step 1 made this guard; steps 2 and 5 (approved) let the c6 generator and the checker of its data name DM2.

    Gold, detection and the cloud code must still not use it (D-144, D-150).
    """
    users = []
    for path in (ROOT / "aml_platform").rglob("*.py"):
        if path.name != "model.py" and re.search(r"""["']DM2["']""", path.read_text(encoding="utf-8")):
            users.append(path.relative_to(ROOT).as_posix())
    assert sorted(users) == [
        "aml_platform/dryrun.py",  # the practice run of step 9 loads the c6 data under DM2 (D-156)
        "aml_platform/generator/batches.py", "aml_platform/generator/c6/interpreter.py", "aml_platform/generator/config.py",
        "aml_platform/quality/checks.py",  # picks the c6 invoice rule for DM2 data only (D-151)
        "aml_platform/quality/loader.py",
        "aml_platform/rehearsal.py",  # the full-size rehearsal loads the c6 development data under DM2 (D-158)
    ]
    assert not [u for u in users if u.split("/")[1] in ("bronze", "silver", "gold", "detection", "cloud")]


def test_an_unknown_version_is_refused(spec):
    with pytest.raises(ValueError, match="DM3"):
        spec.build_model("DM3")
    with pytest.raises(ValueError, match="DM3"):
        model.model("DM3")


# ---------- DM2 is DM1 plus only the approved additions ----------


@pytest.fixture(scope="module")
def dm1():
    """Output: the DM1 model by table name."""
    return {f"{t['schema']}.{t['name']}": t for t in model.model("DM1")["tables"]}


@pytest.fixture(scope="module")
def dm2():
    """Output: the DM2 model by table name."""
    return {f"{t['schema']}.{t['name']}": t for t in model.model("DM2")["tables"]}


def test_every_dm1_table_is_kept_first_and_unchanged_inside_dm2(dm1, dm2):
    assert list(dm2)[: len(dm1)] == list(dm1)
    for full, old in dm1.items():
        new = dm2[full]
        n = len(old["columns"])
        assert new["columns"][:n] == old["columns"], full
        assert new["checks"][: len(old["checks"])] == old["checks"], full
        assert new["pipeline_rules"][: len(old["pipeline_rules"])] == old["pipeline_rules"], full
        same = {k: v for k, v in new.items() if k not in ("columns", "checks", "pipeline_rules")}
        assert same == {k: v for k, v in old.items() if k not in ("columns", "checks", "pipeline_rules")}, full


def test_dm2_adds_exactly_the_approved_columns_and_tables(dm1, dm2):
    added_columns = {
        full: [c["name"] for c in new["columns"][len(dm1[full]["columns"]):]]
        for full, new in dm2.items()
        if full in dm1 and len(new["columns"]) > len(dm1[full]["columns"])
    }
    assert added_columns == APPROVED_ADDED_COLUMNS
    assert {full: [c["name"] for c in dm2[full]["columns"]] for full in dm2 if full not in dm1} == APPROVED_NEW_TABLES
    assert len(dm2) == len(dm1) + 4
    assert sum(len(t["columns"]) for t in dm2.values()) == sum(len(t["columns"]) for t in dm1.values()) + 32


def test_every_column_added_to_a_dm1_table_is_optional_and_not_a_key(dm1, dm2):
    for full in APPROVED_ADDED_COLUMNS:
        for c in dm2[full]["columns"][len(dm1[full]["columns"]):]:
            assert c["nullable"], f"{full}.{c['name']} must be optional so DM1 data stays valid"
            assert not (c["pk"] or c["unique"] or c["fk"]), f"{full}.{c['name']}"


def test_dm2_never_changes_a_dm1_check_rule_only_adds(dm1, dm2):
    for full, old in dm1.items():
        extra = dm2[full]["checks"][len(old["checks"]):]
        assert bool(extra) == (full in APPROVED_ADDED_COLUMNS and full != "silver.business"), full


def test_the_dm2_bronze_feeds_keep_dm1_feeds_and_only_append(dm1):
    old = model.feed_columns("DM1")
    new = model.feed_columns("DM2")
    assert set(new) - set(old) == APPROVED_NEW_FEEDS
    for feed, columns in old.items():
        assert new[feed][: len(columns)] == columns, feed
    assert new["watchlist_entry"][len(old["watchlist_entry"]):] == [
        "identifier_type", "identifier_value", "alias_group_id", "program_code", "program_name"]
    assert new["business"][len(old["business"]):] == ["registration_identifier"]
    unchanged = [f for f in old if new[f] == old[f]]
    assert len(unchanged) == len(old) - 2


def test_the_protected_identifiers_follow_the_existing_token_convention(dm2):
    business = {c["name"]: c for c in dm2["silver.business"]["columns"]}
    entry = {c["name"]: c for c in dm2["silver.watchlist_entry"]["columns"]}
    feeds = model.feed_columns("DM2")
    for column in (entry["identifier_token"], business["registration_id_token"]):
        assert column["name"].endswith("_token") and column["pii"] == "QUASI" and column["nullable"]
    assert "identifier_value" in feeds["watchlist_entry"] and "identifier_token" not in feeds["watchlist_entry"]
    assert "registration_identifier" in feeds["business"] and "registration_id_token" not in feeds["business"]
    # a customer's national identifier is protected the same way, so equal identifiers can give equal tokens
    assert any(c["name"] == "national_id_token" for c in model.tables("DM1")["silver_restricted.customer_pii"]["columns"])


def test_the_two_new_answer_key_tables_exist_only_in_eval_and_are_restricted(dm2):
    assert model.answer_tables("DM2") == (*model.ANSWER_TABLES, "scenario_template", "scenario_link")
    for name in ("scenario_template", "scenario_link"):
        table = dm2[f"eval.{name}"]
        assert table["restricted"] and table["schema"] == "eval" and table["source_feed"] is None
        assert model.answer_columns(name, "DM2") == [c["name"] for c in table["columns"]]
        with pytest.raises(KeyError):
            model.answer_columns(name)  # not in DM1
    assert "scenario_template" not in model.model("DM2")["bronze"]["feeds"] and "scenario_link" not in model.feed_columns("DM2")


def test_no_template_or_scenario_word_reaches_a_production_table(dm2):
    production = [t for t in dm2.values() if t["schema"] != "eval"]
    words = [c["name"] for t in production for c in t["columns"] if re.search(r"template|scenario|signature|planted", c["name"])]
    assert words == []


def test_a_customer_or_account_can_never_be_a_shared_entity(dm2):
    rule = next(r for r in dm2["eval.scenario_link"]["checks"] if "link_entity_type" in r)
    assert "'CUSTOMER'" not in rule and "'ACCOUNT'" not in rule
    assert all(f"'{x}'" in rule for x in ("BUSINESS", "COUNTERPARTY", "DEVICE", "WALLET"))
    assert "scenario_id <> linked_scenario_id" in dm2["eval.scenario_link"]["checks"]


def test_the_dm2_design_has_no_consistency_errors(spec):
    assert spec.check_model(spec.build_model("DM2")) == []


def test_every_dm2_link_is_drawn_and_every_dm2_table_is_in_a_picture(spec):
    extended = spec.build_model("DM2")
    drawn = spec.render_er(extended)
    for t in extended["tables"]:
        for c in t["columns"]:
            if c["fk"]:
                parent, child = spec._entity(c["fk"].rsplit(".", 1)[0]), spec._entity(spec.full_name(t))
                assert re.search(rf"\b{parent} \|[|o]--o\{{ {child} : \"{c['name']}\"", drawn), f"{child}.{c['name']}"


def test_the_dm2_document_matches_the_design_and_lists_only_the_additions(spec):
    committed = (DESIGN / "DM2_ADDITIONS.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == spec.outputs_dm2(spec.build_model(), spec.build_model("DM2"))["DM2_ADDITIONS.md"], \
        "run: python docs/design/model_spec.py (DM2_ADDITIONS.md is stale)"
    assert "no dm1 table loses, renames or retypes a column" in committed.lower()
    for full in {*APPROVED_ADDED_COLUMNS, *APPROVED_NEW_TABLES}:
        assert full in committed


def test_a_damaged_dm2_is_caught_by_the_checker(spec):
    broken = spec.build_model("DM2")
    table = next(t for t in broken["tables"] if t["name"] == "watchlist_alias")
    table["columns"][1]["fk"] = "silver.nowhere.watchlist_entry_id"
    assert any("unknown table" in e for e in spec.check_model(broken))
    broken = spec.build_model("DM2")
    alias = next(t for t in broken["tables"] if t["name"] == "watchlist_alias")
    alias["checks"] = []
    assert any("alias_kind" in e and "no CHECK rule" in e for e in spec.check_model(broken))
