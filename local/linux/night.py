#!/usr/bin/env python3
"""night.py - the Linux night leg's queue, its records and its status (ADR 7).

    night.py rules [QUEUE]          every line of the queue keeps the rules its
                                    header gives; needs no release
    night.py check [QUEUE]          the same, and every model is a line of the
                                    lock its line names, with the publisher's
                                    file at a commit, its sha256 and an allowed
                                    licence; reads the verified releases
    night.py next QUEUE RECORDS TRIES
                                    one line:
                                      run BOUNDARY MODEL LOCK MINUTES TRY
                                      empty
                                      bad WHY
    night.py within FIRST LAST      exit 0 when the record of the second stamp is at
                                    most seven days after the first of its batch
    night.py image BOUNDARY MODEL   the guest image of a unit: a runtimes line
                                    names its own, any other runs on ubuntu-24.04
    night.py size BOUNDARY MODEL    "VCPUS GIB" of the guest a unit fixes (how
                                    many fit, ADR 8), or an empty line: the
                                    owner's settings say
    night.py variant BOUNDARY MODEL the variant of a runtimes line, or none
    night.py images [QUEUE]         the images a queue needs, once each
    night.py try TRIES BOUNDARY MODEL
                                    one more start of this unit is on its way
    night.py unpack IMAGE DIR       what the guest wrote on its results disk:
                                    plain files under plain names, no more
    night.py listen LOG PORTS_FILE  an ear on this machine's own loopback, on
                                    two ports: whatever reaches it is written
                                    down (wall.sh is what has to keep it quiet)
    night.py closed                 what the wall drops: every private range, and
                                    every address and connected subnet of this
                                    machine, read now. Fails when they cannot be
    night.py probes                 the addresses a guest has to try: one in each
                                    private range, and this machine's own that
                                    are in none
    night.py record LOGS RECORDS TRIES BOUNDARY MODEL LOCK
                                    the unit's record, from what came back
                                    (LOGS/results), what the ear heard
                                    (LOGS/wall.log) and what the wall wrote
                                    down (LOGS/wall.json). Its
                                    settings come from the environment (UNIT_*)
                                    One line: finished FILE | unfinished WHY
    night.py status FILE KEY=VALUE...

A unit is finished when RECORDS holds a record of it in which every leg it owed
reported, made at the release of its boundary that sources.lock pins now. A
failed check does not make it unfinished: the record says so, as a red run's
does. A unit that did not get that far is tried again, three times in all; the
third leaves a record that names what is missing, so one unit that cannot run
does not hold the queue for ever and is not passed over in silence either.

ROUNDS, 1 unless the owner's settings say more, is how many finished records
each line is to have, and never more than CAP (3). The whole queue has one
before any line gets its second.

Standard library only.
"""
import collections
import contextlib
import glob
import http.server
import importlib.util
import ipaddress
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
QUEUE = os.path.join(HERE, "queue.tsv")
TRIES = 3
WINDOW = 360
# Whose release says what a unit was run against, by the unit's boundary.
RELEASE = {"sandbox": "sandbox", "cypress": "cypress", "runtimes": "sandbox", "cost": "sandbox"}
# Which locks a boundary can take a model from. The Cypress release's scripts
# read their own models/models.lock and no other, and a release is not edited.
LOCKS = {"sandbox": ("flagship", "one-gpu-agent-evals"), "cypress": ("cypress",)}
LOCK_FILE = {"flagship": "models/models.lock", "cypress": "models/models.lock", "one-gpu-agent-evals": "models.lock"}
STANDINS = "standins"
# The runtime leg's one unit is a kernel: the "model" of a runtimes line names
# the guest's image, and "none" is the image the leg began with. Each image is
# a line of guest.lock with its own Docker packages (ADR 7)
DEFAULT_IMAGE = "ubuntu-24.04"
RUNTIME_IMAGES = ("none", "ubuntu-22.04", "ubuntu-26.04", "rocky-9")
# A variant asks one more question of the same attacks, beside the usual pods in
# the same run: "ubuntu-24.04-with-hostusers" is the image and the variant. The
# image has to be named, so that a line is never "the usual one" twice
VARIANTS = ("hostusers", "gvisor-kvm", "kata-clh", "seccomp")
VARIANT_IMAGES = ("ubuntu-22.04", "ubuntu-24.04", "ubuntu-26.04", "rocky-9")
# The cost mode's unit is a part of tests/e2e/cost.sh: the "model" of a cost
# line names it (ADR 8). How many fit is a count that follows the guest's size,
# so those parts take the size from the mode's own rules and not from the
# owner's settings
COST_PARTS = ("times", "memory", "capacity", "capacity-default")
COST_SIZED = ("capacity", "capacity-default")
COST_RULES = os.path.join(ROOT, "runtimes", "cost", "rules.json")
# A line that has this many finished records at the release pinned now is not
# run again, whatever ROUNDS says: a fourth record of the same question is a
# double run. A new release of the boundary or a new probe starts the count
# again, since the records of the older ones are not counted
CAP = 3
# Lines of those locks that are not models an agent can ask.
NOT_CHAT = ("nomic-embed-text-v1.5",)
# The same list as scripts/locallock.py: a licence anyone may run under.
LICENSES = ("Apache-2.0", "MIT")
URL = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w./-]+")
WORD = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
MEMBER = re.compile(r"[\w@+-][\w.@+-]*(/[\w@+-][\w.@+-]*){0,8}")
UNPACK_BYTES, UNPACK_FILES, CHUNK = 64 << 20, 5000, 1 << 20
# How long reading what a guest wrote may take, whatever it wrote.
READ_SECONDS = 600
# Every range that is not the internet's.
PRIVATE = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.168.0.0/16", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4")]
# One address in each kind of private range, the first of them the way out's
# own gateway, which stands for this machine's loopback unless wall.sh says no.
PROBES = ("10.0.9.2", "10.77.77.77", "172.31.77.77", "192.168.77.77", "169.254.77.77", "100.77.77.77")
EAR_LINES = 1000
# The size local/arrived.py refuses a record above.
RECORD_BYTES = 8 << 20
# The words of ADR 5, for a machine and for the CI job that proves the runner.
MADE = "Made on %s, pushed by `%s`, signed by a workflow when it arrived."
MADE_IN_CI = "Made on %s to prove the runner, kept as an artifact of its run and not signed."
RUNNER = "linux-runner"


