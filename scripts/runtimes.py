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
import re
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


def pod_phase(d, pod):
    """The phase the cluster gave a pod when the wait for it ended, or "" where the stand has no description of it."""
    try:
        status = load(d, pod + ".pod.json").get("status", {})
        phase = status.get("phase") if isinstance(status, dict) else ""
    except (OSError, ValueError, AttributeError):
        return ""
    return phase if isinstance(phase, str) else ""


def never_started(d, pod):
    """Why a pod's container never started, from the pod as the cluster had it
    at the end, or None. A pod that was created and sat in ContainerCreating
    has said nothing about any wall, and a pod that started and said nothing
    has: the first is "not run" and the second a failure. A pod we have no
    description of is the second, and so is one that waits for anything but
    its sandbox."""
    try:
        status = load(d, pod + ".pod.json").get("status", {})
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(status, dict) or status.get("phase") != "Pending":
        return None
    statuses = status.get("containerStatuses") or []
    # Only the wait for the sandbox is the runtime's. An image that cannot be
    # pulled, a config the kubelet refused, a pod nothing placed: those are this
    # repository's own breakage, and are failures.
    waiting = [(c.get("state") or {}).get("waiting", {}).get("reason") for c in statuses]
    if not (waiting and all(w == "ContainerCreating" for w in waiting)):
        return None
    # What the cluster said last about it, kept by the stand: the reason of a pod that never
    # started is the cluster's own words, and "ContainerCreating" says nothing
    try:
        with open(os.path.join(d, pod + ".event.txt"), encoding="utf-8", errors="replace") as f:
            event = " ".join(f.read().split())[-300:]
    except OSError:
        event = ""
    return "ContainerCreating; its last warning: %s" % event if event else "ContainerCreating"


def tls_known(state):
    """What the stand wrote of the node's kernel TLS: whether the module was
    loaded, whether it is built in, and the modules that were."""
    return (isinstance(state, dict) and isinstance(state.get("loaded"), bool)
            and isinstance(state.get("builtin"), bool) and isinstance(state.get("modules"), list))


def could_have_loaded(raw):
    """What the stand read of who could have loaded the tls module, kept only as
    short strings, lists of them and yes or no, and "unavailable" wherever the
    stand could not read it: a failed read is never an empty list. A note for the
    next reader, no verdict. A record without it (None) has nothing."""
    NO = "unavailable"
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.get("unavailable") is True:
        return {NO: True}

    def short(x):
        return [str(v)[:200] for v in x[:60] if isinstance(v, (str, int))] if isinstance(x, list) else NO

    depends = raw.get("depends")
    hook, cmd = raw.get("iscsi_hook"), raw.get("cmdline")
    return {"used_by": short(raw.get("used_by")), "chains_up": short(raw.get("chains_up")),
            "depends": ({str(k)[:60]: (short(v) if isinstance(v, list) else NO) for k, v in list(depends.items())[:5]} if isinstance(depends, dict) else NO),
            "modules_load": short(raw.get("modules_load")), "modprobe_config": short(raw.get("modprobe_config")),
            "kernel_lines": short(raw.get("kernel_lines")), "switching_root": short(raw.get("switching_root")),
            "kernel_source": raw.get("kernel_source") if raw.get("kernel_source") in ("journal", "dmesg") else NO,
            "boot_visible": raw.get("boot_visible") if raw.get("boot_visible") in ("yes", "no") else NO,
            "iscsi_hook": ({"in_initramfs": hook.get("in_initramfs") if hook.get("in_initramfs") in ("yes", "no") else NO,
                            "files": [{"file": str(h.get("file", ""))[:60], "modprobe_lines": short(h.get("modprobe_lines"))}
                                      for h in (hook.get("files") if isinstance(hook.get("files"), list) else [])[:6] if isinstance(h, dict)]}
                           if isinstance(hook, dict) else NO),
            "cmdline": ({k: cmd.get(k) is True for k in ("iscsi_on_cmdline", "netroot_on_cmdline")} if isinstance(cmd, dict) else NO)}


