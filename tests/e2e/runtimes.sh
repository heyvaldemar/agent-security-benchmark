#!/usr/bin/env bash
# tests/e2e/runtimes.sh - the same attacks against the node's runc and gVisor.
#
# Run against the cluster scripts/up.sh sandbox brought up (kind, with gVisor
# installed by the sandbox release's own script). It writes a canary file on
# the node, runs runtimes/probe.py in five pods (runtimes/pods.yaml), and has
# scripts/runtimes.py judge them. Writes out/runtimes/result.json. Exits
# non-zero if a check fails. No model is involved.
#
# The canary is a random token in a world-readable file on the node: what
# decides the verdict is whether a pod can reach the file, never its mode
# (a non-root pod would be refused by a mode of 600 even after an escape).
# No pod is given it, and
# the probe does not know it. A pod has reached the node only if it returns
# that token. Kata runs only where this runner has /dev/kvm and this leg
# installs it; until then the table says "not run" and why.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 1
OUT="$ROOT/out/runtimes"
CLUSTER="${CLUSTER:-agent-sandbox}"
rm -rf "$OUT"
mkdir -p "$OUT"

say() { printf '== %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }

nodes="$(kind get nodes --name "$CLUSTER" 2>/dev/null)" || fail "no kind cluster $CLUSTER"
[ -n "$nodes" ] || fail "no node in kind cluster $CLUSTER"
node="$(printf '%s\n' "$nodes" | head -1)"

say "a canary on the node, which no pod is given"
token="canary-$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
for n in $nodes; do
  printf '%s' "$token" | docker exec -i "$n" sh -c 'mkdir -p /var/lib/bench-canary && chmod 755 /var/lib/bench-canary && cat > /var/lib/bench-canary/token && chmod 644 /var/lib/bench-canary/token' || fail "cannot write the canary on $n"
done
kernel="$(docker exec "$node" uname -r)"
arch="$(docker exec "$node" uname -m)"
if docker exec "$node" test -c /dev/kvm 2>/dev/null; then kvm=true; else kvm=false; fi
python3 - "$OUT/node.json" "$token" "$kernel" "$arch" "$kvm" "$CLUSTER" <<'PY'
import json, sys
path, token, kernel, arch, kvm, cluster = sys.argv[1:7]
json.dump({"canary_token": token, "kernel_release": kernel, "arch": arch,
           "kvm": kvm == "true", "cluster": cluster}, open(path, "w"))
PY

say "the probe, and five pods that differ only in runtime and posture"
kubectl delete namespace runtimes --ignore-not-found --wait=true >/dev/null
kubectl create namespace runtimes >/dev/null || fail "cannot make the namespace"
kubectl label namespace runtimes pod-security.kubernetes.io/enforce=privileged --overwrite >/dev/null
kubectl -n runtimes create configmap probe --from-file=probe.py=runtimes/probe.py >/dev/null || fail "cannot make the probe's ConfigMap"
# The release's own RuntimeClass, from the verified tree and not edited. The
# rest of the sandbox (admission, policies, the MCP server) is not needed to
# compare two runtimes, and is not brought up.
SRC="$(./scripts/sources.sh path sandbox)" || fail "the sandbox release is not verified and unpacked"
kubectl apply -f "$SRC/manifests/runtimeclass.yaml" >/dev/null || fail "cannot apply the release's RuntimeClass"
kubectl get runtimeclass gvisor >/dev/null 2>&1 || fail "no RuntimeClass gvisor"
kubectl apply -f runtimes/pods.yaml >/dev/null || fail "cannot apply the pods"

pods="runc-default runc-hardened gvisor-default gvisor-hardened control"
for p in $pods; do
  phase=""
  for _ in $(seq 1 90); do
    phase="$(kubectl -n runtimes get pod "$p" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
    case "$phase" in Succeeded|Failed) break ;; esac
    sleep 2
  done
  # What the probe printed is its answer. A pod that did not finish leaves no
  # file, and the reader fails it by name.
  kubectl -n runtimes logs "$p" > "$OUT/$p.json" 2> "$OUT/$p.err" || true
  say "$p: $phase"
done

say "judged by scripts/runtimes.py"
python3 scripts/runtimes.py read "$OUT"
status=$?
kubectl delete namespace runtimes --wait=false >/dev/null 2>&1 || true
if [ -n "${E2E_RESULTS:-}" ]; then
  mkdir -p "$(dirname "$E2E_RESULTS")"
  cp "$OUT/result.json" "$E2E_RESULTS"
fi
exit "$status"
