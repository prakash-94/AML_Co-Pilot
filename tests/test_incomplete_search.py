"""D-038: a search or assessment that did not complete is never shown as clear (C-021).

The real ingestion, rules, agent graphs, outcome decision, job service, web app and review tools, with fake data sources
and fake models. Nothing here uses a network or a database.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aml_copilot.agents.evidence import build_evidence_graph
from aml_copilot.agents.investigation import build_investigation_graph, decide_outcome, render_run
from aml_copilot.agents.models import (
    EvidenceSummary,
    NarrativeStatement,
    NarrativeText,
    TypologyJudgment,
    TypologyMatch,
)
from aml_copilot.agents.narrative import build_narrative_graph, build_narrative_prompt
from aml_copilot.agents.typology import build_typology_graph, finalize_assessment
from aml_copilot.config import Settings
from aml_copilot.dbx.review import list_recent, run_action, show
from aml_copilot.dbx.webapp import create_app
from aml_copilot.detection import run_detection
from aml_copilot.errors import SourceUnavailableError
from aml_copilot.evaluation.dataset import EvalCase
from aml_copilot.evaluation.metrics import regressions, render_markdown, score_case, summarize
from aml_copilot.evaluation.sinks import RunInfo, result_row
from aml_copilot.gaps import FULL_HISTORY, LINKED_SEARCH, TYPOLOGY_ASSESSMENT, UNKNOWN_TIER
from aml_copilot.ingestion import EvidenceBundle
from aml_copilot.ingestion.expansion import ExpansionConfig
from aml_copilot.ingestion.pipeline import run_ingestion
from aml_copilot.ingestion.retry import RetryPolicy
from aml_copilot.ingestion.sources import DatabricksSource, FetchResult
from aml_copilot.retrieval import RetrievedChunk
from aml_copilot.retrieval.chunking import Chunk
from aml_copilot.service.audit import AuditLog, InMemoryObjects
from aml_copilot.service.completeness import (
    UNVERIFIABLE,
    WARNING_GAPS,
    approval_refusal,
    as_shown,
    not_checked,
)
from aml_copilot.service.jobs import (
    DecisionRecord,
    IncompleteEvidenceError,
    InMemoryBackend,
    JobStore,
    new_job,
)
from aml_copilot.service.models import to_api_result
from aml_copilot.service.worker import process_job

REPO = Path(__file__).resolve().parents[1]
ROOT = "ACC-L-00000"
T0 = datetime(2026, 5, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
PAGE = {"X-Requested-With": "aml-copilot"}


# ----------------------------------------------------------------------------- fakes
COLUMNS = ("transaction_id", "account_id", "counterparty_account", "type", "amount", "timestamp")


def tx(number, account=ROOT, other=None, hours=0, amount=40000.0, kind="wire_transfer"):
    return {"transaction_id": f"TXN{number:05d}", "account_id": account, "counterparty_account": other, "type": kind,
            "amount": amount, "timestamp": (T0 + timedelta(hours=hours)).replace(tzinfo=None).isoformat(), "country": "US"}


CHAIN = [tx(1, ROOT, "ACC-L-00001"), tx(2, "ACC-L-00001", "ACC-L-00002", 5, 39000),
         tx(3, "ACC-L-00002", "ACC-L-00003", 9, 38000)]
DEPOSITS = [tx(i, hours=i * 24, amount=9000, kind="cash_deposit") for i in range(1, 5)]
CARD = [tx(1, kind="card", amount=20)]


class Source:
    def __init__(self, name, rows=(), fail=False):
        self.name, self.rows, self.fail = name, list(rows), fail

    def fetch(self, account_id):
        if self.fail:
            raise SourceUnavailableError(self.name, "down")
        return FetchResult(list(self.rows))


class Transactions(Source):
    """The account's own rows, and a linked-account search that can fail at a chosen step."""

    def __init__(self, own=(), everything=(), fail_at_hop=None, fail=False, error="statement timed out"):
        super().__init__("databricks", own, fail)
        self.everything, self.fail_at_hop, self.error, self.calls = list(everything), fail_at_hop, error, 0

    def fetch_around(self, ids, limit):
        self.calls += 1
        if self.fail_at_hop == self.calls:
            raise SourceUnavailableError("databricks", self.error)
        ids = set(ids)
        return [r for r in self.everything if r["account_id"] in ids or r["counterparty_account"] in ids][:limit]


