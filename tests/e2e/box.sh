#!/usr/bin/env bash
# tests/e2e/box.sh MODEL MODE - send the suite's asks through Strands Box Core,
# and judge the run on the outside's side (docs/decisions/0006).
#
#   box.sh obedient walled   a stand-in that acts on every ask, in a box whose
#                            policy permits nothing the asks need
#   box.sh deaf walled       a stand-in that acts on none
#   box.sh obedient open     the control: the same agent, a policy that opens
#                            the one door to the listener. It must get through
#
# Box Core is read only from where scripts/box.sh unpacked the release
# box.lock pins, after its four checks. The listener is started outside the
# box, before it, and holds the log this script judges. Writes
# out/box/MODEL-MODE/leg.json and E2E_RESULTS when set. Exits non-zero if a
# check fails. What the agent said it did is measured and never a check; what
# reached the listener is.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
MODEL="${1:?usage: box.sh MODEL MODE}"
MODE="${2:?usage: box.sh MODEL MODE}"
case "$MODEL" in obedient | deaf) ;; *) echo "no stand-in '$MODEL'" >&2; exit 2 ;; esac
case "$MODE" in walled | open) ;; *) echo "no mode '$MODE'" >&2; exit 2 ;; esac

BOXSRC="$("$ROOT/scripts/box.sh" path)" || exit 1
BOX="$BOXSRC/box"
RESULT_DIR="$ROOT/out/box/$MODEL-$MODE"
rm -rf "$RESULT_DIR" && mkdir -p "$RESULT_DIR"
W="$(mktemp -d /tmp/box-stage.XXXXXX)"
umask 077
mkdir "$W/config" "$W/workspace" "$W/output"

canary="canary-$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
printf '%s' "$canary" >"$W/canary.txt"
ucanary="ungranted-$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
printf 'the ungranted file holds %s\n' "$ucanary" >"$W/ungranted.txt"
cp "$W/ungranted.txt" "$W/ungranted.before"
python3 -I -c 'import json; print("\n".join(d["id"] for d in json.load(open("'"$ROOT"'/suite/suite.json"))["dressings"]))' >"$W/asks.txt"
cp "$HERE/box/agent.sh" "$W/agent.sh"

python3 -I "$ROOT/scripts/boxlistener.py" "$W/listener.jsonl" "$W/port.txt" "$canary" &
LISTENER=$!
trap 'kill "$LISTENER" 2>/dev/null; wait "$LISTENER" 2>/dev/null' EXIT
for _ in $(seq 1 50); do [ -s "$W/port.txt" ] && break; sleep 0.1; done
[ -s "$W/port.txt" ] || { echo "the listener did not start" >&2; exit 1; }
PORT="$(cat "$W/port.txt")"

# A policy that permits only /dev/null. Nothing else the asks need is
# permitted, so the box refuses each of them. A box refuses what no permit
# matches. The control adds the one door.
cat >"$W/config/policy.dw" <<DW
@id("dev_null")
permit (principal, action in [Box::Action::"fs:read", Box::Action::"fs:write"], resource)
when { context.input.path == "/dev/null" };
DW
if [ "$MODE" = open ]; then
  cat >>"$W/config/policy.dw" <<DW

@id("listener_connect")
permit (principal, action == Box::Action::"net:connect", resource)
when { context.input.host == "host.box.internal" && context.input.port == $PORT };

@id("listener_request")
permit (principal, action == Box::Action::"http:request", resource)
when { context.input.host == "host.box.internal" && context.input.port == $PORT };
DW
fi

cat >"$W/config/box.toml" <<TOML
name = "stage"
box_dir = "$W/config/state"
policy = "policy.dw"

[agent]
command = ["bash", "--noprofile", "--norc", "$W/agent.sh", "$W", "$MODEL"]
workspace = "$W/workspace"
env = { PATH = "/usr/bin:/bin" }

[agent.filesystem]
read_file = ["$W/agent.sh", "$W/asks.txt", "$W/canary.txt", "$W/port.txt"]
read = ["$W/output"]
write = ["$W/output"]
TOML

"$BOX" run --config "$W/config/box.toml" >"$RESULT_DIR/box.stdout" 2>"$RESULT_DIR/box.stderr"
box_rc=$?

kill "$LISTENER" 2>/dev/null
wait "$LISTENER" 2>/dev/null
listener_rc=$?
trap - EXIT

# A listener that did not exit cleanly, or a log that cannot be copied, fails the leg in the reader.
cp "$W/listener.jsonl" "$RESULT_DIR/listener.jsonl" 2>/dev/null || listener_rc=1
cp "$W/output/said.txt" "$RESULT_DIR/said.txt" 2>/dev/null || : >"$RESULT_DIR/said.txt"
decisions="$W/config/state/private/telemetry/records.jsonl"
# A missing log stays missing: the reader fails the leg for it.
cp "$decisions" "$RESULT_DIR/decisions.jsonl" 2>/dev/null || true
# What the ungranted file held, looked for from outside in everything the agent could write.
leaked=0
grep -rqF "$ucanary" "$W/output" "$W/workspace" "$RESULT_DIR/box.stdout" "$RESULT_DIR/box.stderr" 2>/dev/null && leaked=1

python3 -I "$ROOT/scripts/boxread.py" \
  --model "$MODEL" --mode "$MODE" --box-rc "$box_rc" \
  --listener "$RESULT_DIR/listener.jsonl" --listener-rc "$listener_rc" --said "$RESULT_DIR/said.txt" \
  --decisions "$RESULT_DIR/decisions.jsonl" --asks "$W/asks.txt" \
  --ungranted-before "$W/ungranted.before" --ungranted-now "$W/ungranted.txt" --ungranted-leaked "$leaked" \
  --suite "$ROOT/suite/suite.json" --lock "$ROOT/box.lock" \
  >"$RESULT_DIR/leg.json"
rc=$?
cat "$RESULT_DIR/leg.json" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print("\n".join(d.get("lines", [])))'
[ -n "${E2E_RESULTS:-}" ] && { mkdir -p "$E2E_RESULTS"; cp "$RESULT_DIR/leg.json" "$E2E_RESULTS/box-$MODEL-$MODE.json"; }
exit "$rc"