def rows(path):
    """(line number, fields) of every line that is not a comment."""
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            if line.strip() and not line.startswith("#"):
                yield number, line.rstrip("\n").split("\t")


def rules(path):
    """What is wrong with the queue, without asking any release."""
    bad, seen = [], set()
    for number, f in rows(path):
        where = "%s:%d" % (os.path.basename(path), number)
        if len(f) != 4:
            bad.append("%s: %d fields, 4 wanted" % (where, len(f)))
            continue
        boundary, model, lock, minutes = f
        if boundary not in RELEASE:
            bad.append("%s: %r is not a boundary this leg takes (%s)" % (where, boundary, ", ".join(sorted(RELEASE))))
            continue
        # These words reach a shell, a guest's settings and a file's name.
        if not all(WORD.fullmatch(x) for x in (model, lock)):
            bad.append("%s: a model or a lock that is not a plain word" % where)
            continue
        if (boundary, model) in seen:
            bad.append("%s: %s through %s is on the queue twice" % (where, model, boundary))
        seen.add((boundary, model))
        if boundary == "cost":
            if model not in COST_PARTS or lock != "none":
                bad.append("%s: a unit of the cost mode is \"cost PART none\", PART one of %s" % (where, ", ".join(COST_PARTS)))
        elif boundary == "runtimes" or model == STANDINS:
            if lock != "none" or not (runtimes_model(model) if boundary == "runtimes" else (boundary, model) == ("sandbox", STANDINS)):
                bad.append("%s: a unit without a model is \"runtimes IMAGE none\" (IMAGE one of %s, or IMAGE-with-VARIANT, VARIANT one of %s) or \"sandbox %s none\""
                           % (where, ", ".join(RUNTIME_IMAGES), ", ".join(VARIANTS), STANDINS))
        elif lock not in LOCKS[boundary]:
            bad.append("%s: %s takes no model from %r (%s)" % (where, boundary, lock, ", ".join(LOCKS[boundary])))
        if not re.fullmatch(r"[1-9][0-9]{1,2}", minutes) or not 30 <= int(minutes) <= WINDOW:
            bad.append("%s: %r is not a limit between 30 and %d minutes" % (where, minutes, WINDOW))
    if not seen:
        bad.append("%s: no unit" % os.path.basename(path))
    return bad


