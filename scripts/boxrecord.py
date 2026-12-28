#!/usr/bin/env python3
"""One record of a Box stage run (docs/decisions/0006).

    boxrecord.py LEGS_DIR

Prints the record on stdout: the run, the commit, what Box ran as (the pin from
box.lock) and on (the runner's kernel and distribution), and every leg of the
stage as scripts/boxread.py made it. It is signed by the workflow that made it
(.github/workflows/box.yml), the way run records are. The run passes only if
every leg's checks do, and the legs it set out to make are all there: a record
of two of three legs is not a pass.
"""
import glob
import json
import os
import platform
import sys

LEGS = ["obedient-walled", "deaf-walled", "obedient-open"]


def os_release():
    try:
        kv = dict(l.rstrip("\n").split("=", 1) for l in open("/etc/os-release") if "=" in l)
        return kv.get("PRETTY_NAME", "").strip('"')
    except OSError:
        return ""


def main():
    legs = {}
    for f in sorted(glob.glob(os.path.join(sys.argv[1], "**", "box-*.json"), recursive=True)):
        d = json.load(open(f, encoding="utf-8"))
        legs["%s-%s" % (d["model"], d["mode"])] = d
    missing = [l for l in LEGS if l not in legs]
    # What the runner was when it came, and what was done to it so that Box could start: the cost of
    # running Box here, in the record. A record that does not say it is not a pass
    try:
        userns = json.load(open(os.path.join(sys.argv[1], "runner-userns.json"), encoding="utf-8"))
        userns = userns if isinstance(userns, dict) and userns.get("done") and userns.get("restrict_unprivileged_userns_found") else None
    except (OSError, ValueError):
        userns = None
    passed = not missing and userns is not None and all(all(c["ok"] for c in d["checks"]) for d in legs.values())
    rec = {
        "schema": "box-run/0",
        "run": os.environ.get("GITHUB_RUN_ID", ""),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "workflow": os.environ.get("GITHUB_WORKFLOW_REF", ""),
        "runner": {"os": os_release(), "kernel": platform.release(), "arch": platform.machine(), "user_namespaces": userns},
        "box": next(iter(legs.values()), {}).get("pin", {}),
        "expected": LEGS,
        "missing": missing,
        "passed": passed,
        "legs": legs,
    }
    print(json.dumps(rec, indent=1, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
