"""The scores: precision, recall, F1, false-positive rate and the confusion matrix, per pattern,
for customers, planted stories and payments, with the development and held-back halves apart.

A customer counts as part of a story when the answer key names them, or an account they own, in any
role other than a shared thing. A story is found when a finding of its pattern concerns one of its
customers or accounts in a window touching the story's dates (with 30 days after it). Innocent
look-alikes count as innocent: flagging them is a false alarm.
"""

from datetime import date, timedelta

LATE_DAYS = 30  # a finding whose window touches this long after a story still counts for it
SHARED = "SHARED_RESOURCE"
SPLITS = ("DEVELOPMENT", "HOLDOUT", "ALL")


def divided(top: int, bottom: int) -> float | None:
    """Output: top over bottom to four places, or None when there is nothing to divide by."""
    return round(top / bottom, 4) if bottom else None


def confusion(flagged: set, positive: set, population: set) -> dict:
    """Input: who was flagged, who should have been and everyone judged. Output: the matrix and scores."""
    flagged, positive = flagged & population, positive & population
    true_alarm, false_alarm = len(flagged & positive), len(flagged - positive)
    missed = len(positive - flagged)
    quiet = len(population) - true_alarm - false_alarm - missed
    precision, recall = divided(true_alarm, true_alarm + false_alarm), divided(true_alarm, true_alarm + missed)
    both = precision is not None and recall is not None and precision + recall > 0
    return {
        "true_positives": true_alarm,
        "false_positives": false_alarm,
        "false_negatives": missed,
        "true_negatives": quiet,
        "precision": precision,
        "recall": recall,
        "f1": round(2 * precision * recall / (precision + recall), 4) if both else None,
        "false_positive_rate": divided(false_alarm, false_alarm + quiet),
    }


def truthy(value) -> bool:
    """Input: a yes/no value as stored: a real boolean, or text such as "True", "false", "1", "0".

    Raises ValueError for anything else. Text must not go through bool(): bool("False") is True,
    which once made every innocent look-alike count as laundering (C-068).
    """
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "t", "1", "yes", "y"):
        return True
    if text in ("false", "f", "0", "no", "n"):
        return False
    raise ValueError(f"cannot read {value!r} as yes or no")


def day(value) -> date:
    """Input: a date or its text. Output: the date."""
    return date.fromisoformat(str(value)[:10])


class Truth:
    """The answer key, arranged for scoring. Holds ids only."""

    def __init__(self, scenarios: list[dict], entities: list[dict], records: list[dict], owners: dict):
        """Input: the three answer-key tables' rows and account -> owning customers."""
        self.stories = {s["scenario_id"]: s for s in scenarios}
        self.customers: dict[str, set] = {s: set() for s in self.stories}
        self.accounts: dict[str, set] = {s: set() for s in self.stories}
        for e in entities:
            if e["entity_role"] == SHARED:
                continue
            if e["entity_type"] == "CUSTOMER":
                self.customers[e["scenario_id"]].add(e["entity_id"])
            elif e["entity_type"] == "ACCOUNT":
                self.accounts[e["scenario_id"]].add(e["entity_id"])
                self.customers[e["scenario_id"]].update(owners.get(e["entity_id"], ()))
        self.payments: dict[str, set] = {s: set() for s in self.stories}
        for r in records:
            if r["record_type"] == "TRANSACTION":
                self.payments[r["scenario_id"]].add(r["record_id"])

    def of(self, typologies: tuple, split: str, illicit: bool) -> list[str]:
        """Output: the stories of these patterns, this half and this kind."""
        return [
            name for name, s in self.stories.items()
            if s["typology_code"] in typologies and truthy(s["is_illicit"]) is illicit and split in ("ALL", s["data_split"])
        ]

    @staticmethod
    def union(held: dict, names: list[str]) -> set:
        """Output: everything these stories hold."""
        found: set = set()
        for name in names:
            found |= held[name]
        return found


def flagged_customers(findings: list[dict], owners: dict) -> set:
    """Output: the customers any of these findings concern."""
    found: set = set()
    for f in findings:
        if f["customer_id"]:
            found.add(f["customer_id"])
        if f["account_id"]:
            found.update(owners.get(f["account_id"], ()))
    return found