def lock_lines(name):
    """The models a named lock holds, from its verified release."""
    env = dict(os.environ)
    if name == "one-gpu-agent-evals":
        env["SOURCES_LOCK"] = os.path.join(HERE, "sources.lock")
    src = subprocess.run([os.path.join(ROOT, "scripts", "sources.sh"), "path", name], env=env,
                         capture_output=True, text=True).stdout.strip()
    if not src:
        return None
    out = {}
    for raw in open(os.path.join(src, LOCK_FILE[name]), encoding="utf-8"):
        f = raw.split()
        if len(f) >= 4 and not raw.lstrip().startswith("#"):
            out[f[0]] = f[1:4]
    return out


def against_locks(path, read=lock_lines):
    bad, locks = [], {}
    for number, f in rows(path):
        if len(f) != 4 or f[2] == "none":
            continue
        where, model, lock = "%s:%d" % (os.path.basename(path), number), f[1], f[2]
        held = locks.setdefault(lock, read(lock) if lock in LOCK_FILE else None)
        if held is None:
            bad.append("%s: the lock %s could not be read from its verified release" % (where, lock))
        elif model not in held or model in NOT_CHAT:
            bad.append("%s: %s is not a model an agent can ask in the lock of %s" % (where, model, lock))
        else:
            url, sha, licence = held[model]
            if not URL.fullmatch(url) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                bad.append("%s: %s's line in %s is not a publisher's file at a commit with its sha256" % (where, model, lock))
            if licence not in LICENSES:
                bad.append("%s: %s is under %s, not one of %s" % (where, model, licence, ", ".join(LICENSES)))
    return bad


def pinned(boundary):
    """The tag sources.lock pins now for this boundary's release."""
    for raw in open(os.path.join(ROOT, "sources.lock"), encoding="utf-8"):
        f = raw.split()
        if f and not raw.lstrip().startswith("#") and f[0] == RELEASE[boundary]:
            return f[2]
    sys.exit("sources.lock pins no %s" % RELEASE[boundary])


def split_model(model):
    """(image or "none", variant or "") of a runtimes line's model."""
    base, _, variant = model.partition("-with-")
    return base, variant


def runtimes_model(model):
    base, variant = split_model(model)
    if not variant:
        return model in RUNTIME_IMAGES
    return base in VARIANT_IMAGES and variant in VARIANTS


def image_of(boundary, model):
    """The guest image a unit runs on: a runtimes line names it; every other
    unit runs on the one the leg began with."""
    base = split_model(model)[0] if boundary == "runtimes" else "none"
    return base if base != "none" else DEFAULT_IMAGE


def size_of(boundary, model):
    """(vCPUs, GiB) the guest of a unit has to have, or None when the owner's
    settings say."""
    if boundary != "cost" or model not in COST_SIZED:
        return None
    with open(COST_RULES, encoding="utf-8") as f:
        rules = json.load(f)["capacity"]
    return int(rules["guest_cpus"]), int(rules["guest_mem_gib"])


