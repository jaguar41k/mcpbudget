#!/usr/bin/env bash
# End-to-end reproducible runner for the isolated Federal Regulations case study
# (cyanheads/federal-regulations-mcp-server#102): pagination (upstream 0.7.0,
# per_page=100) vs single-call large response (local experimental 0.7.0,
# per_page=1500) using MCPBudget v0.1.1 inside hardened --network=none containers.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SOURCE_DIR="$ROOT_DIR/benchmarks/federal-regulations"
if [ "$#" -gt 1 ]; then
  echo "Usage: $0 [new output directory]" >&2
  exit 2
fi
if [ "$#" -eq 1 ]; then
  mkdir "$1" # Existing output is not overwritten, including historical results.
  OUT_DIR="$(cd "$1" && pwd)"
else
  OUT_DIR="$(mktemp -d "$SOURCE_DIR/run-v2.XXXXXXXX")"
fi
echo "New measurements in $OUT_DIR"
cd "$ROOT_DIR"

FIXTURE_VOL="mcpbudget-fedreg-fixtures-$$-$(date +%s)"
TMP_CFG_DIR="$(mktemp -d)"
cleanup() {
  docker volume rm -f "$FIXTURE_VOL" >/dev/null 2>&1 || true
  rm -rf "$TMP_CFG_DIR"
}
trap cleanup EXIT

prepare_cfg() {
  local src="$1"
  local fault="${2:-none}"
  local suffix="${3:-}"
  local dst="$TMP_CFG_DIR/$(basename "$src" .toml)${suffix}.toml"
  python3 - "$src" "$dst" "$FIXTURE_VOL" "$fault" <<'PY'
import sys
from pathlib import Path

src, dst, vol, fault = sys.argv[1:]
text = Path(src).read_text(encoding="utf-8")
text = text.replace("src=mcpbudget-fedreg-fixtures,", f"src={vol},")
if fault != "none":
    marker = '  "mcpbudget-fedreg-'
    if text.count(marker) != 1:
        raise SystemExit("Expected exactly one synthetic replay image line.")
    text = text.replace(marker, f'  "-e", "REPLAY_FAULT={fault}",\n{marker}', 1)
    # Single repetition suffices to verify deterministic correctness failure on fault injection.
    text = text.replace("repetitions = 3", "repetitions = 1")
    text = text.replace("warmup_runs = 1", "warmup_runs = 0")
Path(dst).write_text(text, encoding="utf-8")
PY
  printf '%s\n' "$dst"
}

echo "1/7 Generating deterministic synthetic Federal Register API fixtures and manifest..."
cp "$SOURCE_DIR/generate_fixtures.py" "$TMP_CFG_DIR/generate_fixtures.py"
uv run --locked python "$TMP_CFG_DIR/generate_fixtures.py"

echo "2/7 Building hardened non-root Docker images (--ignore-scripts)..."
docker build -f "$SOURCE_DIR/Dockerfile.upstream" \
  -t mcpbudget-fedreg-upstream:0.7.0 "$SOURCE_DIR"
docker build -f "$SOURCE_DIR/Dockerfile.experimental" \
  -t mcpbudget-fedreg-experimental:0.7.0-per-page-1500 "$SOURCE_DIR"

echo "3/7 Populating unique ephemeral read-only fixture Docker volume ($FIXTURE_VOL)..."
docker volume create "$FIXTURE_VOL" >/dev/null
docker run --rm --network=none \
  -v "$TMP_CFG_DIR/.fixtures:/src:ro" \
  -v "$FIXTURE_VOL:/dst" \
  node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 \
  sh -c 'cp -R /src/. /dst/ && chmod -R a+rX /dst'

CFG_INSP_UP="$(prepare_cfg "$SOURCE_DIR/inspect-upstream.toml")"
CFG_INSP_EXP="$(prepare_cfg "$SOURCE_DIR/inspect-experimental.toml")"
CFG_PAG="$(prepare_cfg "$SOURCE_DIR/workload-upstream-paginated.toml")"
CFG_PER_PAGE="$(prepare_cfg "$SOURCE_DIR/workload-upstream-per-page.toml")"
CFG_SINGLE="$(prepare_cfg "$SOURCE_DIR/workload-experimental-large.toml")"

echo "4/7 Inspecting discovery-only tool catalogs..."
uv run --locked mcpbudget inspect -c "$CFG_INSP_UP" --json > "$OUT_DIR/inspect-upstream.json"
uv run --locked mcpbudget inspect -c "$CFG_INSP_EXP" --json > "$OUT_DIR/inspect-experimental.json"

echo "5/7 Running positive benchmarks (upstream paginated per_page=100, per-page peak, and experimental single-call per_page=1500)..."
uv run --locked mcpbudget workload run -c "$CFG_PAG" --allow-calls \
  -o "$OUT_DIR/results-upstream-paginated.json" \
  --csv "$OUT_DIR/results-upstream-paginated.csv" >/dev/null
uv run --locked mcpbudget workload run -c "$CFG_PER_PAGE" --allow-calls \
  -o "$OUT_DIR/results-upstream-per-page.json" \
  --csv "$OUT_DIR/results-upstream-per-page.csv" >/dev/null
uv run --locked mcpbudget workload run -c "$CFG_SINGLE" --allow-calls \
  -o "$OUT_DIR/results-experimental-large.json" \
  --csv "$OUT_DIR/results-experimental-large.csv" >/dev/null

echo "6/7 Running automated negative controls (missing & duplicate records on both strategies)..."
run_negative() {
  local cfg="$1"
  local out_json="$2"
  set +e
  uv run --locked mcpbudget workload run -c "$cfg" --allow-calls -o "$out_json" --json >/dev/null
  local rc=$?
  set -e
  if [ "$rc" -ne 1 ]; then
    echo "ERROR: expected exit 1 for negative control $out_json, got $rc" >&2
    exit 1
  fi
}

CFG_UP_MISS="$(prepare_cfg "$SOURCE_DIR/workload-upstream-paginated.toml" missing -missing)"
CFG_UP_DUP="$(prepare_cfg "$SOURCE_DIR/workload-upstream-paginated.toml" duplicate -duplicate)"
CFG_EXP_MISS="$(prepare_cfg "$SOURCE_DIR/workload-experimental-large.toml" missing -missing)"
CFG_EXP_DUP="$(prepare_cfg "$SOURCE_DIR/workload-experimental-large.toml" duplicate -duplicate)"

run_negative "$CFG_UP_MISS" "$OUT_DIR/neg-upstream-missing.json"
run_negative "$CFG_UP_DUP" "$OUT_DIR/neg-upstream-duplicate.json"
run_negative "$CFG_EXP_MISS" "$OUT_DIR/neg-experimental-missing.json"
run_negative "$CFG_EXP_DUP" "$OUT_DIR/neg-experimental-duplicate.json"

echo "7/7 Summarizing verified measurements..."
uv run --locked python "$SOURCE_DIR/summarize.py" "$OUT_DIR"
echo "Federal Regulations case-study reproduction completed successfully."
