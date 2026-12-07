"""Who may use which outside entity (D-150).

Three kinds of sharing between scenarios of different typologies are told apart:

- INTENTIONAL: planned in advance (see plan.py), recorded in the evaluation-only table `scenario_link`, at most 10%
  of scenarios;
- ORDINARY: a busy outside party that ordinary customers use too (utilities, payroll firms, shops, people);
- INCIDENTAL: anything else. It is prevented here: a specialised party, or a party made for a story, serves one
  typology only in its batch.

This module is the generator's side. The audit that measures what the finished data holds is in
`aml_platform/quality/sharing.py`.
"""

# Categories with few ordinary users each: sharing one would join two stories by something unusual.
SPECIALISED = frozenset({"IMPORT_EXPORT", "PROFESSIONAL_SERVICES", "REAL_ESTATE", "LUXURY_GOODS", "JEWELLERY", "VEHICLES", "ART"})


class Claims:
    """Which typology each claimed outside party of one batch belongs to."""

    def __init__(self):
        """Starts with nothing claimed."""
        self.owner: dict[str, str] = {}
        self.used: set[str] = set()  # parties any scenario of the batch has already used
        self.reserved: set[str] = set()  # entities of a planned link: no third scenario may take them

    def free(self, entity_id: str, typology: str) -> bool:
        """Input: an entity and a typology. Output: True when a story of that typology may use it."""
        return entity_id not in self.reserved and self.owner.get(entity_id, typology) == typology

    def take(self, entity_id: str, typology: str) -> None:
        """Claims an entity for a typology (the first claim stands)."""
        self.owner.setdefault(entity_id, typology)

    def take_pooled(self, entity_id: str, typology: str, category: str | None) -> None:
        """Claims a party chosen from the batch's pool when its kind is specialised; busy ordinary parties stay open."""
        self.used.add(entity_id)
        if category in SPECIALISED:
            self.take(entity_id, typology)
