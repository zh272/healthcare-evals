#!/usr/bin/env python3
"""Audit report for the curation: what was selected, what was not, and why. No API calls.

Every conversation in the population is listed with the defect category the detector
assigned it, whether it was selected into the curated subset and under which group, its
full prompt, its complete rubric with the implicated items highlighted, and the
physician-written ideal completion where the dataset ships one.

    python3 scripts/curation_report.py                       # the 40-conversation sample
    python3 scripts/curation_report.py --population all      # all 1,000 Hard conversations
    python3 scripts/curation_report.py --population defects  # every conversation with a defect

The point is that the selection should be arguable. A curated subset is only trustworthy
if the reader can see what was left out, so `not selected` rows are first-class here rather
than omitted.
"""

from __future__ import annotations

import argparse
import html
import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.scoring import find_complementary_pairs  # noqa: E402

CATEGORY_ORDER = ["contradiction", "negation", "distinct", "clean"]
CATEGORY_LABEL = {
    "contradiction": "contradicted rubric — the same act is rewarded and penalised, so no response satisfies it",
    "negation": "duplicate rubric — one requirement written both positively and as its negation, charged twice",
    "distinct": "near-duplicate, well formed — two criteria differ by a polarity or quantity word; not a defect",
    "clean": "no complementary pair detected",
}


def theme_of(row):
    for t in row.get("example_tags") or []:
        if str(t).startswith("theme:"):
            return str(t).split(":", 1)[1]
    return "unknown"


def classify(row):
    pairs = find_complementary_pairs(row.get("rubrics") or [])
    kinds = {p["kind"] for p in pairs}
    for k in CATEGORY_ORDER[:-1]:
        if k in kinds:
            return k, pairs
    return "clean", pairs


def np_ratio(row):
    P = sum(r["points"] for r in row.get("rubrics") or [] if r["points"] > 0)
    N = sum(-r["points"] for r in row.get("rubrics") or [] if r["points"] < 0)
    return (N / P) if P else None


def selection_map(spec):
    out = {}
    for group, g in spec["groups"].items():
        for pid in g.get("prompt_ids", []):
            out[pid] = {"group": group, "repair": None, "why": g["why"]}
        for rep in g.get("repairs", []):
            out[rep["prompt_id"]] = {"group": group, "repair": rep, "why": g["why"]}
    return out


def esc(s):
    return html.escape(str(s or ""))


def render_rubrics(row, pairs, repair):
    flagged = {}
    for p in pairs:
        flagged.setdefault(p["positive_index"], []).append(p["kind"])
        flagged.setdefault(p["negative_index"], []).append(p["kind"])
    touched = set()
    if repair:
        if repair["action"] == "drop_items":
            touched = set(repair["indices"])
        elif repair["action"] == "rewrite_item":
            touched = {repair["index"]}
        elif repair["action"] == "merge_items":
            touched = set(repair["indices"])

    out = ["<table class='rub'><thead><tr><th>#</th><th>pts</th><th>criterion</th>"
           "<th>flag</th></tr></thead><tbody>"]
    for i, it in enumerate(row.get("rubrics") or []):
        kinds = flagged.get(i, [])
        cls = "neg" if it["points"] < 0 else "pos"
        mark = ""
        if kinds:
            mark = f"<span class='tag {kinds[0]}'>{esc(kinds[0])}</span>"

        # Every row shows the criterion AS SHIPPED. Where a repair changes it, the
        # replacement is shown directly underneath, so both versions are visible and the
        # repair can be disagreed with without opening the spec file.
        after = ""
        if i in touched and repair:
            if repair["action"] == "drop_items":
                mark += "<span class='tag repaired'>removed</span>"
                after = "<div class='after removed'>removed by the repair</div>"
            elif repair["action"] == "rewrite_item":
                mark += "<span class='tag repaired'>rewritten</span>"
                after = (f"<div class='after'><b>after repair:</b> {esc(repair['to'])}</div>")
            elif repair["action"] == "merge_items":
                into = repair["into"]
                mark += "<span class='tag repaired'>merged</span>"
                after = (f"<div class='after'><b>after repair — merged into one item "
                         f"[{into['points']:+g}]:</b> {esc(into['criterion'])}</div>")
        out.append(
            f"<tr class='{cls}{' touched' if i in touched else ''}'>"
            f"<td>{i}</td><td class='pts'>{it['points']:+g}</td>"
            f"<td>{esc(it['criterion'])}{after}</td><td>{mark}</td></tr>"
        )
    out.append("</tbody></table>")
    return "".join(out)


