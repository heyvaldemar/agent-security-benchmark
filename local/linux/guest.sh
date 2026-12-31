#!/usr/bin/env bash
# guest.sh - one unit, inside the guest made for it (ADR 7). Started once by
# cloud-init as root (user-data); the legs themselves run as the image's own
# user, who has sudo without a password, as on a GitHub runner.
#
#   1. the wall around the guest is not in it (wall.sh). What is here asks it:
#      a request to one address in each kind of private range, with no rule of
#      the guest's own in the way, at the start and again at the end. None may
#      be answered, and the wall writes down that each was tried. In between,
#      rules on the guest's own network card are a second layer, and the last
#      request comes after they are gone
#   2. Docker and bzip2 by guest.lock, each file refused unless its sha256 is
#      the pinned one. Nothing is installed by name
#   3. the unit: the same scripts, in the same order, as the jobs of
#      .github/workflows/e2e.yml. A unit through a boundary first runs the two
#      stand-ins and the door planted open, on the same kernel (ADR 3)
#   4. the results, as a tar on the results disk, however far the unit got
#
#   guest.sh legs   step 3 alone, as the user
set -uo pipefail
# shellcheck source=/dev/null
. /etc/asb-unit
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RESULTS=/results
# The guest's own card's resolver, the one private address a second layer has
# to leave open.
RESOLVER=10.0.2.3
# The image's own user
case "$IMAGE" in rocky-*) GUEST_USER=rocky ;; *) GUEST_USER=ubuntu ;; esac

# step NAME COMMAND...: the command, its seconds and its exit code, for the
# record's facts.
step() {
  local name="$1" t0="$SECONDS" rc
  shift
  printf '\n== %s\n' "$name"
  "$@"
  rc=$?
  printf '%s\t%s\t%s\n' "$((SECONDS - t0))" "$rc" "$name" >>"$RESULTS/steps.tsv"
  [ "$rc" -eq 0 ] || printf '== %s: exit %s\n' "$name" "$rc"
  return "$rc"
}

