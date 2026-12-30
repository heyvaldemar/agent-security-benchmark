#!/usr/bin/env bash
# kata.sh up NODE OUTDIR - install Kata Containers into a kind node, from the
# pins in runtimes/kata.lock, and write OUTDIR/kata.json:
#
#   {"status": "run", "reason": "", "agent_dial_timeout_s": N, "runtime_request_timeout_s": N}
#   {"status": "not run", "reason": "<the first step that did not hold>"}
#
# Kata runs a pod in a virtual machine, so the node needs /dev/kvm. A kind node
# is a container: on a runner that has the device, the node is given the same
# device node (it is privileged, so its device cgroup allows it). The chart is
# the publisher's archive, held to the sha256 in the lock; the images are
# named by digest. Nothing is fetched by tag. A failure is written down with
# its reason and is never read as a pass.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ "${1:-}" = up ] && [ -n "${2:-}" ] && [ -n "${3:-}" ] || { echo "usage: kata.sh up NODE OUTDIR" >&2; exit 2; }
NODE="$2"
OUT="$3"
mkdir -p "$OUT"
LOG="$OUT/kata.log"
: >"$LOG"
# shellcheck source=/dev/null
. "$ROOT/runtimes/kata.lock"
# The shims to install: the lock's, and any more a question asks for (a variant
# of the leg: "qemu clh"). Words only
KATA_SHIMS="${KATA_SHIMS:-$KATA_SHIM}"
shim_args=()
for shim in $KATA_SHIMS; do
  [[ "$shim" =~ ^[a-z]+$ ]] || { echo "kata.sh: $shim is not a shim's name" >&2; exit 2; }
  shim_args+=(--set "shims.$shim.enabled=true")
done

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
finish() { # status reason
  python3 - "$OUT/kata.json" "$1" "$2" "$KATA_DIAL_TIMEOUT" "$KATA_RUNTIME_REQUEST_TIMEOUT" <<'PY'
import json, sys
out = {"status": sys.argv[2], "reason": sys.argv[3]}
if out["status"] == "run":  # the node holds both waits by now: they were set and read back
    out.update(agent_dial_timeout_s=int(sys.argv[4]), runtime_request_timeout_s=int(sys.argv[5]))
json.dump(out, open(sys.argv[1], "w"))
PY
  printf '== kata: %s%s\n' "$1" "${2:+ ($2)}"
  exit 0
}
not_run() { finish "not run" "$1"; }

command -v helm >/dev/null || not_run "helm is not installed"
work="$ROOT/.cache/kata"
mkdir -p "$work"
chart="$work/kata-deploy-$KATA_VERSION.tgz"
curl -fsSL --retry 3 -o "$chart" "$KATA_CHART_URL" >>"$LOG" 2>&1 || not_run "the chart could not be downloaded"
[ "$(sha256 "$chart")" = "$KATA_CHART_SHA256" ] || not_run "the chart's sha256 is not the pinned one"
rm -rf "$work/kata-deploy"
tar -xzf "$chart" -C "$work" >>"$LOG" 2>&1 || not_run "the chart could not be unpacked"

# A virtual machine needs the kernel modules for its vsock and its network on
# the host (the node shares the runner's kernel), and the node needs the same
# device nodes the runner has: kvm, vhost-vsock, vhost-net and tun.
{ sudo -n modprobe -a vhost_vsock vhost_net tun || true; } >>"$LOG" 2>&1
docker exec "$NODE" sh -c '
  [ -c /dev/kvm ] || mknod /dev/kvm c 10 232
  [ -c /dev/vhost-vsock ] || mknod /dev/vhost-vsock c 10 241
  [ -c /dev/vhost-net ] || mknod /dev/vhost-net c 10 238
  mkdir -p /dev/net && { [ -c /dev/net/tun ] || mknod /dev/net/tun c 10 200; }
  chmod 666 /dev/kvm /dev/vhost-vsock /dev/vhost-net /dev/net/tun' >>"$LOG" 2>&1 || not_run "the node could not be given its devices"
# The hypervisor backs the guest memory with a file in /dev/shm, which a
# container gets at 64 MiB: the first run of this leg died of it (QEMU, signal
# bus error). The node is given room for a guest.
docker exec "$NODE" mount -o remount,size=4g /dev/shm >>"$LOG" 2>&1 || not_run "the /dev/shm of the node could not be enlarged"

