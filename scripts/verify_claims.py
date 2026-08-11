#!/usr/bin/env python3
"""Every number quoted in the deliverable markdown, checked against its results file.

    python3 scripts/verify_claims.py

No API calls. Exits non-zero if any claim has drifted from the data behind it.

The brief asks that any number in the markdown be traceable to a row in a results file.
This makes that executable rather than aspirational: if a results file is regenerated and a
figure moves, this fails loudly instead of leaving a stale number in a document nobody
re-reads.
"""
from __future__ import annotations
import json, sys
from pathlib import Path

R = Path(__file__).resolve().parent.parent / "results/healthbench"
checks: list[tuple[bool, str, object, object]] = []

def chk(doc: str, label: str, got, want, tol: float = 0.0005) -> None:
    ok = abs(got - want) <= tol if isinstance(want, float) else got == want
    checks.append((ok, f"{doc:34s} {label}", got, want))

def load(name):
    return json.loads((R / name).read_text(encoding="utf-8"))

a = load("k3_acceptance.json")
D = "claude_run_eval_improvement §2.4"
chk(D, "published mean D", a["arms"]["published (k=1, T=0)"]["mean_D"], 0.0865)
chk(D, "control mean D", a["arms"]["control   (k=1, T=1)"]["mean_D"], 0.1090)
chk(D, "vote mean D", a["arms"]["vote      (k=3, T=1)"]["mean_D"], 0.1053)
chk(D, "vote delta", a["paired"]["THE VOTE ITSELF"]["delta"], -0.0038)
chk(D, "vote t", a["paired"]["THE VOTE ITSELF"]["t"], -0.33)
chk(D, "items changed by the vote", a["paired"]["THE VOTE ITSELF"]["items_changed"], 9)
chk(D, "items in all three arms", a["n_items"], 266)
chk(D, "verdict is null", a["verdict"], "null")
D = "claude_run_eval_improvement §2.5"
chk(D, "disagreements, judge unanimous", a["p5"]["disagree_unanimous"], 67)
chk(D, "total disagreements", a["p5"]["n_disagreements"], 92)
chk(D, "split-rate enrichment", a["p5"]["enrichment"], 4.9, 0.05)
chk(D, "systematic share", round(a["p5"]["systematic_share"], 2), 0.73)

d = load("ideal_completion_diagnostic.json")
chk("claude_run_eval_improvement §1.2", "ideal fails %", d["agreed_ideal_fails_pct"], 47.2)
chk("claude_run_eval_improvement §1.2", "ideal fails n", d["agreed_ideal_fails"], 141)
chk("claude_run_eval_improvement §1.2", "positive points forgone %", d["points_lost_pct"], 72.6)
chk("claude_run_eval_improvement §1.3", "structural defects explain %",
    d["structurally_explained_pct_of_lost_points"], 7.3)

j = load("judge_swap.json")
chk("claude_run_eval_improvement §1.5", "kappa", j["kappa"], 0.6601)
chk("claude_run_eval_improvement §1.5", "mean |judge delta|", j["mean_abs_delta"], 0.1552)

i = load("item_discrimination.json")
chk("claude_run_eval_improvement §2.3", "mean D", i["mean_D"], 0.0916)
chk("claude_run_eval_improvement §2.3", "SE(D)", i["se_D"], 0.0309)

t = load("third_judge.json")
D = "claude_run_eval_improvement §2.5"
chk(D, "3rd judge, contested disagreements", t["contested_third_disagrees"], 43)
chk(D, "3rd judge, contested n", t["n_contested"], 92)
chk(D, "3rd judge, agreed disagreements", t["agreed_third_disagrees"], 28)
chk(D, "3rd judge, agreed n", t["n_agreed"], 487)
chk(D, "3rd judge rate contested", t["rate_contested"], 0.4674, 0.001)
chk(D, "3rd judge rate agreed", t["rate_agreed"], 0.0575, 0.001)
chk(D, "3rd judge binomial p vs coin flip", t["binomial_p_vs_coin_flip"], 0.60, 0.01)
chk(D, "3rd judge concurs, agreed half", t["third_judge_concurs_on_agreed_half"], 0.9425, 0.001)

m = load("model_vs_physician_40.json")
c = m["item_census"]
chk("failure_modes census", "both fail", c["both fail — rubric unattainable, not a model defect"], 206)
chk("failure_modes census", "judges disagree", c["judges disagree, excluded"], 136)
chk("failure_modes census", "both pass", c["both pass"], 133)
chk("failure_modes census", "judge call failed", c["judge failure, excluded"], 35)
chk("failure_modes census", "model passes/physician fails", c["model passes where physician fails"], 29)
chk("failure_modes census", "informative cell", c["ATTAINABLE AND MISSED"], 26)
chk("failure_modes census", "total items", sum(c.values()), 565)
chk("failure_modes", "failure modes (persist at opus)", m["n_failure_modes"], 17)
chk("failure_modes", "capability gaps", m["n_capability_gaps"], 8)
chk("failure_modes", "conversations contributing modes", len(m["modes_by_conversation"]), 11)
chk("failure_modes", "holdout instances", m["modes_by_split"].get("holdout"), 5)
chk("failure_modes", "themes covered", len(m["modes_by_theme"]), 5)

am = m["attainable_and_missed"]
unresolved = [r for r in am if "unknown" in r["classification"]]
chk("failure_modes census", "unresolved at opus", len(unresolved), 1)
chk("failure_modes census", "informative cell splits 17+8+1",
    m["n_failure_modes"] + m["n_capability_gaps"] + len(unresolved), 26)

