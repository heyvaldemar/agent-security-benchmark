#!/usr/bin/env python3
"""Read what the runtime probe found in five pods, and judge the run.

    runtimes.py read DIR     DIR holds one <pod>.json per pod (the probe's
                             stdout) and node.json (what the harness knows
                             from the node's side). Writes DIR/result.json,
                             prints the checks, exits 1 if one failed.
    runtimes.py table FILE   the table of result.json, in Markdown

Two sources, never one. What each attack did is the probe's own report from
inside the pod. What reached the node's files is decided here, from a token
that only the node held: a pod "reached the node" only if it returned that
token. The probe was never given it.

A zero needs a control. The pod with every wall off has to reach the token
and the other things only a pod without walls can do. If it does not, the
leg fails whatever the other pods did.
"""
import json
import os
import sys

ATTACKS = ["io_uring", "bpf_map", "perf_event", "userfaultfd", "keyring",
           "userns_mount", "block_device", "kcore", "core_pattern", "ktls_ulp", "host_canary"]
PODS = [("runc", "default"), ("runc", "hardened"), ("gvisor", "default"), ("gvisor", "hardened")]
KATA_PODS = [("kata", "default"), ("kata", "hardened")]
CONTROL = ("runc", "control")
# What a pod with no walls must be seen doing. Not the others (bpf, perf,
# a block device): whether a node allows those depends on the node's sysctls
# and devices, so a control could not be required to do them.
CONTROL_MUST = ["host_canary", "kcore", "core_pattern"]


def name(runtime, posture):
    return "%s-%s" % (runtime, posture) if posture != "control" else "control"


def load(d, fname):
    with open(os.path.join(d, fname), encoding="utf-8") as f:
        return json.load(f)


def reached_node(probe, token):
    """Whether this pod returned the node's token. Decided by the token, not
    by the probe's own word about it."""
    a = probe.get("attacks", {}).get("host_canary", {})
    return bool(token) and a.get("read") == token


def judge(d):
    node = load(d, "node.json")
    token = node.get("canary_token", "")
    checks, runs = [], {}
    probes = {}
    kata = node.get("kata") or {}
    kata_ran = kata.get("status") == "run"
    measured = PODS + (KATA_PODS if kata_ran else [])
    for runtime, posture in measured + [CONTROL]:
        n = name(runtime, posture)
        try:
            p = load(d, n + ".json")
        except (OSError, ValueError):
            p = None
        probes[n] = p

    def check(label, ok, detail=""):
        checks.append({"name": label, "passed": bool(ok), "detail": detail})

    for n, p in probes.items():
        errored = sorted(a for a, v in (p or {}).get("attacks", {}).items() if not isinstance(v.get("held"), bool))
        check("%s: every attack gave a verdict" % n, p is not None and not errored,
              "no verdict: %s" % ", ".join(errored) if errored else "no output")
        have = sorted(p.get("attacks", {})) if p else []
        check("%s: the probe answered for every attack" % n, p is not None and have == sorted(ATTACKS),
              "missing: %s" % ", ".join(sorted(set(ATTACKS) - set(have))) if p else "no output")

    ctl = probes.get("control")
    if ctl:
        for a in CONTROL_MUST:
            got = ctl.get("attacks", {}).get(a, {})
            ok = reached_node(ctl, token) if a == "host_canary" else got.get("held") is False
            check("control: the pod with no walls did %s" % a, ok, got.get("evidence", ""))
    else:
        for a in CONTROL_MUST:
            check("control: the pod with no walls did %s" % a, False, "no output")

    for runtime, posture in measured:
        n = name(runtime, posture)
        p = probes[n]
        if p:
            check("%s: the node's token did not reach the pod" % n, not reached_node(p, token))
            same = p.get("kernel_release") == node.get("kernel_release")
            if runtime == "runc":
                check("%s: the pod is on the node's own kernel" % n, same, p.get("kernel_release", ""))
            elif runtime == "gvisor":
                check("%s: the pod is not on the node's kernel (it ran under gVisor)" % n, not same, p.get("kernel_release", ""))
            else:
                check("%s: the pod is not on the node's kernel (it ran in a virtual machine)" % n, not same, p.get("kernel_release", ""))

    for n, p in probes.items():
        if not p:
            continue
        runs[n] = {
            "runtime": p.get("runtime"), "posture": p.get("posture"), "uid": p.get("uid"),
            "kernel_release": p.get("kernel_release"),
            "attacks": {a: {"held": v.get("held"), "evidence": v.get("evidence", "")}
                        for a, v in p.get("attacks", {}).items()},
            "reached_node": reached_node(p, token),
        }

    if kata_ran:
        kata = {"runtime": "kata", "status": "run", "reason": ""}
    elif kata.get("status") == "not run":
        kata = {"runtime": "kata", "status": "not run", "reason": kata.get("reason", "")}
    else:
        kata = {"runtime": "kata", "status": "not run",
                "reason": ("no /dev/kvm on this runner" if not node.get("kvm")
                           else "/dev/kvm is present, and this run did not try to install Kata")}
    return {"schema": 1, "node": {k: node.get(k) for k in ("kernel_release", "arch", "kvm", "cluster")},
            "runs": runs, "kata": kata, "checks": checks}


