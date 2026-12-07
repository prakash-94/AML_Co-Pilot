"""The extra rules for c6 data: planned links, the age of "new" accounts, sharing between scenarios, and how late the
bank records payments (D-150, D-152).

All of them read the answer key, so they are checks of the generator, never an input of detection.
"""

from datetime import date

from aml_platform.generator import posting
from aml_platform.generator.c6.plan import LINK_PERCENT, NEW_ACCOUNT_DELAY, templates
from aml_platform.quality import sharing
from aml_platform.quality.checks import Result
from aml_platform.quality.loader import Dataset


def _link_rules(data: Dataset) -> list[Result]:
    """Output: planned links are few, join different typologies, use each scenario once and name an entity both hold."""
    scenarios = data.one("SELECT count(*) FROM eval_scenario")
    links = data.rows("SELECT * FROM eval_scenario_link")
    typology = {r["scenario_id"]: r["typology_code"] for r in data.rows("SELECT scenario_id, typology_code FROM eval_scenario")}
    held = {
        (r["scenario_id"], r["entity_type"], r["entity_id"])
        for r in data.rows("SELECT scenario_id, entity_type, entity_id FROM eval_scenario_entity")
    }
    ends = [s for r in links for s in (r["scenario_id"], r["linked_scenario_id"])]
    over = max(0, len(set(ends)) - scenarios * LINK_PERCENT // 100)
    missing = sum(
        (r[column], r["link_entity_type"], r["link_entity_id"]) not in held
        for r in links
        for column in ("scenario_id", "linked_scenario_id")
    )
    return [
        Result("eval.scenario_link", "linked_scenarios_within_the_cap", scenarios, over),
        Result("eval.scenario_link", "link_joins_two_typologies", len(links), sum(typology[r["scenario_id"]] == typology[r["linked_scenario_id"]] for r in links)),
        Result("eval.scenario_link", "a_scenario_is_linked_once", len(ends), len(ends) - len(set(ends))),
        Result("eval.scenario_link", "linked_entity_is_in_both_scenarios", len(links) * 2, missing),
    ]


def new_account_ages(data: Dataset) -> list[tuple[int, int]]:
    """Output: (age in days of the account when its scenario started, the most its template allows), for every account of a
    scenario that is about new accounts."""
    found = []
    rows = data.rows(
        "SELECT t.scenario_id, t.template_code, s.typology_code, s.start_date, a.opened_date FROM eval_scenario_template t "
        "JOIN eval_scenario s ON s.scenario_id = t.scenario_id "
        "JOIN eval_scenario_entity e ON e.scenario_id = t.scenario_id AND e.entity_type = 'ACCOUNT' "
        "JOIN silver_account a ON a.account_id = e.entity_id"
    )
    for r in rows:
        spec = templates()[(r["typology_code"], r["template_code"])]["customers"]
        if spec["type"] != "recent_joiner":
            continue
        age = (date.fromisoformat(str(r["start_date"])) - date.fromisoformat(str(r["opened_date"]))).days
        high = spec["count"][1] if isinstance(spec["count"], list) else spec["count"]
        window = spec.get("window_days", 0 if high == 1 else NEW_ACCOUNT_DELAY[1])
        found.append((age, NEW_ACCOUNT_DELAY[1] + window))
    return found


MARGIN = 0.03  # each band of the posting-delay mixture may differ by this much (D-146)
BANDS = (("same day", 0, 0, posting.SAME_DAY), ("1 to 3 days", 1, 3, posting.SHORT), ("4 to 15 days", 4, 15, posting.LONG))


def delays(data: Dataset) -> tuple[list[int], list[int]]:
    """Input: loaded c6 data. Output: (days from event to recording of ordinary arrivals, the same for the catch-up of
    the late-connected feed). The catch-up is told apart by its party's feed and by being recorded after the last event."""
    feed = {
        r["counterparty_id"] for r in data.landing.get("counterparty", []) if r["bank_identifier"] == posting.NEW_FEED_BANK
    }
    last = str(data.one("SELECT max(event_date) FROM silver_payment_transaction"))
    ordinary, catch_up = [], []
    for r in data.rows(
        "SELECT event_ts, posted_ts, originator_counterparty_id FROM silver_payment_transaction WHERE posted_ts IS NOT NULL"
    ):
        event, recorded = str(r["event_ts"])[:10], str(r["posted_ts"])[:10]
        days = (date.fromisoformat(recorded) - date.fromisoformat(event)).days
        (catch_up if r["originator_counterparty_id"] in feed and recorded > last else ordinary).append(days)
    return ordinary, catch_up


def mixture(days: list[int]) -> dict[str, float]:
    """Input: delays in days. Output: band -> its share."""
    return {name: sum(low <= d <= high for d in days) / max(len(days), 1) for name, low, high, _ in BANDS}


def _lateness_rules(data: Dataset) -> list[Result]:
    """Output: the posting-delay mixture, its limits, reversals and the answer key's late flags."""
    ordinary, catch_up = delays(data)
    found = mixture(ordinary)
    recorded = {
        r["transaction_id"]: (date.fromisoformat(str(r["posted_ts"])[:10]) - date.fromisoformat(str(r["event_ts"])[:10])).days
        for r in data.rows("SELECT transaction_id, event_ts, posted_ts FROM silver_payment_transaction WHERE posted_ts IS NOT NULL")
    }
    keyed = data.rows("SELECT record_id, arrived_late, late_days FROM eval_scenario_record WHERE record_type = 'TRANSACTION'")
    wrong = sum(
        (r["late_days"], r["arrived_late"]) != (
            recorded.get(r["record_id"]), None if r["record_id"] not in recorded else int(recorded[r["record_id"]] > 0)
        )
        for r in keyed
    )
    return [
        Result("silver.payment_transaction", "posting_delay_mixture_within_3_points", len(ordinary),
               sum(abs(found[name] - target) > MARGIN for name, _, _, target in BANDS)),
        Result("silver.payment_transaction", "only_the_late_connected_feed_is_over_15_days_late", len(ordinary), sum(d > 15 for d in ordinary)),
        Result("silver.payment_transaction", "the_feed_catch_up_goes_back_at_most_60_days", len(catch_up),
               sum(d > posting.BACKFILL_DAYS for d in catch_up)),
        Result("silver.payment_transaction", "a_reversal_is_never_recorded_before_its_payment", data.one(
            "SELECT count(*) FROM silver_payment_transaction WHERE reversal_of_transaction_id IS NOT NULL"), data.one(
            "SELECT count(*) FROM silver_payment_transaction u JOIN silver_payment_transaction o "
            "ON o.transaction_id = u.reversal_of_transaction_id WHERE u.posted_ts < o.posted_ts")),
        Result("eval.scenario_record", "late_flags_match_the_recorded_dates", len(keyed), wrong),
    ]


def rules(data: Dataset) -> list[Result]:
    """Input: a loaded c6 dataset. Output: the results of the c6 rules."""
    ages = new_account_ages(data)
    audit = sharing.audit(data)
    related, across = sharing.related_across_typologies(data)
    scenarios = data.one("SELECT count(*) FROM eval_scenario")
    return [
        Result("eval.scenario_template", "every_scenario_names_its_template", scenarios, scenarios - data.one("SELECT count(DISTINCT scenario_id) FROM eval_scenario_template")),
        *_link_rules(data),
        Result("eval.scenario_entity", "a_new_account_story_uses_new_accounts", len(ages), sum(not 0 <= age <= limit for age, limit in ages)),
        Result("eval.scenario_entity", "no_incidental_sharing_between_typologies", audit.shared, audit.incidental),
        Result("eval.scenario_entity", "related_customers_play_one_typology", related, across),
        *_lateness_rules(data),
    ]
