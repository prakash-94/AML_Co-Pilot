"""The Phase 1 data design: it is consistent, its checker catches damage, and the committed documents match it.

These tests use no Databricks and create no tables. They show the design is consistent, not that it works there.
"""

import ast
import importlib.util
import re
import sqlite3
from pathlib import Path

import pytest

DESIGN = Path(__file__).resolve().parents[1] / "docs" / "design"
_spec = importlib.util.spec_from_file_location("model_spec", DESIGN / "model_spec.py")
spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spec)


@pytest.fixture
def model():
    return spec.build_model()


def table_of(model, full):
    return next(t for t in model["tables"] if spec.full_name(t) == full)


def column_of(model, full, name):
    return next(c for c in table_of(model, full)["columns"] if c["name"] == name)


def test_the_design_has_no_consistency_errors(model):
    assert spec.check_model(model) == []


def test_the_definition_file_defines_each_function_once():
    """A second definition silently replaces the first; CI's lint command does not cover docs/."""
    tree = ast.parse((DESIGN / "model_spec.py").read_text(encoding="utf-8"))
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    assert sorted(names) == sorted(set(names))
    assert all(ast.get_docstring(node) for node in tree.body if isinstance(node, ast.FunctionDef))


@pytest.mark.parametrize("name", ["data_model.json", "DATA_DICTIONARY.md", "ER_DIAGRAMS.md"])
def test_the_committed_file_matches_the_definition(model, name):
    committed = (DESIGN / name).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == spec.outputs(model)[name], f"run: python docs/design/model_spec.py ({name} is stale)"


def test_every_foreign_key_is_drawn_in_an_er_diagram(model):
    diagrams = spec.render_er(model)
    undrawn = []
    for t in model["tables"]:
        for c in t["columns"]:
            if c["fk"]:
                parent, child = spec._entity(c["fk"].rsplit(".", 1)[0]), spec._entity(spec.full_name(t))
                if not re.search(rf"\b{parent} \|[|o]--o\{{ {child} : \"{c['name']}\"", diagrams):
                    undrawn.append(f"{spec.full_name(t)}.{c['name']}")
    assert undrawn == []


def _break_missing_target(m):
    column_of(m, "silver.account_holder", "account_id")["fk"] = "silver.nowhere.account_id"


def _break_type(m):
    column_of(m, "silver.account_holder", "account_id")["type"] = "INT"


def _break_link_into_eval(m):
    column_of(m, "gold.alert", "run_id").update(fk="eval.scenario.scenario_id")


def _break_personal_data(m):
    column_of(m, "silver.customer", "customer_status")["pii"] = "DIRECT"


def _break_answer_column(m):
    column_of(m, "silver.account", "account_type")["name"] = "scenario_type"


def _break_primary_key(m):
    for c in table_of(m, "silver.account")["columns"]:
        c["pk"] = False


def _break_value_list(m):
    t = table_of(m, "silver.device")
    t["checks"] = [r for r in t["checks"] if "device_type" not in r]


def _break_silent_incomplete(m):
    t = table_of(m, "gold.alert")
    t["checks"] = [r for r in t["checks"] if "incomplete_reasons" not in r]


def _break_optional_check(m):
    table_of(m, "silver.account")["checks"].append("closed_date > opened_date")


def _break_missing_entity(m):
    m["tables"] = [t for t in m["tables"] if spec.full_name(t) != "silver.fx_rate"]


def _break_coverage(m):
    m["typology_coverage"][0]["needs"].append("silver.account.does_not_exist")


def _break_restricted_schema(m):
    table_of(m, "silver.device")["restricted"] = True


def _break_nullable_key(m):
    column_of(m, "silver.account", "account_id")["nullable"] = True


def _break_clustering(m):
    table_of(m, "silver.account")["cluster_by"] = ["no_such_column"]


