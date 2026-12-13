# Test baseline for Stage 6C-2

Recorded 2026-12-06 (Stage 6C-2, step 0A; written into the repository in step 0B). This is the authoritative baseline that every later step is compared with. It is the **measured** result of one full run on a clean temporary copy of the baseline commit, not a figure carried over from an earlier run.

## The run

| Item | Value |
|---|---|
| Commit | `5b1440e598b69e7113469b222c23480590f4db46` (tag `gen-v0.1.0-pilot`) |
| Where | A clean temporary Git worktree of that commit; the working tree had no changes |
| Command | `.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider`, run from the worktree root |
| Started and ended (UTC) | 2026-12-06 20:47:11 to 21:15:25 |
| Result | **1,688 passed, 0 failed, 0 errors, 0 skipped, 1 warning** |
| Duration | 1,690.46 s (28 min 10 s) |
| Why longer than earlier runs (about 21 minutes) | Other checks (collection, Ruff, hashing) ran at the same time. This is the likely cause. It was not measured |
| Python, pytest, ruff | 3.11.9, 9.1.1, 0.16.8 |
| Libraries | pyarrow 23.0.1, numpy 2.4.6 |
| Ruff | `ruff check .` passed. `ruff check aml_copilot tests seed_high_risk_accounts.py` (the command CI uses) passed |

**The one warning** is a `DeprecationWarning` raised inside a third-party package (`starlette/testclient.py`, line 53): "The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead." It comes from the web test client, not from project code.

**Skipped tests:** none (the run used `-rs`, which would list every skip with its reason). **Failures and errors:** none.

## The test list

- `pytest --collect-only -q -p no:cacheprovider` collected **1,688** tests; all 1,688 ids are unique.
- The sorted list of ids is `TEST_BASELINE_IDS.txt` (lines starting `tests/` and containing `::`, sorted with `LC_ALL=C`, Unix line endings).
- sha256 of that file: `673c1cef81f44d00b274be91314acfd90c98b120b44a941bacecee12baf531a5`. The hash is of the file with Unix (LF) line endings. A Windows checkout may convert them to CRLF; compare after removing the carriage returns (`tr -d '\r' < docs/platform/TEST_BASELINE_IDS.txt | sha256sum`).
- The raw output of the run is kept on the author's computer outside the repository, because it contains a local path. Its sha256 is `01d099e7c82d6df5f5ce1edd67cb896c81b5655bd11319ee10b0cdac845dfb9a` (the run log) and `72af15c76ceed3759b704fb3556ffab599c132bddc338998a8707216c5ca7eb0` (the raw collection output). Both are also summarised in the message of the tag.

Earlier baselines recorded in `CLAUDE.md` (for example 1,688 passed in 20 min 45 s on commit `f8e57df`) were runs of the same code; this run replaces them as the authority.

## How each later step is compared with this baseline

1. Collect the ids: `.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cacheprovider > ids_raw.txt`.
2. Keep and sort the id lines: `grep -E "^tests/.*::" ids_raw.txt | LC_ALL=C sort > ids_now.txt` (Git Bash).
3. Tests removed since the baseline: `LC_ALL=C comm -23 docs/platform/TEST_BASELINE_IDS.txt ids_now.txt`. Tests added: `LC_ALL=C comm -13 docs/platform/TEST_BASELINE_IDS.txt ids_now.txt`.
4. Run the full suite with the same command as above and read the skipped list.

**What every step report must contain:** a table of collected, passed, skipped, failed and errors; the ids added and the ids removed (against this baseline and against the previous step); any skip that is new or whose reason changed; every pre-existing test file that was edited, with the reason; and, for each module changed, the tests that exercise it. A removed test needs a written reason in `DECISIONS.md`.

**A count is not proof of coverage.** The number of tests must never fall below 1,688, but the same number could hide a removed test replaced by a weaker one. That is why the id lists are compared, not only the totals. No line-coverage tool is installed in the project's environment, so line coverage is not measured.

## Step history

Each row is one full run on a clean temporary copy of the commit, with the command above.

