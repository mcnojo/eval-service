# eval-service

Arize Phoenix–based evaluation server. Two responsibilities:

1. Host a **Phoenix OSS** instance (UI + OTLP receiver) for tracing / observability of the
   agents and models developed in adjacent repos.
2. Provide an **evaluation runner + CI gate** — pulls spans from Phoenix, scores them with
   configurable evaluators (rule-based or LLM-judge), logs annotations back to Phoenix, and
   exits non-zero when configured thresholds fail. Wired into GitHub Actions this becomes a
   model-quality gate on PRs.

## Layout

```
docker/                  # Phoenix + Postgres compose stack
scripts/phoenix          # local Phoenix control (up/down/logs/reset)
src/eval_service/        # runner, gate, evaluators, CLI, claim extractor
evaluators/              # user-authored suite configs (yaml)
pipelines/               # self-contained labeling apps (see pipelines/<name>/README)
.github/workflows/       # repo CI + an example gate workflow for client repos
tests/
```

## Local Phoenix

```bash
scripts/phoenix up        # or: cp docker/.env.example docker/.env && docker compose -f docker/docker-compose.yml up -d
open http://localhost:6006
```

Point client repos at `http://localhost:6006`. For the layout used by e.g. matsci_agent, this
matches `configs/local.yaml → phoenix.endpoint`.

## Install the runner

```bash
uv pip install -e ".[llm,dev]"
```

## Configure a suite

`evaluators/example.yaml` (shipped) declares a `llm-baseline` suite: it selects LLM spans from
the last 6h, runs three evaluators (`span_status`, `regex_match`, `llm_judge`), and applies
pass-rate thresholds. Env overrides use `EVAL_SERVICE_PHOENIX__ENDPOINT`, etc.

## Run

```bash
eval-service health   -c evaluators/example.yaml
eval-service run      -c evaluators/example.yaml
eval-service gate     -c evaluators/example.yaml --json
```

`gate` exits non-zero on any threshold failure — that is the CI signal.

## CI/CD gate

`.github/workflows/example-gate.yml` shows the pattern for a *client* repo: run its eval
workload (which emits spans to Phoenix), then invoke `eval-service gate`. Copy into the client
repo and adjust the workload step.

## Adding an evaluator

Subclass `Evaluator`, decorate with `@register_evaluator("your_kind")`, accept params via
`__init__`, return `EvaluatorResult(span_id, label, score, explanation)` per input row. It is
now selectable from any suite YAML as `kind: your_kind`.
