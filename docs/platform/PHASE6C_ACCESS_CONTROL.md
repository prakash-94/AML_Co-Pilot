# Stage 6C: who may see what, and how it is kept apart

Created 2026-12-06 (Stage 6C-2, step 0B). Approved in design by the owner (D-140, D-145). **Nothing in the held-out procedure has been carried out yet:** no writer or reviewer session has been started and no held-out template exists. Step 8 (2026-12-07, D-154) built the folders, instructions and tools; see "Step 8 as built" below, which governs where it differs from the plan.

## The most important sentence

This environment cannot restrict file access at the operating-system level. Every agent and every program runs as the same user on the same computer and can open any file. **The separation described here is procedural separation, not technical isolation.** Where something is enforced by code, the table below says so and says whether that code exists today or is only planned.

## What is being kept apart, and why

Stage 6C wants a test of whether detection still works on ways of laundering it was not built against. For that, the **held-out templates** (templates 5 and 6 and look-alike families 6 and 7) must be written by someone who has not seen the detection rules, the thresholds, the development templates or the answer keys, and the development author (the session that builds the detection) must not read them until the final evaluation. The sealed seeds and the sealed answer keys are kept from development for the same reason.

## Step 8 as built (2026-12-07, D-154)

| Item | As built |
|---|---|
| Folders | `AML_heldout_writer` and `AML_heldout_reviewer`, next to the project, never inside it; `AML_heldout_canary/canary.txt` is the boundary-test file |
| How a session is started | By the **owner**, in a terminal, after `probe` and `preflight` pass, with the line printed by `python -m aml_platform.heldout command writer` (or `reviewer`), which runs without a conversation window (`-p`). **Never as a helper started from the development session:** such a helper would be given the project's instructions and memory, which hold results |
| Restrictions on the session | The program's `--restricted` mode (no tool that runs commands, no web fetch, user and project settings ignored, file tools confined to the folder, bypass refused), `--strict-mcp-config` (no connectors), `--disable-slash-commands`, and only the tools Read, Write, Edit, Glob and Grep |
| How sure we are of those restrictions | Tested on version 2.1.335 with a stand-in for the model service (no AI, no account): every attempt to get out was refused, and the same attempts without the restriction got out (D-155). **Not tested signed in** (account connectors): `preflight` does that. Each session also tries to read the boundary-test file first |
| Windows permissions | The same account owns every folder and the project; Windows places **no** barrier between them. Nothing here is operating-system isolation |
| Writer's reading material | An allow-list of 12 files: its instructions, an extract of the specification, the word lists, the typology definitions, seven public typology notes **with the project's detector sections, detector names and one limit range removed**, and the FATF hawala report. The build fails if any file holds a development template's story or longer name, a withdrawn draft, a detector mention or a development seed |
| What the writer still sees | The public 10,000 dollar cash reporting limit (US law), and the realism table of the specification, which the development author wrote |
| Reviewer's reading material | Its instructions, the word lists, the definitions and the development templates; after sealing, the held-out files and a word-by-word comparison |
| Who runs the tools | The sessions cannot run anything. The owner (or, when asked, the development session) runs `check`, `seal`, `verify`, `reopen`, `collect` and `audit`. They print counts, verdicts, hashes and file paths, never template content; details go into files in the writer's folder |
| Left to procedure | The development session runs on the same account and **could** open the held-out files, the check report or the reviewer's folder. It does not. The owner can read everything |

## Withdrawn drafts

`PHASE6C_DATASET_SPEC.md` contained one-line drafts of templates 5 and 6 and families 6 and 7 for all 12 typologies, written by the development author before the independent-writer decision. They are **not held-out templates**: the development author wrote and knows them, and the repository is public. They are marked WITHDRAWN in the specification (original text kept as history), they are never generated, and they are never given to the independent writer. They are **replaced by independently authored templates** that the writer agent will produce. The same applies to development templates 1 to 4, which are also in the public specification: the writer's workspace excludes them, but that exclusion is procedural.

## Roles

| Role | May see | Must not see |
|---|---|---|
| **Owner** | Everything | |
| **Development author** (the main Claude Code session that builds the generator, the rules and the evaluation) | The specification, development templates, development data and answer keys of development datasets (via the diagnosis program only), detection code. From the held-out work: counts and pass or fail only | Held-out template content until the final evaluation. Sealed seeds, sealed answer keys. Reviewer findings about specific held-out templates |
| **Writer agent** (a separate agent session; not started) | An extract of the specification **without** development templates 1 to 4 and without the withdrawn rows, the public typology notes in `typology_docs/`, the list of eight laundering shapes of the public AMLworld paper, the template vocabulary, the validator | Detection code, rules, thresholds, development results, development templates, answer keys, sealed seeds, the withdrawn drafts |
| **Reviewer agent** (a separate agent session of the same kind, not the writer; not started) | The development template files and the held-out template files, to judge overlap | Detection code, rules, thresholds, development results, answer keys, sealed seeds. It must not reveal held-out templates or answer keys to the development author |

