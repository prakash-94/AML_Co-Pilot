"""Runs every check on a dataset, saves the results next to it, and writes a Markdown validation report."""

import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime

from aml_platform.generator import writer
from aml_platform.generator.config import GeneratorConfig
from aml_platform.quality import c6, checks, evidence, leakage, loader


@dataclass
class Outcome:
    """Everything the checks found."""

    cfg: GeneratorConfig
    rules: list[checks.Result]
    separation: list[checks.Result]
    findings: list[evidence.Finding]
    shortcuts: list[leakage.LeakCheck]
    volume: dict
    skew: dict
    clues: dict
    whole: dict
    rows: dict[str, int]
    sizes: dict[str, int]
    generation_seconds: float
    check_seconds: float
    fingerprint: str
    recipe: GeneratorConfig  # one part; cfg above holds the sizes of the whole dataset
    parts: int

    @property
    def failed_rules(self) -> list[checks.Result]:
        """Quality and separation rules with failing rows."""
        return [r for r in self.rules + self.separation if not r.passed and r.severity == "BLOCK"]

    @property
    def wrong_findings(self) -> list[evidence.Finding]:
        """Scenarios whose data does not match the answer key's claim."""
        return [f for f in self.findings if not f.correct]

    @property
    def leaks(self) -> list[leakage.LeakCheck]:
        """Shortcut tests outside their limits (enforced only at larger sizes)."""
        return [c for c in self.shortcuts if not c.passed]

    @property
    def usable(self) -> bool:
        """True when nothing blocks the use of this dataset."""
        return (
            not self.failed_rules
            and not self.wrong_findings
            and not (leakage.enforced(self.cfg) and self.leaks)
        )


WHOLE_ACCOUNT_MARGINS = (0, 7)  # days added before and after a story


def whole_account_view(data: loader.Dataset) -> dict[int, tuple[int, int, int, int]]:
    """Output: margin -> (laundering still shown, laundering stories, look-alikes now matching, look-alikes)."""
    view = {}
    for margin in WHOLE_ACCOUNT_MARGINS:
        found = evidence.examine(data, margin)
        view[margin] = (
            sum(f.full for f in found if f.illicit),
            sum(f.illicit for f in found),
            sum(f.full for f in found if not f.illicit),
            sum(not f.illicit for f in found),
        )
    return view


def read_settings(out) -> GeneratorConfig:
    """Input: a dataset folder. Output: the settings it was made with. Raises writer.OutputError for another folder."""
    return GeneratorConfig.from_dict(writer.read_identity(out)["settings"])


def run_checks(out) -> Outcome:
    """Input: a complete dataset folder or Layout. Output: all results for all its parts together.

    Raises writer.OutputError when a part is unfinished or files do not match their receipts.
    """
    started = time.perf_counter()
    recipe = read_settings(out)
    writer.verify_dataset(out, recipe)
    parts = max(1, writer.started_parts(out, recipe))
    # Expected sizes, and whether the hint tests block, depend on the whole dataset (D-074).
    cfg = recipe.whole_dataset(parts)
    fingerprint = writer.dataset_fingerprint(out, recipe, parts)
    rows, sizes, generation = Counter(), Counter(), 0.0
    for receipt in writer.receipts_for(out, list(range(cfg.batches + 1))):
        generation += receipt["seconds"]
        for relative, found in receipt["files"].items():
            key = "/".join(relative.split("/")[:2])
            rows[key] += found["rows"]
            sizes[key] += writer.Layout.of(out).path(relative).stat().st_size
    data = loader.load(out, recipe.data_model)
    return Outcome(
        cfg,
        checks.run_all(data, cfg, parts) + (c6.rules(data) if recipe.profile == "c6" else []),
        leakage.separation(data),
        # The first generator's evidence rules describe its own stories. A c6 story's evidence is checked against its
        # template as it is written, and generation stops when it is not there (D-150).
        [] if recipe.profile == "c6" else evidence.examine(data),
        leakage.shortcuts(data, cfg),
        leakage.activity_volume(data),
        leakage.company_share(data),
        leakage.payment_clues(data, cfg),
        {} if recipe.profile == "c6" else whole_account_view(data),  # it re-reads the first generator's evidence rules
        dict(rows),
        dict(sizes),
        round(generation, 2),
        round(time.perf_counter() - started, 2),
        fingerprint,
        recipe,
        parts,
    )


