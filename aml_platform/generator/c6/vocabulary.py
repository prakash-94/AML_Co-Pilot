"""The controlled vocabulary of scenario templates, and the checker that enforces it (D-149).

A template may use only the words listed here: the kinds of actor, the steps, the payment kinds, the party
categories, the number forms and the evidence it may promise. The checker refuses anything else, and refuses
words that belong to detection (a rule, a threshold, a label, an answer): a template describes what HAPPENS,
never how it is found. Typology definitions live in `typologies.json`, apart from the generator code.

`problems(template)` gives one short line per problem, with the path of the offending part and a code; it never
echoes the template's own text, so a checker run on a template nobody may read reveals nothing about it.
"""

import json
import re
from pathlib import Path

from aml_platform import model
from aml_platform.generator.activity import CHANNELS
from aml_platform.generator.reference import COMMODITIES, INDUSTRIES
from aml_platform.generator.scenarios import assets, base, firms, flows

FOLDER = Path(__file__).resolve().parent
TYPOLOGY_CODES = tuple(code for code, _ in model.typologies())
SETS = ("DEVELOPMENT_TEMPLATE", "DEVELOPMENT_FAMILY")  # the held-out sets are never loaded by development code
SHAPES = (
    "single_account", "fan_in", "fan_out", "gather_scatter", "scatter_gather", "cycle", "chain", "bipartite",
    "ownership_graph", "trade_triangle",
)  # the public AMLworld laundering shapes, plus the ones a single account, an ownership graph or a trade need
HIDES_BY = ("none", "slow", "split", "blend")
PAYMENT_KINDS = tuple(CHANNELS)
ROLES = tuple(model.spec().ENTITY_ROLES)
PARTY_CATEGORIES = (
    "REAL_ESTATE", "LUXURY_GOODS", "JEWELLERY", "VEHICLES", "ART", "GENERAL_RETAIL", "UTILITIES", "PAYROLL",
    "PROFESSIONAL_SERVICES", "IMPORT_EXPORT", "MONEY_SERVICES", "CRYPTO_SERVICES", "OTHER",
)
PARTY_TYPES = ("PERSON", "BUSINESS", "FINANCIAL_INSTITUTION")
COUNTRY_CLASSES = ("home", "foreign", "medium_risk", "high_risk")
WALLET_CATEGORIES = ("SELF_HOSTED", "UNKNOWN", "MIXING_SERVICE")
ASSETS = ("SYNCOIN", "SYNETH", "SYNSTABLE")
ENTRY_TYPES = ("PERSON", "ORGANIZATION")
GOODS = ("random", *COMMODITIES)
INDUSTRY_CODES = tuple(INDUSTRIES)
EVIDENCE = ("TRANSACTION", "INVOICE", "SHIPMENT", "CRYPTO_EVENT", "WATCHLIST")
MAX_OFFSET_DAYS = 180  # the latest a step may fall (D-150); each scenario starts early enough for its own length
SLOW_MIN_DAYS = 60  # a story that hides by being slow runs at least this long (D-150)
# Words that belong to detection, never to a template (checked in every key and every text).
BANNED = re.compile(r"threshold|detect|alert|score|\brule|\blabel|is_illicit|answer|verdict|\bsar\b", re.IGNORECASE)

# customer kind -> the rule that says which customers may play the part (these are facts about a customer, never about the pattern)
ELIGIBILITY = {
    "any": base.anyone,
    "person": lambda cell, c, v: not c.is_business,
    "company": lambda cell, c, v: c.is_business,
    "person_with_income": assets._individual,
    "modest_spender": assets._modest_spender,
    "recent_joiner": flows._new_account_holder,
    "multi_account": lambda cell, c, v: not c.is_business and len(c.accounts) >= 2,
    "shell_like": firms._shell_like,
    "trader": firms._trader,
    "cash_business": firms._cash_business,
    # An individual who runs their own business under their own name: no company exists, and the account is theirs (D-150).
    "sole_trader": lambda cell, c, v: not c.is_business and c.occupation == "Self-employed",
}
# the kind of entity a template actor is, as the answer key's shared-entity table names it
LINK_TYPE = {"party": "COUNTERPARTY", "new_party": "COUNTERPARTY", "exchange": "COUNTERPARTY", "company": "BUSINESS", "wallet": "WALLET", "device": "DEVICE"}