## What is technically enforced and what is procedural

| Control | Kind | Exists today? |
|---|---|---|
| Detection code cannot read the answer key; a test enforces it (D-045) | Technical (code and test) | **Yes** |
| The scoring program refuses to score a sealed dataset unless a freeze manifest was committed and pushed first | Technical (code) | **Yes** |
| The diagnosis program refuses every dataset except the development ones | Technical (code and test) | **Yes** |
| Sealed seeds are drawn at random into a vault folder outside the repository; only SHA-256 commitments are published; the vault tool prints no seed (tests) | Technical for printing, publishing and the tool; **procedural** for access to the file itself | **Yes** |
| The template validator accepts only the template vocabulary; the person running it sees counts, and the details are written for the writer | Technical (code and tests) | **Yes** (steps 4 and 8) |
| The scenario signature and template metadata exist only in the answer-key tables, never in landing, Bronze, Silver, Gold or detection inputs; tests check column lists, table read lists and exact values | Technical (code and tests) | **Yes** (steps 1, 4 and 7) |
| The writer's and the reviewer's workspaces are built by a script that copies only an allow-list of files and prints the file list and hash; a test checks that the allow-list excludes the development templates, the withdrawn rows, rules, answer keys and the vault | Technical for what the script copies | **Yes** (step 8) |
| The seal script hashes each template file and records a manifest; any later change is detected | Technical (detects change, does not prevent reading) | **Yes** (step 8); nothing sealed yet |
| An audit script reads the stored tool-call record of each agent and prints only the paths touched outside its allowed folders | Technical for the check; it sees only what the stored record holds (confirmed: each tool call with its inputs and whether it failed) | **Yes** (step 8) |
| The session has no tool that runs commands or reaches the web or a connector, and its file tools stay in its folder | Technical **inside the Claude Code program**, by its start options; not by Windows | **Yes** (step 8), tested with a stand-in; signed-in behaviour not yet tested |
| Agents follow written instructions | **Procedural only** | **Yes** (step 8) |
| The development author does not open held-out templates, the vault, sealed seeds or sealed answer keys | **Procedural only** | In force now |
| The reviewer does not disclose held-out content to the development author; only overlap counts reach the development author | **Procedural only** | Planned |
| A program run under this Windows account can read any file on this computer | **Not enforced** | Not possible here |

## The procedure (planned)

1. **Step 8 (done)** built the seal, review and audit tools, the writer's and the reviewer's instructions and folders. No session was started. The owner reviews the instructions first.
2. **The writer** is started only after the owner agrees. It writes templates 5 and 6 and families 6 and 7 for the 12 typologies as data files in the vocabulary. It prints no content to the development author.
3. **Seal.** The files go to the vault folder (`AML_vault`, outside the repository). The seal script records a manifest. Only the manifest hash is committed.
4. **The reviewer** is started in a separate session. It compares the held-out files with the development templates and writes a fixed-format report to the vault. The development author receives only counts per typology (none, partial or high overlap). A revision request to the writer names only the template id and the axis (shape, speed, number of accounts, how it hides), never the development template.
5. **Revisions** are re-sealed and the history of hashes is kept.
6. **Audit.** After each agent finishes, the audit script lists any path outside its allowed folders. Any hit voids that agent's output, and a new agent session redoes the work. The result is reported to the owner.
7. **Use.** The held-out files are loaded only when the sealed datasets are generated, after the freeze manifest is committed and pushed. Results for seen and unseen templates are reported separately.
8. The overlap of held-out and development templates is judged by the reviewer, not by the development author.

## Limits that stay

- Separation is procedural. An agent or the development author could break it without any program stopping them. The audit can only show what an agent's stored tool-call record shows.
- The development author wrote the specification, the development templates and (later) the detection rules, and it also wrote the data checker. Independence of the held-out templates is therefore limited to the content of those templates, and the same author still wrote the data and the rules for everything else (an existing, stated limitation).
- Held-out and sealed work is judged on made-up data. A held-out template that happens to resemble a development one is reported as overlap, not hidden.
- The evaluation sets used so far are not fresh: A and B are development sets, C and D were used up by the earlier sealed scoring, and E and F were scored once for the three original patterns (D3). None of A to F may be reused as fresh sealed data for stage 6C.
