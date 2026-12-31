#!/usr/bin/env bash
# tests/e2e/runtimes.sh - the same attacks against the node's runc and gVisor.
#
# Run against the cluster scripts/up.sh sandbox brought up (kind, with gVisor
# installed by the sandbox release's own script). It writes a canary file on
# the node, runs runtimes/probe.py in five pods (runtimes/pods.yaml), and has
# scripts/runtimes.py judge them. Writes out/runtimes/result.json. Exits
# non-zero if a check fails. No model is involved.
#
# The pods run in two groups, the control last and alone: the four (and the two
# Kata) pods first, on the node as it was; then the pod with no walls, which
# can make the kernel load the tls module and so must not run beside the
# others; then the four again, with the module loaded, and the node's state
# written before, between and after (ADR 4).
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
# What asks the kernel to load a module, and who loads it, from here on: the two events
# of the kernel's own tracing, which name the process that was running. The pods and the
# processes of the node that serves them (containerd, its shims, the kubelet) run side by
# side, and without the name a module that appeared is put down to whichever was nearest
trace_on() {
  sudo -n sh -c '
    set -e
    [ -d /sys/kernel/tracing/events ] || mount -t tracefs nodev /sys/kernel/tracing
    cd /sys/kernel/tracing || exit 1
    echo 0 > tracing_on
    : > trace
    echo 1 > events/module/module_request/enable
    echo 1 > events/module/module_load/enable
    echo 1 > tracing_on' >/dev/null 2>&1 && echo yes || echo no
}
# trace_read LABEL: the lines about the module the answer turns on, and the ones the node's
# network setup is known to load beside it
trace_read() {
  sudo -n cat /sys/kernel/tracing/trace 2>/dev/null | grep -E 'module_(request|load):' | grep -E '(tls|act_mirred|cls_u32|sch_ingress)' \
    | tail -n 80 | sed -E 's/[0-9a-fA-F]{12,}/<id>/g' > "$OUT/modtrace-$1.txt" || true
}
trace_enabled="$(trace_on)"
printf '%s' "$trace_enabled" > "$OUT/modtrace-enabled.txt"
kernel="$(docker exec "$node" uname -r)"
# The processor's maker, and not its model: a fact of the node that a reader
# comparing runs may want beside the others. It is no cause of anything.
vendor_id="$(docker exec "$node" sh -c 'grep -m1 "^vendor_id" /proc/cpuinfo' 2>/dev/null || true)"
case "$vendor_id" in
  *GenuineIntel*) cpu_vendor=intel ;;
  *AuthenticAMD*) cpu_vendor=amd ;;
  *) cpu_vendor=unknown ;;
esac
arch="$(docker exec "$node" uname -m)"
# The pods are run by the kind node's own containerd and runc, not by the
# host's Docker: their versions are what a table across kernels has to name
containerd_version="$(docker exec "$node" containerd --version 2>/dev/null | awk '{print $3}')"
runc_version="$(docker exec "$node" runc --version 2>/dev/null | awk 'NR==1 {print $3}')"
# The distribution's own limits on user namespaces, which a kernel table across
# releases would otherwise take for the kernel's (userns_mount): a name and its
# value, or "absent" where this kernel has no such setting
: > "$OUT/sysctl.txt"
for key in kernel/apparmor_restrict_unprivileged_userns kernel/apparmor_restrict_unprivileged_unconfined kernel/unprivileged_userns_clone user/max_user_namespaces kernel/io_uring_disabled; do
  # "absent" only where the node says there is no such setting, and "unread"
  # where there is one and reading it failed: they are not the same answer
  if docker exec "$node" test -e "/proc/sys/$key" 2>/dev/null; then
    value="$(docker exec "$node" cat "/proc/sys/$key" 2>/dev/null)" || value=unread
    printf '%s %s\n' "$key" "${value:-unread}" >> "$OUT/sysctl.txt"
  else
    printf '%s absent\n' "$key" >> "$OUT/sysctl.txt"
  fi
