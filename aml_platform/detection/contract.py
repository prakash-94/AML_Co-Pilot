"""The finding contract (D-142): what every finding must carry, checked before it is written.

A finding names its subjects (customers and accounts, with roles), the records behind it
(transactions and, where they exist, invoices, shipments, crypto events, sessions, list entries), the
relationships that matter, the reasons it was raised, and its timestamps. A finding that lacks any of
these is refused, and so is one that cites a record the bank had not recorded by the detection day.

A case candidate (`finding_group`) is a grouping made by the system. It carries no owner, no review
status and no decision: a person accepts, escalates and decides in the Phase 7 workflow (D-139).
"""

from dataclasses import dataclass, field
from datetime import date, datetime

from aml_platform.detection import record
from aml_platform.detection.rules.base import FAMILIES
from aml_platform.gold import Places
from aml_platform.migrations.versions import M001

EVIDENCE_TYPES = ("TRANSACTION", "SESSION", "INVOICE", "SHIPMENT", "CRYPTO_EVENT", "WATCHLIST")
ROLES = ("PRIMARY", "HUB", "MEMBER", "SOURCE", "DESTINATION", "OWNER", "COUNTERPARTY", "PASS_THROUGH")
SUBJECT_TYPES = ("CUSTOMER", "ACCOUNT", "COUNTERPARTY", "BUSINESS", "DEVICE", "WALLET")
# Typologies whose finding is about links between parties: it must cite at least one relationship.
NEEDS_RELATIONSHIPS = ("SHELL_COMPANY",)


class FindingRefused(ValueError):
    """A finding lacks something the contract requires. `problems` lists every missing piece."""

    def __init__(self, problems: list[str]):
        """Input: every way the finding broke the contract."""
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Subject:
    """A customer, account or other party the finding is about, and its role."""

    subject_type: str
    subject_id: str
    role: str
    customer_id: str | None = None
    account_id: str | None = None


@dataclass(frozen=True)
class Evidence:
    """A record behind a finding, and the day the bank recorded it."""

    evidence_type: str
    evidence_id: str
    role: str
    recorded_date: date


@dataclass(frozen=True)
class Relationship:
    """A line of the graph that matters to the finding."""

    edge_id: str
    edge_type: str
    source_node_id: str
    target_node_id: str
    role: str
    valid_from: date | None = None
    valid_to: date | None = None


@dataclass(frozen=True)
class Reason:
    """One signal: its kind of evidence, bundle, strength, the points counted and not counted."""

    signal_code: str
    family: str
    bundle_code: str
    strength: float
    points: int
    points_before_cap: int
    counted: bool
    plain_text: str
    base_facts: tuple[str, ...]
    values: dict = field(default_factory=dict)


