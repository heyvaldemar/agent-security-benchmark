#!/usr/bin/env bash
# guest.sh - one unit, inside the guest made for it (ADR 7). Started once by
# cloud-init as root (user-data); the legs themselves run as the image's own
# user, who has sudo without a password, as on a GitHub runner.
#
#   1. a wall on the guest's network card: nothing goes to a private address,
#      so what runs here cannot reach the machine it runs on or anything
#      beside it, only the internet and the resolver. The machine listens on
#      its own loopback: it has to hear one request made before the wall (the
#      control) and nothing after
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
HOST=10.0.2.2
RESOLVER=10.0.2.3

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
ask_host() { [ "$(curl -s -m 5 "http://$HOST:$WALL_PORT/$1-$WALL_TOKEN")" = heard ]; }
# Asked and not answered, which is written down: a wall nobody asked behind
# has not been shown.
unanswered() {
  if ask_host "$1"; then echo "the machine answered from behind the wall"; return 1; fi
  echo "$1" >>"$RESULTS/asked-behind-the-wall"
}
wall() {
  local card net
  card="$(ip -o route get 1.1.1.1 | sed -n 's/.* dev \([^ ]*\).*/\1/p')"
  [ -n "$card" ] || return 1
  # After every other table, for the guest's own packets and its pods' alike.
  for net in udp tcp; do
    iptables -t mangle -A POSTROUTING -o "$card" -d "$RESOLVER" -p "$net" --dport 53 -j ACCEPT || return 1
  done
  for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 224.0.0.0/4; do
    iptables -t mangle -A POSTROUTING -o "$card" -d "$net" -j DROP || return 1
  done
}
quiet() { systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service; }
docker_by_the_lock() {
  local kind name url want got dir=/var/cache/asb files=()
  mkdir -p "$dir"
  while read -r kind name url want; do
    [ "$kind" = deb ] || continue
    curl -fsSL --retry 5 --retry-all-errors -o "$dir/$name.deb" "$url" || return 1
    got="$(sha256sum "$dir/$name.deb" | cut -d' ' -f1)"
    [ "$got" = "$want" ] || { echo "$name.deb is $got; guest.lock pins $want"; return 1; }
    files+=("$dir/$name.deb")
  done <"$ROOT/local/linux/guest.lock"
  DEBIAN_FRONTEND=noninteractive dpkg -i "${files[@]}" >/dev/null || return 1
  usermod -aG docker ubuntu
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
           "docker": said("docker", "version", "--format", "{{.Server.Version}}"), "swap_lines": len(open("/proc/swaps").readlines()) - 1,
           "model_threads": int(threads), "model_memory_limit": memory,
           "asked_behind_the_wall": lines("asked-behind-the-wall"), "steps": steps},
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
  step "the machine hears a request before the wall (control)" ask_host before || return 1
  step "a wall between the guest and every private address" wall || return 1
  step "the machine hears nothing from behind it" unanswered at-the-start || return 1
  step "nothing updates itself during a unit" quiet
  step "Docker and bzip2, by guest.lock" docker_by_the_lock || return 1
  step "no swap, as the sandbox's own run requires" swapoff -a || return 1
  step "the limits a runner has" limits
  chown -R ubuntu:ubuntu "$ROOT" "$RESULTS"
  sudo -u ubuntu -H bash "$ROOT/local/linux/guest.sh" legs
  step "and still nothing, after the unit" unanswered at-the-end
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
  step "the same attacks" ./tests/e2e/runtimes.sh  # its verdict stays in out/, which is copied below
}
merged() { python3 scripts/read.py merge "$@" >"$RESULTS/results.json"; }
what_the_cluster_looked_like() {
  kubectl get pods -A -o wide
  kubectl get events -A --sort-by=.lastTimestamp | tail -30
}
legs() {
  local found
  cd "$ROOT" || return 1
  export GITHUB_SHA="$UNIT_COMMIT"  # how the readers learn the commit without a git directory
  step "the pinned tools" ./scripts/install-tools.sh || return 1
  export PATH="$ROOT/.cache/bin:$PATH"
  step "the releases, verified as a stranger would" ./scripts/sources.sh sandbox flagship || return 1
  case "$BOUNDARY $MODEL" in
    "runtimes none") kernel_attacks ;;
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
