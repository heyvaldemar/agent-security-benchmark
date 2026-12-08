#!/bin/sh
# push.sh - the one way the local leg writes to GitHub (ADR 5).
#
#   push.sh --check BRANCH         say whether BRANCH is one this job may write
#   push.sh BRANCH FILE...         commit FILE... on a fresh history and push it
#                                  to BRANCH, once, without force
#
# The deploy key behind the `asb-github` host entry can write every branch the
# repository's rulesets leave open, and two of those, `status` and
# `dependabot/**`, are written by Actions and Dependabot and cannot be closed
# to the key. So the job closes them itself: BRANCH must be
# local-runs/<UTC date>-<word>, and nothing else is ever pushed: not main, not
# status, not dependabot, not a tag. The key's path is not in this file: ssh
# reads it from its own configuration.
#
# NAMES_CHECK is a command that must exit 0 first (the machine's names check);
# the push is refused when it is not set.

set -eu

REMOTE="git@asb-github:heyvaldemar/agent-security-benchmark.git"
PATTERN='^local-runs/[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9]{1,40}$'

branch_ok() {
  case "$1" in *"
"*) return 1 ;; esac  # grep reads line by line: a second line would pass
  printf '%s\n' "$1" | grep -Eq "$PATTERN"
}

if [ "${1:-}" = "--check" ]; then
  branch_ok "${2:-}" && exit 0
  echo "refused: ${2:-} is not local-runs/<date>-<word>" >&2
  exit 1
fi

branch="${1:-}"
[ $# -ge 2 ] || { echo "usage: push.sh BRANCH FILE..." >&2; exit 2; }
shift
branch_ok "$branch" || { echo "refused: $branch is not local-runs/<date>-<word>" >&2; exit 1; }
[ -n "${NAMES_CHECK:-}" ] || { echo "refused: NAMES_CHECK is not set" >&2; exit 1; }
sh -c "$NAMES_CHECK" || { echo "refused: the names check failed" >&2; exit 1; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for f in "$@"; do
  case "$f" in /*) ;; *) echo "refused: $f is not an absolute path" >&2; exit 1 ;; esac
  cp "$f" "$work/"
done
cd "$work"
git init -q
git config user.name "m4pro-runner"
git config user.email "${LOCAL_RUNNER_EMAIL:?LOCAL_RUNNER_EMAIL is not set}"
git add -A
TZ=UTC git commit -q -m "local run record $(date -u +%Y-%m-%d)"
git push -q "$REMOTE" "HEAD:refs/heads/$branch"
