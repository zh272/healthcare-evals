"""Benchmark registry: name -> (loader, executor, grader, env, renderers).

Adding a benchmark = implement a DataLoader + Grader (+ Executor/Environment if the
existing ones don't fit), then `register(BenchmarkPlugin(...))` here. Nothing else in
the framework changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .dataloader import DataLoader
from .environment import Environment
from .executor import Executor
from .grader import Grader
from .model import Model
from .types import Example, ExecutionTrace, GradeResult


@dataclass
class Renderers:
    """HTML snippets for the report. Defaults are generic; plugins override."""

    input: Callable[[Example], str] | None = None
    output: Callable[[ExecutionTrace], str] | None = None
    grade: Callable[[GradeResult], str] | None = None


@dataclass
class BenchmarkPlugin:
    name: str
    loader_factory: Callable[..., DataLoader]
    executor_factory: Callable[..., Executor]
    grader_factory: Callable[..., Grader]
    env_factory: Callable[..., Environment] | None = None
    strata_keys: list[str] = field(default_factory=list)   # metadata keys for breakdowns
    sampling_key: str = "category"                         # metadata key for stratified sampling
    renderers: Renderers = field(default_factory=Renderers)
    notes: str = ""                                        # caveats surfaced in the report footer
    # Optional: a benchmark whose official metric isn't "mean of per-example scores"
    # supplies its own aggregator here (HealthBench clips the mean, not each example).
    aggregator_factory: Callable[..., object] | None = None


_REGISTRY: dict[str, BenchmarkPlugin] = {}


def register(plugin: BenchmarkPlugin) -> None:
    _REGISTRY[plugin.name] = plugin


def get(name: str) -> BenchmarkPlugin:
    if name not in _REGISTRY:
        _load_builtin(name)
    if name not in _REGISTRY:
        raise KeyError(f"unknown benchmark '{name}'; registered: {sorted(_REGISTRY)}")
    return _REGISTRY[name]


def available() -> list[str]:
    for n in ("medcalcbench", "healthbench", "medagentbench"):
        try:
            _load_builtin(n)
        except Exception:
            pass
    return sorted(_REGISTRY)


def _load_builtin(name: str) -> None:
    """Import built-in plugins lazily so optional deps (docker) stay optional."""
    import importlib

    module = {
        "medcalcbench": "evalkit.benchmarks.medcalcbench",
        "healthbench": "evalkit.benchmarks.healthbench",
        "medagentbench": "evalkit.benchmarks.medagentbench",
    }.get(name)
    if module:
        importlib.import_module(module)


__all__ = [
    "BenchmarkPlugin",
    "Renderers",
    "register",
    "get",
    "available",
    "Model",
    "Grader",
]