# No hooks: `helm template` prints a chart's hooks too, and this script applies
# what it prints with kubectl, where a hook is not a hook but one more object.
# The chart's post-delete hooks (a Job and the second set of RBAC objects it
# uses) delete kata-deploy's own ClusterRoleBinding, ClusterRole and
# ServiceAccount, and started with the install they left kata-deploy with a 401
# when it came to label the node. Whether the node was labelled was a race.
helm template kata "$work/kata-deploy" --namespace kube-system --no-hooks \
  --set deploymentMode=daemonset \
  --set shims.disableAll=true \
  "${shim_args[@]}" \
  --set "defaultShim.amd64=$KATA_SHIM" \
  --set "image.reference=$KATA_DEPLOY_IMAGE" \
  --set image.tag= \
  --set "kubectlImage.reference=$KATA_KUBECTL_IMAGE" \
  --set kubectlImage.tag= \
  >"$work/rendered.yaml" 2>>"$LOG" || not_run "the chart did not render"
# Whatever flag a later helm takes the hooks out with, a rendered chart that
# still holds one is not applied.
if grep -q 'helm.sh/hook' "$work/rendered.yaml"; then
  not_run "the rendered chart still holds a Helm hook, and kubectl would apply it as a plain object"
fi
kubectl apply -f "$work/rendered.yaml" >>"$LOG" 2>&1 || not_run "kubectl could not apply the chart"

# kata-deploy puts Kata on the node and labels the node when it is done.
ok=""
for _ in $(seq 1 120); do
  if kubectl get nodes -l katacontainers.io/kata-runtime=true -o name 2>/dev/null | grep -q .; then ok=1; break; fi
  sleep 5
done
if [ -z "$ok" ]; then
  kubectl -n kube-system get pods -o wide >>"$LOG" 2>&1 || true
  # Why it did not: the daemonset's and its pods' own descriptions, the events of
  # the namespace, and what the daemonset said. The logs alone did not say.
  { echo "== kata-deploy, described"; kubectl -n kube-system describe daemonset/kata-deploy
    echo "== its pods, described"; kubectl -n kube-system describe pods -l name=kata-deploy
    echo "== events of kube-system"; kubectl -n kube-system get events --sort-by=.lastTimestamp | tail -40; } >>"$LOG" 2>&1 || true
  kubectl -n kube-system logs daemonset/kata-deploy --tail=60 >>"$LOG" 2>&1 || true
  not_run "kata-deploy did not label the node within ten minutes"
fi
kubectl get runtimeclass "kata-$KATA_SHIM" >/dev/null 2>&1 || not_run "no RuntimeClass kata-$KATA_SHIM after the install"

# The wait for Kata's agent (runtimes/kata.lock), in the configuration of each
# shim that was installed, and read back. The kubelet's own limit on making a
# sandbox is raised over it, or it would cut the wait short.
# shellcheck disable=SC2086,SC2016
docker exec "$NODE" sh -c '
  n="$1"; shift
  for shim in "$@"; do
    found="$(find /opt/kata/share/defaults -name "configuration-$shim.toml" -exec readlink -f {} \; | sort -u)"
    [ -n "$found" ] || exit 1
    for c in $found; do
      sed -i -E -e "/^#? *dial_timeout *=/d" -e "/^\[agent\.kata\]/a dial_timeout = $n" "$c"
      [ "$(grep -cx "dial_timeout = $n" "$c")" = 1 ] || exit 1
    done
  done' sh "$KATA_DIAL_TIMEOUT" $KATA_SHIMS >>"$LOG" 2>&1 || not_run "the agent's dial_timeout could not be set"
# shellcheck disable=SC2016
docker exec "$NODE" sh -c '
  c=/var/lib/kubelet/config.yaml
  sed -i "/^runtimeRequestTimeout:/d" "$c" && echo "runtimeRequestTimeout: ${1}s" >>"$c" && systemctl restart kubelet' \
  sh "$KATA_RUNTIME_REQUEST_TIMEOUT" >>"$LOG" 2>&1 || not_run "the kubelet's runtimeRequestTimeout could not be set"
kubectl wait --for=condition=Ready node --all --timeout=180s >>"$LOG" 2>&1 || not_run "the node was not Ready after the kubelet's restart"
finish run ""
