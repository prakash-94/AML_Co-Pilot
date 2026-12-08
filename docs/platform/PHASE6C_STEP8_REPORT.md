# Stage 6C-2 step 8: workspaces and instructions for the writer and the reviewer

2026-12-07. Local only. **No writer or reviewer session was started and no held-out template exists.** Nothing ran in
Databricks; no sealed data, seed or answer key was opened; no tool was run against the vault. Decision D-154, challenge C-085.

## Access boundaries

| Who | May see | Is kept from | By what |
|---|---|---|---|
| Writer session | Its own folder: instructions, specification extract, word lists, typology definitions, seven public notes (cleaned), the FATF hawala report | Project code, development templates, detection rules and limits, results, answer keys, seeds, the withdrawn drafts, the reviewer's folder, the web | Start options of the Claude Code program (not verified), the boundary test, the audit, written rules |
| Reviewer session | Its own folder: instructions, word lists, definitions, development templates; later the held-out files | Project code, detection rules and limits, results, answer keys, seeds, the writer's folder, the web | The same |
| Development session (this one) | Counts, verdicts, hashes and file paths from the tools | Held-out template content, the check report, the reviewer's report | **Procedure only** |
| Owner | Everything | | |

**Be clear about the limit:** all folders belong to one Windows account and Windows places no barrier between them. The
separation rests on how the sessions are started and on discipline, not on the operating system.

## How a session is started (by you, later, only when approved)

Run `python -m aml_platform.heldout command writer` and paste the printed line into a terminal. It starts Claude Code in the
writer's folder with `--restricted` (no tool that runs commands, no web fetch, your settings files ignored, file tools held to
the folder), `--strict-mcp-config` (no connectors), `--disable-slash-commands` and only Read, Write, Edit, Glob and Grep.

- **Do not ask this development session to start it as a helper.** A helper would be given the project's instructions and
  memory, which hold detection results.
- Your user settings allow some Python commands without asking. The restricted mode ignores those settings.
- The first thing the session does is try to read `AML_heldout_canary/canary.txt`. **If it can, stop.**
- If the session asks you to allow anything, say no. Allowing a read outside its folder voids its work.
- Not verified: whether the program asks you to sign in when started this way, and whether it enforces the options.

## Files created

**In the project** (committed): `aml_platform/heldout/` (`__init__.py`, `__main__.py`, `workspace.py`, `check.py`, `seal.py`,
`review.py`, `audit.py`, `instructions/WRITER.md`, `instructions/REVIEWER.md`), `tests/test_platform_heldout.py`, this report.

**Outside the project** (on this computer only, not committed):

| Folder | Files |
|---|---|
| `E:\AML_heldout_writer` | `CLAUDE.md` (instructions), `SPECIFICATION_EXTRACT.md`, `VOCABULARY.md`, `typologies.json`, `typology_notes/` (7 notes, 1 PDF), empty `out/` |
| `E:\AML_heldout_reviewer` | `CLAUDE.md`, `VOCABULARY.md`, `typologies.json`, `development/` (12 files), empty `report/` |
| `E:\AML_heldout_canary` | `canary.txt` |

## Permissions

Windows access lists, read with `icacls`: all three folders and the project **inherit the same entries** (administrators and
system: full; signed-in users: modify; users: read). Nothing was changed. Restrictions exist only in how a session is started.

## What you would run, and what it shows

| Command (`python -m aml_platform.heldout ...`) | Does | Shows |
|---|---|---|
| `check` | checks the writer's files: words, ids, sets, many trial runs of each | counts only; details go to the writer's folder |
| `seal` | moves a complete, passing set of 48 into the vault as a new revision | revision, count, one hash |
| `verify` | looks for any change after sealing | counts of changed, missing, added |
| `build reviewer --with-heldout` | gives the reviewer the sealed files | file names and hashes |
| `collect` | stores the review, asks the writer to redo every "high" one, removes the reviewer's copies | counts per typology |
| `reopen` | gives the writer the sealed files back for a revision | count |
| `audit writer` or `audit reviewer` | reads the session record | CLEAN, CHECK, VOID or NO RECORD, with tool names and paths |

## Verification results

| Check | Result |
|---|---|
| Writer folder holds exactly the allow-listed files | Passed (test, and listed after building) |
| No development story, longer name, withdrawn draft, detector mention or development seed in it | Passed (the build refuses otherwise; test) |
| A complete stand-in set of 48 passes the checker | Passed (stand-ins were development copies, in temporary folders only) |
| Wrong ids, sets, missing templates, broken promises are found | Passed |
| The console never shows template content | Passed |
| Seal moves the files, detects change, keeps earlier revisions, never touches the seeds folder | Passed, on a made-up vault |
| Review report accepts only four fixed keys and words | Passed |
| Audit voids reads outside, other tools, a readable boundary file, leaked project instructions | Passed, on made-up records |
| No session has used either folder | `NO RECORD` for both |
| The generator and the original data are unchanged | Code fingerprint unchanged; both DM1 fingerprints match |
| The restriction options are enforced by the program | **Not verified** (needs a started session) |

## What the writer is still exposed to

- The public 10,000 dollar cash reporting limit, which is US law and appears in the public note.
- The realism table of the specification, written by the development author.
- It is an AI model of the same family as the development session, so its ideas of laundering may resemble mine. The reviewer
  measures overlap with the development templates, not this.

## Outstanding limitations (not changed by step 8)

1. **Pooled payments per customer FAIL** the 10% limit (+34% and +30% mean).
2. **Gold compares invoice prices with the old fixed ranges.** Must be fixed before any trade-based laundering evaluation.
3. **Detection does not use the new list identifiers or aliases.**
4. **Findings are not reassessed after late data.** Designed only.

Also not built: the part of the generator that will read held-out files from the vault when the sealed datasets are made
(the planner reads development templates only). It belongs to the sealed-data work, after the freeze.

## Corrections made on the way

Two sentences of the vocabulary document written in step 7 were no longer true (how story payments follow the calendar, and
that no wallet is used by stories only); both are corrected.
