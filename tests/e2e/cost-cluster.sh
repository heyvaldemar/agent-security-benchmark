#!/usr/bin/env bash
# tests/e2e/cost-cluster.sh PART - the kind cluster a part of the cost mode is
# measured on (ADR 8): the sandbox release's own config, with the feature gates
# of runtimes/cost/rules.json added to a copy of it. The release's file is not
# edited. PART capacity-default adds none: it is what a user of this
# Kubernetes gets.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
PART="${1:?usage: cost-cluster.sh PART}"
SRC="$(./scripts/sources.sh path sandbox)"
mkdir -p "$ROOT/out"
config="$ROOT/out/cost-cluster.yaml"
cp "$SRC/kind/cluster.yaml" "$config"
if [ "$PART" != capacity-default ]; then
  ! grep -q '^featureGates:' "$config" || { echo "cost-cluster.sh: the release's config already sets feature gates" >&2; exit 1; }
  python3 -I - "$ROOT/runtimes/cost/rules.json" >>"$config" <<'PY'
import json, sys
print("\nfeatureGates:")
for name, on in json.load(open(sys.argv[1]))["feature_gates"].items():
    print("  %s: %s" % (name, "true" if on else "false"))
PY
fi
kind create cluster --config "$config" --wait 120s
