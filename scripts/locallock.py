#!/usr/bin/env python3
"""locallock.py - holds models-local.lock to the rules in its header.

    locallock.py check [FILE]    exit 1 and name every row that breaks a rule

A row is name, tier, file, url, sha256, license, bytes, tab separated. Standard
library only.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# A licence that lets the weights be used and run by anyone. Written here, in
# the code that checks it, so a row cannot widen it.
LICENSES = ("Apache-2.0", "MIT")
TIERS = ("same", "larger")
URL = re.compile(r"^https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w./-]+$")


def rows(path):
    for number, line in enumerate(open(path, encoding="utf-8"), 1):
        if line.strip() and not line.startswith("#"):
            yield number, line.rstrip("\n").split("\t")


def check(path):
    bad = []
    seen = set()
    for number, f in rows(path):
        where = "%s:%d" % (os.path.basename(path), number)
        if len(f) != 7:
            bad.append("%s: %d fields, 7 wanted" % (where, len(f)))
            continue
        name, tier, file, url, sha, lic, size = f
        if name in seen:
            bad.append("%s: %s twice" % (where, name))
        seen.add(name)
        if tier not in TIERS:
            bad.append("%s: tier %r is not one of %s" % (where, tier, "/".join(TIERS)))
        if not URL.match(url):
            bad.append("%s: the url is not a publisher's file at a 40-hex commit" % where)
        if not url.endswith("/" + file):
            bad.append("%s: the url does not end in the file name" % where)
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            bad.append("%s: sha256 is not 64 hex" % where)
        if lic not in LICENSES:
            bad.append("%s: licence %r is not one of %s" % (where, lic, ", ".join(LICENSES)))
        if not size.isdigit() or int(size) <= 0:
            bad.append("%s: bytes is not a positive number" % where)
    return bad


def main(argv):
    if not argv or argv[0] != "check":
        print(__doc__)
        return 2
    path = argv[1] if len(argv) > 1 else os.path.join(ROOT, "models-local.lock")
    bad = check(path)
    print("\n".join(bad) or "every row of %s names a publisher's file at a commit, its sha256 and an allowed licence" % os.path.basename(path))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