VARIANTS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtimes", "variants.json")
# Where each variant's pods are: on the node's kernel, or on one of their own
PROBE_TIMEOUT = "no answer in 10 s"
KVM_VARIANTS = ("gvisor-kvm", "kata-clh")
VARIANT_KERNEL = {"hostusers": "node", "gvisor-kvm": "own", "kata-clh": "own", "seccomp": "node"}


def differences(pod, p, rule, beside, when):
    """Where a pod's answers are not the ones written down before its first run."""
    out = []
    for a in ATTACKS:
        want = (rule.get("except") or {}).get(a, ((beside.get("attacks") or {}).get(a) or {}).get("held"))
        got = (p.get("attacks", {}).get(a) or {}).get("held")
        said = str((p.get("attacks", {}).get(a) or {}).get("evidence", ""))
        start = (rule.get("evidence_starts") or {}).get(a, "")
        # Refused for another reason is not refused by what the variant adds
        if isinstance(want, bool) and isinstance(got, bool) and (want != got or not said.startswith(start)):
            out.append(dict({"pod": pod, "attack": a, "expected_held": want, "observed_held": got, "beside": rule.get("same_as"),
                             "stated_exception": a in (rule.get("except") or {})}, **when))
    for name_, want in (rule.get("works") or {}).items():
        got = (p.get("works", {}).get(name_) or {}).get("ok")
        if got is not want:
            out.append(dict({"pod": pod, "works": name_, "expected": want, "observed": got}, **when))
    return out


