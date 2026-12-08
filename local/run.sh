#!/bin/sh
# run.sh - what launchd starts (ADR 5). In this change it only decides whether
# a run may start, and says so. The boundaries' legs are wired in by the change
# that follows the access decision, never before it.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")

if ! reason=$("$here/gates.sh"); then
  echo "skipped: $reason"
  exit 0
fi
if ! grep -qv '^#' "$root/models-local.lock"; then
  echo "skipped: models-local.lock has no model"
  exit 0
fi
echo "not wired: the legs arrive with the change that follows the access decision (ADR 5)" >&2
exit 3
