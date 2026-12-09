"""Acceptance of a c6 development dataset that the data checker does not cover: exact story counts and fairness (D-158).

    python -m aml_platform.quality.acceptance --data local_data/c6_a

The dataset specification asks, per typology, for 20 laundering and 40 look-alike stories, shared evenly over the
templates, and for the look-alikes to come from the same eligible customers in the fixed proportion of two to one
(design rule L4). These rules read the answer key, so they are a check of the generator and never an input of
detection. They refuse any dataset that is not made of a development seed, so a sealed answer key cannot be opened here.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from aml_platform import vault
from aml_platform.generator import writer
from aml_platform.generator.c6 import vocabulary
from aml_platform.generator.c6.plan import CYCLE, PER_CYCLE, templates
from aml_platform.quality import loader
from aml_platform.quality.checks import Result
from aml_platform.quality.loader import Dataset
from aml_platform.quality.report import read_settings

# what each of the vocabulary's kinds of eligible customer must be; "any" may be either
COMPANY_KINDS = ("trader", "shell_like", "cash_business", "company")
PERSON_KINDS = ("person", "person_with_income", "modest_spender", "recent_joiner", "multi_account", "sole_trader")
LOOKALIKES_PER_LAUNDERING = PER_CYCLE["DEVELOPMENT_FAMILY"] // PER_CYCLE["DEVELOPMENT_TEMPLATE"]


class RefusedError(RuntimeError):
    """The dataset may not be opened by this check."""


def expected_counts(parts: int) -> dict[tuple[str, str], int]:
    """Input: a number of parts that is a multiple of three. Output: (typology, template) -> how many stories it must have."""
    cycles = parts // CYCLE
    wanted = {}
    for typology in vocabulary.TYPOLOGY_CODES:
        for kind, total in PER_CYCLE.items():
            ids = sorted(t for (code, t), spec in templates().items() if code == typology and spec["set"] == kind)
            for t in ids:
                wanted[(typology, t)] = total * cycles // len(ids)
    return wanted


def count_rules(stories: list[dict], parts: int) -> list[Result]:
    """Input: one row per story (typology, template, is_illicit) and the number of parts. Output: the count rules."""
    wanted = expected_counts(parts)
    held = Counter((s["typology_code"], s["template_code"]) for s in stories)
    wrong_template = sum(held.get(key, 0) != count for key, count in wanted.items()) + len(set(held) - set(wanted))
    cycles = parts // CYCLE
    typologies = vocabulary.TYPOLOGY_CODES
    by_kind = Counter((s["typology_code"], s["is_illicit"]) for s in stories)
    per_typology = {True: PER_CYCLE["DEVELOPMENT_TEMPLATE"] * cycles, False: PER_CYCLE["DEVELOPMENT_FAMILY"] * cycles}
    mislabelled = sum(s["is_illicit"] != s["template_code"].startswith("T") for s in stories)
    return [
        Result("eval.scenario", "every_typology_has_its_laundering_stories", len(typologies),
               sum(by_kind.get((t, True), 0) != per_typology[True] for t in typologies)),
        Result("eval.scenario", "every_typology_has_its_look_alike_stories", len(typologies),
               sum(by_kind.get((t, False), 0) != per_typology[False] for t in typologies)),
        Result("eval.scenario_template", "every_development_template_has_its_share", len(wanted), wrong_template),
        Result("eval.scenario_template", "only_templates_one_to_four_are_laundering", len(stories), mislabelled),
    ]


def fairness_rules(stories: list[dict], customers: dict[str, list[str]]) -> list[Result]:
    """Input: the stories and story id -> the kinds (INDIVIDUAL or BUSINESS) of its customers. Output: the L4 rules.

    Two look-alikes for each laundering story of a typology, every story has a customer, and no customer is of a kind
    the story's own template does not ask for (a laundering story and a look-alike draw from the same pool by the same
    rule, so neither can use a customer the other could not).
    """
    typologies = vocabulary.TYPOLOGY_CODES
    by_kind = Counter((s["typology_code"], s["is_illicit"]) for s in stories)
    unfair = sum(by_kind.get((t, False), 0) != LOOKALIKES_PER_LAUNDERING * by_kind.get((t, True), 0) for t in typologies)
    outside = checked = 0
    for story in stories:
        spec = templates()[(story["typology_code"], story["template_code"])]["customers"]
        for kind in customers.get(story["scenario_id"], ()):
            checked += 1
            outside += (spec["type"] in COMPANY_KINDS and kind != "BUSINESS") or (spec["type"] in PERSON_KINDS and kind != "INDIVIDUAL")
    return [
        Result("eval.scenario", "two_look_alikes_for_each_laundering_story", len(typologies), unfair),
        Result("eval.scenario_entity", "every_story_has_a_customer", len(stories),
               sum(not customers.get(s["scenario_id"]) for s in stories)),
        Result("eval.scenario_entity", "every_customer_is_of_a_kind_the_template_asks", checked, outside),
    ]


def pool_shares(stories: list[dict], customers: dict[str, list[str]]) -> dict[str, dict]:
    """Output: per typology, the share of companies among laundering and among look-alike customers (reported, not judged)."""
    found: dict[str, dict[bool, Counter]] = defaultdict(lambda: {True: Counter(), False: Counter()})
    for story in stories:
        found[story["typology_code"]][story["is_illicit"]].update(customers.get(story["scenario_id"], ()))
    share = lambda c: round(c["BUSINESS"] / max(sum(c.values()), 1), 3)
    return {t: {"laundering_company_share": share(found[t][True]), "look_alike_company_share": share(found[t][False])}
            for t in sorted(found)}


def read(data: Dataset) -> tuple[list[dict], dict[str, list[str]]]:
    """Input: a loaded dataset. Output: (one row per story, story id -> its customers' kinds)."""
    stories = [
        {"scenario_id": r["scenario_id"], "typology_code": r["typology_code"], "template_code": r["template_code"],
         "is_illicit": str(r["is_illicit"]).lower() in ("true", "1")}
        for r in data.rows("SELECT s.scenario_id, s.typology_code, s.is_illicit, t.template_code FROM eval_scenario s "
                           "JOIN eval_scenario_template t ON t.scenario_id = s.scenario_id")
    ]
    customers: dict[str, list[str]] = defaultdict(list)
    for r in data.rows("SELECT e.scenario_id, c.customer_type FROM eval_scenario_entity e "
                       "JOIN silver_customer c ON c.customer_id = e.entity_id WHERE e.entity_type = 'CUSTOMER'"):
        customers[r["scenario_id"]].append(r["customer_type"])
    return stories, dict(customers)


def examine(folder: Path) -> dict:
    """Input: a complete c6 development dataset. Output: the rules' results, the pool shares and whether it is accepted.

    Raises RefusedError for another dataset: only development seeds, and only a number of parts that holds the
    specification's counts.
    """
    try:
        cfg = read_settings(folder)
        if cfg.profile != "c6" or cfg.seed not in vault.DEVELOPMENT_SEEDS.values():
            raise RefusedError("only a c6 dataset made with a development seed may be examined")
        writer.verify_dataset(folder, cfg)
        parts = writer.started_parts(folder, cfg)
    except writer.OutputError as error:  # not a complete dataset
        raise RefusedError(str(error)) from error
    if parts < CYCLE or parts % CYCLE:
        raise RefusedError(f"the specification's counts need {CYCLE} parts; this dataset holds {parts}")
    stories, customers = read(loader.load(folder, cfg.data_model))
    results = count_rules(stories, parts) + fairness_rules(stories, customers)
    return {
        "dataset": folder.name, "seed": cfg.seed, "parts": parts, "stories": len(stories),
        "rules": [{"table": r.table, "rule": r.rule_id, "checked": r.rows_checked, "failed": r.rows_failed} for r in results],
        "pool_shares": pool_shares(stories, customers),
        # a rule that judged nothing proves nothing
        "accepted": all(r.rows_failed == 0 and r.rows_checked > 0 for r in results),
    }


def main(argv: list[str] | None = None) -> int:
    """Prints the verdict as JSON. Output: 0 when accepted, 1 when a rule failed, 2 when refused."""
    parser = argparse.ArgumentParser(prog="python -m aml_platform.quality.acceptance")
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        verdict = examine(args.data)
    except RefusedError as error:
        sys.stdout.write(f"refused: {error}\n")
        return 2
    sys.stdout.write(json.dumps(verdict, indent=1) + "\n")
    return 0 if verdict["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
