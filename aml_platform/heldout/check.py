"""Checks held-out templates: the vocabulary, the ids and sets, and many trial runs in a made-up world (D-154).

The details quote parts of a template, so they are written only into the writer's folder. The person running the check
sees counts. The trial world uses its own seed, which no dataset uses.
"""

import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from aml_platform import model
from aml_platform.generator import reference
from aml_platform.generator.activity import Ledger
from aml_platform.generator.c6 import interpreter, plan, vocabulary
from aml_platform.generator.config import C6_DEV
from aml_platform.generator.population import build_cell
from aml_platform.generator.scenarios.base import Context, Slot
from aml_platform.generator.seeded import stream
from aml_platform.heldout import SETS, TYPOLOGIES, file_name

TRIAL_SEED = 69000001  # neither a development, a dry-run nor a sealed seed
BATCHES = 4  # populations a template may find its customers in
PLAYS = 10  # trial runs per difficulty: a promise that holds once may still break on another draw
DIFFICULTIES = ("EASY", "MEDIUM", "HARD")
REPORT = "check_report.txt"
SAME_SET = {"HELDOUT_TEMPLATE": "DEVELOPMENT_TEMPLATE", "HELDOUT_FAMILY": "DEVELOPMENT_FAMILY"}


@lru_cache(maxsize=1)
def world() -> tuple:
    """Output: (recipe, populations) used for trial runs, built once."""
    cfg = replace(C6_DEV, seed=TRIAL_SEED)
    ref = reference.build(cfg, model.typologies())
    return cfg, tuple(build_cell(cfg, ref, batch) for batch in range(1, BATCHES + 1))


def vocabulary_problems(template: dict) -> list[str]:
    """Input: one held-out template. Output: its problems. The vocabulary is the development one; only the ids and sets
    differ, so those are checked here and the rest is checked as if it were a development template."""
    if not isinstance(template, dict):
        return ["template: not_an_object"]
    ident, kind = template.get("id"), template.get("set")
    if ident not in SETS or kind != SETS[ident]:
        return ["template: id and set must be T5 or T6 with HELDOUT_TEMPLATE, or L6 or L7 with HELDOUT_FAMILY"]
    found = vocabulary.lines({**template, "id": ident[0] + "1", "set": SAME_SET[kind]})
    if ident.startswith("L") and not template.get("resembles"):
        found.append("template.resembles: a look-alike says what it resembles")
    return found


def trial_runs(template: dict, plays: int = PLAYS) -> list[str]:
    """Input: a template with no vocabulary problem. Output: what went wrong in trial runs (empty when all kept)."""
    cfg, cells = world()
    # the generator reads the id's first letter only, and a development id keeps its own code unchanged
    played = {**template, "id": template["id"][0] + "1"}
    found: dict[str, None] = {}
    cuts = (False, True) if plan.can_be_unfinished(played) else (False,)
    number = 0
    for difficulty in DIFFICULTIES:
        for turn in range(plays):
            for unfinished in cuts:
                number += 1
                try:
                    _play(cfg, cells[number % len(cells)], played, difficulty, number, unfinished, turn, found)
                except Exception as error:  # noqa: BLE001  any failure here is the writer's to see, never the builder's
                    found[f"trial run stopped: {type(error).__name__}: {str(error)[:200]}"] = None
    return list(found)


def _play(cfg, cell, template: dict, difficulty: str, number: int, unfinished: bool, turn: int, found: dict) -> None:
    """One trial run. Adds to `found` when no customers fit or a promise is broken."""
    rng = stream(cfg.seed, "heldout-trial", template["typology"], difficulty, turn, number)
    chosen = next((c for c in (plan.choose(cfg, cell, template, rng, set(), unfinished) for _ in range(50)) if c), None)
    if chosen is None:
        found["no customers of the kind it asks for could be found"] = None
        return
    people, start = chosen
    ledger = Ledger(cell)
    context = Context(ledger, Slot(number, template["typology"], template["id"][0] == "T", "A", difficulty), people)
    context.start, context.unfinished = start, unfinished
    ledger.scenario_id = context.id
    outcome = interpreter.run(context, template)
    if not unfinished:
        for line in interpreter.check(outcome, template["expect"]):
            found[f"promise broken ({difficulty}): {line.split(':')[0]}"] = None


def read(folder: Path) -> tuple[dict[tuple[str, str], dict], list[str]]:
    """Input: the folder holding the held-out files. Output: ((typology, id) -> template, problems with the files)."""
    found: dict[tuple[str, str], dict] = {}
    problems = []
    wanted = {file_name(t): t for t in TYPOLOGIES}
    for path in sorted(folder.glob("*")):
        if path.name not in wanted:
            problems.append(f"{path.name}: not a file name that is expected")
            continue
        try:
            templates = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            problems.append(f"{path.name}: not readable JSON")
            continue
        for template in templates if isinstance(templates, list) else []:
            key = (template.get("typology"), template.get("id")) if isinstance(template, dict) else (None, None)
            if key[0] != wanted[path.name] or key[1] not in SETS:
                problems.append(f"{path.name}: an entry has the wrong typology or id")
            elif key in found:
                problems.append(f"{path.name}: {key[1]} appears twice")
            else:
                found[key] = template
    problems += [f"{file_name(t)}: {i} is missing" for t in TYPOLOGIES for i in SETS if (t, i) not in found]
    return found, problems


def check(folder: Path, plays: int = PLAYS) -> tuple[dict[str, int], list[str]]:
    """Input: the folder of held-out files. Output: (counts, detail lines). The counts hold nothing from a template."""
    templates, file_problems = read(folder)
    details, failed = list(file_problems), 0
    for (typology, ident), template in sorted(templates.items()):
        try:
            problems = vocabulary_problems(template) or trial_runs(template, plays)
        except Exception as error:  # noqa: BLE001  a traceback could print the template on the builder's screen
            problems = [f"it is so badly formed that it could not be checked: {type(error).__name__}: {str(error)[:200]}"]
        failed += bool(problems)
        details += [f"{typology} {ident}: {line}" for line in problems]
    counts = {"expected": len(TYPOLOGIES) * len(SETS), "found": len(templates), "passing": len(templates) - failed,
              "with_problems": failed, "file_problems": len(file_problems)}
    return counts, details


def passed(counts: dict[str, int]) -> bool:
    """Output: whether every expected template is there and passes, and no file has a problem."""
    return counts["passing"] == counts["expected"] and not counts["file_problems"]


def write_report(writer_folder: Path, details: list[str]) -> Path:
    """Writes the details where only the writer session reads them. Output: the file written."""
    target = writer_folder / REPORT
    text = "\n".join(details) if details else "No problem found."
    target.write_text(text + "\n", encoding="utf-8")
    return target