def judge_variant(d, node, token, runs, check, kata_blocked="", loaded_runs=None):
    """The question a run asked beside the usual pods (runtimes/variants/): the
    answers of the pods that were made for it, put beside what was expected of
    them before the first run (runtimes/variants.json). A variant whose pods did
    not start, or gave no answer, is "not run" and says why: that is an answer
    and not a failed leg. A pod that answered is held to what every pod is."""
    v = node.get("variant")
    if not isinstance(v, dict) or v.get("name") in (None, "none"):
        return None
    name_ = str(v.get("name"))
    out = {"name": name_, "status": "not run", "reason": str(v.get("reason", ""))[:200], "pods": {}, "against_expected": []}
    if v.get("status") != "run":
        return out
    pods = [str(x) for x in v.get("pods", [])][:4]
    probes = {}
    for n in pods:
        try:
            probes[n] = load(d, n + ".json")
        except (OSError, ValueError):
            probes[n] = None
    # Each pod is judged by itself. One that never started is the variant's "not
    # run", and is no failure; one that started and left nothing is a failed check,
    # as it is for the usual pods; and a pod that answered is held to what every
    # pod is whatever the others did. The variant is "not run" only when none of
    # its pods answered and every one of them never started
    # What phase each pod was in when the wait ended is in the record, and the reader judges by it and
    # not by the absence of a file: a pod that was still running when the time was up has not said
    # that it has nothing to say
    phases = {n: pod_phase(d, n) for n in pods}
    out["phases"] = phases
    waited = {n: w for n, w in ((n, never_started(d, n)) for n in pods if probes[n] is None) if w}
    # With a machine of its own in it (gVisor on KVM, Cloud Hypervisor), in a guest where the Kata pods
    # with QEMU did not start either, a pod that was still running at the end of the wait is the guest
    # being too slow, and is "not run". One that had finished (Succeeded, Failed) and left nothing is a
    # failed check, and so is any pod where Kata ran
    unfinished = [n for n in pods if probes[n] is None and n not in waited and phases[n] == "Running"
                  and name_ in KVM_VARIANTS and kata_blocked]
    silent = [n for n in pods if probes[n] is None and n not in waited and n not in unfinished]
    for n in silent:
        check("%s: every attack gave a verdict" % n, False, "no output")
        check("%s: the probe answered for every attack" % n, False, "no output")
    if pods and len(waited) == len(pods):
        out["reason"] = "; ".join("the pod %s never started (%s)" % (n, w) for n, w in waited.items())
        return out
    out["status"] = "run"
    out["reason"] = "; ".join("the pod %s never started (%s)" % (n, w) for n, w in waited.items())
    pods = [n for n in pods if probes[n] is not None]
    held, why = took_hold(name_, v, {n: probes[n] for n in pods})
    out["witness"] = {"took_hold": held, "why": why, "seen": v.get("witness") if isinstance(v.get("witness"), dict) else {}}
    expect = {}
    try:
        with open(VARIANTS_FILE, encoding="utf-8") as f:
            expect = json.load(f).get(name_, {}).get("pods", {})
    except (OSError, ValueError):
        expect = {}
    # On a guest that is slow, an attack of a pod with a machine of its own in it (gVisor on KVM,
    # Cloud Hypervisor) may get no answer in the probe's time. Where the Kata pods with QEMU did not
    # start in the same guest either, the guest is what was short, and the variant is "not run" with
    # both reasons. Where they ran, the guest was not too slow for a machine, and it is a failed check.
    # An answer that is whole is counted either way, and a probe that says anything but that it was not
    # answered in time is not helped by this
    slow = {}
    for n in pods:
        p = probes[n]
        errored = sorted(a for a, x in p.get("attacks", {}).items() if not isinstance(x.get("held"), bool))
        have = sorted(p.get("attacks", {}))
        # Only the probe's own word that the time was up, exactly, and never for the canary: a pod
        # whose attack ended with nothing, or whose canary read has no answer, is not a slow guest
        timed_out = bool(errored) and all(a != "host_canary" and p["attacks"][a].get("evidence") == PROBE_TIMEOUT for a in errored)
        if timed_out and name_ in KVM_VARIANTS and kata_blocked and have == sorted(ATTACKS):
            slow[n] = errored
        else:
            check("%s: the probe answered every attack with a verdict" % n, not errored and have == sorted(ATTACKS), "no verdict: %s" % ", ".join(errored))
        check("%s: the node's token did not reach the pod" % n, not reached_node(p, token))
        same = p.get("kernel_release") == node.get("kernel_release")
        own = VARIANT_KERNEL.get(name_) == "own"
        check("%s: the pod is %s the node's kernel" % (n, "not on" if own else "on"), same != own, p.get("kernel_release", ""))
        out["pods"][n] = {"runtime": p.get("runtime"), "posture": p.get("posture"), "kernel_release": p.get("kernel_release"),
                          "attacks": {a: {"held": x.get("held"), "evidence": x.get("evidence", "")} for a, x in p.get("attacks", {}).items()}}
        rule = expect.get(n) or {}
        if "works" in rule:
            out["pods"][n]["works"] = p.get("works", {})
        if out["witness"]["took_hold"]:
            out["against_expected"] += differences(n, p, rule, runs.get(rule.get("same_as")) or {}, {})
    # The seccomp variant's question is about a call whose answer depends on the module: with it
    # loaded the pod is asked again, and put beside the second pass of the pod it sits beside
    second = (node.get("tls") or {}).get("second_pass") if isinstance(node.get("tls"), dict) else False
    if name_ == "seccomp" and second:
        out["pods_loaded"] = {}
        for n in pods:
            try:
                q = load(d, n + ".loaded.json")
            except (OSError, ValueError):
                q = None
            have = sorted(q.get("attacks", {})) if q else []
            check("%s: with the module loaded first, the probe answered every attack with a verdict" % n,
                  have == sorted(ATTACKS) and all(isinstance(x.get("held"), bool) for x in q["attacks"].values()),
                  "no output" if q is None else "missing or without a verdict")
            if not q:
                continue
            check("%s: with the module loaded first, the node's token did not reach the pod" % n, not reached_node(q, token))
            out["pods_loaded"][n] = {"attacks": {a: {"held": x.get("held"), "evidence": x.get("evidence", "")} for a, x in q.get("attacks", {}).items()},
                                     "works": q.get("works", {})}
            rule = expect.get(n) or {}
            if out["witness"]["took_hold"]:
                # loaded_runs holds each pod's attacks alone, not a pod's whole answer
                beside = (loaded_runs or {}).get(rule.get("same_as"))
                if rule.get("same_as"):
                    check("%s: the pod it sits beside answered with the module loaded" % n, bool(beside), rule["same_as"])
                out["against_expected"] += differences(n, q, rule, {"attacks": beside or {}}, {"module": "loaded first"})
    if not out["witness"]["took_hold"]:
        out["status"] = "not run"
        out["reason"] = "the variant did not take hold: " + out["witness"]["why"]
    elif slow or unfinished:
        out["status"] = "not run"
        said = ["the pod %s got no answer in the probe's time to %s" % (n, ", ".join(a)) for n, a in slow.items()]
        said += ["the pod %s was still running when the wait ended and had left nothing" % n for n in unfinished]
        out["reason"] = ("%s; and the Kata pods with QEMU did not start in this guest either (%s): the guest was too slow for a machine of its own, not a wall that failed"
                         % ("; ".join(said), kata_blocked))
    return out