NUMBER_FORMS = ("number", "range", "normal/hard", "share_of", "declared_cash_multiple", "income_multiple", "invoice_total", "agreed")
ACTOR_KEYS = {
    "subject": ({"kind"}, {"who", "role", "accounts", "shareable"}),
    "party": ({"kind"}, {"count", "category", "party_type", "foreign", "role", "shareable"}),
    "new_party": ({"kind", "party_type", "country"}, {"category", "history", "role", "business", "shareable"}),
    "wallet": ({"kind", "category"}, {"owner", "count", "role", "shareable"}),
    "exchange": ({"kind"}, {"role", "shareable"}),
    "company": ({"kind", "industry", "country"}, {"role", "shareable"}),
    "device": ({"kind"}, {"shared_by", "shareable"}),
    "conductors": ({"kind", "count"}, set()),
    "places": ({"kind", "count"}, {"different_regions"}),
}
OPS = {
    "pay": ({"op", "kind", "usd"}, {"from", "to", "at", "hour", "tag", "places", "conductors", "invoice", "each", "ring", "decay", "stagger", "status"}),
    "series": ({"op", "kind", "usd", "count", "span"}, {"from", "to", "at", "hour", "tag", "places", "conductors", "invoice", "each_under", "ascending"}),
    "invoice": ({"op", "seller", "buyer", "tag", "usd"}, {"goods", "price_factor", "at"}),
    "shipment": ({"op", "invoice", "fractions"}, {"at", "from_country", "to_country", "status"}),
    "crypto_buy": ({"op", "from", "exchange", "to", "usd"}, {"at", "hour", "tag", "count", "span"}),
    "crypto_move": ({"op", "from", "usd"}, {"to", "at", "hour", "tag", "asset", "chain", "each", "decay", "stagger"}),
    "crypto_swap": ({"op", "wallet", "usd", "asset", "received_asset"}, {"at", "hour", "tag"}),
    "crypto_sell": ({"op", "wallet", "exchange", "to", "usd"}, {"at", "hour", "tag"}),
    "list_entry": ({"op", "entry_type", "name_from", "country"}, {"at", "identifier_from", "tag", "delisted_after"}),
    "alias": ({"op", "entry", "kind"}, {"tag"}),
    "control_link": ({"op", "owned", "owner"}, set()),
    "ownership": ({"op", "owned", "owner", "percent"}, set()),
}
TEMPLATE_KEYS = ({"id", "typology", "set", "name", "story", "shape", "hides_by", "customers", "actors", "steps", "expect"}, {"resembles"})
EXPECT_KEYS = {"payments", "kinds", "accounts", "counterparties", "span_days", "total_usd", "largest_usd", "smallest_usd",
               "invoices", "shipments", "crypto_events", "watchlist", "foreign_payments", "reversals", "own_account_transfers"}
RESEMBLES = ("near_limit_cash", "many_small_deposits", "quick_pass_through", "several_senders", "foreign_wire", "new_account",
             "shared_device", "company_young", "price_far_from_usual", "cash_heavy", "crypto_conversion", "large_purchase",
             "money_service", "similar_name", "high_risk_country", "round_trip", "multi_account")


def definitions() -> dict:
    """Output: the plain definition of each typology, from `typologies.json` (separate from any generator code)."""
    return json.loads((FOLDER / "typologies.json").read_text(encoding="utf-8"))


