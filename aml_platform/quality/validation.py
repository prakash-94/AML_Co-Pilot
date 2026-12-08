"""Statistical validation of a c6 dataset against the approved limits (D-146), and the investigation of clues (D-153).

It reads the answer key, so it belongs to the evaluation side. It is separate from the data checker: a statistical
failure is reported, and the limits are never changed to make it pass. Each judged figure is PASS, FAIL or
INCONCLUSIVE. Run with:

    python -m aml_platform.quality.validation --data <dataset folder> [--out report.md]
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

import numpy as np

from aml_platform.generator import posting, rhythm
from aml_platform.quality import loader
from aml_platform.quality.leakage import auc

PASS, FAIL, INCONCLUSIVE, INFO = "PASS", "FAIL", "INCONCLUSIVE", "INFORMATION"
# payments per customer, scenario customers against ordinary ones (D-146); never changed to make a dataset pass
VOLUME_LIMITS = {"mean": 0.10, "median": 0.10, "p90": 0.15, "p99": 0.25}
AUC_LIMIT = 0.60  # mean held-out area under the curve of the non-behavioural clues (D-146)
SPLIT_SEEDS = tuple(range(1, 21))
TRAIN_SHARE, MIN_PER_CLASS, MAX_UNUSABLE = 0.7, 10, 2
RESAMPLES = 2000
CLUES = ("customer_type", "customer_id_format", "account_id_format", "row_position", "customer_id_rank")


@dataclass(frozen=True)
class Figure:
    """One judged or reported number."""

    section: str
    name: str
    value: float
    low: float | None
    high: float | None
    limit: float | None
    verdict: str
    note: str = ""


@dataclass
class Facts:
    """What the validation reads once from a dataset folder."""

    landing: dict
    answers: dict
    position: dict  # customer id -> (batch folder, row position) in the input files
    customers: dict  # customer id -> row
    owner: dict  # account id -> its primary holder
    played: dict  # customer id -> True for a laundering scenario, False for a look-alike
    planted: set  # transaction ids that belong to any scenario


def read(folder) -> Facts:
    """Input: a complete dataset folder. Output: the facts the validation needs."""
    files = loader.read_area(folder, "landing")
    landing = {name: [r for _, _, r in rows] for name, rows in files.items()}
    answers = {name: [r for _, _, r in rows] for name, rows in loader.read_area(folder, "eval").items()}
    illicit = {s["scenario_id"]: s["is_illicit"] == "true" for s in answers["scenario"]}
    return Facts(
        landing,
        answers,
        {r["customer_id"]: (batch, position) for batch, position, r in files["customer"]},
        {c["customer_id"]: c for c in landing["customer"]},
        {r["account_id"]: r["customer_id"] for r in landing["account_holder"] if r["holder_role"] == "PRIMARY"},
        {e["entity_id"]: illicit[e["scenario_id"]] for e in answers["scenario_entity"] if e["entity_type"] == "CUSTOMER"},
        {r["record_id"] for r in answers["scenario_record"] if r["record_type"] == "TRANSACTION"},
    )


# ---------- payments per customer ----------


def payment_counts(facts: Facts) -> dict[str, int]:
    """Output: customer id -> payments on which an account they hold as primary holder pays or is paid."""
    found: Counter = Counter()
    for p in facts.landing["payment_transaction"]:
        for customer in {facts.owner[p[k]] for k in ("originator_account_id", "beneficiary_account_id") if p[k] in facts.owner}:
            found[customer] += 1
    return {c: found[c] for c in facts.customers}


def _statistic(name: str, values: np.ndarray) -> np.ndarray:
    """Output: the mean, median or percentile along the last axis."""
    if name == "mean":
        return values.mean(axis=-1)
    return np.percentile(values, {"median": 50, "p90": 90, "p99": 99}[name], axis=-1)


def judge(low: float, high: float, limit: float) -> str:
    """Input: the 95% range of a difference and its limit. Output: PASS when the whole range is inside the limit, FAIL
    when the whole range is outside it, INCONCLUSIVE when the range crosses the limit."""
    if -limit <= low and high <= limit:
        return PASS
    return FAIL if low > limit or high < -limit else INCONCLUSIVE


def compare_volume(scenario: list, ordinary: list, section: str, seed: int = 20261207) -> list[Figure]:
    """Input: payments per customer of both groups. Output: one figure for each limit, with a bootstrap range."""
    rng = np.random.default_rng(seed)
    groups = (np.asarray(scenario, float), np.asarray(ordinary, float))

    def resampled(values: np.ndarray, name: str) -> np.ndarray:
        """Output: the statistic over each of the bootstrap resamples (in blocks, to keep memory small)."""
        blocks = []
        for start in range(0, RESAMPLES, 200):
            index = rng.integers(0, len(values), size=(min(200, RESAMPLES - start), len(values)))
            blocks.append(_statistic(name, values[index]))
        return np.concatenate(blocks)

    found = []
    for name, limit in VOLUME_LIMITS.items():
        point = float(_statistic(name, groups[0]) / _statistic(name, groups[1]) - 1)
        ratios = resampled(groups[0], name) / resampled(groups[1], name) - 1
        low, high = (float(x) for x in np.percentile(ratios, [2.5, 97.5]))
        found.append(Figure(section, name, point, low, high, limit, judge(low, high, limit), f"{len(scenario)} against {len(ordinary)} customers"))
    return found


def volume(facts: Facts) -> list[Figure]:
    """Output: the pooled comparison, which is the judged one, and the same by customer type for information."""
    counts = payment_counts(facts)
    found = []
    for label, kinds in (("pooled", ("INDIVIDUAL", "BUSINESS")), ("individuals", ("INDIVIDUAL",)), ("companies", ("BUSINESS",))):
        pool = [c for c, row in facts.customers.items() if row["customer_type"] in kinds]
        found += compare_volume([counts[c] for c in pool if c in facts.played], [counts[c] for c in pool if c not in facts.played], f"payments per customer, {label}")
    return found


# ---------- the grouped leakage test (D-146) ----------


def groups_of(facts: Facts) -> list[set]:
    """Output: the groups of customers that must stay on the same side of a split: a scenario's customers and everyone
    sharing a device, address, account, owner, company group or declared link with them, followed in chains."""
    ties: defaultdict = defaultdict(set)
    scenario_of: defaultdict = defaultdict(set)
    for e in facts.answers["scenario_entity"]:
        if e["entity_type"] == "CUSTOMER":
            scenario_of[e["scenario_id"]].add(e["entity_id"])
    for key, members in scenario_of.items():
        ties[("scenario", key)] |= members
    for link in facts.answers["scenario_link"]:
        ties[("link", link["link_id"])] |= scenario_of[link["scenario_id"]] | scenario_of[link["linked_scenario_id"]]
    for s in facts.landing["digital_session"]:
        ties[("device", s["device_id"])].add(s["customer_id"])
    for c in facts.landing["customer"]:
        ties[("address", c["street_address"])].add(c["customer_id"])
    for h in facts.landing["account_holder"]:
        ties[("account", h["account_id"])].add(h["customer_id"])
    company = {c["business_id"]: c["customer_id"] for c in facts.landing["customer"] if c["business_id"]}
    for o in facts.landing["business_ownership"]:
        mine = company.get(o["business_id"])
        if mine is None:
            continue
        if o["owner_customer_id"]:
            ties[("owner", o["owner_customer_id"])] |= {mine, o["owner_customer_id"]}
        if o["owner_business_id"]:
            ties[("parent", o["owner_business_id"])] |= {mine} | ({company[o["owner_business_id"]]} if o["owner_business_id"] in company else set())
    root: dict = {c: c for c in facts.customers}

    def find(x):
        """Output: the representative of x's group."""
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x

    for members in ties.values():
        known = sorted(m for m in members if m in root)
        for other in known[1:]:
            root[find(other)] = find(known[0])
    found: defaultdict = defaultdict(set)
    for c in root:
        found[find(c)].add(c)
    return list(found.values())