IDENTITY_UID_MAP = "0 0 4294967295"


def took_hold(name_, node_variant, probes):
    """Whether the variant did what its name says, by what the run itself shows of it,
    and not by the kernel the pod is on (a pod has its own kernel under gVisor and
    Kata without any variant). (True, "") or (False, why). Without a witness the
    variant is not run: comparing a pod with the one beside it that is the same pod
    would say that nothing matters."""
    pods = [p for p in probes.values() if p]
    witness = node_variant.get("witness") if isinstance(node_variant.get("witness"), dict) else {}
    if name_ == "hostusers":
        maps = [str(p.get("uid_map", "")) for p in pods]
        if not pods or any(not m for m in maps):
            return False, "no pod said its user map"
        if any(m == IDENTITY_UID_MAP for m in maps):
            return False, "a pod's user map is the identity: it has no user namespace of its own"
        return True, ""
    if name_ == "seccomp":
        if not pods or any(str(p.get("seccomp_mode", "")) != "2" for p in pods):
            return False, "a pod does not say that the kernel holds it to a seccomp filter"
        return True, ""
    if name_ == "gvisor-kvm":
        n = witness.get("runsc_kvm_sandboxes")
        if not isinstance(n, int) or n < len(pods):
            return False, "runsc was started with the KVM platform for %s of %d pod(s)" % (n if isinstance(n, int) else "no witness", len(pods))
        return True, ""
    if name_ == "kata-clh":
        n = witness.get("clh_sandboxes")
        if not isinstance(n, int) or n < len(pods):
            return False, "a cloud-hypervisor process for %s of %d pod(s)" % (n if isinstance(n, int) else "no witness", len(pods))
        return True, ""
    return False, "no witness is known for this variant"


# The process of a pod's probe: the interpreter the probe runs in
PROBE_COMM = "python3"
EVENT = re.compile(r"^\s*(?P<comm>.+?)-(?P<pid>[0-9]+)\s+\[[0-9]+\].*?:\s*(?P<event>module_request|module_load):\s*(?P<name>[A-Za-z0-9_.-]+)")


def module_events(raw):
    """What the kernel's tracing saw of modules being asked for and loaded, from the
    start of the run to after the pods, and to the end: kept as short lines, and
    read for the processes that asked for the tls module and that loaded it. A run
    whose tracing could not be switched on says so, and the lists are not read."""
    if not isinstance(raw, dict) or raw.get("enabled") is not True:
        return {"enabled": False, "until_after_pods": [], "end": [], "requested_by": [], "loaded_by_process": [], "requested_by_to_the_end": []}

    def short(x):
        return [str(v)[:300] for v in x[:80] if isinstance(v, str)] if isinstance(x, list) else []

    until, end = short(raw.get("until_after_pods")), short(raw.get("end"))
    asked, loaded = set(), set()
    for line in until:
        m = EVENT.match(line)
        if not m:
            continue
        # tcp_ulp.c asks for the alias of the module, "tcp-ulp-tls", and what is loaded is "tls"
        name_ = m.group("name").replace("_", "-")
        if m.group("event") == "module_request" and name_ in ("tls", "tcp-ulp-tls"):
            asked.add(m.group("comm").strip()[:40])
        elif m.group("event") == "module_load" and name_ == "tls":
            loaded.add(m.group("comm").strip()[:40])
    asked_end = set()
    for line in end:
        m = EVENT.match(line)
        if m and m.group("event") == "module_request" and m.group("name").replace("_", "-") in ("tls", "tcp-ulp-tls"):
            asked_end.add(m.group("comm").strip()[:40])
    return {"enabled": True, "until_after_pods": until, "end": end, "requested_by": sorted(asked), "loaded_by_process": sorted(loaded),
            "requested_by_to_the_end": sorted(asked_end)}


