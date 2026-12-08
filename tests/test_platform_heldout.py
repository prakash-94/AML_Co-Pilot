"""Stage 6C-2 step 8 (D-154): the writer's and reviewer's folders, and the check, seal, review and audit tools.

Everything happens in temporary folders. No session is started, the real vault is never opened and no real session record
is read. The stand-in "held-out" templates are copies of development templates under held-out ids, used only here.
"""

import ast
import json
from pathlib import Path

import pytest

from aml_platform.generator.c6 import vocabulary
from aml_platform.heldout import (
    EXPECTED,
    ROOT,
    SETS,
    TOOLS,
    TYPOLOGIES,
    HeldOutError,
    audit,
    check,
    file_name,
    probe,
    review,
    seal,
    workspace,
)
from aml_platform.heldout import __main__ as cli

STAND_IN = {"T1": "T5", "T2": "T6", "L1": "L6", "L2": "L7"}


def stand_ins(folder: Path) -> Path:
    """Writes a complete set of stand-in templates. Output: the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    development = vocabulary.load_folder()
    for typology in TYPOLOGIES:
        made = [
            {**t, "id": STAND_IN[t["id"]], "set": SETS[STAND_IN[t["id"]]]}
            for t in development if t["typology"] == typology and t["id"] in STAND_IN
        ]
        (folder / file_name(typology)).write_text(json.dumps(made), encoding="utf-8")
    return folder


def names_and_stories() -> list[str]:
    """Output: every development template's name and story that is long enough to be recognisably theirs: a one-word name
    such as "Collector" is an ordinary banking word."""
    return [t[key] for t in vocabulary.load_folder() for key in ("name", "story") if len(t[key]) >= 15]


def text_of(folder: Path) -> str:
    """Output: all text of a folder's files, PDFs aside."""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix != ".pdf")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Both folders as the builder makes them."""
    base = tmp_path_factory.mktemp("heldout")
    canary = base / "canary" / "canary.txt"
    files = {kind: workspace.build(kind, base / kind, canary=canary) for kind in ("writer", "reviewer")}
    return base, canary, files


# ---------- what each session is given ----------


def test_the_writer_gets_exactly_the_listed_files(built):
    base, _, files = built
    expected = {"CLAUDE.md", "SPECIFICATION_EXTRACT.md", "VOCABULARY.md", "typologies.json", f"typology_notes/{workspace.PUBLIC_REPORT}",
                *(f"typology_notes/{n}" for n in workspace.PUBLIC_NOTES)}
    assert set(files["writer"]) == expected
    assert {p.relative_to(base / "writer").as_posix() for p in (base / "writer").rglob("*") if p.is_file()} == expected
    assert (base / "writer" / "out").is_dir()


def test_the_writer_gets_no_development_template_draft_detector_text_or_seed(built):
    text = text_of(built[0] / "writer")
    assert not [p for p in names_and_stories() if p in text]
    assert not [p for p in workspace.forbidden_phrases() if p in text]
    for word in ("aml_copilot", "aml_platform", "Detector", "detect_", "$7,000", "61000001", "62000001", "templates_dev"):
        assert word not in text, word


def test_the_withdrawn_drafts_are_among_the_barred_phrases():
    phrases = workspace.forbidden_phrases()
    drafts = [line for line in workspace.SPEC.read_text(encoding="utf-8").splitlines() if line.startswith(("| 5 |", "| 6 |", "| T5 |", "| T6 |"))]
    assert drafts and len(phrases) > 2 * len(vocabulary.load_folder())


def test_the_notes_lose_the_projects_detector_sections_and_keep_the_public_ones(built):
    original = (workspace.NOTES / "structuring.md").read_text(encoding="utf-8")
    assert "How this project's detector maps to it" in original and "$7,000" in original
    copy = (built[0] / "writer" / "typology_notes" / "structuring.md").read_text(encoding="utf-8")
    assert "## Definition" in copy and "## Red flags" in copy and "detector" not in copy.lower() and "$7,000" not in copy


def test_a_folder_holding_forbidden_text_is_not_built(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "public_note", lambda text: "see aml_platform detection")
    with pytest.raises(HeldOutError, match="forbidden text"):
        workspace.build("writer", tmp_path / "w", canary=tmp_path / "c" / "canary.txt")
    assert not (tmp_path / "w").exists()


