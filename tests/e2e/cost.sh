#!/usr/bin/env bash
# tests/e2e/cost.sh PART - what isolation costs (ADR 8). PART is "times" (time
# to a pod's first line, time of ordinary work), "memory" (memory per sandbox),
# "capacity" (how many fit) or "capacity-default" (how many of Kata's fit with
# Kubernetes' own default gates). Run against the cluster cost-cluster.sh PART
# made, with gVisor installed by the sandbox release's own script. Writes
# out/cost/raw.json and result.json. Exits non-zero if a check fails.
#
# It turns swap off, rewrites the kubelet's settings and fills the node on
# purpose: a runner or a guest that is thrown away, never a machine that serves
# something else. It refuses to start unless CI=true or THROWAWAY=1 says so.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 1
PART="${1:-}"
case "$PART" in times | memory | capacity | capacity-default) ;; *) echo "usage: cost.sh times|memory|capacity|capacity-default" >&2; exit 2 ;; esac
[ "${CI:-}" = true ] || [ "${THROWAWAY:-}" = 1 ] || { echo "cost.sh: this fills the node and changes it; set THROWAWAY=1 on a machine that is thrown away" >&2; exit 2; }
OUT="$ROOT/out/cost"
CLUSTER="${CLUSTER:-agent-sandbox}"
rm -rf "$OUT"
mkdir -p "$OUT"

say() { printf '== %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
rule() { python3 -c "import json,sys; print(json.load(open('runtimes/cost/rules.json'))[sys.argv[1]])" "$1"; }

nodes="$(kind get nodes --name "$CLUSTER" 2>/dev/null)" || fail "no kind cluster $CLUSTER"
node="$(printf '%s\n' "$nodes" | head -1)"
[ -n "$node" ] || fail "no node in kind cluster $CLUSTER"

say "swap off"
sudo -n swapoff -a || fail "cannot turn swap off"

# The kubelet's limit of pods on a node is a setting, and is not to be the
# answer to how many fit
say "the kubelet takes more pods than are asked of it"
max_pods="$(rule max_pods_on_node)"
pods_before="$(kubectl get node -o jsonpath='{.items[0].status.allocatable.pods}')"
docker exec "$node" sh -c 'sed -i "/^maxPods:/d" /var/lib/kubelet/config.yaml && echo "maxPods: '"$max_pods"'" >>/var/lib/kubelet/config.yaml && systemctl restart kubelet' \
  || fail "cannot set the kubelet's maxPods"
sleep 5
kubectl wait --for=condition=Ready node --all --timeout=180s >/dev/null || fail "the node did not come back"
[ "$(kubectl get node -o jsonpath='{.items[0].status.allocatable.pods}')" = "$max_pods" ] || fail "the node does not take $max_pods pods"

if docker exec "$node" test -c /dev/kvm 2>/dev/null || [ -c /dev/kvm ]; then
  say "Kata, from the pins in runtimes/kata.lock"
  ./scripts/kata.sh up "$node" "$OUT" || true
  # kata.sh gives a guest's memory 4 GiB of /dev/shm, which is room for the few
  # pods of ADR 4 and would be what refuses first here
  total_kib="$(docker exec "$node" awk '/^MemTotal/ {print $2}' /proc/meminfo)"
  docker exec "$node" mount -o "remount,size=${total_kib}k" /dev/shm || fail "cannot give the node's /dev/shm the node's memory"
else
  printf '{"status": "not run", "reason": "no /dev/kvm here"}' >"$OUT/kata.json"
fi

SRC="$(./scripts/sources.sh path sandbox)" || fail "the sandbox release is not verified and unpacked"
kubectl apply -f "$SRC/manifests/runtimeclass.yaml" >/dev/null || fail "cannot apply the release's RuntimeClass"

say "the image, on the node before anything is timed"
image="$(rule image)"
docker exec "$node" crictl pull "$image" >/dev/null || fail "the node cannot pull $image"

say "the node's own facts"
kubectl get runtimeclass -o json >"$OUT/runtimeclasses.json" || fail "cannot read the RuntimeClasses"
python3 - "$OUT" "$node" "$pods_before" "$max_pods" <<'PY' || fail "cannot write the node's facts"
import json, os, subprocess, sys
out, node, pods_before, pods_now = sys.argv[1:]
def inside(*argv):
    return subprocess.run(["docker", "exec", node, *argv], capture_output=True, text=True, check=True).stdout.strip()
def cluster(*argv):
    return subprocess.run(["kubectl", *argv], capture_output=True, text=True, check=True).stdout
gate = next(iter(json.load(open("runtimes/cost/rules.json"))["feature_gates"]))
def enabled(metrics):
    """What a component says of the gate: true, false, or nothing."""
    for line in metrics.splitlines():
        if line.startswith('kubernetes_feature_enabled{name="%s"' % gate):
            return line.split()[-1] == "1"
    return None
# The scheduler's own flags: without the gate among them it has the default
flags = inside("cat", "/etc/kubernetes/manifests/kube-scheduler.yaml")
set_on = None if gate + "=" not in flags else flags.split(gate + "=")[1].startswith("true")
cpuinfo = inside("cat", "/proc/cpuinfo")
meminfo = dict(l.split(":", 1) for l in inside("cat", "/proc/meminfo").splitlines())
classes = json.load(open(os.path.join(out, "runtimeclasses.json")))
json.dump({
    "kernel_release": inside("uname", "-r"),
    "kubernetes": cluster("get", "node", "-o", "jsonpath={.items[0].status.nodeInfo.kubeletVersion}").strip(),
    "feature_gate": {"name": gate, "scheduler_flag": set_on,
                     "kubelet": enabled(cluster("get", "--raw", "/api/v1/nodes/%s/proxy/metrics" % node))},
    # A machine inside a machine says so in its processor's flags
    "nested": any(l.startswith("flags") and " hypervisor" in l for l in cpuinfo.splitlines()),
    "cpus": sum(l.startswith("processor") for l in cpuinfo.splitlines()),
    "memory_gib": round(int(meminfo["MemTotal"].split()[0]) / 1048576, 1),
    "swap_lines": len(inside("cat", "/proc/swaps").splitlines()) - 1,
    "containerd": inside("containerd", "--version").split()[2],
    "runc": inside("runc", "--version").split()[2],
    "max_pods": {"before": int(pods_before), "now": int(pods_now)},
    "overhead": {c["metadata"]["name"]: c.get("overhead", {}).get("podFixed") for c in classes["items"]},
    "kata": json.load(open(os.path.join(out, "kata.json"))),
}, open(os.path.join(out, "node.json"), "w"), indent=1)
PY

say "the measures: $PART"
python3 -I -u scripts/cost_run.py "$PART" "$node" "$OUT" || fail "the measures did not finish"
say "what they say"
# -I: without it scripts/ is first on the path, and scripts/numbers.py stands in
# for the standard library's numbers, which statistics needs
python3 -I scripts/cost_read.py "$OUT/raw.json"