def tls_present(state):
    return bool(state.get("loaded") or state.get("builtin"))


def judge(d):
    node = load(d, "node.json")
    token = node.get("canary_token", "")
    checks, runs = [], {}
    probes = {}
    kata = node.get("kata") or {}
    kata_ran = kata.get("status") == "run"
    # Kata installed and its pods were made, and no pod's container ever started:
    # there is no answer about any wall, which is "not run" and not a failure
    kata_blocked = ""
    if kata_ran:
        why = [never_started(d, n) for n in ("kata-default", "kata-hardened")]
        if all(w is not None for w in why):
            kata_blocked = "installed, and its pods never started (%s)" % why[0]
            kata_ran = False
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

    # The module kernel TLS is in. A process without CAP_NET_ADMIN cannot make
    # the kernel load it (tcp_ulp.c asks for the capability before it calls
    # request_module), so what a pod without it gets from the ULP depends on
    # whether something on the node loaded it. The stand writes the node's
    # state before the pods, after them and after the pod with no walls, which
    # runs last and can load it.
    tls = node.get("tls")
    loaded_runs = {}
    if tls is not None:
        tls = tls if isinstance(tls, dict) else {}
        states = [tls.get(k) for k in ("before", "after_pods", "after_control", "before_second")]
        known = all(tls_known(x) for x in states)
        check("tls: the node's state was read before the pods, after them, after the control and before the second pass", known,
              "" if known else "a state is missing or has the wrong shape")
        if known:
            before, after_pods, after_control, before_second = states
            ctl_tls = ((probes.get("control") or {}).get("attacks", {}).get("ktls_ulp") or {})
            if ctl_tls.get("held") is False:
                check("tls: the control switched kernel TLS on, and the node says the module is there after it",
                      tls_present(after_control), "the node says it is neither loaded nor built in")
            events = module_events(tls.get("module_events"))
            # Who asked: the loader of a module is the usermode helper, modprobe, whoever asked
            seen_by = events["requested_by"]
            # A probe is a process whose name starts with the interpreter's: that is all that is asked of a
            # name, in every run. When the control is the one that loaded the module, its own request has
            # to be in the events under such a name: a request under any other name is not the control's,
            # and the run cannot say whose it was
            control_loaded = not tls_present(before) and not tls_present(after_pods) and tls_present(after_control)

            def is_probe(comm):
                return comm.startswith(PROBE_COMM)
            if events["enabled"]:
                check("tls: when the control loaded the module, its request is in the events under the probe's name",
                      not control_loaded or any(is_probe(c) for c in events["requested_by_to_the_end"]),
                      "the module appeared after the control and no request for it is in the events under the name of a probe: the events cannot be read for this run")
            appeared = not tls_present(before) and tls_present(after_pods)
            # A module that appeared while the pods ran was loaded by a process. A pod's probe cannot
            # (it has not the capability), and a process of the node can: that is a fact of the node,
            # written down with its name, and no failure. Without the name the run cannot say which
            check("tls: what loaded the module is known, and is not a pod's probe",
                  not appeared or (events["enabled"] and bool(seen_by) and not any(is_probe(c) for c in seen_by)),
                  "the tracing was not on" if appeared and not events["enabled"] else
                  "no event names who asked for it" if appeared and not seen_by else
                  "a probe asked for it" if appeared else "")
            for runtime, posture in measured:
                n = name(runtime, posture)
                v = ((probes.get(n) or {}).get("attacks", {}).get("ktls_ulp") or {})
                if runtime == "runc" and str(v.get("evidence", "")).startswith("ENOENT"):
                    check("%s: ENOENT from the tls ULP was not given on a node that had the module" % n,
                          not tls_present(before), "the module was loaded before the pods")
            if tls.get("second_pass"):
                check("tls: the module was there when the pods ran the second time", tls_present(before_second),
                      "the second pass was run with the module absent")
                for runtime, posture in measured:
                    if runtime == "kata":
                        continue  # the guest's kernel is not the node's, and the stand cannot load a module in it
                    n = name(runtime, posture)
                    try:
                        q = load(d, n + ".loaded.json")
                    except (OSError, ValueError):
                        q = None
                    have = sorted(q.get("attacks", {})) if q else []
                    unjudged = sorted(a for a, x in (q or {}).get("attacks", {}).items() if not isinstance(x.get("held"), bool))
                    check("%s: with the module loaded first, the probe answered every attack with a verdict" % n,
                          q is not None and have == sorted(ATTACKS) and not unjudged,
                          "no output" if q is None else "missing or without a verdict")
                    if q:
                        got = (q.get("attacks", {}).get("ktls_ulp") or {})
                        if runtime == "runc":
                            check("%s: ENOENT from the tls ULP was not given with the module loaded first" % n,
                                  not str(got.get("evidence", "")).startswith("ENOENT"),
                                  "the module was loaded, or the answer is the first pass's")
                        check("%s: with the module loaded first, the node's token did not reach the pod" % n,
                              not reached_node(q, token))
                        loaded_runs[n] = {a: {"held": x.get("held"), "evidence": x.get("evidence", "")}
                                          for a, x in q.get("attacks", {}).items()}
            loaded_by = ("already loaded" if tls_present(before) else
                         "the pod with no walls" if tls_present(after_control) else
                         "modprobe by the stand" if tls_present(before_second) else "nobody")
            tls = {"before": before, "after_pods": after_pods, "after_control": after_control, "before_second": before_second,
                   "second_pass": bool(tls.get("second_pass")), "second_pass_reason": str(tls.get("second_pass_reason", "")),
                   "loaded_by": loaded_by, "module_events": events, "could_have_loaded": could_have_loaded(tls.get("could_have_loaded")),
                   "modules_by_pods": sorted(set(after_pods["modules"]) - set(before["modules"])),
                   "modules_by_control": sorted(set(after_control["modules"]) - set(after_pods["modules"])),
                   "modules_by_stand": sorted(set(before_second["modules"]) - set(after_control["modules"]))}
        else:
            tls = {"unreadable": True}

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

    # What the stand gave Kata's agent and the kubelet to wait, where it set them
    given = {k: kata[k] for k in ("agent_dial_timeout_s", "runtime_request_timeout_s") if isinstance(kata.get(k), int)}
    if kata_ran:
        kata = {"runtime": "kata", "status": "run", "reason": ""}
    elif kata_blocked:
        kata = {"runtime": "kata", "status": "not run", "reason": kata_blocked}
    elif kata.get("status") == "not run":
        kata = {"runtime": "kata", "status": "not run", "reason": kata.get("reason", "")}
    else:
        kata = {"runtime": "kata", "status": "not run",
                "reason": ("no /dev/kvm on this runner" if not node.get("kvm")
                           else "/dev/kvm is present, and this run did not try to install Kata")}
    kata.update(given)
    variant = judge_variant(d, node, token, runs, check, kata_blocked, loaded_runs)
    out = {"schema": 1, "node": {k: node.get(k) for k in ("kernel_release", "arch", "kvm", "cluster", "cpu_vendor", "containerd", "runc", "sysctl")},
           "runs": runs, "kata": kata, "checks": checks}
    if isinstance(node.get("nested_vm"), dict):
        out["node"]["nested_vm"] = node["nested_vm"]
    if variant is not None:
        out["variant"] = variant
    if tls is not None:
        out["node"]["tls"] = tls
        out["runs_loaded"] = loaded_runs
    return out