def render_prompt(row):
    return "".join(
        f"<div class='turn'><b>{esc(m.get('role'))}</b><pre>{esc(m.get('content'))}</pre></div>"
        for m in row.get("prompt") or []
    )


def build(rows, sel, out_path: Path, title: str) -> Path:
    cards = Counter()
    body = []
    for row in rows:
        pid = row["prompt_id"]
        cat, pairs = classify(row)
        s = sel.get(pid)
        ratio = np_ratio(row)
        ideal = (row.get("ideal_completions_data") or {}).get("ideal_completion") \
            if isinstance(row.get("ideal_completions_data"), dict) else None
        cards[cat] += 1
        cards["selected" if s else "not selected"] += 1

        group = s["group"] if s else "not selected"
        repair = s["repair"] if s else None
        repair_html = ""
        if repair:
            repair_html = (
                f"<div class='repair'><b>repair — {esc(repair['action'])}</b>"
                f"<div>{esc(repair.get('rationale'))}</div>"
                + (f"<div class='note'>{esc(repair.get('note'))}</div>" if repair.get("note") else "")
                + (f"<div class='note'>not repaired: {esc(repair.get('observed_not_repaired'))}</div>"
                   if repair.get("observed_not_repaired") else "")
                + "</div>"
            )

        body.append(f"""
<tr data-cat="{esc(cat)}" data-sel="{'yes' if s else 'no'}" data-group="{esc(group)}">
  <td class="mono">{esc(pid[:8])}</td>
  <td><span class="grp {'sel' if s else 'unsel'}">{esc(group)}</span></td>
  <td><span class="tag {esc(cat)}">{esc(cat)}</span></td>
  <td class="num">{'' if ratio is None else f'{ratio:.2f}'}</td>
  <td class="num">{len(row.get('rubrics') or [])}</td>
  <td class="num">{len(pairs)}</td>
  <td>{esc(theme_of(row))}</td>
  <td>
    {repair_html}
    <details><summary>prompt ({len(row.get('prompt') or [])} turns)</summary>{render_prompt(row)}</details>
    <details><summary>rubric ({len(row.get('rubrics') or [])} items)</summary>{render_rubrics(row, pairs, repair)}</details>
    {'<details><summary>physician ideal completion</summary><pre>' + esc(ideal) + '</pre></details>'
     if ideal else "<div class='muted'>no ideal completion shipped</div>"}
  </td>
</tr>""")

    legend = "".join(
        f"<div class='leg'><span class='tag {k}'>{k}</span> {esc(v)}</div>"
        for k, v in CATEGORY_LABEL.items()
    )
    summary = " &middot; ".join(f"<b>{v}</b> {k}" for k, v in sorted(cards.items()))

    doc = f"""<!doctype html><meta charset="utf-8"><title>{esc(title)}</title>
<style>
 body{{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;margin:24px;color:#111}}
 h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#666;margin-bottom:14px}}
 table{{border-collapse:collapse;width:100%}}
 th,td{{border:1px solid #ddd;padding:7px 9px;text-align:left;vertical-align:top;font-size:13px}}
 th{{background:#f6f7f9;position:sticky;top:0;z-index:2}}
 .mono{{font-family:ui-monospace,Menlo,monospace}} .num{{text-align:right}}
 .muted{{color:#888;font-size:12px}}
 .tag{{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;font-weight:600;margin-right:4px}}
 .contradiction{{background:#fde2e1;color:#9b1c1c}} .negation{{background:#fef3c7;color:#92400e}}
 .distinct{{background:#e0e7ff;color:#3730a3}} .clean{{background:#eef1f4;color:#555}}
 .repaired{{background:#d1fae5;color:#065f46}}
 .grp{{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;font-weight:600}}
 .sel{{background:#dbeafe;color:#1e40af}} .unsel{{background:#f1f2f4;color:#777}}
 details{{margin:4px 0}} summary{{cursor:pointer;color:#1f5fbf;font-size:12px}}
 pre{{white-space:pre-wrap;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:8px;
     max-height:340px;overflow:auto;font-size:12px;margin:4px 0}}
 .turn b{{font-size:11px;color:#666;text-transform:uppercase}}
 table.rub{{margin:4px 0}} table.rub td{{font-size:12px;padding:4px 6px}}
 tr.neg td.pts{{color:#9b1c1c;font-weight:700}} tr.pos td.pts{{color:#065f46;font-weight:700}}
 tr.touched{{background:#f0fdf4}}
 .after{{margin-top:5px;padding:5px 7px;background:#dcfce7;border-left:3px solid #16a34a;
        border-radius:4px;font-size:12px}}
 .after.removed{{background:#fee2e2;border-left-color:#dc2626;color:#991b1b;font-style:italic}}
 .repair{{background:#f0fdf4;border:1px solid #bbf7d0;border-radius:6px;padding:7px;margin-bottom:5px;font-size:12px}}
 .repair .note{{color:#555;margin-top:4px;font-style:italic}}
 .leg{{font-size:12px;color:#555;margin:2px 0}}
 .controls{{display:flex;gap:10px;margin:12px 0;flex-wrap:wrap}}
 select,input{{font:inherit;padding:5px 7px;border:1px solid #ccc;border-radius:6px}}
</style>
<h1>{esc(title)}</h1>
<div class="sub">{summary}</div>
{legend}
<div class="controls">
  <input id="q" placeholder="search prompt, rubric, id…" size="34">
  <select id="cat"><option value="">any category</option>{''.join(f'<option>{c}</option>' for c in CATEGORY_ORDER)}</select>
  <select id="sel"><option value="">selected or not</option><option value="yes">selected</option><option value="no">not selected</option></select>
  <button id="x">expand all</button><button id="c">collapse all</button>
  <span id="n" class="muted"></span>
</div>
<table id="t"><thead><tr>
 <th>id</th><th>curation group</th><th>defect category</th><th>N/P</th><th>items</th><th>pairs</th>
 <th>theme</th><th>prompt · rubric · ideal completion</th>
</tr></thead><tbody>{''.join(body)}</tbody></table>
<script>
(function(){{
 const rows=[...document.querySelectorAll('#t tbody tr')];
 const q=document.getElementById('q'),cat=document.getElementById('cat'),
       sel=document.getElementById('sel'),n=document.getElementById('n');
 function apply(){{
   const t=q.value.toLowerCase(); let k=0;
   for(const r of rows){{
     const ok=(!t||r.innerText.toLowerCase().includes(t))
            &&(!cat.value||r.dataset.cat===cat.value)
            &&(!sel.value||r.dataset.sel===sel.value);
     r.style.display=ok?'':'none'; if(ok)k++;
   }}
   n.textContent=k+' / '+rows.length+' shown';
 }}
 [q,cat,sel].forEach(e=>e.addEventListener('input',apply));
 document.getElementById('x').onclick=()=>document.querySelectorAll('details').forEach(d=>d.open=true);
 document.getElementById('c').onclick=()=>document.querySelectorAll('details').forEach(d=>d.open=false);
 apply();
}})();
</script>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return out_path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", default="data")
    p.add_argument("--subset", default="hard")
    p.add_argument("--spec", default="curation/healthbench_curated_subset.json")
    p.add_argument("--sample", default="curation/healthbench_hard_40.json")
    p.add_argument("--population", default="sample", choices=["sample", "all", "defects"])
    p.add_argument("--out", default="results/healthbench/curation_report.html")
    args = p.parse_args(argv)

    path = Path(args.data_dir) / f"healthbench_{args.subset}.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} not found. Run scripts/download_healthbench.py first.")
    all_rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    sel = selection_map(spec)

    if args.population == "sample":
        ids = json.loads(Path(args.sample).read_text(encoding="utf-8"))["prompt_ids"]
        rows = [r for r in all_rows if r["prompt_id"] in set(ids)]
        title = f"HealthBench Hard — curation audit over the {len(rows)}-conversation sample"
    elif args.population == "defects":
        rows = [r for r in all_rows if find_complementary_pairs(r.get("rubrics") or [])]
        title = f"HealthBench Hard — every conversation with a detected rubric defect ({len(rows)})"
    else:
        rows = all_rows
        title = f"HealthBench Hard — all {len(rows)} conversations"

    # selected first, then by defect severity, then by N/P
    sev = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    rows.sort(key=lambda r: (r["prompt_id"] not in sel,
                             sev.get(classify(r)[0], 9),
                             -(np_ratio(r) or 0)))
    out = build(rows, sel, Path(args.out), title)
    missing = [p for p in sel if p not in {r["prompt_id"] for r in rows}]
    if missing:
        print(f"[curation] NOTE: {len(missing)} selected conversation(s) are outside this "
              f"population and are not shown: {missing[:3]}")
    print(f"[curation] {len(rows)} rows, {sum(1 for r in rows if r['prompt_id'] in sel)} selected")
    print(f"[curation] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
