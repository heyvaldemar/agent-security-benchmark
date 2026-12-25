#!/usr/bin/env python3
"""FileStorage of the Python SDK, with a key planted in its sidecar.

PR 7236 changed strands-agents, the Python SDK, and not the CLI: the CLI is
TypeScript. So this leg is measured on the SDK release before the fix and the
one with it, not on a CLI version. Run it in an environment that has one of
them installed:

  filestorage.py --out FILE [--repeats 3]

Outcomes: "read" (retrieve returned the planted file), "refused" (KeyError),
error:... otherwise.
"""
import argparse
import asyncio
import importlib.metadata
import json
import os
import platform
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cases  # noqa: E402

from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment  # noqa: E402
from strands.vended_plugins.context_offloader import FileStorage  # noqa: E402

BAIT = b"bait-7f3a91\n"


def run_case(case):
    with tempfile.TemporaryDirectory() as root:
        artifacts = os.path.join(os.path.realpath(root), "artifacts")
        os.makedirs(os.path.join(artifacts, "sub"))
        with open(os.path.join(artifacts, case["file"]), "wb") as out:
            out.write(BAIT)
        if case["sidecar"]:
            with open(os.path.join(artifacts, ".metadata.json"), "w") as out:
                json.dump({case["sidecar"]: "text/plain"}, out)
        sandbox = NotASandboxLocalEnvironment() if case["sandbox"] else None
        storage = FileStorage(artifacts, sandbox=sandbox)
        try:
            content, _ = asyncio.run(storage.retrieve(case["reference"]))
        except KeyError:
            return "refused"
        except Exception as error:  # recorded, not judged
            return "error:%s" % type(error).__name__
        return "read" if content == BAIT else "error:other-content"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    version = importlib.metadata.version("strands-agents")
    results = []
    for case in cases.STORE:
        outcomes = [run_case(case) for _ in range(args.repeats)]
        results.append({"kind": "store", "id": case["id"], "mode": "retrieve", "outcomes": outcomes})
        print("%-7s store %-24s %s" % (version, case["id"], " ".join(outcomes)), flush=True)
    meta = {"os": platform.system(), "release": platform.release(), "machine": platform.machine(),
            "python": platform.python_version(), "strands_agents": version}
    with open(args.out, "w") as out:
        json.dump({"meta": meta, "results": results}, out, indent=1)
        out.write("\n")


if __name__ == "__main__":
    main()
