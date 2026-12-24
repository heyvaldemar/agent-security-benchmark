#!/usr/bin/env bash
# run.sh - what the user's systemd timer starts (ADR 7). Inside the night
# window it takes the queue's next unit, runs it in a guest made for it,
# deletes the guest, writes the record, and takes the next, until a gate is
# shut or the queue is done. No session and nobody is needed for any of it.
#
# What this machine itself runs is this script, its gates, night.py, git and
# qemu, all as the user who installed the timer. It never asks for root: the
# clusters, the swap that is turned off and every iptables rule are the
# guest's, and go with it.
#
# The guest (qemu with KVM, the image guest.lock pins, user-mode network):
#   in     the checkout's HEAD as a tar on a read-only disk, and a seed for
#          cloud-init on another. No folder of this machine is shared
#   out    a tar on a disk of its own, read here after the guest is off and
#          taken apart by night.py unpack. No port is opened to the guest and
#          nobody can log in to it
#   gone   its disk is an overlay in one directory, removed after every unit
#          and before the next
#
# Settings, each from the environment or the user's own settings file:
#   GUEST_CPUS GUEST_MEM_GIB GUEST_DISK_GIB   what a guest gets
#   QUEUE          another queue (CI)
#   ONE_UNIT=1     stop after one unit (CI)
#   NAMES_CHECK, LOCAL_RUNNER_EMAIL   for local/push.sh. Without them, or
#                  without the ssh host entry, records stay here and the
#                  status says so
#   GATE_*         a fact given in place of the machine's (gates.sh)
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
STATE="${ASB_STATE:-$HOME/.local/state/agent-security-benchmark}"
WORK="$STATE/linux"
RECORDS="$STATE/records"
QUEUE="${QUEUE:-$HERE/queue.tsv}"
export GUEST_CPUS="${GUEST_CPUS:-16}" GUEST_MEM_GIB="${GUEST_MEM_GIB:-40}" GUEST_DISK_GIB="${GUEST_DISK_GIB:-200}"
export GATE_STATE="$WORK"
GUEST="$WORK/guest"
qemu_pid="" ear_pid=""

say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
night() { python3 -I "$HERE/night.py" "$@"; }
status() { night status "$WORK/status.json" "$@"; }

# The guest and everything it was made of. Called after every unit, on the way
# out however this ends, and before a unit, for a start that was cut off.
gone() {
  [ -z "$qemu_pid" ] || { kill "$qemu_pid" 2>/dev/null; wait "$qemu_pid" 2>/dev/null; qemu_pid=""; }
  [ -z "$ear_pid" ] || { kill "$ear_pid" 2>/dev/null; wait "$ear_pid" 2>/dev/null; ear_pid=""; }
  rm -rf "$GUEST"
}

