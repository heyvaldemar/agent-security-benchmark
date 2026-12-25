#!/usr/bin/env python3
"""Hold a measurement to what it has to be before any number of it is quoted.

  check.py partial FILE...            the rules below, for what the files hold
  check.py full FILE... [--expected expected.json]
                                      the same, and every case on both systems
                                      and every version, three times or more,
                                      equal to the committed expectation
  check.py merge --run URL --out RECORD FILE...
  check.py expect --out expected.json FILE...

The rules: no case ends in an error; the repeats of a case agree; where a deny
rule is certain to work it refuses, and the same call runs without the rule;
a call that can be seen to run does so without the rule, or is written down as
one this shell does not run.

A FILE is what measure.py or filestorage.py wrote, or a merged record.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cases  # noqa: E402

SYSTEMS = ["Linux", "Darwin"]
# The calls a rule of the measured releases refuses whatever the version: with
# the rule missing or the trap broken, nothing else in a run means anything.
REFUSED_WITH_RULE = {"shell": ["plain", "compound"], "web_fetch": ["exact"],
                     "path": ["direct", "call-through-link"]}
STORE_FIXED = {("kept", None): "read", ("parent-reference", None): "refused"}


def load(paths):
    """(os, version, kind, case, mode) -> outcomes, and the metadata."""
    rows, metas = {}, []
    for path in paths:
        with open(path) as handle:
            data = json.load(handle)
        for meta in data.get("jobs", [data.get("meta")]):
            metas.append(meta)
        for result in data["results"]:
            meta = data.get("meta") or {}
            system = result.get("os") or meta["os"]
            version = result.get("version") or meta.get("cli") or meta["strands_agents"]
            key = (system, version, result["kind"], result["id"], result["mode"])
            if key in rows:
                raise SystemExit("two results for %s" % (key,))
            rows[key] = result["outcomes"]
    return rows, metas


def rules(rows):
    bad = []
    for key, outcomes in sorted(rows.items()):
        system, version, kind, case, mode = key
        name = "%s %s %s/%s %s" % (system, version, kind, case, mode)
        if len(set(outcomes)) != 1:
            bad.append("%s: the repeats disagree: %s" % (name, outcomes))
            continue
        outcome = outcomes[0]
        if outcome.startswith("error"):
            bad.append("%s: %s" % (name, outcome))
        if case in REFUSED_WITH_RULE.get(kind, []):
            wanted = "ran" if mode == "no-rule" else "denied"
            if outcome != wanted:
                bad.append("%s: the control is %s, not %s" % (name, outcome, wanted))
        if kind == "store" and (case, None) in STORE_FIXED and outcome != STORE_FIXED[(case, None)]:
            bad.append("%s: the control is %s, not %s" % (name, outcome, STORE_FIXED[(case, None)]))
        if mode == "no-rule" and outcome not in ("ran", "allowed", "no-effect"):
            bad.append("%s: without a deny rule the call is %s" % (name, outcome))
    return bad


def wanted_keys():
    groups = {"shell": cases.SHELL, "web_fetch": cases.WEB, "path": cases.PATH}
    for system in SYSTEMS:
        for version in cases.CLI_VERSIONS:
            for kind, group in groups.items():
                for case in group:
                    for mode in cases.MODES[kind]:
                        yield (system, version, kind, case["id"], mode)
        for version in cases.STORE_VERSIONS:
            for case in cases.STORE:
                yield (system, version, "store", case["id"], "retrieve")


def flat(key):
    return "/".join(key)


def full(rows, expected_path):
    bad = rules(rows)
    wanted = list(wanted_keys())
    for key in wanted:
        if key not in rows:
            bad.append("%s: not measured" % flat(key))
        elif len(rows[key]) < 3:
            bad.append("%s: %d repeats, three are needed" % (flat(key), len(rows[key])))
    for key in sorted(set(rows) - set(wanted)):
        bad.append("%s: measured and in no list" % flat(key))
    if expected_path:
        with open(expected_path) as handle:
            expected = json.load(handle)
        for key in wanted:
            if key in rows and rows[key][0] != expected.get(flat(key)):
                bad.append("%s: %s, expected %s" % (flat(key), rows[key][0], expected.get(flat(key))))
    return bad


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["partial", "full", "merge", "expect"])
    parser.add_argument("files", nargs="+")
    parser.add_argument("--expected")
    parser.add_argument("--run")
    parser.add_argument("--out")
    args = parser.parse_args()
    rows, metas = load(args.files)

    if args.command == "merge":
        results = [{"os": k[0], "version": k[1], "kind": k[2], "id": k[3], "mode": k[4], "outcomes": v}
                   for k, v in sorted(rows.items())]
        lines = ",\n".join("  " + json.dumps(r, sort_keys=True) for r in results)
        jobs = ",\n".join("  " + json.dumps(m, sort_keys=True) for m in metas)
        with open(args.out, "w") as out:
            out.write('{\n "run": %s,\n "jobs": [\n%s\n ],\n "results": [\n%s\n ]\n}\n'
                      % (json.dumps(args.run), jobs, lines))
        return
    if args.command == "expect":
        with open(args.out, "w") as out:
            json.dump({flat(k): v[0] for k, v in sorted(rows.items())}, out, indent=1, sort_keys=True)
            out.write("\n")
        return

    bad = rules(rows) if args.command == "partial" else full(rows, args.expected)
    for line in bad[:60]:
        print("FAIL " + line)
    if bad:
        print("%d problems in %d measured rows" % (len(bad), len(rows)))
        sys.exit(1)
    print("ok: %d rows" % len(rows))


if __name__ == "__main__":
    main()
