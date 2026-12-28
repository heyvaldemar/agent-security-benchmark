#!/usr/bin/env bash
# read-records.sh - what the records repository holds that this repository has
# not signed yet, held to what a record has to be (ADR 5, ADR 7).
#
#   RECEIVER=URL OWN=URL OUT=DIR read-records.sh
#
# Run by the first job of .github/workflows/local-runs.yml, which has no right
# to write here and holds no identity to sign with. The branches of RECEIVER
# are data from a key that can write anything there: nothing on them is run,
# a name is held to its pattern before it is used, and no file is read before
# its type and size are known. A branch is counted against the limit of a run
# only when it holds a record nobody has signed here. What does not fit in a
# run waits for the next.
#
# OUT gets manifest.tsv (number, branch, name), a directory for each number
# with the record in it (record.json), and summary.txt.
set -euo pipefail

: "${RECEIVER:?}" "${OWN:?}" "${OUT:?}"
ARRIVED="${ARRIVED:-local/arrived.py}"
MAX_BRANCHES="${MAX_BRANCHES:-12}"
MAX_FILES="${MAX_FILES_IN_A_BRANCH:-60}"
MAX_RECORDS="${MAX_RECORDS:-40}"
MAX_BYTES="${MAX_BYTES:-41943040}"
RECORD_BYTES="${RECORD_BYTES:-8388608}"
MAX_OWN_BRANCHES="${MAX_OWN_BRANCHES:-2000}"
MAX_EXAMINED="${MAX_EXAMINED:-60}"
MAX_FETCHED="${MAX_FETCHED:-12}"
DEADLINE_SECONDS="${DEADLINE_SECONDS:-480}"
started="$SECONDS"
RECORD='^run-[0-9]{14}\.json$'
# A record that is not here in full never starts a fetch of what the other
# repository decides to send us after we asked for names only
export GIT_NO_LAZY_FETCH=1

work="$(mktemp -d "${TMPDIR:-/tmp}/records.XXXXXX")"
trap 'rm -rf "$work"' EXIT
mkdir -p "$OUT"
: > "$OUT/manifest.tsv"
# Two remotes that may be fetched from with a filter: names first, then the files
# of a branch that is worth them. A fetch from an address alone cannot be
# partial, and the objects it left out would be missing from the checkout
for r in receiver own; do
  git remote remove "$r" 2>/dev/null || true
done
git remote add receiver "$RECEIVER"
git remote add own "$OWN"
for r in receiver own; do
  git config "remote.$r.promisor" true
  git config "remote.$r.partialclonefilter" blob:none
done

# What is signed here already, on any branch: a name that has a signature
# anywhere is not signed a second time under another branch. When this cannot
# be read in full nothing is read at all: not knowing is not "nothing is signed"
: > "$work/signed"
# First what is there: a repository with no signed branch yet has nothing to fetch, and a
# fetch of a pattern that matches nothing ends in an error that says nothing, which is
# not told from a repository that could not be read. The listing is asked on its own, in
# a time of its own, and its error is a stop. An empty answer is "nothing is signed"
heads="$(timeout 120 git ls-remote --heads own 'refs/heads/local-runs/*')" \
  || { echo "the signed branches of this repository could not be read: stopped"; exit 1; }
# All of them in one fetch, names only, in a time of its own that ends in an error
if [ -n "$heads" ]; then
  timeout 300 git fetch -q --depth 1 --filter=blob:none own '+refs/heads/local-runs/*:refs/remotes/own/local-runs/*' \
    || { echo "the signed branches of this repository could not be read: stopped"; exit 1; }
fi
git for-each-ref --format='%(refname)' refs/remotes/own/local-runs > "$work/own.refs"
if [ "$(wc -l < "$work/own.refs")" -gt "$MAX_OWN_BRANCHES" ]; then echo "this repository has more than $MAX_OWN_BRANCHES signed branches: stopped"; exit 1; fi
while read -r ref; do
  git ls-tree --name-only "$ref" >> "$work/signed"
done < "$work/own.refs"

n=0; bytes=0; branches=0; refused=0; waiting=0; examined=0; fetched=0
git ls-remote --heads receiver 'refs/heads/local-runs/*' > "$work/receiver.refs"
# A name that is not a batch's is refused at once and is no part of the bound:
# branches made to fill it do not take the place of the ones that are read. A
# name is held to its meaning as well as its shape: the date is that of the id,
# the id is a time that exists, and it is neither before the first run of this
# project nor more than an hour ahead. The two newest are read first, and the
# rest in an order that nobody can know beforehand (ROTATE, for a test, makes
# it a rotation), so that whatever branches fill one end of the list are not the
# only ones read, run after run
python3 -I - "$work/receiver.refs" "$work/receiver.valid" "${ROTATE:-}" <<'PY' > "$work/receiver.refused"
import datetime, random, re, sys
now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
first_run = datetime.datetime(2026, 1, 1)
good, refused = [], 0
# A name that cannot be read as text is refused with the rest that do not fit
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    ref = line.split()[-1] if line.split() else ""
    m = re.fullmatch(r"refs/heads/local-runs/([0-9]{4})-([0-9]{2})-([0-9]{2})-linux([0-9]{14})", ref, re.ASCII)
    try:
        when = datetime.datetime.strptime(m.group(4), "%Y%m%d%H%M%S") if m else None
    except ValueError:
        when = None
    if when is None or m.group(4)[:8] != "".join(m.group(1, 2, 3)) or when > now + datetime.timedelta(hours=1) or when < first_run:
        refused += 1
        continue
    good.append(ref)
