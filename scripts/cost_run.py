#!/usr/bin/env python3
"""cost_run.py - the measures of ADR 8, taken on the cluster's one node.

    cost_run.py PART NODE OUT    PART is "times" (time to the first line, time of
                                 work), "memory" (memory per sandbox) or
                                 "capacity" (how many fit). Reads OUT/node.json,
                                 writes OUT/raw.json

The counts, limits and controls are runtimes/cost/rules.json and nothing else.
cost_read.py judges what this writes. Standard library only.
"""
import calendar
import json
import os
import re
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(ROOT, "runtimes", "cost", "rules.json")
NS = "cost"


def said(*argv, stdin=None, timeout=300):
    return subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)


def kubectl(*argv, stdin=None, timeout=300):
    return said("kubectl", "-n", NS, *argv, stdin=stdin, timeout=timeout)


def note(line):
    print(line, flush=True)


def manifest(rules, name, series, hold=0, cpu=None, request_bytes=None, sleep_first=0):
    """The pod of every measure. Series differ by RuntimeClass alone; anything
    else passed here is a control's."""
    box = {"name": "probe", "image": rules["image"], "imagePullPolicy": "IfNotPresent",
           "command": ["python3", "/cost/work.py", "idle"],
           "env": [{"name": "HOLD_MIB", "value": str(hold)}],
           "volumeMounts": [{"name": "code", "mountPath": "/cost", "readOnly": True},
                            {"name": "work", "mountPath": "/work"}]}
    if cpu:
        box["resources"] = {"limits": {"cpu": cpu}, "requests": {"cpu": cpu}}
    if request_bytes:
        box["resources"] = {"requests": {"memory": str(request_bytes)}}
    spec = {"restartPolicy": "Never", "automountServiceAccountToken": False, "enableServiceLinks": False,
            "terminationGracePeriodSeconds": 0, "containers": [box],
            "volumes": [{"name": "code", "configMap": {"name": "work"}}, {"name": "work", "emptyDir": {}}]}
    if rules["classes"][series]:
        spec["runtimeClassName"] = rules["classes"][series]
    if sleep_first:
        spec["initContainers"] = [{"name": "wait", "image": rules["image"], "command": ["sleep", str(sleep_first)]}]
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": NS}, "spec": spec}


def why_not(name):
    """The last warning the cluster has of a pod, without its ids."""
    r = kubectl("get", "events", "--field-selector", "involvedObject.name=%s,type=Warning" % name,
                "--sort-by=.lastTimestamp", "-o", "jsonpath={.items[*].message}")
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{20,}|[0-9a-f]{12,}", "<id>", r.stdout.strip())
    return text[-300:] or "no warning of it in the cluster"


def allocated():
    """The node's "Allocated resources", in the log: what the scheduler still has."""
    text = said("kubectl", "describe", "node").stdout
    note(text[text.find("Allocated resources"):].split("\nEvents:")[0])


def quantity(text):
    """A Kubernetes quantity as a number: cores for CPU, bytes for memory."""
    for suffix, factor in (("m", 0.001), ("Ki", 1024), ("Mi", 1024 ** 2), ("Gi", 1024 ** 3),
                           ("k", 1000), ("M", 1000 ** 2), ("G", 1000 ** 3)):
        if text.endswith(suffix):
            return float(text[:-len(suffix)]) * factor
    return float(text)


def free():
    """What the node can still be asked for, by the API's own requests and overheads."""
    node = json.loads(said("kubectl", "get", "node", "-o", "json").stdout)["items"][0]
    left = {k: quantity(node["status"]["allocatable"][k]) for k in ("cpu", "memory")}
    for pod in json.loads(said("kubectl", "get", "pod", "-A", "-o", "json").stdout)["items"]:
        if pod["status"].get("phase") in ("Succeeded", "Failed"):
            continue
        asked = [c.get("resources", {}).get("requests", {}) for c in pod["spec"]["containers"]]
        for requests in asked + [pod["spec"].get("overhead", {})]:
            for k in left:
                left[k] -= quantity(requests.get(k, "0"))
    return left


def refused_by(name):
    """"scheduler" when the pod was never given a node, else "pod"."""
    r = kubectl("get", "pod", name, "-o", "jsonpath={.status.conditions[?(@.type=='PodScheduled')].reason}")
    return "scheduler" if r.stdout.strip() == "Unschedulable" else "pod"


def stamp(text):
    """Seconds since the epoch of an RFC 3339 time with any number of digits."""
    m = re.match(r"(\d+-\d+-\d+T\d+:\d+:\d+)(\.\d+)?Z$", text)
    if not m:
        return None
    return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")) + float(m.group(2) or 0)