def story_found(truth: Truth, name: str, findings: list[dict]) -> bool:
    """Output: whether a finding of the story's pattern concerns it near its dates."""
    story = truth.stories[name]
    first, last = day(story["start_date"]), day(story["end_date"]) + timedelta(days=LATE_DAYS)
    return any(
        (f["customer_id"] in truth.customers[name] or f["account_id"] in truth.accounts[name])
        and day(f["window_start"]) <= last and day(f["window_end"]) >= first
        for f in findings
    )


def score(truth: Truth, findings: list[dict], customers: set, owners: dict, typologies: tuple, split: str) -> dict:
    """Input: the key, the findings, everyone, owners, the patterns judged together and the half.

    Output: the scores for customers, stories and payments. People of the other half's stories are
    left out of the judged population, so neither half is scored on the other.
    """
    mine = [f for f in findings if f["typology_code"] in typologies]
    bad, innocent = truth.of(typologies, split, True), truth.of(typologies, split, False)
    other = [n for n in truth.of(typologies, "ALL", True) if n not in bad]
    positive = truth.union(truth.customers, bad)
    population = customers - (truth.union(truth.customers, other) - positive)
    flagged = flagged_customers(mine, owners)
    alike = truth.union(truth.customers, innocent) - positive
    found = sum(story_found(truth, name, mine) for name in bad)
    wanted = truth.union(truth.payments, bad)
    cited = {t for f in mine for t in f["transaction_ids"]} - (truth.union(truth.payments, other) - wanted)
    return {
        "customers": confusion(flagged, positive, population),
        "look_alike_customers": {"judged": len(alike), "flagged": len(alike & flagged), "share_flagged": divided(len(alike & flagged), len(alike))},
        "stories": {"laundering": len(bad), "found": found, "recall": divided(found, len(bad))},
        "payments": {
            "in_laundering_stories": len(wanted),
            "cited_by_findings": len(cited),
            "right": len(cited & wanted),
            "precision": divided(len(cited & wanted), len(cited)),
            "recall": divided(len(cited & wanted), len(wanted)),
        },
    }


def combined_customers(truth: Truth, high: set, customers: set, typologies: tuple, split: str) -> dict:
    """Input: the key, the customers whose combined risk score is HIGH, everyone, the patterns judged
    together and the half. Output: the confusion matrix of those customers against the people in
    the laundering stories of these patterns (the other half's people left out, as in score()).
    """
    bad = truth.of(typologies, split, True)
    other = [n for n in truth.of(typologies, "ALL", True) if n not in bad]
    positive = truth.union(truth.customers, bad)
    population = customers - (truth.union(truth.customers, other) - positive)
    return confusion(high, positive, population)


def held_payments(truth: Truth, stopped: dict, judged: list[str], typologies: tuple, split: str) -> dict:
    """Input: the key, payment -> verdict of the fast path, every payment it judged, the patterns and
    the half. Output: how many payments of laundering stories were stopped before going, and how
    many stopped payments were not part of any laundering story of these patterns.
    """
    bad = truth.of(typologies, split, True)
    wanted = truth.union(truth.payments, bad) & set(judged)
    other = truth.union(truth.payments, [n for n in truth.of(typologies, "ALL", True) if n not in bad])
    held = set(stopped) - (other - wanted)
    everyone = set(judged) - (other - wanted)
    return {
        "laundering_payments_judged": len(wanted),
        "of_them_stopped": len(held & wanted),
        "share_stopped": divided(len(held & wanted), len(wanted)),
        "other_payments_judged": len(everyone - wanted),
        "of_them_stopped_wrongly": len(held - wanted),
        "share_stopped_wrongly": divided(len(held - wanted), len(everyone - wanted)),
    }


def only_high(findings: list[dict], level: float) -> list[dict]:
    """Output: the findings whose own score reached the level."""
    return [f for f in findings if float(f["signal_strength"]) >= level]


def report(truth: Truth, findings: list[dict], customers: set, owners: dict, typologies: tuple) -> dict:
    """Output: every score: each pattern and all of them together, for each half."""
    judged = [(t, (t,)) for t in typologies] + [("ALL_JUDGED_PATTERNS", typologies)]
    return {
        name: {split: score(truth, findings, customers, owners, group, split) for split in SPLITS}
        for name, group in judged
    }