class Linkless(Source):
    """A transaction source that cannot search linked accounts at all."""


def model_summary(citations=True):
    return EvidenceSummary(
        account_id=ROOT, profile_summary="a profile", transaction_summary="some wires",
        network_summary="No related accounts found.",  # what a model might well write when the search failed
        case_history_summary="none", detection_summary="rules ran",
        citations={"a wire": ["TXN00001"]} if citations else {},
    )


CHUNK = RetrievedChunk(chunk=Chunk(id="c1", source="shell_companies.md", doc_type="typology", text="a red flag",
                                   heading=None, page=None), distance=0.4)


def proposal(ids=("TXN99999",), flags=("a red flag",), source="shell_companies.md"):
    return TypologyJudgment(matches=[TypologyMatch(typology="Shell companies", source_document=source, confidence="high",
                                                   matched_red_flags=list(flags), rationale="r", evidence_ids=list(ids))])


SEARCH = ExpansionConfig()


def investigate(source, *, expansion=SEARCH, judgment=None, profile=(), cases=(), salesforce_down=False,
                supabase_down=False, citations=True, prompts=None):
    """The whole real chain for one account."""
    def ingest(account):
        return run_ingestion(account, transactions_source=source,
                             profile_source=Source("salesforce", profile, salesforce_down),
                             cases_source=Source("supabase", cases, supabase_down), expansion=expansion)

    def summarize_evidence(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return model_summary(citations)

    evidence = build_evidence_graph(ingest, run_detection, summarize_evidence)
    typology = build_typology_graph(lambda q, k: [CHUNK], lambda p: judgment or TypologyJudgment())
    narrative = build_narrative_graph(lambda sources: [], lambda p: NarrativeText(
        introduction=[NarrativeStatement(text="Referred for review.")],
        facts=[NarrativeStatement(text="Money moved.")],
        conclusion=[NarrativeStatement(text="The investigator decides.")]))
    graph = build_investigation_graph(
        lambda a: evidence.invoke({"account_id": a}),
        lambda e, r: typology.invoke({"evidence": e, "risk_score": r}),
        lambda e, r, s: narrative.invoke({"evidence": e, "risk_score": r, "assessment": s}))
    return graph.invoke({"account_id": ROOT})


class Boom:
    def __init__(self, error):
        self.error = error

    def __enter__(self):
        raise self.error

    def __exit__(self, *a):
        return False


def real_search_that_fails(error, attempts):
    """The real Databricks source with a connection that fails: retries, then gives up."""
    source = DatabricksSource(
        Settings(_env_file=None, databricks_server_hostname="h.invalid", databricks_http_path="/p", databricks_token="made-up"),
        connect=lambda **k: (attempts.append(1), Boom(error))[1],
        retry=RetryPolicy(attempts=3, initial_wait=0, max_wait=0))
    source.fetch = lambda account: FetchResult(CHAIN[:1])  # the account's own rows were read; only the search fails
    return source


MANY_PARTIES = [tx(100 + i, ROOT, f"ACC-N-{i:05d}", hours=i * 100) for i in range(40)]
MANY_ROWS = [tx(1000 + i, ROOT, "ACC-N-00001", hours=i * 100) for i in range(600)]
DEEP = [tx(i, ROOT if i == 0 else f"ACC-L-{i:05d}", f"ACC-L-{i + 1:05d}", hours=i * 200) for i in range(8)]

# every way a run can fail to check everything, with nothing else found
UNFINISHED = {
    "the search fails at the first step": lambda: investigate(Transactions(CHAIN[:1], CHAIN, fail_at_hop=1)),
    "the search fails part-way": lambda: investigate(Transactions(CHAIN[:1], CHAIN, fail_at_hop=2)),
    "permission is refused": lambda: investigate(Transactions(CHAIN[:1], CHAIN, fail_at_hop=1, error="PERMISSION_DENIED")),
    "the account limit is reached": lambda: investigate(Transactions(MANY_PARTIES[:1], MANY_PARTIES)),
    "the row limit is reached": lambda: investigate(Transactions(MANY_ROWS[:1], MANY_ROWS)),
    "the step limit is reached": lambda: investigate(Transactions(DEEP[:1], DEEP)),
    "the source cannot search": lambda: investigate(Linkless("databricks", CARD)),
    "the search is switched off": lambda: investigate(Transactions(CARD), expansion=None),
    "the transaction system is down": lambda: investigate(Transactions(fail=True)),
    "the case system is down": lambda: investigate(Transactions(CARD), supabase_down=True),
    "the profile system is down": lambda: investigate(Transactions(CARD), salesforce_down=True),
    "an unknown account whose search failed": lambda: investigate(Transactions(fail_at_hop=1)),
    "a proposed match cites ids that do not exist": lambda: investigate(Transactions(CARD), judgment=proposal()),
    "a proposed match cites a document never shown": lambda: investigate(
        Transactions(CARD), judgment=proposal(ids=("TXN00001",), source="made_up.md")),
    "the model cited nothing, so nothing was matched": lambda: investigate(Transactions(CARD), citations=False),
}


# --------------------------------------------------- complete searches behave as before
def test_a_complete_search_that_finds_a_chain_still_drafts_with_a_medium_tier():
    state = investigate(Transactions(CHAIN[:1], CHAIN))
    assert (state["status"], state["risk_score"].tier, state["missing_sources"]) == ("draft_ready", "medium", [])
    assert state["status_detail"].startswith("A narrative draft is ready for human review.")
    assert "cannot be approved" not in state["status_detail"] and state["narrative"].incomplete_notice == ""


def test_a_complete_search_that_finds_nothing_is_still_no_action_and_low():
    state = investigate(Transactions(CARD))
    assert (state["status"], state["risk_score"].tier, state["missing_sources"]) == ("no_action", "low", [])
    assert "nothing to report" in state["status_detail"] and "NO ACTION NEEDED" in render_run(state)


def test_a_match_the_model_itself_could_not_support_is_a_finished_assessment():
    state = investigate(Transactions(CARD), judgment=proposal(ids=("TXN00001",), flags=()))
    assert state["status"] == "no_action" and not state["assessment"].unverified


def test_an_account_with_a_profile_and_no_records_has_nothing_to_cite_and_is_not_incomplete():
    state = investigate(Transactions(), profile=[{"Account_Id__c": ROOT, "Name": "x"}], citations=False)
    assert state["status"] == "no_action" and state["missing_sources"] == []


def test_a_search_that_succeeds_on_a_retry_is_complete():
    attempts = []

    class Cursor:
        description = tuple((c,) for c in COLUMNS)

        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params=None): self.params = params or {}
        def fetchall(self): return []

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def cursor(self): return Cursor()

    def connect(**kwargs):
        attempts.append(1)
        return Boom(TimeoutError("timed out")) if len(attempts) == 1 else Connection()

    source = DatabricksSource(
        Settings(_env_file=None, databricks_server_hostname="h.invalid", databricks_http_path="/p", databricks_token="made-up"),
        connect=connect, retry=RetryPolicy(attempts=3, initial_wait=0, max_wait=0))
    source.fetch = lambda account: FetchResult(CARD)
    bundle = run_ingestion(ROOT, transactions_source=source, profile_source=Source("salesforce"),
                           cases_source=Source("supabase"), expansion=ExpansionConfig())
    assert len(attempts) == 2 and bundle.unfinished == [] and bundle.network_expanded


