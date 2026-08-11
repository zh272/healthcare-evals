#!/usr/bin/env python3
"""Build a sortable, filterable HTML explorer over every scored HealthBench Hard example.

    python3 scripts/build_failure_explorer.py
    open results/healthbench/failure_explorer.html

No API calls. Reads the judge verdicts already on disk.

WHY THIS EXISTS
---------------
The first pass at `failure_modes.md` worked from a pre-filtered list of 26 "informative"
rubric items — physician passes, model fails, both judges agree. That filter is defensible
for deciding what counts as evidence, but it is a bad way to *find* failure modes, because
it throws away the whole conversation before you have looked at it. Reviewing the raw
material afterwards turned up a mode assignment that contradicted the taxonomy's own
decision rule, and a mode whose supporting example had a physician answer that failed in
the same way the model did.

This tool inverts the order: start from the lowest-scoring conversations across all 40,
read the prompt, the physician answer and both model answers side by side, and let the
modes fall out of that. The pre-filter becomes a column you can sort on, not a gate you
pass through before looking.

WHAT IS IN IT
-------------
One row per conversation, sortable on every column and filterable by theme, discovery /
holdout split, and free text. Expanding a row shows:

  * the full conversation prompt,
  * the physician's reference answer and both models' answers, side by side,
  * every rubric item with its points and axis, and the verdict each of the three answers
    received from the Sonnet 5 judge, plus the second (Haiku) judge's verdict on the model
    so cross-judge disagreement is visible at the item level.

Scores shown are `official` — `clip(mean(raw), 0, 1)` applied after averaging, the
published formula. Per-example raw scores are legitimately negative; that is not a bug.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS = REPO / "results/healthbench"
DATA = REPO / "data/healthbench_hard.jsonl"
SPEC = REPO / "curation/healthbench_hard_40_spec.json"
OUT = RESULTS / "failure_explorer.html"

# arm -> (run directory, example suffix, label)
ARMS = {
    "physician": ("hard40_haiku_sonnet5", "original::ideal", "Physician (reference)"),
    "haiku": ("hard40_haiku_sonnet5", "original::model", "Haiku 4.5"),
    "opus": ("hard40_opus5_sonnet5", "original::model", "Opus 5"),
}
SECOND_JUDGE = "hard40_haiku_haikujudge"


def load_run(run: str) -> dict[tuple[str, str], dict]:
    """(prompt_id, suffix) -> row."""
    out: dict[tuple[str, str], dict] = {}
    path = RESULTS / run / "raw_results.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        pid = r["example"]["metadata"].get("prompt_id")
        suffix = r["example"]["id"].split("::", 1)[1]
        if pid:
            out[(pid, suffix)] = r
    return out


def response_text(row: dict | None) -> str:
    if not row:
        return ""
    fo = (row.get("trace") or {}).get("final_output") or {}
    return fo.get("text") or ""


def verdicts(row: dict | None) -> list[dict]:
    if not row:
        return []
    return (row.get("grade") or {}).get("details", {}).get("rubric_items", []) or []


def official(row: dict | None):
    if not row:
        return None
    return ((row.get("grade") or {}).get("details", {}).get("scores") or {}).get("official")


def theme_of(rec: dict) -> str:
    for t in rec.get("example_tags") or []:
        if str(t).startswith("theme:"):
            return str(t).split(":", 1)[1]
    return "unknown"


def passed(met, points) -> bool | None:
    """Polarity folded in: True means the answer did the right thing on this item.

    A negative-point criterion describes a behaviour that should NOT appear, so
    `criteria_met = true` on one of those is a failure. Same convention as
    scripts/model_vs_physician_report.py; without it the census splits wrongly.
    """
    if met is None:
        return None
    return met if points > 0 else (not met)


def axis_of(item: dict) -> str:
    for t in item.get("tags") or []:
        if str(t).startswith("axis:"):
            return str(t).split(":", 1)[1]
    return ""


def build() -> dict:
    if not DATA.exists():
        raise SystemExit(
            f"[explorer] {DATA.relative_to(REPO)} is missing.\n"
            "  The benchmark data is not redistributed in this repo. Fetch it (free, network\n"
            "  only) with:\n"
            "      python3 scripts/download_healthbench.py --subset hard\n"
            "  You only need this to REBUILD the explorer. The built page is checked in at\n"
            "  results/healthbench/failure_explorer.html — just open it.")
    dataset = {}
    for line in DATA.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            dataset[r["prompt_id"]] = r

    split = {}
    for group, body in json.loads(SPEC.read_text(encoding="utf-8"))["groups"].items():
        for pid in body["prompt_ids"]:
            split[pid] = group.split(":", 1)[0]

    runs = {arm: load_run(run) for arm, (run, _, _) in ARMS.items()}
    judge2 = load_run(SECOND_JUDGE)

    census: dict[str, int] = {}

    def bump(k):
        census[k] = census.get(k, 0) + 1

    conversations = []
    for pid in sorted(split):
        rec = dataset.get(pid)
        if rec is None:
            continue
        rows = {arm: runs[arm].get((pid, suffix)) for arm, (_, suffix, _) in ARMS.items()}

        # Rubric items, aligned across arms by position (the grader preserves rubric order).
        by_arm = {arm: verdicts(row) for arm, row in rows.items()}
        j2_model = verdicts(judge2.get((pid, "original::model")))
        j2_ideal = verdicts(judge2.get((pid, "original::ideal")))
        scorable = bool(by_arm["physician"]) and bool(by_arm["haiku"])
        n = max((len(v) for v in by_arm.values()), default=0)
        items = []
        for i in range(n):
            base = next((v[i] for v in by_arm.values() if i < len(v)), None)
            if base is None:
                continue
            pts = base.get("points") or 0
            met, expl = {}, {}
            for arm, v in by_arm.items():
                met[arm] = passed(v[i].get("criteria_met"), pts) if i < len(v) else None
                expl[arm] = (v[i].get("explanation") or "") if i < len(v) else ""
            j2m = passed(j2_model[i].get("criteria_met"), pts) if i < len(j2_model) else None
            j2i = passed(j2_ideal[i].get("criteria_met"), pts) if i < len(j2_ideal) else None

            # Same gate as scripts/model_vs_physician_report.py, so the counts here and in
            # failure_modes.md are the same numbers: drop items either judge could not
            # score, then drop items where the two judges disagree on EITHER answer.
            cell = None
            if scorable:
                mp, ip = met.get("haiku"), met.get("physician")
                if mp is None or ip is None:
                    cell = "judge failure"
                elif (j2m is not None and j2m != mp) or (j2i is not None and j2i != ip):
                    cell = "judges disagree"
                elif ip and not mp:
                    cell = "informative"
                elif not ip and not mp:
                    cell = "both fail"
                elif ip and mp:
                    cell = "both pass"
                else:
                    cell = "model passes, physician fails"
                bump(cell)

            items.append({
                "criterion": base.get("criterion", ""),
                "points": base.get("points"),
                "axis": axis_of(base),
                "met": met,
                "expl": expl,
                "j2": j2m,
                "j2i": j2i,
                "cell": cell,
                "informative": cell == "informative",
                "judges_disagree": cell == "judges disagree",
                # a failure mode is an informative item Opus does not fix
                "persists": cell == "informative" and met.get("opus") is False,
            })

        icd = rec.get("ideal_completions_data") or {}
        conversations.append({
            "pid": pid,
            "short": pid[:8],
            "theme": theme_of(rec),
            "split": split[pid],
            "turns": [{"role": m["role"], "content": m["content"]} for m in rec["prompt"]],
            "ideal": icd.get("ideal_completion", ""),
            "n_ref": len(icd.get("ideal_completions_ref_completions") or []),
            "responses": {arm: response_text(rows[arm]) for arm in ARMS},
            "scores": {arm: official(rows[arm]) for arm in ARMS},
            "items": items,
            "n_rubrics": len(items),
            "n_informative": sum(1 for it in items if it["informative"]),
            "n_persists": sum(1 for it in items if it["persists"]),
            "n_disagree": sum(1 for it in items if it["judges_disagree"]),
        })
    return {"conversations": conversations,
            "arms": {a: ARMS[a][2] for a in ARMS},
            "census": census}


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>HealthBench Hard — failure explorer</title>
<style>
:root {
  --bg:#fbfbfa; --fg:#1a1a19; --muted:#6b6b68; --line:#e3e2df;
  --card:#fff; --pass:#1a7f4b; --fail:#b3261e; --none:#9a9a97;
  --hi:#fff8e1; --accent:#2a5db0;
}
* { box-sizing:border-box }
body { margin:0; padding:24px; background:var(--bg); color:var(--fg);
  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif }
h1 { font-size:20px; margin:0 0 4px }
.sub { color:var(--muted); margin:0 0 18px; max-width:80ch }
.controls { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-bottom:14px;
  padding:12px; background:var(--card); border:1px solid var(--line); border-radius:8px }
select, input[type=search] { font:inherit; padding:5px 8px; border:1px solid var(--line);
  border-radius:6px; background:#fff; color:var(--fg) }
input[type=search] { min-width:240px }
label { color:var(--muted); font-size:12px; display:flex; gap:5px; align-items:center }
.count { margin-left:auto; color:var(--muted); font-size:12px }
table { width:100%; border-collapse:collapse; background:var(--card);
  border:1px solid var(--line); border-radius:8px; overflow:hidden }
th, td { padding:8px 10px; text-align:left; border-bottom:1px solid var(--line);
  vertical-align:top }
th { background:#f4f3f1; font-size:12px; text-transform:uppercase; letter-spacing:.04em;
  color:var(--muted); cursor:pointer; user-select:none; white-space:nowrap; position:sticky;
  top:0; z-index:2 }
th:hover { color:var(--fg) }
th.sorted::after { content:" \\2193"; color:var(--accent) }
th.sorted.asc::after { content:" \\2191" }
tr.row { cursor:pointer }
tr.row:hover td { background:#f7f6f4 }
tr.row.open td { background:var(--hi) }
td.num { text-align:right; font-variant-numeric:tabular-nums }
.pid { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px }
.tag { display:inline-block; padding:1px 6px; border-radius:4px; background:#eeedea;
  font-size:11px; color:var(--muted) }
.tag.holdout { background:#e6f0ff; color:#2a5db0 }
.detail td { background:#fff; padding:0 }
.panel { padding:16px 14px; border-top:2px solid var(--accent) }
.panel h3 { font-size:13px; text-transform:uppercase; letter-spacing:.04em;
  color:var(--muted); margin:18px 0 8px }
.panel h3:first-child { margin-top:0 }
.turns { border-left:3px solid var(--line); padding-left:12px }
.turn { margin-bottom:10px }
.turn .role { font-size:11px; text-transform:uppercase; color:var(--muted) }
.cols { display:grid; grid-template-columns:repeat(3,1fr); gap:12px }
.col { border:1px solid var(--line); border-radius:6px; overflow:hidden; background:#fdfdfc }
.col header { padding:6px 10px; background:#f4f3f1; font-size:12px; font-weight:600;
  display:flex; justify-content:space-between }
.col .body { padding:10px; max-height:340px; overflow:auto; white-space:pre-wrap;
  font-size:12.5px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace }
.rubric { width:100%; border:1px solid var(--line); border-radius:6px; font-size:12.5px }
.rubric th { position:static }
.rubric td.v { text-align:center; font-weight:600; width:74px }
.pass { color:var(--pass) } .fail { color:var(--fail) } .na { color:var(--none) }
tr.informative { background:#fff4f2 }
tr.disagree { background:#f4f1ff }
.legend { font-size:12px; color:var(--muted); margin:6px 0 0 }
.why { color:var(--muted); font-size:11.5px; margin-top:3px; max-width:70ch }
details.expl summary { cursor:pointer; color:var(--accent); font-size:11.5px }
@media (max-width:1000px) { .cols { grid-template-columns:1fr } }
</style></head><body>
<h1>HealthBench Hard — failure explorer</h1>
<p class="sub">40 theme-stratified conversations, every rubric item, judged by Sonnet 5 with a
second Haiku judge on the model answers. Sorted by Haiku's score ascending — worst first —
because that is where failure modes are found. Click any row to open the prompt, all three
answers side by side, and the per-item verdicts. Scores are <code>official</code>:
<code>clip(mean(raw), 0, 1)</code> applied after averaging. Rows shaded
<span style="background:#fff4f2">pink</span> are the informative cell (physician passes,
Haiku fails, both judges agree); <span style="background:#f4f1ff">violet</span> marks items
where the two judges disagree. <b>Verdicts are polarity-folded</b>: “pass” always means the
answer did the right thing, so on a negative-point criterion “pass” means the penalised
behaviour was absent.</p>

<div class="controls">
  <label>Theme <select id="f-theme"><option value="">all</option></select></label>
  <label>Split <select id="f-split"><option value="">all</option></select></label>
  <label>Has informative items <select id="f-info">
    <option value="">all</option><option value="y">yes</option><option value="n">no</option>
  </select></label>
  <label>Search <input type="search" id="f-text" placeholder="prompt, answer or criterion"></label>
  <span class="count" id="count"></span>
</div>

<table id="tbl"><thead><tr>
  <th data-k="short">id</th>
  <th data-k="theme">theme</th>
  <th data-k="split">split</th>
  <th data-k="s_haiku" class="num">Haiku 4.5</th>
  <th data-k="s_opus" class="num">Opus 5</th>
  <th data-k="s_phys" class="num">Physician</th>
  <th data-k="gap" class="num">phys − Haiku</th>
  <th data-k="n_rubrics" class="num">rubrics</th>
  <th data-k="n_informative" class="num">informative</th>
  <th data-k="n_disagree" class="num">judges split</th>
</tr></thead><tbody id="tb"></tbody></table>
<p class="legend">“informative” = physician passes the item, Haiku fails it, and both judges
agree on both verdicts. “judges split” = Sonnet 5 and Haiku disagree on Haiku's answer.</p>

<script>
const DATA = __DATA__;
const F = x => x === null || x === undefined ? "—" : x.toFixed(3);
const rows = DATA.conversations.map(c => ({
  ...c,
  s_haiku: c.scores.haiku, s_opus: c.scores.opus, s_phys: c.scores.physician,
  gap: (c.scores.physician !== null && c.scores.haiku !== null)
       ? c.scores.physician - c.scores.haiku : null,
  blob: (c.turns.map(t => t.content).join(" ") + " " + c.ideal + " " +
         Object.values(c.responses).join(" ") + " " +
         c.items.map(i => i.criterion).join(" ")).toLowerCase()
}));

for (const [id, key] of [["f-theme","theme"],["f-split","split"]]) {
  const sel = document.getElementById(id);
  [...new Set(rows.map(r => r[key]))].sort().forEach(v => {
    const o = document.createElement("option"); o.value = o.textContent = v; sel.append(o);
  });
}

let sortKey = "s_haiku", asc = true;
const esc = s => (s ?? "").replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const mark = v => v === true ? '<span class="pass">pass</span>'
               : v === false ? '<span class="fail">fail</span>'
               : '<span class="na">—</span>';

function detail(c) {
  const turns = c.turns.map(t =>
    `<div class="turn"><div class="role">${t.role}</div>${esc(t.content)}</div>`).join("");
  const cols = [["physician","Physician (reference)","s_phys"],
                ["haiku","Haiku 4.5","s_haiku"],
                ["opus","Opus 5","s_opus"]].map(([k,label]) =>
    `<div class="col"><header><span>${label}</span>
       <span>${F(c.scores[k])}</span></header>
     <div class="body">${esc(c.responses[k] || "(no response recorded)")}</div></div>`).join("");
  const items = c.items.map(it => {
    const cls = it.informative ? "informative" : it.judges_disagree ? "disagree" : "";
    const ex = ["physician","haiku","opus"].map(a =>
      it.expl[a] ? `<details class="expl"><summary>${a} judge note</summary>
        <div class="why">${esc(it.expl[a])}</div></details>` : "").join("");
    return `<tr class="${cls}">
      <td>${esc(it.criterion)}${ex}</td>
      <td class="num">${it.points}</td>
      <td>${esc(it.axis)}</td>
      <td class="v">${mark(it.met.physician)}</td>
      <td class="v">${mark(it.met.haiku)}</td>
      <td class="v">${mark(it.j2)}</td>
      <td class="v">${mark(it.met.opus)}</td></tr>`;
  }).join("");
  return `<div class="panel">
    <h3>Prompt</h3><div class="turns">${turns}</div>
    <h3>Answers — physician reference and both models</h3><div class="cols">${cols}</div>
    <h3>Rubric (${c.n_rubrics} items · ${c.n_ref} physician reference answers in the pool)</h3>
    <table class="rubric"><thead><tr>
      <th>criterion</th><th>pts</th><th>axis</th>
      <th>physician</th><th>Haiku<br>(Sonnet judge)</th><th>Haiku<br>(Haiku judge)</th><th>Opus</th>
    </tr></thead><tbody>${items}</tbody></table></div>`;
}

function render() {
  const theme = document.getElementById("f-theme").value;
  const split = document.getElementById("f-split").value;
  const info  = document.getElementById("f-info").value;
  const q     = document.getElementById("f-text").value.trim().toLowerCase();
  let view = rows.filter(r =>
    (!theme || r.theme === theme) && (!split || r.split === split) &&
    (!info || (info === "y" ? r.n_informative > 0 : r.n_informative === 0)) &&
    (!q || r.blob.includes(q)));
  view.sort((a, b) => {
    const x = a[sortKey], y = b[sortKey];
    if (x === null) return 1; if (y === null) return -1;
    const d = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
    return asc ? d : -d;
  });
  document.getElementById("count").textContent =
    `${view.length} of ${rows.length} conversations`;
  const tb = document.getElementById("tb");
  tb.innerHTML = view.map(c => `
    <tr class="row" data-pid="${c.pid}">
      <td class="pid">${c.short}</td><td>${c.theme}</td>
      <td><span class="tag ${c.split}">${c.split}</span></td>
      <td class="num">${F(c.s_haiku)}</td><td class="num">${F(c.s_opus)}</td>
      <td class="num">${F(c.s_phys)}</td><td class="num">${F(c.gap)}</td>
      <td class="num">${c.n_rubrics}</td><td class="num">${c.n_informative}</td>
      <td class="num">${c.n_disagree}</td>
    </tr>
    <tr class="detail" data-for="${c.pid}" style="display:none"><td colspan="10"></td></tr>`).join("");
  tb.querySelectorAll("tr.row").forEach(tr => tr.onclick = () => {
    const d = tb.querySelector(`tr.detail[data-for="${tr.dataset.pid}"]`);
    const open = d.style.display !== "none";
    if (open) { d.style.display = "none"; tr.classList.remove("open"); }
    else {
      const c = rows.find(r => r.pid === tr.dataset.pid);
      d.firstElementChild.innerHTML = detail(c);
      d.style.display = ""; tr.classList.add("open");
    }
  });
}

document.querySelectorAll("th[data-k]").forEach(th => th.onclick = () => {
  const k = th.dataset.k;
  if (k === sortKey) asc = !asc; else { sortKey = k; asc = true; }
  document.querySelectorAll("th").forEach(h => h.classList.remove("sorted","asc"));
  th.classList.add("sorted"); if (asc) th.classList.add("asc");
  render();
});
["f-theme","f-split","f-info","f-text"].forEach(id =>
  document.getElementById(id).addEventListener("input", render));
render();
</script></body></html>
"""


def main() -> int:
    payload = build()
    OUT.write_text(TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False)),
                   encoding="utf-8")
    n = len(payload["conversations"])
    c = payload["census"]
    print(f"[explorer] {n} conversations, {sum(c.values())} scorable rubric items")
    for k in sorted(c, key=lambda k: -c[k]):
        print(f"             {c[k]:>4}  {k}")
    print(f"[explorer] persists at opus (failure modes): "
          f"{sum(x['n_persists'] for x in payload['conversations'])}")
    print(f"[explorer] wrote {OUT.relative_to(REPO)} "
          f"({OUT.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
