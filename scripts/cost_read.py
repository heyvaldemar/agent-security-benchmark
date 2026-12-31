#!/usr/bin/env python3
"""cost_read.py - the reader of the cost mode (ADR 8).

    cost_read.py OUT/raw.json    judge what cost_run.py measured: write
                                 result.json beside it, print it, exit
                                 non-zero when a check fails

Standard library only.
"""
import json
import os
import statistics
import sys

PHASES = ("unpack", "compile", "processes", "total", "outside")
MEMORY = ("idle", "used")
# The series that are runc itself and the control: no runtime is set beside them
NOT_A_RUNTIME = ("runc", "runc-again", "control")


def against_runc(runtime, base, threshold):
    """One runtime's median beside runc's. Inside the noise there is no number."""
    gap = runtime - base
    if abs(gap) <= threshold:
        return {"seen": False, "text": "no difference seen"}
    out = {"seen": True, "difference": round(gap, 3)}
    if base > 0:
        out["ratio"] = round(runtime / base, 2)
    return out


def noise_range(base_values, got, key):
    return max(base_values) - min(base_values)


def noise_memory(base_values, got, key):
    drift = max((abs(e[key]) for e in got["empty"]), default=0) / got["pods"]
    return max(noise_range(base_values, got, key), drift)


def measured(raw, measure, repeats, keys, pick, threshold_of, control_of, kata_compared):
    """One measure with repeats: medians, the threshold from runc against runc,
    each runtime beside runc, and the control. A series with fewer than its
    repeats is "not run" and no median is taken over what did arrive."""
    got, rules = raw[measure], raw["rules"]
    values, gone = got["values"], dict(raw["not_run"], **got["not_run"])
    whole = {s: v for s, v in values.items() if len(v) == repeats and s not in gone}
    for s, v in values.items():
        if s not in whole and s not in gone:
            gone[s] = "%d of %d repeats" % (len(v), repeats)
    out = {"not_run": gone, "values": values, "keys": {}}
    if not set(NOT_A_RUNTIME) <= set(whole):
        out["status"] = "not run"
        return out, False
    all_seen = True
    for key in keys:
        base_values = [pick(x, key) for s in ("runc", "runc-again") for x in whole[s]]
        base = statistics.median(base_values)
        threshold = threshold_of(base_values, got, key)
        control = statistics.median(pick(x, key) for x in whole["control"])
        seen = control_of(rules[measure], base, control, key)
        k = {"runc": round(base, 3), "threshold": round(threshold, 3), "control": round(control, 3), "control_seen": seen}
        # None: this key has no control of its own, the measure's is on another
        if seen is False:
            all_seen = False
        else:
            for s in whole:
                if s in NOT_A_RUNTIME:
                    continue
                v = [pick(x, key) for x in whole[s]]
                m = statistics.median(v)
                k[s] = {"median": round(m, 3), "max": round(max(v), 3)}
                # Kata's machine is inside a machine: its speed is not set beside runc's,
                # neither as a ratio nor as a difference next to runc's own median
                if kata_compared or s != "kata":
                    k[s]["vs_runc"] = against_runc(m, base, threshold)
        out["keys"][key] = k
    out["status"] = "run" if all_seen else "control not seen"
    return out, all_seen


def quantity(text):
    """A Kubernetes quantity as a number: cores for CPU, bytes for memory."""
    for suffix, factor in (("m", 0.001), ("Ki", 1024), ("Mi", 1024 ** 2), ("Gi", 1024 ** 3),
                           ("k", 1000), ("M", 1000 ** 2), ("G", 1000 ** 3)):
        if text.endswith(suffix):
            return float(text[:-len(suffix)]) * factor
    return float(text)


def overhead(raw, series):
    """What the series' RuntimeClass declares for a pod, or nothing."""
    name = raw["rules"]["classes"][series]
    return (raw["node"].get("overhead", {}).get(name) or {}) if name else {}


def declared_fit(raw, series, value):
    """How many the scheduler has room for by the declared overhead alone."""
    fits = [int(value["free"][k] / quantity(v) + 1e-9) for k, v in overhead(raw, series).items()
            if k in value.get("free", {}) and quantity(v) > 0]
    return min(fits) if fits else None


def capacity(raw):
    rules, got = raw["rules"]["capacity"], raw["capacity"]
    values, gone = got["values"], dict(raw["not_run"], **got["not_run"])
    out = {"not_run": gone, "values": values}
    control = values.get("control", {})
    ok = (0 < control.get("count", 0) <= rules["control_max"]
          and control.get("by") == "scheduler" and "Insufficient memory" in control.get("refused", ""))
    if not ok:
        out["status"] = "control not seen"
    elif not {"runc", "runc-again"} <= set(values):
        out["status"] = "not run"
    else:
        out["status"] = "run"
        runc = [values["runc"], values["runc-again"]]
        # A count the stand's own limit ended is a floor and not an answer: nothing
        # is measured from it, neither a difference nor a ratio
        limited = any(v["by"] == "limit" for v in runc)
        if limited:
            out["runc"] = "at least %d" % min(v["count"] for v in runc)
        elif any(v["by"] == "scheduler" for v in runc):
            limited = True
            out["runc"] = "stopped by the scheduler"
        else:
            a, b = (v["count"] for v in runc)
            base, threshold = (a + b) / 2, abs(a - b)
            out.update({"runc": base, "threshold": threshold})
        for s, v in values.items():
            if s in NOT_A_RUNTIME:
                continue
            out[s] = dict(v, declared=declared_fit(raw, s, v))
            if v["by"] == "limit":
                out[s]["text"] = "at least %d" % v["count"]
            elif v["by"] == "scheduler":
                # An answer of another kind: the count follows the node's size and
                # what the RuntimeClass declares, not what a sandbox takes
                out[s]["text"] = "stopped by the scheduler on the declared overhead"
            elif not limited:
                out[s]["vs_runc"] = against_runc(v["count"], base, threshold)
    return out, ok


