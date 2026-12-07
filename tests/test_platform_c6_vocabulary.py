"""The scenario vocabulary and the development templates (D-149): the words allowed, the words refused, and what the 108
templates contain. No data is made here; the templates are read and checked as files.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from aml_platform.generator.c6 import signature, vocabulary

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "aml_platform" / "generator" / "c6"
TEMPLATES = vocabulary.load_folder()
BY_TYPOLOGY = {code: [t for t in TEMPLATES if t["typology"] == code] for code in vocabulary.TYPOLOGY_CODES}


def first(typology: str = "STRUCTURING", id_: str = "T1") -> dict:
    """Output: a private copy of one template to damage."""
    return copy.deepcopy(next(t for t in TEMPLATES if t["typology"] == typology and t["id"] == id_))


# ---------- the approved templates and families, all 12 typologies ----------


def test_there_are_twelve_typologies_each_with_templates_1_to_4_and_families_1_to_5():
    assert len(vocabulary.TYPOLOGY_CODES) == 12 and len(TEMPLATES) == 108
    for code, found in BY_TYPOLOGY.items():
        assert [t["id"] for t in found] == ["T1", "T2", "T3", "T4", "L1", "L2", "L3", "L4", "L5"], code
        assert [t["set"] for t in found] == ["DEVELOPMENT_TEMPLATE"] * 4 + ["DEVELOPMENT_FAMILY"] * 5, code


def test_every_template_obeys_the_vocabulary():
    assert {t["typology"] + t["id"]: vocabulary.lines(t) for t in TEMPLATES if vocabulary.lines(t)} == {}


def test_the_typology_definitions_are_separate_plain_words_with_no_numbers():
    definitions = vocabulary.definitions()
    assert set(definitions) == set(vocabulary.TYPOLOGY_CODES)
    for code, entry in definitions.items():
        assert set(entry) == {"name", "definition", "evidence", "source"}
        assert not re.search(r"\d", entry["definition"]), code  # a definition names no amount, count or limit
        assert not vocabulary.BANNED.search(entry["definition"]), code
        assert set(entry["evidence"]) <= set(vocabulary.EVIDENCE) and "TRANSACTION" in entry["evidence"]


def test_no_template_says_how_it_would_be_found():
    banned = []
    for t in TEMPLATES:
        text = json.dumps(t)
        if vocabulary.BANNED.search(text):
            banned.append(f"{t['typology']} {t['id']}")
    assert banned == []


def test_the_withdrawn_held_out_drafts_are_not_reused():
    spec = (ROOT / "docs" / "platform" / "PHASE6C_DATASET_SPEC.md").read_text(encoding="utf-8")
    withdrawn = re.findall(r"^\| T[56] \| ([^|]+?) \|.*WITHDRAWN draft", spec, flags=re.MULTILINE)
    assert len(withdrawn) == 24
    ours = " ".join(f"{t['name']} {t['story']}".lower() for t in TEMPLATES)
    assert [name for name in withdrawn if name.lower() in ours] == []
    assert {t["id"] for t in TEMPLATES}.isdisjoint({"T5", "T6", "L6", "L7"})


def test_a_template_or_family_numbered_beyond_the_development_set_is_refused():
    for bad in ("T5", "T6", "L6", "L7", "T0"):
        template = first()
        template["id"] = bad
        assert "template.id: id_does_not_fit_the_set" in vocabulary.lines(template), bad
    template = first()
    template["set"] = "HELDOUT_TEMPLATE"
    assert "template.set: not_a_development_set" in vocabulary.lines(template)


def test_every_look_alike_family_shares_a_sign_with_its_typologys_templates():
    for code, found in BY_TYPOLOGY.items():
        laundering = set().union(*(t.get("resembles", []) for t in found if t["id"][0] == "T"))
        innocent = set().union(*(t.get("resembles", []) for t in found if t["id"][0] == "L"))
        assert laundering & innocent, f"{code}: the look-alikes resemble nothing of the real thing"


def test_a_look_alike_family_is_never_marked_as_hiding_anything_it_does_not_do():
    for t in TEMPLATES:
        if t["id"][0] == "L":
            assert t["hides_by"] in ("none", "slow", "split", "blend")
            assert t.get("story"), t["id"]


def test_the_interpreter_and_the_vocabulary_hold_no_typology_logic():
    """What a typology is lives in typologies.json and the templates, not in the code that plays them."""
    for name in ("interpreter.py", "signature.py"):
        text = (PACKAGE / name).read_text(encoding="utf-8")
        assert not [code for code in vocabulary.TYPOLOGY_CODES if code in text], name
        assert not re.search(r"threshold|limit_usd|REPORTING", text, flags=re.IGNORECASE), name


def test_the_documented_vocabulary_names_every_word_the_code_allows():
    doc = (ROOT / "docs" / "platform" / "C6_TEMPLATE_VOCABULARY.md").read_text(encoding="utf-8")
    words = [*vocabulary.OPS, *vocabulary.ACTOR_KEYS, *vocabulary.ELIGIBILITY, *vocabulary.SHAPES, *vocabulary.HIDES_BY, *vocabulary.EXPECT_KEYS,
             *vocabulary.RESEMBLES, *vocabulary.PARTY_CATEGORIES, *vocabulary.WALLET_CATEGORIES, *vocabulary.COUNTRY_CLASSES, *vocabulary.ROLES]
    assert [w for w in words if w not in doc] == []


# ---------- the vocabulary refuses what it should ----------


@pytest.mark.parametrize(
    "damage, expected",
    [
        (lambda t: t.update(typology="TAX_FRAUD"), "template.typology: unknown_typology"),
        (lambda t: t.update(shape="spiral"), "template.shape: unknown_shape"),
        (lambda t: t.update(hides_by="magic"), "template.hides_by: unknown"),
        (lambda t: t.pop("expect"), "template.expect: missing"),
        (lambda t: t.update(threshold=9000), "template.threshold: not_allowed"),
        (lambda t: t.update(story="flagged by the alert rule"), "template.story: detection_word_in_text"),
        (lambda t: t["steps"][0].update(kind="BARTER"), "steps[0].kind: unknown_payment_kind"),
        (lambda t: t["steps"][0].update(op="teleport"), "steps[0]: unknown_op"),
        (lambda t: t["steps"][0].update(score=1), "steps[0].score: not_allowed"),
        (lambda t: t["steps"][1].update({"from": "nobody"}), "steps[1].from: no_such_actor"),
        (lambda t: t["steps"][0].update(usd=[9, 1]), "steps[0].usd: bad_range"),
        (lambda t: t["steps"][0].update(usd={"vibes": 3}), "steps[0].usd: unknown_form"),
        (lambda t: t["actors"]["me"].update(kind="robot"), "actors.me: unknown_kind"),
        (lambda t: t["actors"]["dest"].update(category="PIRACY"), "actors.dest.category: unknown_category"),
        (lambda t: t["actors"]["me"].update(who=5), "actors.me.who: no_such_customer"),
        (lambda t: t["customers"].update(type="rich_people"), "template.customers.type: unknown_kind"),
        (lambda t: t["expect"].update(alerts=[1, 2]), "expect.alerts: unknown_evidence"),
        (lambda t: t["steps"][0].update(at=200), "template.steps: runs_past_the_latest_day"),
        (lambda t: t["steps"][1].update(at={"after": "never_tagged", "days": 1}), "steps[1].at: bad_or_unknown_tag"),
    ],
)
def test_the_vocabulary_refuses_a_template_that_breaks_it(damage, expected):
    template = first()
    damage(template)
    assert expected in vocabulary.lines(template)


def test_a_template_cannot_promise_a_record_its_typology_does_not_have():
    template = first("STRUCTURING", "T1")
    template["expect"]["invoices"] = [1, 2]
    assert "expect.invoices: evidence_not_in_the_typology" in vocabulary.lines(template)
    template = first("TRADE_BASED", "T1")
    assert vocabulary.lines(template) == []  # a trade typology may


def test_the_checker_never_echoes_the_content_of_a_template():
    template = first()
    template["story"] = "SECRET-CONTENT-123"
    template["wibble"] = "SECRET-CONTENT-456"
    template["steps"][0]["kind"] = "SECRET-CONTENT-789"
    shown = " ".join(vocabulary.lines(template))
    assert shown and "SECRET" not in shown


def test_the_vocabulary_has_no_held_out_set():
    assert vocabulary.SETS == ("DEVELOPMENT_TEMPLATE", "DEVELOPMENT_FAMILY")


# ---------- signatures ----------


def test_a_signature_is_made_of_controlled_words_only():
    for t in TEMPLATES:
        sig = signature.signature(t)
        assert set(sig) == set(signature.FIELDS)
        assert sig["shape"] in vocabulary.SHAPES and sig["hides_by"] in vocabulary.HIDES_BY
        assert sig["speed"] in ("FAST", "MEDIUM", "SLOW")
        assert set(sig["ops"]) <= set(vocabulary.OPS) and set(sig["kinds"]) <= set(vocabulary.PAYMENT_KINDS)
        assert set(sig["evidence"]) <= set(vocabulary.EVIDENCE)
        assert json.loads(signature.text(sig)) == sig


def test_the_signature_carries_no_template_content_nor_any_amount():
    for t in TEMPLATES:
        text = signature.text(signature.signature(t))
        assert t["name"] not in text and t["story"] not in text and not re.search(r"\d", text)


def test_comparing_signatures_gives_only_counts_and_a_level():
    one, other = signature.signature(first("STRUCTURING", "T1")), signature.signature(first("TRADE_BASED", "T1"))
    assert signature.compare(one, one) == {"same_fields": 8, "of": 8, "level": "high"}
    result = signature.compare(one, other)
    assert set(result) == {"same_fields", "of", "level"} and result["level"] == "none"
    near = dict(one, shape="chain", ops=["pay"])
    assert signature.compare(one, near)["same_fields"] == 6 and signature.compare(one, near)["level"] == "partial"


def test_the_signature_row_has_exactly_the_columns_of_the_evaluation_table():
    from aml_platform import model

    row = signature.row("SCN_1", first())
    assert list(row) == model.answer_columns("scenario_template", "DM2")
    assert row["template_set"] == "DEVELOPMENT_TEMPLATE" and row["template_code"] == "T1"
    assert json.loads(row["signature"]) == signature.signature(first())