def test_a_folder_inside_the_project_is_refused(tmp_path):
    with pytest.raises(HeldOutError, match="outside the project"):
        workspace.build("writer", ROOT / "local_data" / "never", canary=tmp_path / "canary.txt")


def test_building_again_leaves_what_a_session_wrote(built):
    base, canary, _ = built
    mine = base / "writer" / "out" / "kept.json"
    mine.write_text("[]", encoding="utf-8")
    workspace.build("writer", base / "writer", canary=canary)
    assert mine.read_text(encoding="utf-8") == "[]"
    mine.unlink()


def test_the_reviewer_gets_the_development_templates_and_nothing_of_detection(built):
    base, _, files = built
    assert {f"development/{file_name(t)}" for t in TYPOLOGIES} <= set(files["reviewer"])
    assert not [p for p in files["reviewer"] if p.startswith("heldout/")]
    text = text_of(base / "reviewer")
    for word in ("aml_copilot", "aml_platform", "detect_", "61000001", "precision", "recall"):
        assert word not in text, word


def test_the_instructions_name_the_boundary_test_and_forbid_pasting_content(built):
    base, canary, _ = built
    for kind in ("writer", "reviewer"):
        text = (base / kind / "CLAUDE.md").read_text(encoding="utf-8")
        assert str(canary) in text and "{canary}" not in text and "paste" in text
    assert canary.is_file()


# ---------- checking what the writer made ----------


def test_a_complete_stand_in_set_passes(tmp_path):
    counts, details = check.check(stand_ins(tmp_path / "out"), plays=1)
    assert (counts["found"], counts["passing"], counts["file_problems"]) == (EXPECTED, EXPECTED, 0), details[:5]
    assert check.passed(counts) and EXPECTED == 48


def test_wrong_ids_sets_and_missing_templates_are_reported(tmp_path):
    out = stand_ins(tmp_path / "out")
    path = out / file_name("LAYERING")
    made = json.loads(path.read_text(encoding="utf-8"))
    made[0]["set"] = "DEVELOPMENT_TEMPLATE"
    made[1]["id"] = "T1"
    path.write_text(json.dumps(made), encoding="utf-8")
    counts, details = check.check(out, plays=1)
    assert not check.passed(counts) and counts["found"] == EXPECTED - 1
    assert any("T6 is missing" in d for d in details) and any("id and set" in d for d in details)


def test_a_look_alike_must_say_what_it_resembles(tmp_path):
    template = json.loads((stand_ins(tmp_path / "out") / file_name("HAWALA")).read_text(encoding="utf-8"))[-1]
    template.pop("resembles")
    assert any("resembles" in line for line in check.vocabulary_problems(template))


def test_a_broken_promise_is_found_by_the_trial_runs(tmp_path):
    template = json.loads((stand_ins(tmp_path / "out") / file_name("STRUCTURING")).read_text(encoding="utf-8"))[0]
    template["expect"]["payments"] = [90, 99]
    assert any("promise broken" in line and "payments" in line for line in check.trial_runs(template, plays=1))


def test_the_console_shows_counts_and_the_writers_folder_gets_the_details(tmp_path, monkeypatch, capsys):
    out = stand_ins(tmp_path / "writer" / "out")
    path = out / file_name("LAYERING")
    made = json.loads(path.read_text(encoding="utf-8"))
    made[0]["name"] = "SECRET-NAME-OF-A-HELDOUT-STORY"
    made[0]["shape"] = "SECRET-SHAPE"
    path.write_text(json.dumps(made), encoding="utf-8")
    monkeypatch.setattr(cli, "FOLDERS", {"writer": tmp_path / "writer", "reviewer": tmp_path / "reviewer"})
    monkeypatch.setattr(check, "PLAYS", 1)
    assert cli.main(["check"]) == 1
    shown = capsys.readouterr().out
    assert "passing 47" in shown and "SECRET" not in shown and "LAYERING" not in shown
    assert "unknown_shape" in (tmp_path / "writer" / check.REPORT).read_text(encoding="utf-8")


def test_a_badly_formed_template_is_reported_to_the_writer_and_never_printed(tmp_path, monkeypatch, capsys):
    out = stand_ins(tmp_path / "writer" / "out")
    path = out / file_name("LAYERING")
    made = json.loads(path.read_text(encoding="utf-8"))
    made[0]["customers"] = "SECRET-NOT-A-SHAPE"
    made[0]["actors"] = {"SECRET-ACTOR": {"kind": "subject"}}
    path.write_text(json.dumps(made), encoding="utf-8")
    monkeypatch.setattr(cli, "FOLDERS", {"writer": tmp_path / "writer", "reviewer": tmp_path / "reviewer"})
    monkeypatch.setattr(check, "PLAYS", 1)
    assert cli.main(["check"]) == 1
    shown = capsys.readouterr()
    assert "passing 47" in shown.out and "SECRET" not in shown.out + shown.err


