"""Stage 6C-3 (D-158): the exact story counts and the fairness rules of a development dataset.

The stories come from the generator's own plan (no payments are made) or, once, from the small dry-run dataset, so that
the rules' queries are run on real answer-key tables.
"""

from collections import defaultdict
from dataclasses import replace

import pytest

from aml_platform import model
from aml_platform.generator import reference, writer
from aml_platform.generator.c6 import plan, vocabulary
from aml_platform.generator.config import C6_DEV, C6_DRY
from aml_platform.generator.population import build_cell
from aml_platform.quality import acceptance, loader


def planned_stories(seed: int, parts: int = 3) -> tuple[list[dict], dict[str, list[str]]]:
    """Output: the stories the plan gives a dataset, each with one customer of a kind its template asks for."""
    stories, customers = [], {}
    for part in range(1, parts + 1):
        for item in plan.part_items(replace(C6_DEV, seed=seed), part):
            story = {"scenario_id": str(item.number), "typology_code": item.typology, "template_code": item.template,
                     "is_illicit": item.illicit}
            stories.append(story)
            kind = plan.templates()[(item.typology, item.template)]["customers"]["type"]
            customers[story["scenario_id"]] = ["BUSINESS" if kind in acceptance.COMPANY_KINDS else "INDIVIDUAL"]
    return stories, customers


def failures(results) -> set[str]:
    """Output: the names of the rules that failed."""
    return {r.rule_id for r in results if r.rows_failed}


def test_the_counts_are_five_per_laundering_template_and_eight_per_family():
    wanted = acceptance.expected_counts(3)
    assert len(wanted) == 108
    assert {n for (_, t), n in wanted.items() if t.startswith("T")} == {5}
    assert {n for (_, t), n in wanted.items() if not t.startswith("T")} == {8}
    per_typology = defaultdict(int)
    for (typology, template), count in wanted.items():
        per_typology[typology, template.startswith("T")] += count
    assert {per_typology[t, True] for t in vocabulary.TYPOLOGY_CODES} == {20}
    assert {per_typology[t, False] for t in vocabulary.TYPOLOGY_CODES} == {40}
    assert acceptance.expected_counts(6) == {key: 2 * count for key, count in wanted.items()}


@pytest.mark.parametrize("seed", [61000001, 62000001])
def test_the_plan_of_each_development_dataset_passes_every_rule(seed):
    stories, customers = planned_stories(seed)
    results = acceptance.count_rules(stories, 3) + acceptance.fairness_rules(stories, customers)
    assert len(stories) == 720 and len(results) == 7
    assert failures(results) == set() and all(r.rows_checked for r in results)


def test_a_missing_story_is_seen_by_the_count_and_the_ratio():
    stories, customers = planned_stories(61000001)
    gone = next(s for s in stories if s["is_illicit"])
    short = [s for s in stories if s is not gone]
    assert failures(acceptance.count_rules(short, 3)) == {
        "every_typology_has_its_laundering_stories", "every_development_template_has_its_share"}
    assert failures(acceptance.fairness_rules(short, customers)) == {"two_look_alikes_for_each_laundering_story"}


def test_stories_moved_between_templates_or_mislabelled_are_seen():
    stories, _ = planned_stories(61000001)
    first = next(s for s in stories if s["template_code"] == "T1")
    first["template_code"] = "T2"
    assert failures(acceptance.count_rules(stories, 3)) == {"every_development_template_has_its_share"}
    first["is_illicit"] = False
    assert "only_templates_one_to_four_are_laundering" in failures(acceptance.count_rules(stories, 3))


def test_a_customer_of_the_wrong_kind_or_no_customer_is_unfair():
    stories, customers = planned_stories(61000001)
    kind_of = lambda s: plan.templates()[(s["typology_code"], s["template_code"])]["customers"]["type"]
    company = next(s for s in stories if kind_of(s) in acceptance.COMPANY_KINDS)
    person = next(s for s in stories if kind_of(s) in acceptance.PERSON_KINDS)
    customers[company["scenario_id"]] = ["INDIVIDUAL"]
    assert failures(acceptance.fairness_rules(stories, customers)) == {"every_customer_is_of_a_kind_the_template_asks"}
    customers[company["scenario_id"]], customers[person["scenario_id"]] = ["BUSINESS"], ["BUSINESS"]
    assert failures(acceptance.fairness_rules(stories, customers)) == {"every_customer_is_of_a_kind_the_template_asks"}
    del customers[person["scenario_id"]]
    assert failures(acceptance.fairness_rules(stories, customers)) == {"every_story_has_a_customer"}


def test_every_kind_of_eligible_customer_is_classified_as_the_generator_chooses_it():
    assert set(acceptance.COMPANY_KINDS) | set(acceptance.PERSON_KINDS) | {"any"} == set(vocabulary.ELIGIBILITY)
    assert not set(acceptance.COMPANY_KINDS) & set(acceptance.PERSON_KINDS)
    cell = build_cell(C6_DEV, reference.build(C6_DEV, model.typologies()), 1)
    for kind, rule in vocabulary.ELIGIBILITY.items():
        chosen = [c for c in cell.customers if rule(cell, c, "A")]
        if kind in acceptance.COMPANY_KINDS:
            assert all(c.is_business for c in chosen), kind
        elif kind in acceptance.PERSON_KINDS:
            assert not any(c.is_business for c in chosen), kind


def test_the_queries_read_the_answer_key_of_real_data(tmp_path):
    cfg = replace(C6_DRY, payments=5000)
    writer.generate(cfg, tmp_path, parts=1, save_by="part")
    stories, customers = acceptance.read(loader.load(tmp_path, cfg.data_model))
    assert len(stories) == 108 and set(customers) == {s["scenario_id"] for s in stories}
    found = acceptance.fairness_rules(stories, customers)
    # the dry run holds every template once (four laundering, five look-alike), so only the ratio of two to one is off
    assert failures(found) == {"two_look_alikes_for_each_laundering_story"}
    assert set(acceptance.pool_shares(stories, customers)) == set(vocabulary.TYPOLOGY_CODES)


@pytest.mark.parametrize("cfg, parts, why", [(C6_DRY, 3, "development seed"), (replace(C6_DEV, seed=123456789), 3, "development seed"),
                                             (C6_DEV, 2, "3 parts")])
def test_only_a_whole_development_dataset_may_be_examined(monkeypatch, tmp_path, cfg, parts, why):
    monkeypatch.setattr(acceptance, "read_settings", lambda folder: cfg)
    monkeypatch.setattr(acceptance.writer, "verify_dataset", lambda folder, recipe: None)
    monkeypatch.setattr(acceptance.writer, "started_parts", lambda folder, recipe: parts)
    monkeypatch.setattr(acceptance.loader, "load", lambda *a: pytest.fail("the answer key was opened"))
    with pytest.raises(acceptance.RefusedError, match=why):
        acceptance.examine(tmp_path)
    assert acceptance.main(["--data", str(tmp_path)]) == 2


def test_a_folder_that_is_not_a_dataset_is_refused_not_crashed(tmp_path, capsys):
    assert acceptance.main(["--data", str(tmp_path)]) == 2 and "refused:" in capsys.readouterr().out


def test_the_program_says_accepted_only_when_every_rule_passed(monkeypatch, tmp_path, capsys):
    for accepted, code in ((True, 0), (False, 1)):
        monkeypatch.setattr(acceptance, "examine", lambda folder, a=accepted: {"accepted": a})
        assert acceptance.main(["--data", str(tmp_path)]) == code
    capsys.readouterr()
