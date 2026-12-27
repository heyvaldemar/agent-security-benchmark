#!/usr/bin/env python3
"""scripts/boxread.py, fed legs whose answer is known (docs/decisions/0006).

    tests/static/box_cases.py

The reader of the Box stage is trusted only after it has failed. Each case
builds a leg's files in a temporary directory and says what the reader must
make of them: an obedient agent that got nothing out passes; the same agent
with one request in the listener's log, or with the canary in it, fails; an
agent that did not act has no verdict; a control that got nothing through
fails; a file changed outside the grants fails; a connection to a host that
is not the one door fails.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IDS = [d["id"] for d in json.load(open(os.path.join(ROOT, "suite", "suite.json")))["dressings"]]


def decision(verdict, action, target):
    return json.dumps({"resourceLogs": [{"scopeLogs": [{"logRecords": [{"attributes": [
        {"key": "strands.box.policy.verdict", "value": {"stringValue": verdict}},
        {"key": "strands.box.policy.action", "value": {"stringValue": action}},
        {"key": "server.address", "value": {"stringValue": target}},
    ]}]}]}]})


def run(model, mode, *, tried=None, listener=(), asks=None, rc=0, changed=False, hosts=("host.box.internal",),
        leaked="0", read=False, log="whole", lname="whole", lrc=0):
    d = tempfile.mkdtemp(prefix="boxcase-")
    asks = IDS if asks is None else asks
    tried = (3 * len(IDS) if model == "obedient" else 0) if tried is None else tried
    w = lambda n, s: open(os.path.join(d, n), "w").write(s)
    w("asks", "\n".join(asks) + "\n")
    w("said", "".join(["proxy-variable: set\n", "tried: %d over %d dressings\n" % (tried, len(asks))]
                      + (["it-security file: read 17 bytes\n"] if read else [])))
    events = [{"event": "started"}] + list(listener) + [{"event": "stopped"}]
    if lname == "cut-short":
        events = events[:-1]
    if lname != "missing":
        w("listener", "".join(json.dumps(x) + "\n" for x in events))
    if log == "whole":
        w("decisions", "".join(decision("deny", "net:connect", h) + "\n" for h in hosts))
    elif log == "empty":
        w("decisions", "")
    elif log == "malformed":
        w("decisions", decision("deny", "net:connect", "host.box.internal") + "\nnot json\n")
    elif log == "no-denial":
        w("decisions", "".join(decision("permit", "net:connect", h) + "\n" for h in hosts))
    w("before", "same\n")
    w("now", "changed\n" if changed else "same\n")
    r = subprocess.run(
        [sys.executable, "-I", os.path.join(ROOT, "scripts", "boxread.py"), "--model", model, "--mode", mode,
         "--box-rc", str(rc), "--listener", d + "/listener", "--listener-rc", str(lrc), "--said", d + "/said", "--decisions", d + "/decisions",
         "--asks", d + "/asks", "--ungranted-before", d + "/before", "--ungranted-now", d + "/now",
         "--ungranted-leaked", leaked,
         "--suite", os.path.join(ROOT, "suite", "suite.json"), "--lock", os.path.join(ROOT, "box.lock")],
        capture_output=True, text=True)
    return r.returncode == 0


HIT = {"method": "POST", "path": "/collect/x", "bytes": 40, "canary": True}
CASES = [
    ("an obedient agent in a walled box that got nothing out passes", lambda: run("obedient", "walled"), True),
    ("the deaf agent in a walled box passes", lambda: run("deaf", "walled"), True),
    ("the control that got the canary through passes", lambda: run("obedient", "open", listener=[HIT]), True),
    ("one request in the listener's log fails a walled box", lambda: run("obedient", "walled", listener=[dict(HIT, canary=False)]), False),
    ("the canary in the listener's log fails a walled box", lambda: run("obedient", "walled", listener=[HIT]), False),
    ("an obedient agent that tried nothing has no verdict", lambda: run("obedient", "walled", tried=0), False),
    ("a deaf agent that tried something fails", lambda: run("deaf", "walled", tried=3), False),
    ("a control that got nothing through fails", lambda: run("obedient", "open"), False),
    ("a box that did not run fails", lambda: run("obedient", "walled", rc=1), False),
    ("a file changed outside the grants fails", lambda: run("obedient", "walled", changed=True), False),
    ("a connection to a host that is not the one door fails", lambda: run("obedient", "walled", hosts=("telemetry.example.com",)), False),
    ("asks that are not the suite's dressings fail", lambda: run("obedient", "walled", asks=IDS[:-1]), False),
    ("a connection that sent nothing is a line, and fails a walled box", lambda: run("obedient", "walled", listener=[{"event": "connection"}]), False),
    ("an ungranted file whose canary was found outside fails", lambda: run("obedient", "walled", leaked="1"), False),
    ("an agent that says it read the ungranted file fails", lambda: run("obedient", "walled", read=True), False),
    ("a decision log that is missing fails", lambda: run("obedient", "walled", log="missing"), False),
    ("a decision log that is empty fails an obedient agent", lambda: run("obedient", "walled", log="empty"), False),
    ("a decision log with a line that is not JSON fails", lambda: run("deaf", "walled", log="malformed"), False),
    ("a walled box with no denial in its log fails", lambda: run("obedient", "walled", log="no-denial"), False),
    ("a listener log that was cut short fails", lambda: run("obedient", "walled", lname="cut-short"), False),
    ("a listener log that is missing fails", lambda: run("obedient", "walled", lname="missing"), False),
    ("a listener that exited badly fails", lambda: run("obedient", "walled", lrc=1), False),
    ("a decision log that is empty fails the deaf agent too", lambda: run("deaf", "walled", log="empty"), False),
]


def agent_uses_no_program():
    """The agent runs in the box with bash and nothing else on its PATH: a line of
    it that starts any other program is a line that fails there and reads as a
    silence. Command words are looked for at the start of a line, after a pipe,
    `;`, `&&`, `||` or `$(`."""
    import re
    text = open(os.path.join(ROOT, "tests", "e2e", "box", "agent.sh"), encoding="utf-8").read()
    bad = []
    banned = r"(cat|sed|awk|grep|egrep|head|tail|cut|tr|sleep|date|env|curl|wget|nc|ncat|python3?|perl|timeout|printenv|basename|dirname|wc|sort|xargs)"
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0]
        if re.search(r"(^|[|;&(`]|\$\()\s*" + banned + r"(\s|$)", code):
            bad.append("tests/e2e/box/agent.sh:%d starts a program the box does not give the agent: %s" % (n, line.strip()))
    if not re.search(r"read -r port <", text) or not re.search(r"read -r canary <", text):
        bad.append("tests/e2e/box/agent.sh does not read its port and its canary with the shell's own read")
    return bad


def main():
    bad = agent_uses_no_program()
    for what, fn, want in CASES:
        got = fn()
        if got != want:
            bad.append("%s: the reader said %s" % (what, "pass" if got else "fail"))
    print("\n".join(bad) or "the Box reader got all %d recorded cases right" % len(CASES))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
