"""Run configuration (one YAML per run). See configs/*.yaml."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


# Where each provider lives, and which env var holds its key. `openai_compat` speaks the
# /chat/completions dialect, which both Google and OpenAI serve, so one adapter covers a
# Gemini judge (family-preference control) and a GPT judge (leaderboard comparability).
PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "anthropic": {
        "api_key_env": "ANTHROPIC_API_KEY",
        "base_url": "",
    },
    "gemini": {
        "api_key_env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
    },
    "openai": {
        "api_key_env": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1/",
    },
}

# Providers served by the OpenAI-compatible adapter rather than the Anthropic SDK.
OPENAI_COMPAT_PROVIDERS = ("gemini", "openai")


class ModelConfig(BaseModel):
    name: str
    provider: Literal["anthropic", "gemini", "openai"] = "anthropic"
    api_key_env: str | None = None              # defaults per provider, see PROVIDER_DEFAULTS
    base_url: str | None = None                 # defaults per provider; set for a proxy
    max_tokens: int = 2048
    temperature: float = 0.0
    thinking_budget_tokens: int | None = None   # anthropic: set to enable extended thinking
    # openai_compat: OpenAI's reasoning knob. Gemini bills thinking tokens as OUTPUT, so
    # leaving this unset on a judge silently multiplies both cost and requests-per-day.
    # "none" fully disables thinking on Gemini 2.5; Gemini 3.x and 2.5 Pro cannot turn it
    # off at all, and the adapter downgrades to "minimal" when the API says so.
    reasoning_effort: str | None = "none"
    extra: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _fill_provider_defaults(self) -> "ModelConfig":
        defaults = PROVIDER_DEFAULTS[self.provider]
        if self.api_key_env is None:
            self.api_key_env = defaults["api_key_env"]
        if self.base_url is None:
            self.base_url = defaults["base_url"] or None
        return self

    @property
    def uses_openai_compat(self) -> bool:
        return self.provider in OPENAI_COMPAT_PROVIDERS

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env or "")


class GraderConfig(BaseModel):
    type: Literal["deterministic", "llm_judge"] = "deterministic"
    model: ModelConfig | None = None
    max_workers: int = 8
    # Self-consistency judging: grade each rubric item `judge_samples` times and take the
    # majority verdict. Targets the ~19% inter-judge disagreement that is the dominant
    # error source. Cost scales linearly, so 1 (the published behaviour) stays the default.
    judge_samples: int = 1
    judge_temperature: float | None = None    # None -> 0.0 at k=1, 1.0 at k>1


class RunConfig(BaseModel):
    benchmark: str
    subset: str | list[str] | None = None
    sample_size: int | None = None
    seed: int = 0
    models_under_test: list[ModelConfig]
    grader: GraderConfig = Field(default_factory=GraderConfig)
    concurrency: int = 8
    max_agent_steps: int = 15                 # medagentbench only
    data_dir: Path = Path("data")
    output_dir: Path = Path("results")
    cache_responses: bool = True
    # Cost controls
    max_spend_usd: float | None = None        # hard stop; partial results are still written
    prompt_caching: bool = True               # cache large repeated prefixes (judge, tool list)
    pricing: dict[str, Any] = Field(default_factory=dict)   # per-model price overrides, $/MTok
    cache_path: Path | None = None            # defaults to <data_dir>/response_cache.sqlite
    report_title: str | None = None

    # benchmark-plugin knobs (read via getattr by the plugin factories)
    prompt_style: str | None = None           # medcalcbench: json_cot | tagged
    interaction_mode: str | None = None       # medagentbench: text (official) | tools
    loader_options: dict[str, Any] = Field(default_factory=dict)
    grader_options: dict[str, Any] = Field(default_factory=dict)
    env_options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("models_under_test")
    @classmethod
    def _non_empty(cls, v):
        if not v:
            raise ValueError("models_under_test must contain at least one model")
        return v

    @classmethod
    def from_yaml(cls, path: str | Path) -> "RunConfig":
        with open(path) as f:
            raw = yaml.safe_load(f) or {}
        return cls.model_validate(raw)

    def resolved_cache_path(self) -> Path:
        return self.cache_path or (self.data_dir / "response_cache.sqlite")
