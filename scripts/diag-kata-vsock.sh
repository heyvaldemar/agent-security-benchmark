#!/usr/bin/env bash
# A diagnostic of one branch, never merged: diag-kata-vsock.sh NODE OUTDIR.
# One question: on a runner with an AMD CPU, is Kata's agent slower than the
# time it is given, or does it never come up? One Kata pod, with the agent given
# 900 seconds instead of the default, the kubelet 20 minutes, and the Kata
# guest's console in the node's journal.
set -uo pipefail
NODE="$1"
OUT="$2"
LOG="$OUT/diag-kata.txt"
exec > >(tee "$LOG") 2>&1

echo "== diag: Kata's configuration, patched"
docker exec "$NODE" sh -c '
  for f in $(find /opt/kata/share/defaults -name "configuration-qemu.toml"); do
    c="$(readlink -f "$f")"
    sed -i -E -e "s/^#? *enable_debug *=.*/enable_debug = true/" -e "/^#? *dial_timeout *=/d" \
      -e "/^\[agent\.kata\]/a dial_timeout = 900" \
      -e "s/^(kernel_params *= *\")/\1agent.log=debug /" "$c"
    echo "$c"
    grep -nE "^(\[agent|enable_debug|dial_timeout|create_container_timeout|kernel_params|default_memory|default_vcpus)" "$c"
  done'
docker exec "$NODE" sh -c 'sed -i "/^runtimeRequestTimeout:/d" /var/lib/kubelet/config.yaml && echo "runtimeRequestTimeout: 20m" >> /var/lib/kubelet/config.yaml && systemctl restart kubelet'
kubectl wait --for=condition=Ready node --all --timeout=180s

since="$(docker exec "$NODE" date '+%Y-%m-%d %H:%M:%S')"
kubectl apply -f runtimes/pods-kata.yaml >/dev/null
kubectl -n runtimes delete pod kata-hardened --grace-period=0 --force >/dev/null 2>&1
start=$(date +%s)
phase=""
while [ $(($(date +%s) - start)) -lt 1020 ]; do
  phase="$(kubectl -n runtimes get pod kata-default -o jsonpath='{.status.phase}' 2>/dev/null)"
  case "$phase" in Running | Succeeded | Failed) break ;; esac
  # the first refused sandbox ends the question too: the kubelet would only try again
  kubectl -n runtimes get events --field-selector reason=FailedCreatePodSandBox -o name 2>/dev/null | grep -q . && break
  sleep 10
done
echo "== diag: the pod is ${phase:-unknown} after $(($(date +%s) - start)) s"
kubectl -n runtimes describe pod kata-default | sed -n '/^Events:/,$p' | cut -c1-600

docker exec "$NODE" journalctl -u containerd --no-pager -o short --since "$since" >"$OUT/diag-containerd.log" 2>&1
echo "== diag: journal lines $(wc -l <"$OUT/diag-containerd.log")"
echo "== diag: the steps of the sandbox"
grep -E 'launching|Start logging QEMU|QMP details|New client|timed out|[Aa]gent started|Sandbox is started|QEMU exited|level=(error|fatal)' "$OUT/diag-containerd.log" |
  sed -E 's/[0-9a-f]{32,}/<id>/g' | cut -c1-400 | head -40
echo "== diag: the Kata guest's console, its start"
grep 'vmconsole=' "$OUT/diag-containerd.log" | sed -E 's/.*(time="[^"]*").*vmconsole=/\1 /' | cut -c1-240 | head -30
echo "== diag: the Kata guest's console, its end"
grep 'vmconsole=' "$OUT/diag-containerd.log" | sed -E 's/.*(time="[^"]*").*vmconsole=/\1 /' | cut -c1-240 | tail -60
exit 0