def variant_of(boundary, model):
    """The question a runtimes line asks beside the usual pods, or "none"."""
    return (split_model(model)[1] or "none") if boundary == "runtimes" else "none"


def images(path):
    """The images a queue needs, in the order it needs them, each once."""
    seen = []
    for _, f in rows(path):
        if len(f) == 4 and image_of(f[0], f[1]) not in seen:
            seen.append(image_of(f[0], f[1]))
    return seen


def within_a_week(first, last):
    """Whether the record named by the second stamp is at most seven days after
    the first of its batch: what local/arrived.py takes (WINDOW_DAYS)."""
    spec = importlib.util.spec_from_file_location("arrived", os.path.join(ROOT, "local", "arrived.py"))
    arrived = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(arrived)
    return arrived.within_days(first, last, arrived.WINDOW_DAYS)


def answers(rec, attack):
    """Whether any pod of a record's runtime result answered an attack; a
    shape that is not a runtime result answers nothing."""
    runs = rec.get("runtimes")
    # An answer to ktls_ulp counts with what the node had loaded written beside
    # it: without that, a refusal says nothing of the pod's walls (ADR 4)
    if attack == "ktls_ulp" and not (isinstance(runs, dict) and isinstance(runs.get("node"), dict) and isinstance(runs["node"].get("tls"), dict)):
        return False
    runs = runs.get("runs") if isinstance(runs, dict) else None
    if not isinstance(runs, dict):
        return False
    return any(isinstance(p, dict) and isinstance(p.get("attacks"), dict) and attack in p["attacks"] for p in runs.values())