def lines(template: object) -> list[str]:
    """Input: a template (as read from its file). Output: every problem found, as 'path: code' (empty when it is valid).

    The lines name the part and the kind of problem, never the content of the template.
    """
    found: list[str] = []
    if not isinstance(template, dict):
        return ["template: not_an_object"]
    required, optional = TEMPLATE_KEYS
    found += [f"template.{k}: missing" for k in sorted(required - set(template))]
    found += [f"template.{k}: not_allowed" for k in sorted(set(template) - required - optional)]
    if found:
        return found
    _scan_words(template, "template", found)
    if template["typology"] not in TYPOLOGY_CODES:
        found.append("template.typology: unknown_typology")
    if template["set"] not in SETS:
        found.append("template.set: not_a_development_set")
    if template["shape"] not in SHAPES:
        found.append("template.shape: unknown_shape")
    if template["hides_by"] not in HIDES_BY:
        found.append("template.hides_by: unknown")
    # only templates 1 to 4 and families 1 to 5 exist here; the numbers above them belong to the held-out work
    if not re.fullmatch(r"T[1-4]|L[1-5]", str(template["id"])) or (template["id"][0] == "T") != (template["set"] == "DEVELOPMENT_TEMPLATE"):
        found.append("template.id: id_does_not_fit_the_set")
    found += [f"template.resembles: unknown_word_{i}" for i, w in enumerate(template.get("resembles", [])) if w not in RESEMBLES]
    found += _customers(template["customers"])
    actors = template["actors"]
    if not isinstance(actors, dict) or not actors:
        return [*found, "template.actors: empty"]
    for name, actor in actors.items():
        found += _actor(name, actor, template["customers"])
    found += _steps(template["steps"], actors)
    found += _expect(template["expect"])
    found += _evidence(template)
    if not found:
        span = span_days(template)
        if span > MAX_OFFSET_DAYS:
            found.append("template.steps: runs_past_the_latest_day")
        promised = template["expect"].get("span_days", [0])[0]
        if template["hides_by"] == "slow" and (span < SLOW_MIN_DAYS or promised < SLOW_MIN_DAYS):
            found.append("template.hides_by: slow_story_is_too_short")
    return found


def _scan_words(value: object, path: str, found: list[str]) -> None:
    """Adds a line for every key or text that uses a word of detection."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if BANNED.search(str(key)):
                found.append(f"{path}.{key}: detection_word_in_key")
            _scan_words(inner, f"{path}.{key}", found)
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            _scan_words(inner, f"{path}[{index}]", found)
    elif isinstance(value, str) and BANNED.search(value):
        found.append(f"{path}: detection_word_in_text")


def number_problem(spec: object) -> str | None:
    """Input: a number form. Output: a code when it is not one of the allowed forms, else None."""
    if isinstance(spec, bool):
        return "bad_number"
    if isinstance(spec, int | float):
        return None
    if isinstance(spec, list):
        ok = len(spec) == 2 and all(isinstance(x, int | float) and not isinstance(x, bool) for x in spec) and spec[0] <= spec[1]
        return None if ok else "bad_range"
    if isinstance(spec, dict):
        if set(spec) <= {"normal", "hard"} and "normal" in spec:
            return next((number_problem(v) for v in spec.values() if number_problem(v)), None)
        if "invoice_total" in spec:  # the total of an invoice, optionally times a factor
            if not set(spec) <= {"invoice_total", "factor"} or not isinstance(spec["invoice_total"], str):
                return "bad_form"
            return number_problem(spec["factor"]) if "factor" in spec else None
        if "share_of" in spec:  # a share of the dollars of an earlier step
            if set(spec) != {"share_of", "of"} or not isinstance(spec["share_of"], str):
                return "bad_form"
            return number_problem(spec["of"])
        if "agreed" in spec:  # one amount agreed for the whole story, drawn from a range
            return "bad_form" if set(spec) != {"agreed"} or not isinstance(spec["agreed"], list) else number_problem(spec["agreed"])
        for form in ("declared_cash_multiple", "income_multiple"):  # a multiple of a fact about the customer
            if form in spec:
                return "bad_form" if set(spec) != {form} else number_problem(spec[form])
        return "unknown_form"
    return "bad_number"


def _customers(spec: object) -> list[str]:
    """Output: the problems of the template's customer requirement."""
    if not isinstance(spec, dict) or not {"type", "count"} <= set(spec) or set(spec) - {"type", "count", "window_days"}:
        return ["template.customers: bad_shape"]
    out = [] if spec["type"] in ELIGIBILITY else ["template.customers.type: unknown_kind"]
    count = spec["count"]
    ok = (isinstance(count, int) and count >= 1) or (isinstance(count, list) and len(count) == 2 and all(isinstance(x, int) for x in count) and 1 <= count[0] <= count[1])
    out += [] if ok else ["template.customers.count: bad_count"]
    if "window_days" in spec and not (isinstance(spec["window_days"], int) and 1 <= spec["window_days"] <= 365):
        out.append("template.customers.window_days: bad_window")
    return out