# --------------------------------------------------- not found is not the same as failed
def test_an_account_no_system_knows_is_not_found_when_every_search_completed():
    state = investigate(Transactions())
    assert (state["status"], state["risk_score"].tier, state["missing_sources"]) == ("not_found", UNKNOWN_TIER, [])
    text = render_run(state)
    assert "ACCOUNT NOT FOUND" in text and "NO ACTION NEEDED" not in text
    assert "nothing to report" not in state["narrative"].render()


# --------------------------------------------------- nothing unfinished is ever clear
@pytest.mark.parametrize("name", UNFINISHED)
def test_an_unfinished_run_is_incomplete_never_no_action_never_low(name):
    state = UNFINISHED[name]()
    assert state["status"] == "incomplete", name
    assert state["missing_sources"] and state["risk_score"].tier != "low"
    assert "NOT evidence that there is nothing to report" in state["status_detail"]
    text = render_run(state)
    assert "INCOMPLETE" in text and "NO ACTION NEEDED" not in text and "(low)" not in text
    assert "Typology match: none" not in text
    written = state["narrative"].render()
    assert "so there is nothing to report" not in written


def test_a_timeout_on_every_try_through_the_real_source_is_incomplete():
    attempts = []
    state = investigate(real_search_that_fails(TimeoutError("timed out"), attempts))
    assert len(attempts) == 3 and state["status"] == "incomplete" and state["missing_sources"] == [LINKED_SEARCH]