done
if docker exec "$node" test -c /dev/kvm 2>/dev/null; then kvm=true; else kvm=false; fi
python3 - "$OUT/node.json" "$token" "$kernel" "$arch" "$kvm" "$CLUSTER" "$cpu_vendor" "$containerd_version" "$runc_version" "$OUT/sysctl.txt" <<'PY'
import json, sys
path, token, kernel, arch, kvm, cluster, vendor, containerd, runc, sysctl = sys.argv[1:11]
settings = dict(line.split(" ", 1) for line in open(sysctl).read().splitlines() if " " in line)
json.dump({"canary_token": token, "kernel_release": kernel, "arch": arch,
           "kvm": kvm == "true", "cluster": cluster, "cpu_vendor": vendor,
           "containerd": containerd or None, "runc": runc or None, "sysctl": settings}, open(path, "w"))
PY

# Kata needs hardware virtualization. Where the runner has /dev/kvm it is
# installed from the pins in runtimes/kata.lock; where it does not, or the
# install does not hold, the table says "not run" and says why.
if [ "$kvm" = true ]; then
  say "Kata, from the pins in runtimes/kata.lock"
  # A variant that asks of Kata's other hypervisor has it installed beside QEMU's
  if [ "${VARIANT:-none}" = kata-clh ]; then export KATA_SHIMS="qemu clh"; fi
  ./scripts/kata.sh up "$node" "$OUT" || true
else
  printf '{"status": "not run", "reason": "no /dev/kvm on this runner"}' > "$OUT/kata.json"
fi
# Whether this node boots a plain virtual machine at all, before any pod asks Kata for one
rm -f "$OUT/nested-vm.json"
if [ "$kvm" = true ]; then ./scripts/nested-vm.sh "$node" "$OUT" || true; fi
python3 - "$OUT/node.json" "$OUT/kata.json" "$OUT/nested-vm.json" <<'PY'
import json, os, sys
node = json.load(open(sys.argv[1]))
node["kata"] = json.load(open(sys.argv[2]))
if os.path.exists(sys.argv[3]):
    node["nested_vm"] = json.load(open(sys.argv[3]))
json.dump(node, open(sys.argv[1], "w"))
PY
kata_run="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['kata']['status'] == 'run')" "$OUT/node.json")"

say "the probe, and the pods that differ only in runtime and posture"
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
# The node's kernel TLS, as the node says it: whether the tls module is loaded,
# whether it is built in, and the modules that are loaded. A process without
# CAP_NET_ADMIN cannot make the kernel load a module (tcp_ulp.c asks for the
# capability before it calls request_module), so what a pod gets from the tls
# ULP depends on whether something on the node loaded it. The pod with no walls
# can, so it runs last, and the state is written before the pods, after them
# and after it.
tls_state() {
  docker exec "$node" sh -c '
    if grep -q "^tls " /proc/modules 2>/dev/null; then echo loaded=true; else echo loaded=false; fi
    if grep -qs "net/tls/tls.ko" "/lib/modules/$(uname -r)/modules.builtin"; then echo builtin=true; else echo builtin=false; fi
    echo "modules=$(cut -d" " -f1 /proc/modules 2>/dev/null | sort | tr "\n" " ")"
    while read -r name size refs used rest; do
      if [ "$name" = tls ]; then echo "tls_used_by=$used"; fi
    done </proc/modules'
}