def people_range(template: dict) -> tuple[int, int]:
    """Input: a valid template. Output: the fewest and most customers it needs."""
    count = template["customers"]["count"]
    return (count, count) if isinstance(count, int) else (count[0], count[1])


def _actor(name: str, actor: object, customers: dict) -> list[str]:
    """Output: the problems of one actor."""
    path = f"actors.{name}"
    if not isinstance(actor, dict) or actor.get("kind") not in ACTOR_KEYS:
        return [f"{path}: unknown_kind"]
    required, optional = ACTOR_KEYS[actor["kind"]]
    out = [f"{path}.{k}: missing" for k in sorted(required - set(actor))]
    out += [f"{path}.{k}: not_allowed" for k in sorted(set(actor) - required - optional)]
    if out:
        return out
    checks = {
        "category": (PARTY_CATEGORIES + WALLET_CATEGORIES, "category"), "party_type": (PARTY_TYPES, "party_type"),
        "country": (COUNTRY_CLASSES, "country"), "role": (ROLES, "role"), "industry": (INDUSTRY_CODES, "industry"),
    }
    for key, (allowed, word) in checks.items():
        if key in actor and actor[key] not in allowed:
            out.append(f"{path}.{key}: unknown_{word}")
    if actor["kind"] == "wallet" and actor["category"] not in WALLET_CATEGORIES:
        out.append(f"{path}.category: unknown_wallet_category")
    if actor["kind"] in ("party", "new_party") and actor.get("category") in WALLET_CATEGORIES:
        out.append(f"{path}.category: wallet_category_on_a_party")
    if actor["kind"] == "subject":
        who = actor.get("who", 0)
        _, high = people_range({"customers": customers})
        if who not in ("all", "others", "rest") and not (isinstance(who, int) and 0 <= who < high):
            out.append(f"{path}.who: no_such_customer")
    for key in ("count",):
        if key in actor and number_problem(actor[key]):
            out.append(f"{path}.{key}: bad_number")
    return out


def base_label(ref: object) -> str | None:
    """Input: an actor reference, such as 'me' or 'wallets[0]'. Output: the actor's label (None for an empty reference)."""
    return None if ref is None else re.sub(r"\[[0-9]+\]$", "", str(ref))


def _is_ref(value: object, actors: dict) -> bool:
    """Output: whether a step's actor reference names an actor, or is empty (which means cash)."""
    return value is None or (isinstance(value, str) and base_label(value) in actors)


REF_KEYS = ("from", "to", "seller", "buyer", "exchange", "wallet", "owner", "places", "conductors")