@pytest.mark.parametrize("damage, expected", [
    (_break_restricted_schema, "schema that others can be granted"),
    (_break_nullable_key, "may not be nullable"),
    (_break_clustering, "unknown column"),
    (_break_missing_target, "unknown table"),
    (_break_type, "differs from"),
    (_break_link_into_eval, "INTO the ground truth"),
    (_break_personal_data, "outside silver_restricted"),
    (_break_answer_column, "answer-like column"),
    (_break_primary_key, "no primary key"),
    (_break_value_list, "no CHECK rule"),
    (_break_silent_incomplete, "without a stated reason"),
    (_break_optional_check, "when it is empty"),
    (_break_missing_entity, "required entity"),
    (_break_coverage, "does not exist"),
])
def test_the_checker_catches_a_damaged_design(model, damage, expected):
    damage(model)
    errors = spec.check_model(model)
    assert any(expected in e for e in errors), errors


def test_no_identity_outside_eval_can_follow_a_link_to_the_answers(model):
    pointing_in = [f"{spec.full_name(t)}.{c['name']}" for t in model["tables"] if t["schema"] != "eval"
                   for c in t["columns"] if (c["fk"] or "").startswith("eval.")]
    assert pointing_in == []


def test_the_bronze_feeds_send_raw_values_and_not_computed_columns(model):
    feeds = model["bronze"]["feeds"]
    payment = feeds["bronze.payment_transaction_raw"]
    assert "conductor_id_number" in payment and "conductor_token" not in payment
    assert not {"event_date", "amount_usd", "fx_rate_date"} & set(payment)
    assert {"full_name", "phone_number", "customer_type"} <= set(feeds["bronze.customer_raw"])
    assert not any(c.endswith("_token") for cols in feeds.values() for c in cols), feeds
    assert not any("scenario" in c or "label" in c for cols in feeds.values() for c in cols)


def _sqlite():
    db = sqlite3.connect(":memory:")
    db.create_function("to_date", 1, lambda value: None if value is None else str(value)[:10])
    db.create_function("size", 1, lambda value: -1 if value is None else len([x for x in str(value).split(",") if x]))
    return db


def _accepted(model, full, values):
    """Evaluate a table's CHECK rules on one example row, rejecting any rule that is not TRUE (as Delta does)."""
    t = table_of(model, full)
    columns = [c["name"] for c in t["columns"]]
    select = ", ".join(f"? AS {c}" for c in columns)
    rules = ", ".join(f"({r})" for r in t["checks"])
    row = _sqlite().execute(f"SELECT {rules} FROM (SELECT {select})", [values.get(c) for c in columns]).fetchone()
    return all(v == 1 for v in row)


def test_every_check_rule_is_readable_sql(model):
    for t in model["tables"]:
        if t["checks"]:
            _accepted(model, spec.full_name(t), {})  # raises if a rule has a syntax error or unknown column


GOOD_PAYMENT = {"amount": 100, "amount_usd": 100, "currency_code": "USD", "transaction_status": "COMPLETED", "channel": "ONLINE",
                "event_ts": "2026-01-05 10:00:00", "event_date": "2026-01-05"}
OUR_1, OUR_2, CASH = {"originator_account_id": "ACC_1"}, {"beneficiary_account_id": "ACC_2"}, {"location_id": "LOC_1", "channel": "BRANCH"}
OUTSIDE_FROM, OUTSIDE_TO = {"originator_counterparty_id": "CPY_1"}, {"beneficiary_counterparty_id": "CPY_2"}


