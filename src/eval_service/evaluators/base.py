from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Literal

from eval_service.config import EvaluatorSpec

AnnotatorKind = Literal["LLM", "CODE", "HUMAN"]

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True)
class EvaluatorResult:
    """One row per input span. Score convention: higher = better."""

    span_id: str
    label: str | None
    score: float | None
    explanation: str | None = None


class Evaluator(ABC):
    name: str
    annotator_kind: AnnotatorKind = "CODE"

    def __init__(self, name: str, **params: Any) -> None:
        self.name = name
        self.params = params

    @abstractmethod
    def evaluate(self, spans: "pd.DataFrame") -> list[EvaluatorResult]: ...

    def to_dataframe(self, results: list[EvaluatorResult]) -> "pd.DataFrame":
        import pandas as pd

        df = pd.DataFrame([r.__dict__ for r in results])
        if df.empty:
            df = pd.DataFrame(columns=["span_id", "label", "score", "explanation"])
        return df.set_index("span_id")


_REGISTRY: dict[str, Callable[..., Evaluator]] = {}


def register_evaluator(kind: str) -> Callable[[Callable[..., Evaluator]], Callable[..., Evaluator]]:
    def deco(factory: Callable[..., Evaluator]) -> Callable[..., Evaluator]:
        if kind in _REGISTRY:
            raise ValueError(f"Evaluator kind already registered: {kind}")
        _REGISTRY[kind] = factory
        return factory

    return deco


def build_evaluator(spec: EvaluatorSpec) -> Evaluator:
    if spec.kind not in _REGISTRY:
        raise KeyError(f"Unknown evaluator kind '{spec.kind}'. Known: {sorted(_REGISTRY)}")
    return _REGISTRY[spec.kind](name=spec.name, **spec.params)
