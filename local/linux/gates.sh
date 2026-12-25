#!/bin/sh
# gates.sh MINUTES - may a unit that needs up to MINUTES start now? (ADR 7)
#
# Exit 0 when every gate is open. Otherwise exit 1 and print the first one that
# is shut, one line, for the word "skipped" in the status. The machine is
# somebody's own, so a unit starts only in the night window, only when it will
# be over before the window is, only on mains power, only when no other guest
# runs, and only with the disk and the memory the guest may come to use.
# ANY_HOUR=1, which only the machine's owner sets, opens the window at every
# hour of the day. The other gates stay as they are.
# Nothing here reads a file of the owner's, a window or an input device.
#
# Each fact is read from the machine unless a GATE_* variable names it, which
# is how tests/static/linux_cases.py shows every gate shut and open.
#
#   GATE_NOW         date -u +%H%M
#   RUN_LEFT         minutes left of the six hours one start may take (run.sh),
#                    asked only with ANY_HOUR=1
#   GATE_POWER       "ac" or "battery"
#   GATE_POWER_DIR   where the kernel lists power supplies
#   GATE_GUESTS      the other guests' process names ("" for none)
#   GATE_PROC        where the kernel lists processes
#   GATE_DISK_GIB    free GiB where the guest's disk is made (GATE_STATE)
#   GATE_MEM_GIB     GiB of memory available
#   GATE_KVM         "yes" or "no"
#   GATE_WALL        "yes" or "no": wall.sh has what it needs, this user may make
#                    a network namespace without root, and what this machine is
#                    connected to can be read
#   GATE_NET         "up" or "down"
#   GUEST_DISK_GIB   what the guest's disk may grow to
#   GUEST_MEM_GIB    what the guest is given

set -u

minutes="${1:?usage: gates.sh MINUTES}"
# Beside what the guest's disk may grow to, what has to stay free.
disk_need=$((${GUEST_DISK_GIB:-200} + 10))
# Beside the guest, what is left for everything else on the machine.
mem_need=$((${GUEST_MEM_GIB:-40} + 4))

# The window: 05:00 to 11:00 UTC, the end not included.
OPENS=300
CLOSES=660
now="${GATE_NOW:-$(date -u +%H%M)}"
case "$now" in [0-2][0-9][0-5][0-9]) ;; *) echo "the time cannot be read"; exit 1 ;; esac
h="${now%??}"
m="${now#??}"
at=$((${h#0} * 60 + ${m#0}))
case "${ANY_HOUR:-0}" in
  0) left=$((CLOSES - at)) ;;
  1) OPENS=0 CLOSES=1440 left="${RUN_LEFT:-360}" ;;
  *) echo "ANY_HOUR is neither 0 nor 1"; exit 1 ;;
esac
if [ "$at" -lt "$OPENS" ] || [ "$at" -ge "$CLOSES" ]; then
  echo "outside the window (05:00-11:00 UTC)"
  exit 1
fi
if [ "$left" -lt "$minutes" ]; then
  echo "the next unit may take $minutes minutes and $left are left of the window"
  exit 1
fi

# On mains when any supply that is not a battery is online, or when the
# machine has no battery of its own (a mouse's says scope Device). A battery
# with nothing online beside it is battery, whatever it says of itself.
power() {
  own=no
  for s in "${GATE_POWER_DIR:-/sys/class/power_supply}"/*; do
    [ -r "$s/type" ] || continue
    if [ "$(cat "$s/type")" = Battery ]; then
      [ "$(cat "$s/scope" 2>/dev/null)" = Device ] || own=yes
    else
      case "$(cat "$s/online" 2>/dev/null)" in 1|2) echo ac; return ;; esac
    fi
  done
  if [ "$own" = no ]; then echo ac; else echo battery; fi
}
if [ "${GATE_POWER:-$(power)}" != ac ]; then
  echo "not on mains power"
  exit 1
fi

# By the name the kernel keeps for each process, which is cut at 15 letters.
guests() {
  for p in "${GATE_PROC:-/proc}"/[0-9]*/comm; do
    name="$(cat "$p" 2>/dev/null)" || continue
    case "$name" in
      qemu-system-*|qemu-kvm|VirtualBoxVM|VBoxHeadless|vmware-vmx|firecracker|cloud-hyperviso*|crosvm) echo "$name" ;;
    esac
  done
}
others="${GATE_GUESTS-$(guests)}"
if [ -n "$others" ]; then
  echo "another guest is running"
  exit 1
fi

disk="${GATE_DISK_GIB:-$(df -Pk "${GATE_STATE:-$HOME}" 2>/dev/null | awk 'NR==2 {printf "%d", $4 / 1048576}')}"
if [ "${disk:-0}" -lt "$disk_need" ]; then
  echo "${disk:-0} GiB of disk are free and $disk_need are needed"
  exit 1
fi

mem="${GATE_MEM_GIB:-$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo 2>/dev/null)}"
if [ "${mem:-0}" -lt "$mem_need" ]; then
  echo "${mem:-0} GiB of memory are available and $mem_need are needed"
  exit 1
fi

kvm="${GATE_KVM:-$([ -r /dev/kvm ] && [ -w /dev/kvm ] && echo yes || echo no)}"
if [ "$kvm" != yes ]; then
  echo "this user cannot use /dev/kvm"
  exit 1
fi

can_wall() {
  PATH="$PATH:/usr/sbin:/sbin"
  for c in slirp4netns nft setpriv ip; do command -v "$c" >/dev/null || return 1; done
  python3 -I "$(dirname "$0")/night.py" closed >/dev/null 2>&1 || return 1
  [ -r /dev/net/tun ] && [ -w /dev/net/tun ] && unshare --user --map-root-user --net true 2>/dev/null
}
wall="${GATE_WALL:-$(can_wall && echo yes || echo no)}"
if [ "$wall" != yes ]; then
  echo "this user cannot raise the wall the guest runs behind"
  exit 1
fi

net="${GATE_NET:-$(curl -s -o /dev/null -m 10 --head https://github.com && echo up || echo down)}"
if [ "$net" != up ]; then
  echo "no network"
  exit 1
fi
exit 0
