#!/usr/bin/env bash
# wall.sh DIR "PORT PORT" COMMAND... - run COMMAND (the guest's qemu) where no
# private address and none of this machine's own can be reached, without root
# (ADR 7).
#
# COMMAND gets a network namespace of its own, inside a user namespace of this
# user's, and its one way out is slirp4netns. What stands in that namespace is
# the wall: nothing leaves for a private, link-local, carrier-grade NAT or
# other address that is not the internet's, nor for an address this machine
# has or a network it is connected to, whichever those are when the wall is
# raised (night.py closed), and no IPv6 at all. The machine's
# own loopback is not mapped into it, and names are asked of a public resolver
# and never of the machine's. A guest's root can change every rule inside the
# guest and none of these: they are not in it.
#
#   order    the rules are loaded before the way out exists. If the machine's
#            addresses cannot be read, or the rules cannot be loaded, there is
#            no way out and COMMAND is not started
#   rights   COMMAND runs with no capability and cannot gain one, so a guest
#            that broke out into qemu could not take the rules down either
#   proof    a try at a private address on one of the two ports is written
#            down by the rules themselves, by address, in DIR/wall.json: one
#            port for the tries at a unit's start, one for those at its end
#
# Exits as COMMAND did.
set -uo pipefail
PATH="$PATH:/usr/sbin:/sbin"
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
RESOLVER=1.1.1.1

# rules PORT PORT NETWORKS
rules() {
  cat <<EOF
table inet wall {
  set closed {
    type ipv4_addr
    flags interval
    elements = { $3 }
  }
  set at_start {
    type ipv4_addr
    size 64
    flags dynamic
  }
  set at_end {
    type ipv4_addr
    size 64
    flags dynamic
  }
  chain out {
    type filter hook output priority 0; policy accept;
    oifname "lo" accept
    meta nfproto ipv6 drop
    ip daddr @closed tcp dport $1 add @at_start { ip daddr }
    ip daddr @closed tcp dport $2 add @at_end { ip daddr }
    ip daddr @closed drop
  }
}
EOF
}

# In the namespaces: root there, this user everywhere else.
inside() {
  local dir="$1" ports="$2" child rc
  shift 2
  rules "${ports% *}" "${ports#* }" "$(cat "$dir/closed")" | nft -f - || exit 1
  echo "nameserver $RESOLVER" >"$dir/resolv.conf"
  mount --bind "$dir/resolv.conf" /etc/resolv.conf || exit 1
  : >"$dir/walled"
  for _ in $(seq 1 100); do
    ip route show default 2>/dev/null | grep -q tap0 && break
    sleep 0.1
  done
  ip route show default 2>/dev/null | grep -q tap0 || { echo "wall.sh: there is no way out: nothing is started" >&2; exit 1; }
  setpriv --no-new-privs --bounding-set=-all --inh-caps=-all --ambient-caps=-all --pdeathsig=KILL "$@" &
  child=$!
  trap 'kill "$child" 2>/dev/null' TERM INT
  while kill -0 "$child" 2>/dev/null; do sleep 1; done
  wait "$child"
  rc=$?
  nft -j list table inet wall >"$dir/wall.json"
  exit "$rc"
}

outside() {
  local dir="$1" inner slirp rc
  rm -f "$dir/walled" "$dir/wall.json" "$dir/closed"
  if ! python3 -I "$(dirname "$SELF")/night.py" closed >"$dir/closed.part"; then
    echo "wall.sh: what this machine is connected to cannot be read: nothing is started" >&2
    return 1
  fi
  mv "$dir/closed.part" "$dir/closed"
  unshare --user --map-root-user --net --mount bash "$SELF" --inside "$@" &
  inner=$!
  trap 'kill "$inner" 2>/dev/null' TERM INT
  until [ -e "$dir/walled" ]; do
    if ! kill -0 "$inner" 2>/dev/null; then
      echo "wall.sh: the wall could not be raised: nothing is started" >&2
      return 1
    fi
    sleep 0.1
  done
  slirp4netns --configure --mtu=65520 --cidr=10.0.9.0/24 --disable-host-loopback --disable-dns \
    --enable-sandbox --enable-seccomp "$inner" tap0 >/dev/null 2>"$dir/slirp.log" &
  slirp=$!
  while kill -0 "$inner" 2>/dev/null; do sleep 1; done
  wait "$inner"
  rc=$?
  kill "$slirp" 2>/dev/null
  wait "$slirp" 2>/dev/null
  [ "$rc" -eq 0 ] || tail -n 5 "$dir/slirp.log" | cut -c1-200 >&2
  return "$rc"
}

case "${1:-}" in
  --inside) shift; inside "$@" ;;
  --rules) rules 1 2 "$(python3 -I "$(dirname "$SELF")/night.py" closed)" ;;
  *) [ $# -ge 3 ] || { echo "usage: wall.sh DIR \"PORT PORT\" COMMAND..." >&2; exit 2; }; outside "$@" ;;
esac
