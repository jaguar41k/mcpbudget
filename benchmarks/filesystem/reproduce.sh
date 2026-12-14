#!/usr/bin/env bash
# End-to-end reproducible runner for the isolated @modelcontextprotocol/server-filesystem benchmark.
# Runs pinned upstream releases (2026.8.31, 2.4.3, and 2.4.3 --read-only) and a clearly labeled
# local experimental compact-tree variant inside hardened --network=none, --read-only containers.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SOURCE_DIR="$ROOT_DIR/benchmarks/filesystem"
# Preserve the historical reports, chart and manifest, even on a failed run.
BENCH_DIR="$(mktemp -d "$SOURCE_DIR/run-v2.XXXXXXXX")"
cp "$SOURCE_DIR"/generate_*.py "$SOURCE_DIR"/workload*.toml "$SOURCE_DIR"/Dockerfile.* "$BENCH_DIR/"
echo "New measurements in $BENCH_DIR"
cd "$ROOT_DIR"

FIXTURE_VOL="mcpbudget-fs-fixtures-$$-$(date +%s)"
TMP_CFG_DIR="$(mktemp -d)"
cleanup() {
  docker volume rm -f "$FIXTURE_VOL" >/dev/null 2>&1 || true
  rm -rf "$TMP_CFG_DIR"
}
trap cleanup EXIT

prepare_cfg() {
  local src="$1"
  local dst="$TMP_CFG_DIR/$(basename "$src")"
  sed "s/src=mcpbudget-fs-fixtures,/src=${FIXTURE_VOL},/g" "$src" > "$dst"
  printf '%s\n' "$dst"
}

echo "1/6 Generating deterministic synthetic fixtures and manifest..."
uv run --locked python "$BENCH_DIR/generate_fixtures.py"
cp "$BENCH_DIR/manifest.json" "$TMP_CFG_DIR/manifest.json"

echo "2/6 Building hardened non-root Docker images (--ignore-scripts)..."
docker build -f "$BENCH_DIR/Dockerfile.upstream" \
  --build-arg SERVER_VERSION=2026.8.31 \
  -t mcpbudget-fs-upstream:2026.8.31 "$BENCH_DIR"
docker build -f "$BENCH_DIR/Dockerfile.upstream" \
  --build-arg SERVER_VERSION=2.4.3 \
  -t mcpbudget-fs-upstream:2.4.3 "$BENCH_DIR"
docker build -f "$BENCH_DIR/Dockerfile.experimental" \
  -t mcpbudget-fs-experimental:2.4.3-compact-tree "$BENCH_DIR"

echo "3/6 Populating unique ephemeral read-only fixture Docker volume ($FIXTURE_VOL)..."
docker volume create "$FIXTURE_VOL" >/dev/null
docker run --rm --network=none \
  -v "$BENCH_DIR/.fixtures:/src:ro" \
  -v "$FIXTURE_VOL:/dst" \
  node:22-alpine@sha256:2dcba0c1231f6aeb65339ab6c76a46f4c1e5f697de5a48243abdcbf50edbc498 \
  sh -c 'cp -R /src/. /dst/ && chmod -R a+rX /dst'

CFG_2026="$(prepare_cfg "$BENCH_DIR/workload-2026.8.31.toml")"
CFG_243="$(prepare_cfg "$BENCH_DIR/workload.toml")"
CFG_RO="$(prepare_cfg "$BENCH_DIR/workload-2.4.3-readonly.toml")"
CFG_EXP="$(prepare_cfg "$BENCH_DIR/workload-experimental-compact.toml")"

echo "4/6 Running upstream @modelcontextprotocol/server-filesystem@2026.8.31..."
uv run --locked mcpbudget workload run \
  -c "$CFG_2026" \
  --allow-calls \
  -o "$BENCH_DIR/results-2026.8.31.json" \
  --csv "$BENCH_DIR/results-2026.8.31.csv"

echo "5/6 Running upstream @modelcontextprotocol/server-filesystem@2.4.3 (default & --read-only)..."
uv run --locked mcpbudget workload run \
  -c "$CFG_243" \
  --allow-calls \
  -o "$BENCH_DIR/results.json" \
  --csv "$BENCH_DIR/results.csv"

uv run --locked mcpbudget workload diff \
  "$BENCH_DIR/results-2026.8.31.json" \
  "$BENCH_DIR/results.json" \
  --json > "$BENCH_DIR/comparison-2026.8.31-vs-2.4.3.json"

uv run --locked mcpbudget workload check \
  -c "$CFG_RO" \
  --baseline "$BENCH_DIR/results.json" \
  --allow-calls \
  -o "$BENCH_DIR/results-2.4.3-readonly.json" \
  --csv "$BENCH_DIR/results-2.4.3-readonly.csv" \
  --json > "$BENCH_DIR/comparison-2.4.3-vs-readonly.json"

echo "6/6 Running clearly labeled local experimental compact-tree variant..."
uv run --locked mcpbudget workload check \
  -c "$CFG_EXP" \
  --baseline "$BENCH_DIR/results.json" \
  --allow-calls \
  -o "$BENCH_DIR/results-experimental-compact.json" \
  --csv "$BENCH_DIR/results-experimental-compact.csv" \
  --json > "$BENCH_DIR/comparison-2.4.3-vs-experimental.json"

uv run --locked python "$BENCH_DIR/generate_chart.py"
echo "Benchmark reproduction completed successfully."