def save_results(out, outcome: Outcome, version: str | None = None, accept: bool = True) -> None:
    """Writes monitoring.data_quality_result and eval.leakage_check rows, and records the check as a run.

    Each check adds new files. The run is recorded because every quality result must point to one.

    Results about the answer key are kept in the private eval area, never under monitoring: detection and
    agent identities can read monitoring, and those rows name the answer tables and give their row counts.
    That covers the rules on eval tables and the tests that look for answers in the input files (D-070).

    When the dataset is usable, its parts are recorded as accepted (D-075). Pass accept=False when
    another check that must also pass has failed.
    """
    run_id, started = "CHK_" + uuid.uuid4().hex[:16].upper(), datetime.now(UTC)

    def as_rows(results: list) -> list[dict]:
        """Output: results in the shape of monitoring.data_quality_result, all text."""
        return [
            {
                "run_id": run_id,
                "table_name": r.table,
                "rule_id": r.rule_id,
                "severity": r.severity,
                "rows_checked": str(r.rows_checked),
                "rows_failed": str(r.rows_failed),
                "passed": "true" if r.passed else "false",
            }
            for r in results
        ]

    quality = as_rows([r for r in outcome.rules if not r.table.startswith("eval.")])
    about_answers = as_rows(
        [r for r in outcome.rules if r.table.startswith("eval.")] + outcome.separation
    )
    leaks = [
        {
            "check_run_id": run_id,
            "check_name": c.check_name,
            "feature_name": c.feature_name,
            "metric_name": c.metric_name,
            "metric_value": str(c.metric_value),
            "max_allowed": str(c.max_allowed),
            "passed": "true" if c.passed else "false",
        }
        for c in outcome.shortcuts
    ]
    layout = writer.Layout.of(out)
    for folder, rows in (
        ("monitoring/data_quality_result", quality),
        ("eval/_results/answer_quality_result", about_answers),
        ("eval/_results/leakage_check", leaks),
    ):
        writer.write_file(
            layout.private / folder / f"{run_id}.parquet",
            writer.parquet_bytes(rows, list(rows[0])),
            layout.atomic,
        )
    writer.record_run(
        out,
        outcome.recipe,
        run_id,
        started,
        "SUCCEEDED" if outcome.usable else "FAILED",
        len(quality),  # only what this run adds under monitoring (D-070)
        pipeline_name="synthetic_data_checks",
        version=version,
    )
    if accept and outcome.usable:
        writer.accept_parts(out, outcome.recipe, outcome.parts, run_id)


def _table(header: list[str], rows: list[list]) -> list[str]:
    """Output: Markdown table lines."""
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + [
        "| " + " | ".join(map(str, r)) + " |" for r in rows
    ]


