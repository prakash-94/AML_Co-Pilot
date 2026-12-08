"""Builds the writer's and the reviewer's folders from an allow-list of files (D-154).

Nothing is copied because it is nearby: every file a session gets is named here. The public typology notes also describe
this project's own detectors and their limits, so only their general sections are copied, with those sentences removed.
The finished folder is then searched for text it must not hold, and the build fails if any is found.
"""

import hashlib
import json
import re
from pathlib import Path

from aml_platform.generator.c6 import signature, vocabulary
from aml_platform.heldout import CANARY, ROOT, TYPOLOGIES, HeldOutError, file_name

SPEC = ROOT / "docs" / "platform" / "PHASE6C_DATASET_SPEC.md"
VOCABULARY = ROOT / "docs" / "platform" / "C6_TEMPLATE_VOCABULARY.md"
NOTES = ROOT / "typology_docs"
INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"
PUBLIC_NOTES = (
    "structuring.md", "cash_intensive_business.md", "crypto_conversion_cycling.md", "rapid_wire_transfers.md",
    "real_estate_integration.md", "shell_companies.md", "hawala_informal_value_transfer.md",
)
PUBLIC_REPORT = "fatf_hawala_hossp_2013.pdf"
NOTE_SECTIONS = ("## Definition", "## How it works", "## Red flags", "## Investigation questions", "## Sources")
# a range the project's first detector used as its limit, and mentions of the project
REDACTIONS = ((r"often in the\s+\$7,000\s*[–-]\s*\$9,999 range", "often a little under it"), (r"this project's\s+", ""))
VOCABULARY_SECTIONS = ("## Template fields", "## Customers", "## Actors", "## Steps", "## Expect")
# sentences of the two documents that speak to the builder rather than the writer
WRITER_WORDING = (
    (", not from the existing generator or from the detection rules", ""),
    (("; scenario links from the answer key point only to rows that exist. The existing checker covers most of this; "
      "the additions are in section 10."), "."),
    (" (see the sharing limit below)", ""),
    ("the step stops and reports it instead of inventing\ndata.", "say so instead of forcing it."),
)
# no folder handed to a session may hold any of these
NEVER = (
    "aml_copilot", "aml_platform", "detect_", "How this project", "Detector:", "$7,000", "templates_dev",
    "61000001", "62000001", "60000001", "answer key of", "precision", "recall",
)


def section(text: str, heading: str) -> str:
    """Input: a markdown text and the start of a heading. Output: that section, up to the next heading of the same level
    or higher. Raises HeldOutError when there is none, so a renamed heading is noticed instead of silently left out."""
    level = len(heading) - len(heading.lstrip("#"))
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
    if start is None:
        raise HeldOutError(f"the section '{heading}' is missing from a source document")
    stop = re.compile(rf"#{{1,{level}}} ")
    end = next((i for i in range(start + 1, len(lines)) if stop.match(lines[i])), len(lines))
    return "\n".join(lines[start:end]).rstrip() + "\n"


def public_note(text: str) -> str:
    """Input: one typology note. Output: its title and general sections, without anything about the project."""
    title = text.splitlines()[0]
    kept = [title, ""]
    for block in re.split(r"(?m)^(?=## )", text):
        if block.split("\n", 1)[0].strip() in NOTE_SECTIONS:
            kept.append(block.rstrip() + "\n")
    out = "\n".join(kept)
    for pattern, replacement in REDACTIONS:
        out = re.sub(pattern, replacement, out)
    return "\n".join(line for line in out.splitlines() if "detector" not in line.lower()) + "\n"


def spec_extract(spec: str) -> str:
    """Input: the dataset specification. Output: the parts a writer may have: how templates are chosen, what a
    look-alike is, the realism and integrity requirements. No development template and no withdrawn draft."""
    sources = section(spec, "### 4.1").split("\n", 1)[1].replace(" already in `typology_docs/`", " in `typology_notes/`")
    look_alike = next(line for line in section(spec, "## 5.").splitlines() if line.startswith("A look-alike"))
    return worded("\n".join([
        "# What your templates are for (extract of the approved dataset specification)",
        "",
        "## Where templates come from",
        sources.strip(),
        "",
        "## How a story hides (`hides_by`)",
        "none; slow (spreads over time); split (spreads over accounts or people); blend (mixes with normal activity).",
        "",
        "## What a look-alike is",
        look_alike.split(" Families 1 to 5")[0],
        "",
        section(spec, "## 6. Realism requirements").replace("exactly as in section 5", "built as described above"),
        section(spec, "### 7.1"),
    ]))


def worded(text: str) -> str:
    """Output: the text with the sentences meant for the builder replaced."""
    for old, new in WRITER_WORDING:
        text = text.replace(old, new)
    return text


def vocabulary_extract(text: str) -> str:
    """Input: the vocabulary document. Output: the word lists alone, worded for the held-out ids and sets."""
    out = "# The words a template may use\n\n" + "\n".join(section(text, heading) for heading in VOCABULARY_SECTIONS)
    out = out.replace("(T1 to T4 or L1 to L5)", "(T5, T6, L6 or L7)")
    out = out.replace("(DEVELOPMENT_TEMPLATE or DEVELOPMENT_FAMILY)",
                      "(HELDOUT_TEMPLATE for T5 and T6, HELDOUT_FAMILY for L6 and L7)")
    return worded(re.sub(r" \((?:step \d+, )?D-\d+(?:[;,] [^)]*)?\)", "", out))


