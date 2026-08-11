#!/usr/bin/env python3
"""Build a self-contained HTML report for an ablation run.

    python3 scripts/build_ablation_report.py results/ablation/noteblind
    python3 scripts/build_ablation_report.py results/ablation/convention

Reads `per_item.jsonl`, `responses.jsonl` and `summary.json` from the run
directory and writes `report.html` next to them. No API calls, no dependencies --
re-render as often as you like for free.

Every row expands to the verbatim prompt both conditions received, the model's
full reasoning, and its parsed answer, so any grading decision can be checked by
hand against what the model actually said.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.medcalcbench.loader import MedCalcBenchLoader  # noqa: E402
from evalkit.benchmarks.medcalcbench.prompts import build_prompt  # noqa: E402

# condition key -> (prompt style, human label)
LAYOUTS = {
    "noteblind": [
        ("full", "json_cot", "full · 标准 benchmark(带病历)"),
        ("blind", "noteblind", "blind · 去掉病历的对照"),
    ],
    "convention": [
        ("baseline", "json_cot", "baseline · 原始 prompt"),
        ("treatment", "convention", "treatment · 加了约定说明"),
    ],
}


def esc(s) -> str:
    return html.escape(str(s))


def split_response(text: str) -> tuple[str, str | None]:
    """Return (reasoning, parsed answer) from a raw completion."""
    if not text:
        return "(no response)", None
    try:
        obj = json.loads(text)
        reasoning, answer = obj.get("step_by_step_thinking", ""), obj.get("answer")
    except Exception:  # noqa: BLE001 - fenced / truncated JSON is expected
        m = re.search(r'"step_by_step_thinking"\s*:\s*"(.*?)",\s*"answer"', text, re.S)
        reasoning = m.group(1) if m else text
        m2 = re.search(r'"answer"\s*:\s*"?([^",}]*)', text)
        answer = m2.group(1) if m2 else None
    try:
        reasoning = reasoning.encode().decode("unicode_escape", errors="ignore")
    except Exception:  # noqa: BLE001
        pass
    return reasoning or text, answer


CSS = """
body{font:14px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;margin:24px;max-width:1200px;color:#111}
h1{font-size:20px;margin-bottom:4px}
.sum{background:#f6f7f9;border:1px solid #e3e5e8;border-radius:8px;padding:12px 16px;margin:14px 0}
.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:12px 0}
button,select{font:13px inherit;padding:5px 11px;border:1px solid #ccd0d5;background:#fff;border-radius:6px;cursor:pointer}
button:hover{background:#f2f4f6}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid #e6e8eb;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#fafbfc;position:sticky;top:0;cursor:pointer;user-select:none;white-space:nowrap}
th:hover{background:#f0f2f4}
th .arw{color:#0b62c4;font-size:11px}
tbody.pass>tr:first-child,tbody.FIXED>tr:first-child{background:#f0fbf3}
tbody.fail>tr:first-child,tbody.BROKE>tr:first-child{background:#fdf2f2}
.ok{color:#1a7f37;font-weight:700}.no{color:#c0392b;font-weight:700}
details{margin:6px 0}summary{cursor:pointer;color:#0b62c4;font-size:13px}
pre{white-space:pre-wrap;background:#fbfbfc;border:1px solid #eceef1;border-radius:6px;
    padding:10px;font-size:12px;max-height:440px;overflow:auto}
.mono{font-family:ui-monospace,Menlo,monospace}
.tag{font-size:11px;font-weight:700;padding:2px 7px;border-radius:10px;white-space:nowrap}
.pass .tag{background:#1a7f37;color:#fff}.fail .tag{background:#c0392b;color:#fff}
.FIXED .tag{background:#1a7f37;color:#fff}.BROKE .tag{background:#c0392b;color:#fff}
.both-ok .tag{background:#dfe3e8;color:#444}.both-fail .tag{background:#eceff2;color:#666}
tbody.hide{display:none}
"""

JS = """
const tbl=document.getElementById('t');
const bodies=()=>Array.from(tbl.querySelectorAll('tbody'));
let sortState={};
function sortBy(col){
  const dir = sortState[col]==='asc' ? 'desc' : 'asc';
  sortState={[col]:dir};
  document.querySelectorAll('th .arw').forEach(a=>a.textContent='');
  const th=document.querySelector(`th[data-col="${col}"] .arw`);
  if(th) th.textContent = dir==='asc'?'▲':'▼';
  const rows=bodies();
  rows.sort((a,b)=>{
    let x=a.dataset[col]??'', y=b.dataset[col]??'';
    const nx=parseFloat(x), ny=parseFloat(y);
    let c;
    if(!isNaN(nx)&&!isNaN(ny)&&x!==''&&y!=='') c = nx-ny;
    else c = String(x).localeCompare(String(y));
    return dir==='asc'? c : -c;
  });
  rows.forEach(r=>tbl.appendChild(r));
}
function setAll(open){document.querySelectorAll('details').forEach(d=>d.open=open);}
function filt(v){
  bodies().forEach(b=>{ b.classList.toggle('hide', v!=='all' && b.dataset.status!==v); });
}
document.querySelectorAll('th[data-col]').forEach(th=>{
  th.addEventListener('click',()=>sortBy(th.dataset.col));
});
"""


def build(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    items = [json.loads(l) for l in open(run_dir / "per_item.jsonl") if l.strip()]
    recs = [json.loads(l) for l in open(run_dir / "responses.jsonl") if l.strip()]
    summary = json.load(open(run_dir / "summary.json"))
    by_resp = {(r["example_id"], r["condition"]): r for r in recs}

    experiment = summary.get("experiment") or ("noteblind" if "full" in items[0] else "convention")
    layout = LAYOUTS[experiment]
    ka, kb = layout[0][0], layout[1][0]

    examples = {
        e.id: e for e in MedCalcBenchLoader(data_file="medcalc_verified_test.csv").load(Path("data"))
    }

    def status(i):
        a, b = i[ka]["passed"], i[kb]["passed"]
        if experiment == "noteblind":
            return "pass" if a else "fail"
        if not a and b:
            return "FIXED"
        if a and not b:
            return "BROKE"
        return "both-ok" if a else "both-fail"

    hd = summary["headline"]
    out = [f"<!doctype html><meta charset=utf-8><title>{esc(experiment)} report</title><style>{CSS}</style>"]
    out.append(f"<h1>MedCalc-Bench · {esc(experiment)} · {esc(summary['model'])} · n={summary['n_items']}</h1>")

    if experiment == "noteblind":
        out.append(
            f"<div class=sum><b>{esc(layout[0][2])}</b> {hd['acc_full']:.3f} &nbsp;·&nbsp; "
            f"<b>{esc(layout[1][2])}</b> {hd['acc_blind_empirical_floor']:.3f}<br>"
            f"全 1,100 行统计猜测下限 {hd['statistical_floor_full_split']:.3f} · "
            f"花费 ${summary['spend']['usd']:.4f}<br>"
            f"<small>30 条抽自 <b>1,100 行</b>(Verified 完整测试集),按 output_type 分层、固定种子,"
            f"ID 锁定在 sample.json。</small></div>"
        )
        opts = [("all", "全部"), ("pass", "只看对的"), ("fail", "只看错的")]
    else:
        c = summary["mcnemar"]["contingency"]
        out.append(
            f"<div class=sum><b>{esc(layout[0][2])}</b> {hd['acc_baseline']:.3f} &nbsp;·&nbsp; "
            f"<b>{esc(layout[1][2])}</b> {hd['acc_treatment']:.3f} &nbsp;·&nbsp; "
            f"<b>delta</b> {hd['delta']:+.3f}<br>"
            f"两边都对 {c['both_correct']} · 修好 {c['treatment_only']} · 弄坏 {c['baseline_only']} · "
            f"两边都错 {c['neither']} · p={summary['mcnemar']['p_value']:.3g} · "
            f"花费 ${summary['spend']['usd']:.4f}<br>"
            f"<small>40 条抽自 <b>242 行</b>受影响的行(占全部 1,100 行的 22%)。</small></div>"
        )
        opts = [("all", "全部"), ("FIXED", "只看修好的"), ("BROKE", "只看弄坏的"),
                ("both-fail", "两边都错"), ("both-ok", "两边都对")]

    sel = "".join(f'<option value="{v}">{esc(t)}</option>' for v, t in opts)
    out.append(
        "<div class=bar>"
        "<button onclick='setAll(true)'>全部展开</button>"
        "<button onclick='setAll(false)'>全部收起</button>"
        f"<span style='margin-left:8px'>筛选:</span><select onchange='filt(this.value)'>{sel}</select>"
        "<span style='color:#777;font-size:12px;margin-left:8px'>点表头可排序</span>"
        "</div>"
    )

    cols = [("status", "结果"), ("calc", "计算器"), ("cat", "类别"), ("otype", "类型"),
            ("gt", "标准答案"), ("a", layout[0][0]), ("b", layout[1][0])]
    out.append("<table id=t><thead><tr>"
               + "".join(f'<th data-col="{c}">{esc(t)} <span class=arw></span></th>' for c, t in cols)
               + "</tr></thead>")

    for i in items:
        eid = i["example_id"]
        st = status(i)
        ex = examples[eid]
        sys_a, msg_a = build_prompt(ex, layout[0][1])
        sys_b, msg_b = build_prompt(ex, layout[1][1])
        ra, aa = split_response(by_resp.get((eid, ka), {}).get("text", ""))
        rb, ab = split_response(by_resp.get((eid, kb), {}).get("text", ""))
        cls_a = "ok" if i[ka]["passed"] else "no"
        cls_b = "ok" if i[kb]["passed"] else "no"
        label = {"pass": "对", "fail": "错"}.get(st, st)

        out.append(
            f'<tbody class="{st}" data-status="{st}" data-calc="{esc(i["calculator_name"])}" '
            f'data-cat="{esc(i["category"])}" data-otype="{esc(i["output_type"])}" '
            f'data-gt="{esc(i["ground_truth"])}" data-a="{1 if i[ka]["passed"] else 0}" '
            f'data-b="{1 if i[kb]["passed"] else 0}">'
            f'<tr><td><span class=tag>{esc(label)}</span></td>'
            f'<td>{esc(i["calculator_name"])}<br><small class=mono>{esc(eid)}</small></td>'
            f'<td>{esc(i["category"])}</td><td>{esc(i["output_type"])}</td>'
            f'<td class=mono><b>{esc(i["ground_truth"])}</b></td>'
            f'<td class="mono {cls_a}">{esc(str(i[ka]["answer"])[:56])}</td>'
            f'<td class="mono {cls_b}">{esc(str(i[kb]["answer"])[:56])}</td></tr>'
            f'<tr><td colspan={len(cols)}>'
            f"<details><summary>▸ prompt · {esc(layout[0][2])}</summary>"
            f"<pre>[SYSTEM]\n{esc(sys_a)}\n\n[USER]\n{esc(msg_a[0]['content'])}</pre></details>"
            f"<details><summary>▸ 模型推理 + 答案 · {esc(layout[0][0])}</summary>"
            f"<pre>{esc(ra)}\n\n===> answer: {esc(aa)}</pre></details>"
            f"<details><summary>▸ prompt · {esc(layout[1][2])}</summary>"
            f"<pre>[SYSTEM]\n{esc(sys_b)}\n\n[USER]\n{esc(msg_b[0]['content'])}</pre></details>"
            f"<details><summary>▸ 模型推理 + 答案 · {esc(layout[1][0])}</summary>"
            f"<pre>{esc(rb)}\n\n===> answer: {esc(ab)}</pre></details>"
            f"</td></tr></tbody>"
        )

    out.append(f"</table><script>{JS}</script>")
    dest = run_dir / "report.html"
    dest.write_text("\n".join(out), encoding="utf-8")
    return dest


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results/ablation/noteblind")
    p = build(target)
    print(f"wrote {p} ({p.stat().st_size:,} bytes)")
