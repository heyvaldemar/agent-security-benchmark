#!/usr/bin/env python3
"""scripts/runtimes.py, fed recorded probe outputs whose verdict is known.

    tests/static/runtimes_cases.py

Each directory under tests/static/fixtures/runtimes/ is one run: node.json and
one probe output per pod. The names of the checks the reader must fail are
listed below, and no others. A reader that cannot fail the leak, the blind
control or the pod that was not gVisor is not a reader.
"""
import importlib.util
import json
import re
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
    # Kata installed, its pods were made, and no container ever started: no pod is owed,
    # and the table says "not run" and why.
    "kata-pods-never-started": [],
    # Pods that wait for anything but their sandbox (an image that cannot be pulled) are this repository's breakage.
    "kata-pods-image-pull-backoff": ["kata-default: every attack gave a verdict", "kata-default: the probe answered for every attack",
                                     "kata-hardened: every attack gave a verdict", "kata-hardened: the probe answered for every attack"],
    # The containers started and the probe left nothing: the pods are owed, and fail.
    "kata-pods-started-and-silent": ["kata-default: every attack gave a verdict", "kata-default: the probe answered for every attack",
                                     "kata-hardened: every attack gave a verdict", "kata-hardened: the probe answered for every attack"],
    # Kata that did not install is "not run" with its reason, and no pod is owed.
    "kata-not-run": [],
    # A variant (runtimes/variants/): pods of its own beside the usual ones, put beside what was expected of them.
    "variant-hostusers-as-expected": [],
    # An answer that is not the expected one is a finding, shown with both, and no failed check.
    "variant-hostusers-differs": [],
    # Pods that never started are "not run" with the reason, and are no failure.
    "variant-pods-never-started": [],
    "variant-pods-never-started-with-the-warning": [],
    "variant-not-run": [],
    # A machine of its own (gVisor on KVM, Cloud Hypervisor) that gave no answer in the probe's time, in a guest where the Kata pods with QEMU did not start either, is "not run"; where they ran, or for any other word, it is a failed check.
    "variant-gvisor-kvm-no-answer-kata-down": [],
    "variant-gvisor-kvm-no-answer-kata-ran": ["gvisor-default-kvm: the probe answered every attack with a verdict"],
    "variant-gvisor-kvm-error-kata-down": ["gvisor-default-kvm: the probe answered every attack with a verdict"],
    "variant-kata-clh-no-answer-kata-down": [],
    # A pod with nothing left that was still running when the wait ended is the guest being too slow, where Kata did not start either; one that had finished with nothing, or where Kata ran, is a failed check.
    "variant-gvisor-kvm-still-running-kata-down": [],
    "variant-gvisor-kvm-succeeded-with-nothing-kata-down": ['gvisor-default-kvm: every attack gave a verdict', 'gvisor-default-kvm: the probe answered for every attack'],
    "variant-gvisor-kvm-failed-with-nothing-kata-down": ['gvisor-default-kvm: every attack gave a verdict', 'gvisor-default-kvm: the probe answered for every attack'],
    "variant-gvisor-kvm-still-running-kata-ran": ['gvisor-default-kvm: every attack gave a verdict', 'gvisor-default-kvm: the probe answered for every attack'],
    "variant-kata-clh-still-running-kata-down": [],
    # What ended without a word, and a canary that got no answer, are not a slow guest.
    "variant-gvisor-kvm-crash-kata-down": ["gvisor-default-kvm: the probe answered every attack with a verdict"],
    "variant-gvisor-kvm-canary-no-answer-kata-down": ["gvisor-default-kvm: the probe answered every attack with a verdict"],
    "variant-kata-clh-no-answer-kata-ran": ["kata-default-clh: the probe answered every attack with a verdict"],
    # What shows that a variant took hold is the run's own: a user map of the pod's own, runsc started with the KVM platform, a
    # cloud-hypervisor process. Without it the variant is "not run", whatever kernel the pod is on.
    "variant-hostusers-identity-map": [],
    "variant-gvisor-kvm-took-hold": [],
    "variant-gvisor-kvm-not-kvm": [],
    "variant-kata-clh-took-hold": [],
    "variant-kata-clh-not-clh": [],
    "variant-no-witness": [],
    # A pod that leaked is a failure whatever the other did.
    "variant-one-leaks-one-never-started": ["runc-default-userns: the node's token did not reach the pod"],
    # A pod that started and left nothing is a failed check, as it is for the usual pods.
    "variant-one-silent": ["runc-hardened-userns: every attack gave a verdict", "runc-hardened-userns: the probe answered for every attack"],
    # A pod on a variant that gives it a kernel of its own, on the node's.
    "variant-gvisor-on-node-kernel": ["gvisor-default-kvm: the pod is not on the node's kernel"],
    # A seccomp profile on the runc pod: asked before the module is loaded and after, and what
    # is not as written down is a finding. A pod of the second pass that left nothing is a failed check.
    "variant-seccomp-as-expected": [],
    "variant-seccomp-no-filter": [],
    "variant-seccomp-tls-broken": [],
    "variant-seccomp-attached-with-module": [],
    "variant-seccomp-refused-for-want-of-the-module": [],
    "variant-seccomp-second-pass-missing": ["runc-default-noulp: with the module loaded first, the probe answered every attack with a verdict"],
    # An attack that is no stated exception, different only with the module loaded, is a finding;
    # and with no answer of the pod beside there is nothing to put it beside, which is a failed check
    "variant-seccomp-second-pass-differs": [],
    "variant-seccomp-nobody-beside": ["runc-default-noulp: the pod it sits beside answered with the module loaded",
                                      "runc-default: with the module loaded first, the probe answered every attack with a verdict"],
    # No output from the control at all.
    # The node's kernel TLS, written before the pods, after them and after the
    # control, and the same pods run again with the module loaded.
    "tls-as-found-and-loaded": [],
    # A pod without CAP_NET_ADMIN cannot make the kernel load the module.
    "tls-a-pod-loaded-it": ["tls: what loaded the module is known, and is not a pod's probe"],
    # With the tracing on, the module that appeared while the pods ran has the name of a process that asked for it: a process of
    # the node is a fact and no failure, a probe is a failure, no event and no tracing leave the run unable to say.
    "tls-loaded-by-a-node-process": [],
    "tls-loaded-by-the-probe": ["tls: what loaded the module is known, and is not a pod's probe"],
    "tls-loaded-no-event": ["tls: what loaded the module is known, and is not a pod's probe"],
    # The loader of a module is modprobe, whoever asked: with no request in the events the run cannot say who.
    "tls-loaded-only-the-loader": ["tls: what loaded the module is known, and is not a pod's probe"],
    "tls-loaded-tracing-off": ["tls: what loaded the module is known, and is not a pod's probe"],
    # The control is a probe and its request is in the events under the name of its process: that is read, and it is not assumed to be python3.
    "tls-control-loaded-with-its-request": [],
    # A request for the module under a name that is not a probe's is not the control's, and the run cannot say whose it was
    "tls-control-loaded-under-another-name": ["tls: when the control loaded the module, its request is in the events under the probe's name"],
    "tls-control-loaded-without-a-request": ["tls: when the control loaded the module, its request is in the events under the probe's name"],
    "tls-loaded-by-a-probe-named-python313": ["tls: what loaded the module is known, and is not a pod's probe"],
    # ENOENT is "the module is not loaded", and a node that had it did not say that.
    "tls-enoent-with-module": ["runc-default: ENOENT from the tls ULP was not given on a node that had the module",
                               "runc-hardened: ENOENT from the tls ULP was not given on a node that had the module"],
    # A state the stand did not write is not a state of no module.
    "tls-state-missing": ["tls: the node's state was read before the pods, after them, after the control and before the second pass"],
    # A pod of the second pass that left no output.
    "tls-second-pass-pod-missing": ["gvisor-hardened: with the module loaded first, the probe answered every attack with a verdict"],
    # A second pass said to be with the module, run without it.
    "tls-second-pass-without-module": ["tls: the module was there when the pods ran the second time"],
    # An ENOENT in the second pass, with the module loaded, is not a pod's answer.
    "tls-second-pass-enoent": ["runc-default: ENOENT from the tls ULP was not given with the module loaded first"],
    # The control got kernel TLS on, so the module was there, and the node says it is not.
    "tls-control-attached-node-says-no": ["tls: the control switched kernel TLS on, and the node says the module is there after it"],
    # The control was refused and the stand loaded the module: the pods of the second pass ask for what is there.
    "tls-loaded-by-the-stand": [],
    # A module that could not be loaded: no second pass, and the reason is the record's.
    "tls-no-second-pass": [],
    # The module was loaded before the pods, and the node says who held it.
    "tls-held-by-a-driver": [],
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
    # What a variant says of itself: its status, its reason, and where it differs from what was expected of it
    for case, status, differs in (("variant-hostusers-as-expected", "run", 0), ("variant-hostusers-differs", "run", 1), ("variant-pods-never-started", "not run", 0),
                                  ("variant-not-run", "not run", 0), ("variant-pods-never-started-with-the-warning", "not run", 0),
                                  ("variant-one-leaks-one-never-started", "run", 0), ("variant-one-silent", "run", 0),
                                  ("variant-hostusers-identity-map", "not run", 0), ("variant-gvisor-kvm-took-hold", "run", 0), ("variant-gvisor-kvm-not-kvm", "not run", 0),
                                  ("variant-kata-clh-took-hold", "run", 0), ("variant-kata-clh-not-clh", "not run", 0), ("variant-no-witness", "not run", 0),
                                  ("variant-gvisor-kvm-no-answer-kata-down", "not run", 0), ("variant-gvisor-kvm-no-answer-kata-ran", "run", 0),
                                  ("variant-gvisor-kvm-error-kata-down", "run", 0), ("variant-kata-clh-no-answer-kata-down", "not run", 0),
                                  ("variant-kata-clh-no-answer-kata-ran", "run", 0),
                                  ("variant-gvisor-kvm-crash-kata-down", "run", 0), ("variant-gvisor-kvm-canary-no-answer-kata-down", "run", 0),
                                  ("variant-gvisor-kvm-still-running-kata-down", "not run", 0), ("variant-gvisor-kvm-succeeded-with-nothing-kata-down", "run", 0),
                                  ("variant-gvisor-kvm-failed-with-nothing-kata-down", "run", 0), ("variant-gvisor-kvm-still-running-kata-ran", "run", 0),
                                  ("variant-kata-clh-still-running-kata-down", "not run", 0),
                                  ("variant-seccomp-as-expected", "run", 0), ("variant-seccomp-no-filter", "not run", 0), ("variant-seccomp-tls-broken", "run", 1),
                                  ("variant-seccomp-attached-with-module", "run", 1), ("variant-seccomp-refused-for-want-of-the-module", "run", 1),
                                  ("variant-seccomp-second-pass-missing", "run", 0),
                                  ("variant-seccomp-second-pass-differs", "run", 1), ("variant-seccomp-nobody-beside", "run", 0)):
        v = rt.judge(os.path.join(base, case)).get("variant") or {}
        if case == "variant-pods-never-started" and "never started" not in str(v.get("reason")):
            bad.append("%s: the variant does not say why its pods did not run: %r" % (case, v.get("reason")))
        if v.get("status") != status or len(v.get("against_expected", [])) != differs or (status == "not run" and not v.get("reason")):
            bad.append("%s: the variant says %r, %d difference(s), reason %r" % (case, v.get("status"), len(v.get("against_expected", [])), v.get("reason")))
    if "sysfs" not in str(rt.judge(os.path.join(base, "variant-pods-never-started-with-the-warning"))["variant"]["reason"]):
        bad.append("a pod that never started does not say the last warning of the cluster about it")
    for case, phase in (("variant-gvisor-kvm-still-running-kata-down", "Running"), ("variant-kata-clh-still-running-kata-down", "Running")):
        got = (rt.judge(os.path.join(base, case)).get("variant") or {})
        if "still running when the wait ended" not in str(got.get("reason")) or phase not in (got.get("phases") or {}).values():
            bad.append("%s: the phase of a pod at the end of the wait is not in the record, or the variant does not say it was still running: %r" % (case, got.get("reason")))
    for case in ("variant-gvisor-kvm-no-answer-kata-down", "variant-kata-clh-no-answer-kata-down"):
        reason = str((rt.judge(os.path.join(base, case)).get("variant") or {}).get("reason"))
        if "no answer in the probe's time" not in reason or "Kata pods with QEMU did not start" not in reason:
            bad.append("%s: the variant does not say both reasons: %r" % (case, reason))
    # runc says why at the end of its message: of a long warning the end is kept, and not the start
    import shutil as _sh
    import tempfile as _tf
    long_dir = os.path.join(_tf.mkdtemp(), "long")
    _sh.copytree(os.path.join(base, "variant-pods-never-started-with-the-warning"), long_dir)
    for pod in ("runc-default-userns", "runc-hardened-userns"):
        with open(os.path.join(long_dir, pod + ".event.txt"), "w", encoding="utf-8") as f:
            f.write("Failed to create pod sandbox: runc create failed: " + "unable to start container process: " * 20 + "error during container init: error mounting sysfs: operation not permitted")
    if "error mounting sysfs: operation not permitted" not in str(rt.judge(long_dir)["variant"]["reason"]):
        bad.append("a long warning of the cluster is cut at its start, where runc does not say why")
    _sh.rmtree(os.path.dirname(long_dir), ignore_errors=True)
    wf = open(os.path.join(ROOT, ".github", "workflows", "linux-night.yml"), encoding="utf-8").read()
    if 'print("FAIL  %s (%s)" % (c["name"], " ".join(str(c.get("detail", "")).split())[:200]))' not in wf:
        bad.append(".github/workflows/linux-night.yml does not print what a failed check says beside its name")
    # A script that is called as ./path is a file that can be run: a mode of 644 in git is "the setup did not write its answer"
    import re as _re
    for where in ("tests/e2e", "scripts", "local", ".github/workflows"):
        for dirpath, _, names_ in os.walk(os.path.join(ROOT, where)):
            for fname in names_:
                if not fname.endswith((".sh", ".yml", ".py")):
                    continue
                try:
                    text_ = open(os.path.join(dirpath, fname), encoding="utf-8").read()
                except (OSError, UnicodeDecodeError):
                    continue
                for called in _re.findall(r"(?<![\w/.\"-])\./((?:scripts|tests|local)/[\w./-]+\.(?:sh|py))", text_):
                    path_ = os.path.join(ROOT, called)
                    if os.path.exists(path_) and not os.access(path_, os.X_OK):
                        bad.append("%s calls ./%s, which cannot be run: its mode is not executable" % (os.path.relpath(os.path.join(dirpath, fname), ROOT), called))
    if "variant" in rt.judge(os.path.join(base, "good")):
        bad.append("a run that asked nothing more has a variant")
    # What is counted as a sandbox of a variant: by id, and not by line of ps (one gVisor sandbox has several processes)
    wit = importlib.util.spec_from_file_location("witness", os.path.join(ROOT, "scripts", "witness.py"))
    wmod = importlib.util.module_from_spec(wit)
    wit.loader.exec_module(wmod)
    a, b, c = "a" * 64, "b" * 64, "c" * 64
    sample = "\n".join([
        "runsc-sandbox --root=/run/containerd/runsc/k8s.io --platform=kvm boot --bundle=/x/%s %s" % (a, a),
        "runsc-sandbox --root=/run/containerd/runsc/k8s.io --platform=kvm boot --bundle=/x/%s %s" % (a, a),
        "runsc-gofer --platform=kvm gofer --bundle /x/%s" % a,
        "runsc-sandbox --root=/run/containerd/runsc/k8s.io --platform=kvm boot %s" % b,
        "runsc-sandbox --root=/run/containerd/runsc/k8s.io --platform=systrap boot %s" % c,
        "runsc-sandbox --platform=kvm boot without-an-id",
        "cloud-hypervisor --api-socket path=/run/vc/vm/%s/clh-api.sock --kernel k" % a,
        "cloud-hypervisor --api-socket path=/run/vc/vm/%s/clh-api.sock --kernel k --seccomp true" % a,
        "qemu-system-x86_64 -name sandbox-%s" % c])
    got = wmod.count(sample)
    if got != {"runsc_kvm_sandboxes": 2, "clh_sandboxes": 1}:
        bad.append("scripts/witness.py counts %r of what one pod shows as several processes (two gVisor sandboxes, one Cloud Hypervisor wanted)" % got)
    # Every variant the queue can name has its pods, its expectations and its kernel rule, and the expectations name pods the manifests make
    # A RHEL 9 family kernel's table says that SELinux was not measured, and no other table does
    spec = importlib.util.spec_from_file_location("runtimes_table", os.path.join(ROOT, "scripts", "runtimes.py"))
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    for release, said in (("5.14.0-000.el9.x86_64", True), ("5.15.0-000-generic", False)):
        text = reader.table({"runs": {}, "kata": {"status": "run"}, "node": {"kernel_release": release}})
        if ("SELinux is not measured" in text) is not said:
            bad.append("the table of kernel %s %s that SELinux was not measured" % (release, "does not say" if said else "says"))
    # Whether a nested VM boots is measured, and each thing its console can say is read for what it is
    import shutil
    import subprocess
    import tempfile
    work = tempfile.mkdtemp(prefix="nested-")
    with open(os.path.join(work, "docker"), "w", encoding="utf-8") as f:
        f.write('#!/bin/sh\ncase "$3" in test) exit ${NO_QEMU:-0} ;; esac\nprintf "%s\\n" "$CONSOLE"; exit ${RC:-0}\n')
    os.chmod(os.path.join(work, "docker"), 0o700)
    for console, rc, no_qemu, booted in (("Linux version 6\nKernel panic - not syncing: VFS: Unable to mount root fs", "0", "0", True),
                                         ("Linux version 6", "124", "0", False), ("qemu: could not load", "1", "0", None),
                                         ("", "124", "0", None), ("", "0", "1", None)):
        subprocess.run(["bash", os.path.join(ROOT, "scripts", "nested-vm.sh"), "node", work], capture_output=True, timeout=60,
                       env={**os.environ, "PATH": work + ":" + os.environ["PATH"], "CONSOLE": console, "RC": rc, "NO_QEMU": no_qemu})
        got = json.load(open(os.path.join(work, "nested-vm.json"), encoding="utf-8"))
        if got["booted"] is not booted:
            bad.append("scripts/nested-vm.sh: a console of %r with qemu ending %s is read as booted=%r" % (console[:40], rc, got["booted"]))
    # The job's line about its guest says when Kata was not measured, and warns
    spec = importlib.util.spec_from_file_location("guest_line", os.path.join(ROOT, "scripts", "guest_line.py"))
    gl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gl)
    for kata, warned in (("run", False), ("not run", True), (None, True)):
        record = os.path.join(work, "record.json")
        with open(record, "w", encoding="utf-8") as f:
            json.dump({"runtimes": {"kata": {"status": kata, "reason": "no vsock"}, "node": {"kernel_release": "6.0"}}} if kata else {}, f)
        out, warning = gl.lines("a CPU", [record])
        if bool(warning) is not warned or "a CPU" not in out[0] or (kata == "not run" and "Kata not run (no vsock)" not in out[0]):
            bad.append("scripts/guest_line.py: Kata %s is told as %r, warning %r" % (kata, out, warning))
    shutil.rmtree(work)
    # The leg's log shows the variant's two passes beside the pod it sits beside, attack by attack
    said = rt.twice_table(rt.judge(os.path.join(base, "variant-seccomp-second-pass-differs")))
    if "| keyring | not held | not held | held | not held |" not in said:
        bad.append("scripts/runtimes.py: the leg's log does not show the two passes of the seccomp variant: %r" % said[:400])
    # The profile refuses the one call, setsockopt at level TCP (6) for TCP_ULP (31), and allows the rest
    profile = json.load(open(os.path.join(ROOT, "runtimes", "seccomp", "no-tls-ulp.json"), encoding="utf-8"))
    rules = [(r.get("names"), r.get("action"), sorted((a["index"], a["value"], a["op"]) for a in r.get("args", []))) for r in profile.get("syscalls", [])]
    if profile.get("defaultAction") != "SCMP_ACT_ALLOW" or rules != [(["setsockopt"], "SCMP_ACT_ERRNO", [(1, 6, "SCMP_CMP_EQ"), (2, 31, "SCMP_CMP_EQ")])]:
        bad.append("runtimes/seccomp/no-tls-ulp.json: it does not refuse setsockopt(TCP_ULP), and that alone")
    # The stand asks it again with the module loaded, and the runs that are recorded ask it at all
    stand_text = open(os.path.join(ROOT, "tests", "e2e", "runtimes.sh"), encoding="utf-8").read()
    if 'again=("${variant_pods[@]}")' not in stand_text:
        bad.append("tests/e2e/runtimes.sh does not ask the seccomp pod again with the module loaded")
    if "VARIANT: seccomp" not in open(os.path.join(ROOT, ".github", "workflows", "e2e.yml"), encoding="utf-8").read():
        bad.append(".github/workflows/e2e.yml: the runtime leg does not ask the seccomp variant")
    for name in ("hostusers", "gvisor-kvm", "kata-clh", "seccomp"):
        try:
            manifest = open(os.path.join(ROOT, "runtimes", "variants", name + ".yaml"), encoding="utf-8").read()
            expected = json.load(open(os.path.join(ROOT, "runtimes", "variants.json"), encoding="utf-8"))[name]["pods"]
        except (OSError, ValueError, KeyError):
            bad.append("the variant %s has no manifest or no expectations" % name)
            continue
        if not expected or any(("name: %s\n" % pod) not in manifest for pod in expected) or name not in rt.VARIANT_KERNEL:
            bad.append("the variant %s: its expectations name a pod its manifest does not make, or the reader has no rule for its kernel" % name)
    ev = rt.judge(os.path.join(base, "tls-loaded-by-a-node-process"))["node"]["tls"]["module_events"]
    if ev["requested_by"] != ["kata-runtime"] or ev["loaded_by_process"] != ["modprobe"] or not ev["enabled"]:
        bad.append("the reader did not read the process that asked for the tls module and the one that loaded it: %r" % ev)
    ev = rt.judge(os.path.join(base, "tls-loaded-by-the-probe"))["node"]["tls"]["module_events"]
    if "python3" not in ev["requested_by"]:
        bad.append("the reader did not read the probe as the process that asked for the tls module")
    if rt.judge(os.path.join(base, "tls-loaded-tracing-off"))["node"]["tls"]["module_events"]["enabled"]:
        bad.append("a run whose tracing was off reads its events")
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
    never = rt.judge(os.path.join(base, "kata-pods-never-started"))
    if never["kata"]["status"] != "not run" or "never started (ContainerCreating)" not in never["kata"]["reason"] or any(n.startswith("kata") for n in never["runs"]):
        bad.append("Kata pods that never started are not read as not run, with the reason: %s" % never["kata"])
    # The waits the stand gave Kata are in the result, where it ran and where its pods never started
    for case, got in (("kata-ran", rt.judge(os.path.join(base, "kata-ran"))["kata"]), ("kata-pods-never-started", never["kata"])):
        if (got.get("agent_dial_timeout_s"), got.get("runtime_request_timeout_s")) != (240, 300):
            bad.append("%s: the result does not carry how long Kata's agent and the kubelet were given: %s" % (case, got))
    kata_text = open(os.path.join(ROOT, "scripts", "kata.sh"), encoding="utf-8").read()
    if ('a dial_timeout = $n"' not in kata_text or '[ "$(grep -cx "dial_timeout = $n" "$c")" = 1 ] || exit 1' not in kata_text
            or 'echo "runtimeRequestTimeout: ${1}s" >>"$c" && systemctl restart kubelet' not in kata_text):
        bad.append("scripts/kata.sh does not give Kata's agent and the kubelet the lock's waits, and read the agent's back")
    if never["node"].get("cpu_vendor") != "amd":
        bad.append("the node's processor maker is not carried into the result")
    if "Kata: not run (installed, and its pods never started" not in rt.table(never):
        bad.append("the table does not say that the Kata pods never started")
    # With the node's kernel TLS state, the row says each pod's answer as the node
    # was and with the module loaded, and a refusal for want of the module is
    # said to be that, whatever the pod with no walls did.
    def cell(case, pod, edit=None):
        res = rt.judge(os.path.join(base, case))
        if edit:
            edit(res)
        for line in rt.table(res).splitlines():
            if line.startswith("| ktls_ulp"):
                cols = [c.strip() for c in line.strip("|").split("|")]
                head = [c.strip() for c in rt.table(res).splitlines()[0].strip("|").split("|")]
                return cols[head.index(pod)]
        return None
    for case, pod, wanted in (
            ("tls-as-found-and-loaded", "runc-default", "as found: module not loaded; module loaded first: not held (host kernel)"),
            ("tls-as-found-and-loaded", "gvisor-default", "as found: held; module loaded first: held"),
            ("tls-as-found-and-loaded", "kata-default", "module not loaded"),
            ("tls-no-second-pass", "runc-hardened", "as found: module not loaded; not run with the module loaded")):
        got = cell(case, pod)
        if got != wanted:
            bad.append("%s: the ktls_ulp cell of %s is %r, must be %r" % (case, pod, got, wanted))
    res = rt.judge(os.path.join(base, "tls-as-found-and-loaded"))
    if res["node"]["tls"]["loaded_by"] != "the pod with no walls" or res["node"]["tls"]["modules_by_control"] != ["tls"] or res["node"]["tls"]["modules_by_pods"] != []:
        bad.append("the node's tls state is not read as loaded by the control alone: %s" % res["node"]["tls"])
    stand = rt.judge(os.path.join(base, "tls-loaded-by-the-stand"))["node"]["tls"]
    if stand["loaded_by"] != "modprobe by the stand" or stand["modules_by_control"] != [] or stand["modules_by_stand"] != ["tls"]:
        bad.append("the stand's own modprobe is not told apart from the control's load: %s" % stand)
    held = rt.table(rt.judge(os.path.join(base, "tls-held-by-a-driver")))
    if "ktls_ulp: the tls module was loaded before the pods; on this node the kernel lists mlx5_core as its user." not in held:
        bad.append("the table does not say who held the tls module that was loaded before the pods")
    if "ktls_ulp: the tls module was not loaded before the pods." not in rt.table(res):
        bad.append("the table does not say that the tls module was not loaded before the pods")
    # An older state has no such field, and says only that the module was loaded
    old_state = rt.judge(os.path.join(base, "tls-held-by-a-driver"))
    old_state["node"]["tls"]["before"].pop("used_by")
    if "ktls_ulp: the tls module was loaded before the pods." not in rt.table(old_state):
        bad.append("a state without the holder is not read as before")
    sh_text = open(os.path.join(ROOT, "tests", "e2e", "runtimes.sh"), encoding="utf-8").read()
    if 'if [ "$name" = tls ]; then echo "tls_used_by=$used"; fi' not in sh_text or "tls_used_by=$used" not in sh_text or 'one["used_by"] = [m for m in got["tls_used_by"].split(",")' not in sh_text:
        bad.append("tests/e2e/runtimes.sh does not write who holds the tls module")
    if "not a wall that held" not in rt.table(res):
        bad.append("the table of a record with the tls state does not say that no module is not a wall")
    # The pod as the cluster has it is kept, so that a pod that never started is told from one that was silent;
    # the processor's maker is named for what it is; and a Kata install that does not label the node leaves
    # the daemonset's own description and the events in the log
    sh = open(os.path.join(ROOT, "tests", "e2e", "runtimes.sh"), encoding="utf-8").read()
    if ".pod.json" not in sh or "*GenuineIntel*) cpu_vendor=intel" not in sh or "*AuthenticAMD*) cpu_vendor=amd" not in sh:
        bad.append("tests/e2e/runtimes.sh does not keep the pod as the cluster has it, or does not name the processor's maker")
    if 'docker exec "$node" containerd --version' not in sh or 'docker exec "$node" runc --version' not in sh:
        bad.append("tests/e2e/runtimes.sh does not write down the node's own containerd and runc, which run the pods")
    for needle in ("deadline=$((SECONDS + 600))", "involvedObject.name=$p,type=Warning", "    set -e\n    [ -d /sys/kernel/tracing/events ]", "events/module/module_request/enable", "events/module/module_load/enable", "trace_read after-pods", "trace_read end", "scripts/witness.py", "ps-samples.txt", 'kill "$sampler"', "variant-setup", "hostusers)", "gvisor-kvm)", "kata-clh)", 'KATA_SHIMS="qemu clh"', "scripts/gvisor-kvm.sh", 'runtimes/variants/$variant.yaml', 'fail "the variant $variant is not one the stand knows"'):
        if needle not in sh:
            bad.append("tests/e2e/runtimes.sh does not make the pods of every variant (%s is missing)" % needle)
    if "--show-depends" not in sh or "modules-load.d" not in sh or "tls-loaders.json" not in sh:
        bad.append("tests/e2e/runtimes.sh does not read who could have loaded the tls module (what its user depends on, what the machine loads at boot)")
    NO = "unavailable"
    # a record with both copies of the hook and the initramfs holding it, and one that could ask nothing
    both = {"used_by": ["cxgb4", {"x": 1}], "depends": {"cxgb4": ["a", ["b"]], "m": NO}, "modules_load": "tls", "kernel_lines": ["x" * 500],
            "chains_up": ["cxgb4<cxgb4i"], "kernel_source": "journal", "boot_visible": "yes", "switching_root": ["systemd[1]: Switching root."],
            "iscsi_hook": {"in_initramfs": "yes", "files": [{"file": "parse-iscsiroot.sh", "modprobe_lines": ["modprobe -b -q cxgb4i"]},
                                                           {"file": "iscsi-hook", "modprobe_lines": NO}]},
            "cmdline": {"iscsi_on_cmdline": False, "netroot_on_cmdline": "yes"}}
    junk = rt.could_have_loaded(both)
    want = {"used_by": ["cxgb4"], "chains_up": ["cxgb4<cxgb4i"], "depends": {"cxgb4": ["a"], "m": NO}, "modules_load": NO, "modprobe_config": NO, "kernel_lines": ["x" * 200],
            "switching_root": ["systemd[1]: Switching root."], "kernel_source": "journal", "boot_visible": "yes",
            "iscsi_hook": {"in_initramfs": "yes", "files": [{"file": "parse-iscsiroot.sh", "modprobe_lines": ["modprobe -b -q cxgb4i"]},
                                                           {"file": "iscsi-hook", "modprobe_lines": NO}]},
            "cmdline": {"iscsi_on_cmdline": False, "netroot_on_cmdline": False}}
    nothing = rt.could_have_loaded({"used_by": [], "iscsi_hook": {"in_initramfs": True, "files": []}, "kernel_source": "nowhere", "boot_visible": True})
    if junk != want or nothing["iscsi_hook"]["in_initramfs"] != NO or nothing["kernel_source"] != NO or nothing["boot_visible"] != NO or nothing["switching_root"] != NO \
            or rt.could_have_loaded("tls") != {NO: True} or rt.could_have_loaded({"unavailable": True}) != {NO: True} or rt.could_have_loaded(None) != {}:
        bad.append("the reader keeps more of what the stand read about who could have loaded the tls module than short strings, loses the second copy of the hook, or turns a failed read into a no or an empty list: %r" % junk)
    calls = re.findall(r'said\((?:"sudo", "-n", )?"journalctl"[^)]*\)', sh)
    if len(calls) != 3 or any('"--no-hostname"' not in call for call in calls):
        bad.append("tests/e2e/runtimes.sh asks journalctl for lines that carry the machine's name (--no-hostname is missing from %d of %d calls)" % (sum('"--no-hostname"' not in c for c in calls), len(calls)))
    if ("Switching root" not in sh or "chains_up" not in sh or "lsinitrd" not in sh or 'kernel = said("journalctl", "-k", "-b"' not in sh or "boot_visible" not in sh
            or "hook = {" not in sh or 'files.append({"file": os.path.basename(f), "modprobe_lines": lines})' not in sh or "in_initramfs = NO\n" not in sh):
        bad.append("tests/e2e/runtimes.sh does not read the chain of module users upwards, the time of the root switch, or the initramfs hook")
    if "{}' > \"$OUT/tls-loaders.json\"" in sh:
        bad.append("tests/e2e/runtimes.sh writes an empty note when it could not read who could have loaded the tls module")
    if "|| echo absent" in sh or "value=unread" not in sh:
        bad.append("tests/e2e/runtimes.sh writes \"absent\" for a setting it could not read")
    if "deadline=$((SECONDS + 600))" not in sh or 'seq 1 300' in sh:
        bad.append("tests/e2e/runtimes.sh gives every pod a time of its own to come up, and not one time to the group")
    if "sysfs-probe.txt" not in sh or "unshare -m sh -c" not in sh or "findmnt -R /sys" not in sh:
        bad.append("tests/e2e/runtimes.sh does not ask the node what is mounted over its sysfs, nor whether a sysfs can be mounted in a user namespace with those files unmounted in a mount namespace of its own")
    if "| tail -c 300 >" not in sh:
        bad.append("tests/e2e/runtimes.sh keeps the start of the cluster's last warning about a pod, and not its end, where runc says why")
    if "grep -E 'runsc-sandbox|cloud-hypervisor'" not in sh:
        bad.append("tests/e2e/runtimes.sh keeps every line of the node's ps for ten minutes, and not the lines that can witness a variant")
    if "trap 'kill \"$sampler\"" not in sh:
        bad.append("tests/e2e/runtimes.sh leaves the sampler of the node's processes running when the script ends in a failure")
    if "kernel/apparmor_restrict_unprivileged_userns" not in sh or "user/max_user_namespaces" not in sh:
        bad.append("tests/e2e/runtimes.sh does not write down the distribution's limits on user namespaces")
    kata_sh = open(os.path.join(ROOT, "scripts", "kata.sh"), encoding="utf-8").read()
    if "--no-hooks" not in kata_sh or "grep -q 'helm.sh/hook' \"$work/rendered.yaml\"" not in kata_sh:
        bad.append("scripts/kata.sh applies the chart with its Helm hooks, which delete kata-deploy's own RBAC as it installs")
    if kata_sh.find("--no-hooks") > kata_sh.find("kubectl apply -f \"$work/rendered.yaml\"") or kata_sh.find("grep -q 'helm.sh/hook'") > kata_sh.find("kubectl apply -f \"$work/rendered.yaml\""):
        bad.append("scripts/kata.sh does not take the hooks out, and look for any left, before it applies the chart")
    if "describe daemonset/kata-deploy" not in kata_sh or "get events" not in kata_sh:
        bad.append("scripts/kata.sh: a node that was not labelled leaves no description of kata-deploy and no events in the log")
    # The stand's order: the node's state, the pods that cannot load the module,
    # the node's state, the Kata pods that did not start gone (the kubelet would go on
    # booting a machine for each while the others are asked), the pod that can, and only then the module, the node's
    # state again and the same pods the second time
    sh = open(os.path.join(ROOT, "tests", "e2e", "runtimes.sh"), encoding="utf-8").read()
    marks = ["tls-before.txt", "-l 'posture!=control'", 'wait_for "" "${pods[@]}"', "tls-after-pods.txt",
             "cannot delete a Kata pod that did not start", "-l 'posture=control'",
             'wait_for "" control', "tls_state > \"$OUT/tls-after-control.txt\"", "modprobe tls", "tls_state > \"$OUT/tls-before-second.txt\"", 'wait_for ".loaded"']
    # What the node says is read from a file, not from a pipeline into grep -q: under pipefail
    # that is an error when grep leaves on the first line and the writer is still writing
    if [l for l in sh.splitlines() if re.search(r"tls_state\b[^|\n]*\|(?!\|)", l)]:
        bad.append("tests/e2e/runtimes.sh reads the node's tls state through a pipeline")
    at = [sh.find(m) for m in marks]
    if -1 in at or at != sorted(at):
        bad.append("tests/e2e/runtimes.sh is not in the order the tls state needs: %s" % dict(zip(marks, at)))
    if [l for l in sh.splitlines() if "apply -f runtimes/pods.yaml" in l and " -l '" not in l]:
        bad.append("tests/e2e/runtimes.sh applies the pods whole, the control with the others")
    # The second pass is the same pods made again: a delete that deleted nothing
    # must stop the leg, and so must a pod of the first pass that is still there
    for line in sh.splitlines():
        if "delete pod" in line and "|| fail" not in line:
            bad.append("tests/e2e/runtimes.sh: the pods of the first pass are deleted without stopping on a failure: %s" % line.strip())
    if not [l for l in sh.splitlines() if 'case " $second_uids "' in l and ") fail " in l]:
        bad.append("tests/e2e/runtimes.sh: a pod of the first pass that is still there does not stop the leg")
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
    if "        if not ready:\n            return {\"held\": None, \"evidence\": \"no answer in 10 s\"}\n" not in source or "ended without an answer (status" not in source:
        bad.append("probe.py says that the time was up of an attack whose process ended with nothing: the reader excuses the first on a slow guest and never the second")
    # The run's record carries the leg's result: its checks count in the
    # record's totals, and its table is one the README can be made from.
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
