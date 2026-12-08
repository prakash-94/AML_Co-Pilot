"""Which scenarios a part holds, which batch and customers each one gets, when it starts, and which are linked (D-150).

Everything is decided from the recipe, the part number and the populations of that part's own batches, so it is the
same every time and never depends on how many parts exist (D-074). It is decided before any money moves, and the
population it reads was built without knowing which customers would be used (design rule L4).
"""

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil

from aml_platform import model
from aml_platform.generator import reference
from aml_platform.generator.activity import GenerationError
from aml_platform.generator.c6 import vocabulary
from aml_platform.generator.c6.sharing import SPECIALISED, relatives
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.population import build_cell
from aml_platform.generator.seeded import stream

CYCLE = 3  # parts: the "full" plan's counts are shared over three parts, then repeat
PER_CYCLE = {"DEVELOPMENT_TEMPLATE": 20, "DEVELOPMENT_FAMILY": 40}  # per typology: laundering and look-alike stories
LINK_PERCENT = 10  # at most this share of a part's scenarios take part in a planned link (72 of 720)
END_MARGIN = 6  # days kept free after a story's last step, for shipments and posting
SETTLED_DAYS = 30  # a story that is not about a new account uses accounts at least this old
NEW_ACCOUNT_DELAY = (3, 30)  # days from the newest member's account opening to a new-account story's start
BATCH_SLACK = 4  # scenarios a batch may hold above an equal share
PLACE_ATTEMPTS = 25  # seeded draws tried until every scenario has customers; the first is used whenever it works
UNFINISHED_PERCENT = 10  # of stories are still running at the end of the data
UNFINISHED_MIN_DAYS = 10  # shorter stories are never cut
# Customer kinds from the rarest to the commonest; placement takes the rarest first.
SCARCITY = ("trader", "shell_like", "cash_business", "company", "recent_joiner", "sole_trader", "multi_account",
            "modest_spender", "person_with_income", "person", "any")
# the kinds of entity a link is planned on, from the most telling. Busy parties (exchanges, shops, banks) are not linked:
# many customers use them, so sharing one would join nothing.
LINK_ORDER = ("company", "device", "wallet", "new_party", "party")


@dataclass(frozen=True)
class Item:
    """One planned scenario before it has a batch."""

    number: int
    typology: str
    template: str
    illicit: bool
    difficulty: str
    unfinished: bool = False  # still running when the data ends: only the part before the end is written


@dataclass(frozen=True)
class Placed:
    """One scenario with its customers (positions) and its start day."""

    item: Item
    people: tuple[int, ...]
    start: int


@dataclass(frozen=True)
class Link:
    """Two scenarios of different typologies that use one outside entity on purpose."""

    first: int  # played first; its entity is the one shared
    second: int
    first_actor: str
    second_actor: str
    entity_type: str


@lru_cache(maxsize=1)
def templates() -> dict[tuple[str, str], dict]:
    """Output: (typology, template id) -> template, for the development templates."""
    return {(t["typology"], t["id"]): t for t in vocabulary.load_folder()}


def part_items(cfg: GeneratorConfig, part: int) -> list[Item]:
    """Input: a c6 recipe and a part number from 1. Output: the scenarios of that part, in a shuffled, numbered order.

    "full": per typology 20 laundering and 40 look-alike stories over any three parts (20 stories per typology in each),
    shared evenly over templates 1 to 4 and families 1 to 5. "templates": every template once.
    """
    chosen: list[tuple[str, str]] = []
    for typology in vocabulary.TYPOLOGY_CODES:
        mine = sorted(t for code, t in templates() if code == typology)
        for position, (kind, total) in enumerate(PER_CYCLE.items()):
            ids = [i for i in mine if templates()[(typology, i)]["set"] == kind]
            if cfg.scenario_plan == "templates":
                chosen += [(typology, i) for i in ids]
                continue
            cycle = [ids[k % len(ids)] for k in range(total)]
            # the two sets are offset, so each part gets the same number of stories of every typology
            chosen += [(typology, i) for k, i in enumerate(cycle) if (k + 2 * position) % CYCLE == (part - 1) % CYCLE]
    # Shuffled before numbering, so a scenario's number says nothing about what it is.
    stream(cfg.seed, "c6-order", part).shuffle(chosen)
    first = (part - 1) * len(chosen)
    items = []
    for number, (typology, template) in enumerate(chosen, start=first):
        difficulty = stream(cfg.seed, "difficulty", number).choice(("EASY", "MEDIUM", "HARD"))
        items.append(Item(number, typology, template, template.startswith("T"), difficulty))
    # About one story in ten is still running when the data ends, laundering and look-alike alike (D-153).
    cut: set[int] = set()
    for illicit in (True, False):
        able = [i.number for i in items if i.illicit == illicit and can_be_unfinished(templates()[(i.typology, i.template)])]
        wanted = round(sum(i.illicit == illicit for i in items) * UNFINISHED_PERCENT / 100)
        cut.update(stream(cfg.seed, "c6-unfinished", part, illicit).sample(able, min(wanted, len(able))))
    return [replace(i, unfinished=True) if i.number in cut else i for i in items]


