from pathlib import Path

from eval_service.config import EvalServiceConfig, load_config


def test_example_config_loads() -> None:
    cfg = load_config(Path(__file__).resolve().parents[1] / "evaluators" / "example.yaml")
    assert isinstance(cfg, EvalServiceConfig)
    assert cfg.suites, "expected at least one suite"
    suite = cfg.suites[0]
    assert suite.name == "llm-baseline"
    assert {e.kind for e in suite.evaluators} == {"span_status", "regex_match", "llm_judge"}
    assert any(t.metric == "helpfulness" for t in suite.thresholds)


def test_endpoint_no_trailing_slash() -> None:
    cfg = EvalServiceConfig.model_validate({"phoenix": {"endpoint": "http://phoenix:6006/"}})
    assert str(cfg.phoenix.endpoint).rstrip("/") == "http://phoenix:6006"