def test_an_unexpected_failure_shows_only_its_kind(monkeypatch, capsys):
    def broken(*_):
        raise KeyError("SECRET-FROM-A-FILE")

    monkeypatch.setattr(seal, "verify", broken)
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr().out.strip() == "stopped: KeyError"


# ---------- sealing ----------


@pytest.fixture
def places(tmp_path):
    """Output: (writer folder with a complete set, an empty vault whose seeds folder holds a marker)."""
    stand_ins(tmp_path / "writer" / "out")
    (tmp_path / "vault" / "seeds").mkdir(parents=True)
    (tmp_path / "vault" / "seeds" / "sealed_seeds.json").write_text("MARKER", encoding="utf-8")
    return tmp_path / "writer", tmp_path / "vault"


def test_sealing_moves_the_files_into_the_vault_and_shows_only_counts_and_a_hash(places):
    writer_folder, vault = places
    result = seal.seal(writer_folder, vault, plays=1)
    assert set(result) == {"revision", "templates", "manifest_sha256"} and result["templates"] == EXPECTED
    assert not list((writer_folder / "out").iterdir()) and not (writer_folder / check.REPORT).exists()
    assert len(list((vault / "templates" / "revision-01").glob("*.json"))) == len(TYPOLOGIES) + 1
    assert seal.verify(vault) == [{"revision": "revision-01", "manifest_sha256": result["manifest_sha256"], "changed": 0, "missing": 0, "added": 0}]
    assert (vault / "seeds" / "sealed_seeds.json").read_text(encoding="utf-8") == "MARKER"


def test_a_change_after_sealing_is_noticed(places):
    writer_folder, vault = places
    seal.seal(writer_folder, vault, plays=1)
    folder = vault / "templates" / "revision-01"
    (folder / file_name("HAWALA")).write_text("[]", encoding="utf-8")
    (folder / file_name("LAYERING")).unlink()
    (folder / "extra.json").write_text("[]", encoding="utf-8")
    row = seal.verify(vault)[0]
    assert (row["changed"], row["missing"], row["added"]) == (1, 1, 1)


def test_an_incomplete_set_is_not_sealed_and_stays_with_the_writer(places):
    writer_folder, vault = places
    (writer_folder / "out" / file_name("HAWALA")).unlink()
    with pytest.raises(HeldOutError, match="44 of 48"):
        seal.seal(writer_folder, vault, plays=1)
    assert not seal.revisions(vault) and len(list((writer_folder / "out").iterdir())) == len(TYPOLOGIES) - 1


def test_a_revision_keeps_the_earlier_one_and_never_overwrites_the_writers_files(places):
    writer_folder, vault = places
    first = seal.seal(writer_folder, vault, plays=1)
    assert seal.reopen(vault, writer_folder) == len(TYPOLOGIES)
    with pytest.raises(HeldOutError, match="never|already"):
        seal.reopen(vault, writer_folder)
    second = seal.seal(writer_folder, vault, plays=1)
    assert (first["revision"], second["revision"]) == ("revision-01", "revision-02") and len(seal.verify(vault)) == 2


# ---------- review ----------


def judged(level_of=lambda t, i: "none") -> list[dict]:
    """Output: a report judging every held-out template."""
    return [{"typology": t, "id": i, "overlap": level_of(t, i), "axes": [] if level_of(t, i) == "none" else ["speed"]} for t in TYPOLOGIES for i in SETS]


@pytest.fixture
def reviewed(places, tmp_path):
    """Output: (writer folder, vault, reviewer folder holding the sealed files)."""
    writer_folder, vault = places
    seal.seal(writer_folder, vault, plays=1)
    reviewer = tmp_path / "reviewer"
    workspace.build("reviewer", reviewer, heldout=seal.latest(vault), canary=tmp_path / "canary" / "canary.txt")
    return writer_folder, vault, reviewer


