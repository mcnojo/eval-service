import pandas as pd

from eval_service.config import EvalSuite, DatasetSpec, EvaluatorSpec, ThresholdConfig
from eval_service.evaluators.base import EvaluatorResult
from eval_service.gate import evaluate_gate
from eval_service.runner import EvalRun, SuiteRun


def _mkrun(name: str, results: list[EvaluatorResult]) -> EvalRun:
    df = pd.DataFrame([r.__dict__ for r in results]).set_index("span_id")
    return EvalRun(suite="s", evaluator=name, results=results, dataframe=df)


def _suite(*thresholds: ThresholdConfig) -> EvalSuite:
    return EvalSuite(
        name="s",
        dataset=DatasetSpec(),
        evaluators=[EvaluatorSpec(name="acc", kind="span_status")],
        thresholds=list(thresholds),
    )


def test_gate_passes_when_thresholds_met() -> None:
    run = _mkrun(
        "acc",
        [
            EvaluatorResult(span_id="a", label="pass", score=1.0),
            EvaluatorResult(span_id="b", label="pass", score=1.0),
            EvaluatorResult(span_id="c", label="fail", score=0.0),
        ],
    )
    suite = _suite(ThresholdConfig(metric="acc", min_pass_rate=0.5, min_score=0.5))
    result = evaluate_gate(suite, SuiteRun(suite="s", runs=[run]))
    assert result.passed
    assert result.checks[0].observed["n"] == 3


def test_gate_fails_when_below_min_pass_rate() -> None:
    run = _mkrun(
        "acc",
        [
            EvaluatorResult(span_id="a", label="fail", score=0.0),
            EvaluatorResult(span_id="b", label="fail", score=0.0),
        ],
    )
    suite = _suite(ThresholdConfig(metric="acc", min_pass_rate=0.5))
    result = evaluate_gate(suite, SuiteRun(suite="s", runs=[run]))
    assert not result.passed
    assert "pass_rate" in result.checks[0].reason


def test_gate_reports_missing_run() -> None:
    suite = _suite(ThresholdConfig(metric="does-not-exist", min_pass_rate=0.5))
    result = evaluate_gate(suite, SuiteRun(suite="s", runs=[]))
    assert not result.passed
    assert "no eval run" in result.checks[0].reason
