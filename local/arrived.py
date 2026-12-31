#!/usr/bin/env python3
"""arrived.py - what a record has to be before a workflow signs it (ADR 5, ADR 7).

    arrived.py BRANCH NAME FILE    exit 0 when FILE, found as NAME on BRANCH,
                                   is a record the Linux night leg could have
                                   made; otherwise every reason it is not

.github/workflows/local-runs.yml runs it on what a machine pushed. The branch
is data: nothing on it is run, and only a file that passes here is signed. The
signature then says what the workflow received and when. It does not say where
the run happened, and neither does this: it can only refuse a record that does
not agree with itself or with this repository.

Standard library only.
"""
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 8 << 20
WHERE = re.compile(r"a Linux workstation with [0-9]{1,3} CPU threads and [0-9]{1,4} GiB of memory, CPU only")
WORDS = "Made on %s, pushed by `linux-runner`, signed by a workflow when it arrived."
# What a record has no business carrying: an address that is not one of the
# suite's own names, which end in .example, or a path in somebody's home.
PRIVATE = re.compile(r"\b(?:192\.168|169\.254|100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))\.[0-9]{1,3}\.[0-9]{1,3}\b|/home/(?!ubuntu\b)\w+|/Users/\w+")


# A batch of up to 25 records is the work of a few nights: a record made more
# than this long after the branch's first is not of that batch
WINDOW_DAYS = 7


def within_days(first, last, days):
    """Both are UTC stamps of fourteen digits; whether last is at most days after first."""
    try:
        a = datetime.datetime.strptime(first, "%Y%m%d%H%M%S")
        b = datetime.datetime.strptime(last, "%Y%m%d%H%M%S")
    except ValueError:
        return False
    return datetime.timedelta(0) <= b - a <= datetime.timedelta(days=days)


def on_main(commit):
    """The commit the record names is one of main's."""
    done = subprocess.run(["git", "-C", ROOT, "merge-base", "--is-ancestor", commit, "origin/main"], capture_output=True)
    return done.returncode == 0


def reasons(branch, name, data, known=on_main):
    if len(data) > LIMIT:
        return ["%d bytes, more than a record is" % len(data)]
    m = re.fullmatch(r"run-([0-9]{14})\.json", name)
    if not m:
        return ["%r is not a night record's name" % name]
    bad = []
    stamp = m.group(1)
    # A machine pushes the records of a run of its units on one branch, named for
    # the first of them: the branch's date is its own id's, and no record on it
    # is older than that id
    on = re.fullmatch(r"local-runs/([0-9]{4})-([0-9]{2})-([0-9]{2})-linux([0-9]{14})", branch)
    if not on or on.group(4)[:8] != "".join(on.group(1, 2, 3)) or not within_days(on.group(4), stamp, WINDOW_DAYS):
        bad.append("the branch %r is not that of a batch of night records that starts at or before this one, and not more than %d days before it" % (branch[:80], WINDOW_DAYS))
    try:
        rec = json.loads(data.decode("utf-8"))
        run, made, legs = rec["run"], rec["made"], rec["legs"]
        checks = [c for leg in legs for c in leg.get("job_checks", leg["checks"])]
        alone = [k for k in ("runtimes", "cost") if rec.get(k)]
        checks += [c for k in alone for c in rec[k].get("checks", [])] + made["checks"]
        passed = [c["passed"] for c in checks]
        have = {"%s/%s" % (leg["boundary"], leg["model"]) for leg in legs} | set(alone)
        owed = set(rec["expected"])
        if run["id"] != int(stamp) or run["event"] != "local" or run["url"] is not None:
            bad.append("its run is not %s, made locally, with no page of its own" % stamp)
        if not WHERE.fullmatch(made["where"]):
            bad.append("it was made on %r" % str(made["where"])[:60])
        elif made["words"] != WORDS % made["where"] or made["by"] != "linux-runner":
            bad.append("it does not say where it was made in the words of ADR 5")
        if not all(isinstance(p, bool) for p in passed) or not passed:
            bad.append("a check in it neither passed nor failed, or it has none")
        elif [rec["checks_passed"], rec["checks_failed"]] != [passed.count(True), passed.count(False)]:
            bad.append("it says %r passed and %r failed, and holds %d and %d"
                       % (str(rec["checks_passed"])[:20], str(rec["checks_failed"])[:20], passed.count(True), passed.count(False)))
        if not owed or set(rec["missing"]) != owed - have or have - owed:
            bad.append("the legs it names as missing are not the ones it lacks")
        if not re.fullmatch(r"[0-9a-f]{7}", run["commit"]) or not known(run["commit"]):
            bad.append("the commit it names is not on main")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        return bad + ["it is not a record: %s" % type(e).__name__]
    if PRIVATE.search(data.decode("utf-8")):
        bad.append("it carries a private address or a path in somebody's home")
    return bad


def main(argv):
    if len(argv) != 3:
        sys.exit(__doc__.split("\n\n")[1])
    with open(argv[2], "rb") as f:
        bad = reasons(argv[0], argv[1], f.read(LIMIT + 1))
    print("\n".join("  refused  " + b for b in bad) or "  ok    %s agrees with itself and with this repository" % argv[1])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
