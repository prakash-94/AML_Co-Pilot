"""Invented names. They are built from syllables so they are visibly made up and never copied from a real list."""

import random

_START = (
    "Ta",
    "Vo",
    "Mel",
    "Ka",
    "Ru",
    "Bel",
    "Zi",
    "Nor",
    "Pa",
    "Dru",
    "Fen",
    "Lo",
    "Qua",
    "Ser",
    "Ul",
    "Ye",
    "Hal",
    "Ori",
)
_MIDDLE = ("vo", "ra", "li", "ne", "sha", "do", "mi", "ta", "re", "zu", "ko", "an")
_END = ("rin", "mek", "dar", "vek", "lo", "san", "tik", "mor", "wen", "dal", "nyx", "bar")
_TRADE_WORDS = (
    "Trading",
    "Holdings",
    "Supplies",
    "Partners",
    "Services",
    "Works",
    "Group",
    "Commerce",
    "Logistics",
    "Studio",
)
_SUFFIXES = ("Ltd", "LLC", "Co", "Inc")
_STREETS = (
    "Lantern",
    "Quarry",
    "Meadow",
    "Harbor",
    "Cedar",
    "Mill",
    "Orchard",
    "Foundry",
    "Signal",
    "Juniper",
)


def word(rng: random.Random) -> str:
    """Output: one invented word such as 'Tavomek'."""
    return (
        rng.choice(_START) + (rng.choice(_MIDDLE) if rng.random() < 0.7 else "") + rng.choice(_END)
    )


def person(rng: random.Random) -> str:
    """Output: an invented first and last name."""
    return f"{word(rng)} {word(rng)}"


def company(rng: random.Random) -> str:
    """Output: an invented company name."""
    return f"{word(rng)} {rng.choice(_TRADE_WORDS)} {rng.choice(_SUFFIXES)}"


def street(rng: random.Random) -> str:
    """Output: an invented street address."""
    return f"{rng.randint(1, 999)} {word(rng)} {rng.choice(_STREETS)} Street"


def city(rng: random.Random) -> str:
    """Output: an invented city name."""
    return f"{word(rng)} City"


def near_copy(rng: random.Random, name: str) -> str:
    """Input: a name. Output: a slightly different spelling, as seen when one name is written two ways."""
    letters = list(name)
    spots = [
        i for i in range(1, len(letters) - 1) if letters[i].isalpha() and letters[i - 1].isalpha()
    ]
    at = rng.choice(spots)
    if rng.random() < 0.5:
        letters.insert(at, letters[at])  # a doubled letter
    else:
        letters[at] = "a" if letters[at] != "a" else "e"  # one changed letter
    return "".join(letters)
