# Generator and data-model versions

Created 2026-12-06 (Stage 6C-2, step 0B). This is the register of which generator and which data model made which data, so that the original pilot can always be reproduced and no version is overwritten by accident. Values below were measured in step 0A on a clean copy of the baseline commit; the same values are in the message of the Git tag, which cannot be changed.

## In plain words

The data maker (the "generator") and the written design of its tables (the "data model") are now versioned. The first version, `0.1.0` with data model `DM1`, made the pilot and the datasets used so far. It is frozen: a Git tag marks the exact code, and fixed fingerprints (short codes that change if even one data value changes) prove that later work did not alter what it produces. Stage 6C adds a second version beside it. It never replaces the first.

## The register

| Version | Data model | Profile | Status | Marked by |
|---|---|---|---|---|
| `0.1.0` | `DM1` | default (called `v1` in the plan) | **Built, frozen.** Made the pilot, the half-size set and the "normal" datasets | Git tag `gen-v0.1.0-pilot` (annotated), commit `5b1440e598b69e7113469b222c23480590f4db46` |
| `0.2.0` | `DM2` | `c6` | **Profile, recipes, manifest and lock built (step 2).** The profile's data are, for now, the existing scenarios plus EMPTY DM2 fields; the DM2 content itself (templates, identifiers, price history, late arrival) arrives in steps 4 to 6. Will make the 6C development datasets `c6_a` and `c6_b` and the sealed datasets `6C-C` and `6C-D` | No tag yet |

## Baseline of version 0.1.0 / DM1 (measured in step 0A)

| Item | Value |
|---|---|
| Commit | `5b1440e598b69e7113469b222c23480590f4db46` on `production-hardening` |
| Tag | `gen-v0.1.0-pilot` (annotated). It points at that commit. It is never moved or deleted; a correction gets a new tag name |
| `GENERATOR_VERSION` | `0.1.0` |
| The generator, `aml_platform/model.py` and `docs/design/model_spec.py` | Identical to commit `74b1231`, the last commit that touched them |
| Generator code fingerprint (`code_fingerprint()`) | `57dd3d3444157ba5` |
| Pilot dataset fingerprint (`PILOT_FINGERPRINT`, `tests/test_platform_parts.py`) | `bd91b055ffd131c75b76633ba6fa965f92d065e08c45e8c15b726babb8c61844` |
| Half-size dataset fingerprint (`HALF_FINGERPRINT`, same file) | `c8379cde4ab99e9a70330ce4d0a0b7d60c963792e4ea8063a1876a5c61ef346e` |
| DM1 view hash | `c5eec6629b04b30f4fc11e1640a9b5df8558c537aa49bdee1ac7dd1fa72b9ef9` |
| DM1 full-model hash | `0e65e1aef18f081ad22d40037c2fe0122a2d29d02716cdfdb63e29a7073eb843` |
| Environment | Python 3.11.9, pytest 9.1.1, ruff 0.16.8, pyarrow 23.0.1, numpy 2.4.6 |
| Full test suite at this commit | 1,688 passed, 0 failed, 0 skipped (see `TEST_BASELINE.md`) |

The "normal" recipe's dataset fingerprint is **not** pinned by a test. Only the pilot and the half-size set are. The existing local datasets A to F were made by this version of the generator; their folders are not part of the repository.

### How to recompute the DM1 view hash and the full-model hash

Copy this script into the repository root, run it with the project's Python (`.venv\Scripts\python.exe`), then delete it. Run it on the tagged commit; on any later commit the DM1 view hash must be the same (step 1 pins it in a test).

```python
import hashlib, json
from aml_platform import model

view = {
    "tables": model.tables(),
    "feed_columns": model.feed_columns(),
    "answer_columns": {t: model.answer_columns(t) for t in model.ANSWER_TABLES},
}
text = json.dumps(view, sort_keys=True, separators=(",", ":"), default=str)
print("dm1_view_sha256", hashlib.sha256(text.encode("utf-8")).hexdigest())
full = json.dumps(model.model(), sort_keys=True, separators=(",", ":"), default=str)
print("dm1_full_model_sha256", hashlib.sha256(full.encode("utf-8")).hexdigest())
```