def start(pod, timeout):
    """(seconds to the pod's first line, "") or (None, why not). The line's time
    is containerd's own, in the node, which reads the same clock as this."""
    name = pod["metadata"]["name"]
    asked = time.time()
    r = kubectl("create", "-f", "-", stdin=json.dumps(pod))
    if r.returncode:
        return None, "refused at create: " + r.stderr.strip()[-300:]
    while time.time() < asked + timeout:
        for line in kubectl("logs", name, "-c", "probe", "--timestamps").stdout.splitlines():
            when, _, text = line.partition(" ")
            if text == "started" and stamp(when):
                return stamp(when) - asked, ""
        time.sleep(0.2)
    return None, why_not(name)


def clear():
    r = kubectl("delete", "pod", "--all", "--wait=true", timeout=900)
    if r.returncode:
        sys.exit("cannot delete the pods: " + r.stderr.strip()[-300:])


def available_mib(node):
    r = said("docker", "exec", node, "cat", "/proc/meminfo")
    return int(re.search(r"MemAvailable:\s+(\d+)", r.stdout).group(1)) / 1024


def work(rules, name):
    """The work once in a running pod: its phases, and the whole from outside."""
    w = rules["work"]
    t = time.monotonic()
    try:
        r = kubectl("exec", name, "-c", "probe", "--", "python3", "/cost/work.py", "work",
                    str(w["files"]), str(w["processes"]), timeout=w["timeout_s"])
    except subprocess.TimeoutExpired:
        return None, "the work was not done in %d s" % w["timeout_s"]
    outside = time.monotonic() - t
    if r.returncode:
        return None, "the work ended %d: %s" % (r.returncode, r.stderr.strip()[-300:])
    took = json.loads(r.stdout.strip().splitlines()[-1])
    took["total"] = sum(took.values())
    took["outside"] = outside
    return took, ""


# A series that once did not do its part is "not run" from there on, with the
# reason. The control is a series of its own, on runc, with its one thing put in.

def first_line(rules, have):
    r = rules["first_line"]
    values, gone = {s: [] for s in have + ["control"]}, {}
    for turn in range(r["warmup"] + r["repeats"]):
        for s in have + ["control"]:
            if s in gone:
                continue
            extra = {"sleep_first": r["control_sleep_s"]} if s == "control" else {}
            took, why = start(manifest(rules, "first", "runc" if s == "control" else s, **extra), r["timeout_s"])
            clear()
            if took is None:
                gone[s] = why
            elif turn >= r["warmup"]:
                values[s].append(took)
            note("first line %d %s %s" % (turn, s, "%.3f s" % took if took is not None else why))
    return {"values": values, "not_run": gone}


def works(rules, have):
    r = rules["work"]
    values, gone = {s: [] for s in have + ["control"]}, {}
    for turn in range(r["rounds"]):
        for s in have + ["control"]:
            if s in gone:
                continue
            extra = {"cpu": r["control_cpu"]} if s == "control" else {}
            took, why = start(manifest(rules, "work", "runc" if s == "control" else s, **extra),
                              rules["first_line"]["timeout_s"])
            got = None
            if took is not None:
                got, why = work(rules, "work")
            clear()
            if got is None:
                gone[s] = why
            else:
                values[s].append(got)
            note("work %d %s %s" % (turn, s, json.dumps(got) if got else why))
    return {"values": values, "not_run": gone}


def memory_round(rules, series, node):
    """One round: ({"idle", "used"} per pod in MiB, the two waits), or the reason."""
    r = rules["memory"]
    clear()
    time.sleep(r["before_s"])
    before, t0 = available_mib(node), time.monotonic()
    names = ["m%d" % i for i in range(r["pods"])]
    for name in names:
        extra = {"hold": r["control_hold_mib"]} if series == "control" else {}
        took, why = start(manifest(rules, name, "runc" if series == "control" else series, **extra),
                          rules["first_line"]["timeout_s"])
        if took is None:
            return None, None, why
    time.sleep(r["settle_s"])
    idle, t1 = available_mib(node), time.monotonic()
    done, failed = [], []

    def one(name):
        got, why = work(rules, name)
        (done if got else failed).append(got or why)

    threads = [threading.Thread(target=one, args=(n,)) for n in names]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # A thread that died of anything said nothing: only a pod that answered counts
    if len(done) != len(names):
        return None, None, failed[0] if failed else "the work of %d of %d pods did not report" % (len(names) - len(done), len(names))
    time.sleep(r["settle_s"])
    used, t2 = available_mib(node), time.monotonic()
    return {"idle": (before - idle) / r["pods"], "used": (before - used) / r["pods"]}, (t1 - t0, t2 - t1), ""