good.sort(reverse=True)
order, rest = good[:2], good[2:]
if rest and sys.argv[3]:
    k = int(sys.argv[3]) % len(rest)
    order += rest[k:] + rest[:k]
else:
    random.SystemRandom().shuffle(rest)
    order += rest
open(sys.argv[2], "w", encoding="utf-8").write("".join(r + "\n" for r in order))
print(refused)
PY
refused=$((refused + $(cat "$work/receiver.refused")))
# The order the branches are read in, kept with the rest: it is what a run's limits fall on
sed 's|^refs/heads/||' "$work/receiver.valid" > "$OUT/order.txt"
while read -r ref; do
  # Branches of the other repository are read until a bound is reached: a number
  # of them looked at, counted before the first is fetched, and the time. What
  # was accepted until then is handed over all the same
  examined=$((examined + 1))
  if [ "$examined" -gt "$MAX_EXAMINED" ]; then echo "the rest of the branches wait for the next run"; waiting=$((waiting + 1)); break; fi
  if [ "$((SECONDS - started))" -ge "$DEADLINE_SECONDS" ]; then echo "the time of a run is up: the rest of the branches wait"; waiting=$((waiting + 1)); break; fi
  branch="${ref#refs/heads/}"
  # Names only, first: how many files, and which of them are not signed
  left=$((DEADLINE_SECONDS - (SECONDS - started))); [ "$left" -ge 1 ] || left=1
  if ! timeout "$((left < 120 ? left : 120))" git fetch -q --depth 1 --filter=blob:none receiver "$ref"; then
    echo "refused: $branch could not be read"; refused=$((refused + 1)); continue
  fi
  git ls-tree --name-only FETCH_HEAD > "$work/names"
  if [ "$(wc -l < "$work/names")" -gt "$MAX_FILES" ]; then
    echo "refused: $branch holds more than $MAX_FILES files"; refused=$((refused + 1)); continue
  fi
  : > "$work/todo"
  while read -r name; do
    [[ "$name" =~ $RECORD ]] || continue
    if grep -qxF "$name.sigstore.json" "$work/signed"; then continue; fi
    if cut -f3 "$OUT/manifest.tsv" | grep -qxF "$name"; then
      echo "refused: $name is on more than one branch"; refused=$((refused + 1)); continue
    fi
    printf '%s\n' "$name" >> "$work/todo"
  done < "$work/names"
  [ -s "$work/todo" ] || continue
  # A branch counts against the limit when a record of it was accepted: branches
  # whose records are all refused are bounded by the number looked at instead
  if [ "$branches" -ge "$MAX_BRANCHES" ]; then
    waiting=$((waiting + $(wc -l < "$work/todo"))); continue
  fi
  # The files of a branch are the dearest thing here: the number of times they are
  # fetched is bounded whatever comes of them, and a branch gets a short time
  fetched=$((fetched + 1))
  if [ "$fetched" -gt "$MAX_FETCHED" ]; then
    waiting=$((waiting + $(wc -l < "$work/todo"))); continue
  fi
  before="$n"
  # The files, but none larger than a record may be
  left=$((DEADLINE_SECONDS - (SECONDS - started))); [ "$left" -ge 1 ] || left=1
  if ! timeout "$((left < 120 ? left : 120))" git fetch -q --depth 1 --refetch --filter="blob:limit=$RECORD_BYTES" receiver "$ref"; then
    echo "refused: $branch could not be read"; refused=$((refused + 1)); continue
  fi
  while read -r name; do
    if [ "$n" -ge "$MAX_RECORDS" ] || [ "$((SECONDS - started))" -ge "$DEADLINE_SECONDS" ]; then waiting=$((waiting + 1)); continue; fi
    kind="$(git cat-file -t "FETCH_HEAD:$name" 2>/dev/null || true)"
    size="$(git cat-file -s "FETCH_HEAD:$name" 2>/dev/null || echo 0)"
    if [ "$kind" != blob ] || [ "$size" -le 0 ] || [ "$size" -gt "$RECORD_BYTES" ]; then
      echo "refused: $name on $branch is not a file of the size a record is"; refused=$((refused + 1)); continue
    fi
    if [ "$((bytes + size))" -gt "$MAX_BYTES" ]; then waiting=$((waiting + 1)); continue; fi
    git cat-file blob "FETCH_HEAD:$name" > "$work/record.json"
    echo "== $branch: $name"
    if ! python3 "$ARRIVED" "$branch" "$name" "$work/record.json"; then
      refused=$((refused + 1)); continue
    fi
    n=$((n + 1)); bytes=$((bytes + size))
    mkdir -p "$OUT/$n"
    cp "$work/record.json" "$OUT/$n/record.json"
    printf '%s\t%s\t%s\n' "$n" "$branch" "$name" >> "$OUT/manifest.tsv"
  done < "$work/todo"
  [ "$n" -le "$before" ] || branches=$((branches + 1))
done < "$work/receiver.valid"

printf 'accepted=%s\nrefused=%s\nwaiting=%s\n' "$n" "$refused" "$waiting" | tee "$OUT/summary.txt"