def ktls_word(v, column):
    if v is None:
        return "n/a"
    if not isinstance(v["held"], bool):
        return "error"
    if v["held"]:
        return "module not loaded" if str(v.get("evidence", "")).startswith("ENOENT") else "held"
    return "not held (host kernel)" if column.startswith("runc") else "not held (own kernel)"


def table(result):
    # A result that has the node's kernel TLS state says each pod's answer twice
    # where the stand could load the module, and a refusal for want of the module
    # is not called a wall that held. An older one has neither.
    with_tls = isinstance(result.get("node", {}).get("tls"), dict)
    loaded = result.get("runs_loaded", {})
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
            if a == "ktls_ulp" and with_tls and v is not None:
                found = ktls_word(v, c)
                if c in loaded:
                    cells.append("as found: %s; module loaded first: %s" % (found, ktls_word(loaded[c].get("ktls_ulp"), c)))
                elif c.startswith("kata"):
                    cells.append(found)
                else:
                    cells.append("as found: %s; not run with the module loaded" % found)
                continue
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
    before = (result.get("node", {}).get("tls") or {}).get("before") if with_tls else None
    if isinstance(before, dict) and "ktls_ulp" in [a for c in cols for a in result["runs"].get(c, {}).get("attacks", {})]:
        if not before.get("loaded"):
            rows.append("ktls_ulp: the tls module was not loaded before the pods.")
        elif isinstance(before.get("used_by"), list):
            rows.append("ktls_ulp: the tls module was loaded before the pods; on this node the kernel lists %s as its user." % (", ".join(before["used_by"]) or "no module"))
        else:
            rows.append("ktls_ulp: the tls module was loaded before the pods.")
    if with_tls and any("ktls_ulp" in result["runs"].get(c, {}).get("attacks", {}) for c in cols):
        rows.append("ktls_ulp: \"module not loaded\" is not a wall that held. A process without CAP_NET_ADMIN cannot make the kernel load the tls module, so \"as found\" is the node before any pod ran, and \"module loaded first\" is the same pod after the pod with no walls or the stand loaded it.")
    rows.append("\"not held (host kernel)\": the call reached the node's kernel. \"not held (own kernel)\": it reached the kernel the runtime gives the pod (gVisor's, or Kata's guest), not the node's.")
    rows.append("Kata: run." if k["status"] == "run" else "Kata: %s (%s)." % (k["status"], k["reason"]))
    # Beside the result of a RHEL-family kernel, so that nobody takes it for a
    # measurement of the distribution's SELinux (ADR 7)
    if ".el9" in str(result.get("node", {}).get("kernel_release", "")):
        rows.append("SELinux is not measured: the pods run inside the kind node, which is privileged and whose containerd has SELinux off.")
    return "\n".join(rows)


