from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PhoenixConfig(BaseModel):
    endpoint: HttpUrl = Field(default="http://localhost:6006")  # type: ignore[assignment]
    api_key: str | None = None
    project: str = "default"

    @field_validator("endpoint", mode="before")
    @classmethod
    def _strip_trailing_slash(cls, v: Any) -> Any:
        return str(v).rstrip("/") if isinstance(v, str) else v


class ThresholdConfig(BaseModel):
    """Per-metric CI-gate thresholds. `min_score`/`max_score` bound mean score;
    `min_pass_rate` bounds fraction with label == `pass_label`.
    """

    metric: str
    min_score: float | None = None
    max_score: float | None = None
    min_pass_rate: float | None = None
    pass_label: str = "pass"


class EvaluatorSpec(BaseModel):
    name: str
    kind: str  # registry key, e.g. "llm_judge", "regex_match"
    params: dict[str, Any] = Field(default_factory=dict)


class DatasetSpec(BaseModel):
    """Span-selection window for an evaluator suite."""

    name: str | None = None
    project: str | None = None                 # overrides PhoenixConfig.project
    span_filter: str | None = None             # Phoenix span filter DSL
    lookback_hours: float | None = 24.0
    limit: int | None = 1000


class EvalSuite(BaseModel):
    name: str
    dataset: DatasetSpec
    evaluators: list[EvaluatorSpec]
    thresholds: list[ThresholdConfig] = Field(default_factory=list)


class EvalServiceConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EVAL_SERVICE_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    phoenix: PhoenixConfig = Field(default_factory=PhoenixConfig)
    suites: list[EvalSuite] = Field(default_factory=list)


def load_config(path: str | Path) -> EvalServiceConfig:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    return EvalServiceConfig.model_validate(raw)