def memory(rules, have, node):
    r = rules["memory"]
    values, gone, empty = {s: [] for s in have + ["control"]}, {}, []
    waits = (r["settle_s"], r["settle_s"])
    # The first round of each is not counted, as with the first line: what was
    # installed just before still moves the node's memory
    for turn in range(r["warmup"] + r["rounds"]):
        for s in have + ["control"]:
            if s in gone:
                continue
            got, took, why = memory_round(rules, s, node)
            if got is None:
                gone[s] = why
                allocated()
            else:
                if turn >= r["warmup"]:
                    values[s].append(got)
                if s == "runc":
                    waits = took
            note("memory %d %s %s" % (turn, s, json.dumps(got) if got else why))
        # The same waits with no pods: how far MemAvailable goes by itself
        clear()
        time.sleep(r["before_s"])
        before = available_mib(node)
        time.sleep(waits[0])
        idle = available_mib(node)
        time.sleep(waits[1])
        moved = {"idle": before - idle, "used": before - available_mib(node)}
        if turn >= r["warmup"]:
            empty.append(moved)
        note("memory %d no pods %s" % (turn, json.dumps(moved)))
    clear()
    return {"values": values, "not_run": gone, "empty": empty, "pods": r["pods"]}


def fill(rules, series, node, request_bytes=None):
    """Idle pods one at a time until one does not print, or a limit."""
    r = rules["capacity"]
    clear()
    time.sleep(rules["memory"]["before_s"])
    count, by, refused = 0, "limit", "the limit of %d pods was reached" % r["max_pods"]
    left = free()
    while count < r["max_pods"]:
        if available_mib(node) < r["floor_mib"]:
            by, refused = "memory floor", "less than %d MiB of the node's memory was available" % r["floor_mib"]
            break
        took, why = start(manifest(rules, "c%d" % count, series, request_bytes=request_bytes), r["timeout_s"])
        if took is None:
            by, refused = refused_by("c%d" % count), why
            allocated()
            break
        count += 1
    note("capacity %s %d, then: %s" % (series, count, refused))
    clear()
    return {"count": count, "by": by, "refused": refused, "free": left}


def capacity(rules, have, node):
    values, gone = {}, {}
    for s in have:
        got = fill(rules, s, node)
        if got["count"]:
            values[s] = got
        else:
            gone[s] = got["refused"]
    r = said("kubectl", "get", "node", "-o", "jsonpath={.items[0].status.allocatable.memory}").stdout.strip()
    if not r.endswith("Ki"):
        sys.exit("the node's allocatable memory is not in Ki: " + r)
    share = int(r[:-2]) * 1024 // rules["capacity"]["control_fraction"]
    values["control"] = fill(rules, "runc", node, request_bytes=share)
    return {"values": values, "not_run": gone}


def main(argv):
    if len(argv) != 3 or argv[0] not in ("times", "memory", "capacity", "capacity-default"):
        print(__doc__, file=sys.stderr)
        return 2
    part, node, out = argv
    with open(RULES, encoding="utf-8") as f:
        rules = json.load(f)
    with open(os.path.join(out, "node.json"), encoding="utf-8") as f:
        facts = json.load(f)
    have, gone = [], {}
    for s in ["kata"] if part == "capacity-default" else rules["rotation"]:
        if s == "kata" and facts["kata"]["status"] != "run":
            gone[s] = facts["kata"]["reason"]
        else:
            have.append(s)
    said("kubectl", "delete", "namespace", NS, "--ignore-not-found", "--wait=true")
    if said("kubectl", "create", "namespace", NS).returncode:
        sys.exit("cannot make the namespace")
    code = os.path.join(ROOT, "runtimes", "cost", "work.py")
    if kubectl("create", "configmap", "work", "--from-file=work.py=" + code).returncode:
        sys.exit("cannot make the ConfigMap")

    raw = {"part": part, "rules": rules, "node": facts, "not_run": gone}

    def keep(name, value):
        raw[name] = value
        with open(os.path.join(out, "raw.json"), "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=1)

    allocated()
    if part == "times":
        keep("first_line", first_line(rules, have))
        keep("work", works(rules, have))
    elif part == "memory":
        keep("memory", memory(rules, have, node))
    else:
        keep("capacity", capacity(rules, have, node))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