| Step | Commit | Collected | Passed | Skipped | Failed or errors | Test ids added | Test ids removed | Duration |
|---|---|---|---|---|---|---|---|---|
| 0A (baseline) | `5b1440e` | 1,688 | 1,688 | 0 | 0 | | | 28 min 10 s (other checks ran at the same time) |
| 1 | `ad61d80` | 1,710 | 1,710 | 0 | 0 | 22, all in `tests/test_platform_versions.py` | 0 | 20 min 53 s |
| 2, first run | `cfa8358` | 1,742 | 1,741 | 0 | **1 failed** | 32 (`tests/test_platform_generator_versions.py`) | 0 | 26 min 3 s |
| 2, after the fix | `59a4f6d` | 1,742 | 1,742 | 0 | 0 | 32 (`tests/test_platform_generator_versions.py`) | 0 | 21 min 6 s |
| 3 | `b87e472` | 1,767 | 1,767 | 0 | 0 | 25 (`tests/test_platform_c6_contracts.py`) | 0 | 40 min 3 s |
| 4 | `59582ac` | 1,958 | 1,958 | 0 | 0 | 191 (`test_platform_c6_templates.py` 140, `test_platform_c6_vocabulary.py` 36, `test_platform_c6_capacity.py` 15) | 0 | 53 min 58 s |
| 5 | `90665ee` | 2,012 | 2,012 | 0 | 0 | 58 ids: 54 new tests and 4 renamed | 4 (renamed, listed below) | 55 min 3 s |
| 5, remediation, first run | `4583b47` | 2,031 | 2,030 | 0 | **1 failed** | 19 (`test_platform_c6_integration.py`) | 0 | 36 min 59 s |
| 5, remediation, after the fix | `e5ef4b2` | 2,031 | 2,031 | 0 | 0 | 19 (`test_platform_c6_integration.py`) | 0 | 26 min 4 s |
| 6 | `90d90d5` | 2,068 | 2,068 | 0 | 0 | 37 (`test_platform_c6_late.py` 35, `test_platform_c6_contracts.py` 2) | 0 | 27 min 47 s |
| 7 | `a6e2d82` | 2,108 | 2,108 | 0 | 0 | 40 (`test_platform_c6_step7.py`) | 0 | 63 min 34 s |
| 8, first commit | `dc4aca9` | 2,149 | 2,149 | 0 | 0 | 41 (`test_platform_heldout.py`) | 0 | 32 min 28 s (a second run shared the computer) |
| 8, final | `9c6d1d1` | 2,166 | 2,166 | 0 | 0 | 58 (`test_platform_heldout.py`) | 0 | 32 min 1 s (a second run shared the computer) |
| 9, first run | `41f12a7` | 2,178 | 2,177 | 0 | **1 failed** | 12 (`test_platform_dryrun.py`) | 0 | 30 min 9 s |
| 9, after the fix | `3e894f0` | 2,178 | 2,178 | 0 | 0 | 12 (`test_platform_dryrun.py`) | 0 | 30 min 21 s |
| 10 (documents only) | `f34dfbc` | 2,178 | 2,178 | 0 | 0 | 0 | 0 | 30 min 12 s |
| D-038 fix (older application) | `c2a7cf5` | 2,228 | 2,228 | 0 | 0 | 50 (`test_incomplete_search.py`) | 0 | 88 min 53 s (why so long was not measured) |
| 6C-3 (D-158) | `00c7b94` | 2,261 | 2,261 | 0 | 0 | 33 (`test_platform_rehearsal.py` 20, `test_platform_c6_acceptance.py` 13) | 0 | 54 min |
| C-090 fix (D-159) | `2e9498e` | 2,270 | 2,270 | 0 | 0 | 9 (3 in `test_platform_gold.py`, 6 in `test_platform_rehearsal.py`) | 0 | 32 min 27 s |
| 6C-4 pre-work and group 4a (D-160, D-161) | `507f543` | 2,331 | 2,331 | 0 | 0 | 61 (`test_platform_gold_f2.py` 37, `test_platform_gold_pricing.py` 7, `test_platform_gold.py` 3, `test_platform_rehearsal.py` 14) | 0 | 1 h 35 min 45 s (other work shared the computer) |
| 6C-4 index and steps S1, S2 (D-163 to D-165) | `4159606` | 2,549 | 2,549 | 0 | 0 | 218 ids against `507f543` (`test_platform_migration_registry.py` 166, `test_platform_gold_f2.py` 50, `test_platform_gold.py` 2) | 0 ids against `507f543` | 35 min 12 s |
| 6C-4 step S3 and the M003 rollback test (D-166) | `fbde5e2` | 2,657 | 2,657 | 0 | 0 | 108 ids against `4159606` (`test_platform_f2_lifecycle.py` 47, `test_platform_f2_migration.py` 30, `test_platform_f2_rollback.py` 21, `test_platform_rehearsal.py` 6, `test_platform_migration_registry.py` 3, `test_platform_gold_f2.py` 1) | 0 ids against `4159606` | 81 min 19 s elapsed, about 48 of them in computer sleep or standby (not active test time) |
| 6C-4 peer-group correction and M004 (D-167) | `0ebb0c7` | 2,710 | 2,710 | 0 | 0 | 53 ids against `192b98e` (`test_platform_f2_m004.py` 30, `test_platform_gold_f2.py` 23) | 0 ids against `192b98e` | 35 min 55 s |