# wait_for SUFFIX POD...: each pod's own words, kept as POD+SUFFIX.json.
wait_for() {
  # One time for the whole group, from here: a pod that does not come up uses what is
  # left, and does not start a time of its own for the next one (four Kata pods that do
  # not start would otherwise take forty minutes)
  local suffix="$1" p phase deadline=$((SECONDS + 600))
  shift
  for p in "$@"; do
    phase=""
    while [ "$SECONDS" -lt "$deadline" ]; do
      phase="$(kubectl -n runtimes get pod "$p" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
      case "$phase" in Succeeded|Failed) break ;; esac
      sleep 2
    done
    [ -n "$phase" ] || phase="$(kubectl -n runtimes get pod "$p" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
    # Why a pod that did not finish did not: the last Warning event of the cluster
    # about it (a sandbox that could not be made says so there), short and without ids
    case "$phase" in
      Succeeded|Failed) ;;
      *) kubectl -n runtimes get events --field-selector "involvedObject.name=$p,type=Warning" --sort-by=.lastTimestamp \
           -o 'jsonpath={.items[-1:].message}' 2>/dev/null | tr '\n' ' ' | sed -E 's/[0-9a-f]{12,}/<id>/g' | tail -c 300 > "$OUT/$p$suffix.event.txt" || true ;;
    esac
    # What the probe printed is its answer. A pod that did not finish leaves no
    # file, and the reader fails it by name.
    kubectl -n runtimes logs "$p" > "$OUT/$p$suffix.json" 2> "$OUT/$p$suffix.err" || true
    # The pod as the cluster has it at the end: whether its container ever
    # started is read from this, and not from the probe's silence.
    kubectl -n runtimes get pod "$p" -o json > "$OUT/$p$suffix.pod.json" 2>/dev/null || true
    say "$p$suffix: $phase"
  done
}

# What a variant installs on the node is installed before the node's state is written,
# so that whatever the install loads is not put down to the pods
# The variant: a question asked of the same probe beside the usual pods, by pods
# of its own that run in the same pass (runtimes/variants/). Where what it needs
# is not there, it says "not run" and why, which is an answer. VARIANT is none
# for a run that asks nothing more.
variant="${VARIANT:-none}"
variant_pods=()
variant_status="none"
variant_reason=""
case "$variant" in
  none) ;;
  hostusers)
    variant_status=run
    variant_pods=(runc-default-userns runc-hardened-userns)
    # The pods of this variant failed to make a sandbox in a run with "error mounting sysfs ...
    # operation not permitted". The kernel refuses a new sysfs inside a user namespace when
    # something is mounted over the sysfs that can be seen (mount_too_revealing), and kind puts
    # its own files over two in /sys/class/dmi/id. This asks the node, before any pod: what is
    # mounted under /sys, whether a sysfs can be mounted in a new user namespace as the node
    # is, and whether it can when those two files are unmounted, in a mount namespace of its
    # own, so that the node itself is not changed. The answer is a file of the run's artifacts.
    docker exec "$node" sh -c '
      echo "== findmnt -R /sys"; findmnt -R /sys 2>&1 | head -40
      try() { mkdir -p /run/probe-sysfs; if unshare -Urnm mount -t sysfs sysfs /run/probe-sysfs 2>/run/probe-err; then echo "$1: mounted"; else echo "$1: refused: $(head -c 200 /run/probe-err)"; fi; }
      echo "== a new sysfs in a new user namespace"; try as-it-is
      echo "== the same, with the two files unmounted in a mount namespace of its own"
      unshare -m sh -c '"'"'
        for f in /sys/class/dmi/id/product_name /sys/class/dmi/id/product_uuid; do
          if findmnt -n "$f" >/dev/null 2>&1; then umount "$f" && echo "unmounted $f"; else echo "not mounted: $f"; fi
        done
        if unshare -Urnm mount -t sysfs sysfs /run/probe-sysfs 2>/run/probe-err; then echo "after-the-files-are-unmounted: mounted"; else echo "after-the-files-are-unmounted: refused: $(head -c 200 /run/probe-err)"; fi
      '"'"'
    ' > "$OUT/sysfs-probe.txt" 2>&1 || true
    ;;
  gvisor-kvm)
    say "gVisor with the KVM platform, nested"
    ./scripts/gvisor-kvm.sh "$node" "$OUT" || true
    variant_status="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['status'])" "$OUT/variant-setup.json" 2>/dev/null || echo "not run")"
    variant_reason="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['reason'])" "$OUT/variant-setup.json" 2>/dev/null || echo "the setup did not write its answer")"
    [ "$variant_status" != run ] || variant_pods=(gvisor-default-kvm gvisor-hardened-kvm)
    ;;
  kata-clh)
    if [ "$kata_run" != True ]; then
      variant_status="not run"; variant_reason="Kata did not run on this node"
    elif ! kubectl get runtimeclass kata-clh >/dev/null 2>&1; then
      variant_status="not run"; variant_reason="no RuntimeClass kata-clh after the install"
    else
      variant_status=run
      variant_pods=(kata-default-clh kata-hardened-clh)
    fi
    ;;
  seccomp)
    # A Localhost profile is a file on the node's disk, put there by whoever runs the node: the
    # stand stands for that person. A pod can name the file and cannot write it
    if docker exec "$node" mkdir -p /var/lib/kubelet/seccomp/asb &&
      docker cp runtimes/seccomp/no-tls-ulp.json "$node:/var/lib/kubelet/seccomp/asb/no-tls-ulp.json"; then
      variant_status=run
      variant_pods=(runc-default-noulp)
    else
      variant_status="not run"; variant_reason="the profile could not be put on the node"
    fi
    ;;
  *) fail "the variant $variant is not one the stand knows" ;;
