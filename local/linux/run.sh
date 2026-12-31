#!/usr/bin/env bash
# run.sh - what the user's systemd timer starts (ADR 7). Inside the night
# window it takes the queue's next unit, runs it in a guest made for it,
# deletes the guest, writes the record, and takes the next, until a gate is
# shut or the queue is done. No session and nobody is needed for any of it.
#
# What this machine itself runs is this script, its gates, night.py, git, and
# qemu behind wall.sh, all as the user who installed the timer. It never asks
# for root: the clusters, the swap that is turned off and every iptables rule
# are the guest's, and go with it.
#
# The guest (qemu with KVM, the image guest.lock pins):
#   wall   qemu runs in a network namespace whose rules let nothing through to
#          a private address or to one of this machine's own (wall.sh). When
#          those change, the guest is stopped. The rules are not in the guest, so the
#          guest's root cannot take them down. This machine listens on its own
#          loopback meanwhile: it has to hear itself and nothing else
#   in     the checkout's HEAD as a tar on a read-only disk, and a seed for
#          cloud-init on another. No folder of this machine is shared
#   out    a tar on a disk of its own, read here after the guest is off and
#          taken apart by night.py unpack. No port is opened to the guest and
#          nobody can log in to it
#   gone   its disk is an overlay in one directory, removed after every unit
#          and before the next
#   sizes  whatever a guest can grow on this machine has an end: the console
#          log is cut at CONSOLE_MIB, the results disk is as large as it was
#          made, night.py unpack stops at a size, the guest's directory and
#          what is left of this disk are looked at every few seconds and the
#          guest is stopped when either is past its limit, and only the last
#          KEEP_LOGS units keep their logs
#
# Settings, each from the environment or the user's own settings file:
#   ANY_HOUR=1     the owner does not need the machine by day: units start at
#                  any hour. One start still takes six hours at most, and the
#                  timer's next one goes on
#   ROUNDS         how many finished records each line of the queue is to have
#                  (1). The whole queue has one before any line has two
#   GUEST_CPUS GUEST_MEM_GIB GUEST_DISK_GIB   what a guest gets
#   QUEUE          another queue (CI)
#   ONE_UNIT=1     stop after one unit (CI)
#   AUTO_UPDATE=1  before each unit, and before the queue is read, bring this
#                  checkout forward to the newest main whose checks are green
#                  (update.py). Off unless the owner sets it
#   GUEST_SILENT_S how long a guest may say nothing before it is stopped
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
# What the settings gave, told apart from the defaults below: a start that begins again must
# take the new file's defaults and not these
given=" ${GUEST_CPUS:+GUEST_CPUS} ${GUEST_MEM_GIB:+GUEST_MEM_GIB} ${GUEST_DISK_GIB:+GUEST_DISK_GIB} "
export GUEST_CPUS="${GUEST_CPUS:-16}" GUEST_MEM_GIB="${GUEST_MEM_GIB:-40}" GUEST_DISK_GIB="${GUEST_DISK_GIB:-200}"
export GATE_STATE="$WORK"
GUEST="$WORK/guest"
CONSOLE_MIB=16
RESULTS_MIB=128
KEEP_LOGS=20
# Whatever is owed, no more than this many units' logs stay: the disk has an end
HARD_LOGS=60
# A guest that starts writes to its console within seconds. One that is still
# silent after this many has no system to run, and would take its whole limit.
SILENT_S="${GUEST_SILENT_S:-300}"
# What has to stay free on this machine's disk while a guest runs.
SPARE_GIB=5
qemu_pid="" ear_pid="" keep_pid=""

say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
night() { python3 -I "$HERE/night.py" "$@"; }
status() { night status "$WORK/status.json" "$@"; }

# qemu, its wall and its way out are one process group (setsid below): asked
# to stop, and then made to.
stop_guest() {
  [ -n "$qemu_pid" ] || return 0
  kill "$qemu_pid" 2>/dev/null
  for _ in $(seq 1 20); do kill -0 "$qemu_pid" 2>/dev/null || break; sleep 1; done
  kill -KILL -- "-$qemu_pid" 2>/dev/null
  wait "$qemu_pid" 2>/dev/null
  qemu_pid=""
}

# The guest's words, as many as fit. The rest is read and thrown away, so a
# guest that never stops talking neither fills this disk nor stands still.
keep() {
  head -c $((CONSOLE_MIB * 1048576)) >"$1"
  cat >/dev/null
}

