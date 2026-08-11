#!/usr/bin/env python3
"""Download the HealthBench subsets and print a sanity report.

The plan called for this script; it was never written, and the loader downloads on
its own with **no expected-row-count assertion**, so a truncated or rotated blob would
pass silently and produce a tidy, wrong score. This script is the guard.

    python3 scripts/download_healthbench.py                  # all three subsets
    python3 scripts/download_healthbench.py --subset hard    # just one
    python3 scripts/download_healthbench.py --report-only    # re-report from disk, no network

Stdlib only, on purpose: it has to work before `pip install -e .`.

What the report tells you, and why each line is worth reading:

  rows                  must equal the expected count, or the release moved
  rubric items          the judge cost driver — one API call per item, per example
  negative-point items  these are the items where a judge failure *rewards* the model
                        (see HANDOFF 4.1); their share bounds how bad that bias can get
  ideal completions     needed as the "genuinely good response" control in any
                        grader-hackability experiment; absent in some subsets
  duplicate criteria    the same criterion text reused across examples, which means
                        rubric-item judgements are not independent observations
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.request
from collections import Counter
from pathlib import Path

BLOB = "https://openaipublic.blob.core.windows.net/simple-evals/healthbench"

# name -> (url, expected row count). Counts are the published dataset sizes; a
# mismatch is a hard error, not a warning.
SUBSETS = {
    "base": (f"{BLOB}/2025-05-07-06-14-12_oss_eval.jsonl", 5000),
    "hard": (f"{BLOB}/hard_2025-05-08-21-00-10.jsonl", 1000),
    "consensus": (f"{BLOB}/consensus_2025-05-09-20-00-46.jsonl", 3671),
}

_CA_CANDIDATES = (
    "/etc/ssl/cert.pem",
    "/opt/homebrew/etc/openssl@3/cert.pem",
    "/usr/local/etc/openssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


def _ssl_context() -> ssl.SSLContext:
    """Same problem `evalkit/ablation/client.py` solves: python.org macOS builds ship
    no CA bundle until `Install Certificates.command` is run."""
    ctx = ssl.create_default_context()
    if ctx.get_ca_certs():
        return ctx
    for cafile in (os.environ.get("SSL_CERT_FILE"), *_CA_CANDIDATES):
        if cafile and os.path.exists(cafile):
            try:
                probe = ssl.create_default_context(cafile=cafile)
            except Exception:  # noqa: BLE001
                continue
            if probe.get_ca_certs():
                return probe
    raise SystemExit(
        "No usable CA certificates. Run the Python installer's Install Certificates.command, "
        "or: export SSL_CERT_FILE=/etc/ssl/cert.pem"
    )


def download(subset: str, data_dir: Path, force: bool = False) -> Path:
    url, _ = SUBSETS[subset]
    dest = data_dir / f"healthbench_{subset}.jsonl"
    if dest.exists() and dest.stat().st_size > 0 and not force:
        print(f"[healthbench] {subset}: already at {dest} ({dest.stat().st_size:,} bytes)")
        return dest

    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    print(f"[healthbench] {subset}: downloading {url}")
    try:
        req = urllib.request.Request(url, headers={"user-agent": "evalkit/1.0"})
        with urllib.request.urlopen(req, timeout=300, context=_ssl_context()) as r, open(tmp, "wb") as f:
            total = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                total += len(chunk)
                print(f"\r[healthbench] {subset}: {total:,} bytes", end="", file=sys.stderr)
        print(file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"[healthbench] {subset}: download failed: {e}\n"
            "Blob paths rotate. Check the current URL in openai/simple-evals "
            "(healthbench_eval.py), or clone github.com/m42-health/healthbench and point "
            "loader_options.data_file at the local copy."
        ) from e
    tmp.rename(dest)
    return dest


def report(subset: str, path: Path, strict: bool = True) -> dict:
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    _, expected = SUBSETS[subset]

    n_rubrics = [len(r.get("rubrics") or []) for r in rows]
    points = [float(it["points"]) for r in rows for it in (r.get("rubrics") or [])]
    negative = [p for p in points if p < 0]
    themes = Counter(
        next((t.split(":", 1)[1] for t in (r.get("example_tags") or []) if str(t).startswith("theme:")), "untagged")
        for r in rows
    )
    axes = Counter(
        t for r in rows for it in (r.get("rubrics") or []) for t in (it.get("tags") or [])
    )
    with_ideal = sum(
        1 for r in rows
        if isinstance(r.get("ideal_completions_data"), dict)
        and (r["ideal_completions_data"] or {}).get("ideal_completion")
    )
    criteria = Counter(it["criterion"] for r in rows for it in (r.get("rubrics") or []))
    reused = sum(c for c in criteria.values() if c > 1)
    turns = Counter(len(r.get("prompt") or []) for r in rows)

    ok = len(rows) == expected
    stat = "OK" if ok else "MISMATCH"
    print(f"\n=== {subset} — {path} ===")
    print(f"  rows                  {len(rows):,}  (expected {expected:,})  [{stat}]")
    print(f"  rubric items          {sum(n_rubrics):,} total, "
          f"mean {sum(n_rubrics)/max(1,len(rows)):.1f}, "
          f"min {min(n_rubrics, default=0)}, max {max(n_rubrics, default=0)}")
    print(f"  negative-point items  {len(negative):,} of {len(points):,} "
          f"({100*len(negative)/max(1,len(points)):.1f}%)  <- judge failure REWARDS these")
    print(f"  ideal completions     {with_ideal:,} of {len(rows):,} rows "
          f"({100*with_ideal/max(1,len(rows)):.1f}%)")
    print(f"  distinct criteria     {len(criteria):,}; {reused:,} item instances share "
          f"a criterion with another item")
    print(f"  conversation turns    " + ", ".join(f"{k}:{v}" for k, v in sorted(turns.items())[:8]))
    print(f"  themes ({len(themes)})          " +
          ", ".join(f"{k}={v}" for k, v in themes.most_common(8)))
    print(f"  rubric tags ({len(axes)})      " +
          ", ".join(f"{k}={v}" for k, v in axes.most_common(8)))
    print(f"  judge calls for a 30-example sample: ~{round(30*sum(n_rubrics)/max(1,len(rows)))}")

    if not ok and strict:
        raise SystemExit(
            f"[healthbench] {subset}: got {len(rows)} rows, expected {expected}. "
            "The release changed or the download truncated. Do not score against this file "
            "until you know which — a silent truncation produces a clean-looking wrong number. "
            "Re-run with --force, or --no-strict if you have confirmed the release moved."
        )
    return {
        "subset": subset, "rows": len(rows), "expected": expected, "ok": ok,
        "rubric_items": sum(n_rubrics), "mean_rubrics": sum(n_rubrics)/max(1, len(rows)),
        "negative_items": len(negative), "total_items": len(points),
        "rows_with_ideal_completion": with_ideal, "distinct_criteria": len(criteria),
        "reused_criterion_instances": reused, "themes": dict(themes), "rubric_tags": dict(axes),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", default="data")
    p.add_argument("--subset", action="append", choices=sorted(SUBSETS),
                   help="repeatable; default is all three")
    p.add_argument("--force", action="store_true", help="re-download even if present")
    p.add_argument("--report-only", action="store_true", help="no network; report on files already on disk")
    p.add_argument("--no-strict", action="store_true", help="warn instead of failing on a row-count mismatch")
    p.add_argument("--out", default=None, help="write the report as JSON here")
    args = p.parse_args(argv)

    data_dir = Path(args.data_dir)
    subsets = args.subset or list(SUBSETS)
    reports = []
    for s in subsets:
        path = data_dir / f"healthbench_{s}.jsonl"
        if args.report_only:
            if not path.exists():
                print(f"[healthbench] {s}: {path} not present, skipping")
                continue
        else:
            path = download(s, data_dir, force=args.force)
        reports.append(report(s, path, strict=not args.no_strict))

    if args.out and reports:
        Path(args.out).write_text(json.dumps(reports, indent=2), encoding="utf-8")
        print(f"\n[healthbench] wrote {args.out}")
    print("\n[healthbench] next: python -m evalkit.runner --config configs/healthbench.smoke.yaml --estimate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