def first_money_day(template: dict) -> float | None:
    """Output: the latest day offset of the template's first step that moves money, or None when it depends on another step."""
    for step in template["steps"]:
        if step["op"] in ("pay", "series", "crypto_buy"):
            at = step.get("at", 0)
            return None if isinstance(at, dict) else vocabulary.upper_bound(at)
    return None


def can_be_unfinished(template: dict) -> bool:
    """Output: whether cutting the story at the end of the data leaves something of it: it lasts long enough, starts with
    money on a known day, and is not tied to the day an account was opened."""
    return (
        template["customers"]["type"] != "recent_joiner"
        and vocabulary.span_days(template) >= UNFINISHED_MIN_DAYS
        and first_money_day(template) is not None
    )


def start_window(cfg: GeneratorConfig, template: dict) -> tuple[int, int]:
    """Output: the first and last day a story of this template may start, so that it fits the monitored period."""
    return cfg.history_days + 2, cfg.period_days - ceil(vocabulary.span_days(template)) - END_MARGIN


def needs_wallet(template: dict) -> bool:
    """Output: whether the story uses a customer's own wallet, so the customer must already be a wallet owner."""
    return any(a["kind"] == "wallet" and "owner" in a for a in template["actors"].values())


def choose(cfg: GeneratorConfig, cell, template: dict, rng, used: set, unfinished: bool = False) -> tuple[list, int] | None:
    """Input: a batch, a template, a random stream and the customers already taken. Output: (customers, start day) or None.

    A story about new accounts starts shortly after its customers' accounts opened. Every other story picks its start
    first and then uses customers whose accounts were already settled by then.
    """
    spec = template["customers"]
    low, high = vocabulary.people_range(template)
    count = rng.randint(low, high)
    rule = vocabulary.ELIGIBILITY[spec["type"]]
    first, last = start_window(cfg, template)
    if spec["type"] == "recent_joiner":
        window = spec.get("window_days", 0 if count == 1 else NEW_ACCOUNT_DELAY[1])
        pool = [
            c for c in cell.customers
            if c.index not in used and rule(cell, c, "A")
            and first - NEW_ACCOUNT_DELAY[1] - window <= c.primary.opened_day <= last - NEW_ACCOUNT_DELAY[0]
        ]
        rng.shuffle(pool)
        for seed in pool:
            near = [c for c in pool if 0 <= c.primary.opened_day - seed.primary.opened_day <= window]
            if len(near) < count:
                continue
            people = rng.sample(near, count)
            newest = max(c.primary.opened_day for c in people)
            earliest = max(first, newest + NEW_ACCOUNT_DELAY[0])
            latest = min(last, newest + NEW_ACCOUNT_DELAY[1])
            if earliest <= latest:
                return people, rng.randint(earliest, latest)
        return None
    if unfinished:  # between a fifth and four fifths of the story happen before the data ends
        span = vocabulary.span_days(template)
        first = max(first, cfg.period_days - int(0.8 * span))
        last = min(cfg.period_days - 2 - ceil(first_money_day(template)), cfg.period_days - max(2, int(0.2 * span)))
    start = rng.randint(min(first, last), last)
    pool = [
        c for c in cell.customers
        if c.index not in used and rule(cell, c, "A") and max(a.opened_day for a in c.accounts) <= start - SETTLED_DAYS
        and (c.wallets or not needs_wallet(template))
    ]
    if len(pool) < count:
        return None
    return rng.sample(pool, count), start


def place(cfg: GeneratorConfig, cells: list, items: list[Item], part: int) -> tuple[dict[int, list[Placed]], list[Item]]:
    """Input: a recipe, the part's populations, its scenarios and its number. Output: (batch -> placed scenarios, the ones
    that found no customers).

    A draw that leaves a scenario without customers is followed by the next seeded draw, so the result is the same every
    time. When no draw places everything, the best one is returned with what it missed.
    """
    best = None
    for attempt in range(PLACE_ATTEMPTS):
        found = place_once(cfg, cells, items, part, attempt)
        if best is None or len(found[1]) < len(best[1]):
            best = found
        if not found[1]:
            break
    return best


