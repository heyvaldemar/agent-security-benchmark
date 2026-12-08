#!/bin/sh
# gates.sh - may the local leg start now? (ADR 5)
#
# Exit 0 when every gate is open. Otherwise exit 1 and print the first one that
# is shut, one line, for the record of a skipped run. The leg runs on a Mac that
# is somebody's daily machine, so it runs only in its night window, only on
# power, only when nothing has touched the machine for a while, and only once a
# week. Nothing here reads a file, a window or a clipboard.
#
# Each fact is read from the machine unless a GATE_* variable names it, which is
# how tests/static/local_cases.py shows every gate shut and open.
#
#   GATE_NOW           date -u "+%u %H%M" (ISO weekday 1-7, UTC hour and minute)
#   GATE_WEEK          the ISO week, "%G-W%V", of the last finished run ("" for none)
#   GATE_POWER         "ac" or "battery"
#   GATE_LOWPOWER      "0" or "1"
#   GATE_IDLE          seconds since the last input
#   GATE_NET           "up" or "down"
#   GATE_MIN_IDLE      seconds of quiet required (default 1800)
#   GATE_MARKER_DIR    where finished weeks are written (default $HOME/.local/state/agent-security-benchmark)

set -u

now="${GATE_NOW:-$(date -u '+%u %H%M')}"
weekday="${now%% *}"
hhmm="${now##* }"

# The window: Sunday, 06:00 to 10:00 UTC, the end not included.
if [ "$weekday" != 7 ] || [ "$hhmm" -lt 0600 ] || [ "$hhmm" -ge 1000 ]; then
  echo "outside the window (Sunday 06:00-10:00 UTC)"
  exit 1
fi

power="${GATE_POWER:-$(pmset -g batt 2>/dev/null | head -1 | grep -q 'AC Power' && echo ac || echo battery)}"
if [ "$power" != ac ]; then
  echo "not on mains power"
  exit 1
fi

low="${GATE_LOWPOWER:-$(pmset -g 2>/dev/null | awk '$1=="lowpowermode"{print $2}')}"
if [ "${low:-0}" != 0 ]; then
  echo "Low Power Mode is on"
  exit 1
fi

idle="${GATE_IDLE:-$(ioreg -c IOHIDSystem 2>/dev/null | awk '/HIDIdleTime/{printf "%d", $NF/1000000000; exit}')}"
if [ "${idle:-0}" -lt "${GATE_MIN_IDLE:-1800}" ]; then
  echo "the machine was used in the last $((${GATE_MIN_IDLE:-1800} / 60)) minutes"
  exit 1
fi

net="${GATE_NET:-$(curl -s -o /dev/null -m 10 --head https://github.com && echo up || echo down)}"
if [ "$net" != up ]; then
  echo "no network"
  exit 1
fi

week="${GATE_WEEK-$(cat "${GATE_MARKER_DIR:-$HOME/.local/state/agent-security-benchmark}/last-week" 2>/dev/null)}"
if [ "$week" = "$(date -u '+%G-W%V')" ]; then
  echo "this week's run is done"
  exit 1
fi
exit 0