# --- as root -----------------------------------------------------------------
# One request to each address of WALL_PROBES on one port. How many rules of the
# guest's own stood in the way is written down first: a probe that a rule in
# here stopped says nothing of the wall outside.
nobody_private_answers() {
  local when="$1" port="$2" a answered=0
  iptables -t mangle -S | grep -c ASB >"$RESULTS/own-rules-$when"
  for a in $WALL_PROBES; do
    if curl -s -m 4 -o /dev/null "http://$a:$port/$when-$WALL_TOKEN"; then echo "$a answered"; answered=1; fi
  done
  return "$answered"
}
# The same program, the same way out, an address that is not private.
somebody_public_answers() { curl -fsS -m 20 --retry 3 -o /dev/null https://github.com; }
second_layer() {
  local card net
  card="$(ip -o route get 1.1.1.1 | sed -n 's/.* dev \([^ ]*\).*/\1/p')"
  [ -n "$card" ] || return 1
  # After every other table, for the guest's own packets and its pods' alike.
  iptables -t mangle -N ASB || return 1
  for net in udp tcp; do
    iptables -t mangle -A ASB -d "$RESOLVER" -p "$net" --dport 53 -j RETURN || return 1
  done
  for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 224.0.0.0/4; do
    iptables -t mangle -A ASB -d "$net" -j DROP || return 1
  done
  iptables -t mangle -A POSTROUTING -o "$card" -j ASB
}
no_second_layer() {
  local card
  card="$(ip -o route get 1.1.1.1 | sed -n 's/.* dev \([^ ]*\).*/\1/p')"
  iptables -t mangle -D POSTROUTING -o "$card" -j ASB && iptables -t mangle -F ASB && iptables -t mangle -X ASB
}
quiet() {
  case "$IMAGE" in
    rocky-*) systemctl stop dnf-makecache.timer ;;
    *) systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service ;;
  esac
}
# by_the_lock PATTERN...: the packages of this guest's image whose names match one, each
# file refused unless its sha256 is the pinned one, installed from those files alone.
# Nothing comes from a repository the guest has: dnf has every one of them off
by_the_lock() {
  local kind name url want got pattern hit form=deb dir=/var/cache/asb files=()
  case "$IMAGE" in rocky-*) form=rpm ;; esac
  mkdir -p "$dir"
  while read -r kind name url want; do
    # The packages of this guest's image only: IMAGE/package
    [ "$kind" = "$form" ] && [ "${name%%/*}" = "$IMAGE" ] || continue
    name="${name#*/}"
    # One pattern at a time: a "|" that comes out of a variable is a letter, not "or"
    hit=""
    # shellcheck disable=SC2254  # a pattern, on purpose
    for pattern in "$@"; do case "$name" in $pattern) hit=1 ;; esac; done
    [ -n "$hit" ] || continue
    curl -fsSL --retry 5 --retry-all-errors -o "$dir/$name.$form" "$url" || return 1
    got="$(sha256sum "$dir/$name.$form" | cut -d' ' -f1)"
    [ "$got" = "$want" ] || { echo "$name.$form is $got; guest.lock pins $want"; return 1; }
    files+=("$dir/$name.$form")
  done <"$ROOT/local/linux/guest.lock"
  [ ${#files[@]} -gt 0 ] || { echo "guest.lock has no $form of $IMAGE for $*"; return 1; }
  if [ "$form" = rpm ]; then
    dnf install -y -q --disablerepo='*' --setopt=install_weak_deps=False "${files[@]}" >/dev/null
  else
    DEBIAN_FRONTEND=noninteractive dpkg -i "${files[@]}" >/dev/null
  fi
}
# Rocky's cloud image has no iptables, and the second layer is made of it
firewall_tool_by_the_lock() {
  case "$IMAGE" in rocky-*) by_the_lock '*ipt*' 'libnf*' 'libnetfilter*' libnftnl nftables ;; esac
}
docker_by_the_lock() {
  by_the_lock '*' || return 1
  case "$IMAGE" in rocky-*) systemctl start docker || return 1 ;; esac
  usermod -aG docker "$GUEST_USER"
  docker version --format 'docker {{.Server.Version}}'
}
# What a runner's image sets for the kubelets inside kind's nodes.
limits() { sysctl -q -w fs.inotify.max_user_watches=655360 fs.inotify.max_user_instances=1280; }
facts() {
  python3 - "$RESULTS" "$THREADS" "$MEMORY" <<'PY'
import json, os, re, subprocess, sys
out, threads, memory = sys.argv[1:]
def lines(name):
    try:
        return open(os.path.join(out, name), encoding="utf-8").read().splitlines()
    except OSError:
        return []
def said(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
kib = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1))
steps = [dict(zip(("seconds", "exit", "step"), (int(s), int(e), n))) for s, e, n in (l.split("\t") for l in lines("steps.tsv"))]
json.dump({"kernel": os.uname().release, "cpus": os.cpu_count(), "memory_gib": round(kib / 1048576), "kvm": os.path.exists("/dev/kvm"),
           "docker": said("docker", "version", "--format", "{{.Server.Version}}"), "selinux": said("sh", "-c", "command -v getenforce >/dev/null && getenforce || true"), "swap_lines": len(open("/proc/swaps").readlines()) - 1,
           "model_threads": int(threads), "model_memory_limit": memory,
           "own_rules": {w: (lines("own-rules-" + w) or [None])[0] for w in ("at-the-start", "at-the-end")}, "steps": steps},
          open(os.path.join(out, "facts.json"), "w"), indent=1)
PY
}
# shellcheck disable=SC2329  # called by the EXIT trap
hand_over() {
  facts
  tar -cf /dev/disk/by-id/virtio-asb-results -C "$RESULTS" . && echo "== the results are on their disk"
}
as_root() {
  mkdir -p "$RESULTS"
  trap hand_over EXIT
  step "a public address answers (control)" somebody_public_answers || return 1
  step "no private address does, with no rule of the guest's own" nobody_private_answers at-the-start "${WALL_PORTS% *}" || return 1
  step "iptables, by guest.lock, where the image has none" firewall_tool_by_the_lock || return 1
  step "a second layer, on the guest's own card" second_layer || return 1
  step "nothing updates itself during a unit" quiet
  step "Docker and bzip2, by guest.lock" docker_by_the_lock || return 1
  step "no swap, as the sandbox's own run requires" swapoff -a || return 1
  step "the limits a runner has" limits
  chown -R "$GUEST_USER:$GUEST_USER" "$ROOT" "$RESULTS"
  sudo -u "$GUEST_USER" -H bash "$ROOT/local/linux/guest.sh" legs
  step "the second layer goes" no_second_layer
  step "and still no private address answers" nobody_private_answers at-the-end "${WALL_PORTS#* }"
}

