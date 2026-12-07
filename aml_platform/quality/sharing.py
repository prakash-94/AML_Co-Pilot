"""Audits what the finished data holds: which outside entities scenarios of different typologies share (D-150).

It reads the answer key, so it belongs to the evaluation side only. Every entity used by scenarios of two or more
typologies is one of three kinds:

- INTENTIONAL: every such pair of scenarios is a planned link in `eval.scenario_link`;
- ORDINARY: at least `k` customers use it outside any scenario, so it joins nothing unusual;
- INCIDENTAL: neither. The generator is meant to make none.
"""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from aml_platform.quality.loader import Dataset

K = 3  # ordinary users that make a shared entity ordinary (the approved first value)
SENSITIVITY_K = 5  # also reported, to show how much the answer depends on it


@dataclass(frozen=True)
class Audit:
    """Counts for one value of k."""

    k: int
    used_by_scenarios: int  # outside entities any scenario uses
    never_used_ordinarily: int  # of those, used by no ordinary customer at all (a clue that needs watching)
    shared: int  # used by scenarios of two or more typologies
    intentional: int
    ordinary: int
    incidental: int


def _usage(data: Dataset) -> tuple[dict, dict]:
    """Output: (entity -> the scenarios using it, entity -> the customers using it outside any scenario).

    An entity is (type, id): an outside party, a wallet, a device or a company that is not a customer.
    """
    in_scenario = {
        (r["record_type"], r["record_id"]): r["scenario_id"]
        for r in data.rows("SELECT scenario_id, record_type, record_id FROM eval_scenario_record")
    }
    owner = {
        r["account_id"]: r["customer_id"]
        for r in data.rows("SELECT account_id, customer_id FROM silver_account_holder WHERE holder_role = 'PRIMARY'")
    }
    used: dict = defaultdict(set)
    ordinary: dict = defaultdict(set)
    for r in data.rows(
        "SELECT transaction_id, originator_account_id, beneficiary_account_id, originator_counterparty_id, "
        "beneficiary_counterparty_id FROM silver_payment_transaction"
    ):
        scenario = in_scenario.get(("TRANSACTION", r["transaction_id"]))
        for party, account in (
            (r["originator_counterparty_id"], r["beneficiary_account_id"]),
            (r["beneficiary_counterparty_id"], r["originator_account_id"]),
        ):
            if party is None:
                continue
            if scenario:
                used[("COUNTERPARTY", party)].add(scenario)
            elif account in owner:
                ordinary[("COUNTERPARTY", party)].add(owner[account])
    wallet_owner = {
        r["wallet_id"]: r["owner_customer_id"]
        for r in data.rows("SELECT wallet_id, owner_customer_id FROM silver_crypto_wallet")
    }
    for r in data.rows("SELECT crypto_event_id, from_wallet_id, to_wallet_id FROM silver_crypto_event"):
        scenario = in_scenario.get(("CRYPTO_EVENT", r["crypto_event_id"]))
        for wallet, other in ((r["from_wallet_id"], r["to_wallet_id"]), (r["to_wallet_id"], r["from_wallet_id"])):
            if wallet is None:
                continue
            if scenario:
                used[("WALLET", wallet)].add(scenario)
            elif wallet_owner.get(other):
                ordinary[("WALLET", wallet)].add(wallet_owner[other])
    for r in data.rows("SELECT session_id, customer_id, device_id FROM silver_digital_session"):
        scenario = in_scenario.get(("SESSION", r["session_id"]))
        if scenario:
            used[("DEVICE", r["device_id"])].add(scenario)
        else:
            ordinary[("DEVICE", r["device_id"])].add(r["customer_id"])
    # the answer key also names companies and devices a scenario involves without a payment to them
    customer_companies = {r["business_id"] for r in data.rows("SELECT business_id FROM silver_customer WHERE business_id IS NOT NULL")}
    for r in data.rows(
        "SELECT scenario_id, entity_type, entity_id FROM eval_scenario_entity WHERE entity_type IN ('BUSINESS', 'DEVICE', 'WALLET', 'COUNTERPARTY')"
    ):
        if r["entity_type"] == "BUSINESS" and r["entity_id"] in customer_companies:
            continue  # a customer's own company is the customer, who takes part in one scenario only
        used[(r["entity_type"], r["entity_id"])].add(r["scenario_id"])
    return used, ordinary


def audit(data: Dataset, k: int = K) -> Audit:
    """Input: a loaded c6 dataset and the number of ordinary users that makes sharing ordinary. Output: the counts."""
    typology = {r["scenario_id"]: r["typology_code"] for r in data.rows("SELECT scenario_id, typology_code FROM eval_scenario")}
    planned = {
        frozenset((r["scenario_id"], r["linked_scenario_id"]))
        for r in data.rows("SELECT scenario_id, linked_scenario_id FROM eval_scenario_link")
    }
    used, ordinary = _usage(data)
    shared = intentional = usual = incidental = never = 0
    for entity, scenarios in used.items():
        never += not ordinary.get(entity)
        pairs = [frozenset(p) for p in combinations(sorted(scenarios), 2) if typology[p[0]] != typology[p[1]]]
        if not pairs:
            continue
        shared += 1
        if all(pair in planned for pair in pairs):
            intentional += 1
        elif len(ordinary.get(entity, ())) >= k:
            usual += 1
        else:
            incidental += 1
    return Audit(k, len(used), never, shared, intentional, usual, incidental)
