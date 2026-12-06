"""Who may be blocked automatically: only a party with an authoritative identifier match (D-143).

The sanctions blocking policy (docs/platform/SANCTIONS_BLOCKING_POLICY.md, version SBP-1) says:
- an automatic block needs an authoritative identifier match: an identifier of the listed entry (a
  national identity number, a company registration number) equals the identifier of the party in a
  payment, on a day the entry was on the list;
- a name match of any kind, however close (similar, partial, reordered, an alias, even identical
  after cleaning), NEVER authorises a block. It can raise a finding and a hold for review;
- a reviewer's decision follows the compliance workflow (Phase 7). It is a human action, not an
  automatic block.

The fast path accepts only a `BlockList`, and a `BlockList` can only be built from
`AuthoritativeMatch` records, which cannot be made without an identifier type and what was compared.
So a similarity score cannot reach the blocking code: the type refuses it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

POLICY_VERSION = "SBP-1"
# The kinds of identifier that count as authoritative. A name is not on this list and never will be.
IDENTIFIER_TYPES = ("NATIONAL_ID", "COMPANY_REGISTRATION")


@dataclass(frozen=True)
class AuthoritativeMatch:
    """An identifier of a list entry that equals the identifier of a party in payments.

    No identifier value and no name is kept: only the kind and the ids that make the match
    auditable. `party_id` is the id as it appears in payments (a customer or an outside party).
    """

    entry_id: str
    party_type: str
    party_id: str
    identifier_type: str
    in_force_from: date | None = None
    in_force_to: date | None = None  # the day the entry came off the list; empty while still listed

    def __post_init__(self) -> None:
        """Raises ValueError when the match is not a real identifier match."""
        if self.identifier_type not in IDENTIFIER_TYPES:
            raise ValueError(f"{self.identifier_type!r} is not an authoritative identifier type")
        if self.party_type not in ("CUSTOMER", "COUNTERPARTY"):
            raise ValueError(f"{self.party_type!r} cannot be a party in a payment")
        if not (self.entry_id and self.party_id):
            raise ValueError("an authoritative match names the list entry and the party")

    def in_force_on(self, day: date) -> bool:
        """Input: a day. Output: whether the list entry was on the list that day."""
        return (self.in_force_from is None or self.in_force_from <= day) and (
            self.in_force_to is None or day < self.in_force_to
        )


class BlockList:
    """The only authority the fast path takes to block a payment (SBP-1)."""

    def __init__(self, matches: Iterable[AuthoritativeMatch] = ()):
        """Input: authoritative matches. Raises TypeError for anything else, such as a set of ids or
        scores, so that a similarity result cannot be handed over by mistake.
        """
        found = tuple(matches)
        for one in found:
            if not isinstance(one, AuthoritativeMatch):
                raise TypeError("a block list is built only from authoritative identifier matches")
        self.matches = found

    def __len__(self) -> int:
        """Output: how many authoritative matches the list holds."""
        return len(self.matches)

    def find(self, parties: Iterable[str], day: date) -> list[AuthoritativeMatch]:
        """Input: the party ids of a payment and its day. Output: the matches in force that day."""
        wanted = set(parties)
        return [m for m in self.matches if m.party_id in wanted and m.in_force_on(day)]
