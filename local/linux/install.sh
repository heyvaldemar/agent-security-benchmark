#!/usr/bin/env bash
# install.sh - put the night leg on this machine, for the user who runs it
# (ADR 7). It prints what it will do before it does it, and running it again
# changes nothing that is already so.
#
#   install.sh           print the plan, then carry it out
#   install.sh --plan    print the plan and stop
#   install.sh --remove  stop the timer and take the two units away. The
#                        records, the image and the logs stay
#   install.sh --auto-queue     install, and turn AUTO_UPDATE on: the runner
#                               brings this checkout forward by itself (ADR 7)
#   install.sh --no-auto-queue  turn it off, and nothing else
#
# It does not run as root and does not ask for it. What needs root is one
# package command, which it prints when a program is missing, for the owner to
# run. It downloads the guests' images, one for each the queue names, and keeps
# each only when its sha256 is the one guest.lock pins; everything else is
# pinned in the repository and fetched inside the guest.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
STATE="${ASB_STATE:-$HOME/.local/state/agent-security-benchmark}"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
NEEDS="qemu-system-x86_64 qemu-img slirp4netns nft unshare setpriv ip git python3 curl flock ssh systemctl"
# Where some distributions keep nft, and a user's own PATH does not look.
PATH="$PATH:/usr/sbin:/sbin"
mode="${1:-install}"
auto=""
case "$mode" in
  install | --plan | --remove) ;;
  --auto-queue) mode=install auto=on ;;
  --no-auto-queue) auto=off ;;
  *) echo "usage: install.sh [--plan | --remove | --auto-queue | --no-auto-queue]" >&2; exit 2 ;;
esac
# The user's own settings, where asb-night.service reads them
CONF="$HOME/.config/agent-security-benchmark/linux.conf"
# set_auto VALUE: one AUTO_UPDATE line in it, or none. Every other line stays
set_auto() {
  mkdir -p "$(dirname "$CONF")"
  (
    umask 077
    # awk ends every line it prints, the last one too: a file edited by hand may not, and
    # a line added after it would be joined to it
    { [ ! -f "$CONF" ] || awk '!/^[[:space:]]*AUTO_UPDATE=/' "$CONF"; [ -z "$1" ] || echo "AUTO_UPDATE=$1"; } >"$CONF.new"
  )
  mv "$CONF.new" "$CONF"
  # Read back before anything is said of it
  [ -z "$1" ] || grep -qx "AUTO_UPDATE=$1" "$CONF" || { echo "AUTO_UPDATE=$1 is not in $CONF: nothing is turned on" >&2; exit 1; }
}

[ "$(id -u)" != 0 ] || { echo "not as root: the timer and the guest are the user's own" >&2; exit 1; }
[[ "$ROOT" =~ ^[A-Za-z0-9/._-]+$ ]] || { echo "the checkout's path has a character a unit file would read as its own: $ROOT" >&2; exit 1; }

if [ "$auto" = off ]; then
  set_auto ""
  echo "AUTO_UPDATE is off: this machine runs the commit that is checked out, and nothing moves it"
  exit 0
fi

if [ "$mode" = --remove ]; then
  systemctl --user disable --now asb-night.timer 2>/dev/null || true
  systemctl --user stop asb-night.service 2>/dev/null || true
  rm -f "$UNITS/asb-night.timer" "$UNITS/asb-night.service"
  systemctl --user daemon-reload
  echo "the timer and the service are gone; $STATE stays"
  exit 0
fi

# The one line that needs root, for the package manager that is here.
root_line() {
  if command -v pacman >/dev/null; then echo "sudo pacman -S --needed qemu-base slirp4netns nftables git python curl openssh"
  elif command -v apt-get >/dev/null; then echo "sudo apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils slirp4netns nftables git python3 curl openssh-client"
  elif command -v dnf >/dev/null; then echo "sudo dnf install -y qemu-system-x86-core qemu-img slirp4netns nftables git python3 curl openssh-clients"
  else echo "install these with this machine's package manager: $NEEDS"
  fi
}
missing=""
for c in $NEEDS; do command -v "$c" >/dev/null || missing="$missing $c"; done

