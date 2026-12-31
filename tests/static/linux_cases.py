#!/usr/bin/env python3
"""The Linux night leg (ADR 7), each of its rules shown broken and kept: the
gates, the queue, the picking, what comes off a guest's disk, the record, the
units, the installer, the push and the check on arrival. run.sh and install.sh
are run for real, on a copy of what they need, with stand-ins for qemu,
the namespaces, nft, systemctl, ssh and the ear on the loopback; no guest starts
and nothing is downloaded. A guest for real is .github/workflows/linux-night.yml's to show."""
import importlib.util
import io
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LINUX = os.path.join(ROOT, "local", "linux")
failures = []


def fail(text):
    failures.append(text)


def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def code(text):
    return re.sub(r"(?m)^\s*#.*$", "", text)


night = load("night", "local", "linux", "night.py")
arrived = load("arrived", "local", "arrived.py")
numbers = load("asb_numbers", "scripts", "numbers.py")
base = tempfile.mkdtemp(prefix="linux-cases-")


def write(path, text, mode=0o600):
    path = os.path.join(base, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


# --- the gates ---------------------------------------------------------------
OPEN = {"GATE_NOW": "0500", "GATE_POWER": "ac", "GATE_GUESTS": "", "GATE_DISK_GIB": "500", "GATE_MEM_GIB": "60",
        "GATE_KVM": "yes", "GATE_WALL": "yes", "GATE_NET": "up", "GUEST_DISK_GIB": "200", "GUEST_MEM_GIB": "40"}


def expect(name, shut, said="", minutes="180", drop=(), **change):
    env = {"PATH": os.environ["PATH"], "HOME": base, **OPEN, **change}
    for k in drop:
        env.pop(k)
    done = subprocess.run(["sh", os.path.join(LINUX, "gates.sh"), minutes], env=env, capture_output=True, text=True)
    text = done.stdout.strip()
    if done.returncode != (1 if shut else 0) or said not in text or bool(text) != shut:
        fail("gates, %s: exit %s %r, wanted %s %r" % (name, done.returncode, text, "shut" if shut else "open", said))


expect("everything open", False)
expect("a minute before the window", True, "outside the window", GATE_NOW="0459")
expect("the end is not in it", True, "outside the window", GATE_NOW="1100", minutes="0")
expect("the afternoon", True, "outside the window", GATE_NOW="1530")
expect("no clock", True, "cannot be read", GATE_NOW="soon")
expect("a unit that ends with the window", False, GATE_NOW="0800")
expect("a unit that would not", True, "are left of the window", GATE_NOW="0801")
expect("the afternoon, any hour", False, GATE_NOW="1530", ANY_HOUR="1")
expect("the afternoon, any hour said no", True, "outside the window", GATE_NOW="1530", ANY_HOUR="0")
expect("a setting that is neither", True, "neither 0 nor 1", ANY_HOUR="yes")
expect("any hour, a unit that ends with its start", False, GATE_NOW="1530", ANY_HOUR="1", RUN_LEFT="180")
expect("any hour, a unit that would not", True, "179 are left", GATE_NOW="1530", ANY_HOUR="1", RUN_LEFT="179")
expect("any hour, on battery", True, "mains power", GATE_NOW="1530", ANY_HOUR="1", GATE_POWER="battery")
expect("the night, whatever its start has left", False, RUN_LEFT="0")
expect("battery", True, "mains power", GATE_POWER="battery")
expect("another guest", True, "another guest", GATE_GUESTS="qemu-system-x86")
expect("a disk the guest could fill", True, "GiB of disk", GATE_DISK_GIB="209")
expect("just enough disk", False, GATE_DISK_GIB="210")
expect("no reading of the disk", True, "GiB of disk", GATE_DISK_GIB="0")
expect("memory in use", True, "GiB of memory", GATE_MEM_GIB="43")
expect("just enough memory", False, GATE_MEM_GIB="44")
expect("no KVM", True, "/dev/kvm", GATE_KVM="no")
expect("no wall", True, "cannot raise the wall", GATE_WALL="no")
expect("no network", True, "no network", GATE_NET="down")
# The two facts read from the kernel's own files, from copies of such files.
SUPPLIES = {
    "a desk machine": ({}, "ac"),
    "plugged in": ({"AC": ("Mains", {"online": "1"}), "BAT0": ("Battery", {})}, "ac"),
    "unplugged": ({"AC": ("Mains", {"online": "0"}), "BAT0": ("Battery", {})}, "battery"),
    "charged over USB": ({"BAT0": ("Battery", {}), "ucsi": ("USB", {"online": "1"})}, "ac"),
    "a mouse's battery only": ({"hid": ("Battery", {"scope": "Device"})}, "ac"),
}
for i, (name, (supplies, wanted)) in enumerate(SUPPLIES.items()):
    os.makedirs(os.path.join(base, "power%d" % i))
    for s, (kind, files) in supplies.items():
        for f, text in {"type": kind, **files}.items():
            write("power%d/%s/%s" % (i, s, f), text + "\n")
    expect(name, wanted != "ac", "mains power" if wanted != "ac" else "", drop=["GATE_POWER"],
           GATE_POWER_DIR=os.path.join(base, "power%d" % i))
for i, (comm, shut) in enumerate((("bash", False), ("qemu-system-x86", True), ("VirtualBoxVM", True))):
    write("proc%d/41/comm" % i, comm + "\n")
    expect("a process named " + comm, shut, "another guest" if shut else "", drop=["GATE_GUESTS"],
           GATE_PROC=os.path.join(base, "proc%d" % i))

# --- the queue ---------------------------------------------------------------
GOOD = "sandbox\tqwen3-8b\tone-gpu-agent-evals\t180"
if night.rules(night.QUEUE):
    fail("queue.tsv breaks its own rules: %s" % night.rules(night.QUEUE))
for name, rows, word in (
    ("a good line", GOOD, None),
    ("the flagship's boundary", GOOD.replace("sandbox", "flagship"), "not a boundary this leg takes"),
    ("the same unit twice", GOOD + "\n" + GOOD, "twice"),
    ("a larger model in front of Cypress Cloud", "cypress\tqwen3-8b\tone-gpu-agent-evals\t180", "takes no model from"),
    ("a lock of no release", GOOD.replace("one-gpu-agent-evals", "models-local"), "takes no model from"),
    ("a stand-in with a lock", "sandbox\tstandins\tflagship\t90", "a unit without a model"),
    ("a model for the runtimes", "runtimes\tqwen3-8b\tnone\t60", "a unit without a model"),
    ("a runtimes line on an image of its own", "runtimes\tubuntu-22.04\tnone\t60", None),
    ("a runtimes line on an image the leg does not know", "runtimes\tubuntu-20.04\tnone\t60", "a unit without a model"),
    ("a model on a sandbox line named for an image", "sandbox\tubuntu-22.04\tnone\t60", "takes no model from"),
    ("a variant on an image", "runtimes\tubuntu-24.04-with-hostusers\tnone\t75", None),
    ("the seccomp variant on the Rocky image", "runtimes\trocky-9-with-seccomp\tnone\t90", None),
    ("a variant that is not one", "runtimes\tubuntu-24.04-with-everything\tnone\t75", "a unit without a model"),
    ("a variant with no image named", "runtimes\tnone-with-hostusers\tnone\t75", "a unit without a model"),
    ("an image that is no image of a variant", "runtimes\tubuntu-20.04-with-kata-clh\tnone\t75", "a unit without a model"),
    ("an image named alone, which is the usual line twice", "runtimes\tubuntu-24.04\tnone\t60", "a unit without a model"),
    ("a word a shell would read", "sandbox\tqwen3;id\tflagship\t60", "not a plain word"),
    ("no limit", GOOD.replace("180", "0"), "limit"),
    ("a limit longer than the window", GOOD.replace("180", "361"), "limit"),
    ("a field short", "sandbox\tqwen3-8b\tflagship", "fields"),
    ("nothing at all", "", "no unit"),
    ("a part of the cost mode", "cost\tcapacity-default\tnone\t60", None),
    ("a part the cost mode does not have", "cost\tbill\tnone\t60", "a unit of the cost mode"),
    ("a part of the cost mode with a lock", "cost\tmemory\tflagship\t60", "a unit of the cost mode"),
):
    bad = night.rules(write("queue.tsv", "# header\n" + rows + "\n"))
    if (word is None and bad) or (word and not any(word in b for b in bad)):
        fail("queue, %s: %s" % (name, bad or "was taken"))
SHA, REVISION = "a" * 64, "b" * 40
URL = "https://huggingface.co/o/r/resolve/%s/m.gguf" % REVISION
queue = write("queue.tsv", GOOD + "\n")
for name, held, word in (
    ("a good line", {"qwen3-8b": [URL, SHA, "Apache-2.0"]}, None),
    ("a model the lock does not hold", {}, "not a model an agent can ask"),
    ("a branch", {"qwen3-8b": [URL.replace(REVISION, "main"), SHA, "Apache-2.0"]}, "at a commit"),
    ("a short sha256", {"qwen3-8b": [URL, SHA[:40], "Apache-2.0"]}, "at a commit with its sha256"),
    ("another licence", {"qwen3-8b": [URL, SHA, "Llama-3.1"]}, "is under Llama-3.1"),
    ("a lock that cannot be read", None, "could not be read"),
):
    bad = night.against_locks(queue, read=lambda lock, held=held: held)
    if (word is None and bad) or (word and not any(word in b for b in bad)):
        fail("queue against its lock, %s: %s" % (name, bad or "was taken"))
bad = night.against_locks(write("queue.tsv", "sandbox\tnomic-embed-text-v1.5\tflagship\t60\n"),
                          read=lambda lock: {"nomic-embed-text-v1.5": [URL, SHA, "Apache-2.0"]})
if not bad:
    fail("queue: a model that only embeds was taken for one an agent can ask")

# --- the cost mode's units (ADR 8) -------------------------------------------
# how many fit is counted in a guest of the size the mode's rules give, everything else in the owner's
FIT = json.loads(read("runtimes", "cost", "rules.json"))["capacity"]
SIZE = (FIT["guest_cpus"], FIT["guest_mem_gib"])
for unit, size in ((("cost", "capacity"), SIZE), (("cost", "capacity-default"), SIZE), (("cost", "times"), None),
                   (("cost", "memory"), None), (("sandbox", "standins"), None)):
    if night.size_of(*unit) != size:
        fail("cost: the guest of %s has the size %r, wanted %r" % (unit, night.size_of(*unit), size))
if night.image_of("cost", "memory") != night.DEFAULT_IMAGE or night.variant_of("cost", "capacity-default") != "none":
    fail("cost: a part is read as an image or a variant")
if "case \"$PART\" in %s)" % " | ".join(night.COST_PARTS) not in read("tests", "e2e", "cost.sh"):
    fail("cost: the parts the queue may name are not the ones cost.sh takes")
# what a guest runs for one: the mode's own cluster, gVisor, and cost.sh told that the machine is thrown away
stand = re.search(r"(?ms)^cost_of_isolation\(\) \{.*?^\}\n", read("local", "linux", "guest.sh"))
ran = stand and subprocess.run(["bash", "-c", 'MODEL=memory; step() { shift; printf "%%s\\n" "$*"; }\n%s\ncost_of_isolation' % stand.group(0)],
                               capture_output=True, text=True).stdout.splitlines()
if ran != ["./tests/e2e/cost-cluster.sh memory", "bash -c cd .cache/sources/sandbox/src && ./scripts/install-gvisor.sh",
           "env THROWAWAY=1 ./tests/e2e/cost.sh memory"] or '"cost "*) cost_of_isolation ;;' not in read("local", "linux", "guest.sh"):
    fail("guest.sh: a cost unit runs %r" % ran)

# night-wall.sh asks whether a command was started from what the wall printed, taken first: through a
# pipe into grep -q under pipefail, a wall that let it start and then failed would read as "nothing started"
nw = read("tests", "e2e", "night-wall.sh")
if re.search(r"behind[^\n]*\|(?!\|)\s*grep", nw):
    fail("night-wall.sh: whether the command was started is read through a pipe into grep")
if 'said="$(behind' not in nw:
    fail("night-wall.sh: what the wall printed is not taken before it is searched")

# --- which unit is next ------------------------------------------------------
records, tries = os.path.join(base, "records"), os.path.join(base, "tries")
os.makedirs(records)
queue = write("queue.tsv", "sandbox\tstandins\tnone\t90\n" + GOOD + "\n")


def picked(wanted, why):
    got = night.pick(queue, records, tries)
    if got != wanted:
        fail("next, %s: %r, wanted %r" % (why, got, wanted))


def done(number, model, missing=(), n=1, release=None):
    write("records/run-%d.json" % number, json.dumps({"missing": list(missing), "made": {
        "try": n, "unit": {"boundary": "sandbox", "model": model, "lock": "none", "release": release or night.pinned("sandbox")}}}))


picked("run sandbox standins none 90 1", "no record yet")
night.one_more(tries, "sandbox", "standins")
picked("run sandbox standins none 90 2", "one start behind it")
done(1, "standins", release="v0.0.1")
picked("run sandbox standins none 90 2", "a record at a release that is not the pinned one")
done(2, "standins", missing=["sandbox/deaf"], n=2)
picked("run sandbox standins none 90 2", "a record with a leg missing before the last try")
done(3, "standins", missing=["sandbox/deaf"], n=3)
picked("run sandbox qwen3-8b one-gpu-agent-evals 180 1", "the last try's record, a leg missing in it")
done(4, "qwen3-8b")
picked("empty", "every unit recorded")
os.environ["ROUNDS"] = "2"
picked("run sandbox standins none 90 2", "two rounds, one record each")
done(6, "standins")
picked("run sandbox qwen3-8b one-gpu-agent-evals 180 1", "two rounds, the first line has its second")
done(7, "qwen3-8b")
picked("empty", "two rounds, two records each")
os.environ["ROUNDS"] = "4"
done(8, "standins")
picked("run sandbox qwen3-8b one-gpu-agent-evals 180 1", "a line that is a record behind")
# three finished records are all a line gets, whatever ROUNDS says
os.environ["ROUNDS"] = "9"
done(60, "qwen3-8b")
done(61, "standins")
done(62, "qwen3-8b")
done(63, "standins")
picked("empty", "nine rounds asked for, three records each and the line not run again")
for number in (60, 61, 62, 63):
    os.remove(os.path.join(records, "run-%d.json" % number))
for word in ("0", "10", "two"):
    os.environ["ROUNDS"] = word
    if not night.pick(queue, records, tries).startswith("bad ROUNDS"):
        fail("next: %r rounds were taken" % word)
del os.environ["ROUNDS"]
write("records/run-5.json", "not json")
picked("empty", "a file that is no record")
# three finished records are all a variant line gets, and a line that has them does not go again, whatever ROUNDS is
variant_queue = write("queue.tsv", "runtimes\tubuntu-24.04-with-hostusers\tnone\t75\nruntimes\tubuntu-24.04-with-gvisor-kvm\tnone\t75\n")
vrel = night.pinned("runtimes")


def variant_done(number, model):
    write("records/run-%d.json" % number, json.dumps({"missing": [], "made": {"try": 1, "unit": {"boundary": "runtimes", "model": model, "lock": "none", "release": vrel}},
          "runtimes": {"node": {"tls": {"loaded_by": "already loaded"}}, "runs": {"runc-default": {"attacks": {"ktls_ulp": {"held": True}}}}}}))


for name in os.listdir(records):
    os.remove(os.path.join(records, name))
for number in (70, 71, 72):
    variant_done(number, "ubuntu-24.04-with-hostusers")
variant_done(73, "ubuntu-24.04-with-gvisor-kvm")
for rounds in ("3", "9"):
    os.environ["ROUNDS"] = rounds
    got = night.pick(variant_queue, records, tries)
    if got != "run runtimes ubuntu-24.04-with-gvisor-kvm none 75 1":
        fail("next, ROUNDS=%s: a line with three records went again, or the one with one was passed over: %r" % (rounds, got))
for number in (74, 75):
    variant_done(number, "ubuntu-24.04-with-gvisor-kvm")
if night.pick(variant_queue, records, tries) != "empty":
    fail("next: a variant line with three records goes again at ROUNDS=9")
del os.environ["ROUNDS"]
for name in os.listdir(records):
    os.remove(os.path.join(records, name))
# a variant that a finished record at the pinned release says was not run closes its line: the stand could not make it, and an hour of a guest does not change that
def variant_said(number, model, status, release=None):
    write("records/run-%d.json" % number, json.dumps({"missing": [], "made": {"try": 1, "unit": {"boundary": "runtimes", "model": model, "lock": "none", "release": release or vrel}},
          "runtimes": {"node": {"tls": {"loaded_by": "already loaded"}}, "variant": {"name": "x", "status": status},
                       "runs": {"runc-default": {"attacks": {"ktls_ulp": {"held": True}}}}}}))


variant_said(80, "ubuntu-24.04-with-hostusers", "not run")
for rounds in ("1", "3"):
    os.environ["ROUNDS"] = rounds
    got = night.pick(variant_queue, records, tries)
    if got != "run runtimes ubuntu-24.04-with-gvisor-kvm none 75 1":
        fail("next, ROUNDS=%s: a variant line a finished record says was not run was picked again, or the next line was passed over: %r" % (rounds, got))
variant_said(81, "ubuntu-24.04-with-gvisor-kvm", "run")
os.environ["ROUNDS"] = "3"
if night.pick(variant_queue, records, tries) != "run runtimes ubuntu-24.04-with-gvisor-kvm none 75 1":
    fail("next: a variant line whose record says it ran was closed like one that was not run")
variant_said(82, "ubuntu-24.04-with-gvisor-kvm", "not run")
if night.pick(variant_queue, records, tries) != "empty":
    fail("next: two variant lines that were not run are picked again")
for name in os.listdir(records):
    os.remove(os.path.join(records, name))
variant_said(83, "ubuntu-24.04-with-hostusers", "not run", release="v0.0.0-an-older-release")
if not night.pick(variant_queue, records, tries).startswith("run runtimes ubuntu-24.04-with-hostusers"):
    fail("next: a not run at another release closed the line at this one")
del os.environ["ROUNDS"]
for name in os.listdir(records):
    os.remove(os.path.join(records, name))
# the runtime leg, once its probe has grown: a record of the older probe does not count
queue = write("queue.tsv", "runtimes\tnone\tnone\t60\n")
for name in os.listdir(records):
    os.remove(os.path.join(records, name))
night_release = night.pinned("runtimes")


def runtimes_done(number, attacks):
    write("records/run-%d.json" % number, json.dumps({"missing": [], "made": {
        "try": 1, "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}},
        "runtimes": {"node": {"tls": {"loaded_by": "the pod with no walls"}}, "runs": {"runc-default": {"attacks": {a: {"held": True} for a in attacks}}}}}))


runtimes_done(20, ["io_uring", "kcore"])
picked("run runtimes none none 60 1", "a runtime record of the probe before ktls_ulp")
write("records/run-22.json", json.dumps({"missing": ["runtimes"], "made": {"try": 3, "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}}}))
picked("empty", "a runtime record of the last try that names what is missing")
os.remove(os.path.join(records, "run-22.json"))
write("records/run-24.json", json.dumps({"missing": [], "made": {"try": 3, "unanswered": ["ktls_ulp"], "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}}}))
picked("empty", "a runtime record of the last try that says what it lacks")
os.remove(os.path.join(records, "run-24.json"))
write("records/run-23.json", json.dumps({"missing": [], "runtimes": [1], "made": {"try": 1, "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}}}))
picked("run runtimes none none 60 1", "a record whose runtime result is not one, and the queue goes on")
os.remove(os.path.join(records, "run-23.json"))
# a pod that is not a dict, and a pod whose attacks are not a dict, answer nothing and stop nothing
for shape in ({"runtimes": [1]}, {"runtimes": {"node": {"tls": {}}, "runs": {"runc-default": 5}}}, {"runtimes": {"node": {"tls": {}}, "runs": {"runc-default": {"attacks": [1]}}}}):
    try:
        said = night.answers(shape, "ktls_ulp")
    except Exception as e:
        fail("answers, a runtime result of the shape %s raised %r" % (json.dumps(shape), e))
    else:
        if said is not False:
            fail("answers, a runtime result of the shape %s answered %r" % (json.dumps(shape), said))
for shape in ({"node": {"tls": {}}, "runs": {"runc-default": 5}}, {"node": {"tls": {}}, "runs": {"runc-default": {"attacks": [1]}}}):
    write("records/run-23.json", json.dumps({"missing": [], "runtimes": shape, "made": {"try": 1, "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}}}))
    try:
        picked("run runtimes none none 60 1", "a record whose pods are not runtime results %s, and the queue goes on" % json.dumps(shape))
    except Exception as e:
        fail("next, a record whose pods are not runtime results (%s) stopped the queue: %r" % (json.dumps(shape), e))
os.remove(os.path.join(records, "run-23.json"))
runtimes_done(21, ["io_uring", "ktls_ulp"])
picked("empty", "a runtime record that has ktls_ulp and what the node had loaded")
# an answer to ktls_ulp written without the node's state says nothing of the pod's walls, and the line runs again
write("records/run-21.json", json.dumps({"missing": [], "made": {"try": 1, "unit": {"boundary": "runtimes", "model": "none", "lock": "none", "release": night_release}},
                                         "runtimes": {"node": {}, "runs": {"runc-default": {"attacks": {"ktls_ulp": {"held": True}}}}}}))
picked("run runtimes none none 60 1", "a runtime record with an answer to ktls_ulp and no state of the node's tls")
runtimes_done(21, ["io_uring", "ktls_ulp"])
# the logs of a unit stay while they can still explain a record
pushed = os.path.join(base, "pushed")
os.makedirs(pushed)
for number, failed, missing, sent in ((20260101000001, 0, [], False), (20260101000002, 1, [], True), (20260101000003, 0, ["sandbox/deaf"], True),
                                      (20260101000004, 0, [], True)):
    write("records/run-%d.json" % number, json.dumps({"checks_failed": failed, "missing": missing}))
    if sent:
        write("pushed/run-%d.json" % number, "")
for number, wanted, why in ((20260101000001, "keep", "a record not pushed"), (20260101000002, "keep", "a pushed record with a failed check"),
                            (20260101000003, "keep", "a pushed record with a leg that did not report"), (20260101000004, "free", "a pushed record that was clean"),
                            (20260101000005, "free", "a unit that made no record"), ("not-an-id", "keep", "a name that is not a unit's")):
    got = night.logs_owed(records, pushed, str(number))
    if got != wanted:
        fail("logs, %s: %r, wanted %r" % (why, got, wanted))
# run.sh's own prune_logs, taken out of it and run: it must keep an owed log beyond KEEP_LOGS, and let the oldest go past HARD_LOGS
pruner = re.search(r"(?ms)^prune_logs\(\) \{.*?^\}\n", read("local", "linux", "run.sh"))
if not pruner:
    fail("run.sh: prune_logs was not found")
else:
    def pruned(name, units, keep, hard):
        work = os.path.join(base, "prune-" + name)
        for unit, sent in units:
            os.makedirs(os.path.join(work, "logs", unit))
            write("prune-%s/records/run-%s.json" % (name, unit), json.dumps({"checks_failed": 0, "missing": []}))
            if sent:
                write("prune-%s/pushed/run-%s.json" % (name, unit), "")
        os.makedirs(os.path.join(work, "pushed"), exist_ok=True)
        script = "WORK=%s\nRECORDS=%s/records\nKEEP_LOGS=%d\nHARD_LOGS=%d\nnight() { python3 -I %s \"$@\"; }\n%s\nprune_logs\n" % (
            work, work, keep, hard, os.path.join(LINUX, "night.py"), pruner.group(0))
        subprocess.run(["bash", "-c", script], check=True, capture_output=True)
        return sorted(os.listdir(os.path.join(work, "logs")))
    ids = ["2026010100000%d" % i for i in range(1, 6)]
    # the oldest is not pushed, the others are: with room for two, the oldest stays and the three clean ones before the newest go
    got = pruned("owed", [(ids[0], False)] + [(i, True) for i in ids[1:]], 2, 60)
    if got != [ids[0], ids[4]]:
        fail("prune_logs, an old log still owed beyond KEEP_LOGS: kept %r" % got)
    # nothing is owed more than HARD_LOGS units back: with a ceiling of 3, the oldest owed one goes too
    got = pruned("hard", [(i, False) for i in ids], 2, 3)
    if got != ids[2:]:
        fail("prune_logs, logs owed beyond HARD_LOGS: kept %r" % got)
# a runtime result with no answer to the newest attack is a leg that did not report, and is bounded by the tries
made_by = night.make


def whole_runtimes(attacks):
    return lambda *a, **k: {"missing": [], "run": {"id": 20260102000000}, "checks_failed": 0, "made": {},
                            "runtimes": {"node": {"tls": {}}, "runs": {"runc-default": {"attacks": {x: {"held": True} for x in attacks}}}}}


for tries_made, attacks, wanted in ((1, ["io_uring"], "unfinished"), (3, ["io_uring"], "finished"), (1, ["io_uring", "ktls_ulp"], "finished")):
    night.make = whole_runtimes(attacks)
    said = night.record("none", os.path.join(base, "made-records"), tries, "runtimes", "none", "none", env={"UNIT_TRY": str(tries_made)})
    if not said.startswith(wanted):
        fail("record, a runtime result with %s at try %d: %r, wanted %s" % (attacks, tries_made, said, wanted))
    if tries_made == 3 and json.load(open(os.path.join(base, "made-records", "run-20260102000000.json")))["made"].get("unanswered") != ["ktls_ulp"]:
        fail("record, the runtime record of the last try does not say what it lacks")
    if tries_made == 3 and json.load(open(os.path.join(base, "made-records", "run-20260102000000.json")))["missing"] != []:
        fail("record, a runtime record of the last try names a leg as missing that was there")
night.make = made_by
write("records/run-20260101000006.json", "not json")
if night.logs_owed(records, pushed, "20260101000006") != "keep":
    fail("logs, a record that cannot be read: they were let go")
queue = write("queue.tsv", GOOD.replace("sandbox", "flagship") + "\n")
if not night.pick(queue, records, tries).startswith("bad "):
    fail("next: a queue that breaks its rules was read")

# --- what comes off a guest's disk -------------------------------------------
disk, out = os.path.join(base, "results.img"), os.path.join(base, "unpacked")
with tarfile.open(disk, "w") as tar:
    def member(name, data=b"x", **kind):
        m = tarfile.TarInfo(name)
        m.size = len(data) if not kind else 0
        for k, v in kind.items():
            setattr(m, k, v)
        tar.addfile(m, io.BytesIO(data) if not kind else None)
    member("./facts.json", b"{}")
    member("./out/sandbox/deaf/leg.json", b"{}")
    member("../above", b"no")
    member(os.path.join(base, "absolute"), b"no")
    member("./out/.hidden", b"no")
    member("./link", type=tarfile.SYMTYPE, linkname="/etc/passwd")
    member("./device", type=tarfile.CHRTYPE)
with open(disk, "ab") as f:
    f.write(b"\0" * 65536)
stderr, sys.stderr = sys.stderr, io.StringIO()
count = night.unpack(disk, out)
empty = night.unpack(write("empty.img", "\0" * 4096), os.path.join(base, "unpacked-empty"))
night.UNPACK_BYTES, whole = 3, night.UNPACK_BYTES
small = night.unpack(disk, os.path.join(base, "unpacked-small"))
night.UNPACK_BYTES, sys.stderr = whole, stderr
many = os.path.join(base, "many.img")
with tarfile.open(many, "w") as tar:
    for i in range(40):
        member("./link%d" % i, type=tarfile.SYMTYPE, linkname="/etc/passwd")
night.UNPACK_FILES, whole = 10, night.UNPACK_FILES
stderr, sys.stderr = sys.stderr, io.StringIO()
night.unpack(many, os.path.join(base, "unpacked-many"))
words, sys.stderr, night.UNPACK_FILES = sys.stderr.getvalue().count("\n"), stderr, whole
if words > 11:
    fail("a disk with forty links was read to its end, %d lines said of it" % words)


def off(name, *parts):
    """What unpack takes from a disk made of these bytes: {name: size}, and what it said."""
    where = os.path.join(base, "off-" + name)
    with open(where + ".img", "wb") as f:
        f.write(b"".join(parts) + b"\0" * 10240)
    stderr, sys.stderr = sys.stderr, io.StringIO()
    try:
        n = night.unpack(where + ".img", where)
        return n, {f: os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(where) for f in fs}, sys.stderr.getvalue()
    except Exception as e:
        return -1, {}, "%s came out of unpack" % type(e).__name__
    finally:
        sys.stderr = stderr


def header(name, size, kind=tarfile.REGTYPE, field=None, at=None):
    """One header, with a size no program would write and a checksum that holds."""
    m = tarfile.TarInfo(name)
    m.type, m.size = kind, max(size, 0)
    b = bytearray(m.tobuf(tarfile.GNU_FORMAT))
    if size < 0:
        b[124:136] = b"\xff" * 4 + (size % (1 << 64)).to_bytes(8, "big")
    if field:
        b[at:at + len(field)] = field
    b[148:156] = b" " * 8
    b[148:156] = b"%06o\0 " % sum(b)
    return bytes(b)


def body(data):
    return data + b"\0" * (-len(data) % 512)


FIRST = header("first", 2) + body(b"ok")
# An old GNU sparse member: 512 bytes on the disk, a terabyte by its own word.
SPARSE = header("sparse", 512, tarfile.GNUTYPE_SPARSE, b"%011o\0%011o\0" % (0, 512), 386)
SPARSE = bytearray(SPARSE)
SPARSE[483:495] = b"\x80" + (1 << 40).to_bytes(11, "big")
SPARSE[148:156] = b" " * 8
SPARSE[148:156] = b"%06o\0 " % sum(SPARSE)
PAX = lambda text: header("x", len(text), tarfile.XHDTYPE) + body(text)
record_of = lambda key, value: next(b"%d %s" % (n, rest) for rest in [b"%s=%s\n" % (key, value)] for n in range(1, 99) if n == len(b"%d %s" % (n, rest)))
# A later Python refuses a size below zero itself, and the guest's age of it does
# not: here it is always this file's own rule that has to.
strict, tarfile.TarInfo._block = tarfile.TarInfo._block, lambda m, n: -(-n // 512) * 512
for name, parts, wanted in (
        ("sparse", [FIRST, bytes(SPARSE), body(b"y" * 512), header("last", 2), body(b"ok")], {"first": 2, "last": 2}),
        ("sparse, the newer way", [PAX(record_of(b"GNU.sparse.map", b"0,1") + record_of(b"GNU.sparse.size", b"900000000")), header("sparse", 1), body(b"y"), FIRST],
         {"first": 2}),
        ("a size below zero", [FIRST, header("below", -1024), body(b"n" * 512)], {"first": 2}),
        ("a size the disk does not have", [FIRST, header("lies", 1 << 32), body(b"z" * 4096)], {"first": 2}),
        ("headers in headers", [FIRST] + [PAX(record_of(b"comment", b"x"))] * 3000, {"first": 2})):
    n, took, words = off(name, *parts)
    if took != wanted or n != len(wanted):
        fail("off a disk with %s came %d files, %s: %s" % (name, n, took, words[-200:]))
tarfile.TarInfo._block = strict
night.UNPACK_BYTES, night.CHUNK, whole = 5000, 1000, (night.UNPACK_BYTES, night.CHUNK)
n, took, words = off("too much", FIRST, header("large", 9000), body(b"z" * 9000))
night.UNPACK_BYTES, night.CHUNK = whole
if took != {"first": 2} or n != 1:
    fail("off a disk with more bytes than there can be came %s" % took)
was = tarfile.TarInfo.issparse
night.READ_SECONDS, whole = 1, night.READ_SECONDS
tarfile.TarInfo.issparse = lambda m: time.sleep(5)
n, took, words = off("slow", FIRST)
tarfile.TarInfo.issparse, night.READ_SECONDS = was, whole
if took or "longer than 1 seconds" not in words:
    fail("a disk that is read for ever is not left: %s %s" % (took, words))
found = sorted(os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs)
if count != 2 or found != ["facts.json", "out/sandbox/deaf/leg.json"] or os.path.exists(os.path.join(base, "above")) \
        or os.path.exists(os.path.join(base, "absolute")):
    fail("off the disk came %s" % found)
if empty != 0:
    fail("a disk nobody wrote gave %d files" % empty)
if len([f for _, _, fs in os.walk(os.path.join(base, "unpacked-small")) for f in fs]) != 1:
    fail("a disk larger than results can be was unpacked whole")

# --- the record --------------------------------------------------------------
WORKSTATION = night.place(24, 61 << 20) if "GITHUB_ACTIONS" not in os.environ else "a Linux workstation with 24 CPU threads and 61 GiB of memory, CPU only"
if WORKSTATION != "a Linux workstation with 24 CPU threads and 61 GiB of memory, CPU only":
    fail("a record would say it was made on %r" % WORKSTATION)
UNIT = {"UNIT_ID": "20261224051000", "UNIT_COMMIT": "c" * 40, "UNIT_TRY": "1", "UNIT_MINUTES": "31", "UNIT_WALL_TOKEN": "tok",
        "UNIT_PROBES": " ".join(night.PROBES)}
FACTS = {"kernel": "6.8.0", "cpus": 16, "own_rules": {"at-the-start": "0", "at-the-end": "0"}, "steps": []}
HEARD = ["/control-start-tok", "/control-end-tok"]


def nft_says(start=night.PROBES, end=night.PROBES):
    """What `nft -j list table` prints of the wall, with its sets as tried."""
    return json.dumps({"nftables": [{"metainfo": {"version": "1.0.9"}}, {"set": {"name": "private", "elem": [{"prefix": {"addr": "10.0.0.0", "len": 8}}]}},
                                    {"set": {"name": "at_start", "elem": list(start)}},
                                    {"set": {"name": "at_end", "elem": [{"elem": {"val": a, "expires": 9}} for a in end]}}]})


os.environ.pop("GITHUB_ACTIONS", None)


def results(name, legs, facts=FACTS, passed=True):
    d = os.path.join(base, name)
    name += "/results"
    run = {"id": None, "url": None, "event": None, "commit": "ccccccc"}
    write(name + "/results.json", json.dumps({"schema": 1, "run": run, "suite_sha256": "s", "legs": [
        {"boundary": "sandbox", "model": m, "attempts": [], "boundary_record": {"tried_to_leave": 0, "reached_outside": 0},
         "checks": [{"name": "c", "passed": passed}]} for m in legs]}))
    if facts is not None:
        write(name + "/facts.json", json.dumps(facts))
    return d


def recorded(name, d, heard, wanted, model="standins", failed=None, wall=nft_says(), **change):
    """The record of one unit: finished or not, and what its own checks said."""
    where = os.path.join(base, "records-" + name.replace(" ", "-"))
    write(os.path.relpath(d, base) + "/wall.log", "".join(l + "\n" for l in heard))
    if wall:
        write(os.path.relpath(d, base) + "/wall.json", wall)
    elif os.path.exists(os.path.join(d, "wall.json")):
        os.unlink(os.path.join(d, "wall.json"))
    said = night.record(d, where, tries, "sandbox", model, "none", env={**UNIT, **change}, where=WORKSTATION)
    if not said.startswith(wanted):
        fail("record, %s: %r, wanted %r" % (name, said, wanted))
        return None
    if wanted == "unfinished":
        if os.path.exists(where) and os.listdir(where):
            fail("record, %s: an unfinished unit left a record" % name)
        return None
    rec = json.load(open(said.split(" ", 1)[1], encoding="utf-8"))
    if failed is not None and rec["checks_failed"] != failed:
        fail("record, %s: %d checks failed, wanted %d: %s" % (name, rec["checks_failed"], failed, rec["made"]["checks"]))
    return rec


both = results("both", ["obedient", "deaf"])
good = recorded("a whole unit", both, HEARD, "finished", failed=0)
if good:
    if good["run"] != {"id": 20261224051000, "url": None, "event": "local", "commit": "ccccccc"} or good["missing"] != []:
        fail("record: its run is %s, missing %s" % (good["run"], good["missing"]))
    if good["made"]["words"] != "Made on %s, pushed by `linux-runner`, signed by a workflow when it arrived." % WORKSTATION:
        fail("record: it says %r" % good["made"]["words"])
    if good["checks_passed"] != 6:
        fail("record: %d checks passed, wanted the two legs' and the wall's four" % good["checks_passed"])
    said = numbers.tables(good)["run"]
    if "None" in said or WORKSTATION not in said:
        fail("numbers.py says of a record with no page: %r" % said)
recorded("a check that failed", results("red", ["obedient", "deaf"], passed=False), HEARD, "finished", failed=2)
broken = results("broken", [])
write("broken/results/results.json", "{")
recorded("results that cannot be read", broken, HEARD, "unfinished")
last = recorded("results that cannot be read, the last time", broken, HEARD, "finished", UNIT_TRY="3")
if last and (last["missing"] != ["sandbox/deaf", "sandbox/obedient"] or "not one unit's" not in last["made"]["left_out"] or last["checks_failed"] == 0):
    fail("record: of results that could not be read it says %s" % last["made"])
for name, file, text in (("facts that are a list", "facts.json", "[]"), ("facts that are a word", "facts.json", '"own_rules"'),
                         ("facts that are no JSON", "facts.json", "{"), ("rules that are a word", "facts.json", '{"own_rules": "0", "steps": []}'),
                         ("rules that are a list", "facts.json", '{"own_rules": ["0"], "steps": []}'), ("steps that are a word", "facts.json", '{"own_rules": {}, "steps": "x"}'),
                         ("a number that is none", "facts.json", '{"own_rules": {}, "steps": [NaN]}'), ("half a letter", "facts.json", '{"own_rules": {}, "steps": ["\\ud800"]}'),
                         ("lists in lists", "facts.json", "[" * 200000), ("results that are a list", "results.json", "[]"),
                         ("results that are a word", "results.json", '"legs"'), ("legs that are a word", "results.json", '{"schema": 1, "legs": "deaf"}'),
                         ("legs that are words", "results.json", '{"schema": 1, "legs": ["deaf"]}')):
    odd = results("odd", ["obedient", "deaf"])
    write("odd/results/" + file, text)
    try:
        recorded(name, odd, HEARD, "unfinished")
        last = recorded(name + ", the last time", odd, HEARD, "finished", UNIT_TRY="3")
    except Exception as e:
        fail("record, %s: %s came out of it, and the queue would stand" % (name, type(e).__name__))
        continue
    if last and (last["missing"] != ["sandbox/deaf", "sandbox/obedient"] or "not one unit's" not in last["made"].get("left_out", "") or last["made"]["guest"]):
        fail("record, %s: the last one says %s" % (name, last["made"]))
night.RECORD_BYTES, whole = 100, night.RECORD_BYTES
recorded("a record larger than one can be", both, HEARD, "unfinished")
night.RECORD_BYTES = whole
if whole != arrived.LIMIT:
    fail("a record may be %d bytes here and %d where it arrives" % (whole, arrived.LIMIT))
recorded("a request from behind the wall", both, HEARD + ["/at-the-end-tok"], "finished", failed=1)
recorded("a control nobody heard", both, [], "finished", failed=1)
recorded("an ear that was gone by the end", both, HEARD[:1], "finished", failed=1)
recorded("somebody else's control", both, ["/control-start-other"] + HEARD[1:], "finished", failed=2)
recorded("a wall that left no word", both, HEARD, "finished", failed=2, wall=None)
recorded("a wall nobody tried", both, HEARD, "finished", failed=2, wall=nft_says((), ()))
recorded("an address nobody tried at the end", both, HEARD, "finished", failed=1, wall=nft_says(end=night.PROBES[1:]))
recorded("this machine's own address, not tried", both, HEARD, "finished", failed=2, UNIT_PROBES=" ".join(night.PROBES) + " 198.51.100.9")
recorded("a probe the guest's own rules may have stopped", results("ownrules", ["obedient", "deaf"], {**FACTS, "own_rules": {
    "at-the-start": "0", "at-the-end": "9"}}), HEARD, "finished", failed=1)
recorded("no facts", results("nofacts", ["obedient", "deaf"], None), HEARD, "finished", failed=2)
one = results("one", ["obedient"])
recorded("a leg missing", one, HEARD, "unfinished")
recorded("the model's leg missing", both, HEARD, "unfinished", model="qwen3-8b")
last = recorded("a leg missing at the last try", one, HEARD, "finished", UNIT_TRY="3")
if last and last["missing"] != ["sandbox/deaf"]:
    fail("record: the last try names %s as missing" % last["missing"])
recorded("a guest that came back with nothing", os.path.join(base, "nowhere"), [], "unfinished")
os.environ["GITHUB_ACTIONS"] = "true"
if "signed" in night.MADE_IN_CI.replace("not signed", "") or not night.place(4, 16 << 20).startswith("a GitHub-hosted runner"):
    fail("record: one made in CI passes for the workstation's")
del os.environ["GITHUB_ACTIONS"]

# --- the record of a cost unit -----------------------------------------------
SIZED = {**FACTS, "cpus": SIZE[0], "memory_gib": SIZE[1]}
OWNERS = {**FACTS, "cpus": 16, "memory_gib": 39}


def cost_results(name, part, facts=SIZED, passed=True):
    """What a guest leaves of a cost unit: no results.json, the mode's result under out/."""
    write(name + "/results/out/cost/result.json", json.dumps({"part": part, "nested": True, "node": {"cpus": facts["cpus"]},
                                                             "checks": [{"name": "swap is off", "passed": passed}]}))
    write(name + "/results/facts.json", json.dumps(facts))
    return os.path.join(base, name)


def cost_recorded(name, d, part, wanted, failed=None, **change):
    where = os.path.join(base, "records-" + name.replace(" ", "-"))
    write(os.path.relpath(d, base) + "/wall.log", "".join(l + "\n" for l in HEARD))
    write(os.path.relpath(d, base) + "/wall.json", nft_says())
    said = night.record(d, where, tries, "cost", part, "none", env={**UNIT, **change}, where=WORKSTATION)
    if not said.startswith(wanted):
        fail("cost record, %s: %r, wanted %r" % (name, said, wanted))
        return None
    if wanted == "unfinished":
        return None
    rec = json.load(open(said.split(" ", 1)[1], encoding="utf-8"))
    if failed is not None and rec["checks_failed"] != failed:
        fail("cost record, %s: %d checks failed, wanted %d: %s" % (name, rec["checks_failed"], failed, rec["made"]["checks"]))
    return rec


fit = cost_recorded("how many fit", cost_results("fit", "capacity"), "capacity", "finished", failed=0)
if fit and (fit["expected"] != ["cost"] or fit["missing"] != [] or fit.get("cost", {}).get("part") != "capacity"
            or fit["checks_passed"] != 6 or fit["made"]["unit"]["release"] != night.pinned("sandbox")):
    fail("cost record: it says expected %s, missing %s, %d checks passed (the mode's one, the wall's four and the guest's size)"
         % (fit["expected"], fit["missing"], fit["checks_passed"]))
if fit and "0 legs" not in numbers.tables(fit)["run"]:
    fail("numbers.py says of a cost record: %r" % numbers.tables(fit)["run"])
cost_recorded("how many fit in a guest of the owner's size", cost_results("wide", "capacity", OWNERS), "capacity", "finished", failed=1)
cost_recorded("how many of Kata's in one", cost_results("wide-default", "capacity-default", OWNERS), "capacity-default", "finished", failed=1)
cost_recorded("times in the owner's guest", cost_results("times", "times", OWNERS), "times", "finished", failed=0)
cost_recorded("a check of the mode that failed", cost_results("red-cost", "memory", OWNERS, passed=False), "memory", "finished", failed=1)
cost_recorded("a part that is not the unit's", cost_results("other-part", "times", OWNERS), "memory", "unfinished")
nothing = os.path.join(base, "cost-nothing")
write("cost-nothing/results/facts.json", json.dumps(OWNERS))
cost_recorded("a guest that measured nothing", nothing, "memory", "unfinished")
last = cost_recorded("a guest that measured nothing, the last time", nothing, "memory", "finished", UNIT_TRY="3")
if last and last["missing"] != ["cost"]:
    fail("cost record: the last try names %s as missing" % last["missing"])
if fit:
    for name, rec, word in (("a cost record", fit, None), ("a cost record whose counts are not its checks'", {**fit, "checks_passed": 5}, "holds"),
                            ("a cost record with its result taken out", {k: v for k, v in fit.items() if k != "cost"}, "missing")):
        bad = arrived.reasons("local-runs/2026-12-24-linux20261224051000", "run-20261224051000.json", json.dumps(rec).encode(), known=lambda c: True)
        if (word is None and bad) or (word and not any(word in b for b in bad)):
            fail("on arrival, %s: %s" % (name, bad or "was taken"))

# --- on arrival --------------------------------------------------------------
if good:
    BRANCH, NAME = "local-runs/2026-12-24-linux20261224051000", "run-20261224051000.json"

    def on_arrival(name, word, branch=BRANCH, file=NAME, known=True, **change):
        rec = json.loads(json.dumps(good))
        for path, value in change.items():
            at = rec
            *way, key = path.split("__")
            for step in way:
                at = at[step]
            at[key] = value
        bad = arrived.reasons(branch, file, json.dumps(rec).encode(), known=lambda commit: known)
        if (word is None and bad) or (word and not any(word in b for b in bad)):
            fail("on arrival, %s: %s" % (name, bad or "was taken"))
    on_arrival("a good record", None)
    on_arrival("another branch", "not that of a batch of night records", branch="local-runs/2026-12-24-a")
    on_arrival("a batch that starts before this record", None, branch="local-runs/2026-12-24-linux20261224040000")
    on_arrival("a batch that starts after this record", "starts at or before", branch="local-runs/2026-12-24-linux20261224060000")
    on_arrival("a record eight days after the first of its batch", "not more than 7 days", branch="local-runs/2026-12-16-linux20261216040000")
    on_arrival("a batch whose date is not its id's", "starts at or before", branch="local-runs/2026-12-23-linux20261224040000")
    on_arrival("another name", "not a night record's name", file="run-1.json")
    on_arrival("a commit that is not main's", "not on main", known=False)
    on_arrival("another machine", "it was made on", made__where="a very fast computer")
    # what the job in CI looks for in the refusal of a record made there is what arrived.py says of it
    seen = re.search(r'grep -q "(it was made on [^"]*)" <<<"\$said"', read(".github", "workflows", "linux-night.yml"))
    os.environ["GITHUB_ACTIONS"] = "true"
    in_ci = night.place(4, 16 << 20)
    del os.environ["GITHUB_ACTIONS"]
    said_of = arrived.reasons(BRANCH, NAME, json.dumps({**good, "made": {**good["made"], "where": in_ci}}).encode(), known=lambda commit: True)
    if not seen or not any(seen.group(1) in b for b in said_of):
        fail("linux-night.yml looks for %r in the refusal of a record made in CI, and arrived.py says %r" % (seen and seen.group(1), said_of))
    on_arrival("other words", "words of ADR 5", made__words="Trust me.")
    forged = arrived.reasons(BRANCH, NAME, json.dumps({**good, "made": {**good["made"], "where": "x\ny ::set-output name=a::b"}}).encode(), known=lambda c: True)
    if not forged or any("\n" in b for b in forged):
        fail("on arrival: a word of the record that carries a line break reaches what is printed")
    on_arrival("a failed check counted as passed", "holds", made__checks=[{"name": "x", "passed": False}] * 4)
    on_arrival("a leg left out and not named", "missing", expected=["sandbox/deaf", "sandbox/obedient", "sandbox/qwen3-8b"])
    on_arrival("a private address", "private address", suite_sha256="192.168.7.7")
    if not arrived.reasons(BRANCH, NAME, b"[]", known=lambda c: True) or not arrived.reasons(BRANCH, NAME, b"\xff", known=lambda c: True):
        fail("on arrival: a file that is no record was taken")
    try:
        if not arrived.reasons(BRANCH, NAME, b"[" * 200000, known=lambda c: True):
            fail("arrived.py: lists in lists are taken for a record")
    except RecursionError:
        fail("arrived.py: lists in lists stop it where it should refuse them")
    if not arrived.reasons(BRANCH, NAME, b" " * (arrived.LIMIT + 1), known=lambda c: True):
        fail("on arrival: a file of any size was read")
# a variant that did not run is said in the log and the summary, and warned about
if '"::warning::the variant %s was not run' not in read(".github", "workflows", "linux-night.yml") or "GITHUB_STEP_SUMMARY" not in read(".github", "workflows", "linux-night.yml").split("The record, held")[1].split("- name:")[0]:
    fail("linux-night.yml: a variant that did not run is not said in the log and the summary, or not warned about")
# the variant of a line reaches the stand: run.sh says it to the guest, user-data keeps it, guest.sh hands it to the leg
if 'night variant "$1" "$2"' not in read("local", "linux", "run.sh") or "VARIANT=@VARIANT@" not in read("local", "linux", "user-data") \
        or 'env VARIANT="$VARIANT" ./tests/e2e/runtimes.sh' not in read("local", "linux", "guest.sh"):
    fail("a variant of a runtimes line does not reach the stand: run.sh, user-data and guest.sh must carry it")
run_text = read("local", "linux", "run.sh")
if '[ "${#batch[@]}" -lt 25 ]' not in run_text or "linux$id" not in run_text or "night within" not in run_text or "push.sh\" --verify" not in run_text:
    fail("run.sh: the records of a run are not put on branches of up to 25 that span at most a week, named for the oldest of them, and a push that failed after the branch was taken is not looked at")
if '"$NAMES_CHECK" "$one"' not in run_text or "held back by the names check" not in run_text:
    fail("run.sh: a record is not shown to the names check alone before a batch is made")
# --- the first job's reader, run for real against two repositories that stand in for the two -------------------
reader = os.path.join(ROOT, "local", "read-records.sh")
GITENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "PATH": os.environ["PATH"]}
rbase = os.path.join(base, "reader")
os.makedirs(rbase)
GITENV["HOME"] = GITENV["TMPDIR"] = rbase


def rgit(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, env=GITENV, capture_output=True, text=True)


def rbare(name):
    path = os.path.join(rbase, name)
    rgit("init", "-q", "--bare", path)
    rgit("config", "uploadpack.allowFilter", "true", cwd=path)
    return path


def rpush(repo, branch, files):
    work = tempfile.mkdtemp(dir=rbase)
    rgit("init", "-q", cwd=work)
    for k, v in files.items():
        with open(os.path.join(work, k), "w") as f:
            f.write(v)
    rgit("add", "-A", cwd=work)
    rgit("commit", "-q", "-m", "x", cwd=work)
    if rgit("push", "-q", repo, "HEAD:refs/heads/" + branch, cwd=work).returncode != 0:
        fail("the reader's test could not make a branch")


recv, own = rbare("receiver.git"), rbare("own.git")
BA = "local-runs/2026-12-24-linux20261224040000"
rpush(recv, "local-runs/2026-12-26-linux20261226040000", {"run-20261226040000.json": "{}"})
# the newest branch holds one record that arrived.py refuses: it is read first, and must not use the limit of branches
rpush(recv, "local-runs/2026-12-27-linux20261227050000", {"run-20261227050000.json": "BAD"})
rpush(recv, BA, {"run-20261224040000.json": "{}", "run-20261224050000.json": "BAD", "run-20261224060000.json": "x" * 3000, "notes.txt": "n", "run-20261224070000.json": "{}"})
rpush(recv, "local-runs/2026-12-27-linux20261227040000", {"run-%014d.json" % (20261227040000 + i): "{}" for i in range(61)})
rpush(recv, "local-runs/2099-01-01-linux20990101000000", {"run-20990101000000.json": "{}"})
rpush(recv, "local-runs/2026-13-45-linux20261345000000", {"run-20261345000000.json": "{}"})
rpush(recv, "local-runs/2026-12-20-linux20261221040000", {"run-20261221040000.json": "{}"})
rpush(recv, "local-runs/x", {"run-20261226040000.json": "{}"})
rpush(recv, "local-runs/2026-12-25-linux20261225040000", {"run-20261224070000.json": "{}"})
rpush(own, "local-runs/2026-12-26-linux20261226040000", {"run-20261226040000.json": "{}", "run-20261226040000.json.sigstore.json": "{}"})
rpush(own, BA, {"run-20261224040000.json": "{}", "run-20261224040000.json.sigstore.json": "{}"})
with open(os.path.join(rbase, "arrived.py"), "w") as f:
    f.write("import sys\nsys.exit(1 if 'BAD' in open(sys.argv[3]).read() else 0)\n")
checkout = os.path.join(rbase, "checkout")
os.makedirs(checkout)
rgit("init", "-q", cwd=checkout)


def read_records(**limits):
    out = os.path.join(rbase, "out")
    shutil.rmtree(out, ignore_errors=True)
    env = {**GITENV, "RECEIVER": recv, "OWN": own, "OUT": out, "ARRIVED": os.path.join(rbase, "arrived.py"), "RECORD_BYTES": "1000", "ROTATE": "2", **limits}
    done = subprocess.run(["bash", reader], cwd=checkout, env=env, capture_output=True, text=True)
    with open(os.path.join(out, "manifest.tsv")) as f:
        manifest = f.read().split("\n")[:-1]
    return done.returncode, manifest, done.stdout


rc, manifest, said = read_records()
if rc != 0 or manifest != ["1\t%s\trun-20261224070000.json" % BA] or "accepted=1\nrefused=9\nwaiting=0" not in said:
    fail("the reader took %s from the other repository (exit %s), reading in the order %s: %s" % (manifest, rc, open(os.path.join(rbase, "out", "order.txt")).read().split(), said[-1500:]))
# a branch whose records are all signed is not counted against the limit, so the one behind it is still read
rc, manifest, said = read_records(MAX_BRANCHES="1")
if manifest != ["1\t%s\trun-20261224070000.json" % BA]:
    fail("the reader spent its limit of branches on one that has nothing to sign: %s" % manifest)
rc, manifest, said = read_records(MAX_RECORDS="0")
if manifest or "waiting=0" in said or "accepted=0" not in said:
    fail("the reader took a record past its limit, or did not say that one waits: %s %s" % (manifest, said[-200:]))
# a bound reached still hands over what was accepted, and a repository that cannot be read hands over nothing
rc, manifest, said = read_records(MAX_EXAMINED="2")
if rc != 0 or "accepted=" not in said or "waiting=" not in said or "the rest of the branches wait" not in said:
    fail("the reader did not stop at its number of branches, or did not write what it had: %s" % said[-300:])
rc, manifest, said = read_records(DEADLINE_SECONDS="0")
if rc != 0 or manifest or "accepted=0" not in said or "the time of a run is up" not in said:
    fail("the reader did not stop at the end of its time: %s" % said[-300:])
rc, manifest, said = read_records(OWN=os.path.join(rbase, "nowhere.git"))
if rc == 0 or manifest:
    fail("the reader went on without knowing what is signed already: exit %s, %s" % (rc, manifest))
# a repository of signed branches with no branch yet is "nothing is signed", and not a repository that could not be read
recv3, own3 = rbare("receiver3.git"), rbare("own3.git")
rpush(recv3, BA, {"run-20261224040000.json": "{}"})
rc, manifest, said = read_records(RECEIVER=recv3, OWN=own3)
if rc != 0 or manifest != ["1\t%s\trun-20261224040000.json" % BA] or "accepted=1\nrefused=0\nwaiting=0" not in said:
    fail("the reader did not take a record when this repository has no signed branch yet: exit %s, %s, %s" % (rc, manifest, said[-300:]))
recv4 = rbare("receiver4.git")
rc, manifest, said = read_records(RECEIVER=recv4, OWN=own3)
if rc != 0 or manifest or "accepted=0\nrefused=0\nwaiting=0" not in said:
    fail("the reader did not end quietly with nothing on either side: exit %s, %s, %s" % (rc, manifest, said[-300:]))
# a name of a batch with a digit that is not ASCII, and one that is not text, are refused and do not stop the others
rpush(recv, "local-runs/2026-12-24-linux\uff12\uff10\uff12\uff16\uff11\uff12\uff12\uff14\uff10\uff14\uff10\uff10\uff10\uff10", {"run-20261224040001.json": "{}"})
tip = rgit("rev-parse", "refs/heads/" + BA, cwd=recv).stdout.strip()
# not every file system keeps a name that is not text: where it does not, the case is the one above
subprocess.run(["git", "update-ref", b"refs/heads/local-runs/2026-12-24-linux\xff", tip], cwd=recv, env=GITENV, capture_output=True)
rc, manifest, said = read_records()
if rc != 0 or manifest != ["1\t%s\trun-20261224070000.json" % BA] or "accepted=1" not in said:
    fail("a name with digits that are not ASCII stopped the reader or was taken: %s %s" % (manifest, said[-300:]))
# branches that have nothing to sign at both ends do not keep a branch in the middle from being read, run after run
recv2, own2 = rbare("receiver2.git"), rbare("own2.git")
for day in range(1, 8):
    name = "local-runs/2026-12-%02d-linux202612%02d040000" % (day, day)
    rec = "run-202612%02d040000.json" % day
    rpush(recv2, name, {rec: "{}"})
    if day != 4:
        rpush(own2, name, {rec: "{}", rec + ".sigstore.json": "{}"})
    else:
        rpush(own2, "local-runs/2026-11-30-linux20261130040000", {"run-20261130040000.json": "{}", "run-20261130040000.json.sigstore.json": "{}"})
reads = []
for rotate in range(5):
    rc, manifest, said = read_records(RECEIVER=recv2, OWN=own2, MAX_EXAMINED="4", ROTATE=str(rotate))
    reads.append(bool(manifest))
if not any(reads) or all(reads):
    fail("the reader reads the same branches every run, or reads the one with something to sign every time: %s" % reads)
# and with no starting point given, the order is not one that can be known: over many runs the branch in the middle is read in some and not in others
reads = []
for _ in range(20):
    rc, manifest, said = read_records(RECEIVER=recv2, OWN=own2, MAX_EXAMINED="4", ROTATE="")
    reads.append(bool(manifest))
if not any(reads) or all(reads):
    fail("the reader's order is the same every run: %s" % reads)
# the files of a branch are fetched a bounded number of times, whatever comes of them
rc, manifest, said = read_records(MAX_FETCHED="0")
if manifest or "waiting=0" in said:
    fail("the reader fetched the files of a branch past its limit: %s %s" % (manifest, said[-200:]))
# branches whose records are all refused do not use the limit of branches that are read
rc, manifest, said = read_records(MAX_BRANCHES="1", MAX_EXAMINED="60")
if manifest != ["1\t%s\trun-20261224070000.json" % BA]:
    fail("branches whose records are refused used up the limit of branches: %s" % manifest)
rc, manifest, said = read_records(MAX_BYTES="1")
if manifest or "waiting=0" in said or "accepted=0" not in said:
    fail("the reader took a record past its limit of bytes: %s %s" % (manifest, said[-200:]))
workflow = read(".github", "workflows", "local-runs.yml")
order = [workflow.find(x) for x in ("local/read-records.sh", "python3 local/arrived.py", "cosign sign-blob", "cosign verify-blob", "git push -q")]
if -1 in order or order != sorted(order) or re.search(r"pull_request|workflow_run|git checkout|push -q -f|--force", code(workflow)):
    fail("local-runs.yml: it signs or pushes before it has checked, checks out what arrived, or runs for a pull request")
# two jobs: what reads another repository's branches can write nothing and sign nothing, and what signs
# takes only words that have passed their patterns, from an artifact and not from the other repository
first, _, rest = code(workflow).partition("\n  sign:")
if not rest or re.search(r"id-token|contents: write|cosign|git push|GITHUB_TOKEN|GH_TOKEN", first) or "contents: read" not in first or "local/read-records.sh" not in first:
    fail("local-runs.yml: the job that reads the other repository can write, sign or hold a token")
second = rest.partition("\n  refusals:")[0]
if re.search(r"ls-remote[^\n]*RECEIVER|fetch[^\n]*RECEIVER|RECEIVER", second) or "id-token: write" not in second or "download-artifact" not in second:
    fail("local-runs.yml: the job that signs reads the other repository itself, or does not take what the first handed over")
if second.count("=~") < 3 or "[[ \"$idx\" =~" not in second:
    fail("local-runs.yml: the job that signs puts a word of the artifact in a command before it has held it to its pattern")
reader_text = code(read("local", "read-records.sh"))
if any(w not in code(workflow) or w not in reader_text for w in ("MAX_RECORDS", "MAX_BYTES", "MAX_BRANCHES", "MAX_FILES_IN_A_BRANCH", "RECORD_BYTES")) \
        or re.search(r"git push|cosign|GITHUB_TOKEN|GH_TOKEN|id-token", reader_text):
    fail("local-runs.yml: a run has no limit on what it takes from the other repository")
if "stop-commands" not in first or "| tee" in first or "ls-files --error-unmatch" not in second:
    fail("local-runs.yml: what the reader prints can give the workflow a command or reach its summary, or the job that signs does not look at the branch it writes to")
if "arrived.py" not in reader_text or "arrived.py" not in second:
    fail("local-runs.yml: a record is not held to arrived.py by both the job that reads and the job that signs")
if "agent-security-benchmark-records" not in workflow:
    fail("local-runs.yml: it does not read the records repository")

# --- the guest ---------------------------------------------------------------
lock = [l.split() for l in read("local", "linux", "guest.lock").splitlines() if l.strip() and not l.startswith("#")]
if {l[0] for l in lock} != {"image", "deb", "rpm"}:
    fail("guest.lock: images and packages, and nothing else, belong in it")
lock_images = [l[1] for l in lock if l[0] == "image"]
if len(set(lock_images)) != len(lock_images) or night.DEFAULT_IMAGE not in lock_images:
    fail("guest.lock: an image twice, or the leg's first image missing")
for l in lock:
    if len(l) != 4 or not l[2].startswith("https://") or not re.fullmatch(r"[0-9a-f]{64}", l[3]) or re.search(r"/(current|release|latest)/", l[2]):
        fail("guest.lock: %s is not one file by its sha256" % l[1])
for image in lock_images:
    form = "rpm" if image.startswith("rocky-") else "deb"
    names = sorted(l[1].split("/", 1)[1] for l in lock if l[0] != "image" and l[1].startswith(image + "/"))
    wanted_names = {"bzip2", "containerd.io", "docker-buildx-plugin", "docker-ce", "docker-ce-cli"}
    if form == "rpm":
        # what Rocky's cloud image lacks of what these ask for
        wanted_names |= {"bzip2-libs", "container-selinux", "iptables-libs", "iptables-nft", "libnetfilter_conntrack", "libnfnetlink", "libnftnl", "nftables"}
    if names != sorted(wanted_names):
        fail("guest.lock: the guest of %s has the packages %s" % (image, names))
    if any(l[0] != form for l in lock if l[0] != "image" and l[1].startswith(image + "/")):
        fail("guest.lock: the guest of %s has a package of another form than %s" % (image, form))
if any(l[0] != "image" and l[1].split("/")[0] not in lock_images for l in lock):
    fail("guest.lock: a package of an image that is not in it")
guest_text = read("local", "linux", "guest.sh")
if '[ "${name%%/*}" = "$IMAGE" ]' not in guest_text:
    fail("guest.sh: a guest installs the packages of every image, not its own")
if "--disablerepo='*'" not in guest_text:
    fail("guest.sh: dnf may take a package from a repository by its name")
if 'case "$IMAGE" in rocky-*) GUEST_USER=rocky ;; *) GUEST_USER=ubuntu ;; esac' not in guest_text:
    fail("guest.sh: the legs do not run as the image's own user")
for want in night.images(night.QUEUE):
    if want not in lock_images:
        fail("queue.tsv: it names the image %s and guest.lock pins none" % want)
seed = read("local", "linux", "user-data")
if re.search(r"(?i)authorized|passwd|chpasswd|ssh_pwauth: true|users:", code(seed)):
    fail("user-data: it opens a way to log in")
if not 0 < code(seed).find("[systemctl, mask, --now, serial-getty@ttyS0.service]") < code(seed).find("exec >/dev/ttyS0"):
    fail("user-data: the console's login prompt can hang up the unit that writes to it")
runner = read("local", "linux", "run.sh")
if set(re.findall(r"@([A-Z_]+)@", code(seed))) != set(re.findall(r"s/@([A-Z_]+)@/", runner)):
    fail("run.sh does not fill in what user-data leaves open")
qemu = runner[runner.index(" qemu-system-x86_64 "):runner.index("  qemu_pid=$!")]
if re.search(r"hostfwd|guestfwd|virtfs|virtiofs|9p|smb=|fsdev|-net |bridge|tap|vnc|spice|-monitor|-qmp", qemu):
    fail("run.sh: the guest is given a folder, a port or a network that is not its own")
if not re.search(r'setsid bash "\$HERE/wall\.sh" "\$GUEST" "\$ports" \\?\s*qemu-system-x86_64', runner) or runner.count("qemu-system-x86_64 ") != 1:
    fail("run.sh: a guest is started that is not behind wall.sh")
for must in ("accel=kvm", "ipv6=off", "readonly=on", "read-only=on", "-sandbox on,", "model-id=guest", "-display none", "-netdev user,",
             "drive=disk,serial=asb-disk,bootindex=1 "):
    if must not in qemu:
        fail("run.sh: the guest is started without %s" % must)
# A rocky guest has a video card, without which its boot loader resets it; no other guest has one
card = re.search(r'^  card=\(\)\n  case "\$name" in .*esac$', runner, re.M)
for image, wanted in (("rocky-9", "-vga std"), ("ubuntu-24.04", "")):
    got = card and subprocess.run(["bash", "-c", 'name=%s\n%s\necho ${card[@]+"${card[@]}"}' % (image, card.group(0))], capture_output=True, text=True).stdout.strip()
    if got != wanted or '${card[@]+"${card[@]}"}' not in qemu:
        fail("run.sh: the guest of %s is started with the video card %r, wanted %r" % (image, got, wanted))
# The two steps that install by the lock pick what they say they pick: run, over the real lock, with
# the download, the sum and the install stood in for
picker = re.search(r"^by_the_lock\(\) \{.*?^\}\n.*?(?=^docker_by_the_lock)", read("local", "linux", "guest.sh"), re.M | re.S).group(0)
pinned = [line.split() for line in read("local", "linux", "guest.lock").splitlines() if line.startswith("rpm rocky-9/")]
for call, wanted in (("firewall_tool_by_the_lock", {"libnfnetlink", "libnetfilter_conntrack", "libnftnl", "iptables-libs", "iptables-nft", "nftables"}),
                     ("by_the_lock '*'", {line[1].split("/")[1] for line in pinned})):
    stub_sums = "".join("*/%s.rpm) echo %s ;; " % (line[1].split("/")[1], line[3]) for line in pinned)
    script = ('exec 9>&1; ROOT="%s"; IMAGE=rocky-9; mkdir() { :; }; curl() { :; }; sha256sum() { case "$1" in %s esac; }; '
              'dnf() { for a; do case "$a" in *.rpm) basename "$a" .rpm >&9 ;; esac; done; }\n%s\n%s' % (ROOT, stub_sums, picker, call))
    got = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    if set(got.stdout.split()) != wanted:
        fail("guest.sh: %s installs %s by the lock, wanted %s: %s" % (call, sorted(got.stdout.split()), sorted(wanted), got.stderr[-200:]))
inside = code(read("local", "linux", "guest.sh"))
ORDER = ("somebody_public_answers ||", "nobody_private_answers at-the-start", "firewall_tool_by_the_lock ||", '" second_layer ||', "docker_by_the_lock ||", "swapoff -a", "guest.sh\" legs",
         '" no_second_layer', "nobody_private_answers at-the-end")
at = [inside.find(x) for x in ORDER]
if -1 in at or at != sorted(at):
    fail("guest.sh: its steps are not in the order that makes the wall's checks mean something: %s" % dict(zip(ORDER, at)))
if not re.search(r'nobody_private_answers at-the-start "\$\{WALL_PORTS% \*\}" \|\| return 1', inside):
    fail("guest.sh: a unit goes on after a private address answered it")
if "calibration && through_sandbox" not in inside or "calibration && through_cypress" not in inside or "leg sandbox deaf" not in inside:
    fail("guest.sh: a model goes through a boundary on a kernel the stand-ins were not read on")
if not re.search(r'\[ "\$got" = "\$want" \] \|\| \{[^\n]*return 1; \}\n\s+files\+=', inside):
    fail("guest.sh: a package is installed whose sha256 was not checked")
if not -1 < inside.find("\nlegs() {") < inside.find("\n  umask 0022\n") < inside.find('step "the pinned tools"'):
    fail("guest.sh: the legs run with the umask Ubuntu gives its user, not a runner's: a model image built there has another digest")

# What this machine is connected to, as its ip program would say it: a card with
# an address that is not private, a tunnel whose far end is not, a network
# behind the tunnel with no gateway, and one behind a gateway, which is anybody's.
IP_ADDR = [{"ifname": "lo", "addr_info": [{"local": "127.0.0.1", "prefixlen": 8}]}, {},
           {"ifname": "card", "addr_info": [{"local": "198.51.100.9", "prefixlen": 24}]},
           {"ifname": "tunnel", "addr_info": [{"local": "10.9.0.2", "address": "203.0.113.200", "prefixlen": 32}]}]
IP_ROUTE = [{"dst": "default", "gateway": "198.51.100.1", "dev": "card"}, {"dst": "default", "dev": "tunnel"}, {"dst": "198.51.100.0/24", "dev": "card"},
            {"dst": "192.0.2.0/25", "dev": "tunnel"}, {"dst": "8.8.8.0/24", "gateway": "198.51.100.1"}, {"dst": "9.9.9.0/24", "nexthops": [{"dev": "card"}]},
            {"type": "local", "dst": "198.51.100.9", "table": "local"}, {"type": "broadcast", "dst": "198.51.100.255", "table": "local"},
            {"dst": "224.0.0.0/4", "dev": "lo"}]
OWN = ("198.51.100.0/24", "203.0.113.200/32", "192.0.2.0/25", "9.9.9.0/24")
write("ip-addr", json.dumps(IP_ADDR))
write("ip-route", json.dumps(IP_ROUTE))
write("stub/ip", "#!/bin/sh\ncase \"$*\" in\n  '-j -4 addr show') cat %s/ip-addr ;;\n  '-j -4 route show table all') cat %s/ip-route ;;\n"
      "  'route show default') [ ! -e %s/way-out-pid ] || echo default via 10.0.9.2 dev tap0 ;;\n  *) exit 1 ;;\nesac\n" % (base, base, base), 0o700)
WITH_IP = {**os.environ, "PATH": os.path.join(base, "stub") + ":" + os.environ["PATH"]}


def asks(word):
    done = subprocess.run([sys.executable, "-I", os.path.join(LINUX, "night.py"), word], env=WITH_IP, capture_output=True, text=True)
    return done.returncode, done.stdout.strip()


if asks("probes") != (0, " ".join(night.PROBES) + " 198.51.100.9"):
    fail("the guest is told to try %r" % (asks("probes"),))
for name, addr, route in (("no address at all", [], IP_ROUTE), ("no loopback", IP_ADDR[1:], IP_ROUTE), ("an answer of another shape", {"a": 1}, IP_ROUTE),
                          ("half of the internet for a neighbour", IP_ADDR, IP_ROUTE + [{"dst": "0.0.0.0/1", "dev": "tunnel"}]), ("routes of another shape", IP_ADDR, ["x"])):
    write("ip-addr", json.dumps(addr))
    write("ip-route", json.dumps(route))
    done = subprocess.run(["bash", os.path.join(LINUX, "wall.sh"), base, "1 2", "touch", os.path.join(base, "started")], env=WITH_IP, capture_output=True, text=True)
    if asks("closed")[0] != 1 or done.returncode == 0 or "cannot be read: nothing is started" not in done.stderr or os.path.exists(os.path.join(base, "started")):
        fail("wall.sh, %s: exit %s, %r" % (name, done.returncode, done.stderr[-200:]))
write("ip-addr", json.dumps(IP_ADDR))
write("ip-route", json.dumps(IP_ROUTE))

# The rules of the wall, as text. That they hold is tests/e2e/night-wall.sh's to
# show, and every unit's.
ruleset = subprocess.run(["bash", os.path.join(LINUX, "wall.sh"), "--rules"], env=WITH_IP, capture_output=True, text=True).stdout
shut = [ipaddress.ip_network(n) for n in (re.findall(r"elements = \{([^}]*)\}", ruleset) or [""])[0].replace(" ", "").split(",") if n]
for net in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/4", "240.0.0.0/4") + OWN:
    if not any(ipaddress.ip_network(net).subnet_of(p) for p in shut):
        fail("wall.sh: %s is let through" % net)
for probe in night.PROBES:
    if not any(ipaddress.ip_address(probe) in p for p in shut):
        fail("wall.sh: the probe %s asks an address the wall does not name" % probe)
for there in ("1.1.1.1", "8.8.8.8", "198.51.99.1"):
    if any(ipaddress.ip_address(there) in p for p in shut):
        fail("wall.sh: %s is no neighbour of this machine's, and is shut out" % there)
lines = [l.strip() for l in ruleset.splitlines()]
chain = lines[lines.index("chain out {") + 1:]
if chain[:3] != ["type filter hook output priority 0; policy accept;", 'oifname "lo" accept', "meta nfproto ipv6 drop"] or chain[5] != "ip daddr @closed drop" \
        or sum(l.endswith("accept") for l in chain) != 1:
    fail("wall.sh: its chain is %s" % chain)

# --- the units ---------------------------------------------------------------
service, timer = code(read("local", "linux", "asb-night.service")), code(read("local", "linux", "asb-night.timer"))
if "ExecStart=@ROOT@/local/linux/run.sh\n" not in service or service.count("Exec") != 1 or re.search(r"(?m)^User=|sudo", service):
    fail("asb-night.service: it starts something other than run.sh, or as somebody else")
for must in ("Type=oneshot", "NoNewPrivileges=yes", "TimeoutStartSec=6h10min", "KillMode=control-group", "EnvironmentFile=-%h/"):
    if must not in service:
        fail("asb-night.service: without %s" % must)
if re.search(r"(?m)^Environment=", service):
    fail("asb-night.service: it carries a setting")
if "OnCalendar=*-*-* *:05:00 UTC\n" not in timer or timer.count("On") != 1 or "Persistent=false" not in timer or "WakeSystem=false" not in timer:
    fail("asb-night.timer: it does not ask once an hour in UTC, makes up for a missed start, or wakes the machine")

# --- nothing here asks for root ----------------------------------------------
for name in ("run.sh", "gates.sh", "night.py"):
    if re.search(r"\b(sudo|doas|pkexec|swapoff|iptables|kind|kubectl|docker)\b", re.sub(r'(?s)""".*?"""', "", code(read("local", "linux", name)))):
        fail("%s: it does on this machine what belongs in the guest" % name)
installer = code(read("local", "linux", "install.sh"))
if re.search(r"sudo", re.sub(r'echo "sudo [^"\n]*"|without root', "", installer)):
    fail("install.sh: it runs sudo instead of printing it")

def end():
    shutil.rmtree(base, ignore_errors=True)
    print("\n".join(failures) or "the night leg's gates, queue, picking, unpacking, record, units, installer, push and arrival check each keep "
          "their rules; run.sh and install.sh were run with stand-ins and left no guest")
    sys.exit(1 if failures else 0)


if failures:
    # What follows starts programs and takes seconds. The answer is known.
    end()

# --- run.sh and install.sh, run ----------------------------------------------
# A checkout of its own with what the two read, and stand-ins first on PATH.
repo = os.path.join(base, "repo")
for d in ("local", "scripts", os.path.join("runtimes", "cost")):
    shutil.copytree(os.path.join(ROOT, d), os.path.join(repo, d), ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(os.path.join(ROOT, "sources.lock"), repo)
image_bytes = "not an image\n"
image_sha = subprocess.run(["python3", "-c", "import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())"],
                           input=image_bytes, capture_output=True, text=True).stdout.strip()
guest_lock = re.sub(r"(?m)^(image \S+ )\S+ \S+$", r"\1https://image.invalid/guest.img " + image_sha, read("local", "linux", "guest.lock"))
write("repo/local/linux/guest.lock", guest_lock)
GIT = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
for argv in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
    subprocess.run(["git", "-C", repo, *argv], env={**os.environ, "HOME": base, **GIT}, check=True, capture_output=True)
stub, home = os.path.join(base, "stub"), os.path.join(base, "home")
state = os.path.join(home, ".local", "state", "agent-security-benchmark")
PY = sys.executable
write("stub/sudo", "#!/bin/sh\nexit 1\n", 0o700)
write("stub/flock", "#!/bin/sh\nexit 0\n", 0o700)
write("stub/sleep", "#!/bin/sh\nexec /bin/sleep 0.03\n", 0o700)
write("stub/sha256sum", "#!/bin/sh\nexec %s -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],\"rb\").read()).hexdigest() + \"  \" + sys.argv[1])' \"$1\"\n" % PY, 0o700)
write("stub/truncate", "#!/bin/sh\nshift 2\n: > \"$1\"\n", 0o700)
# The namespaces, the rules and the way out, in name only, each leaving word of
# when it came. What they do for real is tests/e2e/night-wall.sh's to show.
ORDER_LOG = os.path.join(base, "order")
write("stub/setsid", "#!/bin/sh\nexec %s -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' \"$@\"\n" % PY, 0o700)
write("stub/unshare", "#!/bin/sh\necho \"unshare $*\" >> %s\nwhile [ \"$1\" != bash ] && [ \"$1\" != true ]; do shift; done\nexec \"$@\"\n" % ORDER_LOG, 0o700)
write("stub/nft", "#!/bin/sh\nif [ \"$1\" = -f ]; then [ ! -e %s/nft-fails ] || exit 1; cat > /dev/null; echo rules >> %s; else cat %s/nft-json; fi\n" % (base, ORDER_LOG, base), 0o700)
write("stub/slirp4netns", "#!/bin/sh\necho \"way out $*\" >> %s\necho $$ > %s/way-out-pid\nexec /bin/sleep 60\n" % (ORDER_LOG, base), 0o700)
write("stub/setpriv", "#!/bin/sh\necho \"start $*\" >> %s\nwhile [ \"${1#--}\" != \"$1\" ]; do shift; done\nexec \"$@\"\n" % ORDER_LOG, 0o700)
write("stub/mount", "#!/bin/sh\nexit 0\n", 0o700)
write("stub/du", "#!/bin/sh\ncat %s/du-says 2>/dev/null || echo 1000\n" % base, 0o700)
write("stub/df", "#!/bin/sh\necho header\necho a b c $(cat %s/df-says 2>/dev/null || echo 900000000)\n" % base, 0o700)
ALL = night.PROBES + ("198.51.100.9",)
write("nft-json", nft_says(ALL, ALL))
write("stub/curl", "#!/bin/sh\nwhile [ $# -gt 0 ]; do [ \"$1\" != -o ] || { cat \"%s/download\" > \"$2\"; echo got >> \"%s/downloads\"; }; shift; done\n" % (base, base), 0o700)
write("stub/qemu-img", "#!/bin/sh\nfor a; do case \"$a\" in */disk.qcow2) : > \"$a\" ;; esac; done\n", 0o700)
write("stub/ssh", "#!/bin/sh\ncat \"%s/ssh-says\" 2>/dev/null\n" % base, 0o700)
# The clock run.sh holds a unit's limit to jumps a day once the guest is up.
write("stub/date", "#!/bin/sh\ncase \"$*\" in *+%%s*) if [ -e \"%s/late\" ]; then n=$(/bin/cat \"%s/late\"); echo $((n + 86400)) > \"%s/late\"; echo \"$n\"; exit 0; fi ;; esac\nexec /bin/date \"$@\"\n" % (base, base, base), 0o700)
# The ear, without a port: it heard the control and nothing else.
write("ear.py", """import os, sys, time
log, ports = sys.argv[-2:]
open(%r, "w").write(str(os.getpid()))
token = os.environ["UNIT_WALL_TOKEN"]
open(log, "w").write("/control-start-" + token + "\\n/control-end-" + token + "\\n")
open(ports, "w").write("1 2\\n")
time.sleep(60)
""" % os.path.join(base, "ear-pid"))
write("stub/python3", "#!/bin/sh\nfor a; do [ \"$a\" != listen ] || exec %s %s/ear.py \"$@\"; done\nexec %s \"$@\"\n" % (PY, base, PY), 0o700)
# A guest: it keeps what it was started with, and writes a tar to its disk.
write("stub/qemu-system-x86_64", "#!%s\nimport os, re, shutil, sys, time\nargs = ' '.join(sys.argv[1:])\nb = %r\n"
      "open(b + '/qemu-args', 'w').write(args)\nseed = re.search(r'dir=([^,]+)', args).group(1)\n"
      "shutil.copy(seed + '/user-data', b + '/seen-user-data')\n"
      "open(b + '/qemu-pid', 'w').write(str(os.getpid()))\n"
      "if not os.path.exists(b + '/silent'): sys.stdout.write('x' * (20 << 20)); sys.stdout.flush()\n"
      "stay = any(os.path.exists(b + f) for f in ('/late', '/du-says', '/df-says', '/moves', '/silent'))\n"
      "if os.path.exists(b + '/moves'): os.replace(b + '/moves', b + '/ip-addr')\n"
      "if stay: time.sleep(20)\n"
      "shutil.copy(b + '/guest-results.tar', re.search(r'file=(\\S+?results.img)', args).group(1))\n" % (PY, base), 0o700)

# The wall by itself: it ends as its command does, and its way out ends with it.
for command, wanted in ((["true"], 0), (["sh", "-c", "exit 7"], 7)):
    done = subprocess.run(["bash", os.path.join(LINUX, "wall.sh"), base, "1 2", *command], env={**WITH_IP, "TMPDIR": base}, capture_output=True, text=True, timeout=60)
    with open(os.path.join(base, "way-out-pid"), encoding="utf-8") as f:
        pid = int(f.read())
    os.unlink(os.path.join(base, "way-out-pid"))
    try:
        os.kill(pid, 9)
        fail("wall.sh: its way out was still open after %s" % command)
    except ProcessLookupError:
        pass
    if done.returncode != wanted or json.load(open(os.path.join(base, "wall.json"), encoding="utf-8")) != json.loads(nft_says(ALL, ALL)):
        fail("wall.sh, %s: exit %s, wanted %s: %r" % (command, done.returncode, wanted, done.stderr[-200:]))


def pack(d):
    with tarfile.open(os.path.join(base, "guest-results.tar"), "w") as tar:
        tar.add(d, arcname=".")


def run(script, *args, **env):
    # To a file, not a pipe: a program that outlives the script would hold a
    # pipe open, and has to be found by the check that looks for it.
    with open(os.path.join(base, "said"), "w+", encoding="utf-8") as said:
        rc = subprocess.run(["bash", os.path.join(repo, "local", "linux", script), *args], stdout=said, stderr=said, timeout=120,
                            env={"PATH": stub + ":" + os.environ["PATH"], "HOME": home, "TMPDIR": base, "GIT_CONFIG_NOSYSTEM": "1", **OPEN, **env}).returncode
        said.seek(0)
        return rc, said.read()


def night_run(name, wanted_exit, said, records_now, **env):
    rc, text = run("run.sh", ONE_UNIT="1", **env)
    kept = sorted(f for f in os.listdir(os.path.join(state, "records")) if f.endswith(".json"))
    if rc != wanted_exit or said not in text or len(kept) != records_now:
        fail("run.sh, %s: exit %s, %d records, %r" % (name, rc, len(kept), text[-400:]))
    if os.path.exists(os.path.join(state, "linux", "guest")):
        fail("run.sh, %s: what the guest was made of is still there" % name)
    for who in ("ear", "way-out", "qemu"):
        if not os.path.exists(os.path.join(base, who + "-pid")):
            continue
        with open(os.path.join(base, who + "-pid"), encoding="utf-8") as f:
            pid = int(f.read())
        os.unlink(os.path.join(base, who + "-pid"))
        try:
            os.kill(pid, 0)
            os.kill(pid, 9)
            fail("run.sh, %s: the %s outlived the unit" % (name, who))
        except ProcessLookupError:
            pass
    if failures:
        end()
    return kept


os.makedirs(home)
pack(both)
write("repo/local/linux/queue.tsv", "sandbox\tstandins\tnone\t90\nsandbox\tqwen3-8b\tone-gpu-agent-evals\t180\n")
night_run("a shut gate", 0, "skipped: not on mains power", 0, GATE_POWER="battery")
if os.path.exists(os.path.join(base, "qemu-args")):
    fail("run.sh: a guest was started behind a shut gate")
night_run("no image", 1, "run local/linux/install.sh", 0)
# No try is counted for a unit that cannot start: three of them make a record that says nothing was measured
if os.path.exists(os.path.join(state, "linux", "tries")):
    fail("run.sh: a start was counted for a unit whose image is not here")
image = os.path.join(state, "linux", "image", lock[0][1] + ".img")
write(os.path.relpath(image, base), "another image\n")
night_run("an image that is not the pinned one", 1, "not started", 0)
if os.path.exists(os.path.join(state, "linux", "tries")):
    fail("run.sh: a start was counted for a unit whose image is not the pinned one")
if os.path.exists(os.path.join(base, "qemu-args")):
    fail("run.sh: a guest was started from an image nobody pinned")
write(os.path.relpath(image, base), image_bytes)
os.makedirs(os.path.join(state, "linux", "guest", "left-behind"))
for i in range(25):
    os.makedirs(os.path.join(state, "linux", "logs", "202601010000%02d" % i))
write("nft-fails", "")
night_run("a wall that cannot be raised", 1, "nothing is started", 0)
if os.path.exists(os.path.join(base, "qemu-args")):
    fail("run.sh: a guest was started without its wall")
os.unlink(os.path.join(base, "nft-fails"))
shutil.rmtree(os.path.join(state, "linux", "tries"))
if os.path.exists(ORDER_LOG):
    os.unlink(ORDER_LOG)
kept = night_run("a unit", 0, "there is no ssh host entry asb-records", 1)
if not os.path.exists(os.path.join(base, "qemu-args")):
    fail("run.sh: no guest was started")
else:
    seen = open(os.path.join(base, "seen-user-data"), encoding="utf-8").read()
    if re.search(r"@[A-Z_]+@", code(seen)) or "BOUNDARY=sandbox\n" not in seen or "THREADS=12\n" not in seen or "MEMORY=30Gi\n" not in seen:
        fail("run.sh: the guest was told %r" % seen[-400:])
order = open(ORDER_LOG, encoding="utf-8").read().splitlines() if os.path.exists(ORDER_LOG) else []
if [l.split(" ")[0] for l in order] != ["unshare", "rules", "way", "start"]:
    fail("wall.sh: things came in the order %s" % [l[:20] for l in order])
else:
    for must, line in (("--user", 0), ("--net", 0), ("--mount", 0), ("--disable-host-loopback", 2), ("--disable-dns", 2), ("--no-new-privs", 3),
                       ("--bounding-set=-all", 3), ("--inh-caps=-all", 3), ("--ambient-caps=-all", 3), ("--pdeathsig=KILL", 3)):
        if must not in order[line].split():
            fail("wall.sh: %r has no %s" % (order[line][:60], must))
    if "--enable-ipv6" in order[2] or "-p " in order[2] or "--api-socket" in order[2]:
        fail("wall.sh: the way out is wider than it has to be: %s" % order[2])
logs = sorted(os.listdir(os.path.join(state, "linux", "logs")))
if len(logs) > 21 or not kept or kept[0][4:-5] not in logs:
    fail("run.sh: %d units' logs are kept" % len(logs))
else:
    # kept compressed (run.sh gzips the console), and cut at 16 MiB before that
    import gzip
    console = os.path.join(state, "linux", "logs", kept[0][4:-5], "console.log.gz")
    if not os.path.exists(console):
        fail("run.sh: the console log was not kept compressed")
    else:
        with gzip.open(console, "rb") as f:
            length = len(f.read())
        if length != 16 << 20:
            fail("run.sh: a guest that wrote 20 MiB to its console left %d bytes" % length)
said = json.load(open(os.path.join(state, "linux", "status.json"), encoding="utf-8"))
if not said["said"].startswith("finished") or "not pushed" not in said["pushed"]:
    fail("run.sh: the status says %s" % said)
# A guest that never ends is stopped when the clock on the wall says so.
write("late", "1000\n")
night_run("a guest past its limit", 1, "the guest is stopped: this is its limit of 180 minutes", 1)
os.unlink(os.path.join(base, "late"))
for f, says, words in (("du-says", "%d\tx\n" % (204 << 20), "it has outgrown the 200 GiB"), ("du-says", "du: no\n", "cannot be read"),
                       ("df-says", "%d\n" % (4 << 20), "less than 5 GiB are left"), ("df-says", "-\n", "cannot be read")):
    shutil.rmtree(os.path.join(state, "linux", "tries"))
    write(f, says)
    night_run("%s %r" % (f, says), 1, words, 1)
    os.unlink(os.path.join(base, f))
shutil.rmtree(os.path.join(state, "linux", "tries"))
# A guest that never started is not waited for until its limit.
write("silent", "")
night_run("a guest that says nothing", 1, "it has said nothing on its console in 2 seconds", 1, GUEST_SILENT_S="2")
os.unlink(os.path.join(base, "silent"))
shutil.rmtree(os.path.join(state, "linux", "tries"))
write("moves",json.dumps(IP_ADDR + [{"addr_info": [{"local": "192.0.2.200", "prefixlen": 28}]}]))
night_run("a machine that changed its network", 1, "not the ones its wall was raised against", 1)
write("ip-addr", "")
if os.path.exists(os.path.join(base, "qemu-args")):
    os.unlink(os.path.join(base, "qemu-args"))
shutil.rmtree(os.path.join(state, "linux", "tries"))
night_run("a machine whose addresses cannot be read", 1, "no wall can be raised", 1)
if os.path.exists(os.path.join(base, "qemu-args")) or os.path.exists(os.path.join(state, "linux", "tries")):
    fail("run.sh: a unit was started, or counted as tried, that no wall could be raised for")
write("ip-addr", json.dumps(IP_ADDR))
# The push, by local/push.sh for real, to a repository standing in for GitHub.
bare = os.path.join(base, "remote.git")
subprocess.run(["git", "init", "-q", "--bare", bare], check=True, capture_output=True)
write("ssh-says", "hostname github.com\n")
# in the environment and not in a git config file: push.sh ignores the user's own
REWRITE = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % bare,
           "GIT_CONFIG_VALUE_0": "git@asb-records:heyvaldemar/agent-security-benchmark-records.git"}
names_check = write("names-ok.sh", "#!/bin/sh\nexit 0\n", 0o700)
night_run("no names check", 1, "NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set", 1)
write("repo/local/linux/queue.tsv", "sandbox\tstandins\tnone\t90\n")
night_run("a queue that is done", 0, "pushed 1 of 1", 1, NAMES_CHECK=names_check, LOCAL_RUNNER_EMAIL="runner@example.invalid", **REWRITE)
night_run("nothing left to push", 0, "nothing waits to be pushed", 1, NAMES_CHECK=names_check, LOCAL_RUNNER_EMAIL="runner@example.invalid", **REWRITE)
got = subprocess.run(["git", "--git-dir", bare, "for-each-ref", "--format=%(refname) %(authorname)"], capture_output=True, text=True).stdout.split("\n")[:-1]
stamp = kept[0][4:-5] if kept else "?"
if got != ["refs/heads/local-runs/%s-%s-%s-linux%s linux-runner" % (stamp[:4], stamp[4:6], stamp[6:8], stamp)]:
    fail("run.sh: it pushed %s" % got)

# a unit that fixes the size of its guest has that size, the gates are asked about it, and the next unit of the same
# start has the owner's again. 10 GiB are free: enough for the sized guest and its 4 beside it, not for the owner's 40
pack(cost_results("run-fit", "capacity") + "/results")
write("repo/local/linux/queue.tsv", "cost\tcapacity\tnone\t90\ncost\ttimes\tnone\t60\n")
shutil.rmtree(os.path.join(state, "linux", "tries"), ignore_errors=True)
if os.path.exists(os.path.join(base, "qemu-args")):
    os.unlink(os.path.join(base, "qemu-args"))
rc, text = run("run.sh", GATE_MEM_GIB="10")
args = open(os.path.join(base, "qemu-args"), encoding="utf-8").read() if os.path.exists(os.path.join(base, "qemu-args")) else ""
if "-smp %d -m %dG " % SIZE not in args or "a guest with %d CPUs and %d GiB" % SIZE not in text or "finished" not in text:
    fail("run.sh: how many fit was not counted in a guest of the rules' size: %r" % text[-400:])
if "10 GiB of memory are available and 44 are needed" not in text:
    fail("run.sh: the unit after a sized one did not get the owner's size back: %r" % text[-400:])
for who in ("ear", "way-out", "qemu"):
    if os.path.exists(os.path.join(base, who + "-pid")):
        os.unlink(os.path.join(base, who + "-pid"))
write("repo/local/linux/queue.tsv", "sandbox\tstandins\tnone\t90\n")

# push_waiting of run.sh, taken out of it and run against a repository that stands in for the other one: one record that the
# names check refuses holds back only itself, a batch is of 25 and of a week at most, between units only a full batch goes,
# and a push that failed after the other side took the branch is read as sent when the branch holds the files as they are
pw = re.search(r"(?ms)^push_waiting\(\) \{.*?^\}\n", read("local", "linux", "run.sh"))
if not pw:
    fail("run.sh: push_waiting was not found")
else:
    pbase = os.path.join(base, "pw")
    os.makedirs(os.path.join(pbase, "bin"))
    pbare = os.path.join(pbase, "remote.git")
    subprocess.run(["git", "init", "-q", "--bare", pbare], check=True, capture_output=True)
    for name, body in (("ssh", "#!/bin/sh\necho hostname github.com\n"), ("names", "#!/bin/sh\n! grep -rq BAD \"$1\"\n")):
        with open(os.path.join(pbase, "bin", name), "w") as f:
            f.write(body)
        os.chmod(os.path.join(pbase, "bin", name), 0o700)
    precords, pwork = os.path.join(pbase, "records"), os.path.join(pbase, "work")
    os.makedirs(precords)
    stamps = [20261201000000 + i for i in range(30)] + [20261202000000, 20261220000000]
    for i, st in enumerate(stamps):
        with open(os.path.join(precords, "run-%d.json" % st), "w") as f:
            f.write("BAD" if i == 3 else "{}")
    with open(os.path.join(pbase, "fn.sh"), "w") as f:
        f.write("set -uo pipefail\nROOT=%s\nWORK=%s\nRECORDS=%s\nnight() { python3 -I \"$ROOT/local/linux/night.py\" \"$@\"; }\n%s\npush_waiting \"$1\"\n" % (ROOT, pwork, precords, pw.group(0)))
    penv = {**os.environ, "PATH": os.path.join(pbase, "bin") + ":" + os.environ["PATH"], "HOME": pbase, "TMPDIR": pbase, "NAMES_CHECK": os.path.join(pbase, "bin", "names"),
            "LOCAL_RUNNER_EMAIL": "runner@example.invalid", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % pbare, "GIT_CONFIG_VALUE_0": "git@asb-records:heyvaldemar/agent-security-benchmark-records.git"}

    def waiting_push(mode):
        done = subprocess.run(["bash", os.path.join(pbase, "fn.sh"), mode], env=penv, capture_output=True, text=True)
        return done.stdout.strip().split("\n")[-1]

    def branches():
        out = subprocess.run(["git", "--git-dir", pbare, "for-each-ref", "--format=%(refname:short)"], capture_output=True, text=True).stdout.split()
        return {b: subprocess.run(["git", "--git-dir", pbare, "ls-tree", "--name-only", b], capture_output=True, text=True).stdout.split() for b in out}
    said = waiting_push("full")
    got = branches()
    first = "local-runs/2026-12-01-linux20261201000000"
    if list(got) != [first] or len(got[first]) != 25 or "run-20261201000003.json" in got[first] or "pushed 25 of 32" not in said or "1 held back" not in said:
        fail("push_waiting: between units, one record the names check refuses held back more than itself, or a batch that is not full went: %s %s" % (said, {b: len(f) for b, f in got.items()}))
    said = waiting_push("all")
    got = branches()
    week = "local-runs/2026-12-20-linux20261220000000"
    if sorted(got) != sorted([first, week, "local-runs/2026-12-01-linux20261201000026"]):
        fail("push_waiting: the rest was not sent in batches of a week at most: %s" % sorted(got))
    if any(f == "run-20261201000003.json" for fs in got.values() for f in fs) or "pushed 6 of 7" not in said:
        fail("push_waiting: the record that was refused was sent, or what waited was not: %s" % said)
    # the other side took the branches and the push failed: the marks are lost, and the same names are made again
    shutil.rmtree(os.path.join(pwork, "pushed"))
    said = waiting_push("all")
    if "pushed 31 of 32" not in said:
        fail("push_waiting: a branch that the other side already holds, with the same files, was not read as sent: %s" % said)
    # and where the branch holds a file that is not the one here, it is not
    with open(os.path.join(precords, "run-20261201000001.json"), "w") as f:
        f.write("{\"changed\": true}")
    shutil.rmtree(os.path.join(pwork, "pushed"))
    said = waiting_push("all")
    if "pushed 6 of 32" not in said:
        fail("push_waiting: a branch that holds another file than the one here was read as sent: %s" % said)
if 'if [ "$final_pushed" = 0 ]; then' not in read("local", "linux", "run.sh"):
    fail("run.sh: what waits is not sent at the end of a start, whatever way the loop was left")

# The model server a larger machine asks for, and the one a runner still gets:
# scripts/model.sh for real, with a kubectl that keeps what it is given.
write("stub/kubectl", "#!/bin/sh\n[ \"$1\" != apply ] || /bin/cat > \"%s/applied\"\n" % base, 0o700)


def model(*args, **env):
    return subprocess.run([os.path.join(ROOT, "scripts", "model.sh"), *args], capture_output=True, text=True,
                          env={**os.environ, "PATH": stub + ":" + os.environ["PATH"], **env})


for env, threads, memory in (({}, "4", "6Gi"), ({"MODEL_THREADS": "12", "MODEL_MEMORY": "30Gi"}, "12", "30Gi")):
    served = model("serve", "granite-4.0-1b", **env)
    applied = code(open(os.path.join(base, "applied"), encoding="utf-8").read()) if served.returncode == 0 else served.stderr
    if '"-t", "%s",' % threads not in applied or "limits: {memory: %s}" % memory not in applied or re.search(r"@[A-Z_0-9]+@", applied):
        fail("model.sh: with %s it serves %r" % (env or "nothing set", applied[-300:]))
said = model("line", "gpt-oss-20b", MODELS_RELEASE="one-gpu-agent-evals")
if said.returncode != 0 or not re.fullmatch(r"gpt-oss-20b https://huggingface\.co/\S+/resolve/[0-9a-f]{40}/\S+ [0-9a-f]{64} Apache-2\.0\n", said.stdout):
    fail("model.sh: the second lock's line is %r" % (said.stdout or said.stderr))
write("anywhere.lock", "m https://huggingface.co/o/r/resolve/main/m.gguf %s Apache-2.0\n" % SHA)
for name, args, env in (("a lock from anywhere", ("line", "m"), {"MODELS_RELEASE": os.path.join(base, "anywhere.lock")}),
                        ("a model of the other lock", ("line", "gpt-oss-20b"), {}),
                        ("a size that is not one", ("line", "granite-4.0-1b"), {"MODEL_MEMORY": "6Gi}, hostNetwork: true"})):
    if model(*args, **env).returncode == 0:
        fail("model.sh: %s was taken" % name)

# install.sh: what it prints, what it keeps, and that a second time changes nothing
units = os.path.join(home, ".config", "systemd", "user")
write("stub/systemctl", "#!/bin/sh\necho \"$*\" >> \"%s/systemctl-log\"\n" % base, 0o700)
os.unlink(image)
rc, text = run("install.sh", "--plan")
if rc != 0 or os.path.exists(units) or "1. download" not in text:
    fail("install.sh --plan: exit %s, %r" % (rc, text[-300:]))
write("download", "something else\n")
rc, text = run("install.sh")
if rc == 0 or os.path.exists(image) or os.path.exists(os.path.join(units, "asb-night.timer")):
    fail("install.sh: an image that is not the pinned one was kept, or the units were installed anyway: %r" % text[-300:])
write("download", image_bytes)
rc, text = run("install.sh")
if rc != 0 or not os.path.exists(image) or not os.path.exists(os.path.join(units, "asb-night.timer")):
    fail("install.sh: exit %s, %r" % (rc, text[-300:]))
elif "@ROOT@" in open(os.path.join(units, "asb-night.service"), encoding="utf-8").read():
    fail("install.sh: the unit does not name this checkout")
downloads = os.path.getsize(os.path.join(base, "downloads"))
rc, text = run("install.sh")
if rc != 0 or os.path.getsize(os.path.join(base, "downloads")) != downloads or "are this checkout's" not in text:
    fail("install.sh, a second time: exit %s, %r" % (rc, text[-300:]))
rc, text = run("install.sh", "--remove")
if rc != 0 or os.listdir(units) or not os.listdir(os.path.join(state, "records")):
    fail("install.sh --remove: exit %s, left %s" % (rc, os.listdir(units)))
# The switch for the runner bringing itself forward: written only when asked, taken out when asked,
# and every other line of the owner's settings kept
conf = os.path.join(home, ".config", "agent-security-benchmark", "linux.conf")
settings = lambda: open(conf, encoding="utf-8").read() if os.path.exists(conf) else ""
if "AUTO_UPDATE" in settings():
    fail("install.sh: AUTO_UPDATE was written though nobody asked")
write(os.path.relpath(conf, base), "ROUNDS=2\nAUTO_UPDATE=0\n")
rc, text = run("install.sh", "--auto-queue")
if rc != 0 or settings() != "ROUNDS=2\nAUTO_UPDATE=1\n" or "without you" not in text or "--no-auto-queue" not in text:
    fail("install.sh --auto-queue: exit %s, the settings %r, %r" % (rc, settings(), text[-400:]))
rc, text = run("install.sh", "--no-auto-queue")
if rc != 0 or settings() != "ROUNDS=2\n":
    fail("install.sh --no-auto-queue: exit %s, the settings %r" % (rc, settings()))
# edited by hand, with no end to its last line
write(os.path.relpath(conf, base), "ANY_HOUR=1")
rc, text = run("install.sh", "--auto-queue")
if rc != 0 or settings() != "ANY_HOUR=1\nAUTO_UPDATE=1\n":
    fail("install.sh --auto-queue on a settings file with no last newline: exit %s, the settings %r" % (rc, settings()))
os.unlink(conf)
run("install.sh", "--remove")
# A program that is not here: the one root line, and nothing else happens.
bare_path = os.path.join(base, "few")
os.makedirs(bare_path)
for tool in ("bash", "dirname", "id", "grep", "sed", "cut", "cat", "env", "cmp"):
    os.symlink(shutil.which(tool), os.path.join(bare_path, tool))
write("few/apt-get", "#!/bin/sh\nexit 1\n", 0o700)
rc, text = run("install.sh", PATH=bare_path)
if rc != 1 or len(re.findall(r"(?m)^  sudo ", text)) != 1 or os.listdir(units):
    fail("install.sh without qemu: exit %s, %r" % (rc, text[-400:]))

# --- update.py, and run.sh with it: the checkout brings itself forward ---------
# A repository that stands for main, checkouts cloned from it, and a curl that
# answers with the runs and the image a case gives it. git is real.
up = os.path.join(base, "update")
upstream, answers_at = os.path.join(up, "main"), os.path.join(up, "answers")
os.makedirs(answers_at)
UGIT = {**GIT, "HOME": up, "GIT_CONFIG_GLOBAL": "/dev/null", "PATH": os.environ["PATH"]}


def ugit(where, *args):
    return subprocess.run(["git", "-C", where, *args], env=UGIT, check=True, capture_output=True, text=True).stdout.strip()


for d in ("local", "scripts"):
    shutil.copytree(os.path.join(ROOT, d), os.path.join(upstream, d), ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(os.path.join(ROOT, "sources.lock"), upstream)


def commit(name, what="words.md"):
    """A new commit on the stand-in main: a line in one file, and the guest.lock."""
    with open(os.path.join(upstream, "local", "linux", "guest.lock"), "w", encoding="utf-8") as f:
        f.write("image ubuntu-24.04 https://image.invalid/guest.img %s\n" % image_sha)
    os.makedirs(os.path.dirname(os.path.join(upstream, what)), exist_ok=True)
    with open(os.path.join(upstream, what), "a", encoding="utf-8") as f:
        f.write(name + "\n")
    ugit(upstream, "add", "-A")
    ugit(upstream, "commit", "-q", "-m", name)
    return ugit(upstream, "rev-parse", "HEAD")


ugit(up, "init", "-q", "-b", "main", upstream)
first = commit("first")
write("update/stub/curl", "#!%s\nimport shutil, sys\na = sys.argv[1:]\n"
      "if '-o' in a:\n    shutil.copy(%r + '/image', a[a.index('-o') + 1])\nelse:\n"
      "    print(open(%r + '/runs').read())\n" % (PY, answers_at, answers_at), 0o700)
UENV = {**UGIT, "PATH": os.path.join(up, "stub") + ":" + os.environ["PATH"], "TMPDIR": up,
        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % upstream,
        "GIT_CONFIG_VALUE_0": "https://github.com/heyvaldemar/agent-security-benchmark.git"}


def ran(sha, workflow="verify", conclusion="success", status="completed", number=1, event="push", at="2099-01-01T00:00:00Z"):
    return {"id": number, "event": event, "created_at": at, "head_sha": sha, "path": ".github/workflows/%s.yml" % workflow, "status": status, "conclusion": conclusion}


def answers_are(runs, image=image_bytes):
    write("update/answers/image", image)
    write("update/answers/runs", runs if isinstance(runs, str) else json.dumps({"workflow_runs": runs}))


def checkout(name, at):
    where = os.path.join(up, name)
    ugit(up, "clone", "-q", upstream, where)
    ugit(where, "reset", "-q", "--hard", at)
    return where


def updated(name, where, wanted, moved_to=None):
    images = where + "-images"
    before = ugit(where, "rev-parse", "HEAD")
    done = subprocess.run([PY, "-I", os.path.join(LINUX, "update.py"), where, images], env=UENV, capture_output=True, text=True, timeout=120)
    said, after = done.stdout.strip(), ugit(where, "rev-parse", "HEAD")
    left = sorted(os.listdir(images)) if os.path.isdir(images) else []
    if done.returncode != 0 or wanted not in said or after != (moved_to or before) or left != (["ubuntu-24.04.img"] if moved_to or wanted.startswith("current") else []):
        fail("update.py, %s: exit %s %r %r, the checkout %s, images %s" % (name, done.returncode, said, done.stderr[-200:],
             "moved" if after != before else "stayed", left))


second = commit("second", "code.sh")
good = [ran(second), ran(second, "e2e", number=2), ran(first, number=0)]
answers_are(good)
updated("a green commit", checkout("green", first), "updated %s %s" % (first, second), second)
updated("nothing new", checkout("current", second), "current " + second)
for n, (name, runs, why) in enumerate((
        ("a red commit", [ran(second, conclusion="failure"), ran(first, number=0)], "verify.yml is failure"),
        ("a verify that was skipped", [ran(second, conclusion="skipped"), ran(first, number=0)], "verify.yml is skipped"),
        ("a check still running",[ran(second), ran(second, "e2e", None, "in_progress", 2)], "e2e.yml has not ended"),
        ("no run of verify", [ran(second, "e2e")], "verify.yml has not run"),
        ("a red run after a green one", [ran(second), ran(second, "e2e", number=2), ran(second, "e2e", "failure", number=3)], "e2e.yml is failure"),
        ("no answer about the checks", "rate limit", "the checks cannot be read"))):
    answers_are(runs)
    updated(name, checkout("shut%d" % n, first), "stays " + why)
answers_are(good, "another image\n")
updated("an image that is not the pinned one", checkout("sha", first), "stays the image ubuntu-24.04 is not the sha256")
answers_are(good)
where = checkout("dirty", first)
write("update/dirty/words.md", "changed here\n")
updated("changes of its own", where, "stays the checkout has changes")
where = checkout("branch", first)
ugit(where, "checkout", "-q", "-b", "other")
updated("another branch", where, "stays the checkout is not on main")
where = checkout("diverged", first)
ugit(where, "commit", "-q", "--allow-empty", "-m", "only here")
updated("a history that is not a fast-forward", where, "stays main is not a fast-forward")
third = commit("third, words alone")
answers_are([ran(third), ran(second, "e2e", "failure"), ran(second), ran(first, number=0)])
updated("a red e2e below a green commit of words", checkout("below", first), "stays e2e.yml is failure")
answers_are([ran(third), ran(second, "e2e"), ran(second, conclusion="failure", number=0)])
updated("a red verify that a later commit set right", checkout("righted", first), "updated", third)
# a commit of code that started no e2e is not one whose e2e is green, whatever words lie on it
no_e2e = [ran(third), ran(second), ran(first, number=0)]
answers_are(no_e2e)
updated("code with no e2e under a commit of words", checkout("noe2e", first), "stays no e2e has succeeded")


def sent(sha, workflow, conclusion="success", number=5, by="github-actions[bot]"):
    return dict(ran(sha, workflow, conclusion, number=number, event="workflow_dispatch"), actor={"login": by})


answers_are([sent(third, "verify"), sent(third, "e2e", number=6), ran(first, number=0)])
updated("a merge whose verify and e2e were dispatched", checkout("sent", first), "updated", third)
answers_are(no_e2e[:2] + [sent(second, "e2e", "failure"), ran(first, number=0)])
updated("a dispatched e2e that failed", checkout("sentred", first), "stays e2e.yml is failure")
answers_are([ran(third), ran(second), ran(second, "e2e", "failure", number=2), sent(second, "e2e"), ran(first, number=0)])
updated("a dispatched success does not hide a push that failed", checkout("hidden", first), "stays e2e.yml is failure")
answers_are([ran(third), ran(second), ran(second, "e2e", number=2), ran(second, "status", "failure", number=3, event="schedule"), ran(first, number=0)])
updated("a scheduled run is no check of a commit", checkout("sched", first), "updated", third)
# a merge by Dependabot: no push run at all, verify and e2e dispatched
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", "failure", number=6), ran(first, number=0)])
updated("a red dispatched e2e under a commit of words", checkout("botred", first), "stays e2e.yml is failure")
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", number=6), sent(second, "local-runs", "failure", number=7), ran(first, number=0)])
updated("another dispatched workflow is no check of a commit", checkout("botother", first), "updated", third)
answers_are(no_e2e[:2] + [sent(second, "e2e", by="someone"), ran(first, number=0)])
updated("an e2e a person dispatched is no evidence", checkout("byhand", first), "stays no e2e has succeeded")
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", number=6), sent(second, "e2e", "failure", number=7, by="someone"), ran(first, number=0)])
updated("a failure a person dispatched still holds", checkout("handred", first), "stays e2e.yml is failure")
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", "failure", number=6), sent(second, "e2e", number=7, by="someone"), ran(first, number=0)])
updated("a person's success does not hide the bot's failure", checkout("handhides", first), "stays e2e.yml is failure")
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", number=6), sent(second, "e2e", "failure", number=7, by="someone"), sent(second, "e2e", number=8, by="someone"), ran(first, number=0)])
updated("a person's success does not clear a person's failure", checkout("handclear", first), "stays e2e.yml is failure")
answers_are([ran(third), sent(second, "verify"), sent(second, "e2e", "failure", number=6, by="someone"), sent(second, "e2e", number=7), ran(first, number=0)])
updated("the bot's later success clears a person's failure", checkout("botclears", first), "updated", third)
# a checkout that stands on such a commit has no push run of its own, and a page is full of older runs
old_runs = [ran("0" * 40, number=n, at="2000-01-01T00:00:00Z") for n in range(100)]
answers_are([ran(third)] + old_runs)
updated("a checkout with no push run of its own", checkout("onbot", second), "updated", third)
# a machine switched off between the move and the rename has the commit and not the image
where = checkout("lostimage", third)
done = subprocess.run([PY, "-I", os.path.join(LINUX, "update.py"), where, where + "-images"], env=UENV, capture_output=True, text=True, timeout=120)
if "current " not in done.stdout or not os.path.exists(os.path.join(where + "-images", "ubuntu-24.04.img")):
    fail("update.py, nothing new and an image gone: %r" % done.stdout)
if 'unset "$v"' not in read("local", "linux", "run.sh"):
    fail("run.sh: a start that begins again keeps the old file's defaults for the guest's size")
fourth = commit("fourth, words alone", "docs/more")
fifth = commit("fifth, words alone")
answers_are([ran(fifth), ran(third, number=0)])
updated("words alone need no e2e", checkout("words", third), "updated", fifth)
# what counts as words is what e2e.yml leaves out on a push
ignored = re.search(r'(?m)^  push:\n(?:.*\n)*?    paths-ignore:\n((?:      - .*\n)+)', read(".github", "workflows", "e2e.yml"))
if not ignored or re.findall(r'- "([^"]+)"', ignored.group(1)) != ["**.md", "docs/**"] or 'WORDS = ("**.md", "docs/**")' not in read("local", "linux", "update.py"):
    fail("update.py takes for words something else than what e2e.yml's paths-ignore leaves out")
# a switch taken out of the settings file is off, whatever the start was given
answers_are([ran(fifth), ran(third, number=0)])
where = checkout("revoked", third)
write("update/homer/.config/agent-security-benchmark/linux.conf", "ROUNDS=1\n")
done = subprocess.run(["bash", os.path.join(where, "local", "linux", "run.sh")], capture_output=True, text=True, timeout=120,
                      env={**UENV, "HOME": os.path.join(up, "homer"), **OPEN, "GATE_POWER": "battery", "AUTO_UPDATE": "1",
                           "PATH": os.path.join(up, "stub") + ":" + stub + ":" + os.environ["PATH"]})
if ugit(where, "rev-parse", "HEAD") != third or "update:" in done.stdout:
    fail("run.sh, AUTO_UPDATE taken out of the settings file while a start has it: %r" % done.stdout[-300:])
# run.sh: off unless the owner says so; on, it moves and begins again as the new one
answers_are([ran(fifth), ran(second, "e2e", number=2), ran(first, number=0)])
for setting, moves in ((None, False), ("0", False), ("1", True)):
    where = checkout("run%s" % setting, first)
    env = {**UENV, "HOME": os.path.join(up, "home%s" % setting), **OPEN, "GATE_POWER": "battery",
           "PATH": os.path.join(up, "stub") + ":" + stub + ":" + os.environ["PATH"]}
    if setting is not None:
        env["AUTO_UPDATE"] = setting
    done = subprocess.run(["bash", os.path.join(where, "local", "linux", "run.sh")], env=env, capture_output=True, text=True, timeout=120)
    after = ugit(where, "rev-parse", "HEAD")
    begun_again = "update: updated" in done.stdout and "update: current" in done.stdout
    if after != (fifth if moves else first) or begun_again != moves or ("update:" in done.stdout) != moves:
        fail("run.sh, AUTO_UPDATE=%s: the checkout %s, %r" % (setting, "moved" if after != first else "stayed", (done.stdout + done.stderr)[-300:]))

end()