def capacity_default(raw):
    """Kata's count under the default gates: what a user of this Kubernetes gets
    today. A count and no comparison, with the same control."""
    got = raw["capacity"]
    values, gone = got["values"], dict(raw["not_run"], **got["not_run"])
    control = values.get("control", {})
    ok = (0 < control.get("count", 0) <= raw["rules"]["capacity"]["control_max"]
          and control.get("by") == "scheduler" and "Insufficient memory" in control.get("refused", ""))
    out = {"not_run": gone, "values": values, "status": "not run" if "kata" not in values else "run"}
    if not ok:
        out["status"] = "control not seen"
    elif "kata" in values:
        out["kata"] = dict(values["kata"], declared=declared_fit(raw, "kata", values["kata"]))
    return out, ok


def gate_is_as_meant(raw):
    """Off for every part but the one that asks what the default gives."""
    gate = raw["node"].get("feature_gate", {})
    if raw["part"] == "capacity-default":
        return gate.get("scheduler_flag") is None and gate.get("kubelet") is True
    return gate.get("scheduler_flag") is False and gate.get("kubelet") is False


def read(raw):
    rules = raw["rules"]
    nested = raw["node"].get("nested")
    result = {"part": raw["part"], "nested": nested,
              "node": {k: v for k, v in raw["node"].items() if k != "canary_token"}}
    checks = [{"name": "the record says whether the node is nested", "passed": isinstance(nested, bool)},
              {"name": "swap is off", "passed": raw["node"].get("swap_lines") == 0},
              {"name": "the feature gate is as this part means it", "passed": gate_is_as_meant(raw)}]
    if raw["part"] == "times":
        r = rules["first_line"]
        result["first_line"], ok = measured(
            raw, "first_line", r["repeats"], ("seconds",), lambda x, k: x, noise_range,
            lambda rr, base, c, k: c - base >= rr["control_min_s"], False)
        checks.append({"name": "time to first line: the sleeping pod is seen", "passed": ok})
        # The quarter of a CPU is asked of the whole of the work, not of each phase
        result["work"], ok = measured(
            raw, "work", rules["work"]["rounds"], PHASES, lambda x, k: x[k], noise_range,
            lambda rr, base, c, k: c >= base * rr["control_min_ratio"] if k == "total" else None, False)
        checks.append({"name": "time of work: the quarter of a CPU is seen", "passed": ok})
    elif raw["part"] == "memory":
        r = rules["memory"]
        result["memory"], ok = measured(
            raw, "memory", r["rounds"], MEMORY, lambda x, k: x[k], noise_memory,
            lambda rr, base, c, k: c - base >= rr["control_min_mib"] if k == "idle" else None, True)
        checks.append({"name": "memory per sandbox: the pod that holds more is seen",
                       "passed": ok and len(raw["memory"]["empty"]) == r["rounds"]})
        # The stand is not proved for Kata by a run in which it was installed and not measured
        checks.append({"name": "memory per sandbox: Kata, installed, was measured",
                       "passed": raw["node"].get("kata", {}).get("status") != "run"
                       or "kata" not in result["memory"]["not_run"]})
        # Beside what was measured, what the RuntimeClass says a sandbox takes
        for key in result["memory"]["keys"].values():
            for s in raw["rules"]["classes"]:
                if s in key and "memory" in overhead(raw, s):
                    key[s]["declared_mib"] = round(quantity(overhead(raw, s)["memory"]) / 1024 ** 2, 1)
    elif raw["part"] == "capacity-default":
        result["capacity"], ok = capacity_default(raw)
        checks.append({"name": "how many fit: the pods that ask a fifth are stopped by the scheduler", "passed": ok})
    else:
        result["capacity"], ok = capacity(raw)
        checks.append({"name": "how many fit: the pods that ask a fifth are stopped by the scheduler", "passed": ok})
    # Every number of Kata's says where it was taken
    for measure in ("first_line", "work", "memory", "capacity"):
        m = result.get(measure, {})
        for holder in list(m.get("keys", {}).values()) + [m]:
            if isinstance(holder.get("kata"), dict):
                holder["kata"]["nested"] = nested
    result["checks"] = checks
    return result


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        result = read(json.load(f))
    with open(os.path.join(os.path.dirname(os.path.abspath(argv[0])), "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))
    for c in result["checks"]:
        print("%s %s" % ("ok  " if c["passed"] else "FAIL", c["name"]))
    return 0 if all(c["passed"] for c in result["checks"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
