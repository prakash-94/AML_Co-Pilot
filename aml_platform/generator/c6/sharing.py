"""Who may use which outside entity (D-150).

Three kinds of sharing between scenarios of different typologies are told apart:

- INTENTIONAL: planned in advance (see plan.py), recorded in the evaluation-only table `scenario_link`, at most 10%
  of scenarios;
- ORDINARY: a busy outside party that ordinary customers use too (utilities, payroll firms, shops, people);
- INCIDENTAL: anything else. It is prevented here: a specialised party, or a party made for a story, serves one
  typology only in its batch, and customers connected by family or business ties (see `relatives`) never play stories of
  different typologies (D-151).

This module is the generator's side. The audit that measures what the finished data holds is in
`aml_platform/quality/sharing.py`.
"""

def direct_ties(cell) -> list[set[int]]:
    """Input: a batch's people. Output: the sets of customer positions that one tie joins.

    A tie is a shared phone or computer, a shared network address, a shared account (joint or authorised holder), a shared
    street address, a shared owner or parent company, or one customer owning another's company. These belong to the bank's
    population and exist before any story; nothing here removes them.
    """
    position = {c.customer_id: c.index for c in cell.customers}
    company = {c.business.business_id: c.index for c in cell.customers if c.business}
    groups: dict[tuple, set[int]] = {}
    join = lambda key, *members: groups.setdefault(key, set()).update(members)
    for customer in cell.customers:
        join(("address", customer.address), customer.index)
        for device in customer.devices:
            join(("device", device.device_id), customer.index)
        for ip in customer.ips:
            join(("network", ip.ip_id), customer.index)
    for holder in cell.holders:
        if holder["customer_id"] in position:
            join(("account", holder["account_id"]), position[holder["customer_id"]])
    for link in cell.ownership:
        owned = company.get(link["business_id"])
        if owned is None:
            continue
        if link["owner_customer_id"] in position:
            join(("owner", link["owner_customer_id"]), owned, position[link["owner_customer_id"]])
        parent = link["owner_business_id"]
        if parent:
            join(("parent", parent), owned, *([company[parent]] if parent in company else []))
    return [members for members in groups.values() if len(members) > 1]


def connected(ties: list[set]) -> list[set]:
    """Input: sets of things that are tied together. Output: the groups they form when ties are followed in a chain."""
    root: dict = {}

    def find(x):
        """Output: the representative of x's group (shortening the path on the way)."""
        root.setdefault(x, x)
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x

    for members in ties:
        first, *others = sorted(members)
        for other in others:
            root[find(other)] = find(first)
    groups: dict = {}
    for member in list(root):
        groups.setdefault(find(member), set()).add(member)
    return [g for g in groups.values() if len(g) > 1]


def relatives(cell) -> dict[int, set[int]]:
    """Input: a batch's people. Output: customer position -> every other customer connected to them by a chain of ties."""
    return {member: group - {member} for group in connected(direct_ties(cell)) for member in group}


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