@pytest.mark.parametrize("name, parts, accepted", [
    ("cash deposit", [{"transaction_type": "CASH_DEPOSIT"}, OUR_2, CASH], True),
    ("cash deposit by someone else", [{"transaction_type": "CASH_DEPOSIT", "conductor_token": "T1"}, OUR_2, CASH], True),
    ("cash withdrawal", [{"transaction_type": "CASH_WITHDRAWAL"}, OUR_1, CASH], True),
    ("wire between our accounts", [{"transaction_type": "WIRE"}, OUR_1, OUR_2], True),
    ("wire from outside", [{"transaction_type": "WIRE"}, OUTSIDE_FROM, OUR_2], True),
    ("card purchase", [{"transaction_type": "CARD_PURCHASE"}, OUR_1, OUTSIDE_TO], True),
    ("internal transfer", [{"transaction_type": "INTERNAL_TRANSFER"}, OUR_1, OUR_2], True),
    ("cash deposit naming a payer", [{"transaction_type": "CASH_DEPOSIT"}, OUTSIDE_FROM, OUR_2, CASH], False),
    ("cash withdrawal with a receiver", [{"transaction_type": "CASH_WITHDRAWAL"}, OUR_1, OUR_2, CASH], False),
    ("cash with no branch or ATM", [{"transaction_type": "CASH_DEPOSIT"}, OUR_2], False),
    ("a conductor on a wire", [{"transaction_type": "WIRE", "conductor_token": "T1"}, OUR_1, OUR_2], False),
    ("wire with no receiver", [{"transaction_type": "WIRE"}, OUR_1], False),
    ("two outside parties", [{"transaction_type": "WIRE"}, OUTSIDE_FROM, OUTSIDE_TO], False),
    ("payer given twice", [{"transaction_type": "WIRE"}, OUR_1, OUTSIDE_FROM, OUR_2], False),
    ("receiver given twice", [{"transaction_type": "WIRE"}, OUR_1, OUR_2, OUTSIDE_TO], False),
    ("internal transfer to outside", [{"transaction_type": "INTERNAL_TRANSFER"}, OUR_1, OUTSIDE_TO], False),
    ("an account paying itself", [{"transaction_type": "WIRE"}, OUR_1, {"beneficiary_account_id": "ACC_1"}], False),
    ("zero amount", [{"transaction_type": "WIRE", "amount": 0}, OUR_1, OUR_2], False),
    ("zero amount in US dollars", [{"transaction_type": "WIRE", "amount_usd": 0}, OUR_1, OUR_2], False),
    ("currency code that is not three letters", [{"transaction_type": "WIRE", "currency_code": "US"}, OUR_1, OUR_2], False),
    ("unknown type", [{"transaction_type": "GIFT"}, OUR_1, OUR_2], False),
    ("unknown channel", [{"transaction_type": "WIRE", "channel": "PIGEON"}, OUR_1, OUR_2], False),
    ("unknown status", [{"transaction_type": "WIRE", "transaction_status": "MAYBE"}, OUR_1, OUR_2], False),
    ("date that does not match the time", [{"transaction_type": "WIRE", "event_date": "2026-01-06"}, OUR_1, OUR_2], False),
])
def test_payment_rules(model, name, parts, accepted):
    row = dict(GOOD_PAYMENT)
    for part in parts:
        row.update(part)
    assert _accepted(model, "silver.payment_transaction", row) is accepted, name


@pytest.mark.parametrize("complete, reasons, accepted", [(True, "", True), (False, "HOP_LIMIT", True), (False, "", False)])
def test_an_incomplete_alert_must_say_why(model, complete, reasons, accepted):
    row = {"priority": 1, "risk_score": 50, "window_start": "2026-01-01", "window_end": "2026-01-31",
           "inputs_complete": complete, "incomplete_reasons": reasons}
    assert _accepted(model, "gold.alert", row) is accepted


def test_the_design_document_quotes_the_current_numbers(model):
    text = (DESIGN / "PHASE1_DATA_ARCHITECTURE.md").read_text(encoding="utf-8")
    tables = model["tables"]
    columns = sum(len(t["columns"]) for t in tables)
    links = sum(1 for t in tables for c in t["columns"] if c["fk"])
    rules = sum(len(t["checks"]) for t in tables)
    assert f"**{len(tables)} designed tables:**" in text
    assert f"{columns} columns, {links} foreign keys, {rules} CHECK rules" in text
    assert f"{len(model['bronze']['feeds'])} Bronze tables" in text
    diagram_words = {5: "Five", 6: "Six", 7: "Seven", 8: "Eight"}
    drawn = spec.render_er(model).count("erDiagram")  # includes the generated cross-area diagram
    assert f"{diagram_words[drawn]} diagrams of how the tables link" in text