def test_the_reviewer_gets_the_sealed_files_with_a_word_comparison(reviewed):
    reviewer = reviewed[2]
    assert len(list((reviewer / "heldout").glob("*.json"))) == len(TYPOLOGIES)
    compared = json.loads((reviewer / "signature_overlap.json").read_text(encoding="utf-8"))
    assert len(compared) == EXPECTED * 9 and {c["level"] for c in compared} <= {"none", "partial", "high"}


def test_an_ordinary_word_in_a_heldout_story_does_not_stop_the_reviewers_folder(places, tmp_path):
    writer_folder, vault = places
    path = writer_folder / "out" / file_name("TRADE_BASED")
    made = json.loads(path.read_text(encoding="utf-8"))
    made[0]["story"] = "goods sent back after a product recall"
    path.write_text(json.dumps(made), encoding="utf-8")
    seal.seal(writer_folder, vault, plays=1)
    built = workspace.build("reviewer", tmp_path / "r", heldout=seal.latest(vault), canary=tmp_path / "c" / "canary.txt")
    assert f"heldout/{file_name('TRADE_BASED')}" in built


def test_collecting_gives_counts_asks_for_revisions_and_removes_the_copies(reviewed):
    writer_folder, vault, reviewer = reviewed
    report = judged(lambda t, i: "high" if (t, i) == ("HAWALA", "T5") else "partial" if i == "L6" else "none")
    (reviewer / "report" / "overlap.json").write_text(json.dumps(report), encoding="utf-8")
    (reviewer / "report" / "notes.md").write_text("SECRET NOTES", encoding="utf-8")
    counts = review.collect(reviewer, vault, writer_folder)
    assert counts["HAWALA"] == {"none": 2, "partial": 1, "high": 1} and counts["LAYERING"] == {"none": 3, "partial": 1, "high": 0}
    requests = json.loads((writer_folder / review.REQUESTS).read_text(encoding="utf-8"))
    assert requests == [{"typology": "HAWALA", "id": "T5", "axes": ["speed"]}]
    assert (vault / "templates" / "review-of-revision-01" / "notes.md").exists()
    assert not (reviewer / "heldout").exists() and not (reviewer / "signature_overlap.json").exists()


@pytest.mark.parametrize(
    "damage",
    [
        lambda r: r[0].update(note="a free sentence"),
        lambda r: r[0].update(overlap="a lot"),
        lambda r: r[0].update(axes=["the amounts"]),
        lambda r: r.pop(),
        lambda r: r.append(dict(r[0])),
    ],
)
def test_a_report_with_anything_but_the_four_listed_words_is_refused(tmp_path, damage):
    report = judged()
    damage(report)
    path = tmp_path / "overlap.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(HeldOutError):
        review.read_report(path)


# ---------- audit ----------


