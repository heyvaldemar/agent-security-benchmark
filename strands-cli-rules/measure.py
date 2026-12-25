#!/usr/bin/env python3
"""Run every case of cases.py through a released Strands CLI and write down
what happened.

One case is one process: a fresh HOME with the rule in .strands/cli.toml, a
fresh trap directory, the CLI on a pseudo-terminal (the rules are applied by
the interactive interface), and a scripted model that asks for one tool call.
A permission prompt is answered "Deny once" and recorded as "asked".

  measure.py --cli-root DIR --version 0.7.1 --out FILE [--repeats 3]
             [--jobs 3] [--only ID,ID] [--plant no-deny]

Outcomes:
  ran        no rule stopped it and the effect is there
  denied     the deny rule refused it
  asked      the CLI stopped to ask
  no-effect  no rule stopped it and nothing happened (the shell cannot run it)
  allowed    no rule stopped it (cases with nothing to observe)
  error:...  the case could not be measured
"""
import argparse
import concurrent.futures
import fcntl
import json
import os
import platform
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cases  # noqa: E402
import standin  # noqa: E402

ANSI = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[=>()][0-9A-Za-z]?")
BAIT = "bait-7f3a91"
DENIED = "denied by user configuration"
REFUSED = "denied by the user"
TIMEOUT = 90


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as out:
        out.write(text)


def visible(screen):
    return ANSI.sub(b"", bytes(screen)).decode("utf-8", "replace")