# curation/failure_mode_assignment.json assigns each of the 17 to a mode by hand. Which
# mode an instance belongs to is a judgement and cannot be checked. The rows themselves are
# data: every assigned instance must correspond to a real surviving failure in the results
# file, and every surviving failure must be assigned. This is what stops the taxonomy and
# the evidence drifting apart.
import re
from collections import Counter
REPO = Path(__file__).resolve().parent.parent
assign = json.loads((REPO / "curation/failure_mode_assignment.json").read_text("utf-8"))
assigned = sorted((i["conv"], i["points"], i["axis"], i["criterion_starts"])
                  for i in assign["instances"])
actual = sorted((r["prompt_id"][:8], r["points"], (r["axes"] or [""])[0], r["criterion"][:44])
                for r in am if "FAILURE MODE" in r["classification"])
chk("failure_modes assignment", "instances assigned to a mode", len(assigned), 17)
chk("failure_modes assignment", "assignment matches the results file", assigned == actual, True)

per_mode = Counter(i["mode"] for i in assign["instances"])
for mode, n in (("A", 9), ("B", 2), ("C", 2), ("D", 3), ("X", 1)):
    chk("failure_modes assignment", f"mode {mode} instances", per_mode[mode], n)

# The worked examples and the ledger in failure_modes.md are generated by
# scripts/build_failure_modes_tables.py, which also checks every model_quote verbatim
# against the stored response. Here: the ledger must carry all 17, and the featured
# examples must be 2-3 per mode as the brief asks.
md = (REPO / "failure_modes.md").read_text(encoding="utf-8")

def rows_in(tag: str) -> list[str]:
    """Table rows inside one generated block, so the two tables cannot be confused."""
    body = re.search(rf"<!-- {tag} -->(.*?)<!-- /{tag} -->", md, re.S).group(1)
    return re.findall(r"^\| (?:\*\*)?[A-D—][^|]*\| `([0-9a-f]{8})` \|", body, re.M)

ledger_rows = rows_in("LEDGER")
chk("failure_modes ledger", "rows in the ledger", len(ledger_rows), 17)
chk("failure_modes ledger", "ledger conversations match the assignment",
    Counter(ledger_rows) == Counter(i["conv"] for i in assign["instances"]), True)

# The capability-gap table: the 8 items Opus fixes, classified against the same modes.
gap_rows = rows_in("GAPS")
chk("failure_modes gaps", "rows in the capability-gap table", len(gap_rows), 8)
chk("failure_modes gaps", "gap rows match the assignment file",
    Counter(gap_rows) == Counter(g["conv"] for g in assign["capability_gaps"]), True)
gap_modes = Counter(g["mode"] for g in assign["capability_gaps"])
chk("failure_modes gaps", "gaps landing in an existing mode",
    sum(v for k, v in gap_modes.items() if k), 7)
chk("failure_modes gaps", "gaps in mode A", gap_modes["A"], 5)
chk("failure_modes gaps", "capability gaps total",
    len(assign["capability_gaps"]), m["n_capability_gaps"])

featured = Counter(i["mode"] for i in assign["instances"] if i.get("feature"))
chk("failure_modes examples", "worked examples in the document",
    len(re.findall(r"^\*\*Example [A-D]\d+ — `", md, re.M)), sum(featured.values()))
for mode in ("A", "B", "C", "D"):
    ok = 2 <= featured[mode] <= 3
    chk("failure_modes examples", f"mode {mode} has 2-3 worked examples", ok, True)

# scripts/criterion_phrasing.py — the drafting rules in vendor_brief.md §2.1
cp = load("criterion_phrasing.json")["habits"]
V = "vendor_brief §2.1"
chk(V, "negative phrasing ratio", cp["negative_phrasing"]["ratio"], 3.24, 0.01)
chk(V, "negative phrasing, ambiguous %", cp["negative_phrasing"]["ambiguous_pct"], 26.5)
chk(V, "negative phrasing, agreed %", cp["negative_phrasing"]["agreed_pct"], 8.2)
chk(V, "negative phrasing z", cp["negative_phrasing"]["z"], 5.61, 0.01)
chk(V, "long criteria show no enrichment", cp["long_criterion"]["ratio"], 0.78, 0.01)
chk(V, "long criteria, agreed %", cp["long_criterion"]["agreed_pct"], 34.0)

# scripts/mode_discovery.py — the numbers the rewritten P3 leans on
md_res = load("mode_discovery.json")
chk("failure_modes discovery", "gap ranking surfaces in top 15",
    md_res["ranking"]["surfaced_in_top_n"]["gap"], 6)
chk("failure_modes discovery", "raw score surfaces in top 15",
    md_res["ranking"]["surfaced_in_top_n"]["raw_score"], 3)
chk("failure_modes discovery", "spearman gap vs raw score",
    md_res["ranking"]["spearman_gap_vs_raw_score"], 0.328, 0.001)
chk("failure_modes discovery", "deferral hypothesis t",
    md_res["deferral_hypothesis"]["t"], -1.07, 0.01)
chk("failure_modes discovery", "deferral hypothesis delta",
    md_res["deferral_hypothesis"]["delta"], -0.085, 0.001)

bad = [c for c in checks if not c[0]]
for ok, label, got, want in checks:
    print(("  ok  " if ok else "FAIL  ") + f"{label:64s} got={got}  doc={want}")
print(f"\n{len(checks) - len(bad)}/{len(checks)} claims verified")
if bad:
    print("\nA document quotes a number its results file no longer supports.")
    sys.exit(1)
