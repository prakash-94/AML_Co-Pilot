"""Reads the approved data model (docs/design/model_spec.py), so column lists and rules are written down only once."""

import importlib.util
from functools import lru_cache
from pathlib import Path

SPEC_PATH = Path(__file__).resolve().parents[1] / "docs" / "design" / "model_spec.py"
# DM1 is the frozen original and the default everywhere. DM2 (stage 6C, D-144) only adds to it; a caller gets DM2 only by asking.
DATA_MODEL_VERSIONS = ("DM1", "DM2")
DEFAULT_VERSION = "DM1"
ANSWER_TABLES = ("scenario", "scenario_entity", "scenario_record")
ANSWER_TABLES_DM2 = (*ANSWER_TABLES, "scenario_template", "scenario_link")


@lru_cache(maxsize=1)
def spec():
    """Output: the model definition file, loaded as a Python module."""
    found = importlib.util.spec_from_file_location("model_spec", SPEC_PATH)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


@lru_cache(maxsize=len(DATA_MODEL_VERSIONS))
def _build(version: str) -> dict:
    """Input: a data model version. Output: the design as plain data, built once per version. Raises ValueError for an unknown version."""
    return spec().build_model(version)


def model(version: str = DEFAULT_VERSION) -> dict:
    """Input: the data model version (DM1 by default). Output: the design as plain data. Treat it as read-only. Raises ValueError for an unknown version."""
    return _build(version)


def answer_tables(version: str = DEFAULT_VERSION) -> tuple[str, ...]:
    """Input: the data model version. Output: the names of its answer-key tables."""
    return ANSWER_TABLES_DM2 if version == "DM2" else ANSWER_TABLES


def tables(version: str = DEFAULT_VERSION) -> dict[str, dict]:
    """Input: the data model version (DM1 by default). Output: 'schema.name' -> table definition."""
    return {f"{t['schema']}.{t['name']}": t for t in model(version)["tables"]}


def feed_columns(version: str = DEFAULT_VERSION) -> dict[str, list[str]]:
    """Input: the data model version (DM1 by default). Output: feed name -> the exact raw columns that feed must deliver."""
    return {
        name.removeprefix("bronze.").removesuffix("_raw"): cols
        for name, cols in model(version)["bronze"]["feeds"].items()
    }


def answer_columns(table: str, version: str = DEFAULT_VERSION) -> list[str]:
    """Input: an answer-key table name and the data model version (DM1 by default). Output: its columns."""
    return [c["name"] for c in tables(version)[f"eval.{table}"]["columns"]]


def typologies() -> list[tuple[str, str]]:
    """Output: (code, name) of the twelve typologies, in the model's order."""
    return [(t["code"], t["name"]) for t in model()["typology_coverage"]]