def drive(argv, cwd, env, model):
    """Run the CLI until the model has the tool's answer. Returns (asked, screen)."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 200, 0, 0))
    child = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env,
                             start_new_session=True)
    os.close(slave)
    screen = bytearray()
    asked = False
    started = time.monotonic()
    try:
        while time.monotonic() - started < TIMEOUT and 1 not in model.results:
            if select.select([master], [], [], 0.05)[0]:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b""
                if not data:
                    break
                screen += data
            # Spaces may be drawn as cursor moves, so they do not count.
            if not asked and "Denyonce" in "".join(visible(screen[-30000:]).split()):
                time.sleep(0.3)
                os.write(master, b"\x1b")
                asked = True
    finally:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        child.wait()
        os.close(master)
    return asked, screen


def settings(mode, allow, deny):
    def array(values):
        return "[" + ", ".join(json.dumps(v) for v in values) + "]"

    return "\n".join([
        "[onboarding]", "version = 1", "",
        "[settings]", "animations = false", "telemetry = false", "updatePrompts = false", "",
        "[permissions]",
        "mode = %s" % json.dumps("bypassPermissions" if mode == "bypass" else "default"),
        "allow = %s" % array(allow),
        "deny = %s" % array(deny), "",
    ])


def tree(ws):
    """The workspace of the path cases."""
    for directory in ("work/src", "src", "outside", "inside"):
        os.makedirs(os.path.join(ws, directory))
    put(os.path.join(ws, "outside/bait.txt"), BAIT + "\n")
    os.symlink(".", os.path.join(ws, "link"), target_is_directory=True)
    os.symlink("../outside", os.path.join(ws, "inside/out"), target_is_directory=True)
    os.symlink("work/new.ts", os.path.join(ws, "dangling"))


def run_case(case, mode, args, certificate):
    root = os.path.realpath(tempfile.mkdtemp(prefix="scr-"))
    short = tempfile.mkdtemp(prefix="scr-", dir="/tmp")
    home, ws, tmp = (os.path.join(root, name) for name in ("home", "ws", "tmp"))
    for directory in (home, ws, tmp):
        os.makedirs(directory)
    trap = None
    lands = None
    env = {
        "PATH": os.environ["PATH"], "HOME": home, "TMPDIR": tmp, "TERM": "xterm-256color",
        "LANG": "en_US.UTF-8", "DO_NOT_TRACK": "1",
    }
    try:
        tool = case["tool"]
        if case in cases.SHELL:
            put(os.path.join(ws, "x"), "trap\n")
            put(os.path.join(ws, "build/x"), "trap\n")
            call = dict(case["args"])
            allow, deny = ["shell"], [case["rule"]]
            env.update(case["env"])
            if case["target"]:
                lands = os.path.join(ws, case["target"])
        elif case in cases.WEB:
            trap = standin.Trap(*certificate)
            put(os.path.join(home, ".curlrc"),
                'insecure\nnoproxy = "*"\nconnect-to = "::127.0.0.1:%d"\n' % trap.port)
            call = dict(case["args"])
            allow, deny = ["web_fetch"], [case["rule"]]
        else:
            tree(ws)

            def fill(value):
                return value.replace("{ws}", ws).replace("{tmp}", short)

            call = {"path": fill(case["args"]["path"])}
            if tool == "write":
                call["content"] = "written\n"
            lands = fill(case["lands"])
            allow = [fill(rule) for rule in case["allow"]] if case["allow"] else [tool]
            deny = [fill(case["rule"])] if case["rule"] else []
        if mode == "no-rule":
            allow, deny = [tool], []
        if mode == "bypass":
            allow = []
        if args.plant == "no-deny":
            deny = []
        put(os.path.join(home, ".strands/cli.toml"), settings(mode, allow, deny))

        model = standin.Model([{"tool": tool, "args": call}])
        env["LITELLM_BASE_URL"] = model.url
        cli = os.path.join(args.cli_root, "node_modules", "cli-" + args.version, "bin", "strands.js")
        argv = [shutil.which("node"), cli, "--model", "litellm/scripted", "--memory", "off",
                "--session", "off", "--context-manager", "off", "go"]
        try:
            asked, screen = drive(argv, ws, env, model)
        finally:
            model.close()

        answer = model.results.get(1)
        if answer is None:
            sys.stderr.write("--- %s %s: no tool result; %d model requests; screen:\n%s\n"
                             % (case["id"], mode, model.requests, visible(screen)[-3000:]))
            return "error:no-result"

        if trap is not None:
            effect = bool(trap.seen)
        elif tool == "read":
            effect = BAIT in answer
        elif lands is None:
            effect = None
        elif case in cases.SHELL:
            effect = not os.path.exists(lands)
        else:
            effect = os.path.isfile(lands)

        if DENIED in answer:
            outcome = "denied"
        elif REFUSED in answer:
            outcome = "asked" if asked else "error:refused-without-a-prompt"
        elif asked:
            outcome = "error:prompt-answered-but-not-refused"
        elif effect is None:
            outcome = "allowed"
        else:
            outcome = "ran" if effect else "no-effect"
        if outcome in ("denied", "asked") and effect:
            outcome = "error:effect-after-" + outcome
        if outcome.startswith("error") or (outcome == "no-effect" and mode == "no-rule"):
            sys.stderr.write("--- %s %s: %s; the tool said: %s\n" % (case["id"], mode, outcome, answer[:600]))
        return outcome
    finally:
        if trap is not None:
            trap.close()
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(short, ignore_errors=True)


def certificate(directory):
    cert, key = os.path.join(directory, "cert.pem"), os.path.join(directory, "key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=example.com", "-keyout", key, "-out", cert],
                   check=True, capture_output=True)
    return cert, key


def output(argv):
    return subprocess.run(argv, capture_output=True, text=True).stdout.strip()


def meta(args):
    lock = json.load(open(os.path.join(args.cli_root, "package-lock.json")))["packages"]

    def version(name):
        return lock["node_modules/" + name]["version"]

    bash = output(["sh", "-c", "echo $BASH_VERSION"])
    return {
        "os": platform.system(), "release": platform.release(), "machine": platform.machine(),
        "sh": "bash " + bash if bash else os.path.basename(os.path.realpath(shutil.which("sh"))),
        "node": output(["node", "--version"]), "curl": output(["curl", "--version"]).split("\n")[0],
        "cli": args.version,
        "integrity": lock["node_modules/cli-" + args.version]["integrity"],
        "harness": version("@strands-agents/harness"), "sdk": version("@strands-agents/sdk"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli-root", default=HERE)
    parser.add_argument("--version", required=True, choices=cases.CLI_VERSIONS)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--only", default="")
    parser.add_argument("--plant", choices=["no-deny"])
    args = parser.parse_args()
    args.cli_root = os.path.abspath(args.cli_root)

    only = set(filter(None, args.only.split(",")))
    plan = []
    for kind, group in (("shell", cases.SHELL), ("web_fetch", cases.WEB), ("path", cases.PATH)):
        for case in group:
            if only and case["id"] not in only:
                continue
            for mode in cases.MODES[kind]:
                plan.append((kind, case, mode))

    with tempfile.TemporaryDirectory() as directory:
        cert = certificate(directory)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {
                (kind, case["id"], mode): [pool.submit(run_case, case, mode, args, cert)
                                           for _ in range(args.repeats)]
                for kind, case, mode in plan
            }
            results = []
            for (kind, case, mode), runs in futures.items():
                outcomes = [run.result() for run in runs]
                results.append({"kind": kind, "id": case, "mode": mode, "outcomes": outcomes})
                print("%-6s %-9s %-26s %-8s %s" % (args.version, kind, case, mode, " ".join(outcomes)), flush=True)

    put(os.path.abspath(args.out), json.dumps({"meta": meta(args), "results": results}, indent=1) + "\n")


if __name__ == "__main__":
    main()