def place_once(cfg: GeneratorConfig, cells: list, items: list[Item], part: int, attempt: int) -> tuple[dict[int, list[Placed]], list[Item]]:
    """One seeded draw of place(). The rarest kinds of customer are placed first, and batches are filled evenly. A customer
    connected by family or business ties to someone in a story of another typology is passed over (D-151)."""
    rng = stream(cfg.seed, "c6-place", part, *(() if attempt == 0 else (attempt,)))
    order = list(items)
    rng.shuffle(order)
    order.sort(key=lambda i: (
        0 if "window_days" in templates()[(i.typology, i.template)]["customers"] else 1,
        SCARCITY.index(templates()[(i.typology, i.template)]["customers"]["type"]),
    ))
    cap = ceil(len(items) / len(cells)) + BATCH_SLACK
    placed: dict[int, list[Placed]] = {cell.batch: [] for cell in cells}
    used: dict[int, set] = {cell.batch: set() for cell in cells}
    kin = {cell.batch: relatives(cell) for cell in cells}
    near: dict[int, dict[int, set]] = {cell.batch: {} for cell in cells}  # customer -> typologies their relatives play
    missed = []
    for item in order:
        template = templates()[(item.typology, item.template)]
        rule = vocabulary.ELIGIBILITY[template["customers"]["type"]]
        free = {c.batch: sum(1 for x in c.customers if x.index not in used[c.batch] and rule(c, x, "A")) for c in cells}
        ranked = sorted(cells, key=lambda c: (len(placed[c.batch]), -free[c.batch], rng.random()))
        for cell in ranked:
            if len(placed[cell.batch]) >= cap:
                continue
            blocked = {index for index, played in near[cell.batch].items() if played - {item.typology}}
            found = choose(cfg, cell, template, rng, used[cell.batch] | blocked, item.unfinished)
            if found is None:
                continue
            people, start = found
            used[cell.batch].update(c.index for c in people)
            for person in people:
                for index in kin[cell.batch].get(person.index, ()):
                    near[cell.batch].setdefault(index, set()).add(item.typology)
            placed[cell.batch].append(Placed(item, tuple(c.index for c in people), start))
            break
        else:
            missed.append(item)
    for found in placed.values():
        found.sort(key=lambda p: p.item.number)
    return placed, missed


def share_key(actor: dict) -> tuple | None:
    """Input: a template actor. Output: what it must match to be shared with another story's actor, or None if it cannot be."""
    if not actor.get("shareable") or "count" in actor or actor["kind"] == "exchange":
        return None
    kind = actor["kind"]
    if kind == "party":
        return (kind, actor["category"], actor.get("party_type"), actor.get("foreign")) if actor.get("category") in SPECIALISED else None
    if kind == "new_party":
        return kind, actor["party_type"], actor.get("category"), actor["country"], actor.get("business", False), actor.get("history", "new")
    if kind == "company":
        return kind, actor["industry"], actor["country"]
    if kind == "wallet":
        return None if "owner" in actor else (kind, actor["category"])
    return (kind,)


def plan_links(cfg: GeneratorConfig, placed: dict[int, list[Placed]], total: int, part: int) -> dict[int, list[Link]]:
    """Input: the placed scenarios of a part and how many there are. Output: batch -> planned links.

    A link joins two scenarios of different typologies in one batch (outside entities belong to a batch). Each scenario
    takes part in at most one link, and at most LINK_PERCENT of the part's scenarios take part.
    """
    rng = stream(cfg.seed, "c6-links", part)
    candidates = []
    for batch, scenarios in placed.items():
        for i, one in enumerate(scenarios):
            for two in scenarios[i + 1:]:
                # an unfinished story may never reach the shared entity, so it takes no part in a planned link
                if one.item.typology == two.item.typology or one.item.unfinished or two.item.unfinished:
                    continue
                actors_one = templates()[(one.item.typology, one.item.template)]["actors"]
                actors_two = templates()[(two.item.typology, two.item.template)]["actors"]
                for label_one, a in actors_one.items():
                    for label_two, b in actors_two.items():
                        key = share_key(a)
                        if key is not None and key == share_key(b):
                            link = Link(one.item.number, two.item.number, label_one, label_two, vocabulary.LINK_TYPE[a["kind"]])
                            candidates.append((LINK_ORDER.index(a["kind"]), rng.random(), batch, link))
    wanted = total * LINK_PERCENT // 100 // 2
    per_batch = ceil(wanted / len(placed))
    links: dict[int, list[Link]] = {batch: [] for batch in placed}
    taken: set[int] = set()
    # one kind of entity after another in turn, so links are not all of the most telling kind
    queues: dict[int, list] = {}
    for rank, draw, batch, link in sorted(candidates, key=lambda c: (c[0], c[1])):
        queues.setdefault(rank, []).append((batch, link))
    made = 0
    while made < wanted and any(queues.values()):
        for rank in sorted(queues):
            while queues[rank]:
                batch, link = queues[rank].pop(0)
                if link.first in taken or link.second in taken or len(links[batch]) >= per_batch:
                    continue
                links[batch].append(link)
                taken.update((link.first, link.second))
                made += 1
                break
            if made >= wanted:
                break
    return links


@lru_cache(maxsize=4)
def plan_part(cfg: GeneratorConfig, part: int) -> tuple[dict[int, list[Placed]], dict[int, list[Link]]]:
    """Input: a c6 recipe and a part number from 1. Output: (batch -> scenarios, batch -> links) for that part.

    Raises GenerationError when a scenario finds no suitable customers: nothing is invented to make it fit.
    """
    ref = reference.build(cfg, model.typologies())
    cells = [build_cell(cfg, ref, batch) for batch in cfg.part_batches(part)]
    items = part_items(cfg, part)
    placed, missed = place(cfg, cells, items, part)
    if missed:
        names = sorted({f"{i.typology} {i.template}" for i in missed})
        raise GenerationError(f"part {part}: {len(missed)} scenario(s) found no customers: {', '.join(names[:8])}")
    return placed, plan_links(cfg, placed, len(items), part)