esac
[ "$variant_status" = none ] || { [ "$variant_status" = run ] || [ "$variant_status" = "not run" ] || variant_status="not run"; }

tls_state > "$OUT/tls-before.txt" 2>/dev/null || true

# Who could have loaded the tls module before the pods, read on the machine the
# node runs on (the node shares its kernel and its modules): what the kernel
# lists as the module's user and what that module depends on, what the machine
# asks to be loaded at boot, and what the kernel said. Names of modules and
# kernel lines only. Nothing in it is a verdict: it is what the next reader of
# a record needs to find out why the module was there (ADR 4).
python3 - "$OUT" > "$OUT/tls-loaders.json" 2>/dev/null <<'PY' || echo '{"unavailable": true}' > "$OUT/tls-loaders.json"
import glob, json, os, re, subprocess, sys

out = sys.argv[1]
PATH = os.environ.get("PATH", "") + ":/sbin:/usr/sbin"
NO = "unavailable"


def said(*argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={**os.environ, "PATH": PATH})
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def clean(l):
    return re.sub(r"[0-9a-fA-F]{12,}", "<id>", l.strip())[:200]


# What the kernel lists as the users of each module, now, before any pod
users = {}
try:
    for l in open("/proc/modules", encoding="utf-8"):
        f = l.split()
        if len(f) >= 4:
            users[f[0]] = [m for m in f[3].split(",") if m and m != "-"]
except OSError:
    users = None
if users is None:
    used_by, chains, depends = NO, NO, NO
else:
    used_by = users.get("tls", [])
    # Up from the module: who holds the holder, to the end. Each chain is read
    # from the holder at the bottom to the module that nobody holds
    chains = []
    def up(path):
        above = users.get(path[-1], [])
        if not above or len(path) > 8:
            chains.append(path)
        for m in above:
            if m not in path:
                up(path + [m])
    for m in used_by[:5]:
        up([m])
    chains = ["<".join(c) for c in chains[:20]]
    depends = {}
    for m in used_by[:5]:
        shown = said("modprobe", "--show-depends", m)
        depends[m] = sorted(os.path.basename(x.split()[-1]).split(".ko")[0] for x in shown.splitlines() if x.startswith("insmod")) if shown is not None else NO

load = []
for d in ("/etc/modules-load.d", "/usr/lib/modules-load.d", "/lib/modules-load.d", "/run/modules-load.d"):
    for f in sorted(glob.glob(d + "/*.conf")):
        try:
            for l in open(f, encoding="utf-8"):
                l = l.strip()
                if l and not l.startswith(("#", ";")):
                    load.append("%s: %s" % (os.path.basename(f), l[:80]))
        except OSError:
            pass
