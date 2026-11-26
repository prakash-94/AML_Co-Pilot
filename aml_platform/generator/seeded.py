"""Repeatable randomness and neutral identifiers.

Every random stream is derived from the seed plus a name, so one batch can be rebuilt on its own and
gives the same rows whatever order batches run in.
"""

import hashlib
import random

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O or U, which are easy to misread


def _digest(seed: int, parts: tuple) -> bytes:
    """Input: the seed and any naming parts. Output: 32 repeatable bytes."""
    return hashlib.sha256("|".join([str(seed), *map(str, parts)]).encode()).digest()


def stream(seed: int, *parts) -> random.Random:
    """Input: the seed and a name such as ("customer", 5). Output: a random generator for that name only."""
    return random.Random(int.from_bytes(_digest(seed, parts)[:8], "big"))


def opaque_id(seed: int, prefix: str, *parts) -> str:
    """Input: the seed, a type prefix and naming parts. Output: an id that says nothing about behaviour (D-039).

    Ids come from where a record sits in the plan, never from what pattern is planted on it (design rule L1).
    """
    number = int.from_bytes(_digest(seed, (prefix, *parts))[:10], "big")
    return f"{prefix}_" + "".join(_ALPHABET[(number >> shift) & 31] for shift in range(75, -1, -5))


def code(rng: random.Random, length: int) -> str:
    """Input: a generator and a length. Output: random letters and digits."""
    return "".join(rng.choice(_ALPHABET) for _ in range(length))