# The images the queue names: name, address and sha256, one to a line.
wanted=""
for name in $(python3 -I "$HERE/night.py" images "${QUEUE:-$HERE/queue.tsv}"); do
  read -r _ _ url want < <(grep "^image $name " "$HERE/guest.lock") || true
  [ -n "${want:-}" ] || { echo "guest.lock pins no image $name, and the queue names it" >&2; exit 1; }
  wanted="$wanted$name $url $want"$'\n'
done
have_image() { [ -f "$STATE/linux/image/$1.img" ] && [ "$(sha256sum "$STATE/linux/image/$1.img" | cut -d' ' -f1)" = "$2" ]; }
unit() { sed -e "s#@ROOT@#$ROOT#g" "$HERE/$1"; }
same_unit() { [ -f "$UNITS/$1" ] && unit "$1" | cmp -s - "$UNITS/$1"; }

echo "what this does, as $(id -un), without root:"
if [ -n "$missing" ]; then echo "  0. nothing yet: missing here:$missing"; else echo "  0. every program it needs is here"; fi
while read -r name url want; do
  [ -n "$name" ] || continue
  if have_image "$name" "$want"; then echo "  1. the image $name is here and is the pinned one"
  else echo "  1. download $url (600 MB to 850 MB) to $STATE/linux/image/$name.img, and keep it only if its sha256 is $want"; fi
done <<<"$wanted"
if same_unit asb-night.service && same_unit asb-night.timer; then echo "  2. the two user units are here and are this checkout's"
else echo "  2. write asb-night.service and asb-night.timer to $UNITS"; fi
echo "  3. enable the user timer asb-night.timer: it asks once an hour, and gates.sh decides (05:00 to 11:00 UTC, or any hour once the user's own settings say ANY_HOUR=1)"
echo "  records, logs and the status go to $STATE; nothing is pushed until the ssh host entry asb-records exists"

if [ -n "$missing" ]; then
  echo "the one command that needs root, to run by hand before this:"
  echo "  $(root_line)"
  [ "$mode" = --plan ] && exit 0
  exit 1
fi
if ! { [ -r /dev/kvm ] && [ -w /dev/kvm ]; }; then
  echo "note: this user cannot use /dev/kvm yet, and no unit starts until it can (gates.sh says so each time)"
fi
if ! unshare --user --map-root-user --net true 2>/dev/null; then
  echo "note: this user cannot make a network namespace yet, and no unit starts without the wall that stands in one"
fi
[ "$mode" = install ] || exit 0

mkdir -p "$STATE/linux/image" "$UNITS" "$STATE/records"
while read -r name url want; do
  [ -n "$name" ] || continue
  have_image "$name" "$want" && continue
  image="$STATE/linux/image/$name.img"
  rm -f "$image" "$image.part"
  curl -fL --retry 3 -sS -o "$image.part" "$url"
  got="$(sha256sum "$image.part" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    rm -f "$image.part"
    echo "the image $name is $got and guest.lock pins $want: not kept, nothing installed" >&2
    exit 1
  fi
  mv "$image.part" "$image"
done <<<"$wanted"
changed=no
for u in asb-night.service asb-night.timer; do
  same_unit "$u" && continue
  unit "$u" >"$UNITS/$u"
  changed=yes
done
[ "$changed" = no ] || systemctl --user daemon-reload
systemctl --user enable --now asb-night.timer
if [ "$auto" = on ]; then
  set_auto 1
  cat <<EOF
AUTO_UPDATE is on, in $CONF. From now on, without you:
  code    from the branch main of https://github.com/heyvaldemar/agent-security-benchmark, into $ROOT
  when    between units, only as a fast-forward, only to a commit whose push checks are green
  images  what that commit's local/linux/guest.lock pins and is not here, each kept only by its sha256
  it runs on this machine as $(id -un), and nobody here has read it first
  not     no package is installed and no unit file written: such a change still needs install.sh by hand
To turn it off: $HERE/install.sh --no-auto-queue
EOF
  [ "$(git -C "$ROOT" symbolic-ref --short -q HEAD)" = main ] || echo "note: $ROOT is not on main, and nothing moves it until it is"
fi
echo "done. What the last start said: $STATE/linux/status.json"
