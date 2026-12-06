# Sealed dataset commitments (stage 6C)

Date: 2026-12-06. These are hashes only. The seeds themselves are kept in a vault folder outside the repository and are not written anywhere in the repository. At the final evaluation the seeds and their random values are revealed, and anyone can check that each hash below equals SHA-256 of `label:seed:nonce`. A hash that matches proves the seed was fixed now, before any rule was frozen.

| Dataset | Role | Commitment (SHA-256) |
|---|---|---|
| 6C-C | Sealed evaluation | `bade8ed273e2a9d7e421dd996c1ba6ad53d30dddaf182d2304022479ac71dcf7` |
| 6C-D | Sealed evaluation | `6b4a32765726a5137a005e39e411bc8ba13a02d4569ca98871e0faee39f17bc4` |

Development seeds are not secret: 6C-A is 61000001 and 6C-B is 62000001.

How the vault is used is in `aml_platform/vault.py` (D-140): the sealed seeds are handed out only after a freeze manifest is committed and pushed; nothing prints a seed; seeds of earlier datasets can never be reused.
