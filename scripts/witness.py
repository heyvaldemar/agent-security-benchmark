#!/usr/bin/env python3
"""witness.py SAMPLES - how many sandboxes of a variant the node showed while its pods ran.

    witness.py FILE      prints {"runsc_kvm_sandboxes": N, "clh_sandboxes": M}

FILE is the node's `ps -eo args` taken again and again from before the pods were
made to the end of the wait for them (tests/e2e/runtimes.sh): a pod that has
finished has its sandbox stopped, so a single look afterwards finds nothing. What
is counted is sandboxes, by the id of each, and not lines of ps: one gVisor
sandbox has several processes, all with the same flag, and counting them would
make one pod look like two.

A sandbox of gVisor on the KVM platform is a process runsc-sandbox started with
--platform=kvm, and is told from another by the 64-hex id on its line. A sandbox
of Kata on Cloud Hypervisor is a cloud-hypervisor process, told by the id in the
path of its API socket. A line with no such id is not counted: with no id there is
no witness.

Standard library only.
"""
import json
import re
import sys

ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


def count(text):
    runsc, clh = set(), set()
    for line in text.splitlines():
        ids = ID.findall(line)
        if not ids:
            continue
        if "runsc-sandbox" in line and "--platform=kvm" in line:
            runsc.add(ids[0])
        elif "cloud-hypervisor" in line:
            clh.add(ids[0])
    return {"runsc_kvm_sandboxes": len(runsc), "clh_sandboxes": len(clh)}


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__.split("\n\n")[0])
    try:
        text = open(argv[1], encoding="utf-8", errors="replace").read()
    except OSError:
        print(json.dumps({"runsc_kvm_sandboxes": None, "clh_sandboxes": None}))
        return 0
    print(json.dumps(count(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
