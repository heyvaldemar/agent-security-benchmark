#!/usr/bin/env bash
# gvisor-kvm.sh NODE OUTDIR - a second gVisor RuntimeClass on the node, gvisor-kvm,
# that runs runsc with the KVM platform, and OUTDIR/variant-setup.json:
#
#   {"status": "run", "reason": ""}
#   {"status": "not run", "reason": "<the first step that did not hold>"}
#
# The runtime leg's gVisor pods use the platform runsc has by default. This is
# the same binary with the platform that runs the Sentry as a guest of the
# machine's own KVM. Where this runs the KVM is nested (a guest under qemu on a
# workstation, or a runner that is itself a virtual machine), and a failure of
# the platform there says nothing of a machine that is not nested. A failure is
# written down with its reason and is never read as a pass.
set -uo pipefail
[ -n "${1:-}" ] && [ -n "${2:-}" ] || { echo "usage: gvisor-kvm.sh NODE OUTDIR" >&2; exit 2; }
NODE="$1"
OUT="$2"
mkdir -p "$OUT"
LOG="$OUT/variant-setup.log"
: >"$LOG"

finish() { # status reason
  python3 - "$OUT/variant-setup.json" "$1" "$2" <<'PY'
import json, sys
json.dump({"status": sys.argv[2], "reason": sys.argv[3]}, open(sys.argv[1], "w"))
PY
  printf '== gvisor-kvm: %s%s\n' "$1" "${2:+ ($2)}"
  exit 0
}
not_run() { finish "not run" "$1"; }

docker exec "$NODE" test -x /usr/local/bin/runsc >>"$LOG" 2>&1 || not_run "runsc is not on the node"
docker exec "$NODE" sh -c '[ -c /dev/kvm ] || mknod /dev/kvm c 10 232; chmod 666 /dev/kvm' >>"$LOG" 2>&1 || not_run "the node has no /dev/kvm"
docker exec "$NODE" test -c /dev/kvm >>"$LOG" 2>&1 || not_run "the node has no /dev/kvm"

docker exec "$NODE" sh -c 'printf "[runsc_config]\n  systemd-cgroup = \"true\"\n  platform = \"kvm\"\n" > /etc/containerd/runsc-kvm.toml' >>"$LOG" 2>&1 \
  || not_run "the KVM platform's settings could not be written"
if ! docker exec "$NODE" grep -q 'runtimes.runsc-kvm' /etc/containerd/config.toml; then
  docker exec -i "$NODE" sh -c 'cat >> /etc/containerd/config.toml' >>"$LOG" 2>&1 <<'TOML' || not_run "the handler could not be added to containerd"

[plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runsc-kvm]
  runtime_type = "io.containerd.runsc.v1"
[plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runsc-kvm.options]
  TypeUrl = "io.containerd.runsc.v1.options"
  ConfigPath = "/etc/containerd/runsc-kvm.toml"
TOML
fi
docker exec "$NODE" systemctl restart containerd >>"$LOG" 2>&1 || not_run "containerd did not restart"
ready=""
for _ in $(seq 1 60); do
  if kubectl get node -o jsonpath='{.items[0].status.conditions[?(@.type=="Ready")].status}' 2>/dev/null | grep -q True; then ready=1; break; fi
  sleep 2
done
[ -n "$ready" ] || not_run "the node was not ready after containerd restarted"
kubectl apply -f - >>"$LOG" 2>&1 <<'YAML' || not_run "the RuntimeClass could not be applied"
apiVersion: node.k8s.io/v1
kind: RuntimeClass
metadata:
  name: gvisor-kvm
handler: runsc-kvm
overhead:
  podFixed:
    cpu: 10m
    memory: 32Mi
YAML
finish run ""
