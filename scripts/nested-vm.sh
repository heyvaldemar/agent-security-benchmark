#!/usr/bin/env bash
# nested-vm.sh NODE OUTDIR - boot a plain virtual machine on a kind node, with
# Kata's own QEMU and guest kernel and no root disk, and write
# OUTDIR/nested-vm.json:
#
#   {"booted": true,  "seconds": N, "said": "..."}  the kernel got as far as looking for its root disk
#   {"booted": false, "seconds": N, "said": "..."}  it started and did not get there
#   {"booted": null,  "seconds": N, "said": "..."}  not measured, and why
#
# A measurement: nothing reads it to decide anything. It is there because a
# Kata pod that never starts does not say whether the node could boot a virtual
# machine at all.
set -uo pipefail
[ -n "${1:-}" ] && [ -n "${2:-}" ] || { echo "usage: nested-vm.sh NODE OUTDIR" >&2; exit 2; }
NODE="$1"
OUT="$2"
LIMIT="${NESTED_VM_LIMIT_S:-120}"
QEMU=/opt/kata/bin/qemu-system-x86_64
KERNEL=/opt/kata/share/kata-containers/vmlinuz.container
mkdir -p "$OUT"

finish() { # booted seconds said
  python3 - "$OUT/nested-vm.json" "$1" "$2" "$3" <<'PY'
import json, sys
json.dump({"booted": json.loads(sys.argv[2]), "seconds": int(sys.argv[3]), "said": sys.argv[4]}, open(sys.argv[1], "w"))
PY
  printf '== nested VM: %s, after %s seconds\n' "$3" "$2"
  exit 0
}

docker exec "$NODE" test -x "$QEMU" 2>/dev/null || finish null 0 "not measured: Kata's QEMU is not on the node"
start="$(date +%s)"
# -cpu model-id: what the CPU is called does not reach the log
docker exec "$NODE" timeout "$LIMIT" "$QEMU" -machine q35,accel=kvm -cpu host,model-id=guest -smp 1 -m 512M \
  -nodefaults -no-user-config -no-reboot -display none -serial stdio \
  -kernel "$KERNEL" -append "console=ttyS0 earlyprintk=serial,ttyS0 panic=-1" >"$OUT/nested-vm.log" 2>&1
rc=$?
seconds=$(($(date +%s) - start))
if grep -q -e 'Unable to mount root' -e 'Kernel panic - not syncing' "$OUT/nested-vm.log"; then
  finish true "$seconds" "a nested VM booted its kernel"
elif grep -q 'Linux version' "$OUT/nested-vm.log"; then
  finish false "$seconds" "a nested VM started its kernel and did not finish booting it (qemu ended with $rc)"
fi
finish null "$seconds" "not measured: qemu ended with $rc and no kernel spoke on its console"