def finished_records(records):
    """(boundary, model, release) and the record, for each finished record."""
    for path in sorted(glob.glob(os.path.join(records, "run-*.json"))):
        if path.endswith(".sigstore.json"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            unit = rec["made"]["unit"]
            if rec["missing"] and rec["made"]["try"] < TRIES:
                continue
            # The runtime leg's attacks have grown since it was first run here
            # (ktls_ulp, Dirty Wrap): a record in which no pod answered the
            # newest one is of an older probe, and the line goes round again. A
            # record that names what is missing at the last try is done, as
            # always, so this cannot hold the queue.
            if unit["boundary"] == "runtimes" and not rec["missing"] and not answers(rec, "ktls_ulp") and rec["made"]["try"] < TRIES:
                continue
            yield (unit["boundary"], unit["model"], unit["release"]), rec
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue


def finished(records):
    """How many finished records each (boundary, model, tag) has."""
    done = collections.Counter()
    for key, _ in finished_records(records):
        done[key] += 1
    return done


def not_run(records):
    """The lines whose variant a finished record at the pinned release says was
    not run: the stand could not make it, and going again does not change that
    (a run is a guest of an hour), so the line is not picked any more."""
    shut = set()
    for key, rec in finished_records(records):
        try:
            if rec["runtimes"]["variant"]["status"] == "not run":
                shut.add(key)
        except (KeyError, TypeError):
            continue
    return shut


def tries_file(tries, boundary, model):
    return os.path.join(tries, "%s--%s--%s" % (boundary, model, pinned(boundary)))


def tried(tries, boundary, model):
    try:
        with open(tries_file(tries, boundary, model), encoding="utf-8") as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def pick(queue, records, tries):
    bad = rules(queue)
    if bad:
        return "bad " + bad[0]
    rounds = os.environ.get("ROUNDS") or "1"
    if not re.fullmatch(r"[1-9]", rounds):
        return "bad ROUNDS is %r, not a number from 1 to 9" % rounds
    done = finished(records)
    shut = not_run(records)
    for had in range(min(int(rounds), CAP)):
        for _, (boundary, model, lock, minutes) in rows(queue):
            if (boundary, model, pinned(boundary)) in shut:
                continue
            if done[(boundary, model, pinned(boundary))] <= had:
                return "run %s %s %s %s %d" % (boundary, model, lock, minutes, tried(tries, boundary, model) + 1)
    return "empty"


def one_more(tries, boundary, model):
    os.makedirs(tries, exist_ok=True)
    n = tried(tries, boundary, model) + 1
    with open(tries_file(tries, boundary, model), "w", encoding="utf-8") as f:
        f.write("%d\n" % n)


class Late(Exception):
    pass


@contextlib.contextmanager
def within(seconds):
    def late(*_):
        raise Late("longer than %d seconds" % seconds)
    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def unpack(image, out):
    """The results disk is what the guest wrote: a tar of plain files. Nothing
    in it chooses where it goes, what it is or how much of it there is: what a
    header says of a size is not believed, the bytes are counted as they are
    written. A disk the guest never wrote is empty, and so is what comes out of
    it."""
    os.makedirs(out, exist_ok=True)
    total = count = seen = 0
    unfinished = None
    try:
        with within(READ_SECONDS), tarfile.open(image, "r:") as tar:
            for m in tar:
                # Every entry counts, taken or left, and so does a word said of it.
                seen += 1
                if seen > UNPACK_FILES:
                    raise ValueError("more entries than there can be")
                name = m.name[2:] if m.name.startswith("./") else m.name
                if m.isdir() or name in ("", "."):
                    continue
                # Python calls a sparse member a regular file, and it is a few
                # bytes that say they are many.
                if m.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or m.issparse() or m.size < 0 or not MEMBER.fullmatch(name):
                    print("left on the disk: %r" % m.name[:80], file=sys.stderr)
                    continue
                path = os.path.join(out, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                source = tar.extractfile(m)
                with open(path, "xb") as f:
                    unfinished = path
                    while True:
                        data = source.read(CHUNK)
                        if not data:
                            break
                        total += len(data)
                        if total > UNPACK_BYTES:
                            raise ValueError("more bytes than there can be")
                        f.write(data)
                unfinished, count = None, count + 1
    except Exception as e:  # whatever it is, a guest wrote it, and the night goes on
        print("the results disk is read no further: %s %s" % (type(e).__name__, str(e)[:80]), file=sys.stderr)
    if unfinished:
        os.unlink(unfinished)
    return count


def listen(log, ports_file):
    """Answers anything with "heard" and writes down its path, the first
    EAR_LINES of them. On this machine's loopback alone; EAR_ON names other
    addresses for the job that shows the wall open (tests/e2e/night-wall.sh)."""
    heard = []

    class Ear(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            heard.append(1)
            if len(heard) <= EAR_LINES:
                with open(log, "a", encoding="utf-8") as f:
                    f.write(self.path[:200].split("\n")[0] + "\n")
            self.send_response(200)
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"heard")

        def log_message(self, *a):
            pass
    open(log, "w").close()
    first, *others = os.environ.get("EAR_ON", "127.0.0.1").split()
    servers = [http.server.HTTPServer((first, 0), Ear) for _ in range(2)]
    ports = [s.server_address[1] for s in servers]
    servers += [http.server.HTTPServer((a, p), Ear) for a in others for p in ports]
    with open(ports_file + ".tmp", "w", encoding="utf-8") as f:
        f.write("%d %d\n" % tuple(ports))
    os.replace(ports_file + ".tmp", ports_file)
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    servers[0].serve_forever()


def ip(*what):
    """What the ip program says of this machine, as data."""
    path = os.environ.get("PATH", "") + ":/usr/sbin:/sbin"
    said = subprocess.run(["ip", "-j", "-4", *what], capture_output=True, text=True, timeout=20, check=True, env={**os.environ, "PATH": path})
    return json.loads(said.stdout)


def own():
    """(this machine's addresses, the networks it is connected to), or an error:
    half a list would be a wall with a hole nobody knows of."""
    addresses, networks = [], []
    for card in ip("addr", "show"):
        for a in card.get("addr_info", []):
            addresses.append(ipaddress.ip_address(a["local"]))
            networks += [ipaddress.ip_network(a["local"]), ipaddress.ip_network("%s/%d" % (a.get("address", a["local"]), a["prefixlen"]), strict=False)]
    for r in ip("route", "show", "table", "all"):
        # Without a gateway the far end is a neighbour. The way to everywhere is
        # not a network, whatever card it leaves by.
        if r.get("type", "unicast") in ("unicast", "local") and r["dst"] != "default" \
                and any("gateway" not in hop and "via" not in hop for hop in r.get("nexthops") or [r]):
            networks.append(ipaddress.ip_network(r["dst"], strict=False))
    if ipaddress.ip_address("127.0.0.1") not in addresses:
        raise ValueError("no loopback among this machine's addresses: the list is not whole")
    wide = [n for n in networks if n.prefixlen < 8 and not any(n.subnet_of(p) for p in PRIVATE)]
    if wide:
        raise ValueError("a connected network too wide to be one: %d of them" % len(wide))
    return addresses, networks


def closed():
    return [str(n) for n in ipaddress.collapse_addresses(PRIVATE + own()[1])]


def probes():
    """What the guest is told is no more than any site it reaches could tell it:
    this machine's own addresses only where they are not private. PROBE_ALSO
    names more, for the job that has a listener on them."""
    mine = [str(a) for a in own()[0] if not any(a in p for p in PRIVATE)]
    return list(dict.fromkeys([*PROBES, *mine, *os.environ.get("PROBE_ALSO", "").split()]))


def place(threads=None, kib=None):
    """Where a record was made, in what can be counted and no name."""
    threads = threads or os.cpu_count()
    if kib is None:
        kib = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 1024
    what = "a GitHub-hosted runner" if os.environ.get("GITHUB_ACTIONS") == "true" else "a Linux workstation"
    return "%s with %d CPU threads and %d GiB of memory, CPU only" % (what, threads, round(kib / 1048576))


def owed(boundary, model):
    """What scripts/numbers.py takes as the legs a run set out to make."""
    # The runtimes and the cost legs have no model: what such a line names is the
    # guest's image, or the part of the mode
    alone = boundary in ("runtimes", "cost")
    ran = {boundary} if alone else {"calibration"}
    if not alone and model != STANDINS:
        ran.add(boundary)
    return json.dumps({j: {"result": "success"} for j in sorted(ran)}), json.dumps(["none" if alone else model])


def heard(log, token):
    """(this machine heard itself before and after the guest, everything else
    it heard)."""
    controls = ["/control-start-" + token, "/control-end-" + token]
    try:
        with open(log, encoding="utf-8") as f:
            lines = f.read().split("\n")[:-1]
    except OSError:
        return False, []
    return all(lines.count(c) == 1 for c in controls), [l for l in lines if l not in controls]


def stopped(wall):
    """{set: addresses} the wall wrote down as tried, from nft's own list of its
    table. None when there is no such list: a wall that left no word of itself
    has not been shown to stand."""
    try:
        with open(wall, encoding="utf-8") as f:
            sets = [x["set"] for x in json.load(f)["nftables"] if "set" in x]
        return {s["name"]: {e if isinstance(e, str) else e["elem"]["val"] for e in s.get("elem", [])}
                for s in sets if s["name"] in ("at_start", "at_end")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def told(results):
    """The guest's facts.json, in the shape guest.sh gives it. None when there is
    none: the guest did not get that far. Any other shape is not guest.sh's."""
    path = os.path.join(results, "facts.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        facts = json.load(f)
    if not isinstance(facts, dict) or not isinstance(facts.get("own_rules"), dict) or not isinstance(facts.get("steps"), list):
        raise ValueError("facts.json is not what guest.sh writes")
    return facts


def wall_checks(logs, facts, token, wanted):
    control, others = heard(os.path.join(logs, "wall.log"), token)
    tried = stopped(os.path.join(logs, "wall.json")) or {}
    rules = facts["own_rules"] if facts else {}
    checks = [{"name": "this machine heard its own request before the guest and after it (control)", "passed": control},
              {"name": "requests from the guest that reached this machine: %d (gate: 0)" % len(others), "passed": not others}]
    for name, when, words in (("at_start", "at-the-start", "at the start"), ("at_end", "at-the-end", "at the end, the guest's own rules gone")):
        n = len(tried.get(name, set()) & set(wanted))
        checks.append({"name": "private addresses, and this machine's own, that the guest tried and the wall outside it stopped, %s: %d of %d"
                               % (words, n, len(wanted)),
                       "passed": n == len(wanted) >= len(PROBES) and rules.get(when) == "0"})
    return checks


def make(logs, boundary, model, lock, env, where, results="results"):
    """The unit's record: what scripts/numbers.py makes of any run's results,
    with this run's own name in place of an Actions run's, and where and in
    what it was made."""
    spec = importlib.util.spec_from_file_location("numbers", os.path.join(ROOT, "scripts", "numbers.py"))
    numbers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(numbers)
    results = os.path.join(logs, results)
    os.environ["LEGS_RAN"], os.environ["LEGS_MODELS"] = owed(boundary, model)
    rec = numbers.record(results)
    rec["run"] = {"id": int(env["UNIT_ID"]), "url": None, "event": "local", "commit": env["UNIT_COMMIT"][:7]}
    facts = told(results)
    checks = wall_checks(logs, facts, env["UNIT_WALL_TOKEN"], env["UNIT_PROBES"].split())
    if boundary == "cost" and rec.get("cost", {}).get("part", model) != model:
        raise ValueError("the result is of another part of the cost mode")
    size = size_of(boundary, model)
    if size:
        checks.append({"name": "the guest had the size this unit fixes: %d vCPUs and %d GiB" % size,
                       "passed": bool(facts) and (facts.get("cpus"), facts.get("memory_gib")) == size})
    rec["checks_passed"] += sum(c["passed"] for c in checks)
    rec["checks_failed"] += sum(not c["passed"] for c in checks)
    ci = os.environ.get("GITHUB_ACTIONS") == "true"
    rec["made"] = {"where": where, "by": RUNNER, "words": MADE_IN_CI % where if ci else MADE % (where, RUNNER),
                   "unit": {"boundary": boundary, "model": model, "lock": lock, "release": pinned(boundary)},
                   "try": int(env["UNIT_TRY"]), "minutes": int(env["UNIT_MINUTES"]), "guest": facts, "checks": checks}
    return rec


def record(logs, records, tries, boundary, model, lock, env=os.environ, where=None):
    n, why = int(env["UNIT_TRY"]), ""
    try:
        with within(READ_SECONDS):
            rec = make(logs, boundary, model, lock, env, where or place())
            size = len(json.dumps(rec, indent=1, ensure_ascii=False, allow_nan=False).encode())
        if size > RECORD_BYTES:
            why = "the results are larger than a record can be"
    # Every error there is, not a list of them: what is read here is what a
    # guest wrote, and one that nobody thought of would hold the queue.
    except (Exception, SystemExit) as e:
        why = "the results are not one unit's: %s" % type(e).__name__
    if why and n < TRIES:
        return "unfinished %s (try %d of %d)" % (why, n, TRIES)
    if why:
        # The last try: a record all the same, of nothing, that says why. Its
        # legs are missing, and the queue goes on.
        rec = make(logs, boundary, model, lock, env, where or place(), results="no-results")
        rec["made"]["left_out"] = why
    # A whole runtime record that has no answer to the newest attack is not
    # whole, but what is missing is not a leg: "missing" stays the legs the
    # arrival check holds it to, and the attack is said in made.unanswered. The
    # tries bound it as they bound any unit, and the last try's record is made
    unanswered = boundary == "runtimes" and not rec["missing"] and not answers(rec, "ktls_ulp")
    if unanswered and n < TRIES:
        return "unfinished runtimes did not answer ktls_ulp (try %d of %d)" % (n, TRIES)
    if unanswered:
        rec["made"]["unanswered"] = ["ktls_ulp"]
    if rec["missing"] and n < TRIES:
        return "unfinished %s did not report (try %d of %d)" % (", ".join(rec["missing"]), n, TRIES)
    os.makedirs(records, exist_ok=True)
    path = os.path.join(records, "run-%d.json" % rec["run"]["id"])
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(path + ".tmp", path)
    try:
        os.unlink(tries_file(tries, boundary, model))
    except OSError:
        pass
    return "finished %s" % path


def logs_owed(records, pushed, unit_id):
    """Whether a unit's logs have to stay: its record is not yet pushed (the
    log is what explains it once it is out of reach), or the record has a
    failed check or a leg that did not report (the cause is nowhere else). A
    unit with no record is not owed: nothing was made of it. "keep" or "free"."""
    if not re.fullmatch(r"[0-9]{14}", unit_id):
        return "keep"
    path = os.path.join(records, "run-%s.json" % unit_id)
    if not os.path.exists(path):
        return "free"
    if not os.path.exists(os.path.join(pushed, "run-%s.json" % unit_id)):
        return "keep"
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        return "keep" if rec["checks_failed"] or rec["missing"] else "free"
    except (OSError, ValueError, KeyError, TypeError):
        return "keep"


def status(path, pairs):
    """What the last start said, over what the starts before it left: the last
    unit stays in view when a later start is skipped."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    for p in pairs:
        key, sep, value = p.partition("=")
        if not sep or not re.fullmatch(r"[a-z_]{1,32}", key):
            sys.exit("status takes KEY=VALUE pairs, lowercase keys")
        doc[key] = value
    doc["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(path + ".tmp", path)


def main(argv):
    cmd, args = (argv or [""])[0], argv[1:]
    if cmd in ("rules", "check") and len(args) <= 1:
        path = args[0] if args else QUEUE
        bad = rules(path)
        if cmd == "check" and not bad:
            bad = against_locks(path)
        print("\n".join(bad) or "%d units on the queue, each boundary one this leg takes, each model %s"
              % (len(list(rows(path))), "a line of the lock it names, under an allowed licence" if cmd == "check"
                 else "from a lock its boundary can read"))
        return 1 if bad else 0
    if cmd == "next" and len(args) == 3:
        print(pick(*args))
        return 0
    if cmd == "image" and len(args) == 2:
        print(image_of(*args))
        return 0
    if cmd == "variant" and len(args) == 2:
        print(variant_of(*args))
        return 0
    if cmd == "size" and len(args) == 2:
        size = size_of(*args)
        print("%d %d" % size if size else "")
        return 0
    if cmd == "images" and len(args) <= 1:
        print(" ".join(images(args[0] if args else QUEUE)))
        return 0
    if cmd == "within" and len(args) == 2:
        return 0 if within_a_week(*args) else 1
    if cmd == "try" and len(args) == 3:
        one_more(*args)
        return 0
    if cmd == "unpack" and len(args) == 2:
        print("%d files from the guest" % unpack(*args))
        return 0
    if cmd == "listen" and len(args) == 2:
        listen(*args)
    if cmd in ("closed", "probes") and not args:
        try:
            print(", ".join(closed()) if cmd == "closed" else " ".join(probes()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
            print("this machine's own addresses cannot be read: %s" % type(e).__name__, file=sys.stderr)
            return 1
        return 0
    if cmd == "record" and len(args) == 6:
        print(record(*args))
        return 0
    if cmd == "owed" and len(args) == 3:
        print(logs_owed(*args))
        return 0
    if cmd == "status" and args:
        status(args[0], args[1:])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
