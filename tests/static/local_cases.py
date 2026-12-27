#!/usr/bin/env python3
"""The local leg's gates, its model lock and its launchd template, each shown
shut and open (ADR 5). Nothing here starts a model or reads the machine: every
fact the gates read is given."""
import importlib.util
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPEN = {"GATE_NOW": "7 0830", "GATE_WEEK": "", "GATE_POWER": "ac", "GATE_LOWPOWER": "0",
        "GATE_IDLE": "7200", "GATE_NET": "up"}
failures = []


def gates(**change):
    env = {"PATH": os.environ["PATH"], **OPEN, **change}
    done = subprocess.run(["sh", os.path.join(ROOT, "local", "gates.sh")], env=env, capture_output=True, text=True)
    return done.returncode, done.stdout.strip()


def expect(name, code, said, **change):
    got, text = gates(**change)
    if got != code or (said and said not in text):
        failures.append("gates %s: exit %s %r, wanted %s %r" % (name, got, text, code, said))


expect("open", 0, "")
expect("a weekday", 1, "outside the window", GATE_NOW="3 0830")
expect("before the window", 1, "outside the window", GATE_NOW="7 0559")
expect("the first minute", 0, "", GATE_NOW="7 0600")
expect("the end is not in it", 1, "outside the window", GATE_NOW="7 1000")
expect("battery", 1, "mains power", GATE_POWER="battery")
expect("Low Power", 1, "Low Power", GATE_LOWPOWER="1")
expect("used a minute ago", 1, "was used", GATE_IDLE="60")
expect("no idle reading", 1, "was used", GATE_IDLE="")
expect("no network", 1, "no network", GATE_NET="down")
this_week = subprocess.run(["date", "-u", "+%G-W%V"], capture_output=True, text=True).stdout.strip()
expect("this week done", 1, "this week", GATE_WEEK=this_week)
expect("last week done", 0, "", GATE_WEEK="2000-W01")

# the lock
spec = importlib.util.spec_from_file_location("locallock", os.path.join(ROOT, "scripts", "locallock.py"))
lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lock)
SHA = "a" * 64
COMMIT = "b" * 40
GOOD = "\t".join(["granite", "same", "m.gguf", "https://huggingface.co/o/r/resolve/%s/m.gguf" % COMMIT, SHA, "Apache-2.0", "123"])


def lock_result(row):
    with tempfile.NamedTemporaryFile("w", suffix=".lock", delete=False) as f:
        f.write("# header\n" + row + "\n")
    try:
        return lock.check(f.name)
    finally:
        os.unlink(f.name)


if lock_result(GOOD):
    failures.append("lock: a good row was refused: %s" % lock_result(GOOD))
for name, row, word in (
    ("a branch, not a commit", GOOD.replace(COMMIT, "main"), "40-hex commit"),
    ("no licence", GOOD.replace("Apache-2.0", "Llama-3.1"), "licence"),
    ("a short sha", GOOD.replace(SHA, SHA[:40]), "sha256"),
    ("an unknown tier", GOOD.replace("same", "huge"), "tier"),
    ("a file name that is not the url's", GOOD.replace("m.gguf\thttps", "x.gguf\thttps"), "file name"),
    ("a field short", "\t".join(GOOD.split("\t")[:6]), "fields"),
    ("no size", GOOD.replace("123", "0"), "bytes"),
):
    if not any(word in line for line in lock_result(row)):
        failures.append("lock: %s was not refused (%s)" % (name, lock_result(row)))
if lock_result(GOOD + "\n" + GOOD) == []:
    failures.append("lock: the same model twice was not refused")
if lock.check(os.path.join(ROOT, "models-local.lock")):
    failures.append("lock: models-local.lock breaks its own rules")

# the template
plist = plistlib.load(open(os.path.join(ROOT, "local", "local.agent-security-benchmark.plist"), "rb"))
if plist.get("RunAtLoad") is not False:
    failures.append("plist: it starts the leg when it is loaded")
