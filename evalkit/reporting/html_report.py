"""Single reusable HTML report, driven by raw_results.jsonl + per-benchmark renderers."""

from __future__ import annotations

import json
from datetime import datetime
from html import escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..core.registry import Renderers
from ..core.types import RunRecord

_TEMPLATE_DIR = Path(__file__).parent / "templates"


def _default_input(ex) -> str:
    return f"<pre>{escape(json.dumps(ex.input, indent=2)[:4000])}</pre>"


def _default_output(tr) -> str:
    return f"<details><summary>Model output</summary><pre>{escape(tr.final_text or tr.error or '')}</pre></details>"


def _default_grade(g) -> str:
    return f"<pre>{escape(json.dumps(g.details, indent=2, default=str)[:4000])}</pre>"


class Reporter:
    def __init__(self, renderers: Renderers | None = None, primary_strata: str = "category"):
        r = renderers or Renderers()
        self.render_input = r.input or _default_input
        self.render_output = r.output or _default_output
        self.render_grade = r.grade or _default_grade
        self.primary_strata = primary_strata
        # autoescape on by default; renderer output is marked |safe in the template
        # and each renderer is responsible for escaping its own content.
        self.env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)

    def build(
        self,
        records_by_model: dict[str, list[RunRecord]],
        summaries: list[dict],
        benchmark: str,
        out_path: Path,
        title: str | None = None,
        notes: str = "",
        config_snapshot: dict | None = None,
    ) -> Path:
        models = list(records_by_model.keys())

        # index: example_id -> {model -> record}, preserving first model's order
        order: list[str] = []
        index: dict[str, dict[str, RunRecord]] = {}
        for m in models:
            for rec in records_by_model[m]:
                if rec.example.id not in index:
                    index[rec.example.id] = {}
                    order.append(rec.example.id)
                index[rec.example.id][m] = rec

        rows = []
        for ex_id in order:
            per_model = index[ex_id]
            any_rec = next(iter(per_model.values()))
            rows.append(
                {
                    "id": ex_id,
                    "category": str(any_rec.example.metadata.get(self.primary_strata, "")),
                    "input_html": self.render_input(any_rec.example),
                    "cells": [
                        {
                            "model": m,
                            "present": m in per_model,
                            "output_html": self.render_output(per_model[m].trace) if m in per_model else "",
                            "grade_html": self.render_grade(per_model[m].grade) if m in per_model else "",
                            "score": per_model[m].grade.score if m in per_model else None,
                            "passed": per_model[m].grade.passed if m in per_model else None,
                        }
                        for m in models
                    ],
                }
            )

        strata_keys = sorted({k for s in summaries for k in s.get("breakdowns", {})})
        html = self.env.get_template("report.html.j2").render(
            title=title or f"{benchmark} report",
            benchmark=benchmark,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            models=models,
            summaries=summaries,
            summaries_by_model={s["model"]: s for s in summaries},
            strata_keys=strata_keys,
            rows=rows,
            categories=sorted({r["category"] for r in rows}),
            notes=notes,
            config_snapshot=json.dumps(config_snapshot or {}, indent=2, default=str),
        )
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8")
        return out_path


def load_records(path: Path) -> list[RunRecord]:
    with open(path, encoding="utf-8") as f:
        return [RunRecord.from_dict(json.loads(ln)) for ln in f if ln.strip()]