def _shape(text: str) -> str:
    """Output: the format of an id: letters as A, digits as 9, other characters as they are."""
    return re.sub(r"[0-9]", "9", re.sub(r"[A-Za-z]", "A", text.split("_")[0])) + f"_{len(text)}"


def clue_table(facts: Facts, customers: list[str]) -> tuple[dict, dict]:
    """Output: (categorical clue -> values, numeric clue -> values) for the customers, none of them about behaviour."""
    accounts: defaultdict = defaultdict(list)
    for account, holder in facts.owner.items():
        accounts[holder].append(account)
    order = {c: n for n, c in enumerate(sorted(facts.customers))}
    categorical = {
        "customer_type": [facts.customers[c]["customer_type"] for c in customers],
        "customer_id_format": [_shape(c) for c in customers],
        "account_id_format": ["+".join(sorted({_shape(a) for a in accounts[c]})) for c in customers],
    }
    numeric = {
        "row_position": [float(facts.position[c][1]) for c in customers],
        "customer_id_rank": [float(order[c]) for c in customers],
    }
    return categorical, numeric


def _category_scores(values: list, labels: np.ndarray, train: np.ndarray, test: np.ndarray) -> np.ndarray:
    """Output: for each test row, the share of positives among training rows of its category (the overall share if unseen)."""
    seen: defaultdict = defaultdict(list)
    for i in train:
        seen[values[i]].append(labels[i])
    overall = labels[train].mean()
    rate = {k: float(np.mean(v)) for k, v in seen.items()}
    return np.array([rate.get(values[i], overall) for i in test])


