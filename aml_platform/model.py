"""Reads the approved data model (docs/design/model_spec.py), so column lists and rules are written down only once."""

import importlib.util
from functools import lru_cache
from pathlib import Path

SPEC_PATH = Path(__file__).resolve().parents[1] / "docs" / "design" / "model_spec.py"
ANSWER_TABLES = ("scenario", "scenario_entity", "scenario_record")


@lru_cache(maxsize=1)
def spec():
    """Output: the model definition file, loaded as a Python module."""
    found = importlib.util.spec_from_file_location("model_spec", SPEC_PATH)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def model() -> dict:
    """Output: the design as plain data. Treat it as read-only."""
    return spec().build_model()


def tables() -> dict[str, dict]:
    """Output: 'schema.name' -> table definition."""
    return {f"{t['schema']}.{t['name']}": t for t in model()["tables"]}


def feed_columns() -> dict[str, list[str]]:
    """Output: feed name -> the exact raw columns that feed must deliver."""
    return {
        name.removeprefix("bronze.").removesuffix("_raw"): cols
        for name, cols in model()["bronze"]["feeds"].items()
    }


def answer_columns(table: str) -> list[str]:
    """Input: an answer-key table name. Output: its columns."""
    return [c["name"] for c in tables()[f"eval.{table}"]["columns"]]


def typologies() -> list[tuple[str, str]]:
    """Output: (code, name) of the twelve typologies, in the model's order."""
    return [(t["code"], t["name"]) for t in model()["typology_coverage"]]