def test_the_accounts_own_rows_cut_off_are_incomplete():
    rows = [tuple(t[c] for c in COLUMNS) for t in DEPOSITS]

    class Cursor:
        description = tuple((c,) for c in COLUMNS)

        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params=None): self.sql = sql
        def fetchall(self): return [] if "IN (" in self.sql or "LIMIT 0" in self.sql else rows

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def cursor(self): return Cursor()

    source = DatabricksSource(
        Settings(_env_file=None, databricks_server_hostname="h.invalid", databricks_http_path="/p", databricks_token="made-up",
                 transaction_row_limit=2),
        connect=lambda **k: Connection(), retry=RetryPolicy(attempts=1, initial_wait=0, max_wait=0))
    assert source.fetch(ROOT).complete is False
    state = investigate(source)
    assert state["status"] == "incomplete" and FULL_HISTORY in state["missing_sources"]
    assert state["risk_score"].tier == UNKNOWN_TIER


def test_without_a_decision_there_is_no_clear_outcome():
    assert decide_outcome({})[0] == "failed"
    assert decide_outcome({"bundle": EvidenceBundle(account_id=ROOT)})[0] == "failed"


# --------------------------------------------------- what the models are told
def test_the_models_are_told_unknown_and_cannot_turn_it_into_none():
    prompts = []
    state = investigate(Transactions(DEPOSITS, fail_at_hop=1), prompts=prompts, salesforce_down=True, supabase_down=True)
    told = prompts[0]
    assert "Related accounts found by network expansion: UNKNOWN" in told and "Related-account transactions: UNKNOWN" in told
    assert "KYC profile: UNKNOWN" in told and "Case history: UNKNOWN" in told
    assert "network expansion: none" not in told and "Case history: none" not in told
    summary = state["evidence"]
    assert summary.network_summary.startswith("UNKNOWN") and summary.profile_summary.startswith("UNKNOWN")
    assert summary.case_history_summary.startswith("UNKNOWN") and LINKED_SEARCH in summary.data_completeness
    risk = state["risk_score"]
    assert not risk.layering.assessed and any("could not be assessed" in r for r in risk.reasons)
    assert "No structuring or layering signals detected" not in risk.reasons


def test_the_rules_and_the_model_never_see_a_low_tier_when_a_search_did_not_finish():
    prompts = []
    state = investigate(Transactions(CARD, fail_at_hop=1), prompts=prompts)
    assert run_detection(state["bundle"]).tier == UNKNOWN_TIER
    assert "0/100 (unknown)" in prompts[0] and "(low)" not in prompts[0]
    assert "This is not a low score" in state["evidence"].detection_summary


