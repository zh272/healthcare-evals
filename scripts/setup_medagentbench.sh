#!/usr/bin/env bash
# MedAgentBench setup: data files, FHIR server, and the refsol.py check.
#   ./scripts/setup_medagentbench.sh [data_dir]
set -euo pipefail

DATA_DIR="${1:-data}"
REPO_URL="https://github.com/stanfordmlgroup/MedAgentBench.git"
DEST="${DATA_DIR}/MedAgentBench"
API_BASE="${MEDAGENTBENCH_API_BASE:-http://localhost:8080/fhir/}"

mkdir -p "${DATA_DIR}"

# 1. Repo (for refsol placement and reference)
if [ -d "${DEST}/.git" ]; then
  echo "[medagent] repo present at ${DEST}"
else
  echo "[medagent] cloning ${REPO_URL}"
  git clone --depth 1 "${REPO_URL}" "${DEST}"
fi

# 2. Docker / FHIR server
if ! command -v docker >/dev/null 2>&1; then
  echo "[medagent] ERROR: docker not found. MedAgentBench needs the FHIR server container."
  echo "[medagent] This is the go/no-go for Phase 3 — install Docker, then re-run."
  exit 1
fi

if curl -sf "${API_BASE}metadata" >/dev/null 2>&1; then
  echo "[medagent] FHIR server already reachable at ${API_BASE}"
else
  echo "[medagent] starting the FHIR server (first pull is ~GB and takes a while)"
  docker pull jyxsu6/medagentbench:latest
  docker tag jyxsu6/medagentbench:latest medagentbench
  docker run -d -p 8080:8080 --name medagentbench medagentbench || \
    docker start medagentbench
  echo -n "[medagent] waiting for the server"
  for _ in $(seq 1 60); do
    if curl -sf "${API_BASE}metadata" >/dev/null 2>&1; then echo " — up"; break; fi
    echo -n "."; sleep 5
  done
  curl -sf "${API_BASE}metadata" >/dev/null 2>&1 || {
    echo; echo "[medagent] ERROR: server did not come up. Check: docker logs medagentbench"; exit 1; }
fi

# 3. refsol.py — the official grading logic, NOT distributed in the repo
REFSOL="${DEST}/src/server/tasks/medagentbench/refsol.py"
if [ -f "${REFSOL}" ]; then
  echo "[medagent] refsol.py found — official grading available"
else
  cat <<EOF

[medagent] refsol.py is MISSING. This is the official grading logic and upstream does not
           ship it in the repo — it is a manual download:

             https://stanfordmedicine.box.com/s/fizv0unyjgkb1r3a83rfn5p3dc673uho

           Save it as:
             ${REFSOL}

           Until then, set grader_options.backend: builtin in configs/medagentbench.yaml —
           that gives unofficial, smoke-test-only scores.

EOF
fi

# 4. Data + schema report
python3 - "$DATA_DIR" <<'PY'
import collections, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from evalkit.benchmarks.medagentbench.loader import MedAgentBenchLoader

data_dir = Path(sys.argv[1])
loader = MedAgentBenchLoader(version="v2")
examples = loader.load(data_dir)
funcs = loader.load_funcs(data_dir)
print(f"[medagent] {len(examples)} tasks; {len(funcs)} FHIR operations")
print("[medagent] categories:", dict(collections.Counter(e.metadata['category'] for e in examples)))
print("[medagent] tasks with a solution field:",
      sum(1 for e in examples if e.metadata['has_solution']), "/", len(examples))
raw_keys = sorted({k for e in examples for k in (e.reference.get('raw') or {})})
print("[medagent] record fields:", raw_keys)
ex = examples[0]
print("\n[medagent] first task:", ex.metadata['task_id'])
print("  instruction:", ex.input['instruction'][:160])
print("  context:    ", ex.input['context'][:160])
PY

cat <<'EOF'

Next:
  python -m evalkit.runner --config configs/medagentbench.yaml --limit 10 --dry-run
  python -m evalkit.runner --config configs/medagentbench.yaml --limit 10
  python -m evalkit.runner --config configs/medagentbench.yaml

Note: POSTs are recorded, not executed against the server (that is upstream's behaviour),
so the FHIR data stays clean between tasks and no reset is needed.
EOF
