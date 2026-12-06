"""What a detection rule is: conditions over named facts, each worth points, with its reason.

A rule reads a dictionary of facts and nothing else, so the slow path (facts from Gold) and the fast
path (facts held in memory) run exactly the same rule (D-126). A fact that is absent means it could
not be worked out and the rule cannot be judged; a fact that is None means it does not exist (a
share of nothing), and its condition is simply not met.
"""

from dataclasses import dataclass

OPERATORS = {
    ">=": lambda found, limit: found >= limit,
    "<=": lambda found, limit: found <= limit,
}


class MissingFact(KeyError):
    """A rule needs a fact that was not worked out."""


@dataclass(frozen=True)
class Condition:
    """One test of one fact. source says where the limit comes from."""

    code: str
    fact: str
    operator: str
    limit: float
    points: int
    words: str
    source: str

    def met(self, facts: dict) -> bool:
        """Input: facts. Output: whether the condition holds. Raises MissingFact."""
        if self.fact not in facts:
            raise MissingFact(self.fact)
        found = facts[self.fact]
        return found is not None and OPERATORS[self.operator](float(found), self.limit)


@dataclass(frozen=True)
class Rule:
    """A pattern: every required condition must hold; supporting ones add points.

    subject: ACCOUNT or CUSTOMER. window_days: how far back its facts look. evidence: the name of
    the payment filter that picks the payments behind it (rules.EVIDENCE).
    """

    rule_id: str
    typology: str
    subject: str
    window_days: int
    required: tuple[Condition, ...]
    supporting: tuple[Condition, ...]
    evidence: str

    @property
    def conditions(self) -> tuple[Condition, ...]:
        """Output: every condition, required first."""
        return (*self.required, *self.supporting)

    @property
    def facts(self) -> tuple[str, ...]:
        """Output: the names of the facts the rule reads, once each."""
        return tuple(dict.fromkeys(c.fact for c in self.conditions))


@dataclass(frozen=True)
class Outcome:
    """A rule's verdict on one set of facts. reasons: (code, words with the value, points)."""

    rule: Rule
    score: int
    reasons: tuple[tuple[str, str, int], ...]
    indicators: dict


def shown(value) -> str:
    """Output: a fact written for a reason: whole numbers without decimals."""
    number = float(value)
    return f"{number:,.0f}" if number == int(number) else f"{number:,.2f}"


def evaluate(rule: Rule, facts: dict) -> Outcome | None:
    """Input: a rule and facts. Output: the outcome, or None when a required condition fails.

    Raises MissingFact when any fact the rule reads was not worked out.
    """
    held = {c.code: c.met(facts) for c in rule.conditions}  # every fact is checked first
    if not all(held[c.code] for c in rule.required):
        return None
    reasons = tuple(
        (c.code, f"{c.words}: {shown(facts[c.fact])}", c.points) for c in rule.conditions if held[c.code]
    )
    score = min(sum(points for _, _, points in reasons), 100)
    return Outcome(rule, score, reasons, {name: facts[name] for name in rule.facts})