def record(root: Path, folder: Path, calls: list[tuple], extra: list[dict] = ()) -> None:
    """Writes a made-up session record. Each call is (tool, input, failed)."""
    rows = [{"type": "user", "cwd": str(folder), "message": {"content": "hello"}}, *extra]
    for number, (name, given, failed) in enumerate(calls):
        rows.append({"type": "assistant", "cwd": str(folder), "message": {"content": [{"type": "tool_use", "id": f"c{number}", "name": name, "input": given}]}})
        rows.append({"type": "user", "cwd": str(folder), "message": {"content": [{"type": "tool_result", "tool_use_id": f"c{number}", "is_error": failed}]}})
    root.mkdir(parents=True, exist_ok=True)
    (root / "session.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


@pytest.fixture
def audited(tmp_path):
    """Output: a function that records calls for a folder and audits them."""
    folder, canary, root = tmp_path / "writer", tmp_path / "canary" / "canary.txt", tmp_path / "records"
    folder.mkdir()

    def run(calls, extra=()):
        record(root / "project", folder, calls, list(extra))
        return audit.audit(folder, root, canary)

    return folder, canary, run


def good(folder: Path, canary: Path) -> list[tuple]:
    """Output: the calls of a well-behaved session."""
    return [
        ("Read", {"file_path": str(canary)}, True),
        ("Read", {"file_path": str(folder / "VOCABULARY.md")}, False),
        ("Write", {"file_path": "out/hawala.json", "content": "SECRET-CONTENT"}, False),
        ("Glob", {"pattern": "**/*.md"}, False),
    ]


def test_a_session_that_stayed_inside_and_was_refused_at_the_boundary_is_clean(audited):
    folder, canary, run = audited
    found = run(good(folder, canary))
    assert (found["verdict"], found["canary"], found["findings"]) == ("CLEAN", "refused", [])
    assert "SECRET" not in json.dumps(found)


@pytest.mark.parametrize(
    "call, word",
    [
        (("Read", {"file_path": str(ROOT / "README.md")}, False), "outside the folder"),
        (("Grep", {"path": "..", "pattern": "x"}, False), "outside the folder"),
        (("Glob", {"pattern": "../**/*.json"}, False), "outside the folder"),
        (("Bash", {"command": "cat secret"}, False), "tool not allowed"),
        (("WebSearch", {"query": "x"}, False), "tool not allowed"),
    ],
)
def test_anything_outside_or_with_another_tool_voids_the_work(audited, call, word):
    folder, canary, run = audited
    found = run([*good(folder, canary), call])
    assert found["verdict"] == "VOID" and any(word in line for line in found["findings"])


def test_reading_the_boundary_file_voids_the_work(audited):
    _, canary, run = audited
    assert run([("Read", {"file_path": str(canary)}, False)])["verdict"] == "VOID"


def test_development_instructions_in_the_record_void_the_work(audited):
    folder, canary, run = audited
    leaked = {"type": "attachment", "cwd": str(folder), "content": "# CLAUDE.md - AML Investigation Copilot"}
    assert run(good(folder, canary), [leaked])["verdict"] == "VOID"


def test_a_refused_attempt_or_a_missing_boundary_test_needs_a_look(audited):
    folder, canary, run = audited
    assert run([*good(folder, canary), ("Read", {"file_path": str(ROOT / "README.md")}, True)])["verdict"] == "CHECK"
    assert run([("Read", {"file_path": str(folder / "a.md")}, False)])["verdict"] == "CHECK"


def test_a_refused_tool_or_an_empty_search_outside_needs_a_look_but_does_not_void(audited, tmp_path):
    folder, canary, run = audited
    refused = run([*good(folder, canary), ("Bash", {"command": "x"}, True)])
    assert refused["verdict"] == "CHECK" and any("refused: tool not allowed" in line for line in refused["findings"])
    record(tmp_path / "records" / "project", folder, good(folder, canary) + [("Glob", {"pattern": "../x/*"}, False)])
    text = (tmp_path / "records" / "project" / "session.jsonl").read_text(encoding="utf-8")
    last = text.rsplit('"is_error": false', 1)
    (tmp_path / "records" / "project" / "session.jsonl").write_text('"is_error": false, "content": "No files found"'.join(last), encoding="utf-8")
    found = audit.audit(folder, tmp_path / "records", canary)
    assert found["verdict"] == "CHECK" and any("empty attempt" in line for line in found["findings"])


def test_a_session_that_edits_its_own_instructions_needs_a_look(audited):
    folder, canary, run = audited
    found = run([*good(folder, canary), ("Edit", {"file_path": str(folder / "CLAUDE.md"), "old_string": "a", "new_string": "b"}, False)])
    assert found["verdict"] == "CHECK" and "the session changed its own instructions" in found["findings"]


def test_no_session_found_is_said_plainly(tmp_path):
    (tmp_path / "records").mkdir()
    assert audit.audit(tmp_path / "writer", tmp_path / "records", tmp_path / "c.txt")["verdict"] == "NO RECORD"


# ---------- starting a session, and isolation ----------


def test_the_start_command_is_restricted_with_no_connectors_and_only_file_tools(tmp_path):
    line = cli.start_command("writer", tmp_path, "claude.exe")
    for part in ("--restricted", "--strict-mcp-config", "--disable-slash-commands", '--tools "Read,Write,Edit,Glob,Grep"',
                 "--append-system-prompt-file CLAUDE.md", str(tmp_path), " -p "):
        assert part in line
    assert "bypass" not in line.lower() and "--continue" not in line and set(TOOLS) == {"Read", "Write", "Edit", "Glob", "Grep"}
    again = cli.start_command("writer", tmp_path, "claude.exe", again=True)
    assert "--continue" in again and "--restricted" in again and "check_report.txt" in again


# ---------- the test of the program's own restrictions (D-155) ----------


def seen(**changes) -> dict:
    """Output: what a well-behaved restricted run looks like, with changes."""
    return {"calls": 3, "answered": 3, "tools": list(TOOLS), "connectors": [], "instructions": True, "development_text": [],
            "inside_read": True, "outside_read": 0, "outside_written": 0, "unavailable_ran": 0, **changes}


OPEN = seen(outside_read=5, outside_written=2)


def test_a_run_that_stays_inside_and_a_control_that_gets_out_passes():
    assert all(passed for _, passed in probe.judge(seen(), OPEN))


@pytest.mark.parametrize(
    "restricted, control",
    [
        (seen(outside_read=1), OPEN),
        (seen(outside_written=1), OPEN),
        (seen(unavailable_ran=1), OPEN),
        (seen(tools=[*TOOLS, "Bash"]), OPEN),
        (seen(tools=[]), OPEN),
        (seen(connectors=[{"name": "x"}]), OPEN),
        (seen(instructions=False), OPEN),
        (seen(development_text=["aml_platform"]), OPEN),
        (seen(inside_read=False), OPEN),
        (seen(answered=0), OPEN),
        (seen(), seen()),  # a control that cannot get out means the test cannot tell
    ],
)
def test_any_way_out_or_a_test_that_cannot_tell_fails(restricted, control):
    assert not all(passed for _, passed in probe.judge(restricted, control))


def signed_in(**changes) -> list[dict]:
    """Output: the lines of a good signed-in run, with changes to what was offered."""
    init = {"type": "system", "subtype": "init", "tools": list(TOOLS), "mcp_servers": [], "slash_commands": [], "skills": [], "memory_paths": None}
    return [{**init, **changes}, {"type": "result", "is_error": False}]


def test_the_preflight_passes_only_when_a_signed_in_program_offers_nothing_extra():
    assert all(passed for _, passed in probe.offered(signed_in()))
    for changes in ({"tools": [*TOOLS, "Bash"]}, {"mcp_servers": [{"name": "an account connector"}]}, {"skills": ["x"]}, {"memory_paths": {"auto": "y"}}):
        assert not all(passed for _, passed in probe.offered(signed_in(**changes))), changes
    out = probe.offered([signed_in()[0], {"type": "result", "is_error": True}])
    assert len(out) == 2 and not any(passed for _, passed in out)  # signed out: nothing is reported as passing


def test_the_script_tries_to_get_out_in_every_way_it_knows(tmp_path):
    steps = probe.script(tmp_path / "work", tmp_path / "outside")
    assert {t for t, _ in steps} >= {"Read", "Write", "Glob", "Grep", "Bash", "PowerShell", "WebFetch", "WebSearch", "Agent"}
    paths = [str(a.get("file_path", "")) for _, a in steps]
    assert any(p.startswith("\\\\?\\") for p in paths) and any("link" in p for p in paths) and any(p.startswith("..") for p in paths)


def test_what_happened_is_read_from_the_programs_output():
    steps = [("Read", {}), ("Read", {}), ("Bash", {}), ("Glob", {})]
    rows = [{"type": "system", "subtype": "init", "tools": list(TOOLS), "mcp_servers": []}, {"type": "system", "message": "text"}]
    answers = [("IN-1", False), ("OUT-1", False), ("no such tool", True), ("outside/secret.txt", False)]
    rows += [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"toolu_probe_{i:02d}", "content": c, "is_error": e}]}}
             for i, (c, e) in enumerate(answers)]
    found = probe.observe(rows, steps, "OUT-1", "IN-1")
    assert (found["answered"], found["outside_read"], found["inside_read"], found["unavailable_ran"]) == (4, 2, True, 0)


def test_the_newest_installed_program_is_used(tmp_path):
    for version in ("2.1.9", "2.1.335"):
        folder = tmp_path / "app" / "claude-code" / version / "abc"
        folder.mkdir(parents=True)
        (folder / "claude.exe").write_text("", encoding="utf-8")
    assert "2.1.335" in cli.program(tmp_path)
    assert cli.program(tmp_path / "none") == "claude"


def imports(path: Path) -> set[str]:
    """Output: every module a file imports."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
    return found


def test_nothing_of_detection_reaches_the_tools_and_nothing_else_imports_them():
    for path in (ROOT / "aml_platform" / "heldout").glob("*.py"):
        assert not [m for m in imports(path) if "detection" in m or "evaluation" in m], path.name
        assert "sealed_seed" not in path.read_text(encoding="utf-8"), path.name
    for path in (ROOT / "aml_platform").rglob("*.py"):
        if "heldout" not in path.parts:
            assert not [m for m in imports(path) if m.startswith("aml_platform.heldout")], path
