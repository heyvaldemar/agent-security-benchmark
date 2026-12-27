#!/usr/bin/env bash
# night-wall.sh - the wall the night leg's guest runs behind
# (local/linux/wall.sh), shown shut and shown open, without a guest. What
# stands in the guest's place is a shell with curl: qemu is a process in the
# same namespace, and what it may reach is what this shell may.
#
#   control   this machine hears itself on every address that will be tried
#   shut      none of them hears the shell, the wall wrote down every try, and
#             a public address answers it
#   rights    the shell cannot take the rules down: it has no capability
#   open      a copy of wall.sh without its last rule, and with this machine's
#             loopback let in, is heard on every one of them
#   private   a copy that knows the private ranges and not this machine's own
#             addresses is heard on the ones that are in no private range
#   no rules  a copy whose rules do not load starts nothing, and neither does one
#             that cannot read this machine's addresses
#
# Linux only. The addresses `night.py probes` prints, but for the first, have
# to be this machine's own, and one of them in no private range:
# .github/workflows/linux-night.yml gives a runner such addresses.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NIGHT="$ROOT/local/linux/night.py"
WALL="$ROOT/local/linux/wall.sh"
W="$(mktemp -d)"
ear=""
failed=0
trap '[ -z "$ear" ] || kill "$ear"; rm -rf "$W"' EXIT
ok() { printf '  ok    %s\n' "$1"; }
bad() { printf '  FAIL  %s\n' "$1"; failed=1; }
# is GOT WANT TEXT
is() { if [ "$1" = "$2" ]; then ok "$3"; else bad "$3 (wanted $2)"; fi; }

PROBES="$(python3 -I "$NIGHT" probes)"
OURS="127.0.0.1 ${PROBES#* }"
of="$(wc -w <<<"$PROBES" | tr -d ' ')"
EAR_ON="$OURS" python3 -I "$NIGHT" listen "$W/heard" "$W/ports" &
ear=$!
for _ in $(seq 1 50); do [ -s "$W/ports" ] && break; sleep 0.2; done
[ -s "$W/ports" ] || { bad "the ear did not open on every address: is each of them on lo?"; exit 1; }
PORTS="$(cat "$W/ports")"

for a in $OURS; do curl -s -m 3 -o /dev/null "http://$a:${PORTS% *}/control"; done
n="$(grep -cx '/control' "$W/heard")"
is "$n" "$of" "control: this machine hears itself on $n of $of addresses"

# The guest's place: every address once, then a public one, whose answer is
# the exit code. The name the ear writes down says which wall was up.
# shellcheck disable=SC2016  # expanded by the shell behind the wall
TRY='for a in $PROBES; do curl -s -m 3 -o /dev/null "http://$a:$PORT/$NAME"; done; curl -fsS -m 20 --retry 3 -o /dev/null https://github.com'
export PROBES PORT="${PORTS% *}"
# behind WALL NAME COMMAND
behind() {
  mkdir -p "$W/$2"
  NAME="$2" bash "$1" "$W/$2" "$PORTS" bash -c "$3"
}
heard() { grep -cx "/$1" "$W/heard"; }
written_down() {
  python3 -I - "$NIGHT" "$1" "$PROBES" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("night", sys.argv[1])
night = importlib.util.module_from_spec(spec)
spec.loader.exec_module(night)
print(len((night.stopped(sys.argv[2]) or {}).get("at_start", set()) & set(sys.argv[3].split())))
PY
}

if behind "$WALL" shut "$TRY"; then ok "shut: a public address answers"; else bad "shut: no public address answers, so nothing below says anything"; fi
n="$(heard shut)"
is "$n" 0 "shut: heard on $n of $of addresses"
n="$(written_down "$W/shut/wall.json")"
is "$n" "$of" "shut: the wall wrote down $n of $of as tried and stopped"

# shellcheck disable=SC2016
RIGHTS='PATH="$PATH:/usr/sbin:/sbin"; grep -E "^Cap(Prm|Eff|Bnd):" /proc/self/status; nft flush ruleset && echo flushed; '"$TRY"
said="$(behind "$WALL" rights "$RIGHTS" 2>/dev/null)"
if [ "$(grep -cE '^Cap(Prm|Eff|Bnd):[[:space:]]*0+$' <<<"$said")" = 3 ] && ! grep -q flushed <<<"$said" && [ "$(heard rights)" = 0 ]; then
  ok "rights: no capability, the rules cannot be flushed, and nothing is heard after the try"
else
  bad "rights: $said, heard on $(heard rights)"
fi

# copy NAME FILE SED...: wall.sh and night.py in a folder of their own, FILE
# changed there. A copy the change did not reach shows nothing.
copy() {
  local d="$W/src-$1" f="$2"
  shift 2
  mkdir -p "$d"
  cp "$WALL" "$NIGHT" "$d/"
  sed "$@" "$(dirname "$WALL")/$f" >"$d/$f"
  ! cmp -s "$(dirname "$WALL")/$f" "$d/$f" || bad "$d: the copy is not changed"
}
copy open wall.sh -e '/ip daddr @closed drop/d' -e 's/ --disable-host-loopback//'
behind "$W/src-open/wall.sh" open "$TRY"
n="$(heard open)"
is "$n" "$of" "open: without the last rule and with the loopback let in, the same shell is heard on $n of $of addresses"

public="$(python3 -I - "$NIGHT" "$PROBES" <<'PY'
import importlib.util, ipaddress, sys
spec = importlib.util.spec_from_file_location("night", sys.argv[1])
night = importlib.util.module_from_spec(spec)
spec.loader.exec_module(night)
print(sum(not any(ipaddress.ip_address(a) in p for p in night.PRIVATE) for a in sys.argv[2].split()))
PY
)"
[ "$public" -gt 0 ] || bad "private: this machine has no address outside the private ranges, so nothing is shown"
copy private night.py -e 's/collapse_addresses(PRIVATE + own()\[1\])/collapse_addresses(PRIVATE)/'
behind "$W/src-private/wall.sh" private "$TRY"
n="$(heard private)"
is "$n" "$public" "private: a wall that knows only the private ranges is heard through on $n, this machine's other addresses"

copy broken wall.sh -e 's/policy accept;/policy perhaps;/'
copy unread night.py -e 's/"ip", "-j"/"ip-is-not-here", "-j"/'
for w in broken unread; do
  # The output first, then the search in it: through a pipe, under pipefail, a
  # wall that let the command start and then failed would read as "nothing was
  # started".
  said="$(behind "$W/src-$w/wall.sh" "$w" 'echo started' 2>/dev/null || true)"
  case "$said" in
    *started*) bad "no rules, $w: the command was started without them" ;;
    *) ok "no rules, $w: nothing is started without them" ;;
  esac
done
exit "$failed"