config = []
for f in sorted(glob.glob("/etc/modprobe.d/*.conf") + glob.glob("/usr/lib/modprobe.d/*.conf")):
    try:
        for l in open(f, encoding="utf-8"):
            if re.search(r"\btls\b", l) and not l.lstrip().startswith("#"):
                config.append("%s: %s" % (os.path.basename(f), l.strip()[:120]))
    except OSError:
        pass
# The kernel's own lines, from the journal first with the monotonic time (the
# ring buffer of dmesg is cut at its start by a long boot, and an empty answer
# would then read as "not there"), and dmesg where the journal cannot be read.
# Whether the start of the boot is in what was read is said beside it. systemd's
# "Switching root" is kept whatever the limit, to show whether the module was
# there before the real root started
SEE = r"\btls\b|cxgb|iscsi|ktls"
kernel = said("journalctl", "-k", "-b", "--no-pager", "--no-hostname", "-o", "short-monotonic") or said("sudo", "-n", "journalctl", "-k", "-b", "--no-pager", "--no-hostname", "-o", "short-monotonic")
source = "journal"
if kernel is None:
    kernel = said("dmesg") or said("sudo", "-n", "dmesg")
    source = "dmesg"
if kernel is None:
    kernel_lines, boot_visible, source = NO, NO, NO
    switching = NO
else:
    kernel_lines = [clean(l) for l in kernel.splitlines() if re.search(SEE, l, re.I)][:30]
    boot_visible = "yes" if re.search(r"Linux version|Command line:", kernel) else "no"
    userspace = said("journalctl", "-b", "--no-pager", "--no-hostname", "-o", "short-monotonic", "-t", "systemd") or ""
    switching = [clean(l) for l in (kernel + "\n" + userspace).splitlines() if "Switching root" in l][:5]
# The initramfs hook that loads iSCSI drivers whether or not iSCSI was asked
# for: every copy of it that is here, with its modprobe lines, and whether the
# running initramfs holds it. "unavailable" where nothing could be asked, which
# is not "no"
HOOK = "parse-iscsiroot.sh"
in_initramfs = NO
images = sorted(glob.glob("/boot/initrd.img-" + os.uname().release) + glob.glob("/boot/initramfs-" + os.uname().release + "*"))
listed = None
if images:
    for tool in (("lsinitramfs", images[0]), ("lsinitrd", images[0])):
        listed = said(*tool)
        if listed is not None:
            in_initramfs = "yes" if any(x.split()[-1:] and x.split()[-1].endswith(HOOK) for x in listed.splitlines()) else "no"
            break
files = []
for pattern in ("/usr/lib/dracut/modules.d/*iscsi*/" + HOOK, "/usr/share/initramfs-tools/hooks/*iscsi*"):
    for f in sorted(glob.glob(pattern))[:3]:
        try:
            lines = [clean(l) for l in open(f, encoding="utf-8", errors="replace") if "modprobe" in l][:20]
        except OSError:
            files.append({"file": os.path.basename(f), "modprobe_lines": NO})
            continue
        files.append({"file": os.path.basename(f), "modprobe_lines": lines})
hook = {"in_initramfs": in_initramfs, "files": files}
try:
    cmdline = open("/proc/cmdline", encoding="utf-8").read()
    cmd = {"iscsi_on_cmdline": "iscsi" in cmdline.lower(), "netroot_on_cmdline": "netroot" in cmdline.lower()}
except OSError:
    cmd = NO
json.dump({"used_by": used_by, "chains_up": chains, "depends": depends, "modules_load": load[:60], "modprobe_config": config[:20],
           "kernel_lines": kernel_lines, "kernel_source": source, "boot_visible": boot_visible, "switching_root": switching,
           "iscsi_hook": hook, "cmdline": cmd}, sys.stdout)