def test_a_detector_that_could_not_assess_is_not_reported_as_having_disagreed():
    state = investigate(Transactions(CHAIN[:1], CHAIN, fail_at_hop=1))
    judged = finalize_assessment(model_summary(), state["risk_score"],
                                 [RetrievedChunk(chunk=Chunk(id="c2", source="rapid_wire_transfers.md", text="t"), distance=0.1)],
                                 proposal(ids=("TXN00001",), source="rapid_wire_transfers.md"))
    match = judged.matches[0]
    assert match.detector_unassessed and match.detector_corroborated is None
    prompt = build_narrative_prompt(model_summary(), state["risk_score"], judged)
    assert "could not assess this pattern" in prompt and "did NOT flag" not in prompt


# --------------------------------------------------- a draft on unfinished evidence
def stored(state, job_id="job1"):
    """The run saved by the real job service. Output: (store, audit)."""
    store, audit = JobStore(InMemoryBackend()), AuditLog(InMemoryObjects())
    store.submit(new_job(job_id, ROOT, created_by="a@b.c", now=NOW), now=NOW, daily_limit=5)
    process_job(job_id, store=store, audit=audit, run=lambda a: state, clock=lambda: NOW)
    return store, audit


def page(store, audit, role="supervisor"):
    return TestClient(create_app(store=store, audit=audit, roles=lambda e: role, launcher=None, clock=lambda: NOW,
                                 dev_user="a@b.c"))


def draft_with_failed_search():
    return investigate(Transactions(DEPOSITS, DEPOSITS, fail_at_hop=1))


def approve_body(store, decision="approve"):
    return {"decision": decision, "comment": "checked", "result_hash": store.get("job1").result.result_hash}


def test_a_draft_on_an_unfinished_search_says_so_everywhere():
    state = draft_with_failed_search()
    assert state["status"] == "draft_ready" and state["risk_score"].tier == "medium"
    assert "cannot be approved" in state["status_detail"]
    assert "INCOMPLETE EVIDENCE: linked-account search did not complete" in state["narrative"].render()
    store, audit = stored(state)
    client = page(store, audit)
    listed = client.get("/api/investigations").json()[0]
    assert listed["evidence_complete"] is False and listed["not_checked"] == [LINKED_SEARCH]
    detail = client.get("/api/investigations/job1").json()
    assert detail["not_checked"] == [LINKED_SEARCH] and "cannot be approved" in detail["approval_blocked"]
    assert "INCOMPLETE EVIDENCE" in detail["result"]["narrative_text"]
    assert "NOT FULLY CHECKED" in list_recent(store) and "NOT FULLY CHECKED" in show(store, audit, "job1")


def test_it_cannot_be_approved_from_the_page_the_notebook_or_the_store():
    store, audit = stored(draft_with_failed_search())
    refused = page(store, audit).post("/api/investigations/job1/decision", headers=PAGE, json=approve_body(store))
    assert refused.status_code == 409 and "cannot be approved" in refused.json()["detail"]
    with pytest.raises(IncompleteEvidenceError):
        run_action("approve", "job1", "looks fine", "boss@b.c", NOW, store=store, audit=audit, roles=lambda e: "supervisor")
    with pytest.raises(IncompleteEvidenceError):
        store.decide("job1", DecisionRecord(decision="approve", comment="x", result_hash=store.get("job1").result.result_hash,
                                            decided_by="b", role="supervisor", decided_at=NOW.isoformat()))
    assert store.get("job1").review_status == "PENDING_REVIEW" and store.get("job1").decision is None
    assert not [e for e in audit.events("job1") if e.event_type == "DECISION"]


@pytest.mark.parametrize("decision, review", [("reject", "REJECTED"), ("escalate", "ESCALATED")])
def test_it_can_be_rejected_or_escalated(decision, review):
    store, audit = stored(draft_with_failed_search())
    done = page(store, audit, role="investigator").post("/api/investigations/job1/decision", headers=PAGE,
                                                        json=approve_body(store, decision))
    assert done.status_code == 200 and store.get("job1").review_status == review