def _steps(steps: object, actors: dict) -> list[str]:
    """Output: the problems of the template's steps, in order."""
    if not isinstance(steps, list) or not steps:
        return ["template.steps: empty"]
    out, tags, invoices = [], set(), set()
    for number, step in enumerate(steps):
        path = f"steps[{number}]"
        if not isinstance(step, dict) or step.get("op") not in OPS:
            out.append(f"{path}: unknown_op")
            continue
        required, optional = OPS[step["op"]]
        missing = sorted(required - set(step))
        extra = sorted(set(step) - required - optional)
        out += [f"{path}.{k}: missing" for k in missing] + [f"{path}.{k}: not_allowed" for k in extra]
        if missing or extra:
            continue
        for key in ("usd", "hour", "count", "span", "stagger", "percent", "price_factor", "decay", "each_under", "delisted_after"):
            if key in step and number_problem(step[key]):
                out.append(f"{path}.{key}: {number_problem(step[key])}")
        out += _step_refs(step, actors, path, tags, invoices)
        if step["op"] in ("pay", "series") and step["kind"] not in PAYMENT_KINDS:
            out.append(f"{path}.kind: unknown_payment_kind")
        if "tag" in step:
            tags.add(step["tag"])
        if step["op"] == "invoice":
            invoices.add(step["tag"])
    return out


def _step_refs(step: dict, actors: dict, path: str, tags: set, invoices: set) -> list[str]:
    """Output: the problems with the actors, tags and invoices a step points at."""
    out = [f"{path}.{key}: no_such_actor" for key in REF_KEYS if key in step and not _is_ref(step[key], actors)]
    if "owned" in step and not ((isinstance(step["owned"], int) and step["owned"] >= 0) or _is_ref(step["owned"], actors)):
        out.append(f"{path}.owned: no_such_customer_or_actor")
    if "name_from" in step:
        source = step["name_from"]
        inner = source.get("near_copy_of") if isinstance(source, dict) else source
        if inner not in ("random_company", "random_person") and not _is_ref(inner, actors):
            out.append(f"{path}.name_from: no_such_actor")
    if "country" in step and step["op"] == "list_entry":
        country = step["country"]
        if country not in COUNTRY_CLASSES and not (isinstance(country, str) and country.startswith("of:") and _is_ref(country[3:], actors)):
            out.append(f"{path}.country: unknown_country")
    if "invoice" in step and step["invoice"] not in invoices:
        out.append(f"{path}.invoice: no_such_invoice_yet")
    if step["op"] == "shipment" and step["invoice"] not in invoices:
        out.append(f"{path}.invoice: no_such_invoice_yet")
    if step["op"] == "alias" and step["entry"] not in tags:
        out.append(f"{path}.entry: no_such_entry_yet")
    at = step.get("at")
    if isinstance(at, dict):
        if set(at) != {"after", "days"} or at.get("after") not in tags or number_problem(at.get("days")):
            out.append(f"{path}.at: bad_or_unknown_tag")
    elif at is not None and number_problem(at):
        out.append(f"{path}.at: bad_number")
    if step["op"] == "pay" and step.get("from") is None and step.get("to") is None:
        out.append(f"{path}: money_between_nobody")
    if step["op"] == "pay" and not (step.get("each") or step.get("ring")):
        out += [f"{path}.{key}: list_actor_needs_each" for key in ("from", "to") if step.get(key) and "[" not in step[key] and _is_list(actors.get(step[key]))]
    return out


def _is_list(actor: object) -> bool:
    """Output: whether an actor stands for several (a counted party or wallet, or several customers' accounts)."""
    if not isinstance(actor, dict):
        return False
    return "count" in actor and actor["kind"] in ("party", "wallet") or actor.get("who") in ("all", "others", "rest") or "accounts" in actor


def _expect(expect: object) -> list[str]:
    """Output: the problems of the template's promised evidence."""
    if not isinstance(expect, dict) or not expect:
        return ["template.expect: empty"]
    out = [f"expect.{k}: unknown_evidence" for k in sorted(set(expect) - EXPECT_KEYS)]
    for key, value in expect.items():
        if key == "kinds":
            if not isinstance(value, list) or not set(value) <= set(PAYMENT_KINDS):
                out.append("expect.kinds: bad_kinds")
        elif not (isinstance(value, list) and len(value) == 2 and all(isinstance(x, int | float) for x in value) and value[0] <= value[1]):
            out.append(f"expect.{key}: bad_range")
    return out