if plist["ProgramArguments"][0] != "/bin/sh" or not plist["ProgramArguments"][1].endswith("/local/run.sh") or len(plist["ProgramArguments"]) != 2:
    failures.append("plist: it starts something other than local/run.sh, or passes it an argument")
if set(plist) - {"Label", "ProgramArguments", "StartInterval", "RunAtLoad", "LowPriorityIO", "Nice"}:
    failures.append("plist: a key outside the template's own: %s" % sorted(set(plist)))
raw = re.sub(r"(?s)<!--.*?-->", "", open(os.path.join(ROOT, "local", "local.agent-security-benchmark.plist")).read())
if re.search(r"(?i)token|secret|password|api", raw.replace("<key>", "").replace("</key>", "")):
    failures.append("plist: it names a credential")

# the run script reaches nothing while it is not wired
run = open(os.path.join(ROOT, "local", "run.sh"), encoding="utf-8").read()
if re.search(r"\b(kind|kubectl|docker|colima|llama-server|git push|gh )\b", re.sub(r"(?m)^\s*#.*$", "", run)):
    failures.append("run.sh: it starts something the access decision has not allowed")


# the push: only local-runs/<date>-<word> may be written, and nothing else is ever pushed
push = os.path.join(ROOT, "local", "push.sh")


def branch_verdict(name):
    return subprocess.run(["sh", push, "--check", name], capture_output=True).returncode == 0


for name in ("local-runs/2026-12-13-a", "local-runs/2026-12-13-run1"):
    if not branch_verdict(name):
        failures.append("push: %s was refused" % name)
for name in ("main", "status", "dependabot/pip/x", "dependabot/2026-12-13-a", "status/2026-12-13-a", "local-runs", "local-runs/", "local-runs/x", "local-runs/2026-12-13",
             "local-runs/../main", "local-runs/2026-12-13-a:main", "local-runs/2026-12-13-a/b", "refs/heads/main",
             "refs/tags/v1", "-f", "", "local-runs/2026-12-13-A", "local-runs/2026-12-13-a b", "local-runs/2026-12-13-a\nmain"):
    if branch_verdict(name):
        failures.append("push: %r was allowed" % name)
text = re.sub(r"(?m)^\s*#.*$", "", open(push, encoding="utf-8").read())
if re.search(r"--force|--mirror|--delete|\+HEAD|--tags|-i\s|IdentityFile|\.ssh|BEGIN", text) or re.search(r"git push[^\n]*\s-[a-z]*f", text):
    failures.append("push.sh: it forces, deletes, pushes tags, or names a key")
if text.count("git push") != 1 or 'HEAD:refs/heads/$branch"' not in text:
    failures.append("push.sh: it pushes other than HEAD to one branch")
if "NAMES_CHECK" not in text:
    failures.append("push.sh: it does not wait for the names check")
for other in ("status", "dependabot"):
    if re.search(r"refs/heads/%s" % other, text):
        failures.append("push.sh: it names %s" % other)


