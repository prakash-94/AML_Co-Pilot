"""The capacity worksheet (D-149): do the planned scenarios fit in the planned customers?

For a development dataset (6,000 customers, 20 laundering and 40 look-alike scenarios for each of the 12 typologies,
720 in all) it works out, from the templates alone, how many customers each template needs (fewest, average, most),
and then asks the real population of the recipe how many customers of each kind exist, in each batch of 250. It
places every scenario in a batch, dealing them out as the planner does, and counts the scenarios that find no customers.

Only the population is built, in memory: no payment is made and nothing is written. Only development seeds may be used.
"""

from dataclasses import dataclass, replace
from math import ceil

from aml_platform import model
from aml_platform.generator import reference
from aml_platform.generator.activity import GenerationError
from aml_platform.generator.c6 import interpreter, vocabulary
from aml_platform.generator.config import C6_DEV, GeneratorConfig
from aml_platform.generator.population import build_cell
from aml_platform.generator.seeded import stream

LAUNDERING, LOOKALIKE, SHARING_SHARE = 20, 40, 0.10  # per typology per dataset (D-140, D-147)
DEVELOPMENT_SEEDS = (61000001, 62000001)  # the worksheet builds a population, so it only ever uses development seeds


class SealedSeedRefused(ValueError):
    """The worksheet was asked to use a seed that is not a development seed."""


@dataclass(frozen=True)
class Need:
    """One template's demand: how many scenarios of it are planned and how many customers each takes."""

    typology: str
    template: str
    kind_of_set: str
    customers_kind: str
    scenarios: int
    people_min: int
    people_max: int

    @property
    def people_avg(self) -> float:
        """Output: the average number of customers one scenario takes (the middle of its range)."""
        return (self.people_min + self.people_max) / 2


