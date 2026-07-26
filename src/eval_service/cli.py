from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from eval_service.client import health_check
from eval_service.config import load_config
from eval_service.gate import evaluate_gate
from eval_service.runner import EvalRunner

app = typer.Typer(no_args_is_help=True, add_completion=False, help="eval-service CLI")
console = Console()


def _load(config_path: Path):
    if not config_path.exists():
        console.print(f"[red]config not found:[/red] {config_path}")
        raise typer.Exit(2)
    return load_config(config_path)


@app.command()
def health(
    config: Path = typer.Option(Path("evaluators/config.yaml"), "--config", "-c"),
) -> None:
    """Check the configured Phoenix endpoint."""
    cfg = _load(config)
    info = health_check(cfg.phoenix)
    console.print_json(data=info)


@app.command("list-suites")
def list_suites(
    config: Path = typer.Option(Path("evaluators/config.yaml"), "--config", "-c"),
) -> None:
    cfg = _load(config)
    table = Table("suite", "evaluators", "thresholds")
    for s in cfg.suites:
        table.add_row(s.name, ", ".join(e.name for e in s.evaluators), str(len(s.thresholds)))
    console.print(table)


@app.command()
def run(
    config: Path = typer.Option(Path("evaluators/config.yaml"), "--config", "-c"),
    suite: Optional[str] = typer.Option(None, "--suite", "-s", help="Suite name; omit to run all"),
    no_log: bool = typer.Option(False, "--no-log", help="Do not post annotations to Phoenix"),
    json_out: bool = typer.Option(False, "--json", help="Emit machine-readable summary"),
) -> None:
    """Run evaluators against Phoenix spans."""
    cfg = _load(config)
    runner = EvalRunner(cfg)
    suites = [s for s in cfg.suites if suite is None or s.name == suite]
    if not suites:
        console.print(f"[red]no matching suite[/red]: {suite}")
        raise typer.Exit(2)

    summary = []
    for s in suites:
        sr = runner.run_suite(s, log_to_phoenix=not no_log)
        for r in sr.runs:
            summary.append(
                {
                    "suite": s.name,
                    "evaluator": r.evaluator,
                    "n": r.n,
                    "mean_score": r.mean_score,
                    "pass_rate": r.pass_rate(),
                }
            )
    if json_out:
        console.print_json(data=summary)
        return
    table = Table("suite", "evaluator", "n", "mean_score", "pass_rate")
    for row in summary:
        table.add_row(
            row["suite"],
            row["evaluator"],
            str(row["n"]),
            f"{row['mean_score']:.3f}" if row["mean_score"] is not None else "-",
            f"{row['pass_rate']:.3f}" if row["pass_rate"] is not None else "-",
        )
    console.print(table)


@app.command()
def gate(
    config: Path = typer.Option(Path("evaluators/config.yaml"), "--config", "-c"),
    suite: Optional[str] = typer.Option(None, "--suite", "-s"),
    no_log: bool = typer.Option(False, "--no-log"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Run suites and exit non-zero if any threshold fails (for CI/CD)."""
    cfg = _load(config)
    runner = EvalRunner(cfg)
    suites = [s for s in cfg.suites if suite is None or s.name == suite]
    if not suites:
        console.print(f"[red]no matching suite[/red]: {suite}")
        raise typer.Exit(2)

    any_failed = False
    report = []
    for s in suites:
        sr = runner.run_suite(s, log_to_phoenix=not no_log)
        result = evaluate_gate(s, sr)
        report.append(
            {
                "suite": s.name,
                "passed": result.passed,
                "checks": [
                    {
                        "metric": c.threshold.metric,
                        "passed": c.passed,
                        "reason": c.reason,
                        "observed": c.observed,
                    }
                    for c in result.checks
                ],
            }
        )
        if not result.passed:
            any_failed = True

    if json_out:
        console.print_json(data=report)
    else:
        for r in report:
            marker = "[green]PASS[/green]" if r["passed"] else "[red]FAIL[/red]"
            console.print(f"{marker} {r['suite']}")
            for c in r["checks"]:
                cmarker = "[green]✓[/green]" if c["passed"] else "[red]✗[/red]"
                console.print(f"  {cmarker} {c['metric']}: {c['reason']}")

    sys.exit(1 if any_failed else 0)


if __name__ == "__main__":  # pragma: no cover
    app()