# Why the guest has to be stopped for what it takes up here, if it has to. A
# size that cannot be read is a reason too.
too_much() {
  local used free
  used="$(du -sk "$GUEST" 2>/dev/null | cut -f1)"
  free="$(df -Pk "$WORK" 2>/dev/null | awk 'NR==2 {print $4}')"
  if ! [[ "$used" =~ ^[0-9]+$ && "$free" =~ ^[0-9]+$ ]]; then
    echo "what it uses here, or what is left, cannot be read"
  elif [ "$used" -gt $(((GUEST_DISK_GIB + 3) * 1048576)) ]; then
    echo "it has outgrown the $GUEST_DISK_GIB GiB it may use here"
  elif [ "$free" -lt $((SPARE_GIB * 1048576)) ]; then
    echo "less than $SPARE_GIB GiB are left on this machine's disk"
  fi
}

# The wall was raised against the addresses this machine had then.
moved() {
  [ -e "$GUEST/closed" ] || return 0
  [ "$(night closed 2>/dev/null)" = "$(cat "$GUEST/closed")" ] || echo "this machine's networks are not the ones its wall was raised against"
}

# The newest KEEP_LOGS units' logs stay, and so do an older unit's while its
# record is not pushed and always when its record has a failed check or a leg
# that did not report: the cause of such a record is in its log and nowhere
# else. Their names are times, so they sort.
prune_logs() {
  local d all=("$WORK/logs"/[0-9]*) n hard
  n=$((${#all[@]} - KEEP_LOGS))
  hard=$((${#all[@]} - HARD_LOGS))
  for d in "${all[@]}"; do
    [ "$n" -gt 0 ] || break
    if [ "$hard" -gt 0 ] || [ "$(night owed "$RECORDS" "$WORK/pushed" "$(basename "$d")")" = free ]; then
      rm -rf "$d"
      n=$((n - 1))
      hard=$((hard - 1))
    fi
  done
}

# The guest and everything it was made of. Called after every unit, on the way
# out however this ends, and before a unit, for a start that was cut off.
gone() {
  stop_guest
  [ -z "$ear_pid" ] || { kill "$ear_pid" 2>/dev/null; wait "$ear_pid" 2>/dev/null; ear_pid=""; }
  [ -z "$keep_pid" ] || { kill "$keep_pid" 2>/dev/null; wait "$keep_pid" 2>/dev/null; keep_pid=""; }
  rm -rf "$GUEST"
}

# image_ready BOUNDARY MODEL: the unit's image is here and is the pinned one,
# or the one line of what to do about it.
image_ready() {
  local name want got
  name="$(night image "$1" "$2")" || { echo "the unit's image cannot be named"; return 1; }
  read -r _ _ _ want < <(grep "^image $name " "$HERE/guest.lock")
  [ -n "$want" ] || { echo "guest.lock pins no image $name"; return 1; }
  [ -f "$WORK/image/$name.img" ] || { echo "no image $name: run local/linux/install.sh"; return 1; }
  got="$(sha256sum "$WORK/image/$name.img" | cut -d' ' -f1)"
  [ "$got" = "$want" ] || { echo "the image $name is not the pinned one, not started: run local/linux/install.sh"; return 1; }
}

# guest BOUNDARY MODEL LOCK MINUTES: one guest, from its disk to its power-off.
# What it wrote is in $WORK/logs/$UNIT_ID after it.
guest() {
  local name image logs="$WORK/logs/$UNIT_ID" ports="" ends heard rc why=""
  # A runtimes line names its own image (a kernel); the rest run on the first.
  # That it is here and is the pinned one is image_ready's to say, once, before
  # the unit is tried
  name="$(night image "$1" "$2")" || return 1
  image="$WORK/image/$name.img"
  mkdir -p "$GUEST/seed" "$logs"

  # Not through night(): a function put in the background is a shell of its
  # own, and killing that shell would leave the listener on this machine.
  python3 -I "$HERE/night.py" listen "$logs/wall.log" "$GUEST/ports" &
  ear_pid=$!
  for _ in $(seq 1 50); do [ -s "$GUEST/ports" ] && break; sleep 0.2; done
  ports="$(cat "$GUEST/ports" 2>/dev/null)"
  [ -n "$ports" ] || { say "the ear on this machine's loopback did not open"; return 1; }
  # The control: the ear hears, before the guest is there and after it is gone.
  curl -s -m 5 "http://127.0.0.1:${ports% *}/control-start-$UNIT_WALL_TOKEN" >/dev/null

  qemu-img create -q -f qcow2 -b "$image" -F qcow2 "$GUEST/disk.qcow2" "${GUEST_DISK_GIB}G" || return 1
  git -C "$ROOT" archive --format=tar -o "$GUEST/input.tar" HEAD || return 1
  truncate -s "${RESULTS_MIB}M" "$GUEST/results.img" || return 1
  printf 'instance-id: asb-%s\nlocal-hostname: asb-guest\n' "$UNIT_ID" >"$GUEST/seed/meta-data"
  # Three quarters of the guest's CPUs think, the rest run the cluster; the
  # model's memory is a ceiling, and leaves the cluster its own.
  sed -e "s/@BOUNDARY@/$1/" -e "s/@MODEL@/$2/" -e "s/@LOCK@/$3/" -e "s/@IMAGE@/$name/" -e "s/@VARIANT@/$(night variant "$1" "$2")/" -e "s/@ID@/$UNIT_ID/" -e "s/@COMMIT@/$UNIT_COMMIT/" \
    -e "s/@THREADS@/$(((GUEST_CPUS * 3 + 3) / 4))/" -e "s/@MEMORY@/$((GUEST_MEM_GIB > 16 ? GUEST_MEM_GIB - 10 : 6))Gi/" \
    -e "s/@WALL_PORTS@/$ports/" -e "s/@WALL_PROBES@/$UNIT_PROBES/" -e "s/@WALL_TOKEN@/$UNIT_WALL_TOKEN/" \
    "$HERE/user-data" >"$GUEST/seed/user-data" || return 1

  mkfifo "$GUEST/console" || return 1
  keep "$logs/console.log" <"$GUEST/console" &
  keep_pid=$!
  # model-id: the guest needs the CPU's features and not its name, so what
  # the CPU is called cannot reach a log or a record. cache=unsafe: a disk
  # that is deleted within hours is never asked to survive a power cut. The
  # serial console is qemu's standard output, and keep() is its reader.
  # bootindex: four disks are plugged in, the firmware tries one, and it has
  # to be the one with a system on it.
  # A rocky image's boot loader resets the guest when there is no video BIOS;
  # the others start without a card, as their records were taken.
  local card
  card=()
  case "$name" in rocky-*) card=(-vga std) ;; esac
  setsid bash "$HERE/wall.sh" "$GUEST" "$ports" qemu-system-x86_64 \
    -name asb-guest -nodefaults -no-user-config -no-reboot -display none ${card[@]+"${card[@]}"} \
    -machine q35,accel=kvm -cpu host,model-id=guest -smp "$GUEST_CPUS" -m "${GUEST_MEM_GIB}G" \
    -sandbox on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny \
    -chardev stdio,id=console,signal=off -serial chardev:console -device virtio-rng-pci \
    -netdev user,id=net0,ipv6=off -device virtio-net-pci,netdev=net0,romfile= \
    -drive "if=none,id=disk,file=$GUEST/disk.qcow2,format=qcow2,cache=unsafe,discard=unmap" -device virtio-blk-pci,drive=disk,serial=asb-disk,bootindex=1 \
    -drive "if=none,id=input,file=$GUEST/input.tar,format=raw,readonly=on" -device virtio-blk-pci,drive=input,serial=asb-input \
    -drive "if=none,id=results,file=$GUEST/results.img,format=raw,cache=unsafe" -device virtio-blk-pci,drive=results,serial=asb-results \
    -blockdev "driver=vvfat,node-name=seed,dir=$GUEST/seed,label=cidata,read-only=on" -device virtio-blk-pci,drive=seed,serial=asb-seed \
    >"$GUEST/console" &
  qemu_pid=$!
  # The limit is held to the clock on the wall, not to time spent awake: a
  # machine put to sleep in the middle of a unit and opened in the morning
  # must not go on with it.
  ends=$(($(date +%s) + $4 * 60))
  heard=$(($(date +%s) + SILENT_S))
  while kill -0 "$qemu_pid" 2>/dev/null; do
    why="$(too_much)"
    [ -n "$why" ] || why="$(moved)"
    if [ ! -s "$logs/console.log" ] && [ "$(date +%s)" -ge "$heard" ]; then why="it has said nothing on its console in $SILENT_S seconds, so it did not start"; fi
    if [ "$(date +%s)" -ge "$ends" ]; then why="this is its limit of $4 minutes"; fi
    if [ -n "$why" ]; then
      say "the guest is stopped: $why"
      break
    fi
    sleep 5
  done
  if [ -n "$why" ]; then stop_guest; else
    wait "$qemu_pid" 2>/dev/null
    rc=$?
    say "qemu ended with $rc"
    stop_guest
  fi
  # Nobody is left who could write to it, so its reader is at the end.
  wait "$keep_pid" 2>/dev/null
  keep_pid=""
  curl -s -m 5 "http://127.0.0.1:${ports#* }/control-end-$UNIT_WALL_TOKEN" >/dev/null
  # What the wall itself wrote down, from outside the guest.
  [ ! -f "$GUEST/wall.json" ] || cp "$GUEST/wall.json" "$logs/wall.json"
  # The console of an hour of a guest is large and says the same thing over: it
  # is kept for what it can explain, compressed
  [ ! -s "$logs/console.log" ] || gzip -f "$logs/console.log"
  night unpack "$GUEST/results.img" "$logs/results"
}

# Every record not pushed yet, by local/push.sh and its rules, on branches of up
# to 25: each record is shown to the names check alone first, and one that does
# not pass stays where it is, counted, and holds nothing else back. A batch is
# closed when it has 25, or when the next record is more than seven days newer
# than its first (what the workflow that reads it takes). "full" sends only
# batches of 25 and is for between units; "all" sends what waits and is for the
# end of a start. Prints one line for the status.
push_waiting() {
  local mode="${1:-all}" f base id waiting=() batch=() sent=0 total held=0 one first next
  mkdir -p "$WORK/pushed"
  for f in "$RECORDS"/run-*.json; do
    base="$(basename "$f")"
    [[ "$base" =~ ^run-[0-9]{14}\.json$ ]] || continue
    [ -e "$WORK/pushed/$base" ] || waiting+=("$f")
  done
  [ ${#waiting[@]} -gt 0 ] || { echo "nothing waits to be pushed"; return; }
  total=${#waiting[@]}
  if ! ssh -G asb-records 2>/dev/null | grep -qx 'hostname github.com'; then
    echo "not pushed: $total record(s) wait here, there is no ssh host entry asb-records"
    return
  fi
  if ! { [ -f "${NAMES_CHECK:-}" ] && [ -x "$NAMES_CHECK" ] && [ -n "${LOCAL_RUNNER_EMAIL:-}" ]; }; then
    echo "not pushed: $total record(s) wait here, NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"
    return
  fi
  # One at a time, to the names check, before any batch is made
  one="$(mktemp -d "${TMPDIR:-/tmp}/names.XXXXXX")"
  local eligible=()
  for f in "${waiting[@]}"; do
    rm -f "$one"/*
    cp "$f" "$one/"
    if "$NAMES_CHECK" "$one" >/dev/null 2>&1; then eligible+=("$f"); else held=$((held + 1)); fi
  done
  rm -rf "$one"
  waiting=()
  [ ${#eligible[@]} -eq 0 ] || waiting=("${eligible[@]}")
  while [ ${#waiting[@]} -gt 0 ]; do
    batch=("${waiting[0]}")
    first="$(basename "${waiting[0]}")"; first="${first//[!0-9]/}"
    local i=1
    while [ "$i" -lt ${#waiting[@]} ] && [ "${#batch[@]}" -lt 25 ]; do
      next="$(basename "${waiting[$i]}")"; next="${next//[!0-9]/}"
      night within "$first" "$next" || break
      batch+=("${waiting[$i]}")
      i=$((i + 1))
    done
    waiting=("${waiting[@]:${#batch[@]}}")
    # Between units only a full batch goes: the rest waits for the end of the start
    if [ "$mode" = full ] && [ ${#batch[@]} -lt 25 ]; then break; fi
    id="$first"
    branch="local-runs/${id:0:4}-${id:4:2}-${id:6:2}-linux$id"
    export RECORDS_DIR="$RECORDS" LOCAL_RUNNER_NAME=linux-runner GIT_SSH_COMMAND="ssh -oBatchMode=yes"
    # A push that failed after the other repository took the branch is read as
    # sent when the branch there holds these files as they are: the same name
    # is made again and would be refused for good otherwise
    if sh "$ROOT/local/push.sh" "$branch" "${batch[@]}" >&2 || sh "$ROOT/local/push.sh" --verify "$branch" "${batch[@]}" >&2; then
      for f in "${batch[@]}"; do : >"$WORK/pushed/$(basename "$f")"; done
      sent=$((sent + ${#batch[@]}))
    fi
  done
  echo "pushed $sent of $total record(s) that waited; $held held back by the names check"
}

mkdir -p "$WORK" "$RECORDS"
exec 9>"$WORK/lock"
flock -n 9 || { say "skipped: a unit is already running"; exit 0; }
trap gone EXIT
trap 'exit 143' TERM INT
gone

failed=0
final_pushed=0
# A start that brought its checkout forward begins again as the new run.sh, and
# its six hours are the ones it began with
began="${ASB_BEGAN:-$(date +%s)}"
# What a guest gets by the settings and the defaults. A unit that fixes its own
# size has it for that unit alone
base_cpus="$GUEST_CPUS" base_mem="$GUEST_MEM_GIB"
while :; do
  export GUEST_CPUS="$base_cpus" GUEST_MEM_GIB="$base_mem"
  # Between units only: no guest runs here, and this start holds the lock
  # The settings file is read again here, not only when the unit started: a switch
  # turned off while a start runs is off before the next unit
  auto="${AUTO_UPDATE:-0}"
  conf="$HOME/.config/agent-security-benchmark/linux.conf"
  [ ! -f "$conf" ] || auto="$(sed -n 's/^[[:space:]]*AUTO_UPDATE=//p' "$conf" | tail -1)"
  if [ "${AUTO_UPDATE:-0}" = 1 ] && [ "$auto" = 1 ]; then
    read -r what rest < <(python3 -I "$HERE/update.py" "$ROOT" "$WORK/image")
    say "update: $what $rest"
    status "update=${what:-stays} $rest"
    if [ "$what" = updated ]; then
      export ASB_BEGAN="$began"
      for v in GUEST_CPUS GUEST_MEM_GIB GUEST_DISK_GIB; do
        case "$given" in *" $v "*) ;; *) unset "$v" ;; esac
      done
      exec bash "$HERE/run.sh"
    fi
  fi
  read -r what boundary model lock minutes try < <(night next "$QUEUE" "$RECORDS" "$WORK/tries")
  case "$what" in
    run) ;;
    empty)
      pushed="$(push_waiting all)"
      final_pushed=1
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
  # How many fit (ADR 8) is counted in a guest of the rules' size, whatever the
  # settings say, and the gates below ask about that size
  if ! size="$(night size "$boundary" "$model")"; then
    say "the size of the guest of $boundary $model cannot be read"
    status "said=the size of the guest cannot be read"
    failed=1
    break
  fi
  [ -z "$size" ] || export GUEST_CPUS="${size% *}" GUEST_MEM_GIB="${size#* }"
  # What is left of the six hours asb-night.service gives one start.
  export RUN_LEFT=$((360 - ($(date +%s) - began) / 60))
  if ! reason="$("$HERE/gates.sh" "$minutes")"; then
    say "skipped: $reason"
    status "said=skipped: $reason" "next=$boundary $model"
    break
  fi
  UNIT_ID="$(date -u +%Y%m%d%H%M%S)"
  UNIT_COMMIT="$(git -C "$ROOT" rev-parse HEAD)" || { say "$ROOT is no git checkout"; failed=1; break; }
  UNIT_WALL_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
  UNIT_TRY="$try"
  UNIT_PROBES="$(night probes)" || { say "no wall can be raised"; failed=1; break; }
  export UNIT_ID UNIT_COMMIT UNIT_WALL_TOKEN UNIT_TRY UNIT_PROBES
  say "unit $UNIT_ID: $boundary, $model, try $try, up to $minutes minutes, a guest with $GUEST_CPUS CPUs and $GUEST_MEM_GIB GiB"
  status "said=running" "unit=$boundary $model" "unit_id=$UNIT_ID"
  # No image, or not the pinned one: nothing is tried and nothing is written. A
  # try is counted before the guest starts, and three of them make a record
  if ! reason="$(image_ready "$boundary" "$model")"; then
    say "skipped: $reason"
    status "said=skipped: $reason" "next=$boundary $model"
    failed=1
    break
  fi
  night try "$WORK/tries" "$boundary" "$model"
  prune_logs
  SECONDS=0
  guest "$boundary" "$model" "$lock" "$minutes"
  export UNIT_MINUTES=$(((SECONDS + 59) / 60))
  gone
  if [ -e "$GUEST" ]; then say "the guest's files are still there: $GUEST"; failed=1; break; fi
  say "the guest is gone, after $UNIT_MINUTES minutes"
  read -r what rest < <(night record "$WORK/logs/$UNIT_ID" "$RECORDS" "$WORK/tries" \
    "$boundary" "$model" "$lock")
  say "$what $rest"
  pushed="$(push_waiting full)"
  say "$pushed"
  status "said=$what: $boundary $model" "last=$UNIT_ID $boundary $model: $what, $UNIT_MINUTES minutes" "pushed=$pushed"
  # A unit that did not finish is left for the timer's next start, not tried
  # again at once against whatever stopped it.
  [ "$what" = finished ] || { failed=1; break; }
  [ "${ONE_UNIT:-0}" != 1 ] || break
done
# Whatever way the loop was left, what waits is sent now
if [ "$final_pushed" = 0 ]; then
  pushed="$(push_waiting all)"
  say "$pushed"
  status "pushed=$pushed"
fi
exit "$failed"
