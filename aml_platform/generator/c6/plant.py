"""Writes one batch's c6 scenarios into its ledger and returns their answer-key rows (D-150).

The scenario's template id, signature and links go only into the answer key (`scenario_template`, `scenario_link`).
"""

from aml_platform.generator.activity import GenerationError, Ledger
from aml_platform.generator.c6 import interpreter, signature
from aml_platform.generator.c6.plan import plan_part, templates
from aml_platform.generator.c6.sharing import Claims
from aml_platform.generator.scenarios.base import Context, Slot
from aml_platform.generator.seeded import opaque_id

ENTITY_ID = {"COUNTERPARTY": "counterparty_id", "BUSINESS": "business_id", "WALLET": "wallet_id", "DEVICE": "device_id"}


def plant(ledger: Ledger, part: int) -> tuple[dict[str, list[dict]], list[dict]]:
    """Input: a batch's ledger and its part number. Writes the batch's scenarios.

    Output: (the answer-key tables, the alias rows of its list entries). Raises GenerationError when a scenario does not
    produce what its template promises: nothing half-made is kept.
    """
    cell, cfg = ledger.cell, ledger.cfg
    placed, links = plan_part(cfg, part)
    first = cell.customers[0].index
    claims = Claims()
    rows = {"scenario": [], "scenario_entity": [], "scenario_record": [], "scenario_template": [], "scenario_link": []}
    aliases: list[dict] = []
    made: dict[int, dict] = {}  # scenario number -> its shareable entities by actor
    for scenario in placed[cell.batch]:
        item = scenario.item
        template = templates()[(item.typology, item.template)]
        people = [cell.customers[index - first] for index in scenario.people]
        context = Context(ledger, Slot(item.number, item.typology, item.illicit, "A", item.difficulty), people)
        context.start = scenario.start  # chosen when the story was placed, to fit its length and its accounts
        context.unfinished = item.unfinished
        bound = {k.second_actor: made[k.first][k.first_actor] for k in links[cell.batch] if k.second == item.number}
        ledger.scenario_id = context.id
        offered = frozenset(k.first_actor for k in links[cell.batch] if k.first == item.number)
        out = interpreter.run(context, template, claims, bound, offered)
        ledger.scenario_id = None
        # a story cut off by the end of the data cannot keep promises about its whole length
        problems = [] if item.unfinished else interpreter.check(out, template["expect"])
        if problems:
            raise GenerationError(f"batch {cell.batch}: {item.typology} {item.template} broke its promise: {'; '.join(problems)}")
        made[item.number] = out.shared
        aliases.extend(out.aliases)
        row, entities, records = context.answer_rows()
        rows["scenario"].append(row)
        rows["scenario_entity"].extend(entities)
        rows["scenario_record"].extend({k: r[k] for k in ("scenario_id", "record_type", "record_id", "step_role")} for r in records)
        rows["scenario_template"].append(signature.row(context.id, template, item.unfinished))
    ids = {s.item.number: opaque_id(cfg.seed, "SCN", s.item.number) for s in placed[cell.batch]}
    for link in links[cell.batch]:
        entity = made[link.first][link.first_actor]
        rows["scenario_link"].append({
            "link_id": opaque_id(cfg.seed, "LNK", link.first, link.second),
            "scenario_id": ids[link.first],
            "linked_scenario_id": ids[link.second],
            "link_entity_type": link.entity_type,
            "link_entity_id": getattr(entity, ENTITY_ID[link.entity_type]),
        })
    return rows, aliases