**S1 and S2 details (2026-12-11).** One full run on a clean detached worktree of `4159606d1b428e1e5aa7f849d83c130eed3d1451`, with the main folder's `.venv` interpreter (packages not reinstalled) and the command above. Result: 2,549 passed, 0 failed, 0 skipped, 1 warning (the same third-party `starlette` / `anyio` deprecation), 2,112.40 s. `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed. Test ids compared with `507f543`: 218 added and none removed. These are ids, not 218 newly written test functions: a parametrized function gives several ids, and the 218 come from 75 new functions. Test ids compared with `TEST_BASELINE_IDS.txt` (1,688 ids): 861 added and none removed. Pre-existing test files edited: `test_platform_gold.py` (35 lines added, D-163), `test_platform_gold_f2.py` (D-164; one existing line, an import, changed) and `test_platform_migrations.py` (D-165; two assertion lines changed: applying again is now expected to be refused, and the expected history no longer holds a second `APPLIED`). File added: `test_platform_migration_registry.py`.

Earlier runs in the working copy (2,333 for D-163, 2,549 for S1 and S2) are separate from this result and have no row, because each row here is a clean copy.

**Step S3 (D-166), working-copy runs only (2026-12-11).** Not a clean copy and not the full suite, so no row. The agreed regression set is now 19 files (the 16, `test_platform_practice6c.py`, `test_platform_f2_migration.py` and `test_platform_f2_lifecycle.py`): 1,398 passed, 0 failed, 0 skipped, in 21 min 45 s; both Ruff commands passed. Against `9c63b77`, S3 adds 87 test ids and removes none: `test_platform_f2_lifecycle.py` 47 (new), `test_platform_f2_migration.py` 30 (new), `test_platform_rehearsal.py` 6, `test_platform_migration_registry.py` 3, `test_platform_gold_f2.py` 1. Pre-existing test files edited: `test_platform_gold_f2.py` (six assertions and their helper, because an abandoned build is now also `ROLLED_BACK`; its fixtures apply the migrations), `test_platform_migrations.py` (pinned to M001 and M002), `test_platform_migration_registry.py` and `test_platform_rehearsal.py` (additions). The untracked Spark tests (`tests/test_platform_spark_tables.py`, `tests_spark/`), part of the uncommitted Spark work, are also in the working copy; they are not among the 87 and were not run in the 19-file set.

**Step S3, full run as an uncommitted patch (2026-12-11 to 2026-12-12).** A detached worktree of `9c63b77` with the 12 S3 files copied in, using the main folder's `.venv`: 2,636 passed, 0 failed, 0 skipped, 1 third-party warning, 2,392.79 s; both Ruff commands passed. Against `9c63b77` (2,549 ids): 87 added, none removed. Against `TEST_BASELINE_IDS.txt`: 948 added, none removed. Not a clean copy of a commit, so no row.

**M003 rollback test (2026-12-12), working copy only.** New file `tests/test_platform_f2_rollback.py`: 21 passed. Seven-file subset (the new file, `f2_migration`, `f2_lifecycle`, `gold_f2`, `migrations`, `migration_registry`, `detection`): 480 passed (459 existing, 21 new), 0 failed, 0 skipped. Both Ruff commands passed. Practice data only. Not a clean copy and not the full suite, so no row.

