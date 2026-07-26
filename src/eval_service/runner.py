from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from eval_service.client import fetch_spans, log_evaluations, make_client
from eval_service.config import EvalServiceConfig, EvalSuite
from eval_service.evaluators import build_evaluator
from eval_service.evaluators.base import EvaluatorResult

if TYPE_CHECKING:
    import pandas as pd


@dataclass
class EvalRun:
    suite: str
    evaluator: str
    results: list[EvaluatorResult]
    dataframe: "pd.DataFrame"

    @property
    def n(self) -> int:
        return len(self.results)

    @property
    def mean_score(self) -> float | None:
        scored = [r.score for r in self.results if r.score is not None]
        return sum(scored) / len(scored) if scored else None

    def pass_rate(self, pass_label: str = "pass") -> float | None:
        labeled = [r.label for r in self.results if r.label is not None]
        return sum(1 for lab in labeled if lab == pass_label) / len(labeled) if labeled else None


@dataclass
class SuiteRun:
    suite: str
    runs: list[EvalRun] = field(default_factory=list)


class EvalRunner:
    def __init__(self, cfg: EvalServiceConfig) -> None:
        self.cfg = cfg
        self.client = make_client(cfg.phoenix)

    def run_suite(self, suite: EvalSuite, *, log_to_phoenix: bool = True) -> SuiteRun:
        spans = fetch_spans(self.client, suite.dataset, self.cfg.phoenix.project)
        out = SuiteRun(suite=suite.name)
        if spans.empty:
            return out
        for spec in suite.evaluators:
            evaluator = build_evaluator(spec)
            results = evaluator.evaluate(spans)
            df = evaluator.to_dataframe(results)
            if log_to_phoenix and not df.empty:
                log_evaluations(self.client, evaluator.name, evaluator.annotator_kind, df)
            out.runs.append(
                EvalRun(suite=suite.name, evaluator=evaluator.name, results=results, dataframe=df)
            )
        return out

    def run_all(self, *, log_to_phoenix: bool = True) -> list[SuiteRun]:
        return [self.run_suite(s, log_to_phoenix=log_to_phoenix) for s in self.cfg.suites]
