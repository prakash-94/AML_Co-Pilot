"""Root-cause report for false alarms, on DEVELOPMENT data only (D-133):

    python -m aml_platform.detection.evaluation.diagnose --gold <saved Gold folder> --data <dataset folder>

For each rule and each combination of signs that made it fire, it counts how many of the customers
flagged were in a laundering story of that pattern, were innocent look-alikes, or were ordinary.
It prints totals only, never ids. It refuses any dataset that is not on the development list, so the
sealed datasets can never be examined or tuned against.
"""

import argparse
import json
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from aml_platform.cloud import job as cloud_job
from aml_platform.detection import batch, screening
from aml_platform.detection import local as detection_local
from aml_platform.detection.evaluation import metrics
from aml_platform.detection.evaluation.program import NotAllowed, read
from aml_platform.detection.rules import EVERY_RULE
from aml_platform.detection.rules.base import MissingFact, evaluate
from aml_platform.gold import Places
from aml_platform.gold import local as gold_local

# Seeds of the datasets the rules may be examined and tuned on. Every other seed is refused, so
# a sealed dataset cannot be diagnosed by mistake (D-130, D-133).
DEVELOPMENT_SEEDS = {20261126: "A", 31000001: "B", 61000001: "6C-A", 62000001: "6C-B"}  # see D-158


def development_name(data: Path) -> str:
    """Input: a dataset folder. Output: its letter. Raises NotAllowed when it is not a development set."""
    config = data / "run_config.json"
    if not config.exists():
        raise NotAllowed(f"{data} has no run_config.json: its seed cannot be checked")
    seed = json.loads(config.read_text(encoding="utf-8")).get("settings", {}).get("seed")
    if seed not in DEVELOPMENT_SEEDS:
        raise NotAllowed("this dataset is not on the development list: it may not be diagnosed")
    return DEVELOPMENT_SEEDS[seed]


context: dict = {}


def findings_of(gold: Path) -> tuple[list, dict]:
    """Input: a saved Gold folder. Output: (every finding with its reasons, account -> owners)."""
    spark = detection_local.DetectionSpark(Path(tempfile.mkdtemp()))
    gold_local.restore(spark, gold)
    run_sql = cloud_job.sql_runner(spark)
    places = Places(detection_local.CATALOG)
    build = detection_local.latest_build(run_sql, places)
    reference = batch.Reference(run_sql, places)
    screening.run(spark, run_sql, places, "2026-01-01T00:00:00Z")  # names are read here and nowhere else
    found, _ = batch.detect(run_sql, places, build, reference)
    context.update(run_sql=run_sql, places=places, build=build, reference=reference)
    owners = {
        account: sorted({h[1] for h in held if h[2] in ("PRIMARY", "JOINT")})
        for account, held in reference.of_account.items()
    }
    return found, owners


def kind_of(truth: metrics.Truth, typology: str, customer: str) -> str:
    """Output: what a flagged customer is in the answer key: a laundering customer of this pattern,
    an innocent look-alike of it, a person in a story of ANOTHER pattern (a false alarm for this
    rule, but not an ordinary customer), or ordinary.
    """
    bad = truth.union(truth.customers, truth.of((typology,), "ALL", True))
    alike = truth.union(truth.customers, truth.of((typology,), "ALL", False)) - bad
    if customer in bad:
        return "laundering"
    if customer in alike:
        return "look_alike"
    for illicit, name in ((True, "other_pattern_laundering"), (False, "other_pattern_look_alike")):
        others = [
            n for n, s in truth.stories.items()
            if s["typology_code"] != typology and metrics.truthy(s["is_illicit"]) is illicit
        ]
        if customer in truth.union(truth.customers, others):
            return name
    return "ordinary"


def who(found, owners: dict) -> set:
    """Output: the customers one finding concerns."""
    return metrics.flagged_customers([{"customer_id": found.customer_id, "account_id": found.account_id}], owners)


KINDS = ("laundering", "look_alike", "other_pattern_laundering", "other_pattern_look_alike", "ordinary")


def table(found: list, truth: metrics.Truth, owners: dict) -> dict:
    """Output: rule -> signs that held -> kind -> number of distinct customers."""
    seen: dict = defaultdict(lambda: defaultdict(lambda: {k: set() for k in KINDS}))
    for f in found:
        level = "HIGH" if f.score >= 70 else "below HIGH"
        signs = " + ".join(sorted(code for code, _, _ in f.reasons))
        for customer in who(f, owners):
            seen[f.rule_id][f"{level}: {signs}"][kind_of(truth, f.typology, customer)].add(customer)
    return {
        rule: {signs: {kind: len(people) for kind, people in groups.items()} for signs, groups in rows.items()}
        for rule, rows in seen.items()
    }