def _numeric_scores(values: list, labels: np.ndarray, train: np.ndarray, test: np.ndarray) -> np.ndarray:
    """Output: the value itself, turned upside down when on the training rows low values went with positives."""
    column = np.asarray(values)
    learned, _ = auc(column[train].tolist(), labels[train].astype(bool).tolist())
    return column[test] if learned >= 0.5 else -column[test]


def _combined_scores(categorical: dict, numeric: dict, labels: np.ndarray, train: np.ndarray, test: np.ndarray) -> np.ndarray:
    """Output: a fixed, plain logistic model of all the clues, fitted on the training rows only (frozen settings)."""
    columns = []
    for values in categorical.values():
        for category in sorted({values[i] for i in train})[1:]:  # one column fewer than the categories
            columns.append(np.array([float(v == category) for v in values]))
    for values in numeric.values():
        column = np.asarray(values)
        columns.append((column - column[train].mean()) / (column[train].std() or 1.0))
    design = np.column_stack([np.ones(len(labels)), *columns])
    weights = np.zeros(design.shape[1])
    penalty = np.eye(len(weights))
    penalty[0, 0] = 0.0
    for _ in range(25):  # Newton steps with a fixed ridge penalty of 1
        p = 1 / (1 + np.exp(-design[train] @ weights))
        gradient = design[train].T @ (labels[train] - p) - penalty @ weights
        hessian = (design[train] * (p * (1 - p))[:, None]).T @ design[train] + penalty
        weights = weights + np.linalg.solve(hessian, gradient)
    return design[test] @ weights


