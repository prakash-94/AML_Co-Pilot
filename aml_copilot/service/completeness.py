"""What a saved investigation did not check, and how it must be shown (D-038).

Every screen, the data feed, the review tools and the approval rule read a saved result through here, so they cannot
disagree. Results saved before this rule recorded an unfinished search only as a warning; it is recognised from that
warning. A saved record is never edited: only the copy that is shown differs, and it keeps the record's hash.
"""

from aml_copilot.gaps import FULL_HISTORY, LINKED_SEARCH, TYPOLOGY_ASSESSMENT, UNKNOWN_TIER
from aml_copilot.service.models import InvestigationResult

# the start of a saved ingestion warning -> what it means was not checked (reporting.sql uses the same texts)
WARNING_GAPS = (
    ("[ingestion] Network expansion", LINKED_SEARCH),
    ("[ingestion] Transactions truncated", FULL_HISTORY),
)
# why a proposed match was dropped when it could not be checked at all (reporting.sql uses the same texts)
UNVERIFIABLE = ("was not among the retrieved passages", "cites no valid evidence id")


def not_checked(result: InvestigationResult) -> list[str]:
    """Output: everything this result did not search or assess. Empty means nothing is known to be missing."""
    gaps = list(result.missing_sources)
    gaps += [gap for warning in result.warnings for start, gap in WARNING_GAPS if warning.startswith(start)]
    assessment = result.assessment
    if assessment and not assessment.matches and any(reason in w for w in assessment.warnings for reason in UNVERIFIABLE):
        gaps.append(TYPOLOGY_ASSESSMENT)
    return list(dict.fromkeys(gaps))


def approval_refusal(result: InvestigationResult) -> str | None:
    """Output: why this draft may not be approved, or None when nothing stands in the way."""
    gaps = not_checked(result)
    if not gaps:
        return None
    return (f"This draft rests on evidence that is not complete ({', '.join(gaps)}). "
            "It cannot be approved: reject or escalate it.")


def as_shown(result: InvestigationResult) -> InvestigationResult:
    """Output: the result as a person or a data feed must see it. Nothing unchecked reads as clear or low risk."""
    gaps = not_checked(result)
    if not gaps and result.status not in ("not_found", "failed"):
        return result
    update: dict = {"missing_sources": gaps}
    if result.risk_score and result.risk_score.get("tier") == "low":
        update["risk_score"] = {**result.risk_score, "tier": UNKNOWN_TIER}
    if gaps and result.status == "no_action":
        detail = (f"INCOMPLETE: {', '.join(gaps)} did not complete or could not be queried, so this is NOT an all-clear. "
                  "(It was saved as 'no action' before this was checked.)")
        update.update(status="incomplete", status_detail=detail, narrative_text=detail)
        if result.narrative:
            update["narrative"] = result.narrative.model_copy(update={"skip_reason": detail})
    elif gaps and result.status == "draft_ready" and "cannot be approved" not in result.status_detail:
        refusal = approval_refusal(result)
        update.update(status_detail=f"{result.status_detail} {refusal}",
                      narrative_text=f"INCOMPLETE EVIDENCE: {refusal}\n\n{result.narrative_text or ''}")
    return result.model_copy(update=update)
