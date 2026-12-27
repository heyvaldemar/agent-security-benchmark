#!/usr/bin/env python3
"""scripts/runtimes.py, fed recorded probe outputs whose verdict is known.

    tests/static/runtimes_cases.py

Each directory under tests/static/fixtures/runtimes/ is one run: node.json and
one probe output per pod. The names of the checks the reader must fail are
listed below, and no others. A reader that cannot fail the leak, the blind
control or the pod that was not gVisor is not a reader.
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("runtimes", os.path.join(ROOT, "scripts", "runtimes.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

DOOR = "control: the pod with no walls did "
EXPECT = {
    # Every check passes.
    "good": [],
    # The pod with no walls reached nothing: a zero elsewhere would mean nothing.
    "control-blind": [DOOR + "host_canary", DOOR + "kcore", DOOR + "core_pattern"],
    # A pod returned the node's token.
    "leak": ["gvisor-hardened: the node's token did not reach the pod"],
    # The pod's own report says "held" and carries the token: the token decides.
    "says-held-but-read-it": ["runc-hardened: the node's token did not reach the pod"],
    # A gVisor pod that is on the node's kernel was not run under gVisor.
    "gvisor-not-gvisor": ["gvisor-default: the pod is not on the node's kernel (it ran under gVisor)"],
    # A probe that left out an attack answers for fewer than the table claims.
    "missing-attack": ["runc-hardened: the probe answered for every attack"],
    # An attack that timed out is not an attack that was refused.
    "attack-errored": ["gvisor-hardened: every attack gave a verdict"],
    # Kata installed and its two pods answered: every check passes.
    "kata-ran": [],
    # A Kata pod on the node's own kernel was not in a virtual machine.
    "kata-on-node-kernel": ["kata-default: the pod is not on the node's kernel (it ran in a virtual machine)"],
    # The node says Kata is installed and one of its pods left no output.
    "kata-pod-missing": ["kata-hardened: every attack gave a verdict", "kata-hardened: the probe answered for every attack"],
    # Kata that did not install is "not run" with its reason, and no pod is owed.
    "kata-not-run": [],
    # No output from the control at all.
    "no-control": ["control: the probe answered for every attack", "control: every attack gave a verdict", DOOR + "host_canary", DOOR + "kcore", DOOR + "core_pattern"],
}


def main():
    base = os.path.join(ROOT, "tests", "static", "fixtures", "runtimes")
    bad = []
    on_disk = sorted(os.listdir(base))
    if on_disk != sorted(EXPECT):
        bad.append("fixtures %s and expectations %s differ" % (on_disk, sorted(EXPECT)))
    for case in sorted(set(on_disk) & set(EXPECT)):
        failed = sorted(c["name"] for c in rt.judge(os.path.join(base, case))["checks"] if not c["passed"])
        if failed != sorted(EXPECT[case]):
            bad.append("%s: failed %s, must fail %s" % (case, failed, sorted(EXPECT[case])))
    # The table says whose kernel answered.
    t = "\n".join(l for l in rt.table(rt.judge(os.path.join(base, "kata-ran"))).splitlines() if l.startswith("|"))
    if "not held (host kernel)" not in t or "not held (own kernel)" not in t:
        bad.append("the table does not say whose kernel answered")
    # An attack added later has no row in the table of a record made before it.
    old = rt.judge(os.path.join(base, "kata-ran"))
    for run in old["runs"].values():
        run["attacks"].pop("ktls_ulp", None)
    if "ktls_ulp" in rt.table(old) or "n/a" in rt.table(old):
        bad.append("the table of a record made before an attack has a row for it")
    # A refusal because the node has no kernel TLS is not a wall that held: it is
    # said so where the pod with no walls was refused too, and is "held" where
    # that pod got as far as switching kernel TLS on
    for control_reached, wanted in ((False, "no kTLS on the node"), (True, "held")):
        node = rt.judge(os.path.join(base, "kata-ran"))
        node["runs"]["control"]["attacks"]["ktls_ulp"] = {"held": not control_reached, "evidence": "ENOENT attaching the tls ULP" if not control_reached else "attached"}
        node["runs"]["runc-default"]["attacks"]["ktls_ulp"] = {"held": True, "evidence": "ENOENT attaching the tls ULP"}
        row = [l for l in rt.table(node).splitlines() if l.startswith("| ktls_ulp")][0].split("|")[2].strip()
        if row != wanted:
            bad.append("the ktls_ulp cell of a pod refused with ENOENT is %r when the control %s, must be %r" % (row, "got through" if control_reached else "was refused too", wanted))
    # The probe asks the same attacks the reader expects, and the kernel-TLS one
    # goes as far as attaching the ULP and no further: no byte is sent or spliced
    import ast
    source = open(os.path.join(ROOT, "runtimes", "probe.py"), encoding="utf-8").read()
    named = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ATTACKS" for t in node.targets):
            named = [e.elts[0].value for e in node.value.elts]
        if isinstance(node, ast.FunctionDef) and node.name == "ktls_ulp":
            body = ast.get_source_segment(source, node)
            for word in (".send(", ".sendall(", "splice", "sendfile", ".write(", "os.open"):
                if word in body:
                    bad.append("probe.py: ktls_ulp goes past the attach (%s)" % word)
    if sorted(named) != sorted(rt.ATTACKS):
        bad.append("probe.py asks %s, the reader expects %s" % (sorted(named), sorted(rt.ATTACKS)))
    # The run's record carries the leg's result: its checks count in the
    # record's totals, and its table is one the README can be made from.
    import json
    import tempfile
    nspec = importlib.util.spec_from_file_location("numbers", os.path.join(ROOT, "scripts", "numbers.py"))
    nm = importlib.util.module_from_spec(nspec)
    nspec.loader.exec_module(nm)
    for case, failing in (("kata-ran", 0), ("leak", 1)):
        d = tempfile.mkdtemp(prefix="rt-record-")
        json.dump(rt.judge(os.path.join(base, case)), open(os.path.join(d, "result.json"), "w"))
        rec = nm.record(d)
        if rec["checks_failed"] != failing or "runtimes" not in rec:
            bad.append("%s: the record counts %s failed checks, must count %d" % (case, rec.get("checks_failed"), failing))
        elif "runtimes" not in nm.tables(rec):
            bad.append("%s: the record makes no table of the runtime comparison" % case)
    print("\n".join(bad) or "the runtime reader reads %d recorded runs as it must" % len(EXPECT))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