def split(groups: list[list[int]], rows: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Input: groups of row numbers, the number of rows and a seed. Output: (training rows, test rows): whole groups, drawn
    in a random order into training until it holds 70% of the rows."""
    order = np.random.default_rng(seed).permutation(len(groups))
    train: list[int] = []
    for index in order:
        if len(train) >= TRAIN_SHARE * rows:
            break
        train.extend(groups[index])
    held = np.setdiff1d(np.arange(rows), np.asarray(train))
    return np.asarray(train), held


def leakage(facts: Facts, customers: list[str], labels: list[bool], section: str, resamples: int = 200) -> list[Figure]:
    """Input: the customers compared, which are the positives and a name. Output: the mean held-out AUC of each clue and
    of all together, with a bootstrap range, over 20 fixed grouped splits (D-146)."""
    number = {c: n for n, c in enumerate(customers)}
    groups = [[number[c] for c in sorted(g) if c in number] for g in groups_of(facts)]
    groups = sorted((g for g in groups if g), key=lambda g: g[0])
    y = np.array(labels, float)
    categorical, numeric = clue_table(facts, customers)
    scores: defaultdict = defaultdict(list)  # clue -> one (scores, labels) pair for each usable split
    unusable = 0
    for seed in SPLIT_SEEDS:
        train, test = split(groups, len(customers), seed)
        if min(y[test].sum(), len(test) - y[test].sum()) < MIN_PER_CLASS:
            unusable += 1
            continue
        for name, values in categorical.items():
            scores[name].append((_category_scores(values, y, train, test), y[test]))
        for name, values in numeric.items():
            scores[name].append((_numeric_scores(values, y, train, test), y[test]))
        scores["all clues together"].append((_combined_scores(categorical, numeric, y, train, test), y[test]))
    note = (
        f"{int(y.sum())} against {len(y) - int(y.sum())} customers; {len(groups)} groups, the largest of {max(map(len, groups))}; "
        f"{len(SPLIT_SEEDS) - unusable} of {len(SPLIT_SEEDS)} splits usable"
    )
    found = []
    rng = np.random.default_rng(20261207)
    for name, parts in scores.items():
        value = float(np.mean([auc(s.tolist(), t.astype(bool).tolist())[0] for s, t in parts]))
        means = []
        for _ in range(resamples):
            draws = []
            for s, t in parts:
                pick = rng.integers(0, len(t), len(t))
                if 0 < t[pick].sum() < len(pick):
                    draws.append(auc(s[pick].tolist(), t[pick].astype(bool).tolist())[0])
            means.append(np.mean(draws))
        low, high = (float(x) for x in np.percentile(means, [2.5, 97.5]))
        verdict = INCONCLUSIVE if unusable > MAX_UNUSABLE else (PASS if value <= AUC_LIMIT else FAIL)
        found.append(Figure(section, name, value, low, high, AUC_LIMIT, verdict, note))
    if not found:
        found.append(Figure(section, "all clues together", float("nan"), None, None, AUC_LIMIT, INCONCLUSIVE, note))
    return found


def leakage_both(facts: Facts) -> list[Figure]:
    """Output: the two comparisons of D-146."""
    everyone = sorted(facts.customers)
    scenario = [c for c in everyone if c in facts.played]
    return [
        *leakage(facts, everyone, [c in facts.played for c in everyone], "clues: scenario against ordinary customers"),
        *leakage(facts, scenario, [facts.played[c] for c in scenario], "clues: laundering against look-alike customers"),
    ]


# ---------- what a detector could still use: reported, with no approved limit ----------


def _gap(section: str, name: str, scenario: list, other: list) -> Figure:
    """Output: the share of a yes-or-no property in both groups, as the area under the curve of that one property."""
    a, b = float(np.mean(scenario)), float(np.mean(other))
    return Figure(section, name, 0.5 + abs(a - b) / 2, None, None, None, INFO, f"scenario {a:.1%}, other {b:.1%}")


def payment_shapes(facts: Facts) -> list[Figure]:
    """Output: how amounts, timing and sessions of scenario payments differ from other monitored payments."""
    first = min(p["event_ts"][:10] for p in facts.landing["payment_transaction"])
    watch = str(date.fromordinal(date.fromisoformat(first).toordinal() + 180))
    groups = ([], [])
    for p in facts.landing["payment_transaction"]:
        if p["event_ts"][:10] >= watch:
            groups[p["transaction_id"] not in facts.planted].append(p)
    found = []
    tests = {
        "no cents": lambda p: round(float(p["amount"]) * 100) % 100 == 0,
        "on a weekend or holiday": lambda p: not posting.business_day(date.fromisoformat(p["event_ts"][:10])),
        "in the last week of a month": lambda p: int(p["event_ts"][8:10]) >= 24,
        "between midnight and 6 am": lambda p: int(p["event_ts"][11:13]) < 6,
        "in the evening": lambda p: int(p["event_ts"][11:13]) >= 18,
        "with an online session": lambda p: p["session_id"] is not None,
        "not completed": lambda p: p["transaction_status"] != "COMPLETED",
    }
    for name, test in tests.items():
        found.append(_gap("payments: one property", name, [test(p) for p in groups[0]], [test(p) for p in groups[1]]))
    # online sessions: is the difference only the kind of payment stories use?
    cells: defaultdict = defaultdict(lambda: [[0, 0], [0, 0]])
    for side, rows in enumerate(groups):
        for p in rows:
            key = (p["transaction_type"], bool(p["originator_account_id"]), p["channel"] in ("ONLINE", "MOBILE"))
            cells[key][side][0] += p["session_id"] is not None
            cells[key][side][1] += 1
    expected = sum(v[1][0] / v[1][1] * v[0][1] for v in cells.values() if v[1][1]) / max(len(groups[0]), 1)
    actual = float(np.mean([p["session_id"] is not None for p in groups[0]]))
    found.append(Figure("payments: online sessions", "scenario share against what its mix of types would give ordinary payments",
                        actual - expected, None, None, None, INFO, f"scenario {actual:.1%}, expected from the mix {expected:.1%}"))
    # timing, type by type: a pooled share can hide a type where only stories do something
    timing = {
        "on a closed day": lambda p: not posting.business_day(date.fromisoformat(p["event_ts"][:10])),
        "outside 9 am to 5 pm": lambda p: not rhythm.CASH_HOURS[0] <= int(p["event_ts"][11:13]) <= rhythm.CASH_HOURS[1],
        "in the evening": lambda p: rhythm.EVENING_HOURS[0] <= int(p["event_ts"][11:13]) <= rhythm.EVENING_HOURS[1],
    }
    for kind in sorted({p["transaction_type"] for p in groups[0]}):
        mine = [p for p in groups[0] if p["transaction_type"] == kind]
        rest = [p for p in groups[1] if p["transaction_type"] == kind]
        if len(mine) < 20 or len(rest) < 20:
            continue
        for name, test in timing.items():
            found.append(_gap("timing by payment type", f"{kind}: {name}", [test(p) for p in mine], [test(p) for p in rest]))
    # amounts, type by type
    for kind in sorted({p["transaction_type"] for p in groups[0]}):
        mine = [float(p["amount"]) for p in groups[0] if p["transaction_type"] == kind]
        rest = [float(p["amount"]) for p in groups[1] if p["transaction_type"] == kind]
        if len(mine) < 20 or len(rest) < 20:
            continue
        value, _ = auc(mine + rest, [True] * len(mine) + [False] * len(rest))
        top = float(np.percentile(rest, 99))
        found.append(Figure("amounts by payment type", kind, value, None, None, None, INFO,
                            f"median {np.median(mine):,.0f} against {np.median(rest):,.0f}; {np.mean(np.array(mine) > top):.1%} above the ordinary 99th percentile"))
    return found


def story_only_entities(facts: Facts) -> list[Figure]:
    """Output: entities that only stories use, beside the same share among entities no story uses."""
    events = {r["record_id"] for r in facts.answers["scenario_record"] if r["record_type"] == "CRYPTO_EVENT"}
    story, other = set(), set()
    for e in facts.landing["crypto_event"]:
        (story if e["crypto_event_id"] in events else other).update(w for w in (e["from_wallet_id"], e["to_wallet_id"]) if w)
    found = []
    owned = {w["wallet_id"] for w in facts.landing["crypto_wallet"] if w["owner_customer_id"]}
    for label, group in (("customers' own wallets", owned), ("other wallets", {w["wallet_id"] for w in facts.landing["crypto_wallet"]} - owned)):
        used = story & group
        found.append(Figure("entities only stories use", label, len(used - other) / max(len(used), 1), None, None, None, INFO,
                            f"{len(used - other)} of {len(used)} wallets that stories use have no ordinary event; {len(group - story - other)} of {len(group)} have no event at all"))
    customer_companies = {c["business_id"] for c in facts.landing["customer"] if c["business_id"]}
    party_companies = {p["business_id"] for p in facts.landing["counterparty"] if p["business_id"]}
    invoiced = {i[k] for i in facts.landing["trade_invoice"] for k in ("seller_business_id", "buyer_business_id")}
    named = {e["entity_id"] for e in facts.answers["scenario_entity"] if e["entity_type"] == "BUSINESS"}
    bare = {b["business_id"] for b in facts.landing["business"]} - customer_companies - party_companies - invoiced
    found.append(Figure("entities only stories use", "companies with no customer, payment or invoice", len(bare & named) / max(len(bare), 1),
                        None, None, None, INFO, f"{len(bare & named)} named by a story, {len(bare - named)} ordinary ones look the same"))
    return found


def validate(folder) -> list[Figure]:
    """Input: a complete c6 dataset folder. Output: every figure."""
    facts = read(folder)
    return [*volume(facts), *leakage_both(facts), *payment_shapes(facts), *story_only_entities(facts)]


def render(figures: list[Figure], title: str) -> str:
    """Input: figures and a title. Output: them as Markdown, with a summary of the judged ones."""
    judged = [f for f in figures if f.verdict != INFO]
    count = Counter(f.verdict for f in judged)
    out = [f"# {title}", "", f"Judged figures: {count[PASS]} PASS, {count[FAIL]} FAIL, {count[INCONCLUSIVE]} INCONCLUSIVE.", ""]
    for section in dict.fromkeys(f.section for f in figures):
        out += [f"## {section}", "", "| What | Value | 95% range | Limit | Verdict | Detail |", "|---|---|---|---|---|---|"]
        for f in (x for x in figures if x.section == section):
            ratio = section.startswith("payments per customer")
            show = (lambda v: f"{v:+.1%}") if ratio else (lambda v: f"{v:.3f}")
            limit = "" if f.limit is None else (f"{f.limit:.0%}" if ratio else f"{f.limit:.2f}")
            between = "" if f.low is None else f"{show(f.low)} to {show(f.high)}"
            out.append(f"| {f.name} | {show(f.value)} | {between} | {limit} | {f.verdict} | {f.note} |")
        out.append("")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Validates one dataset. Output: 0 when no judged figure failed, 1 otherwise."""
    parser = argparse.ArgumentParser(description="Statistical validation of a c6 dataset (D-146, D-153).")
    parser.add_argument("--data", required=True)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    figures = validate(args.data)
    text = render(figures, f"Statistical validation of {args.data}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 1 if any(f.verdict == FAIL for f in figures) else 0


if __name__ == "__main__":
    sys.exit(main())
