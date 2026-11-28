"""Past investigation cases and past alerts from a pretend older monitoring system (D-053).

Design rule L5: they come from their own noisy process, are dated inside the history window (before any
planted pattern starts), and this file never sees which customers were used in a pattern.
"""

from aml_platform.generator.activity import Ledger
from aml_platform.generator.population import Customer
from aml_platform.generator.seeded import opaque_id, stream

REASONS = (
    "CASH_ACTIVITY",
    "FUNDS_MOVEMENT",
    "KYC_REVIEW",
    "SCREENING_REVIEW",
    "TRADE_DOCUMENT_REVIEW",
    "DIGITAL_ASSET_ACTIVITY",
    "LARGE_PURCHASE",
    "EXTERNAL_REFERRAL",
)
DISPOSITIONS = (
    ("FALSE_POSITIVE", 70),
    ("INSUFFICIENT_EVIDENCE", 20),
    ("ESCALATED", 8),
    ("REPORT_FILED", 2),
)
NOTES = (
    "Activity reviewed against the customer profile. No further step taken.",
    "Documents were requested and received. The explanation was accepted.",
    "The information available was not enough to reach a view.",
    "Reviewed with the relationship team. Kept under normal monitoring.",
    "Passed to a senior reviewer for a second look.",
)
RISK_WEIGHT = {
    "LOW": 1.0,
    "MEDIUM": 1.5,
    "HIGH": 2.5,
}  # past reviews leaned towards higher KYC risk, a real-world noise source


def _linked(ledger: Ledger, customer: Customer, before_day: int, rng) -> list[str]:
    """Output: up to three completed payments of the customer's own accounts made before a day."""
    found = [
        p
        for a in customer.accounts
        for p in ledger.by_account.get(a.account_id, [])
        if p["_day"] < before_day and p["transaction_status"] == "COMPLETED"
    ]
    ids = sorted({p["transaction_id"] for p in found})
    return rng.sample(ids, min(len(ids), rng.randint(1, 3))) if ids else []


def add_history(ledger: Ledger) -> dict[str, list[dict]]:
    """Input: a ledger already filled with activity. Output: rows for the four history feeds of this batch."""
    cell, cfg = ledger.cell, ledger.cfg
    rng = stream(cfg.seed, "history", cell.batch)
    eligible = [c for c in cell.customers if c.primary.opened_day <= 30]
    weights = [RISK_WEIGHT[c.risk_rating] for c in eligible]
    last = cfg.history_days - 2
    cases, case_accounts, alerts, alert_links = [], [], [], []

    def add_alert(
        customer: Customer, reason: str, raised: int, closed: int, case_id: str | None
    ) -> None:
        """Adds one past alert and the payments behind it."""
        alert_id = opaque_id(cfg.seed, "ALH", cell.batch, len(alerts))
        opened = [a for a in customer.accounts if a.opened_day <= raised]
        alerts.append(
            {
                "alert_history_id": alert_id,
                "primary_customer_id": customer.customer_id,
                "primary_account_id": rng.choice(opened).account_id if opened else None,
                "alert_reason": reason,
                "raised_date": cfg.day(raised).isoformat(),
                "closed_date": cfg.day(closed).isoformat(),
                "outcome": "ESCALATED_TO_CASE" if case_id else "CLOSED_NO_ACTION",
                "case_id": case_id,
            }
        )
        alert_links.extend(
            {"alert_history_id": alert_id, "transaction_id": t}
            for t in _linked(ledger, customer, raised, rng)
        )

    _, local = cfg.locate(cell.batch)  # past cases and alerts are counted per part (D-074)
    wanted_alerts = cfg.share(cfg.legacy_alerts, local)
    for number in range(cfg.share(cfg.past_cases, local)):
        customer = rng.choices(eligible, weights=weights)[0]
        opened = rng.randint(max(35, customer.primary.opened_day + 2), 60)
        closed = min(opened + rng.randint(3, 25), last)
        case_id, reason = opaque_id(cfg.seed, "CAS", cell.batch, number), rng.choice(REASONS)
        cases.append(
            {
                "case_id": case_id,
                "primary_customer_id": customer.customer_id,
                "case_type": reason,
                "opened_date": cfg.day(opened).isoformat(),
                "closed_date": cfg.day(closed).isoformat(),
                "disposition": rng.choices(
                    [d for d, _ in DISPOSITIONS], weights=[w for _, w in DISPOSITIONS]
                )[0],
                "summary_text": rng.choice(NOTES),
            }
        )
        held = [a for a in customer.accounts if a.opened_day <= opened]
        case_accounts.extend(
            {"case_id": case_id, "account_id": a.account_id}
            for a in rng.sample(held, min(len(held), rng.randint(1, 2)))
        )
        if len(alerts) < wanted_alerts and rng.random() < 0.8:
            add_alert(customer, reason, opened - rng.randint(1, 4), opened, case_id)
    while len(alerts) < wanted_alerts:
        customer = rng.choices(eligible, weights=weights)[0]
        raised = rng.randint(max(20, customer.primary.opened_day + 1), last - 10)
        add_alert(customer, rng.choice(REASONS), raised, raised + rng.randint(0, 9), None)
    return {
        "investigation_case_history": cases,
        "investigation_case_account": case_accounts,
        "legacy_alert": alerts,
        "legacy_alert_transaction": alert_links,
    }