def render(outcome: Outcome) -> str:
    """Input: the results. Output: the validation report as Markdown. Every number comes from this run."""
    cfg = outcome.cfg
    rules = outcome.rules
    kinds = Counter()
    for r in rules:
        kinds[r.rule_id.split(":")[0] if ":" in r.rule_id else "pipeline and data rules"] += 1
    verdict = (
        "**No blocking problem found.**"
        if outcome.usable
        else "**BLOCKED: see the failures below.**"
    )
    lines = [
        "# Validation report - synthetic data",
        "",
        "Generated by `python -m aml_platform.generator check`. Every number below was measured by that run.",
        f"Dataset `{cfg.name}`, seed {cfg.seed}, fingerprint `{outcome.fingerprint[:16]}`. {verdict}",
        "These checks run **on this computer** using SQLite. They are not Databricks results.",
        *(
            [f"The dataset has {outcome.parts} parts; every size below is for all of them together."]
            if outcome.parts > 1
            else []
        ),
        "",
        "## 1. Row counts and size on disk",
        *_table(
            ["Files", "Rows", "Bytes"],
            [[k, f"{v:,}", f"{outcome.sizes[k]:,}"] for k, v in sorted(outcome.rows.items())],
        ),
        "",
        f"Total: {sum(outcome.rows.values()):,} rows, {sum(outcome.sizes.values()):,} bytes of Parquet files.",
        f"Time to build and write all batches: {outcome.generation_seconds} s. Time to run these checks: {outcome.check_seconds} s.",
        "",
        "## 2. Data quality",
        f"{len(rules)} rules ran; **{sum(r.passed for r in rules)} passed, {sum(not r.passed for r in rules)} failed**.",
        *_table(
            ["Kind of rule", "Rules", "Failing rows"],
            [
                [
                    kind,
                    n,
                    sum(
                        r.rows_failed
                        for r in rules
                        if (
                            r.rule_id.split(":")[0]
                            if ":" in r.rule_id
                            else "pipeline and data rules"
                        )
                        == kind
                    ),
                ]
                for kind, n in sorted(kinds.items())
            ],
        ),
        "",
        "Pipeline and data rules in detail:",
        *_table(
            ["Rule", "Table", "Rows checked", "Rows failed"],
            [
                [r.rule_id, r.table, f"{r.rows_checked:,}", r.rows_failed]
                for r in rules
                if ":" not in r.rule_id and r.rule_id != "valid_types"
            ],
        ),
    ]
    if outcome.failed_rules:
        lines += [
            "",
            "### Failures",
            *_table(
                ["Table", "Rule", "Rows failed"],
                [[r.table, r.rule_id, r.rows_failed] for r in outcome.failed_rules],
            ),
        ]
    lines += [
        "",
        "## 3. Answer-key separation",
        *_table(
            ["Check", "Items checked", "Problems"],
            [[r.rule_id, f"{r.rows_checked:,}", r.rows_failed] for r in outcome.separation],
        ),
        "",
        "Not testable yet: refusing other software accounts access to the answer key (those accounts come in Phase 3).",
        "",
        "## 4. Typology coverage and evidence",
        "A laundering scenario must show every indicator. A look-alike must show the surface behaviour and miss at least one.",
    ]
    by_type = {}
    for f in outcome.findings:
        by_type.setdefault(f.typology, []).append(f)
    lines += _table(
        [
            "Typology",
            "Laundering shown correctly",
            "Look-alikes shown correctly",
            "Indicators checked",
        ],
        [
            [
                t,
                f"{sum(f.correct for f in items if f.illicit)}/{sum(f.illicit for f in items)}",
                f"{sum(f.correct for f in items if not f.illicit)}/{sum(not f.illicit for f in items)}",
                ", ".join(next(f for f in items if f.illicit).indicators),
            ]
            for t, items in sorted(by_type.items())
        ],
    )
    lines += [
        "",
        (
            "**The table above judges only the payments the answer key lists.** A detector is not told "
            "which those are. The same checks on every payment of each story's accounts (informational):"
        ),
        *_table(
            [
                "Payments judged",
                "Laundering stories still shown",
                "Look-alikes that now match laundering",
            ],
            [
                [f"all, from {m} days before the story to {m} days after", f"{a}/{b}", f"{c}/{d}"]
                for m, (a, b, c, d) in outcome.whole.items()
            ],
        ),
    ]
    if outcome.wrong_findings:
        lines += [
            "",
            "### Scenarios that do not match",
            *_table(
                ["Scenario", "Typology", "Laundering", "Surface", "Missing or present"],
                [
                    [f.scenario_id, f.typology, f.illicit, f.surface, f.indicators]
                    for f in outcome.wrong_findings
                ],
            ),
        ]
    status = (
        "enforced"
        if leakage.enforced(cfg)
        else f"**informational only** below {leakage.ENFORCE_FROM_CUSTOMERS:,} customers: too few cases"
    )
    lines += [
        "",
        "## 5. Answer-leak (shortcut) tests",
        f"Status at this size: {status}.",
        f"{len(outcome.shortcuts)} tests; {len(outcome.leaks)} outside the proposed limits.",
        *_table(
            ["Test", "Fact or rule", "Value", "Within limit", "Detail"],
            [
                [
                    c.check_name,
                    c.feature_name,
                    c.metric_value,
                    "yes" if c.passed else "**no**",
                    c.note,
                ]
                for c in outcome.shortcuts
            ],
        ),
        "",
        "How much the number of payments alone gives away (ranking score, 0.5 is a coin toss):",
        *_table(["Measure", "Value"], [[k, v] for k, v in outcome.volume.items()]),
        "",
        "Clues in single payments that have nothing to do with laundering (monitored period; planted means laundering or look-alike):",
        *_table(
            ["Property of a payment", "Planted payments", "All other payments"],
            [[name, f"{a:.1%}", f"{b:.1%}"] for name, (a, b) in outcome.clues.items()],
        ),
        "Every payment in the first 90 days is unplanted by design (patterns come after the history period).",
        "",
        "Known skew: several patterns can only involve companies.",
        *_table(["Measure", "Share"], [[k, v] for k, v in outcome.skew.items()]),
        "",
    ]
    return "\n".join(lines)
