# Generator and data-model versions

Created 2026-12-06 (Stage 6C-2, step 0B). This is the register of which generator and which data model made which data, so that the original pilot can always be reproduced and no version is overwritten by accident. Values below were measured in step 0A on a clean copy of the baseline commit; the same values are in the message of the Git tag, which cannot be changed.

## In plain words

The data maker (the "generator") and the written design of its tables (the "data model") are now versioned. The first version, `0.1.0` with data model `DM1`, made the pilot and the datasets used so far. It is frozen: a Git tag marks the exact code, and fixed fingerprints (short codes that change if even one data value changes) prove that later work did not alter what it produces. Stage 6C adds a second version beside it. It never replaces the first.

## The register

| Version | Data model | Profile | Status | Marked by |
|---|---|---|---|---|
| `0.1.0` | `DM1` | default (called `v1` in the plan) | **Built, frozen.** Made the pilot, the half-size set and the "normal" datasets | Git tag `gen-v0.1.0-pilot` (annotated), commit `5b1440e598b69e7113469b222c23480590f4db46` |
| `0.2.0` | `DM2` | `c6` | **Approved design, not built.** Stage 6C step 2 onward. Makes the 6C development datasets `c6_a` and `c6_b` and the sealed datasets `6C-C` and `6C-D` | Nothing yet |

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
5. A dataset is made only into a new, empty folder. The generator already refuses a folder made by other code or settings. Step 2 adds a lock file for finished datasets that refuses a changed configuration, a changed code identity, a missing file or a changed checksum.
6. The tag is never moved or deleted without the owner's permission.

## What is not built yet

**Built in step 1 (design only):** data model DM2 exists in `docs/design/model_spec.py` and is read through `aml_platform/model.py` only when a caller asks for it (`model.model("DM2")`); DM1 stays the default. DM2 is DM1 plus 4 tables and 31 columns (listed in `docs/design/DM2_ADDITIONS.md`). Nothing uses DM2 yet: the generator, Bronze and Silver still read DM1. The DM1 view hash, the DM1 full-model hash, the three DM1 documents and every DM1 column list are pinned by `tests/test_platform_versions.py` and `tests/dm1_baseline.json`.

**Not built yet:** the `c6` profile, generator version `0.2.0`, the dataset manifest and the dataset lock (step 2), and the Bronze and Silver support for the DM2 fields (step 3). Each step needs the owner's separate approval.