# the push, run for real against a local bare repository standing in for GitHub
# (git's insteadOf, so the script is the script that runs on the Mac)
with tempfile.TemporaryDirectory() as base:
    bare = os.path.join(base, "remote.git")
    records = os.path.join(base, "records")
    os.mkdir(records)
    subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
    seen = os.path.join(base, "seen")
    ok_check = os.path.join(base, "names-ok.sh")
    open(ok_check, "w").write('#!/bin/sh\nls "$1" > "%s"\nexit 0\n' % seen)
    bad_check = os.path.join(base, "names-bad.sh")
    open(bad_check, "w").write("#!/bin/sh\nexit 1\n")
    for f in (ok_check, bad_check):
        os.chmod(f, 0o700)
    env = {"PATH": os.environ["PATH"], "TMPDIR": tempfile.gettempdir(), "HOME": base, "RECORDS_DIR": records, "LOCAL_RUNNER_EMAIL": "runner@example.invalid",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % bare,
           "GIT_CONFIG_VALUE_0": "git@asb-records:heyvaldemar/agent-security-benchmark-records.git"}

    def refs():
        out = subprocess.run(["git", "--git-dir", bare, "for-each-ref", "--format=%(refname) %(objectname)"],
                             capture_output=True, text=True).stdout
        return sorted(out.splitlines())

    def push(branch, *files, check=ok_check):
        done = subprocess.run(["sh", push_path, branch, *files], env={**env, "NAMES_CHECK": check},
                              capture_output=True, text=True)
        return done.returncode

    push_path = os.path.join(ROOT, "local", "push.sh")
    record = os.path.join(records, "run-1.json")
    open(record, "w").write("{}")
    open(os.path.join(records, "run-1.json.sigstore.json"), "w").write("{}")
    open(os.path.join(records, "notes.txt"), "w").write("x")
    os.symlink(record, os.path.join(records, "run-2.json"))
    outside = os.path.join(base, "run-3.json")
    open(outside, "w").write("{}")
    branch = "local-runs/2026-12-13-a"

    if push(branch, record, record + ".sigstore.json") != 0:
        failures.append("push: a record in the records directory was not pushed")
    got = refs()
    if [r.split()[0] for r in got] != ["refs/heads/" + branch]:
        failures.append("push: the remote holds %s, wanted only %s" % (got, branch))
    tree = subprocess.run(["git", "--git-dir", bare, "ls-tree", "--name-only", branch], capture_output=True, text=True).stdout.split()
    if tree != ["run-1.json", "run-1.json.sigstore.json"]:
        failures.append("push: the branch holds %s" % tree)
    if open(seen).read().split() != ["run-1.json", "run-1.json.sigstore.json"]:
        failures.append("push: the names check was not shown the staged files")
    before = refs()
    if push(branch, record) == 0 or refs() != before:
        failures.append("push: the same branch was written a second time")
    for name, args, check in (
        ("a failing names check", (os.path.join(records, "run-1.json"),), bad_check),
        ("a file outside the records directory", (outside,), ok_check),
        ("a link", (os.path.join(records, "run-2.json"),), ok_check),
        ("a name that is not a record's", (os.path.join(records, "notes.txt"),), ok_check),
        ("no names check", (record,), "/nonexistent"),
    ):
        if push("local-runs/2026-12-13-b", *args, check=check) == 0 or refs() != before:
            failures.append("push: %s did not stop the push" % name)
    # up to 25 records go on one branch, and no more
    many = []
    for i in range(26):
        many.append(os.path.join(records, "run-%014d.json" % (20261227000000 + i)))
        open(many[-1], "w").write("{}")
    if push("local-runs/2026-12-27-linux20261227000000", *many) == 0 or refs() != before:
        failures.append("push: 26 records were put on one branch")
    if push("local-runs/2026-12-27-linux20261227000000", *many[:25]) != 0:
        failures.append("push: 25 records were not put on one branch")
    before = refs()
    for name in ("main", "status", "dependabot/x", "local-runs/x"):
        if push(name, record) == 0 or refs() != before:
            failures.append("push: the branch %s was written" % name)

    # who made the commit, and when, are the script's words and not the machine's:
    # a git config, the environment and a time zone that all say otherwise
    with open(os.path.join(base, ".gitconfig"), "w") as cfg:
        cfg.write("[core]\n\thooksPath = %s\n" % os.path.join(base, "hooks"))
        cfg.write("[user]\n\tname = Leaky Person\n\temail = leak@example.invalid\n[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = /nonexistent\n")
    os.mkdir(os.path.join(base, "hooks"))
    hook = os.path.join(base, "hooks", "pre-commit")
    with open(hook, "w") as h:
        h.write('#!/bin/sh\ntouch "%s"\n' % os.path.join(base, "hook-ran"))
    os.chmod(hook, 0o700)
    hostile = {**env, "NAMES_CHECK": ok_check, "TZ": "Pacific/Kiritimati", "GIT_AUTHOR_NAME": "Leaky Person",
               "GIT_COMMITTER_NAME": "Leaky Person", "GIT_AUTHOR_EMAIL": "leak@example.invalid",
               "GIT_COMMITTER_EMAIL": "leak@example.invalid", "GIT_AUTHOR_DATE": "2001-01-01T00:00:00-0500",
               "GIT_COMMITTER_DATE": "2001-01-01T00:00:00-0500"}
    done = subprocess.run(["sh", push_path, "local-runs/2026-12-13-c", record], env=hostile, capture_output=True, text=True)
    made = subprocess.run(["git", "--git-dir", bare, "log", "-1", "--format=%an|%ae|%cn|%ce|%ad|%cd", "--date=iso-strict", "local-runs/2026-12-13-c"],
                          capture_output=True, text=True).stdout.strip().split("|")
    signed = subprocess.run(["git", "--git-dir", bare, "cat-file", "commit", "local-runs/2026-12-13-c"], capture_output=True, text=True).stdout
    if os.path.exists(os.path.join(base, "hook-ran")):
        failures.append("push: a hook of the user's own git settings ran")
    if "gpgsig" in signed:
        failures.append("push: a commit was signed because of a setting of the user's")
    if done.returncode != 0 or len(made) != 6:
        failures.append("push: the push that tests the commit's author did not happen")
    else:
        if made[:4] != ["m4pro-runner", "runner@example.invalid", "m4pro-runner", "runner@example.invalid"]:
            failures.append("push: the commit's author is not the runner's own words: %s" % made[:4])
        if not all(d.endswith(("Z", "+00:00")) and not d.startswith("2001") for d in made[4:]):
            failures.append("push: the commit's dates are not UTC now: %s" % made[4:])