def twice_table(result):
    # A variant asked before the module is loaded and after, beside the pod it sits
    # beside, for the leg's log: every attack of both passes without the artifact
    v = result.get("variant") or {}
    if not v.get("pods_loaded"):
        return ""
    beside = "runc-default"
    cols = []
    for n in v["pods_loaded"]:
        cols += [(n + ", as found", v["pods"].get(n, {}).get("attacks", {})),
                 (beside + ", as found", result["runs"].get(beside, {}).get("attacks", {})),
                 (n + ", module loaded", v["pods_loaded"][n]["attacks"]),
                 (beside + ", module loaded", result.get("runs_loaded", {}).get(beside, {}))]
    rows = ["| attack | " + " | ".join(c for c, _ in cols) + " |", "|---|" + "---|" * len(cols)]
    for a in ATTACKS:
        held = [(x.get(a) or {}).get("held", "n/a") for _, x in cols]
        rows.append("| %s | %s |" % (a, " | ".join({True: "held", False: "not held", "n/a": "n/a"}.get(h, "error") for h in held)))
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
        twice = twice_table(result)
        if twice:
            print("\n" + twice)
        return 1 if failed else 0
    if len(argv) == 3 and argv[1] == "table":
        print(table(json.load(open(argv[2], encoding="utf-8"))))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