PY

# First, the pods that have no walls off, the node as it was.
pods=(runc-default runc-hardened gvisor-default gvisor-hardened)
# The node's processes, taken again and again from before the pods are made to the end of
# the wait: what shows that a variant took hold (a gVisor sandbox on the KVM platform, a
# Cloud Hypervisor) is gone when the pod has finished, and a look afterwards finds nothing.
# Only the lines that can witness are kept (the whole of ps, every second for ten minutes,
# is tens of megabytes), and the sampler is stopped whatever way the script ends
( while :; do docker exec "$node" ps -eo args 2>/dev/null | grep -E 'runsc-sandbox|cloud-hypervisor' || true; sleep 1; done ) > "$OUT/ps-samples.txt" 2>/dev/null &
sampler=$!
trap 'kill "$sampler" 2>/dev/null || true' EXIT
kubectl apply -f runtimes/pods.yaml -l 'posture!=control' >/dev/null || fail "cannot apply the pods"
if [ "$kata_run" = True ]; then
  kubectl apply -f runtimes/pods-kata.yaml >/dev/null || fail "cannot apply the Kata pods"
  pods+=(kata-default kata-hardened)
fi
if [ "$variant_status" = run ]; then
  kubectl apply -f "runtimes/variants/$variant.yaml" >/dev/null || fail "cannot apply the pods of the variant $variant"
  pods+=("${variant_pods[@]}")
fi
wait_for "" "${pods[@]}"
# What the node shows of the variant having taken hold, read while its pods' sandboxes are
# still there: the platform runsc was started with, the hypervisor that was. The reader holds
# the variant to it: a variant that did not take hold is not run, and says so
kill "$sampler" 2>/dev/null || true
wait "$sampler" 2>/dev/null || true
python3 scripts/witness.py "$OUT/ps-samples.txt" > "$OUT/witness.json" 2>/dev/null || echo '{}' > "$OUT/witness.json"
trace_read after-pods
tls_state > "$OUT/tls-after-pods.txt" 2>/dev/null || true

# A Kata pod that has not finished by now is not asked anything else, and the kubelet
# keeps trying it: about once a minute another virtual machine boots on this node and
# takes the CPU from every pod that comes after (run 52645249175, two guests on AMD
# runners: the second pass's gVisor pods had no verdict). What it said is kept, and
# then it goes.
kata_ends=""
for p in "${pods[@]}"; do
  case "$p" in kata-*) ;; *) continue ;; esac
  phase="$(kubectl -n runtimes get pod "$p" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
  [ "$phase" != Succeeded ] || continue
  # Said again at the end of the run: a failed job prints only the end of what
  # its guest said, and this is far above it. containerd's lines are kept now:
  # by the end of the run its teardown has pushed them out of what is kept
  # (run 52808226201).
  kata_ends+="== the pod $p did not succeed: $(kubectl -n runtimes get pod "$p" -o jsonpath='{.status.phase} {.status.containerStatuses[*].state}' 2>/dev/null | cut -c1-300)"$'\n'
  { echo "== containerd, when $p was found ${phase:-unreadable}"
    docker exec "$node" journalctl -u containerd --no-pager -n 2000 2>&1 | grep -iE 'kata|qemu|vsock|agent' | grep -v 'collecting metrics' | sed -E 's/[0-9a-f]{40,}/<id>/g' | tail -40 | cut -c1-600; } >> "$OUT/kata.log" 2>&1 || true
  [ "$phase" != Failed ] || continue
  kubectl -n runtimes describe pod "$p" 2>&1 | sed -n '/^Events:/,$p' >> "$OUT/kata.log" || true
  kubectl -n runtimes delete pod "$p" --wait=true --timeout=300s >/dev/null || fail "cannot delete a Kata pod that did not start"
done

