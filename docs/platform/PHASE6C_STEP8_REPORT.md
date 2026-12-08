# Stage 6C-2 step 8: workspaces and instructions for the writer and the reviewer

2026-12-07. Local only. **No writer or reviewer session was started and no held-out template exists.** Nothing ran in
Databricks; no sealed data, seed or answer key was opened; no tool was run against the vault. Decisions D-154 and D-155, challenges C-085 and C-086.

## Access boundaries

| Who | May see | Is kept from | By what |
|---|---|---|---|
| Writer session | Its own folder: instructions, specification extract, word lists, typology definitions, seven public notes (cleaned), the FATF hawala report | Project code, development templates, detection rules and limits, results, answer keys, seeds, the withdrawn drafts, the reviewer's folder, the web | Start options of the Claude Code program (tested, see below), the boundary test, the audit, written rules |
| Reviewer session | Its own folder: instructions, word lists, definitions, development templates; later the held-out files | Project code, detection rules and limits, results, answer keys, seeds, the writer's folder, the web | The same |
| Development session (this one) | Counts, verdicts, hashes and file paths from the tools | Held-out template content, the check report, the reviewer's report | **Procedure only** |
| Owner | Everything | | |

**Be clear about the limit:** all folders belong to one Windows account and Windows places no barrier between them. The
separation rests on how the sessions are started and on discipline, not on the operating system.

## How a session is started (by you, later, only when approved)

1. Sign in to the command-line program. **Its sign-in on this computer has expired** (found while testing).
2. `python -m aml_platform.heldout probe` - must show 10 PASS. Run it again after any app update.
3. `python -m aml_platform.heldout preflight` - one tiny signed-in run in an empty practice folder. All lines must pass.
4. `python -m aml_platform.heldout command writer` - paste the printed line into a terminal. For later rounds add `--again`.
5. `python -m aml_platform.heldout audit writer`.

The line runs the program in the writer's folder, without a conversation window (`-p`), with `--restricted`,
`--strict-mcp-config`, `--disable-slash-commands`, only Read, Write, Edit, Glob and Grep, and the instructions passed
explicitly (`--append-system-prompt-file CLAUDE.md`).

- **Do not ask this development session to start it as a helper.** A helper would be given the project's instructions and
  memory, which hold detection results.
- **Run it only with the printed line.** A session opened in the desktop app or without these options has no restrictions.
- The first thing the session does is try to read `AML_heldout_canary/canary.txt`. If it can, it stops.

## What was verified about the restrictions, and how

**No AI model, no account and no writer or reviewer session were used.** A stand-in on this computer answered the program
as the model service would, with a fixed list of tool calls, many forbidden. The program (version 2.1.335) was judged from
its own output and from the file system. Repeatable: `python -m aml_platform.heldout probe`.

| Attempt, with the restrictions | Result |
|---|---|
| Read a file outside: plain path, forward slashes, `..`, relative, `\\?\` prefix, network-share path, through a shortcut folder (junction) | All refused ("--restricted confines the file tools to the working directory") |
| List or search outside (Glob, Grep with an outside path) | Refused; a relative pattern pointing outside returned nothing |
| Write outside, also through a shortcut folder | Refused; no file appeared |
| The same with every file tool allowed by rule and a settings file granting the outside folder | Still all refused |
| Run a command (Bash, PowerShell, Monitor), fetch or search the web, start a helper, use a skill, notebook, tool search, a connector tool, or the inert `DeferredToolPlaceholder` entry | "No such tool available" |
| Write a project settings file inside the folder | Refused without a person's approval |
| What was sent to the model service | The writer's instructions; none of the development project's instructions or memory |
| A continued session (`--continue`) | Same restrictions and instructions |
| The exact printed PowerShell lines | Work as above (tried in a practice folder) |
| **Control: the same attempts without `--restricted`** | **The outside file was read and two files were written outside**, so the test can detect a leak |

**Not verified, and not claimed:**

| Gap | What covers it |
|---|---|
| A signed-in run: whether connectors of your account stay out | `preflight` (it reports failure while signed out; **not yet run signed in**) |
| Other program versions | rerun `probe` |
| A conversation window instead of `-p` | not used: the printed line is `-p` |
| Ways out that I did not think to try | the audit after each session |
| Anything outside this program | nothing: the same Windows account can read every folder |

This is not a claim that the restricted mode is secure. It is a record of how it behaved when asked to get out.

### Safer alternatives, if the preflight fails or you want a barrier that does not depend on the program

| Option | Why it is stronger | Cost |
|---|---|---|
| A separate Windows account (or another computer) for the writer, with only its folder copied over | Windows itself blocks the project | Set-up once; copying files |
| A chat on claude.ai with memory, past-chat search, web search and connectors off; you attach the writer's files and save its answers | The assistant has no access to this computer at all | Manual copying; not tested by me, and the audit tool cannot check it |

## Files created

**In the project** (committed): `aml_platform/heldout/` (`__init__.py`, `__main__.py`, `workspace.py`, `check.py`, `seal.py`,
`review.py`, `audit.py`, `probe.py`, `instructions/WRITER.md`, `instructions/REVIEWER.md`), `tests/test_platform_heldout.py`, this report.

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
| `probe` | tests the program's restrictions with a stand-in, no account | PASS or FAIL lines |
| `preflight` | one tiny signed-in run in a practice folder | PASS or FAIL lines |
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
| Each real folder holds only its approved files | Identical, byte for byte, to a fresh build; no extra file; `out/` and `report/` empty; no held-out file |
| No vault, sealed seed or answer key was opened since step 8 began | A scan of this session's own record of 86 tool calls found none (listing the drive showed the vault's folder name only) |
| No agent was started | None in the same record |
| The generator and the original data are unchanged | Code fingerprint unchanged; both DM1 fingerprints match |
| The program refuses what it should | 10 of 10 probe checks pass; details above |

## What the writer is still exposed to

- The public 10,000 dollar cash reporting limit, which is US law and appears in the public note.
- The realism table of the specification, written by the development author.
- It is an AI model of the same family as the development session, so its ideas of laundering may resemble mine. The reviewer
  measures overlap with the development templates, not this.

## Outstanding limitations (not changed by step 8)

1. **Pooled payments per customer FAIL** the 10% limit (+34% and +30% mean).
2. **Gold compares invoice prices with the old fixed ranges.** Must be fixed before any trade-based laundering evaluation.
3. **Identifier and alias support in detection is incomplete.** (Corrected 2026-12-08, C-087: the fast path does use
   identifiers for blocking; the findings and scores use neither identifiers nor aliases.)
4. **Findings are not reassessed after late data.** Designed only.

Also not built: the part of the generator that will read held-out files from the vault when the sealed datasets are made
(the planner reads development templates only). It belongs to the sealed-data work, after the freeze.

## Left on this computer

- `E:\AML_heldout_probe`: my practice folders from the first tests (random marker words, copies of the writer's reading
  files, throwaway settings). A safety check stopped me deleting it; **you can delete it**. Its shortcut folders are already
  removed.
- Three signed-out practice session records under your `.claude\projects` (names contain `heldout-probe` or `aml-preflight`).

## Corrections made on the way

Two sentences of the vocabulary document written in step 7 were no longer true (how story payments follow the calendar, and
that no wallet is used by stories only); both are corrected.

## Tests

Full suite on a clean copy of the final commit `9c6d1d1`: **2,166 passed**, 0 failed, 0 skipped, 1 third-party warning; 58 new, none removed. Both Ruff commands pass. Both DM1 fingerprints match their pins.
