#!/usr/bin/env python3
"""cost_cases.py - the reader of the cost mode, fed measurements whose verdict
is known (ADR 8). Run by `scripts/validate.sh runtimes`.

The measurements are made here and are no run's: each number is chosen so that
the answer can be worked out by hand.
"""
import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("cost_read", os.path.join(ROOT, "scripts", "cost_read.py"))
cost = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(cost)
spec = importlib.util.spec_from_file_location("cost_run", os.path.join(ROOT, "scripts", "cost_run.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
with open(os.path.join(ROOT, "runtimes", "cost", "rules.json"), encoding="utf-8") as f:
    RULES = json.load(f)

bad, count = [], 0


def case(name, ok):
    global count
    count += 1
    if not ok:
        bad.append("cost: %s" % name)


def series(values, repeats):
    return {s: [copy.deepcopy(v[i % len(v)]) for i in range(repeats)] for s, v in values.items()}


def passed(result, start):
    return [c["passed"] for c in result["checks"] if c["name"].startswith(start)]


node = {"nested": True, "swap_lines": 0, "canary_token": "not for the record",
        "overhead": {"gvisor": {"cpu": "10m", "memory": "32Mi"}, "kata-qemu": {"cpu": "250m", "memory": "320Mi"}},
        "feature_gate": {"scheduler_flag": False, "kubelet": False}}


def work(total):
    return {"unpack": total / 4, "compile": total / 2, "processes": total / 4, "total": total, "outside": total + 1}


# runc 1.0 to 1.2 s over both series: the noise is 0.2 s. gVisor is a second
# more, Kata two more, the sleeping pod five more
n, w = RULES["first_line"]["repeats"], RULES["work"]["rounds"]
times = {"part": "times", "rules": RULES, "node": node, "not_run": {},
         "first_line": {"not_run": {}, "values": series(
             {"runc": [1.0, 1.2], "gvisor": [2.0], "kata": [3.0], "runc-again": [1.1], "control": [6.1]}, n)},
         "work": {"not_run": {}, "values": series(
             {"runc": [work(10.0)], "gvisor": [work(14.0)], "kata": [work(20.0)], "runc-again": [work(10.4)],
              "control": [work(40.0)]}, w)}}

r = cost.read(copy.deepcopy(times))
line = r["first_line"]["keys"]["seconds"]
case("the noise of the time to first line is the gap between runc's values", line["threshold"] == 0.2)
case("gVisor beside runc has a difference and a ratio", line["gvisor"]["vs_runc"] == {"seen": True, "difference": 0.9, "ratio": 1.82})
case("Kata's time is its median and slowest, set beside nothing",
     line["kata"] == {"median": 3.0, "max": 3.0, "nested": True}
     and "vs_runc" not in r["work"]["keys"]["total"]["kata"])
case("every number of Kata's says it is nested", line["kata"]["nested"] is True and r["work"]["keys"]["total"]["kata"]["nested"] is True)
case("runc again is not set beside runc", "runc-again" not in line)
case("a good run passes every check", all(c["passed"] for c in r["checks"]))
case("the canary's word does not travel into the result", "canary_token" not in r["node"])

inside = copy.deepcopy(times)
inside["first_line"]["values"]["gvisor"] = [1.2] * n
got = cost.read(inside)["first_line"]["keys"]["seconds"]["gvisor"]["vs_runc"]
case("a difference inside the noise is none, with no number", got == {"seen": False, "text": "no difference seen"})

blind = copy.deepcopy(times)
blind["first_line"]["values"]["control"] = [1.2] * n
got = cost.read(blind)
case("a sleeping pod that reads no slower fails the run", passed(got, "time to first line") == [False])
case("and no runtime's number is taken from that measure", "gvisor" not in got["first_line"]["keys"]["seconds"])

short = copy.deepcopy(times)
short["first_line"]["values"]["gvisor"] = [2.0] * (n - 1)
got = cost.read(short)["first_line"]
case("a series with a repeat missing is not run", got["not_run"].get("gvisor") == "%d of %d repeats" % (n - 1, n))
case("and has no median", "gvisor" not in got["keys"]["seconds"])

absent = copy.deepcopy(times)
absent["not_run"] = {"kata": "no /dev/kvm here"}
for m in ("first_line", "work"):
    del absent[m]["values"]["kata"]
got = cost.read(absent)
case("Kata that did not run is said, and the others are read",
     got["first_line"]["not_run"] == {"kata": "no /dev/kvm here"} and "gvisor" in got["first_line"]["keys"]["seconds"])

for name, change in (("a record that does not say whether the node is nested fails", {"nested": None}),
                     ("swap that is on fails", {"swap_lines": 1})):
    other = copy.deepcopy(times)
    other["node"] = dict(node, **change)
    case(name, not all(c["passed"] for c in cost.read(other)["checks"]))

# runc 30 to 32 MiB a pod: the gap is 2. With no pods MemAvailable moved by 90
# MiB, 9 a pod, so the noise is 9. gVisor is 8 above the middle, Kata 100
m = RULES["memory"]["rounds"]


def mem(idle):
    return {"idle": idle, "used": idle + 5}


def filled(count, by="memory floor", refused="less than 1024 MiB of the node's memory was available"):
    return {"count": count, "by": by, "refused": refused}


memory = {"part": "memory", "rules": RULES, "node": node, "not_run": {},
          "memory": {"not_run": {}, "pods": 10, "empty": [{"idle": 90.0, "used": -90.0}] * m, "values": series(
              {"runc": [mem(30.0)], "gvisor": [mem(39.0)], "kata": [mem(131.0)], "runc-again": [mem(32.0)],
               "control": [mem(231.0)]}, m)},
          "capacity": {"not_run": {}, "values": {
              "runc": filled(150), "gvisor": filled(120), "kata": filled(40), "runc-again": filled(146),
              "control": filled(4, "scheduler", "0/1 nodes are available: 1 Insufficient memory.")}}}

capacity = {"part": "capacity", "rules": RULES, "node": node, "not_run": {}, "capacity": memory.pop("capacity")}
r = cost.read(copy.deepcopy(memory))
idle = r["memory"]["keys"]["idle"]
case("memory that moves by itself raises the noise", idle["threshold"] == 9.0)
case("gVisor inside that noise is no difference", idle["gvisor"]["vs_runc"]["seen"] is False)
case("Kata's memory has a ratio, and says nested", idle["kata"]["vs_runc"]["ratio"] == 4.23 and idle["kata"]["nested"] is True)
case("a good memory run passes every check", all(c["passed"] for c in r["checks"]))

r = cost.read(copy.deepcopy(capacity))
case("how many fit has the gap of the two runc counts as noise", r["capacity"]["threshold"] == 4)
case("and gVisor's count beside runc's", r["capacity"]["gvisor"]["vs_runc"] == {"seen": True, "difference": -28.0, "ratio": 0.81})
case("a good count passes every check", all(c["passed"] for c in r["checks"]))

full = copy.deepcopy(capacity)
for name in ("runc", "runc-again", "gvisor"):
    full["capacity"]["values"][name] = filled(200, "limit", "the limit of 200 pods was reached")
got = cost.read(full)["capacity"]
case("runc stopped by the stand's limit is at least that many, and no noise is taken from it",
     got["runc"] == "at least 200" and "threshold" not in got)
case("a runtime the limit stopped is at least that many and is not called the same",
     got["gvisor"]["text"] == "at least 200" and "vs_runc" not in got["gvisor"])
case("and one that stopped lower has no ratio to a count nobody knows", "vs_runc" not in got["kata"])

for name, change in (("a fifth-of-the-node pod that the stand's floor stopped is not the control",
                      filled(4)),
                     ("nor one the scheduler refused for something else",
                      filled(4, "scheduler", "0/1 nodes are available: 1 Insufficient cpu.")),
                     ("nor one that was given a node and did not come up",
                      filled(4, "pod", "0/1 nodes are available: 1 Insufficient memory.")),
                     ("nor more of them than a fifth allows",
                      filled(9, "scheduler", "0/1 nodes are available: 1 Insufficient memory."))):
    other = copy.deepcopy(capacity)
    other["capacity"]["values"]["control"] = change
    got = cost.read(other)
    case(name, passed(got, "how many fit") == [False] and "vs_runc" not in got["capacity"].get("gvisor", {}))

capped = copy.deepcopy(capacity)
capped["capacity"]["values"]["kata"] = filled(11, "scheduler", "0/1 nodes are available: 1 Insufficient cpu.")
got = cost.read(capped)["capacity"]["kata"]
case("Kata stopped by the CPU its RuntimeClass declares is said so, with no ratio to runc",
     got["text"] == "stopped by the scheduler on the declared overhead" and "vs_runc" not in got and got["nested"] is True)
capped["capacity"]["values"]["gvisor"] = dict(filled(151, "scheduler", "1 Insufficient cpu."),
                                              free={"cpu": 3.025, "memory": 15e9})
got = cost.read(capped)["capacity"]["gvisor"]
case("nor has gVisor when the scheduler stopped it, and what the declared overhead divides into stands beside",
     "vs_runc" not in got and got["declared"] == 302)

default = {"part": "capacity-default", "rules": RULES, "not_run": {},
           "node": dict(node, feature_gate={"scheduler_flag": None, "kubelet": True}),
           "capacity": {"not_run": {}, "values": {
               "kata": dict(filled(6, "scheduler", "1 Insufficient cpu."), free={"cpu": 3.025, "memory": 15e9}),
               "control": capacity["capacity"]["values"]["control"]}}}
got = cost.read(default)
case("under the default gates Kata's count is said, with what the declared overhead allows",
     got["capacity"]["kata"]["count"] == 6 and got["capacity"]["kata"]["declared"] == 12
     and got["capacity"]["kata"]["nested"] is True and all(c["passed"] for c in got["checks"]))
for name, part, gate in (("a part measured with the gate on fails", capacity, {"scheduler_flag": None, "kubelet": True}),
                         ("and the default part with the gate off", default, {"scheduler_flag": False, "kubelet": False})):
    other = copy.deepcopy(part)
    other["node"] = dict(node, feature_gate=gate)
    case(name, passed(cost.read(other), "the feature gate") == [False])

mem_raw = copy.deepcopy(memory)
case("memory stands beside what the RuntimeClass declares",
     cost.read(mem_raw)["memory"]["keys"]["idle"]["gvisor"]["declared_mib"] == 32.0)

gone = copy.deepcopy(memory)
del gone["memory"]["values"]["kata"]
gone["memory"]["not_run"] = {"kata": "0/1 nodes are available: 1 Insufficient cpu"}
gone["node"] = dict(node, kata={"status": "run", "reason": ""})
case("Kata installed and not measured in memory fails the run", passed(cost.read(gone), "memory per sandbox: Kata") == [False])
gone["node"] = dict(node, kata={"status": "not run", "reason": "no /dev/kvm here"})
case("Kata that was never installed does not", passed(cost.read(gone), "memory per sandbox: Kata") == [True])

light = copy.deepcopy(memory)
light["memory"]["values"]["control"] = [mem(100.0)] * m
case("a pod holding 200 MiB that reads under 150 more fails", passed(cost.read(light), "memory per sandbox: the pod") == [False])

# The reader as the stand calls it, a process of its own: loaded from here it
# would not find what scripts/ puts in the standard library's way
with open(os.path.join(ROOT, "tests", "e2e", "cost.sh"), encoding="utf-8") as f:
    call = [l.split() for l in f if "scripts/cost_read.py" in l and l.startswith("python3 ")]
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "raw.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(times, f)
    words = [sys.executable] + [path if w == '"$OUT/raw.json"' else w for w in call[0][1:]] if len(call) == 1 else ["false"]
    ran = subprocess.run(words, cwd=ROOT, capture_output=True, text=True)
    case("the reader, called as cost.sh calls it, reads and passes a good run",
         ran.returncode == 0 and os.path.exists(os.path.join(tmp, "result.json")))

# The stand: work that outlives its time is a reason, and never a round of
# numbers. No cluster is here: kubectl is made to time out, and the pods, the
# node's memory and the waits are given
def never_done(*argv, **kw):
    raise subprocess.TimeoutExpired("kubectl", kw.get("timeout", 0))


def dies(rules, name):
    raise RuntimeError("a thread that dies")


runner.kubectl = never_done
runner.clear = lambda: None
runner.start = lambda pod, timeout: (1.0, "")
runner.available_mib = lambda where: 1000.0
runner.time.sleep = lambda s: None
try:
    got, why = runner.work(RULES, "m0")
except subprocess.TimeoutExpired:
    got, why = "raised", ""
case("work that is not done in its time is a reason", got is None and "not done in" in why)
runner.work = dies
threading.excepthook = lambda args: None
got = runner.memory_round(RULES, "runc", "a-node")
case("a round in which a pod did not report gives no number", got[0] is None and "did not report" in got[2])

# The first round of memory is a warm-up: its numbers are in no value and no noise
rounds = []
runner.allocated = lambda: None
runner.note = lambda line: None
runner.memory_round = lambda rules, series, where: (rounds.append(series) or
                                                    ({"idle": float(len(rounds)), "used": 0.0}, (0, 0), ""))
got = runner.memory(RULES, ["runc"], "a-node")
case("the first round of memory is not counted",
     len(got["values"]["runc"]) == m and len(got["empty"]) == m and got["values"]["runc"][0]["idle"] > 1.0)

# The stand fills and changes its node: without a word that the machine is thrown
# away it does nothing
env = {k: v for k, v in os.environ.items() if k not in ("CI", "THROWAWAY")}
ran = subprocess.run(["bash", os.path.join(ROOT, "tests", "e2e", "cost.sh"), "capacity"],
                     env=dict(env, CLUSTER="no-such-cluster-of-cost-cases"), capture_output=True, text=True)
case("cost.sh refuses a machine nobody said is thrown away", ran.returncode == 2 and "THROWAWAY=1" in ran.stderr)

# The rules themselves
case("runc is in the rotation twice, first and again",
     RULES["rotation"][0] == "runc" and "runc-again" in RULES["rotation"]
     and RULES["classes"]["runc"] is None and RULES["classes"]["runc-again"] is None)
case("the gate that counts a RuntimeClass's overhead twice is off",
     RULES["feature_gates"] == {"InPlacePodLevelResourcesVerticalScaling": False})
case("the image of the cost mode is held by sha256", bool(re.search(r"@sha256:[0-9a-f]{64}$", RULES["image"])))

print("\n".join(bad) or "%d cases of the cost mode's reader, each with the answer it has to give" % count)
sys.exit(1 if bad else 0)