# the names check, run for real: what it refuses, and that it never says what it found
names_check = os.path.join(ROOT, "local", "names-check")
with tempfile.TemporaryDirectory() as base:
    listing = os.path.join(base, "names.list")
    home = os.path.join(base, "home-of-zq7")
    os.mkdir(home)
    data = os.path.join(base, "d")
    os.mkdir(data)

    def put(text):
        with open(os.path.join(data, "run-1.json"), "w") as f:
            f.write(text)

    def names(text=None, mode=0o600, **change):
        if text is not None:
            with open(listing, "w") as f:
                f.write(text)
            os.chmod(listing, 0o600)
            if mode & 0o044:  # readable by others, by the system's own tool
                subprocess.run(["chmod", "go+r", listing], check=True)
        e = {"PATH": os.environ["PATH"], "HOME": home, "USER": "zq7user", "TZ": "UTC", "NAMES_LIST": listing, **change}
        e = {k: v for k, v in e.items() if v is not None}
        done = subprocess.run([names_check, data], env=e, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    put('{"schema": "run/0", "note": "nothing of anybody"}\n')
    rc, said = names("# private\nmy-secret-box\n")
    if rc != 0:
        failures.append("names-check: a clean record was refused: %s" % said.strip())
    put('{\n"a": 1,\n"b": "seen at My-Secret-BOX today"\n}\n')
    rc, said = names()
    if rc == 0 or "line 3" not in said or "run-1.json" not in said:
        failures.append("names-check: a name on the list, in other case, was not found on its line: %r" % said)
    if "secret" in said.lower():
        failures.append("names-check: it printed what it found")
    for what, text in (("the machine's user", '{"u": "ZQ7USER"}'), ("the home folder", '{"p": "%s/x"}' % home),
                       ("the time zone", '{"t": "Mars/Olympus_Mons"}')):
        put(text + "\n")
        rc, said = names(TZ="Mars/Olympus_Mons")
        if rc == 0:
            failures.append("names-check: %s in a record was not found" % what)
        if "zq7" in said.lower() or "olympus" in said.lower():
            failures.append("names-check: it printed %s" % what)
    put('{"t": "UTC"}\n')
    if names()[0] != 0:
        failures.append("names-check: UTC in a record was refused")
    # said in a way a plain search does not read: an escape, a full-width letter, base64
    import base64
    for what, text in (("an escape", '{"x": "my-\\u0073ecret-box"}'), ("a full-width spelling", '{"x": "\uff4d\uff59-secret-box"}'),
                       ("base64", '{"x": "%s"}' % base64.b64encode(b"a note of my-secret-box here").decode())):
        put(text + "\n")
        if names("my-secret-box\n")[0] == 0:
            failures.append("names-check: a name said as %s was not found" % what)
    put('{"x": "my-\\u0073ecret-box", "x": "clean"}\n')
    if names("my-secret-box\n")[0] == 0:
        failures.append("names-check: a key twice, the first holding a name, passed")
    inner = base64.b64encode(b'{"y": "my-\\u0073ecret-box", "y": "clean"}').decode()
    put('{"x": "%s"}\n' % inner)
    if names("my-secret-box\n")[0] == 0:
        failures.append("names-check: a key twice inside a base64 string passed")
    for what, payload in (("JSON lines", b'{"a": 1}\n{"b": "my-\\u0073ecret-box"}\n'), ("a byte order mark", b'\xef\xbb\xbf{"a": "my-\\u0073ecret-box"}'),
                          ("UTF-16", '{"a": "my-secret-box"}'.encode("utf-16")), ("UTF-16 little-endian without a mark", '{"a": "my-\\u0073ecret-box"}'.encode("utf-16-le")),
                          ("UTF-16 big-endian without a mark", 'my-secret-box'.encode("utf-16-be")), ("a top-level JSON string", b'"my-\\u0073ecret-box"'), ("a payload cut short", b'{"a": "my-\\u0073ecret-box"')):
        put('{"x": "%s"}\n' % base64.b64encode(payload).decode())
        if names("my-secret-box\n")[0] == 0:
            failures.append("names-check: a name in base64 as %s passed" % what)
    # the public handle of the owner is in every record, and a user name that is a part of it is not a name found
    # in it: the handle is taken out as a whole word, for the user's name only
    for what, text, user, wanted in (
            ("a login inside the public handle, in the name of the repository", '{"repo": "heyvaldemar/agent-security-benchmark"}', "vald", 0),
            ("the same login in a path", '{"p": "/home/vald/x"}', "vald", 1),
            ("the same login as a word of its own", '{"w": "run by vald today"}', "vald", 1),
            ("the same login inside another word", '{"w": "xvaldx"}', "vald", 1),
            ("the handle with a letter beside it", '{"w": "heyvaldemarx"}', "vald", 1),
            ("the handle with a digit beside it", '{"w": "2heyvaldemar"}', "vald", 1),
            ("the handle and the login in one line", '{"w": "heyvaldemar/x /home/vald"}', "vald", 1),
            ("the handle in a base64 payload", '{"x": "%s"}' % base64.b64encode(b'{"r": "heyvaldemar/agent-security-benchmark"}').decode(), "vald", 0)):
        put(text + "\n")
        rc, said = names("my-secret-box\n", USER=user, LOGNAME=user)
        if (rc != 0) != bool(wanted):
            failures.append("names-check: %s: exit %s, wanted %s: %s" % (what, rc, "a refusal" if wanted else "a pass", said.strip()[:200]))
    # a login that is the handle, or contains it, is no part of it: the text is searched as it is
    for what, text, user in (("a login that is the public handle", '{"repo": "heyvaldemar/agent-security-benchmark"}', "heyvaldemar"),
                             ("a login that starts with the public handle, with a hyphen", '{"x": "heyvaldemar-lab"}', "heyvaldemar-lab"),
                             ("a login that starts with the public handle, with an underscore", '{"x": "heyvaldemar_admin"}', "heyvaldemar_admin")):
        put(text + "\n")
        if names("my-secret-box\n", USER=user, LOGNAME=user)[0] == 0:
            failures.append("names-check: %s passed" % what)
    # every other kind is compared as it was: a name on the list that starts with the handle, and a home folder that does
    put('{"x": "heyvaldemar-lab"}\n')
    if names("heyvaldemar-lab\n")[0] == 0:
        failures.append("names-check: a name on the list that starts with the public handle passed")
    put('{"x": "%s/x"}\n' % os.path.join(base, "heyvaldemar-home"))
    os.makedirs(os.path.join(base, "heyvaldemar-home"), exist_ok=True)
    if names("my-secret-box\n", HOME=os.path.join(base, "heyvaldemar-home"))[0] == 0:
        failures.append("names-check: a home folder that starts with the public handle passed")
    put("not json at all\n")
    if names()[0] == 0:
        failures.append("names-check: a file that is not JSON passed")
    # a hex token is valid base64, and one that starts with e and a digit decodes to bytes that
    # start with "{": about one in twenty-six, of every digest and id a record holds. It is not a payload
    import random
    rng = random.Random(7)
    tokens = ["e%d%s" % (d, "".join(rng.choice("0123456789abcdef") for _ in range(30))) for d in range(10)]
    tokens += ["e240bdafa398d092", "e09d0643e8a33bde", "e829b0c2d86ae14b"]  # these decode to UTF-8 text that starts with "{"
    tokens += ["".join(rng.choice("0123456789abcdef") for _ in range(64)) for _ in range(40)]
    put(json.dumps({"digests": tokens, "nested": {"id": tokens[0]}}) + "\n")
    rc, said = names("my-secret-box\n")
    if rc != 0:
        failures.append("names-check: hex tokens were refused: %s" % said.strip()[:200])
    # a payload that is not text is no JSON, and a name in it is found all the same
    put('{"x": "%s"}\n' % base64.b64encode(b'{\xff\xfe\x80 a note of my-secret-box').decode())
    rc, said = names("my-secret-box\n")
    if rc == 0 or "holds a name" not in said:
        failures.append("names-check: a name in a payload that is not text was not found: %r" % said)
    put('{"x": "%s"}\n' % base64.b64encode(b'{\xff\xfe\x80 nothing of anybody').decode())
    if names("my-secret-box\n")[0] != 0:
        failures.append("names-check: a payload that is not text, and holds no name, was refused")
    # an escaped name in a payload that parses and holds a bad byte, and in one that does not parse and holds one
    for what, payload in (("a bad byte that parses", b'{"a": "my-\\u0073ecret-box \xff"}'), ("a bad byte that does not parse", b'{"a": "my-\\u0073ecret-box \xff"')):
        put('{"x": "%s"}\n' % base64.b64encode(payload).decode())
        if names("my-secret-box\n")[0] == 0:
            failures.append("names-check: an escaped name next to %s passed" % what)
    # a payload that is text, starts like JSON and does not parse is refused, and the reason is said without the value
    put('{"x": "%s"}\n' % base64.b64encode(b'{"a": "my-secret-box"').decode())
    rc, said = names("my-secret-box\n")
    if rc == 0 or "does not parse" not in said or "secret" in said.lower() or "string " not in said:
        failures.append("names-check: a cut-short JSON payload was not refused with its reason: %r" % said)
    # nesting: what a record really has passes, a bomb does not, and the reason names the limit
    deep = {"a": 1}
    for _ in range(11):
        deep = {"k": [deep]}
    put(json.dumps(deep) + "\n")
    if names("my-secret-box\n")[0] != 0:
        failures.append("names-check: a record nested 23 levels was refused")
    for _ in range(20):
        deep = {"k": deep}
    put(json.dumps(deep) + "\n")
    rc, said = names("my-secret-box\n")
    if rc == 0 or "nested deeper than" not in said:
        failures.append("names-check: a record nested past the limit was not refused with its reason: %r" % said)
    # records of the shape the repository's own signed runs have (depth 7, a bundle with a payload): read as the
    # check reads them, apart from the machine's own facts, which a runner's user name ("runner") is a word of
    import importlib.machinery
    loader = importlib.machinery.SourceFileLoader("names_check_module", names_check)
    nc = importlib.util.module_from_spec(importlib.util.spec_from_loader("names_check_module", loader))
    loader.exec_module(nc)
    for rel in ("52060174837.json", "52060174837.json.sigstore.json"):
        real = open(os.path.join(ROOT, "docs", "runs", rel), encoding="utf-8").read()
        try:
            seen = []
            nc.strings(json.loads(real, object_pairs_hook=nc.pairs), seen)
        except ValueError as err:
            failures.append("names-check: a real record, %s, was refused: %s" % (rel, err))
            continue
        planted = json.loads(real)
        planted["note"] = "seen at my-secret-box"
        if rel.endswith("sigstore.json"):
            planted["x"] = base64.b64encode(rb'{"a": "my-\u0073ecret-box"}').decode()
        seen = []
        nc.strings(json.loads(json.dumps(planted), object_pairs_hook=nc.pairs), seen)
        if not any("my-secret-box" in nc.normal(t) for t in seen):
            failures.append("names-check: a name in a real record, %s, was not found" % rel)
    put('{"schema": "run/0"}\n')
    # a list it cannot trust
    for what, text, mode in (("an empty list", "# nothing\n", 0o600), ("a list others can read", "my-secret-box\n", 0o644),
                             ("a list with a two-letter entry", "my-secret-box\nab\n", 0o600)):
        if names(text, mode)[0] == 0:
            failures.append("names-check: %s did not stop it" % what)
    if names("my-secret-box\n", NAMES_LIST=os.path.join(base, "nowhere"))[0] == 0:
        failures.append("names-check: a missing list did not stop it")
    link = os.path.join(base, "link.list")
    os.symlink(listing, link)
    if names("my-secret-box\n", NAMES_LIST=link)[0] == 0:
        failures.append("names-check: a link in place of the list did not stop it")
    # what it is shown
    if names("my-secret-box\n")[0] != 0:
        failures.append("names-check: a clean record was refused after the list was fixed")
    os.symlink(os.path.join(data, "run-1.json"), os.path.join(data, "run-2.json"))
    if names()[0] == 0:
        failures.append("names-check: a link among the files did not stop it")
    os.unlink(os.path.join(data, "run-2.json"))
    os.unlink(os.path.join(data, "run-1.json"))
    if names()[0] == 0:
        failures.append("names-check: an empty directory passed")

# the arm64 check: what it reads, with no network
spec = importlib.util.spec_from_file_location("platforms", os.path.join(ROOT, "scripts", "platforms.py"))
platforms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(platforms)
if platforms.split("python") != ("registry-1.docker.io", "library/python"):
    failures.append("platforms: a bare name is not the docker library's")
if platforms.split("ghcr.io/o/r") != ("ghcr.io", "o/r"):
    failures.append("platforms: a registry host was not kept")
for realm, ok in (("https://auth.docker.io/token", True), ("http://auth.docker.io/token", False),
                  ("file:///x", False), ("https://10.0.0.1/token", False),
                  ("https://localhost/token", False), ("https://[::1]/token", False)):
    if platforms.token_realm_ok(realm) != ok:
        failures.append("platforms: the token realm %s was %s" % (realm, "followed" if not ok else "refused"))
with tempfile.TemporaryDirectory() as d:
    open(os.path.join(d, "a.yaml"), "w").write("image: ghcr.io/o/r:1@sha256:%s\nx: tag: v1.2@sha256:%s\nz: i:1@sha256:%s\n" % ("c" * 64, "d" * 64, "0" * 64))
    found = platforms.images([d])
    if [r for r, _ in found] != ["ghcr.io/o/r"]:
        failures.append("platforms: read %s from a file with one image, a tag and a placeholder" % sorted(r for r, _ in found))
platforms.images = lambda paths: {("ghcr.io/o/r", "c" * 64): {"x.yaml"}}
for plats, wanted in ((["linux/amd64"], 1), (["linux/amd64", "linux/arm64"], 0)):
    platforms.platforms = lambda name, digest, plats=plats: plats
    sys.stdout = open(os.devnull, "w")
    got = platforms.main([])
    sys.stdout = sys.__stdout__
    if got != wanted:
        failures.append("platforms: an image with %s gave exit %s, wanted %s" % (plats, got, wanted))

print("\n".join(failures) or "the gates are shut where they should be, the lock refuses what its header forbids, the template carries nothing and the run script starts nothing")
sys.exit(1 if failures else 0)