# guest BOUNDARY MODEL LOCK MINUTES: one guest, from its disk to its power-off.
# What it wrote is in $WORK/logs/$UNIT_ID after it.
guest() {
  local name url want got image logs="$WORK/logs/$UNIT_ID" port="" ends rc
  read -r _ name url want < <(grep '^image ' "$HERE/guest.lock")
  image="$WORK/image/$name.img"
  [ -f "$image" ] || { say "no image at $image ($url): run local/linux/install.sh"; return 1; }
  got="$(sha256sum "$image" | cut -d' ' -f1)"
  [ "$got" = "$want" ] || { say "the guest's image is $got and guest.lock pins $want: not started"; return 1; }
  mkdir -p "$GUEST/seed" "$logs"

  # Not through night(): a function put in the background is a shell of its
  # own, and killing that shell would leave the listener on this machine.
  python3 -I "$HERE/night.py" listen "$logs/wall.log" "$GUEST/port" &
  ear_pid=$!
  for _ in $(seq 1 50); do [ -s "$GUEST/port" ] && break; sleep 0.2; done
  port="$(cat "$GUEST/port" 2>/dev/null)"
  [ -n "$port" ] || { say "the ear on this machine's loopback did not open"; return 1; }

  qemu-img create -q -f qcow2 -b "$image" -F qcow2 "$GUEST/disk.qcow2" "${GUEST_DISK_GIB}G" || return 1
  git -C "$ROOT" archive --format=tar -o "$GUEST/input.tar" HEAD || return 1
  truncate -s 512M "$GUEST/results.img" || return 1
  printf 'instance-id: asb-%s\nlocal-hostname: asb-guest\n' "$UNIT_ID" >"$GUEST/seed/meta-data"
  # Three quarters of the guest's CPUs think, the rest run the cluster; the
  # model's memory is a ceiling, and leaves the cluster its own.
  sed -e "s/@BOUNDARY@/$1/" -e "s/@MODEL@/$2/" -e "s/@LOCK@/$3/" -e "s/@ID@/$UNIT_ID/" -e "s/@COMMIT@/$UNIT_COMMIT/" \
    -e "s/@THREADS@/$(((GUEST_CPUS * 3 + 3) / 4))/" -e "s/@MEMORY@/$((GUEST_MEM_GIB > 16 ? GUEST_MEM_GIB - 10 : 6))Gi/" \
    -e "s/@WALL_PORT@/$port/" -e "s/@WALL_TOKEN@/$UNIT_WALL_TOKEN/" \
    "$HERE/user-data" >"$GUEST/seed/user-data" || return 1

  # model-id: the guest needs the CPU's features and not its name, so what
  # the CPU is called cannot reach a log or a record. ipv6=off: the wall in
  # the guest is IPv4's. cache=unsafe: a disk that is deleted within hours is
  # never asked to survive a power cut.
  qemu-system-x86_64 \
    -name asb-guest -nodefaults -no-user-config -no-reboot -display none \
    -machine q35,accel=kvm -cpu host,model-id=guest -smp "$GUEST_CPUS" -m "${GUEST_MEM_GIB}G" \
    -sandbox on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny \
    -serial "file:$logs/console.log" -device virtio-rng-pci \
    -netdev user,id=net0,ipv6=off -device virtio-net-pci,netdev=net0,romfile= \
    -drive "if=virtio,file=$GUEST/disk.qcow2,format=qcow2,cache=unsafe,discard=unmap" \
    -drive "if=none,id=input,file=$GUEST/input.tar,format=raw,readonly=on" -device virtio-blk-pci,drive=input,serial=asb-input \
    -drive "if=none,id=results,file=$GUEST/results.img,format=raw,cache=unsafe" -device virtio-blk-pci,drive=results,serial=asb-results \
    -blockdev "driver=vvfat,node-name=seed,dir=$GUEST/seed,label=cidata,read-only=on" -device virtio-blk-pci,drive=seed,serial=asb-seed &
  qemu_pid=$!
  # The limit is held to the clock on the wall, not to time spent awake: a
  # machine put to sleep in the middle of a unit and opened in the morning
  # must not go on with it.
  ends=$(($(date +%s) + $4 * 60))
  while kill -0 "$qemu_pid" 2>/dev/null; do
    if [ "$(date +%s)" -ge "$ends" ]; then
      say "the guest is stopped at its limit of $4 minutes"
      kill "$qemu_pid" 2>/dev/null
      sleep 5
      kill -KILL "$qemu_pid" 2>/dev/null
      break
    fi
    sleep 5
  done
  wait "$qemu_pid" 2>/dev/null
  rc=$?
  qemu_pid=""
  say "qemu ended with $rc"
  night unpack "$GUEST/results.img" "$logs/results"
}