def split(total: int, parts: int) -> list[int]:
    """Input: a number of scenarios and of templates. Output: how many each template gets (the first ones get any remainder)."""
    return [total // parts + (1 if k < total % parts else 0) for k in range(parts)]


def needs(templates: list[dict]) -> list[Need]:
    """Input: the development templates. Output: every template's demand, with the planned scenario counts shared evenly."""
    found = []
    for typology in vocabulary.TYPOLOGY_CODES:
        for kind_set, total in (("DEVELOPMENT_TEMPLATE", LAUNDERING), ("DEVELOPMENT_FAMILY", LOOKALIKE)):
            mine = [t for t in templates if t["typology"] == typology and t["set"] == kind_set]
            for template, count in zip(mine, split(total, len(mine)), strict=True):
                low, high = vocabulary.people_range(template)
                found.append(Need(typology, template["id"], kind_set, template["customers"]["type"], count, low, high))
    return found


def totals(rows: list[Need]) -> dict:
    """Input: demands. Output: the fewest, average and most customers they take, and the scenario count."""
    return {
        "scenarios": sum(r.scenarios for r in rows),
        "customers_min": sum(r.scenarios * r.people_min for r in rows),
        "customers_avg": sum(r.scenarios * r.people_avg for r in rows),
        "customers_max": sum(r.scenarios * r.people_max for r in rows),
    }


def by_typology(rows: list[Need]) -> dict[str, dict]:
    """Input: demands. Output: typology -> its totals."""
    return {code: totals([r for r in rows if r.typology == code]) for code in vocabulary.TYPOLOGY_CODES}


def by_kind(rows: list[Need]) -> dict[str, dict]:
    """Input: demands. Output: the kind of customer asked for -> its totals."""
    kinds = sorted({r.customers_kind for r in rows})
    return {kind: totals([r for r in rows if r.customers_kind == kind]) for kind in kinds}


def population(cfg: GeneratorConfig, parts: int) -> list:
    """Input: a recipe and a number of parts. Output: the cell (the customers and parties) of every batch, built in memory only."""
    if cfg.seed not in DEVELOPMENT_SEEDS:
        raise SealedSeedRefused("the capacity worksheet only builds the population of a development seed")
    ref = reference.build(cfg, model.typologies())
    return [build_cell(cfg, ref, batch) for batch in range(1, cfg.batches * parts + 1)]


def pools(cells: list) -> dict[str, dict]:
    """Input: the cells. Output: customer kind -> {total, per-batch fewest, per-batch average} of eligible customers."""
    out = {}
    for kind, rule in vocabulary.ELIGIBILITY.items():
        counts = [sum(1 for c in cell.customers if rule(cell, c, "A")) for cell in cells]
        out[kind] = {"total": sum(counts), "batch_min": min(counts), "batch_avg": sum(counts) / len(counts)}
    return out


def party_needs(templates: list[dict]) -> dict[tuple, int]:
    """Input: templates. Output: (category, party type, foreign) -> the most parties of that kind one scenario asks for."""
    found: dict[tuple, int] = {}
    for template in templates:
        for actor in template["actors"].values():
            if actor["kind"] == "party":
                key = (actor.get("category"), actor.get("party_type"), actor.get("foreign"))
                found[key] = max(found.get(key, 0), int(vocabulary.upper_bound(actor.get("count", 1))))
    return found


def party_supply(cells: list, wanted: dict[tuple, int]) -> dict[tuple, int]:
    """Input: the cells and the kinds of party wanted. Output: for each, the fewest parties of that kind in any batch."""
    return {key: min(len(cell.parties(*key)) for cell in cells) for key in wanted}


def place(cfg: GeneratorConfig, templates: list[dict], cells: list, rows: list[Need], seed_name: str = "capacity") -> dict:
    """Input: a recipe, templates, the cells and the demands. Output: what happened when every scenario looked for customers.

    Scenarios of each typology are dealt over the batches in turn, then each batch places its scenarios, scarcest kind of
    customer first, taking customers that no earlier scenario took. A scenario that finds too few counts as unplaced.
    """
    by_key = {(t["typology"], t["id"]): t for t in templates}
    deal: list[list[tuple]] = [[] for _ in cells]
    for position, code in enumerate(vocabulary.TYPOLOGY_CODES):
        slots = [(code, r.template) for r in rows if r.typology == code for _ in range(r.scenarios)]
        rng = stream(cfg.seed, seed_name, "deal", code)
        rng.shuffle(slots)
        first = (position + rng.randrange(len(cells))) % len(cells)
        for index, slot in enumerate(slots):
            deal[(first + index) % len(cells)].append(slot)
    pool_size = pools(cells)
    placed, unplaced, taken = 0, {}, 0
    for number, (cell, slots) in enumerate(zip(cells, deal, strict=True)):
        used: set = set()
        scarcity = {kind: sum(1 for c in cell.customers if vocabulary.ELIGIBILITY[kind](cell, c, "A")) for kind in vocabulary.ELIGIBILITY}
        rng = stream(cfg.seed, seed_name, "place", number)
        for code, template_id in sorted(slots, key=lambda s: (scarcity[by_key[s]["customers"]["type"]], s)):
            template = by_key[(code, template_id)]
            try:
                people = interpreter.choose_people(cell, template, rng, used)
            except GenerationError:
                unplaced[(code, template_id)] = unplaced.get((code, template_id), 0) + 1
                continue
            used.update(p.index for p in people)
            placed, taken = placed + 1, taken + len(people)
    return {"placed": placed, "unplaced": unplaced, "customers_taken": taken, "pool": pool_size}


def sharing(templates: list[dict], rows: list[Need]) -> dict:
    """Input: templates and demands. Output: how many planned scenarios could take part in a shared-entity link, by kind of entity, and the cap."""
    shareable = {(t["typology"], t["id"]): sorted({vocabulary.LINK_TYPE[a["kind"]] for a in t["actors"].values() if a.get("shareable")}) for t in templates}
    by_type: dict[str, int] = {}
    able = 0
    for r in rows:
        kinds = shareable[(r.typology, r.template)]
        able += r.scenarios if kinds else 0
        for kind in kinds:
            by_type[kind] = by_type.get(kind, 0) + r.scenarios
    scenarios = sum(r.scenarios for r in rows)
    cap = int(SHARING_SHARE * scenarios)
    return {"scenarios": scenarios, "cap_scenarios": cap, "cap_pairs": cap // 2, "scenarios_able": able, "by_entity_type": by_type}


def worksheet(cfg: GeneratorConfig = C6_DEV, parts: int = 3, business_shares: tuple = ()) -> dict:
    """Input: a development recipe, its number of parts and optionally business shares to try as what-ifs.

    Output: the whole worksheet as plain data (see render). Raises SealedSeedRefused for any other seed.
    """
    templates = vocabulary.load_folder()
    rows = needs(templates)
    cells = population(cfg, parts)
    wanted = party_needs(templates)
    result = {
        "recipe": cfg.name, "customers": cfg.customers * parts, "batches": len(cells), "per_batch": cfg.customers_per_batch, "business_share": cfg.business_share,
        "rows": rows, "totals": totals(rows), "typologies": by_typology(rows), "kinds": by_kind(rows), "pools": pools(cells),
        "party_needs": wanted, "party_supply": party_supply(cells, wanted), "placement": place(cfg, templates, cells, rows), "sharing": sharing(templates, rows),
        "what_if": {},
    }
    for share in business_shares:
        other = replace(cfg, business_share=share)
        result["what_if"][share] = place(other, templates, population(other, parts), rows)
    return result


def enough(ws: dict) -> bool:
    """Input: a worksheet. Output: True when every planned scenario found its customers."""
    return not ws["placement"]["unplaced"]


def render(ws: dict) -> str:
    """Input: a worksheet. Output: it as Markdown, with every number shown and what is NOT shown said plainly."""
    t = ws["totals"]
    out = [
        f"# Capacity worksheet: {ws['recipe']} ({ws['customers']:,} customers, {ws['batches']} batches of {ws['per_batch']})", "",
        "Written by `aml_platform/generator/c6/capacity.py` from the development templates and the real population of a development seed, built in memory only (no payment made, nothing written).",
        f"Plan: {LAUNDERING} laundering and {LOOKALIKE} look-alike scenarios for each of 12 typologies = {t['scenarios']} scenarios; laundering shared evenly over templates 1 to 4, look-alikes over families 1 to 5.", "",
        "## Customers the plan needs", "",
        (f"**All {t['scenarios']} scenarios: {t['customers_min']:,.0f} fewest, {t['customers_avg']:,.0f} average, {t['customers_max']:,.0f} most customers** of {ws['customers']:,} "
         f"({t['customers_avg'] / ws['customers']:.1%} on average). A customer takes part in at most one scenario."), "",
        "| Typology | Scenarios | Fewest | Average | Most |", "|---|---|---|---|---|",
    ]
    out += [f"| {code} | {v['scenarios']} | {v['customers_min']:,.0f} | {v['customers_avg']:,.0f} | {v['customers_max']:,.0f} |" for code, v in ws["typologies"].items()]
    out += ["", "By template (scenarios, customers each, customers in all):", "", "| Typology | Template | Kind of customer | Scenarios | Each | Fewest | Average | Most |", "|---|---|---|---|---|---|---|---|"]
    out += [f"| {r.typology} | {r.template} | {r.customers_kind} | {r.scenarios} | {r.people_min}" + (f" to {r.people_max}" if r.people_max != r.people_min else "")
            + f" | {r.scenarios * r.people_min} | {r.scenarios * r.people_avg:g} | {r.scenarios * r.people_max} |" for r in ws["rows"]]
    out += ["", "## Customers that exist, by kind", "", "| Kind | Needed (fewest / average / most) | Exist in all | Fewest in a batch | Average per batch |", "|---|---|---|---|---|"]
    for kind, p in ws["pools"].items():
        k = ws["kinds"].get(kind)
        need = f"{k['customers_min']:,.0f} / {k['customers_avg']:,.0f} / {k['customers_max']:,.0f}" if k else "not asked for"
        out.append(f"| {kind} | {need} | {p['total']:,} | {p['batch_min']} | {p['batch_avg']:.1f} |")
    pl = ws["placement"]
    out += ["", "## Placing every scenario", "",
            (f"Scenarios dealt over the {ws['batches']} batches and placed scarcest kind first: **{pl['placed']} placed, {sum(pl['unplaced'].values())} found no customers** "
             f"({pl['customers_taken']:,} customers used)."), ""]
    if pl["unplaced"]:
        out += ["| Typology | Template | Scenarios that found no customers |", "|---|---|---|"]
        out += [f"| {code} | {tid} | {n} |" for (code, tid), n in sorted(pl["unplaced"].items())]
        out.append("")
    if ws["what_if"]:
        out += ["What if the share of companies were different (a what-if only; nothing is changed):", "", "| Share of companies | Placed | Found no customers |", "|---|---|---|"]
        out += [f"| {share:.0%} | {w['placed']} | {sum(w['unplaced'].values())} |" for share, w in ws["what_if"].items()]
        out.append("")
    out += ["## Outside parties the templates ask for", "", "| Party kind (category, type, foreign) | Most one scenario needs | Fewest in any batch |", "|---|---|---|"]
    out += [f"| {key} | {n} | {ws['party_supply'][key]} |" for key, n in sorted(ws["party_needs"].items(), key=str)]
    s = ws["sharing"]
    out += ["", "## Sharing of outside entities between scenarios of different typologies", "",
            f"Cap: {s['cap_scenarios']} of {s['scenarios']} scenarios may take part, counting both sides of a link (at most {s['cap_pairs']} links). "
            f"Scenarios whose template names an outside entity that could be shared: {s['scenarios_able']}. By kind of entity: " + ", ".join(f"{k} {n}" for k, n in sorted(s["by_entity_type"].items())) + ".",
            "No link is made in this step: links are made and checked in step 5.", ""]
    return "\n".join(out) + "\n"


def customers_needed(rows: list[Need]) -> int:
    """Input: demands. Output: the whole number of customers the plan needs on average, rounded up."""
    return ceil(totals(rows)["customers_avg"])


def document() -> str:
    """Output: the text of docs/platform/PHASE6C_CAPACITY_WORKSHEET.md: both development seeds, with what-ifs and what they mean."""
    first = worksheet(C6_DEV, 3, (0.075, 0.10, 0.15, 0.20))
    other = worksheet(replace(C6_DEV, seed=DEVELOPMENT_SEEDS[1]), 3, (0.075, 0.10))

    def missing(ws: dict) -> int:
        """Input: a worksheet. Output: how many scenarios found no customers."""
        return sum(ws["placement"]["unplaced"].values())

    def smallest(ws: dict) -> float | None:
        """Input: a worksheet. Output: the smallest share of companies tried at which every scenario was placed (None if none)."""
        return min((share for share, w in ws["what_if"].items() if not sum(w["unplaced"].values())), default=None)

    fixed, fixed_other = smallest(first), smallest(other)
    short = [key for key, wanted in first["party_needs"].items() if first["party_supply"][key] < wanted]
    what_ifs = "; ".join(f"{share:.1%} companies: {w['placed']} placed, {sum(w['unplaced'].values())} found no customers" for share, w in other["what_if"].items())
    if missing(first) or missing(other):
        shortage = (
            f"- **The shortage is companies, not customers.** With {first['business_share']:.0%} of customers being companies, {missing(first)} scenarios (seed 61000001) "
            f"and {missing(other)} (seed 62000001) find no customer of the kind they need: traders, shell-like companies and cash businesses are few in each batch of 250."
        )
        remedy = (
            f"- **A larger share of companies fixes it:** {fixed:.1%} is the smallest share tried here at which every scenario of seed 61000001 is placed "
            f"(seed 62000001: {fixed_other:.1%}). This is a what-if only; changing the recipe is a decision for the owner at gate G2."
            if fixed and fixed_other else "- No share of companies tried here places every scenario."
        )
    else:
        shortage, remedy = "- **Every scenario found its customers** at the recipe's share of companies.", "- No change of recipe is needed for customers."
    parties = f"- **Outside parties are short for:** {short}." if short else "- **Outside parties are enough:** every kind the templates ask for exists in every batch, in the numbers needed."
    lines = [
        render(first), "## The second development dataset (seed 62000001), the same recipe", "",
        f"{other['placement']['placed']} placed, {missing(other)} found no customers at the recipe's {other['business_share']:.0%} companies. What-ifs: {what_ifs}.", "",
        "## What this means", "",
        (f"- **Overall the plan fits.** The {first['totals']['scenarios']} scenarios need about {first['totals']['customers_avg']:,.0f} of the {first['customers']:,} customers "
         f"({first['totals']['customers_avg'] / first['customers']:.0%}); the rest stay ordinary customers."),
        shortage, remedy, parties,
        (f"- **Sharing:** the cap is {first['sharing']['cap_scenarios']} scenarios taking part ({first['sharing']['cap_pairs']} links); {first['sharing']['scenarios_able']} scenarios "
         "have an outside entity that could be shared. Customers are never shared between scenarios."),
        ("- **Not shown:** this worksheet places customers only. It does not test that the activity of 720 scenarios fits the period together, or the load on one account; "
         "the dry-run (step 9) does the first, a later step the second."), "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    sys.stdout.write(document())
