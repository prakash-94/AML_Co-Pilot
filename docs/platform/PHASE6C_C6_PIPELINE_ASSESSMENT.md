# Gold and detection on c6 data, and reassessment after late data (stage 6C-2 step 7, part D)

Written 2026-12-07. An assessment, not a build: no Gold or detection code changed, and nothing was scored.

## What was tried

On the local stand-in, the small c6 dry run (10,000 payments) was loaded into Bronze and Silver under DM2, late release
included, and then:

| Step | Result |
|---|---|
| Gold calculations (the library build) | Ran, about 1 minute, all 18 tables filled (10,872 account-activity rows) |
| Gold job step (`gold2`, the Databricks wrapper) | **Refused**: it requires a record from the Silver job and the fixed row totals of the DM1 data |
| Detection slow path on that Gold | Ran: 113 findings, 319 evidence rows, 249 scores. **Not scored, so nothing is known about their quality** |
| Detection fast path | Not run |
| Whole development datasets (6,000 customers) | Not tried |

## What would be wrong or missing if c6 were scored today

| Gap | Effect |
|---|---|
| Gold compares invoice prices with the one fixed range per goods type (`silver.commodity`) | c6 invoices are priced from the monthly history, so in shock months ordinary invoices look wrong and some over-invoicing looks normal. **Must be fixed before any c6 trade score** |
| The slow path that makes findings and scores reads no identifier or alias, and nothing reads aliases or programmes. (Corrected 2026-12-08, C-087: the fast path does read identity and registration tokens for its blocks) | Sanctions stories that rest on an identifier or alias can only be found through names by the findings |
| The Gold job and checks hold DM1 row totals | c6 needs its own expected totals before a job run |
| The late-arrival flags are used by nothing | Detection delay cannot yet be measured |
| Unfinished stories are marked in the answer key | The scoring program must treat them apart; it does not yet |

## Late data: what happens today

Gold works from the day the bank **recorded** a payment (`recorded_date`), so a late payment counts from that day onwards and
never changes what an earlier day could know. `detection/processing.py` can list the payments recorded after a watermark and
label each LATE (up to 30 days) or BACKFILL (`find_late`, `classify`). **Nothing calls them in a pipeline, and no finding is
reassessed.** The finding contract has a `supersedes_result_id` field that no code fills.

## How reassessment should work (design, not implemented)

1. **Trigger.** After a load, `find_late` over the new records gives each late payment with its accounts, event date, recorded
   date and kind.
2. **Who is affected.** The holders of those accounts, then the customers their existing findings link to them (shared
   party, device, owner).
3. **What is recalculated.** For each affected subject, the windows that include the event date, from the event date up to the
   latest processed day, using everything recorded by now. A new Gold build is made; the old build is kept.
4. **Findings.** A changed result is a **new version** pointing at the one it replaces (`supersedes_result_id`); the old one is
   marked superseded, never deleted. Its reason says: reassessed because data recorded on a given date arrived late. A result
   that is no longer supported is retired only by the existing 14-day rule.
5. **Backfill.** Records older than 30 days are never dropped: they go to a backfill queue, a named date range is rebuilt into
   a new build, compared with the one it replaces, and promoted only when the comparison passes.
6. **People.** A superseded finding that a person has already acted on is flagged to that person. Nothing closes, opens or
   blocks anything by itself.
7. **Tests needed before claiming it.** Day-by-day processing equals one full build; a repeated day adds nothing; a late
   payment makes a superseding version; the old version is still readable; a backfill promotes only after reconciliation;
   rollback restores the earlier build.

The work belongs to stage 6C-5 (the incremental runner) in the roadmap. (Corrected 2026-12-08: this said 6C-8, which is the freeze.)