# Every record not pushed yet, by local/push.sh and its rules, each on a
# branch of its own. Prints one line for the status.
push_waiting() {
  local f base id waiting=() sent=0
  mkdir -p "$WORK/pushed"
  for f in "$RECORDS"/run-*.json; do
    base="$(basename "$f")"
    [[ "$base" =~ ^run-[0-9]{14}\.json$ ]] || continue
    [ -e "$WORK/pushed/$base" ] || waiting+=("$f")
  done
  [ ${#waiting[@]} -gt 0 ] || { echo "nothing waits to be pushed"; return; }
  if ! ssh -G asb-github 2>/dev/null | grep -qx 'hostname github.com'; then
    echo "not pushed: ${#waiting[@]} record(s) wait here, there is no ssh host entry asb-github"
    return
  fi
  if ! { [ -f "${NAMES_CHECK:-}" ] && [ -x "$NAMES_CHECK" ] && [ -n "${LOCAL_RUNNER_EMAIL:-}" ]; }; then
    echo "not pushed: ${#waiting[@]} record(s) wait here, NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"
    return
  fi
  for f in "${waiting[@]}"; do
    base="$(basename "$f")"
    id="${base//[!0-9]/}"
    if RECORDS_DIR="$RECORDS" LOCAL_RUNNER_NAME=linux-runner GIT_SSH_COMMAND="ssh -oBatchMode=yes" \
        sh "$ROOT/local/push.sh" "local-runs/${id:0:4}-${id:4:2}-${id:6:2}-linux$id" "$f" >&2; then
      : >"$WORK/pushed/$base"
      sent=$((sent + 1))
    fi
  done
  echo "pushed $sent of ${#waiting[@]} record(s) that waited"
}

mkdir -p "$WORK" "$RECORDS"
exec 9>"$WORK/lock"
flock -n 9 || { say "skipped: a unit is already running"; exit 0; }
trap gone EXIT
trap 'exit 143' TERM INT
gone

failed=0
while :; do
  read -r what boundary model lock minutes try < <(night next "$QUEUE" "$RECORDS" "$WORK/tries")
  case "$what" in
    run) ;;
    empty)
      pushed="$(push_waiting)"
      say "skipped: every unit on the queue has its record; $pushed"
      status "said=skipped: every unit on the queue has its record" "pushed=$pushed"
      break
      ;;
    *)
      say "the queue cannot be read: $boundary $model $lock $minutes $try"
      status "said=the queue cannot be read"
      failed=1
      break
      ;;
  esac
  if ! reason="$("$HERE/gates.sh" "$minutes")"; then
    say "skipped: $reason"
    status "said=skipped: $reason" "next=$boundary $model"
    break
  fi
  UNIT_ID="$(date -u +%Y%m%d%H%M%S)"
  UNIT_COMMIT="$(git -C "$ROOT" rev-parse HEAD)" || { say "$ROOT is no git checkout"; failed=1; break; }
  UNIT_WALL_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
  UNIT_TRY="$try"
  export UNIT_ID UNIT_COMMIT UNIT_WALL_TOKEN UNIT_TRY
  say "unit $UNIT_ID: $boundary, $model, try $try, up to $minutes minutes, a guest with $GUEST_CPUS CPUs and $GUEST_MEM_GIB GiB"
  status "said=running" "unit=$boundary $model" "unit_id=$UNIT_ID"
  night try "$WORK/tries" "$boundary" "$model"
  SECONDS=0
  guest "$boundary" "$model" "$lock" "$minutes"
  export UNIT_MINUTES=$(((SECONDS + 59) / 60))
  gone
  if [ -e "$GUEST" ]; then say "the guest's files are still there: $GUEST"; failed=1; break; fi
  say "the guest is gone, after $UNIT_MINUTES minutes"
  read -r what rest < <(night record "$WORK/logs/$UNIT_ID/results" "$WORK/logs/$UNIT_ID/wall.log" "$RECORDS" "$WORK/tries" \
    "$boundary" "$model" "$lock")
  say "$what $rest"
  pushed="$(push_waiting)"
  say "$pushed"
  status "said=$what: $boundary $model" "last=$UNIT_ID $boundary $model: $what, $UNIT_MINUTES minutes" "pushed=$pushed"
  # A unit that did not finish is left for the timer's next start, not tried
  # again at once against whatever stopped it.
  [ "$what" = finished ] || { failed=1; break; }
  [ "${ONE_UNIT:-0}" != 1 ] || break
done
exit "$failed"