## How to reproduce version 0.1.0

Either of these:

1. Make the pilot again with the current code: `.venv\Scripts\python.exe -m aml_platform.generator run --out <a new, empty folder> --recipe pilot`. The dataset fingerprint printed at the end must equal the pilot fingerprint above. Use a new folder every time.
2. Check out the tag (`git checkout gen-v0.1.0-pilot`, which gives a detached view of the old code), then run the same command with the same Python version (3.11). Return to the branch afterwards (`git checkout production-hardening`).

The run records the Python major and minor version in its identity, so a different Python version cannot resume an old folder.

## Rules that keep version 0.1.0 safe

1. The pinned pilot and half-size fingerprints change only with a decision recorded in `DECISIONS.md` (an existing rule, D-074 and D-075).
2. The default profile keeps writing `generator_version` `0.1.0` into the planted-scenario rows of the answer key. Those rows are part of what the fingerprint covers, so raising the global version number would silently change the pilot fingerprint (C-071). Only the `c6` profile reports `0.2.0`.
3. New settings fields are left out of the saved settings while they hold their default values, so the old configuration hashes do not change.
4. The data model keeps a DM1 view. DM2 adds nullable columns and new tables; it removes, renames or retypes nothing in DM1. The DM1 view hash above and every DM1 table's column list are pinned by a test (step 1).
5. A dataset is made only into a new, empty folder. The generator refuses a folder made by other code or settings. A finished dataset can be **locked** (`python -m aml_platform.generator lock --out <folder>`): its manifest and a lock file are written, and from then on the dataset is read-only. The generator will not write to it, resume it, add a part to it or repair it, whatever the settings, and the verify command (`... verify --out <folder>`, read-only) reports a changed code identity, changed settings, a missing file, a modified checksum, an unlisted file, a changed manifest or a changed run identity. A dataset is locked only from a clean, known commit.
6. The tag is never moved or deleted without the owner's permission.

## Recipes and their hashes (measured in step 2)

The four original recipes keep their saved settings and hashes exactly; `profile` is left out of the saved settings while it is the default (`v1`).

| Recipe | Profile | Data model | Reports | Configuration hash |
|---|---|---|---|---|
| `pilot` | v1 | DM1 | 0.1.0 | `78035eab9cc2085a` (unchanged) |
| `half` | v1 | DM1 | 0.1.0 | `bb35f77e7a7cb884` (unchanged) |
| `normal` | v1 | DM1 | 0.1.0 | `c075ff236f940477` (unchanged) |
| `normal-half` | v1 | DM1 | 0.1.0 | `bfce4e4bc54b245c` (unchanged) |
| `c6-dev` | c6 | DM2 | 0.2.0 | `2f21eae192a949f4` (seed 61000001, normal-half sizes: **provisional**) |
| `c6-dry` | c6 | DM2 | 0.2.0 | `45fc99dc9c330012` (seed 60000001, half-size: **provisional**) |

`c6-dev` is three parts for each development dataset: 6C-A with the default seed and `--seed 62000001` for 6C-B (`... run --out local_data/c6_a --recipe c6-dev --parts 3`). The sizes are provisional: the real scenario counts, the 12-month period and the capacity come from the capacity worksheet (step 4) and the dry-run (step 9). The sealed datasets are never made from these recipes; their seeds are in the vault.

## Manifest and lock

A manifest (`dataset_manifest.json`, in the dataset's private folder) records: generator version, data model, profile, Git commit, seed (for a sealed dataset the vault's commitment id instead, never the seed), configuration hash, the saved settings, the generator's code fingerprint, the versions of Python and pyarrow, the number of parts, the dataset fingerprint, the checksum of `run_config.json`, and the row count, size and SHA-256 of every data file. It holds no time, so making it twice from the same files gives the same bytes. The lock file (`DATASET_LOCK.json`) holds the manifest's own checksum, the code fingerprint, the configuration hash, the version, the commit and the lock time.

