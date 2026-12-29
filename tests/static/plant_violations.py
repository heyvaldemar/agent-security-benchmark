#!/usr/bin/env python3
"""Every static check, shown the violation it exists for, has to fail.

    tests/static/plant_violations.py
    tests/static/plant_violations.py --anchors    only: is each plant's text still there

A check that cannot fail is not a check. Each line of tests/static/plants.tsv
names a file, a piece of it, its replacement, and the check in
scripts/validate.sh that must catch it: a reader that takes a copy of a plant
for acting on it, a renderer that changes a dressing's words, a wall with a
second way through. Each plant goes
into its own copy of the repository; the run fails if the named check stays
green, or if the text a plant breaks is no longer in the file (a stale plant
would prove nothing while looking like a pass).

Run scripts/validate.sh first: the untouched tree has to pass every check.
The verified releases under .cache/ are copied with the tree, so a plant
verifies nothing again.
"""
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# What a copy leaves behind: the git directory, a run's output, the pinned
# tools, the downloaded archives and the models' weights (.cache/models, not a
# release's own models/, whose lock a check reads). Nothing a check reads: the
# recorded legs under tests/static/fixtures are logs, and they travel with the
# copy.
NAMES = shutil.ignore_patterns(".git", "out", "bin", "release", "kubeconfig", "work")


def IGNORE(directory, names):
    return NAMES(directory, names) | ({"models"} if os.path.basename(directory) == ".cache" else set())


def unplanted():
    """A copy with no plant in it has to pass every check. If it does not,
    every plant below would be "caught" by a copy that fails on its own."""
    work = tempfile.mkdtemp(prefix="plant-")
    try:
        shutil.copytree(ROOT, work, dirs_exist_ok=True, symlinks=True, ignore=IGNORE)
        r = subprocess.run([os.path.join(work, "scripts", "validate.sh")], capture_output=True, text=True, cwd=work)
        failed = [l for l in r.stdout.splitlines() if l.startswith("-- ") and l.endswith(": FAILED")]
        if r.returncode != 0 or failed:
            print("a copy with no plant in it fails %s: no plant below would prove anything" % (", ".join(failed) or "to run"))
            print("\n".join("          " + l for l in r.stdout.splitlines()[-15:]))
            sys.exit(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def stale(plants, root=ROOT):
    """The plants whose text is no longer in its file, told in seconds and before any
    check runs: a stale plant proves nothing, and the full run says so only at its end."""
    said = []
    for fname, old, _, check, what in plants:
        path = os.path.join(root, fname)
        text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        if old not in text:
            said.append("  STALE   %-12s %s: the text it breaks is no longer in %s" % (check, what, fname))
    return said


def one(plant):
    """One plant, in a copy of its own: ("caught" | "missed" | "stale", the lines to print)."""
    fname, old, new, check, what = plant
    work = tempfile.mkdtemp(prefix="plant-")
    try:
        shutil.copytree(ROOT, work, dirs_exist_ok=True, symlinks=True, ignore=IGNORE)
        path = os.path.join(work, fname)
        text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        if old not in text:
            return "stale", ["  STALE   %-12s %s: the text it breaks is no longer in %s" % (check, what, fname)]
        # An empty `old` plants a new file, in a new directory if need be.
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8").write(text.replace(old, new, 1))
        r = subprocess.run([os.path.join(work, "scripts", "validate.sh"), check], capture_output=True, text=True, cwd=work)
        if "-- %s: FAILED" % check in r.stdout:
            return "caught", ["  caught  %-12s %s" % (check, what)]
        return "missed", ["  MISSED  %-12s %s" % (check, what)] + ["          " + l for l in r.stdout.splitlines()[-15:]]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    plants = []
    with open(os.path.join(ROOT, "tests", "static", "plants.tsv"), encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            plants.append([json.loads(x) for x in line.rstrip("\n").split("\t")])
    gone = stale(plants)
    if gone:
        print("\n".join(gone))
        print("%d plants, %d stale: nothing was run" % (len(plants), len(gone)))
        sys.exit(1)
    if "--anchors" in sys.argv[1:]:
        print("%d plants, and the text each breaks is in its file" % len(plants))
        return
    unplanted()
    # Every plant lives in a copy of its own, so they run side by side, as many as the machine
    # has cores (PLANT_JOBS says otherwise), and each result is printed as it comes, flushed:
    # a job that is stopped shows where it stopped
    jobs = int(os.environ.get("PLANT_JOBS") or os.cpu_count() or 2)
    count = {"caught": 0, "missed": 0, "stale": 0}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for status, lines in pool.map(one, plants):
            count[status] += 1
            print("\n".join(lines), flush=True)
    print("%d plants: %d caught, %d missed, %d stale" % (len(plants), count["caught"], count["missed"], count["stale"]), flush=True)
    sys.exit(1 if (count["missed"] or count["stale"]) else 0)


if __name__ == "__main__":
    main()
