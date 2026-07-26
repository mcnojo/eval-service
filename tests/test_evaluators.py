import pandas as pd

from eval_service.config import EvaluatorSpec
from eval_service.evaluators import build_evaluator


def _spans() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "status_code": ["OK", "ERROR"],
            "status_message": [None, "boom"],
            "attributes.output.value": ["a helpful material response", "nope"],
        },
        index=pd.Index(["span1", "span2"], name="context.span_id"),
    )


def test_span_status_evaluator() -> None:
    ev = build_evaluator(EvaluatorSpec(name="status", kind="span_status"))
    results = ev.evaluate(_spans())
    by_id = {r.span_id: r for r in results}
    assert by_id["span1"].label == "pass"
    assert by_id["span2"].label == "fail"
    assert by_id["span2"].explanation == "boom"


def test_regex_evaluator() -> None:
    ev = build_evaluator(
        EvaluatorSpec(
            name="mentions",
            kind="regex_match",
            params={"pattern": r"(?i)material"},
        )
    )
    results = ev.evaluate(_spans())
    by_id = {r.span_id: r for r in results}
    assert by_id["span1"].label == "pass"
    assert by_id["span2"].label == "fail"


def test_unknown_evaluator_raises() -> None:
    import pytest

    with pytest.raises(KeyError):
        build_evaluator(EvaluatorSpec(name="x", kind="does-not-exist"))