## Built and not built

**Built in step 1 (design only):** data model DM2 exists in `docs/design/model_spec.py` and is read through `aml_platform/model.py` only when a caller asks for it (`model.model("DM2")`); DM1 stays the default. DM2 is DM1 plus 4 tables and 31 columns (listed in `docs/design/DM2_ADDITIONS.md`). The DM1 view hash, the DM1 full-model hash, the three DM1 documents and every DM1 column list are pinned by `tests/test_platform_versions.py` and `tests/dm1_baseline.json`.

**Built in step 2:** generator version `0.2.0` for the `c6` profile and `version_for(cfg)` (the default profile keeps writing `0.1.0` into the answer key); the recipes `c6-dev` and `c6-dry`; under the `c6` profile the generator writes the DM2 columns (empty) and the four DM2-only tables (no rows); `aml_platform/generator/manifest.py` (manifest, lock, verify) and the `lock` and `verify` commands; the refusal to write to a locked dataset. The default profile still writes exactly the DM1 columns and feeds; the pinned pilot and half-size fingerprints and every earlier recipe's configuration and identity hashes are unchanged (`tests/test_platform_generator_versions.py`).

**Built in step 3:** Bronze and Silver read and load DM2 on the local stand-in (the data model travels in `Places`, default DM1; a DM2 release list is marked and never read as DM1), and listed identifiers are tokenised by type (`docs/platform/IDENTIFIER_PRIVACY.md`). Nothing is provisioned in Databricks and there is no migration.

**Built in step 4:** the c6 package (vocabulary, interpreter, 108 development templates, signatures, capacity worksheet; D-149). It is separate from the batch writer and imported by nothing else, so the DM1 and c6 data are unchanged and every pinned fingerprint holds.

**Built in step 5 (D-150):** the c6 profile generates the 108 templates (planner, planting, sharing claims), continuous onboarding, 12.5% companies, a 545-day period, company registration numbers, list programmes, identifiers and aliases, and the `scenario_template` and `scenario_link` answer-key tables. Version stays `0.2.0`: no locked c6 dataset or published c6 manifest existed. The template files are now part of the code fingerprint.

**Built in step 6 (D-152):** posting delays, slow feeds, late files beside the ordinary ones and the feed catch-up, for c6 only. Version stays `0.2.0` (still no locked c6 dataset).

**Built in step 7 (D-153):** the bank's calendar, commodity price history, unfinished stories (answer-key column `unfinished`), story wallets that ordinary payments also use, and the statistical validation program. Version stays `0.2.0` (still no locked c6 dataset). The DM1 fingerprints are unchanged.

**Not built yet:** the writer and reviewer workspaces (step 8); the dry-run (step 9). Each step needs the owner's separate approval.

## Measured in step 2

- **Hashes, unchanged:** the four original recipes' configuration hashes and run-identity hashes match the baseline (table above); the DM1 view hash `c5eec6629b04b30f...` and the full-model hash `0e65e1aef18f081a...` match the tag; the pinned pilot and half-size fingerprints pass in `tests/test_platform_parts.py`, which is identical to the baseline tag. The default profile's answer key still says generator version `0.1.0`; the `c6` profile's says `0.2.0` and its data model is `DM2`.
- **A small `c6-dry` dataset** (made in a temporary folder and deleted, only to measure): generated in 2.0 s, 58 data files, 15,579 rows, 946,109 bytes, 6 of the files empty (the DM2-only tables and feeds), manifest 11,335 bytes, Python 3.11.9 and pyarrow 23.0.1 recorded. This is not a 6C dataset and says nothing about full scale.
- **Locks:** a lock refuses changed settings, a changed code identity, a missing file, a modified file, an added file, a changed manifest, a changed run identity, a second lock, an unfinished dataset, a wrong settings object and an empty, unknown or uncommitted commit; a refused run changes no file (32 tests in `tests/test_platform_generator_versions.py`).
- **Full suite:** 1,742 passed, 0 failed, 0 skipped on a clean copy of commit `59a4f6d` (see `TEST_BASELINE.md`).
