"""The evaluation-only signature of a template (D-149).

A signature describes the STRUCTURE of a template in coarse, controlled words: its shape, how it hides, how fast it
runs, how many customers and outside parties it uses, which kinds of step and payment it has and which kinds of
record it leaves. It lets two templates be compared (for example a development template and a held-out one) without
showing either of them, and without any answer key or any detection setting.

Signatures and template identifiers are evaluation-only. They go into the answer-key table `scenario_template` and
nowhere else: no landing file, no Bronze, Silver or Gold table, no detection input.
"""

import json

from aml_platform.generator.c6 import vocabulary

FIELDS = ("shape", "hides_by", "speed", "customers", "outside_parties", "ops", "kinds", "evidence")
OUTSIDE = ("party", "new_party", "exchange", "wallet", "company", "device")


def band(value: float, edges: tuple[float, ...], words: tuple[str, ...]) -> str:
    """Input: a number, upper edges and one more word than edges. Output: the word of the band the number falls in."""
    for edge, word in zip(edges, words, strict=False):
        if value <= edge:
            return word
    return words[-1]


def signature(template: dict) -> dict:
    """Input: a valid template. Output: its signature, a small dictionary of controlled words."""
    _, high = vocabulary.people_range(template)
    outside = sum(
        max(int(_hi(actor.get("count", 1))), 1) for actor in template["actors"].values() if actor["kind"] in OUTSIDE
    )
    steps = template["steps"]
    return {
        "shape": template["shape"],
        "hides_by": template["hides_by"],
        "speed": band(vocabulary.span_days(template), (7, 30), ("FAST", "MEDIUM", "SLOW")),
        "customers": band(high, (1, 3, 8), ("ONE", "TWO_TO_THREE", "FOUR_TO_EIGHT", "NINE_OR_MORE")),
        "outside_parties": band(outside, (0, 2, 5), ("NONE", "ONE_TO_TWO", "THREE_TO_FIVE", "SIX_OR_MORE")),
        "ops": sorted({step["op"] for step in steps}),
        "kinds": sorted({step["kind"] for step in steps if step["op"] in ("pay", "series")}),
        "evidence": sorted({vocabulary.EVIDENCE_OF_OP[step["op"]] for step in steps if step["op"] in vocabulary.EVIDENCE_OF_OP} | {"TRANSACTION"}),
    }


def _hi(spec: object) -> float:
    """Input: a number form. Output: its largest value."""
    return vocabulary.upper_bound(spec)


def text(sig: dict) -> str:
    """Input: a signature. Output: its exact text (sorted keys), as stored in the answer-key table."""
    return json.dumps(sig, sort_keys=True)


def row(scenario_id: str, template: dict, unfinished: bool = False) -> dict:
    """Input: a scenario's id, its template and whether the data ends before the story does. Output: its row of the
    answer-key table `scenario_template`."""
    return {"scenario_id": scenario_id, "template_code": template["id"], "template_set": template["set"], "signature": text(signature(template)),
            "unfinished": "true" if unfinished else "false"}


def compare(one: dict, other: dict) -> dict:
    """Input: two signatures. Output: how many of the fields agree, and which kind of overlap that is.

    Only counts and a level are returned, never a field's content: a reviewer can report this without showing a template.
    """
    same = sum(one[field] == other[field] for field in FIELDS)
    level = "high" if same >= 7 else "partial" if same >= 5 else "none"
    return {"same_fields": same, "of": len(FIELDS), "level": level}
