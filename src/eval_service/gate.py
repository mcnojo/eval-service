from __future__ import annotations

from dataclasses import dataclass, field

from eval_service.config import EvalSuite, ThresholdConfig
from eval_service.runner import EvalRun, SuiteRun


@dataclass
class ThresholdCheck:
    threshold: ThresholdConfig
    passed: bool
    observed: dict[str, float | None]
    reason: str


@dataclass
class GateResult:
    suite: str
    checks: list[ThresholdCheck] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


def _find_run(runs: list[EvalRun], evaluator_name: str) -> EvalRun | None:
    return next((r for r in runs if r.evaluator == evaluator_name), None)


def _check_one(run: EvalRun | None, threshold: ThresholdConfig) -> ThresholdCheck:
    if run is None:
        return ThresholdCheck(
            threshold=threshold,
            passed=False,
            observed={},
            reason=f"no eval run for metric '{threshold.metric}'",
        )
    mean = run.mean_score
    pass_rate = run.pass_rate(threshold.pass_label)
    observed = {"mean_score": mean, "pass_rate": pass_rate, "n": float(run.n)}
    failures: list[str] = []
    if threshold.min_score is not None:
        if mean is None or mean < threshold.min_score:
            failures.append(f"mean_score={mean} < min_score={threshold.min_score}")
    if threshold.max_score is not None:
        if mean is None or mean > threshold.max_score:
            failures.append(f"mean_score={mean} > max_score={threshold.max_score}")
    if threshold.min_pass_rate is not None:
        if pass_rate is None or pass_rate < threshold.min_pass_rate:
            failures.append(f"pass_rate={pass_rate} < min_pass_rate={threshold.min_pass_rate}")
    return ThresholdCheck(
        threshold=threshold,
        passed=not failures,
        observed=observed,
        reason="; ".join(failures) if failures else "ok",
    )


def evaluate_gate(suite: EvalSuite, run: SuiteRun) -> GateResult:
    gate = GateResult(suite=suite.name)
    for t in suite.thresholds:
        gate.checks.append(_check_one(_find_run(run.runs, t.metric), t))
    return gate