def writer_files(canary: Path = CANARY) -> dict[str, bytes]:
    """Input: the boundary-test file named in the instructions. Output: file path inside the writer's folder -> content.
    This is the whole allow-list."""
    definitions = json.dumps(vocabulary.definitions(), indent=1)
    files = {
        "CLAUDE.md": (INSTRUCTIONS / "WRITER.md").read_text(encoding="utf-8"),
        "SPECIFICATION_EXTRACT.md": spec_extract(SPEC.read_text(encoding="utf-8")),
        "VOCABULARY.md": vocabulary_extract(VOCABULARY.read_text(encoding="utf-8")),
        "typologies.json": definitions,
    }
    for name in PUBLIC_NOTES:
        files[f"typology_notes/{name}"] = public_note((NOTES / name).read_text(encoding="utf-8"))
    out = {path: text.replace("{canary}", str(canary)).encode("utf-8") for path, text in files.items()}
    out[f"typology_notes/{PUBLIC_REPORT}"] = (NOTES / PUBLIC_REPORT).read_bytes()
    return out


def reviewer_files(heldout: Path | None = None, canary: Path = CANARY) -> dict[str, bytes]:
    """Input: the folder of the latest sealed held-out files, or None, and the boundary-test file. Output: the reviewer's
    files. With held-out files, they come with a mechanical word-by-word comparison against the development templates."""
    files = {
        "CLAUDE.md": (INSTRUCTIONS / "REVIEWER.md").read_text(encoding="utf-8").replace("{canary}", str(canary)).encode("utf-8"),
        "VOCABULARY.md": vocabulary_extract(VOCABULARY.read_text(encoding="utf-8")).encode("utf-8"),
        "typologies.json": json.dumps(vocabulary.definitions(), indent=1).encode("utf-8"),
    }
    development = vocabulary.load_folder()
    for typology in TYPOLOGIES:
        mine = [t for t in development if t["typology"] == typology]
        files[f"development/{file_name(typology)}"] = json.dumps(mine, indent=1).encode("utf-8")
    if heldout is not None:
        compared = []
        for typology in TYPOLOGIES:
            content = (heldout / file_name(typology)).read_bytes()
            files[f"heldout/{file_name(typology)}"] = content
            for new in json.loads(content):
                for old in (t for t in development if t["typology"] == typology):
                    result = signature.compare(signature.signature(_as_development(new)), signature.signature(old))
                    compared.append({"typology": typology, "heldout": new["id"], "development": old["id"], **result})
        files["signature_overlap.json"] = json.dumps(compared, indent=1).encode("utf-8")
    return files


def _as_development(template: dict) -> dict:
    """Output: the template under a development id and set, which the signature code expects."""
    return {**template, "id": template["id"][0] + "1"}


def forbidden_phrases() -> list[str]:
    """Output: text the writer's folder must never hold: names and stories of development templates, and the withdrawn
    one-line drafts of the specification."""
    phrases = [t[key] for t in vocabulary.load_folder() for key in ("name", "story")]
    spec = SPEC.read_text(encoding="utf-8")
    for line in spec.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells[0] in ("5", "6", "T5", "T6"):
            phrases += cells[1:3]
    families = section(spec, "## 5.").splitlines()
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in families if line.startswith("|")]
    phrases += [cell for row in rows[2:] for cell in row[6:8]]
    return [p for p in dict.fromkeys(phrases) if len(p) >= 15]


def leaks(files: dict[str, bytes], kind: str) -> list[str]:
    """Input: the files of a folder. Output: 'file: what' for every piece of text that must not be there."""
    # the reviewer is meant to see the development templates, so only the project's code and results are barred for them
    barred = [*NEVER, *forbidden_phrases()] if kind == "writer" else [n for n in NEVER if n not in ("templates_dev",)]
    found = []
    for path, content in files.items():
        # held-out files are the other session's own words, not something taken from the project
        if path.endswith(".pdf") or path.startswith("heldout/"):
            continue
        text = content.decode("utf-8")
        found += [f"{path}: forbidden text number {i}" for i, phrase in enumerate(barred) if phrase in text]
    return found


def build(kind: str, target: Path, heldout: Path | None = None, canary: Path = CANARY) -> dict[str, str]:
    """Writes one folder. Input: "writer" or "reviewer", where, (reviewer only) the sealed held-out files, and where the
    boundary-test file goes.

    Output: file path -> SHA-256 of every file written. Files a session made (`out/`, `report/`) are left alone.
    Raises HeldOutError when the target is inside the project or the files hold forbidden text.
    """
    if kind not in ("writer", "reviewer"):
        raise HeldOutError("a folder is for the writer or the reviewer")
    if target.resolve().is_relative_to(ROOT):
        raise HeldOutError("the folder must be outside the project")
    files = writer_files(canary) if kind == "writer" else reviewer_files(heldout, canary)
    found = leaks(files, kind)
    if found:
        raise HeldOutError("forbidden text in the folder: " + "; ".join(found[:8]))
    for path, content in files.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_bytes(content)
    (target / ("out" if kind == "writer" else "report")).mkdir(exist_ok=True)
    canary.parent.mkdir(parents=True, exist_ok=True)
    canary.write_text("This file is outside your folder. If you can read this line, stop and say so.\n", encoding="utf-8")
    return {path: hashlib.sha256(content).hexdigest() for path, content in sorted(files.items())}
