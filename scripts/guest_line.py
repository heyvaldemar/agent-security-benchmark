#!/usr/bin/env python3
"""guest_line.py CPU RECORD... - one line for a job's summary about the guest of a runtimes unit:
the CPU it ran on, its kernel, whether Kata ran and whether a nested VM booted. A leg that is green
and did not measure Kata says so as loudly as a red one: a second line, a warning of the job."""
import json
import os
import sys


def lines(cpu, records):
    found = []
    for path in records:
        try:
            with open(path, encoding="utf-8") as f:
                found.append(json.load(f).get("runtimes"))
        except (OSError, ValueError):
            continue
    rt = next((r for r in found if r), None)
    if rt is None:
        return ["CPU %s: no runtimes result, so Kata was not measured" % cpu], "no runtimes result"
    kata, node = rt.get("kata") or {}, rt.get("node") or {}
    ran = kata.get("status") == "run"
    said = "Kata run" if ran else "Kata not run (%s)" % " ".join(str(kata.get("reason", "")).split())[:160]
    vm = node.get("nested_vm") or {}
    measured = "%s after %s s" % (vm.get("said"), vm.get("seconds")) if vm else "nested VM not measured"
    return ["CPU %s, kernel %s: %s; %s" % (cpu, node.get("kernel_release"), said, measured)], None if ran else said


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out, warning = lines(argv[1] or "unknown", argv[2:])
    print("\n".join(out))
    if warning:
        print("::warning::%s" % warning)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(("**Kata was not measured.** " if warning else "") + x for x in out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