def profile(found: list, truth: metrics.Truth, owners: dict) -> dict:
    """Output: rule -> value name -> kind -> (how many findings, smallest, middle, largest) of the
    value on the day each finding was strongest. Totals only.
    """
    values: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for f in found:
        for customer in who(f, owners):
            kind = kind_of(truth, f.typology, customer)
            for name, value in f.indicators.items():
                try:
                    values[f.rule_id][name][kind].append(float(value))
                except (TypeError, ValueError):
                    continue
    return {
        rule: {
            name: {
                kind: (len(v), min(v), sorted(v)[len(v) // 2], max(v))
                for kind, v in sorted(kinds.items())
                if v
            }
            for name, kinds in sorted(names.items())
        }
        for rule, names in values.items()
    }


def shape(entities: list, stories: dict) -> list[str]:
    """Output: for each pattern, how many parts of each kind its laundering and look-alike stories have
    (customers, accounts, counterparties, wallets and so on). Counts only, never ids.
    """
    counts: dict = defaultdict(Counter)
    for e in entities:
        story = stories.get(e["scenario_id"])
        if story:
            kind = "laundering" if metrics.truthy(story["is_illicit"]) else "look-alike"
            counts[(story["typology_code"], kind)][f"{e['entity_type']}/{e['entity_role']}"] += 1
    return [f"{t} {kind}: {dict(sorted(c.items()))}" for (t, kind), c in sorted(counts.items())]


def misses(truth: metrics.Truth, run_sql, places: Places, build: int, reference) -> list[str]:
    """Output: for each laundering story of each pattern, how far each rule of its pattern got on
    the days of the story: for every condition the days it held out of the days looked at, and the
    best value its fact reached. Stories are numbered, never named. Totals only.
    """
    lines: list[str] = []
    stories = sorted(n for n in truth.stories if truth.stories[n]["typology_code"] and metrics.truthy(truth.stories[n]["is_illicit"]))
    rows = list(batch.account_days(run_sql, places, build, reference))
    people = list(batch.customer_days(run_sql, places, build, reference))
    month_ends = list(batch.indicator_days(run_sql, places, build, screening.Links(run_sql, places, reference)))
    for number, name in enumerate(stories, 1):
        story = truth.stories[name]
        first = metrics.day(story["start_date"])
        last = metrics.day(story["end_date"]) + timedelta(days=metrics.LATE_DAYS)
        for rule in (r for r in EVERY_RULE if r.typology == story["typology_code"]):
            if rule.feed == "INDICATOR":
                seen = [facts for customer, day, facts, _ in month_ends if customer in truth.customers[name] and first <= day <= last]
            elif rule.subject == "ACCOUNT":
                seen = [facts for account, day, _, facts, _ in rows if account in truth.accounts[name] and first <= day <= last]
            else:
                seen = [facts for customer, day, facts, _ in people if customer in truth.customers[name] and first <= day <= last]
            fired = held_all = 0
            per = {c.code: [0, 0, None] for c in rule.conditions}
            for facts in seen:
                try:
                    now = {c.code: c.met(facts) for c in rule.conditions}
                except MissingFact:
                    continue
                fired += evaluate(rule, facts) is not None
                held_all += all(now[c.code] for c in rule.required)
                for c in rule.conditions:
                    per[c.code][1] += 1
                    per[c.code][0] += now[c.code]
                    value = facts.get(c.fact)
                    if isinstance(value, (int, float)):
                        best = per[c.code][2]
                        per[c.code][2] = value if best is None else (min(best, value) if c.operator == "<=" else max(best, value))
            lines.append(f"story {number} ({story['typology_code']}, {rule.rule_id}): {len(seen)} days looked at; required all held on {held_all}; rule fired on {fired}")
            for c in rule.conditions:
                held, total, best = per[c.code]
                mark = "required" if c in rule.required else "supporting"
                lines.append(f"    {c.code} ({mark}; {c.fact} {c.operator} {c.limit}): held {held} of {total} days; best value {best if best is None else round(best, 2)}")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Prints the root-cause counts. Output: 0 when printed, 2 when refused."""
    options = argparse.ArgumentParser(prog="python -m aml_platform.detection.evaluation.diagnose")
    options.add_argument("--gold", type=Path, required=True)
    options.add_argument("--data", type=Path, required=True)
    args = options.parse_args(argv)
    try:
        name = development_name(args.data)
    except NotAllowed as refused:
        sys.stdout.write(f"not diagnosed: {refused}\n")
        return 2
    found, owners = findings_of(args.gold)
    truth = metrics.Truth(
        read(args.data, "scenario"), read(args.data, "scenario_entity"), read(args.data, "scenario_record"), owners
    )
    totals = Counter(f.rule_id for f in found)
    sys.stdout.write(f"development dataset {name}; findings by rule: {dict(totals)}\n")
    for rule, rows in sorted(table(found, truth, owners).items()):
        sys.stdout.write(f"\n{rule}\n")
        for signs, c in sorted(rows.items(), key=lambda kv: -sum(kv[1].values())):
            sys.stdout.write(
                f"  {signs}: laundering {c.get('laundering', 0)}, look-alike {c.get('look_alike', 0)}, "
                f"other-pattern laundering {c.get('other_pattern_laundering', 0)}, other-pattern look-alike "
                f"{c.get('other_pattern_look_alike', 0)}, ordinary {c.get('ordinary', 0)}\n"
            )
    sys.stdout.write("\nValues on each finding's strongest day, by kind: findings (smallest / middle / largest)\n")
    for rule, names in sorted(profile(found, truth, owners).items()):
        sys.stdout.write(f"\n{rule}\n")
        for name, kinds in names.items():
            parts = ", ".join(f"{k}: {n} ({lo:g} / {mid:g} / {hi:g})" for k, (n, lo, mid, hi) in kinds.items())
            sys.stdout.write(f"  {name}: {parts}\n")
    sys.stdout.write("\nWhat the stories are made of (parts by kind and role):\n")
    for line in shape(read(args.data, "scenario_entity"), truth.stories):
        sys.stdout.write(line + "\n")
    sys.stdout.write("\nHow far each rule got on the days of each laundering story (stories numbered):\n")
    for line in misses(truth, context["run_sql"], context["places"], context["build"], context["reference"]):
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