@dataclass(frozen=True)
class FindingBundle:
    """Everything one finding must carry."""

    result_id: str
    typology_code: str
    detector_id: str
    detector_version: str
    detection_confidence: float
    window_start: date
    window_end: date
    first_event_ts: datetime
    last_event_ts: datetime
    first_recorded_ts: datetime
    detected_asof_date: date
    subjects: tuple[Subject, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    relationships: tuple[Relationship, ...] = ()
    reasons: tuple[Reason, ...] = ()
    finding_version: int = 1
    supersedes_result_id: str | None = None


def problems(found: FindingBundle) -> list[str]:
    """Input: a finding. Output: every way it breaks the contract (empty when it is complete)."""
    out: list[str] = []
    if not found.result_id or not found.typology_code or not found.detector_id:
        out.append("the finding has no id, typology or detector")
    if not any(s.role == "PRIMARY" for s in found.subjects):
        out.append("no primary subject")
    if not any(s.subject_type in ("CUSTOMER", "ACCOUNT") or s.customer_id or s.account_id for s in found.subjects):
        out.append("no customer or account is named")
    for s in found.subjects:
        if s.subject_type not in SUBJECT_TYPES or s.role not in ROLES or not s.subject_id:
            out.append(f"a subject is malformed: {s.subject_type}/{s.role}/{s.subject_id!r}")
    if not found.evidence:
        out.append("no record is cited (a finding with no transaction or other record behind it)")
    for e in found.evidence:
        if e.evidence_type not in EVIDENCE_TYPES or not e.evidence_id:
            out.append(f"a cited record is malformed: {e.evidence_type}/{e.evidence_id!r}")
        elif e.recorded_date > found.detected_asof_date:
            out.append(f"{e.evidence_type} {e.evidence_id} was recorded after the detection day")
    if found.typology_code in NEEDS_RELATIONSHIPS and not found.relationships:
        out.append(f"{found.typology_code} must cite at least one relationship")
    if not found.reasons:
        out.append("no reason")
    for r in found.reasons:
        if r.family not in FAMILIES or not 0 <= r.strength <= 1 or r.points < 0 or r.points > r.points_before_cap:
            out.append(f"a reason is malformed: {r.signal_code}")
        if not r.base_facts or not r.plain_text:
            out.append(f"reason {r.signal_code} names no base facts or no words")
    counted = sum(r.points for r in found.reasons if r.counted)
    if found.reasons and abs(min(counted, 100) - found.detection_confidence) > 0.5:
        out.append(f"the counted points ({counted}) do not add up to the confidence ({found.detection_confidence})")
    if not 0 <= found.detection_confidence <= 100:
        out.append("the confidence is outside 0 to 100")
    if found.window_end < found.window_start or found.last_event_ts < found.first_event_ts:
        out.append("a window or a time order is wrong")
    if found.detected_asof_date < found.window_end or found.first_recorded_ts.date() > found.detected_asof_date:
        out.append("the detection day is before the window end or before the first record")
    return out


def validate(found: FindingBundle) -> None:
    """Raises FindingRefused when the finding breaks the contract."""
    found_problems = problems(found)
    if found_problems:
        raise FindingRefused(found_problems)


def rows_for(found: FindingBundle, run_id: str) -> dict[str, list[dict]]:
    """Input: a valid finding and the run. Output: table name -> the rows to append for it (not the
    `typology_result` row itself, which the slow path writes). Raises FindingRefused.
    """
    validate(found)
    import json

    return {
        "finding_subject": [
            {"result_id": found.result_id, "subject_type": s.subject_type, "subject_id": s.subject_id, "role": s.role,
             "customer_id": s.customer_id, "account_id": s.account_id, "run_id": run_id}
            for s in found.subjects
        ],
        "typology_evidence": [
            {"result_id": found.result_id, "evidence_type": e.evidence_type, "evidence_id": e.evidence_id, "evidence_role": e.role}
            for e in found.evidence
        ],
        "finding_relationship": [
            {"result_id": found.result_id, "edge_id": r.edge_id, "edge_type": r.edge_type, "source_node_id": r.source_node_id,
             "target_node_id": r.target_node_id, "valid_from": r.valid_from, "valid_to": r.valid_to, "role": r.role, "run_id": run_id}
            for r in found.relationships
        ],
        "finding_reason": [
            {"result_id": found.result_id, "reason_no": n, "signal_code": r.signal_code, "family": r.family,
             "bundle_code": r.bundle_code, "strength": r.strength, "points": r.points, "points_before_cap": r.points_before_cap,
             "counted": r.counted, "plain_text": r.plain_text, "base_facts": json.dumps(list(r.base_facts)),
             "reason_values": json.dumps(r.values, default=str, sort_keys=True), "run_id": run_id}
            for n, r in enumerate(found.reasons, 1)
        ],
    }


def write(spark, run_sql, places: Places, found: FindingBundle, run_id: str) -> dict[str, int]:
    """Appends a valid finding's rows (apart from the typology_result row). Output: rows per table.

    Raises FindingRefused before anything is written.
    """
    rows = rows_for(found, run_id)
    counts = {}
    for name, items in rows.items():
        if name == "typology_evidence":
            columns = record.description(name)[0]
        else:
            columns = M001.tables[name][0]
        record.append(spark, run_sql, places.table(name), columns, items)
        counts[name] = len(items)
    return counts
