"""Plants the scenarios of one batch and returns their answer-key rows."""

from aml_platform.generator.activity import GenerationError, Ledger
from aml_platform.generator.scenarios import assets, firms, flows
from aml_platform.generator.scenarios.base import Context, Slot, plan
from aml_platform.generator.seeded import stream

PATTERNS = {p.code: p for p in (*flows.PATTERNS, *firms.PATTERNS, *assets.PATTERNS)}
# Customers are handed out to the typologies with the fewest eligible customers first, so none runs out.
SELECTION_ORDER = (
    "SHELL_COMPANY",
    "TRADE_BASED",
    "CASH_INTENSIVE",
    "SANCTIONS_EVASION",
    "HAWALA",
    "MONEY_MULE",
    "LUXURY_ASSET",
    "REAL_ESTATE",
    "LAYERING",
    "CRYPTO_CYCLING",
    "FUNNEL_ACCOUNT",
    "STRUCTURING",
)


def plant(ledger: Ledger, slots: list[Slot]) -> dict[str, list[dict]]:
    """Input: a batch's ledger and its planned scenarios. Writes them and returns the three answer-key tables.

    A customer takes part in at most one scenario. Raises GenerationError when a typology has too few
    eligible customers in the batch.
    """
    cell = ledger.cell
    rng = stream(cell.cfg.seed, "selection", cell.batch)
    used: set[int] = set()
    chosen = []
    for typology in SELECTION_ORDER:
        mine = [s for s in slots if s.typology == typology]
        rng.shuffle(mine)  # so illicit scenarios never get first pick
        for slot in mine:
            pattern = PATTERNS[typology]
            pool = [
                c
                for c in cell.customers
                if c.index not in used and pattern.eligible(cell, c, slot.variant)
            ]
            need = pattern.people(slot.variant)
            if len(pool) < need:
                raise GenerationError(
                    f"batch {cell.batch}: not enough eligible customers for {typology} "
                    f"(need {need}, have {len(pool)})"
                )
            people = rng.sample(pool, need)
            used.update(c.index for c in people)
            chosen.append((slot, people))

    rows = {"scenario": [], "scenario_entity": [], "scenario_record": []}
    for slot, people in sorted(chosen, key=lambda item: item[0].number):
        context = Context(ledger, slot, people)
        ledger.scenario_id = context.id
        pattern = PATTERNS[slot.typology]
        (pattern.illicit if slot.illicit else pattern.lookalike)(context)
        ledger.scenario_id = None
        scenario, entities, records = context.answer_rows()
        rows["scenario"].append(scenario)
        rows["scenario_entity"].extend(entities)
        rows["scenario_record"].extend(
            {k: r[k] for k in ("scenario_id", "record_type", "record_id", "step_role")}
            for r in records
        )
    return rows


__all__ = ["PATTERNS", "plan", "plant"]