def test_a_complete_draft_can_still_be_approved():
    store, audit = stored(investigate(Transactions(CHAIN[:1], CHAIN)))
    client = page(store, audit)
    assert client.get("/api/investigations/job1").json()["approval_blocked"] is None
    assert client.post("/api/investigations/job1/decision", headers=PAGE, json=approve_body(store)).status_code == 200


@pytest.mark.parametrize("name", ["the search fails at the first step", "the row limit is reached"])
def test_the_page_and_the_review_list_never_show_an_unfinished_run_as_clear_or_low(name):
    store, audit = stored(UNFINISHED[name]())
    listed = page(store, audit).get("/api/investigations").json()[0]
    assert (listed["outcome"], listed["tier"], listed["evidence_complete"]) == ("incomplete", UNKNOWN_TIER, False)
    assert "no_action" not in list_recent(store) and "NOT FULLY CHECKED" in list_recent(store)
    assert "Result: incomplete (risk tier unknown)" in show(store, audit, "job1")
    assert store.get("job1").review_status == "NOT_REQUIRED"


# --------------------------------------------------- results saved before this rule
def old_result(status="no_action", warning="[ingestion] Network expansion stopped at hop 1: databricks unavailable", **extra):
    """A result as it was saved before: the unfinished search recorded only as a warning, the tier "low"."""
    state = {"account_id": ROOT, "status": status, "status_detail": "No typology matched, so there is nothing to report.",
             "warnings": [warning], "missing_sources": [], "risk_score": {"score": 0, "tier": "low", "reasons": []}, **extra}
    return to_api_result(state)


@pytest.mark.parametrize(
    "warning, gap",
    [
        ("[ingestion] Network expansion stopped at hop 2: timed out", LINKED_SEARCH),
        ("[ingestion] Network expansion capped at 30 related accounts; 10 more were left unexpanded", LINKED_SEARCH),
        ("[ingestion] Network expansion truncated to 500 rows at hop 1", LINKED_SEARCH),
        ("[ingestion] Network expansion stopped at 4 hops; 1 account(s) were not expanded further", LINKED_SEARCH),
        ("[ingestion] Network expansion skipped: databricks unavailable", LINKED_SEARCH),
        ("[ingestion] Transactions truncated to 10000 rows", FULL_HISTORY),
    ],
)
def test_an_old_no_action_with_a_search_warning_is_shown_as_incomplete_and_not_rewritten(warning, gap):
    saved = old_result(warning=warning)
    before = saved.model_dump_json()
    shown = as_shown(saved)
    assert (shown.status, shown.risk_score["tier"], shown.missing_sources) == ("incomplete", UNKNOWN_TIER, [gap])
    assert "NOT an all-clear" in shown.status_detail and shown.result_hash == saved.result_hash
    assert saved.model_dump_json() == before and saved.status == "no_action"


def test_an_old_result_with_a_rejected_match_is_recognised():
    saved = old_result(warning="x", assessment={"account_id": ROOT,
                                                "warnings": ["Dropped match 'Y': it cites no valid evidence id"]})
    assert not_checked(saved) == [TYPOLOGY_ASSESSMENT] and as_shown(saved).status == "incomplete"


def test_an_old_complete_result_is_shown_unchanged():
    saved = old_result(warning="[ingestion] No Salesforce KYC profile found for ACC-L-00000")
    assert as_shown(saved) is saved and not_checked(saved) == [] and approval_refusal(saved) is None


def test_an_old_pending_draft_with_a_search_warning_cannot_be_approved_and_stays_as_saved():
    saved = old_result(status="draft_ready")
    store = JobStore(InMemoryBackend())
    store.submit(new_job("job1", ROOT, created_by="a@b.c", now=NOW), now=NOW, daily_limit=5)
    store.claim("job1", now=NOW)
    store.complete("job1", ROOT, saved, now=NOW)
    audit = AuditLog(InMemoryObjects())
    client = page(store, audit)
    assert client.get("/api/investigations/job1").json()["approval_blocked"]
    assert client.post("/api/investigations/job1/decision", headers=PAGE, json=approve_body(store)).status_code == 409
    assert store.get("job1").result == saved
    assert client.post("/api/investigations/job1/decision", headers=PAGE, json=approve_body(store, "escalate")).status_code == 200


