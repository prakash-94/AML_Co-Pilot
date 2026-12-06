"""From the days a rule held to findings, and from findings to explainable scores.

Days no more than EPISODE_GAP_DAYS apart are one finding: it starts when the rule's facts first
looked back from, ends on the last day it held, and keeps the day it was FIRST seen (what a bank
would have known then) and the reasons of its strongest day.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from aml_platform.detection import EPISODE_GAP_DAYS, tier
from aml_platform.detection.rules import Outcome

ANOTHER_PATTERN = 10  # points added for each further pattern seen on the same subject


@dataclass(frozen=True)
class Day:
    """A rule that held for a subject on a day."""

    day: date
    outcome: Outcome
    customer_id: str | None
    account_id: str | None
    complete: bool


@dataclass(frozen=True)
class Finding:
    """One finding: a pattern seen on one subject over a stretch of time."""

    rule_id: str
    typology: str
    subject_type: str
    subject_id: str
    customer_id: str | None
    account_id: str | None
    window_start: date
    window_end: date
    detected_on: date
    score: int
    reasons: tuple
    indicators: dict
    complete: bool
    window_days: int
    evidence_filter: str
    first_score: int  # the score on the day it was first seen, before anything later
    capped: bool = False  # kept below HIGH: nothing independent of the main signals backed it up

    @property
    def explanation(self) -> str:
        """Output: why, in plain words."""
        text = "; ".join(f"{words} (+{points})" for _, words, points in self.reasons)
        return text + ("; kept below HIGH: no independent support" if self.capped else "")


def episodes(days: list[Day]) -> list[list[Day]]:
    """Input: one subject's days for one rule. Output: them grouped into stretches."""
    found: list[list[Day]] = []
    for one in sorted(days, key=lambda d: d.day):
        if found and (one.day - found[-1][-1].day).days <= EPISODE_GAP_DAYS:
            found[-1].append(one)
        else:
            found.append([one])
    return found


def finding(subject_id: str, days: list[Day]) -> Finding:
    """Input: a subject and one stretch of days. Output: the finding."""
    best = max(days, key=lambda d: (d.outcome.score, -d.day.toordinal()))
    rule = best.outcome.rule
    return Finding(
        rule.rule_id,
        rule.typology,
        rule.subject,
        subject_id,
        best.customer_id,
        best.account_id,
        days[0].day - timedelta(days=rule.window_days - 1),
        days[-1].day,
        days[0].day,
        best.outcome.score,
        best.outcome.reasons,
        best.outcome.indicators,
        best.complete,
        rule.window_days,
        rule.evidence,
        days[0].outcome.score,
        best.outcome.capped,
    )


def findings(held: dict[tuple[str, str], list[Day]]) -> list[Finding]:
    """Input: (rule, subject) -> the days it held. Output: every finding, in a fixed order."""
    return [finding(subject, group) for (_, subject), days in sorted(held.items()) for group in episodes(days)]


def combined(parts: list[Finding]) -> tuple[int, str, list[dict]]:
    """Input: the findings about one subject. Output: (score, tier, reasons with points).

    The strongest finding counts in full; each further pattern adds a fixed few points; more
    findings of the same pattern add nothing. The reasons always add up to the score unless it is
    cut at 100.
    """
    strongest: dict[str, Finding] = {}
    for one in parts:
        if one.typology not in strongest or one.score > strongest[one.typology].score:
            strongest[one.typology] = one
    ordered = sorted(strongest.values(), key=lambda f: (-f.score, f.typology))
    reasons = [
        {
            "code": f.typology,
            "text": f"{f.rule_id}: {f.explanation}" if n == 0 else f"{f.rule_id}: a further pattern",
            "points": f.score if n == 0 else ANOTHER_PATTERN,
        }
        for n, f in enumerate(ordered)
    ]
    score = min(sum(r["points"] for r in reasons), 100)
    return score, tier(score), reasons