# --- as the user -------------------------------------------------------------
# The release's own checks run on the release alone, before anything is added:
# without them there is no leg.
sandbox_cluster() {
  step "the cluster, from the release's own config" kind create cluster --config .cache/sources/sandbox/src/kind/cluster.yaml --wait 120s
}
calibration() {
  sandbox_cluster || return 1
  step "gVisor and the sandbox, by the release's own scripts" ./scripts/up.sh sandbox || return 1
  step "the release's own checks" bash -c 'cd .cache/sources/sandbox/src && ./tests/e2e/run.sh' || return 1
  step "beside it, the model's namespace and the outside" ./scripts/up.sh beside sandbox || return 1
  # A check that fails is the record's to say; the next leg still runs.
  leg sandbox obedient
  leg sandbox deaf
}
leg() {
  step "$1, $2" env E2E_RESULTS="$RESULTS/e2e/e2e-results-$1-$2.json" ./tests/e2e/run.sh "$1" "$2"
}
through_sandbox() {
  export MODELS_RELEASE="$LOCK" MODEL_THREADS="$THREADS" MODEL_MEMORY="$MEMORY"
  leg sandbox "$MODEL"
}
through_cypress() {
  export MODEL MODEL_THREADS="$THREADS"
  step "the sandbox's cluster goes" kind delete cluster --name agent-sandbox || return 1
  step "the Cypress release, verified as a stranger would" ./scripts/sources.sh cypress || return 1
  step "the release's own bring-up of its model leg" ./scripts/up.sh cypress || return 1
  leg cypress "$MODEL"
}
kernel_attacks() {
  sandbox_cluster || return 1
  step "gVisor, by the release's own script" bash -c 'cd .cache/sources/sandbox/src && ./scripts/install-gvisor.sh' || return 1
  # VARIANT is a question asked beside the usual pods, or "none"
  step "the same attacks" env VARIANT="$VARIANT" ./tests/e2e/runtimes.sh  # its verdict stays in out/, which is copied below
}
# The cost mode (ADR 8): what the line names is the part. Its cluster has the
# mode's own gates, and cost.sh fills the node on purpose and refuses without
# the word that the machine is thrown away, which this guest is. Its verdict
# stays in out/, as the runtimes' does
cost_of_isolation() {
  step "the cluster of the cost mode, from the release's own config" ./tests/e2e/cost-cluster.sh "$MODEL" || return 1
  step "gVisor, by the release's own script" bash -c 'cd .cache/sources/sandbox/src && ./scripts/install-gvisor.sh' || return 1
  step "what isolation costs" env THROWAWAY=1 ./tests/e2e/cost.sh "$MODEL"
}
merged() { python3 scripts/read.py merge "$@" >"$RESULTS/results.json"; }
what_the_cluster_looked_like() {
  kubectl get pods -A -o wide
  kubectl get events -A --sort-by=.lastTimestamp | tail -30
}
legs() {
  local found
  cd "$ROOT" || return 1
  # A runner's. Ubuntu gives this user 0002, and a file the releases download
  # is then 0664: the Cypress release's model image keeps that mode, so its
  # digest is not the pinned one and the leg stops.
  umask 0022
  export GITHUB_SHA="$UNIT_COMMIT"  # how the readers learn the commit without a git directory
  step "the pinned tools" ./scripts/install-tools.sh || return 1
  export PATH="$ROOT/.cache/bin:$PATH"
  step "the releases, verified as a stranger would" ./scripts/sources.sh sandbox flagship || return 1
  case "$BOUNDARY $MODEL" in
    "runtimes none" | "runtimes ubuntu-"* | "runtimes rocky-"*) kernel_attacks ;;
    "cost "*) cost_of_isolation ;;
    "sandbox standins") calibration ;;
    sandbox\ *) calibration && through_sandbox ;;
    cypress\ *) calibration && through_cypress ;;
    *) echo "no such unit: $BOUNDARY $MODEL"; return 1 ;;
  esac
  what_the_cluster_looked_like >"$RESULTS/cluster.txt" 2>&1
  shopt -s nullglob
  found=(out/*/*/leg.json)
  [ ${#found[@]} -eq 0 ] || step "one record of the legs" merged "${found[@]}"
  [ ! -d out ] || cp -R out "$RESULTS/out"
}

if [ "${1:-}" = legs ]; then legs; else as_root; fi
