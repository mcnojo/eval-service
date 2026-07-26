from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from eval_service.evaluators.base import Evaluator, EvaluatorResult, register_evaluator

if TYPE_CHECKING:
    import pandas as pd


def _output_text(row: "pd.Series") -> str:
    # first-hit lookup across the OpenInference output.value key variants
    for key in ("attributes.output.value", "output.value", "output"):
        if key in row and row[key] is not None:
            return str(row[key])
    return ""


@register_evaluator("span_status")
class SpanStatusEvaluator(Evaluator):
    """pass iff span status is OK (i.e. no error)."""

    def evaluate(self, spans: "pd.DataFrame") -> list[EvaluatorResult]:
        results: list[EvaluatorResult] = []
        for span_id, row in spans.iterrows():
            status = str(row.get("status_code", "")).upper()
            ok = status in ("OK", "UNSET", "")
            results.append(
                EvaluatorResult(
                    span_id=str(span_id),
                    label="pass" if ok else "fail",
                    score=1.0 if ok else 0.0,
                    explanation=None if ok else str(row.get("status_message") or "error"),
                )
            )
        return results


@register_evaluator("regex_match")
class RegexMatchEvaluator(Evaluator):
    """pass iff `pattern` matches the span output text."""

    def __init__(self, name: str, *, pattern: str, flags: int = 0, **_: Any) -> None:
        super().__init__(name, pattern=pattern, flags=flags)
        self._re = re.compile(pattern, flags)

    def evaluate(self, spans: "pd.DataFrame") -> list[EvaluatorResult]:
        results: list[EvaluatorResult] = []
        for span_id, row in spans.iterrows():
            text = _output_text(row)
            hit = bool(self._re.search(text))
            results.append(
                EvaluatorResult(
                    span_id=str(span_id),
                    label="pass" if hit else "fail",
                    score=1.0 if hit else 0.0,
                    explanation=f"pattern={self.params['pattern']!r} matched={hit}",
                )
            )
        return results


@register_evaluator("llm_judge")
class LLMJudgeEvaluator(Evaluator):
    """LLM-as-judge over span input/output via phoenix.evals.

    params: template (prompt), model (litellm id), rails (allowed labels),
    provide_explanation (bool).
    """

    annotator_kind = "LLM"

    def __init__(
        self,
        name: str,
        *,
        template: str,
        model: str,
        rails: list[str],
        provide_explanation: bool = True,
        **_: Any,
    ) -> None:
        super().__init__(
            name,
            template=template,
            model=model,
            rails=rails,
            provide_explanation=provide_explanation,
        )

    def evaluate(self, spans: "pd.DataFrame") -> list[EvaluatorResult]:
        import pandas as pd
        from phoenix.evals import LiteLLMModel, llm_classify

        judge_input = pd.DataFrame(
            {
                "input": spans.apply(
                    lambda r: r.get("attributes.input.value") or r.get("input.value") or "",
                    axis=1,
                ),
                "output": spans.apply(_output_text, axis=1),
            },
            index=spans.index,
        )
        model = LiteLLMModel(model=self.params["model"])
        df = llm_classify(
            data=judge_input,
            model=model,
            template=self.params["template"],
            rails=list(self.params["rails"]),
            provide_explanation=bool(self.params["provide_explanation"]),
        )
        results: list[EvaluatorResult] = []
        rails = list(self.params["rails"])
        for span_id, row in df.iterrows():
            label = row.get("label")
            score = 1.0 if label == rails[0] else 0.0 if isinstance(label, str) else None
            results.append(
                EvaluatorResult(
                    span_id=str(span_id),
                    label=str(label) if isinstance(label, str) else None,
                    score=score,
                    explanation=row.get("explanation"),
                )
            )
        return results