EVIDENCE_OF_OP = {"invoice": "INVOICE", "shipment": "SHIPMENT", "crypto_buy": "CRYPTO_EVENT", "crypto_move": "CRYPTO_EVENT",
                  "crypto_swap": "CRYPTO_EVENT", "crypto_sell": "CRYPTO_EVENT", "list_entry": "WATCHLIST", "alias": "WATCHLIST"}
EVIDENCE_OF_EXPECT = {"invoices": "INVOICE", "shipments": "SHIPMENT", "crypto_events": "CRYPTO_EVENT", "watchlist": "WATCHLIST"}


def _evidence(template: dict) -> list[str]:
    """Output: the problems where a template uses or promises a kind of record its typology does not have."""
    if template.get("typology") not in definitions():
        return []  # the typology problem is already reported on its own line
    allowed = set(definitions()[template["typology"]]["evidence"])
    out = []
    for number, step in enumerate(template["steps"]):
        kind = EVIDENCE_OF_OP.get(step["op"])
        if kind and kind not in allowed:
            out.append(f"steps[{number}]: evidence_not_in_the_typology")
    for key, kind in EVIDENCE_OF_EXPECT.items():
        if key in template["expect"] and template["expect"][key][1] > 0 and kind not in allowed:
            out.append(f"expect.{key}: evidence_not_in_the_typology")
    return out


def upper_bound(spec: object) -> float:
    """Input: a number form. Output: its largest possible value (0 for forms that are not about days)."""
    if isinstance(spec, int | float):
        return float(spec)
    if isinstance(spec, list):
        return float(spec[1])
    if isinstance(spec, dict) and "normal" in spec:
        return max(upper_bound(v) for v in spec.values())
    return 0.0


def span_days(template: dict) -> float:
    """Input: a valid template. Output: the latest day offset any step can fall on (an upper bound)."""
    ends: dict[str, float] = {}
    latest = 0.0
    most = float(people_range(template)[1])
    sizes = {name: (upper_bound(a.get("count", 1)) if a["kind"] in ("party", "wallet") else float(a.get("accounts", 1))) for name, a in template["actors"].items()}
    sizes.update({n: most for n, a in template["actors"].items() if a["kind"] == "subject" and a.get("who") in ("all", "others", "rest")})
    for step in template["steps"]:
        at = step.get("at", 0)
        start = ends.get(at["after"], 0.0) + upper_bound(at["days"]) if isinstance(at, dict) else upper_bound(at)
        end = start
        if step["op"] in ("series", "crypto_buy"):
            end = start + upper_bound(step.get("span", 0))
        elif step.get("each") or step.get("ring") or step.get("chain"):
            # one event per member of a list, each a stagger after the one before
            lists = max(sizes.get(step.get("from"), 1.0), sizes.get(step.get("to"), 1.0))
            end = start + upper_bound(step.get("stagger", 0)) * max(lists - 1, 0)
        elif step["op"] == "shipment":
            end = start + 2 + 4 * max(len(step["fractions"]) - 1, 0)
        if "tag" in step:
            ends[step["tag"]] = max(ends.get(step["tag"], 0.0), end)
        latest = max(latest, end)
    return latest


def load_folder(folder: Path | None = None) -> list[dict]:
    """Input: a folder of template files (default: the development templates). Output: every template, in file order.

    Raises ValueError for a template that breaks the vocabulary: the message lists the problems and none of the content.
    """
    found = []
    for path in sorted((folder or FOLDER / "templates_dev").glob("*.json")):
        for template in json.loads(path.read_text(encoding="utf-8")):
            bad = lines(template)
            if bad:
                raise ValueError(f"{path.name}: {len(bad)} problem(s): " + "; ".join(bad[:8]))
            found.append(template)
    return found
