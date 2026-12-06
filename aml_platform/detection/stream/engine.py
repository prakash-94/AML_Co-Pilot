"""Decides one payment: BLOCK, HOLD or ALLOW, with reasons, and measures how long that took.

BLOCK only when a party is on the list of confirmed watch-list matches (filled by the screening step
of stage 6B). HOLD for a person when a rule at HIGH level holds and this payment is itself one of
the payments the rule looks for, or when the rules could not be judged: missing facts never count
as clear (D-006, D-124). Everything else is allowed and stays watched by the slow path. Nothing is
filed and no account is closed.
"""

import time
from dataclasses import dataclass

from aml_platform.detection import HOLD_SCORE
from aml_platform.detection.rules import ALL_RULES, EVIDENCE, MissingFact, evaluate
from aml_platform.detection.stream.state import CASH, Book, Payment
from aml_platform.gold import RAPID_HOURS

ALLOW, HOLD, BLOCK = "ALLOW", "HOLD", "BLOCK"


@dataclass(frozen=True)
class Decision:
    """What was decided about one payment."""

    transaction_id: str
    verdict: str
    score: int
    reasons: tuple[str, ...]
    complete: bool
    microseconds: float


class Engine:
    """The fast path's decision maker."""

    def __init__(self, book: Book, blocked: frozenset[str] = frozenset(), keep_held: bool = True):
        """Input: the memory; ids of confirmed watch-list matches; keep_held: True when replaying
        history (the payment happened anyway), False for live use, where a held or blocked payment
        must not count until a person releases it.
        """
        self.book, self.blocked, self.keep_held = book, blocked, keep_held

    def _listed(self, payment: Payment) -> list[str]:
        """Output: the parties of a payment that are confirmed watch-list matches."""
        parties = [payment.originator, payment.beneficiary, payment.originator_party, payment.beneficiary_party]
        for account in (payment.originator, payment.beneficiary):
            if account:  # a listed joint holder counts as much as the primary one
                parties += self.book.reference.owners(account, payment.recorded or payment.day)
        return sorted({p for p in parties if p and p in self.blocked})

    def _sign(self, payment: Payment, account: str, direction: str) -> dict:
        """Output: what the evidence filters read about this payment on one side."""
        side = next(s for s in self.book.sides[account] if s.payment is payment and s.direction == direction)
        hours = self.book.hours_since_inflow(side, payment.recorded) if direction == "OUT" else None
        return {
            "direction": direction,
            "is_cash": payment.kind in CASH,
            "is_near_threshold_cash": side.is_near_limit(),
            "is_rapid_out": hours is not None and hours <= RAPID_HOURS,
        }

    def _judge(self, payment: Payment, account: str, direction: str) -> tuple[list, bool]:
        """Output: (rules at HIGH level this payment is evidence for, whether all could be judged)."""
        if account not in self.book.reference.opened:
            return [], False
        day = payment.recorded
        sign = self._sign(payment, account, direction)
        customer = self.book.reference.primary(account, day)
        facts = {"ACCOUNT": self.book.account_facts(account, day)}
        if customer:
            facts["CUSTOMER"] = self.book.customer_facts(customer, day)
        found, complete = [], True
        for rule in ALL_RULES:
            if rule.subject not in facts:
                complete = False
                continue
            try:
                outcome = evaluate(rule, facts[rule.subject])
            except MissingFact:
                complete = False
                continue
            if outcome and outcome.score >= HOLD_SCORE and EVIDENCE[rule.evidence](sign):
                found.append(outcome)
        return found, complete

    def decide(self, payment: Payment) -> Decision:
        """Input: a payment about to go. Output: the decision."""
        began = time.perf_counter_ns()
        listed = self._listed(payment)
        verdict, reasons, score, complete = ALLOW, [], 0, True
        if listed:
            verdict, score = BLOCK, 100
            reasons = [f"confirmed watch-list match: {', '.join(listed)}"]
        remove = None
        if not listed or self.keep_held:
            remove = self.book.add(payment)
        if not listed and payment.counts:
            outcomes = []
            for direction, account in (("OUT", payment.originator), ("IN", payment.beneficiary)):
                if account:
                    found, judged = self._judge(payment, account, direction)
                    outcomes += found
                    complete = complete and judged
            if outcomes:
                verdict, score = HOLD, max(o.score for o in outcomes)
                reasons = [f"{o.rule.rule_id} at {o.score}: " + "; ".join(w for _, w, _ in o.reasons) for o in outcomes]
            if not complete:
                verdict = HOLD
                reasons.append("some rules could not be judged: facts are missing")
            if verdict != ALLOW and not self.keep_held:
                remove()
        taken = (time.perf_counter_ns() - began) / 1000
        return Decision(payment.transaction_id, verdict, score, tuple(reasons), complete, taken)
