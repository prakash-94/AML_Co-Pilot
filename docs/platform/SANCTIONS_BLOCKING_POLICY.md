# Sanctions blocking policy SBP-1 (synthetic data, project policy)

Date: 2026-12-06. Status: in force for this project's made-up data. It is the project's own documented policy; a real bank's policy comes from its compliance and legal teams and would be reviewed against the law before any real use. Nothing here is legal advice. Decision: D-143.

## In plain words

The machine may stop a payment automatically in only one situation: the party in the payment has the same official identifier as an entry on the list, and the entry was on the list on that day. A name is never enough, however close it looks.

## What may trigger an automatic block

All three must hold:
1. **An authoritative identifier of the list entry equals the same kind of identifier of the party.** The kinds are a national identity number (`NATIONAL_ID`) and a company registration number (`COMPANY_REGISTRATION`). Only keyed tokens are compared; the values are never read or stored. The list entry names the kind, and the party's identifier must be of that kind.
2. **The list entry was in force that day** (listed on or before it, and not taken off).
3. **The payment names the party** (as a customer, a holder of the account, or an outside party).

## What never triggers an automatic block

A name match of any kind: similar, partial, reordered, an alias, a spelling variant, or identical after cleaning. A shared country, address or company owner. A high score from any name comparison. A reviewer's opinion recorded in a note. These can raise a finding and a hold for review (see the design, section 7.4) and nothing more.

## Evidence and audit

Every automatic block records, for each authoritative match: the policy version (`SBP-1`), the list entry id, the party type and id, the kind of identifier, the payment id and the day. No name and no identifier value is written. The record is part of the decision and is kept with the audit trail. A block with no such record cannot be made: the fast path accepts only a `BlockList` built from `AuthoritativeMatch` records, which cannot be created without these parts.

## Reviewer decisions

A reviewer's decision that a match is real follows the compliance workflow of Phase 7: a person accepts, escalates or decides. It is a human action recorded in that workflow. It does not turn into an automatic block by itself. Until Phase 7 exists, no reviewer decision exists in this project.

## What happens to a name match that is not authoritative

| Situation | Treatment |
|---|---|
| Strong name match plus an independent signal (an owner link, money to the party, a high-risk country) | A finding and at most a hold for review |
| Possible name match | A review list; no finding, no action |
| Weak match | Not recorded as a finding |

## Change control

Changing this policy needs a decision entry, a new policy version, new regression tests and the owner's approval. The tests that enforce it are listed in D-143.

## Limits

The made-up data holds no identifiers until stage 6C step 6C-2 adds them, so until then no automatic block can happen from the list: that is the intended result. Wallet addresses are not payment parties in the fast path and are not blocked by it.
