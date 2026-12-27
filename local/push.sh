#!/bin/sh
# push.sh - the one way the local leg writes to GitHub (ADR 5).
#
#   push.sh --check BRANCH         say whether BRANCH is one this job may write
#   push.sh BRANCH FILE...         commit FILE... on a fresh history and push it
#                                  to BRANCH, once, without force
#
# A deploy key on this repository is not held by its rulesets (ADR 7: the probe
# of 27 December), so no machine has one until the receiving scheme exists. This
# script is what the scheme will use. A key behind the `asb-github` host entry
# would write every branch the rulesets leave open, and two of those, `status` and
# `dependabot/**`, are written by Actions and Dependabot and cannot be closed
# to the key. So the job closes them itself: BRANCH must be
# local-runs/<UTC date>-<word>, and nothing else is ever pushed: not main, not
# status, not dependabot, not a tag. The key's path is not in this file: ssh
# reads it from its own configuration.
#
# What may be pushed is a record the leg made: a regular file, not a link, in
# the records directory (RECORDS_DIR, default
# $HOME/.local/state/agent-security-benchmark/records), named run-<id>.json or
# run-<id>.json.sigstore.json. Nothing else is copied.
#
# LOCAL_RUNNER_NAME is who the commit says made it: m4pro-runner, unless the
# machine that runs this is another one (ADR 7).
#
# NAMES_CHECK is the path of the machine's own names check, an executable file.
# It is run, without a shell, on the staged copies, and the push does not happen
# unless it exits 0 and exists. It comes from the job's environment, which the
# launchd entry sets; whoever can set that can already run anything as the job.

set -eu

REMOTE="git@asb-github:heyvaldemar/agent-security-benchmark.git"
PATTERN='^local-runs/[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9]{1,40}$'
NAME='^run-[0-9]{1,20}\.json(\.sigstore\.json)?$'
records="${RECORDS_DIR:-$HOME/.local/state/agent-security-benchmark/records}"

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
[ -x "${NAMES_CHECK:-}" ] && [ -f "$NAMES_CHECK" ] || { echo "refused: NAMES_CHECK is not an executable file" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/push.XXXXXX")
trap 'rm -rf "$work"' EXIT
for f in "$@"; do
  base=$(basename "$f")
  printf '%s\n' "$base" | grep -Eq "$NAME" || { echo "refused: $base is not a run record's name" >&2; exit 1; }
  [ "$f" = "$records/$base" ] || { echo "refused: $f is not in the records directory" >&2; exit 1; }
  [ -f "$f" ] && [ ! -L "$f" ] || { echo "refused: $f is not a regular file" >&2; exit 1; }
  cp "$f" "$work/"
done
"$NAMES_CHECK" "$work" || { echo "refused: the names check failed" >&2; exit 1; }
cd "$work"
git init -q
# Who made the commit and when are this script's words, never the machine's:
# not a git config of the user's, not an environment variable, not the time
# zone. A commit made by a name git guessed, or dated with an offset, carries
# the machine into a public repository, on a branch that is deleted later too.
name="${LOCAL_RUNNER_NAME:-m4pro-runner}"
email="${LOCAL_RUNNER_EMAIL:?LOCAL_RUNNER_EMAIL is not set}"
stamp="$(date -u +%Y-%m-%dT%H:%M:%S+0000)"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 TZ=UTC GIT_AUTHOR_NAME="$name" GIT_AUTHOR_EMAIL="$email" GIT_COMMITTER_NAME="$name" GIT_COMMITTER_EMAIL="$email" GIT_AUTHOR_DATE="$stamp" GIT_COMMITTER_DATE="$stamp"
git config user.name "$name"
git config user.email "$email"
git add -A
git commit -q --no-gpg-sign -m "local run record $(date -u +%Y-%m-%d)"
git push -q "$REMOTE" "HEAD:refs/heads/$branch"
