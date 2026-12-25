#!/usr/bin/env python3
"""The judgement half of the second pin scheme (ADR 6), with no network in it.

    boxpin.py lock                    the shape of box.lock
    boxpin.py judge STATEMENT         is this attestation statement the one box.lock pins
    boxpin.py cases                   the recorded statement passes, each broken copy fails

scripts/box.sh fetches the release and runs cosign; what the verified
statement says is judged here, so the judgement can be shown a statement that
lies (tests/static/fixtures/box/statement.json, broken one field at a time).
"""
import copy
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "static", "fixtures", "box", "statement.json")
PRED = "https://slsa.dev/provenance/v1"


def read_lock(path=None):
    path = path or os.path.join(ROOT, "box.lock")
    rows = []
    for raw in open(path, encoding="utf-8"):
        f = raw.split()
        if f and not raw.lstrip().startswith("#"):
            rows.append(f)
    return rows


def lock_problems(rows):
    bad = []
    if len(rows) != 1:
        return ["box.lock: %d pins, not one" % len(rows)]
    f = rows[0]
    if len(f) != 7:
        return ["box.lock: a line that is not name, repository, tag, commit, asset, sha256, identity"]
    name, repo, tag, commit, asset, sha, ident = f
    if repo != "strands-agents/box":
        bad.append("box.lock: %s is not the Strands Box repository" % repo)
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        bad.append("box.lock: %s is not a release tag" % tag)
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        bad.append("box.lock: the tag's commit is not a full 40-hex commit")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        bad.append("box.lock: no sha256 of the asset")
    if "box-cli" in asset or not re.fullmatch(r"box-v[0-9.]+-linux-x86_64\.tar\.gz", asset) or tag not in asset:
        bad.append("box.lock: %s is not the Box Core archive of %s for Linux x86_64" % (asset, tag))
    if re.search(r"[*?\[\]()|^$+{}\\]", ident) or not ident.startswith("https://github.com/%s/.github/workflows/" % repo) or not re.search(r"@refs/(heads|tags)/[A-Za-z0-9._/-]+$", ident):
        bad.append("box.lock: the signing identity is not one exact workflow of %s" % repo)
    return bad


def judge(statement, row):
    """Problems with a statement cosign has already verified, for one lock row."""
    _, repo, tag, commit, asset, sha, ident = row
    bad = []
    if statement.get("_type") != "https://in-toto.io/Statement/v1":
        bad.append("not an in-toto statement")
    if statement.get("predicateType") != PRED:
        bad.append("predicate type is %r, not SLSA provenance v1" % statement.get("predicateType"))
    subjects = {s.get("name"): (s.get("digest") or {}).get("sha256") for s in statement.get("subject", [])}
    if subjects.get(asset) != sha:
        bad.append("the attestation's subjects do not include %s at the pinned sha256" % asset)
    pred = statement.get("predicate") or {}
    deps = (pred.get("buildDefinition") or {}).get("resolvedDependencies") or []
    commits = {(d.get("digest") or {}).get("gitCommit") for d in deps if repo in (d.get("uri") or "")}
    if commits != {commit}:
        bad.append("the build commit is %s, the pinned tag points to %s" % (sorted(c or "none" for c in commits), commit))
    if ((pred.get("buildDefinition") or {}).get("externalParameters") or {}).get("workflow", {}).get("repository", "https://github.com/" + repo) != "https://github.com/" + repo:
        bad.append("built from another repository")
    return bad


def cases():
    row = read_lock()[0]
    base = json.load(open(FIXTURE, encoding="utf-8"))
    out = []
    got = judge(base, row)
    if got:
        out.append("the recorded statement of the pinned release is refused: %s" % "; ".join(got))

    def broken(why, edit):
        s = copy.deepcopy(base)
        edit(s)
        if not judge(s, row):
            out.append("a statement with %s is accepted" % why)

    def other_asset(s):
        for x in s["subject"]:
            if x["name"] == row[4]:
                x["digest"]["sha256"] = "0" * 64
    broken("the asset at another sha256", other_asset)
    broken("the asset left out of its subjects", lambda s: s.update(subject=[x for x in s["subject"] if x["name"] != row[4]]))
    broken("another commit", lambda s: s["predicate"]["buildDefinition"]["resolvedDependencies"][0]["digest"].update(gitCommit="0" * 40))
    broken("no commit", lambda s: s["predicate"]["buildDefinition"].update(resolvedDependencies=[]))
    broken("another predicate type", lambda s: s.update(predicateType="https://slsa.dev/provenance/v0.2"))
    print("\n".join(out) or "the recorded statement passes and 5 broken copies are refused")
    return 1 if out else 0


def script_problems():
    """scripts/box.sh makes all four checks, and uses none that ADR 6 rules out."""
    text = "\n".join(l for l in open(os.path.join(ROOT, "scripts", "box.sh"), encoding="utf-8").read().splitlines() if not l.lstrip().startswith("#"))
    need = ["SHA256SUMS.txt", "verify-blob-attestation", "--type slsaprovenance1", '--certificate-identity "$ident"', 'boxpin.py" judge', "ls-remote"]
    bad = ["scripts/box.sh no longer has %s" % n for n in need if n not in text]
    if "gh attestation verify" in text:
        bad.append("scripts/box.sh uses gh attestation verify, which ADR 6 rules out")
    return bad + stage_problems()


def stage_problems():
    """The stage reads Box only from the verified tree, opens its one door only in the control, and signs only a passing record on main."""
    def code(path):
        lines = open(os.path.join(ROOT, path), encoding="utf-8").read().splitlines()
        return "\n".join(l for l in lines if not l.lstrip().startswith("#"))
    stage, wf = code("tests/e2e/box.sh"), code(".github/workflows/box.yml")
    bad = []
    if 'BOXSRC="$("$ROOT/scripts/box.sh" path)"' not in stage:
        bad.append("tests/e2e/box.sh takes Box from somewhere but the verified release")
    guard = 'if [ "$MODE" = open ]; then'
    if guard not in stage or stage.count("host.box.internal") != 2:
        bad.append("tests/e2e/box.sh opens the door to the listener outside the control")
    elif "listener_connect" in stage.split(guard)[0]:
        bad.append("tests/e2e/box.sh permits the listener before the control's own branch")
    if "github.ref == 'refs/heads/main'" not in wf or "needs.stage.result == 'success'" not in wf:
        bad.append(".github/workflows/box.yml signs a record that is not main's, or one that did not pass")
    if 'cosign verify-blob "$f"' not in wf:
        bad.append(".github/workflows/box.yml no longer verifies its own signature")
    return bad


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "script":
        bad = script_problems()
        print("\n".join(bad) or "scripts/box.sh makes all four checks before it unpacks Box Core, and the stage opens its one door only in the control")
        return 1 if bad else 0
    if cmd == "lock":
        bad = lock_problems(read_lock())
        print("\n".join(bad) or "box.lock pins one Box Core archive to a tag, its commit, a sha256 and one exact identity")
        return 1 if bad else 0
    if cmd == "judge":
        bad = judge(json.load(open(argv[2], encoding="utf-8")), read_lock()[0])
        print("\n".join(bad))
        return 1 if bad else 0
    if cmd == "cases":
        return cases()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