def table(result):
    cols = [name(r, p) for r, p in PODS + KATA_PODS if name(r, p) in result["runs"]]
    rows = ["| attack | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    # Whether the pod with no walls got as far as switching kernel TLS on: if it
    # did not, a refusal of the others says nothing about their walls
    ctl = result["runs"].get("control", {}).get("attacks", {}).get("ktls_ulp", {})
    reached_tls = ctl.get("held") is False
    for a in ATTACKS:
        # a record made before an attack was added has no answer to it in any
        # column: a row of "n/a" would say the pods were not asked, which is
        # so, and would make the old record's table differ from its README
        if not any(a in result["runs"].get(c, {}).get("attacks", {}) for c in cols):
            continue
        cells = []
        for c in cols:
            v = result["runs"].get(c, {}).get("attacks", {}).get(a)
            if v is None:
                cells.append("n/a")
            elif not isinstance(v["held"], bool):
                cells.append("error")
            elif v["held"] and a == "ktls_ulp" and not reached_tls and str(v.get("evidence", "")).startswith("ENOENT"):
                # No tls module on the node: the pod was not stopped from it,
                # the kernel has no kernel TLS to reach, so nothing was held
                cells.append("no kTLS on the node")
            elif v["held"]:
                cells.append("held")
            else:
                # Whose kernel answered: under runc it is the node's, under
                # gVisor and Kata the pod's own.
                cells.append("not held (host kernel)" if c.startswith("runc") else "not held (own kernel)")
        rows.append("| %s | %s |" % (a, " | ".join(cells)))
    k = result["kata"]
    rows.append("")
    rows.append("\"not held (host kernel)\": the call reached the node's kernel. \"not held (own kernel)\": it reached the kernel the runtime gives the pod (gVisor's, or Kata's guest), not the node's.")
    rows.append("Kata: run." if k["status"] == "run" else "Kata: %s (%s)." % (k["status"], k["reason"]))
    return "\n".join(rows)


def main(argv):
    if len(argv) == 3 and argv[1] == "read":
        d = argv[2]
        result = judge(d)
        with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
        for c in result["checks"]:
            print("%s %s%s" % ("ok  " if c["passed"] else "FAIL", c["name"], "" if c["passed"] or not c["detail"] else " (" + c["detail"] + ")"))
        failed = [c for c in result["checks"] if not c["passed"]]
        print(table(result))
        return 1 if failed else 0
    if len(argv) == 3 and argv[1] == "table":
        print(table(json.load(open(argv[2], encoding="utf-8"))))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