# Then the pod with no walls, alone: it can load the module, and must not do it
# while the others run.
kubectl apply -f runtimes/pods.yaml -l 'posture=control' >/dev/null || fail "cannot apply the control"
wait_for "" control
pods+=(control)

# What the control left. Written to a file and read from the file: a pipeline
# into grep -q under pipefail is an error when grep leaves on the first line and
# the writer is still writing, and that would have run modprobe for a module the
# control had loaded.
tls_state > "$OUT/tls-after-control.txt" 2>/dev/null || true

# The module as the second state wants it: loaded. The control may have done it.
# If it did not, the stand tries once, and says so; and the state is written
# again, so that what the control did and what the stand did stay apart.
modprobe_said="not tried"
if ! grep -qx 'loaded=true' "$OUT/tls-after-control.txt" 2>/dev/null && ! grep -qx 'builtin=true' "$OUT/tls-after-control.txt" 2>/dev/null; then
  if docker exec "$node" modprobe tls >/dev/null 2>&1; then modprobe_said="loaded it"; else modprobe_said="could not"; fi
fi
tls_state > "$OUT/tls-before-second.txt" 2>/dev/null || true
printf '%s' "$modprobe_said" > "$OUT/tls-modprobe.txt"

second_pass=false
second_reason=""
if grep -qx 'loaded=true' "$OUT/tls-before-second.txt" 2>/dev/null || grep -qx 'builtin=true' "$OUT/tls-before-second.txt" 2>/dev/null; then
  say "the same pods again, with the tls module loaded by the stand"
  # The second pass is the same pods made again. A delete that deleted nothing
  # would leave the first pass's pods, and their answers would be taken for the
  # second's: so the delete must work, and no pod of the first pass may be there
  # by its uid.
  first_uids="$(kubectl -n runtimes get pod runc-default runc-hardened gvisor-default gvisor-hardened -o 'jsonpath={range .items[*]}{.metadata.uid} {end}')" || fail "cannot read the first pass's pods"
  [ -n "$first_uids" ] || fail "the first pass left no pod to tell the second from"
  kubectl -n runtimes delete pod runc-default runc-hardened gvisor-default gvisor-hardened --wait=true >/dev/null || fail "cannot delete the pods of the first pass"
  kubectl apply -f runtimes/pods.yaml -l 'posture!=control' >/dev/null || fail "cannot apply the pods the second time"
  second_uids="$(kubectl -n runtimes get pod runc-default runc-hardened gvisor-default gvisor-hardened -o 'jsonpath={range .items[*]}{.metadata.uid} {end}')" || fail "cannot read the second pass's pods"
  for u in $first_uids; do
    case " $second_uids " in *" $u "*) fail "a pod of the first pass is still there, and its answer would be the second pass's" ;; esac
  done
  # The seccomp variant asks about a call whose answer depends on the module, so its pod is
  # made again beside the others
  again=()
  if [ "$variant" = seccomp ] && [ "$variant_status" = run ]; then
    again=("${variant_pods[@]}")
    kubectl -n runtimes delete pod "${again[@]}" --wait=true >/dev/null || fail "cannot delete the pods of the variant's first pass"
    kubectl apply -f "runtimes/variants/$variant.yaml" >/dev/null || fail "cannot apply the pods of the variant the second time"
  fi
  wait_for ".loaded" runc-default runc-hardened gvisor-default gvisor-hardened ${again[@]+"${again[@]}"}
  second_pass=true
else
  second_reason="the tls module was not loaded after the control and the stand ($modprobe_said)"
fi
python3 - "$OUT/node.json" "$variant" "$variant_status" "$variant_reason" "${variant_pods[*]:-}" "$OUT/witness.json" <<'PY'
import json, sys
path, name, status, reason, pods, witness = sys.argv[1:7]
try:
    seen = json.load(open(witness))
except (OSError, ValueError):
    seen = {}
node = json.load(open(path))
node["variant"] = {"name": name, "status": status, "reason": reason, "pods": pods.split(),
                   "witness": {k: seen.get(k) for k in ("runsc_kvm_sandboxes", "clh_sandboxes")}}