**Full regression run before the commit: S3 and the M003 rollback test, uncommitted patch (2026-12-12).** Validation copy `E:\AML_s3rb_check`, a detached worktree of `9c63b77`, with the 12 S3 files and `tests/test_platform_f2_rollback.py` copied in, using the existing `E:\AML\.venv` (Python 3.11.9; packages not reinstalled): 2,657 passed, 0 failed, 0 skipped, 1 third-party Starlette deprecation warning, 2,159.03 s (35 min 59 s). `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed. After that run, comment and description text changed in `aml_platform/migrations/versions.py` and `tests/test_platform_f2_migration.py`; no implementation logic changed, based on the reviewed diffs. The 2,657 result remains an uncommitted-patch validation, not a clean committed-tree validation. Test ids: `9c63b77` 2,549, patch 2,657; 108 added (`f2_lifecycle` 47, `f2_migration` 30, `f2_rollback` 21, `rehearsal` 6, `migration_registry` 3, `gold_f2` 1), 0 removed. Against `TEST_BASELINE_IDS.txt` (1,688): 969 added, 0 removed. This is validation of an uncommitted patch, not a run of a clean committed tree, so it has no row. Not covered: datasets A and B, Databricks, a fresh environment, GitHub's automated checks, a secret scan. The documentation edits and the uncommitted Spark work (files, tests and decision text) were not in the copy. It does not accept group 4a or Phase 6C-4.

**Step S3, clean copy of the committed tree (2026-12-12).** One full run of commit `fbde5e29fe226e672e458fcf0dfdc6372659d56a` (tree `20cca258b20f1836c2f1968b4aebcd9685287114`) in `E:\AML_fbde5e2_check`, a local clone on `production-hardening` that was clean before and after, with the existing Windows `E:\AML\.venv` (Python 3.11.9; packages not reinstalled, so not a fresh installation). Command: `python -m pytest -q -rfEsxX` (not the exact command above: other report flags, and pytest's cache left on), with the variable `ANTHROPIC_BASE_URL` removed for the test process. Result: 2,657 passed, 0 failed, 0 skipped, 1 warning (the same third-party `starlette` / `anyio` deprecation), 4,879.78 s. That is elapsed time: Windows logged the computer in sleep or standby for about 48 of the 81 minutes, so it is not active test time and says nothing about speed. An earlier start was stopped at the owner's request after 491 tests and is not counted. `ruff check .` and `ruff check aml_copilot tests seed_high_risk_accounts.py` passed. Test ids: none added or removed against the 2,657 ids of the run before the commit; none of the 1,688 ids of `TEST_BASELINE_IDS.txt` missing (969 added); 108 added and none removed against `9c63b77`, whose code and tests are those of `4159606`. Gitleaks 8.30.1 with the project's `.gitleaks.toml` found nothing in the seven commits `7e931af` to `fbde5e2`, in the branch history (124 commits) or in the 403 committed files. Not covered: Databricks, datasets A and B, performance, a fresh installation, GitHub's automated checks. It does not accept gate G4a or stage 6C-4.

**Peer-group correction and M004, clean copy of the committed tree (2026-12-13).** One full run of commit `0ebb0c7226dc75c2e1de5be424afc496c71350fd` (tree `fb5c792930da3850034018c072444176588a9ffa`) in a new local clone with nothing copied into it, checked out at that commit, with no changed or untracked files before or after. It used the existing Windows `E:\AML\.venv` (Python 3.11.9; packages not reinstalled). Command: `python -m pytest -q -p no:cacheprovider` (the command above without `-rs`). Result: 2,710 passed, 0 failed, 0 skipped, 1 warning (the same third-party `starlette` / `anyio` deprecation), 2,155.21 s. `ruff check --no-cache .` and `ruff check --no-cache aml_copilot tests seed_high_risk_accounts.py` passed. Test ids against `192b98e` (2,657 ids, the code and tests of `fbde5e2`): 53 added, none removed; against `TEST_BASELINE_IDS.txt` (1,688): 1,022 added, none missing. Pre-existing test files edited: `test_platform_gold_f2.py`, `test_platform_f2_migration.py`, `test_platform_f2_rollback.py`, `test_platform_f2_lifecycle.py` and `test_platform_rehearsal.py` (D-167); file added: `test_platform_f2_m004.py`.

This is separate from the two runs of the same day's work before the commit, which validated an uncommitted change on clones of `192b98e` and have no row: 2,697 passed (2026-12-12, before the review fixes) and 2,710 passed (2026-12-12, after them). Before the commit, Gitleaks 8.30.1 with the project's `.gitleaks.toml` found nothing in the 23 files, the staged changes or the branch history up to `192b98e` (125 commits); the history was not scanned again with the new commit in it. Not covered: datasets A and B, Databricks, installation in a fresh environment and GitHub's automated checks. It does not accept gate G4a or stage 6C-4.

**Group 4a details.** The same one third-party warning. A collect-only comparison of the 2,331 ids against `TEST_BASELINE_IDS.txt` (1,688 ids): 643 ids added, none removed. Pre-existing test files edited, by adding tests only (no line removed): `test_platform_gold.py` (+42 lines) and `test_platform_rehearsal.py` (+136 lines). The run was on a clean copy of `507f543`; `ruff check .` and the project's own Ruff command were clean. The earlier run on `cf9a754` (before the last commit) gave 2,330 passed.

**Step 1 details.** The same one third-party warning as the baseline. No pre-existing test file was edited; two files were added (`tests/test_platform_versions.py`, and `tests/dm1_baseline.json`, the frozen DM1 structure the new tests read). Code changed: `aml_platform/model.py` and `docs/design/model_spec.py`; they are exercised by `tests/test_platform_versions.py`, `tests/test_data_model.py` (51 tests, unchanged and passing), `tests/test_platform_parts.py` (the pinned pilot and half fingerprints, unchanged and passing) and, through the default data model, the generator, quality, Bronze, Silver and Gold tests.

**Step 2 details.** The first run failed one test, `test_only_a_clean_known_commit_can_be_locked[]`, found only because the run was on a clean copy (C-072); the one-line fix to `generator/manifest.py` made it pass, and the whole suite was run again on a clean copy of the fix commit. The same one third-party warning as the baseline. Test files edited: `tests/test_platform_versions.py` (the step-1 guard `test_nothing_outside_the_model_reader_asks_for_dm2_yet` was narrowed to allow `generator/config.py`, same id; D-144); test file added: `tests/test_platform_generator_versions.py`. Code changed: `generator/config.py`, `batches.py`, `writer.py`, `scenarios/base.py`, `__main__.py` and the new `manifest.py`. The pinned pilot and half fingerprints (`tests/test_platform_parts.py`, identical to the baseline tag) and every earlier recipe's hashes passed unchanged.

**Step 3 details.** The same one third-party warning as the baseline. No pre-existing test file was edited; one file was added (`tests/test_platform_c6_contracts.py`). Code changed: `bronze/__init__.py`, `checks.py`, `contract.py`, `loader.py`, `release.py`, `tables.py` and `silver/__init__.py`, `checks.py`, `contract.py`, `load.py`, `rules.py`, `tables.py`, `transform.py`, `values.py`; they are exercised by the new tests, by every existing Bronze and Silver test (unchanged and passing) and, through the Silver contract, by the Gold tests. The run took longer than earlier ones (40 min 3 s against 21 min 6 s for step 2); the new tests build two small Bronze and Silver worlds. The cause was not measured.

**Step 4 details.** The same one third-party warning as the baseline. No pre-existing test file was edited; three files were added. Against the baseline the run has 270 test ids more and none fewer (the 79 of steps 1 to 3 and the 191 of step 4). Code added: the package `aml_platform/generator/c6/` (nothing else imports it, a test checks this); no existing code changed. The pinned pilot and half-size fingerprints and the DM1 hashes held (`tests/test_platform_parts.py`, `test_platform_versions.py`, `test_platform_generator_versions.py` passed unchanged). Both Ruff checks were clean. The test ids of the run were compared by line with `TEST_BASELINE_IDS.txt`.

**Step 5 details.** The same one third-party warning as the baseline. Against the baseline: 324 ids added, none removed. New tests (54): `test_platform_c6_integration.py` 51, `test_platform_c6_capacity.py` 2, `test_platform_c6_contracts.py` 1 (generated identifiers never reach Silver or the run records). Four tests of steps 2 to 4 asserted the placeholder state and were renamed with their new assertions:

| Old name | New name |
|---|---|
| `c6_contracts::test_bronze_loads_the_dm2_data_and_holds_the_new_columns_empty` | `test_bronze_loads_the_dm2_data_with_its_new_columns` |
| `c6_contracts::test_silver_holds_every_bronze_row_and_the_new_tables_are_empty` | `test_silver_holds_every_bronze_row_including_the_alias_rows` |
| `c6_templates::test_no_landing_bronze_silver_gold_detection_or_quality_code_imports_the_templates` | `test_no_bronze_silver_gold_detection_or_cloud_code_imports_the_templates` |
| `generator_versions::test_the_default_profile_writes_no_dm2_column_or_table_and_c6_writes_them_empty` | `test_the_default_profile_writes_no_dm2_column_or_table_and_c6_fills_the_ones_built_so_far` |

Other assertions that changed in pre-existing tests: the capacity test's "companies are few" bound went from under a tenth to under a sixth of individuals (companies are now 12.5%), and its 5% shortage is now a what-if; the c6 recipes test names exactly which settings differ instead of "only name, seed and profile"; the DM2 guard allows four named files; the contract tests expect the new fields filled; the template tests choose start days as the generator does, on the c6 dry-run settings. The pinned pilot and half-size fingerprints, the DM1 recipe hashes and the DM1 view hash are unchanged. Both Ruff checks were clean.

**Step 5 remediation details.** The same one third-party warning. Against the baseline: 343 ids added, none removed. The first run failed `test_nothing_outside_the_model_reader_asks_for_dm2_yet`: scoping the c6 invoice rule had made `quality/checks.py` name DM2, and that test file had not been rerun before the commit (C-079). The test's list of allowed files now includes the checker, and it gained an assertion that Bronze, Silver, Gold, detection and cloud code never name DM2; no code changed. Pre-existing test files edited: `test_platform_versions.py`, `test_platform_c6_integration.py`. The pinned pilot and half-size fingerprints, DM1 recipe hashes and DM1 view hash are unchanged; the half-size set was also made again and matched. Both Ruff checks were clean.

**Step 6 details.** The same one third-party warning. Against the baseline: 380 ids added, none removed. One pre-existing assertion changed: the answer key's late flags are now filled for c6 payments (`test_platform_generator_versions.py`). Pre-existing test files edited: that one and `test_platform_c6_contracts.py`. The pinned pilot and half-size fingerprints, DM1 recipe hashes and DM1 view hash are unchanged. Both Ruff checks were clean.

**Step 7 details.** The same one third-party warning. Against the baseline: 420 ids added, none removed. Pre-existing test files edited: `test_platform_c6_contracts.py` (the price history now has rows; its fixtures use 5,000 payments), `test_platform_c6_integration.py` (unfinished stories are checked separately from "every story fits inside the year"), `test_platform_generator_versions.py` (price history filled; the dry run has 10,000 payments) and `test_platform_versions.py` (one more answer-key column). Why this run took 63 minutes against about 28 before was not measured.

**Step 8 details.** The same one third-party warning. Against the baseline: 478 ids added, none removed. No pre-existing test file was edited.

**D-038 details.** The same one third-party warning. Against the baseline: 540 ids added, none removed. No pre-existing test file was edited. A full run on the first commit of the fix (`e1335b2`, 2,227 tests) was stopped on purpose, unfinished, when a missing test was found. Before that: the new test file first failed five Ruff rules; a browser check found the side-by-side view saying "none" (C-089); and removing the eight safety guards one at a time showed that one had no test, which was then added. Both Ruff checks were clean.

**Step 9 details.** The same one third-party warning. Against the baseline: 490 ids added, none removed. The first run failed `test_every_platform_function_is_documented` (one small class without a description); only the new and the DM2 guard tests had been run before committing. One pre-existing test file was edited: `test_platform_versions.py` now lists the practice run among the files that may name DM2.
