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


def direct_ties(data: Dataset) -> list[set]:
    """Input: loaded data. Output: the sets of customers that one tie joins, read from the data themselves.

    The same kinds of tie the generator respects: a phone or computer, a network address, an account, a street address, an
    owner or parent company, or one customer owning another's company. A device or company that a planned link shares on
    purpose is left out: that sharing is recorded in the answer key and counted against the cap.
    """
    linked = {r["link_entity_id"] for r in data.rows("SELECT link_entity_id FROM eval_scenario_link")}
    owned = "FROM silver_business_ownership o JOIN silver_customer c ON c.business_id = o.business_id"
    groups: dict = defaultdict(set)
    for query in (
        "SELECT 'device' AS kind, device_id AS key, customer_id AS member FROM silver_digital_session",
        "SELECT 'network' AS kind, ip_id AS key, customer_id AS member FROM silver_digital_session",
        "SELECT 'account' AS kind, account_id AS key, customer_id AS member FROM silver_account_holder",
        "SELECT 'address' AS kind, street_address AS key, customer_id AS member FROM silver_restricted_customer_pii",
        f"SELECT 'owner' AS kind, o.owner_customer_id AS key, c.customer_id AS member {owned} WHERE o.owner_customer_id IS NOT NULL",
        f"SELECT 'owner' AS kind, o.owner_customer_id AS key, o.owner_customer_id AS member {owned} WHERE o.owner_customer_id IS NOT NULL",
        f"SELECT 'parent' AS kind, o.owner_business_id AS key, c.customer_id AS member {owned} WHERE o.owner_business_id IS NOT NULL",
        (f"SELECT 'parent' AS kind, o.owner_business_id AS key, p.customer_id AS member {owned} "
         "JOIN silver_customer p ON p.business_id = o.owner_business_id"),
    ):
        for r in data.rows(query):
            if r["key"] is not None and r["key"] not in linked:
                groups[(r["kind"], r["key"])].add(r["member"])
    return [members for members in groups.values() if len(members) > 1]


def chains(ties: list[set]) -> list[set]:
    """Input: sets of customers that are tied together. Output: the groups they form when ties are followed in a chain.

    Written here, apart from the generator's own, so that the check does not lean on the code it checks.
    """
    groups: list[set] = []
    group_of: dict = {}
    for members in ties:
        merged = set(members)
        for index in {group_of[m] for m in members if m in group_of}:
            merged |= groups[index]
            groups[index] = set()
        groups.append(merged)
        group_of.update(dict.fromkeys(merged, len(groups) - 1))
    return [g for g in groups if g]


def related_across_typologies(data: Dataset) -> tuple[int, int]:
    """Input: a loaded c6 dataset. Output: (connected groups of customers with two or more story members, those whose
    stories are of more than one typology)."""
    typology = {
        r["entity_id"]: r["typology_code"]
        for r in data.rows(
            "SELECT e.entity_id, s.typology_code FROM eval_scenario_entity e JOIN eval_scenario s USING (scenario_id) "
            "WHERE e.entity_type = 'CUSTOMER'"
        )
    }
    groups = [[typology[c] for c in group if c in typology] for group in chains(direct_ties(data))]
    shared = [g for g in groups if len(g) > 1]
    return len(shared), sum(len(set(g)) > 1 for g in shared)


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