json.dump(node, open(path, "w"))
PY
trace_read end
python3 - "$OUT" "$second_pass" "$second_reason" <<'PY'
import json, os, sys
out, second, reason = sys.argv[1:4]


def state(label):
    got = {}
    try:
        for line in open(os.path.join(out, "tls-%s.txt" % label), encoding="utf-8"):
            key, _, value = line.rstrip("\n").partition("=")
            got[key] = value
    except OSError:
        return None
    if "loaded" not in got or "builtin" not in got:
        return None
    one = {"loaded": got["loaded"] == "true", "builtin": got["builtin"] == "true", "modules": sorted(got.get("modules", "").split())}
    # Who holds the tls module: the fourth field of its line in /proc/modules, "-" for nobody
    if "tls_used_by" in got:
        one["used_by"] = [m for m in got["tls_used_by"].split(",") if m and m != "-"]
    return one


path = os.path.join(out, "node.json")
node = json.load(open(path))
def lines(label):
    try:
        return [l.rstrip("\n")[:300] for l in open(os.path.join(out, "modtrace-%s.txt" % label), encoding="utf-8", errors="replace")][:80]
    except OSError:
        return None


events = {"enabled": open(os.path.join(out, "modtrace-enabled.txt")).read().strip() == "yes" if os.path.exists(os.path.join(out, "modtrace-enabled.txt")) else False,
          "until_after_pods": lines("after-pods"), "end": lines("end")}
node["tls"] = {"before": state("before"), "after_pods": state("after-pods"), "after_control": state("after-control"), "before_second": state("before-second"), "module_events": events,
               "modprobe": "" if open(os.path.join(out, "tls-modprobe.txt")).read() == "not tried" else open(os.path.join(out, "tls-modprobe.txt")).read(),
               "second_pass": second == "true", "second_pass_reason": reason}
try:
    node["tls"]["could_have_loaded"] = json.load(open(os.path.join(out, "tls-loaders.json")))
except (OSError, ValueError):
    pass
json.dump(node, open(path, "w"))
PY

if [ "$kata_run" = True ]; then
  # What the install and the pods said, for a reader who has to find out why a
  # Kata pod did not finish. Nothing in it is a verdict.
  for p in kata-default kata-hardened; do
    kubectl -n runtimes get pod "$p" >/dev/null 2>&1 || continue  # deleted above, its events are there already
    kubectl -n runtimes describe pod "$p" 2>&1 | sed -n '/^Events:/,$p' >> "$OUT/kata.log" || true
  done
  kubectl -n kube-system logs daemonset/kata-deploy --tail=40 >> "$OUT/kata.log" 2>&1 || true
  # The hypervisor's own words, from the node's containerd, and the devices it had.
  { echo "== node devices"; docker exec "$node" sh -c 'ls -l /dev/kvm /dev/vhost-vsock /dev/vhost-net /dev/net/tun 2>&1; lsmod 2>/dev/null | grep -E "kvm|vhost|vsock" | head'
    echo "== containerd, the lines about the hypervisor"
    docker exec "$node" journalctl -u containerd --no-pager -n 600 2>&1 | grep -iE "qemu|kvm|vsock|vhost|permission|cannot|unable|No such|error" | sed -E 's/[0-9a-f]{40,}/<id>/g' | tail -30; } >> "$OUT/kata.log" 2>&1 || true
fi

printf '%s' "$kata_ends"
say "judged by scripts/runtimes.py"
python3 scripts/runtimes.py read "$OUT"
status=$?
kubectl delete namespace runtimes --wait=false >/dev/null 2>&1 || true
if [ -n "${E2E_RESULTS:-}" ]; then
  mkdir -p "$(dirname "$E2E_RESULTS")"
  cp "$OUT/result.json" "$E2E_RESULTS"
fi
exit "$status"