def test_a_not_found_result_needs_no_review():
    store, _ = stored(investigate(Transactions()))
    assert (store.get("job1").result.status, store.get("job1").review_status) == ("not_found", "NOT_REQUIRED")


@pytest.mark.parametrize("finish", ["not finished", "failed"])
def test_a_run_that_concluded_nothing_is_not_labelled_complete(finish):
    store = JobStore(InMemoryBackend())
    store.submit(new_job("job1", ROOT, created_by="a@b.c", now=NOW), now=NOW, daily_limit=5)
    if finish == "failed":
        store.claim("job1", now=NOW)
        store.complete("job1", ROOT, to_api_result({"account_id": ROOT, "status": "failed", "status_detail": "x"}), now=NOW)
    listed = page(store, AuditLog(InMemoryObjects())).get("/api/investigations").json()[0]
    assert listed["evidence_complete"] is None


# --------------------------------------------------- quality check and reports
def case():
    return EvalCase(account_id=ROOT, family="N", expected_tier="low", expected_sources=frozenset())


def test_the_quality_check_flags_anything_unfinished_or_not_found():
    clean = score_case(case(), investigate(Transactions(CARD)))
    assert regressions([clean]) == [] and summarize([clean])["incomplete"] == 0
    cut = score_case(case(), investigate(Transactions(CARD), supabase_down=True))
    assert any("evidence was incomplete" in p for p in regressions([cut]))
    drafted = score_case(case(), draft_with_failed_search())
    assert drafted.status == "draft_ready" and any("evidence was incomplete" in p for p in regressions([drafted]))
    assert summarize([drafted])["incomplete"] == 1
    missing = score_case(case(), investigate(Transactions()))
    assert any("no records were found" in p for p in regressions([missing]))


def test_the_saved_check_results_and_the_printed_report_say_what_was_not_assessed():
    drafted = score_case(case(), draft_with_failed_search())
    cut = score_case(case(), investigate(Transactions(CARD), supabase_down=True))
    clean = score_case(case(), investigate(Transactions(CARD)))
    info = RunInfo(run_id="r", run_at=NOW.isoformat(), kind="canary", git_sha="x", llm_provider="x")
    assert [result_row(r, info)["status"] for r in (drafted, cut, clean)] == ["draft_incomplete", "incomplete", "no_action"]
    rows = render_markdown([cut, clean], summarize([cut, clean]), "t").splitlines()[-2:]
    assert "unknown, incomplete" in rows[0] and "| unknown (!)" not in rows[1] and "| none |" in rows[1]
    assert "| none" not in rows[0]


def test_the_report_views_recognise_the_same_warnings_as_the_code():
    sql = (REPO / "databricks" / "pipelines" / "reporting.sql").read_text(encoding="utf-8")
    for text, _ in WARNING_GAPS:
        assert f"'{text}'" in sql, text
    for text in UNVERIFIABLE:
        assert f"'{text}'" in sql, text
    for needed in ("AS evidence_complete", "THEN 'incomplete'", "THEN 'unknown'", "accounts_not_assessed", "draft_incomplete", "$.result.missing_sources"):
        assert needed in sql, needed


def test_the_page_shows_the_warning_and_disables_approval():
    static = REPO / "aml_copilot" / "dbx" / "static"
    script, html = (static / "app.js").read_text(encoding="utf-8"), (static / "index.html").read_text(encoding="utf-8")
    assert 'id="d-incomplete"' in html and ".tier.unknown" in html
    assert "NOT FULLY CHECKED" in script and "job.approval_blocked" in script
    # the side-by-side view must not say "none" for an account nothing was assessed on
    assert '(unassessed(r) ? "unknown" : "none")' in script
