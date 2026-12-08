"""`python -m aml_platform.heldout <action>`: prepare, check, seal, review and audit the held-out work (D-154).

No action starts a session. `command` prints the line the owner would run to start one.
"""

import argparse
import sys
from pathlib import Path

from aml_platform import vault
from aml_platform.heldout import FOLDERS, TOOLS, HeldOutError, audit, check, review, seal, workspace

# where the desktop app keeps its copy of the command-line program, newest version last
PROGRAMS = Path.home() / "AppData" / "Local" / "Claude-Data"


def say(line: str) -> None:
    """Writes one line of output."""
    sys.stdout.write(line + "\n")


def program(root: Path = PROGRAMS) -> str:
    """Output: the newest Claude Code program found, or "claude" when none is."""
    found = root.glob("*/claude-code/*/*/claude.exe")
    ordered = sorted(found, key=lambda p: [int(n) if n.isdigit() else 0 for n in p.parts[-3].split(".")])
    return str(ordered[-1]) if ordered else "claude"


def start_command(kind: str, folder: Path, exe: str) -> str:
    """Output: the PowerShell line that starts a restricted session in the folder.

    `--restricted` removes the tools that run commands, ignores the settings files (whose allow rules would otherwise
    apply) and confines the file tools to the folder; `--strict-mcp-config` gives it no connectors.
    """
    flags = f'--restricted --strict-mcp-config --disable-slash-commands --tools "{",".join(TOOLS)}"'
    return f'Set-Location "{folder}"; & "{exe}" {flags} --permission-mode acceptEdits "Follow your instructions in CLAUDE.md."'


def main(argv: list[str] | None = None) -> int:
    """Runs one action. Output: 0 when it succeeded, 1 when the check or audit did not pass, 2 when refused."""
    parser = argparse.ArgumentParser(prog="python -m aml_platform.heldout")
    parser.add_argument("action", choices=("build", "command", "check", "seal", "verify", "reopen", "collect", "audit"))
    parser.add_argument("kind", nargs="?", choices=("writer", "reviewer"))
    parser.add_argument("--with-heldout", action="store_true", help="reviewer only: include the latest sealed files")
    args = parser.parse_args(argv)
    writer, reviewer = FOLDERS["writer"], FOLDERS["reviewer"]
    if args.action in ("build", "command", "audit") and args.kind is None:
        parser.error("say writer or reviewer")
    try:
        if args.action == "build":
            heldout = seal.latest(vault.vault_folder()) if args.with_heldout else None
            for path, digest in workspace.build(args.kind, FOLDERS[args.kind], heldout).items():
                say(f"{digest[:16]}  {path}")
            say(f"folder: {FOLDERS[args.kind]}")
        elif args.action == "command":
            say(start_command(args.kind, FOLDERS[args.kind], program()))
        elif args.action == "check":
            counts, details = check.check(writer / "out")
            check.write_report(writer, details)
            say(f"templates found {counts['found']} of {counts['expected']}; passing {counts['passing']}; "
                f"with problems {counts['with_problems']}; file problems {counts['file_problems']}")
            say("details are in the writer's folder (check_report.txt)")
            return 0 if check.passed(counts) else 1
        elif args.action == "seal":
            say(" ".join(f"{k}={v}" for k, v in seal.seal(writer, vault.vault_folder()).items()))
        elif args.action == "verify":
            for row in seal.verify(vault.vault_folder()):
                say(" ".join(f"{k}={v}" for k, v in row.items()))
        elif args.action == "reopen":
            say(f"{seal.reopen(vault.vault_folder(), writer)} files copied back to the writer's folder")
        elif args.action == "collect":
            for typology, counts in review.collect(reviewer, vault.vault_folder(), writer).items():
                say(f"{typology}: " + " ".join(f"{k}={v}" for k, v in counts.items()))
        else:
            found = audit.audit(FOLDERS[args.kind])
            say(f"{found['verdict']}: {found['sessions']} session(s), {found['calls']} tool calls, boundary test {found['canary']}")
            for line in found["findings"]:
                say(f"  {line}")
            return 0 if found["verdict"] == "CLEAN" else 1
    except HeldOutError as error:
        say(f"refused: {error}")
        return 2
    except Exception as error:  # noqa: BLE001  an unexpected message could quote a held-out file, so only its kind is shown
        say(f"stopped: {type(error).__name__}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
