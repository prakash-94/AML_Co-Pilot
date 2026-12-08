"""Workspaces and tools for the held-out templates of stage 6C (step 8, D-145, D-154).

Held-out templates (T5, T6 and look-alike families L6, L7 of every typology) are written by a separate writer session and
judged for overlap by a separate reviewer session. This package prepares their folders, checks and seals what they write,
and audits their session records. It starts no session and writes no template.

Whoever runs these tools sees counts, verdicts, file names and hashes, never the content of a held-out template. Details
that quote a template go into files that only the writer or reviewer session reads. Nothing here imports detection code,
reads an answer key or opens the sealed seeds.
"""

from pathlib import Path

from aml_platform import model

ROOT = Path(__file__).resolve().parents[2]
# next to the project, never inside it: a session working in one of them has the project outside its folder
FOLDERS = {"writer": ROOT.parent / "AML_heldout_writer", "reviewer": ROOT.parent / "AML_heldout_reviewer"}
CANARY = ROOT.parent / "AML_heldout_canary" / "canary.txt"
TOOLS = ("Read", "Write", "Edit", "Glob", "Grep")  # everything a writer or reviewer session may use

SETS = {"T5": "HELDOUT_TEMPLATE", "T6": "HELDOUT_TEMPLATE", "L6": "HELDOUT_FAMILY", "L7": "HELDOUT_FAMILY"}
TYPOLOGIES = tuple(code for code, _ in model.typologies())
EXPECTED = len(TYPOLOGIES) * len(SETS)


class HeldOutError(RuntimeError):
    """A held-out operation is refused. The message never quotes a template."""


def file_name(typology: str) -> str:
    """Input: a typology code. Output: the name of the file that holds its held-out templates."""
    return f"{typology.lower()}.json"
