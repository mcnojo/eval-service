from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Literal

from phoenix.client import Client
from phoenix.client.types.spans import SpanQuery

from eval_service.config import DatasetSpec, PhoenixConfig

if TYPE_CHECKING:
    import pandas as pd

AnnotatorKind = Literal["LLM", "CODE", "HUMAN"]


def make_client(cfg: PhoenixConfig) -> Client:
    return Client(endpoint=str(cfg.endpoint), api_key=cfg.api_key)


def fetch_spans(client: Client, spec: DatasetSpec, default_project: str) -> "pd.DataFrame":
    project = spec.project or default_project
    end = datetime.now(tz=timezone.utc)
    start = end - timedelta(hours=spec.lookback_hours) if spec.lookback_hours else None
    query = SpanQuery().where(spec.span_filter) if spec.span_filter else None
    return client.spans.get_spans_dataframe(
        project_identifier=project,
        query=query,
        start_time=start,
        end_time=end,
        limit=spec.limit or 1000,
    )


def log_evaluations(
    client: Client,
    evaluator_name: str,
    annotator_kind: AnnotatorKind,
    dataframe: "pd.DataFrame",
) -> None:
    # attached by span_id (df index); Phoenix routes to the span's project itself.
    client.spans.log_span_annotations_dataframe(
        dataframe=dataframe,
        annotator_kind=annotator_kind,
        annotation_name=evaluator_name,
    )


def health_check(cfg: PhoenixConfig) -> dict[str, Any]:
    import httpx

    url = f"{str(cfg.endpoint).rstrip('/')}/healthz"
    r = httpx.get(url, timeout=5.0)
    r.raise_for_status()
    return {"endpoint": str(cfg.endpoint), "status": r.status_code}
