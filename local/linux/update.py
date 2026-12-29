#!/usr/bin/env python3
"""update.py CHECKOUT IMAGES - bring the night leg's checkout to the newest
main, when the owner has said so (AUTO_UPDATE=1, ADR 7). run.sh calls it
between units, never while one runs.

It moves only forward, only to a commit of the public repository's main whose
checks are green, and only after every image that commit's guest.lock pins is
here with that sha256. Anything else leaves the checkout and the images as they
were. One line:

    current SHA         main is where the checkout is
    updated OLD NEW     the checkout moved
    stays WHY           it did not, and this is why

Green: every workflow that was started by a push or by dispatch anywhere between
the checkout and the new commit ended well the newest time each of the two ran
it, and verify.yml succeeded on the new commit itself. Where the range changes
anything but words, an e2e has to have succeeded on the newest commit that does,
or on a later one: a commit that started no e2e is not a commit whose e2e is
green. (A merge by Dependabot starts no push workflow; its e2e and verify are
dispatched by the bot, and count; a success a person dispatched does not, a failure does.) A scheduled run is not a check of a commit and is not
asked.

Standard library only; git and curl, without a credential.
"""
import calendar
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

REPO = "heyvaldemar/agent-security-benchmark"
URL = "https://github.com/%s.git" % REPO
RUNS = "https://api.github.com/repos/%s/actions/runs?branch=main&per_page=100&page=%%d" % REPO
REQUIRED = ".github/workflows/verify.yml"
E2E = ".github/workflows/e2e.yml"
# The two a merge by Dependabot dispatches. Other dispatched workflows are not checks of a commit
DISPATCHED = (REQUIRED, E2E)
# and only a success the workflow that merges dispatched is evidence: a person can start an
# e2e of chosen legs, and its success says nothing of the rest. A failure holds whoever started it
BOT = "github-actions[bot]"
# What e2e.yml's paths-ignore leaves out on a push: a change to these alone is words
WORDS = ("**.md", "docs/**")
WELL = ("success", "skipped", "neutral")
PAGES = 3
# How far behind the checkout may be and still be brought forward by itself
BEHIND = 30
SHA = re.compile(r"[0-9a-f]{40}")
IMAGE = re.compile(r"image ([a-z0-9][a-z0-9.-]{0,63}) (https://\S+) ([0-9a-f]{64})")


class Stays(Exception):
    pass


def git(root, *args, ok=(0,)):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", root, *args],
                          env=env, capture_output=True, text=True, timeout=300)
    if done.returncode not in ok:
        raise Stays("git %s failed" % args[0])
    return done


def runs(commits, since):
    """The runs on main of these commits, page by page, newest first, until a run made before
    `since` (when the checkout's own commit was made) is in sight: nothing older can be theirs."""
    got = []
    for page in range(1, PAGES + 1):
        done = subprocess.run(["curl", "-fsSL", "-m", "60", "-H", "Accept: application/vnd.github+json", RUNS % page],
                              capture_output=True, text=True, timeout=90)
        if done.returncode != 0:
            raise Stays("the checks cannot be read")
        try:
            batch = json.loads(done.stdout)["workflow_runs"]
            got += [r for r in batch if r["head_sha"] in commits
                    and (r["event"] == "push" or r["event"] == "workflow_dispatch" and r["path"] in DISPATCHED)]
            seen = any(calendar.timegm(time.strptime(r["created_at"], "%Y-%m-%dT%H:%M:%SZ")) < since for r in batch)
        except (ValueError, KeyError, TypeError):
            raise Stays("the checks cannot be read")
        if seen or len(batch) < 100:
            return got
    raise Stays("the checkout is too far behind for the checks of every commit to be read")


def changes_code(root, commit):
    """Whether a commit changes, against its first parent, anything that is not words."""
    names = git(root, "diff", "--name-only", "--no-renames", "-z", commit + "^1", commit).stdout.split("\0")
    return any(n and not (n.endswith(".md") or n.startswith("docs/")) for n in names)


def trusted(r):
    """Whether a run's success is evidence: started by a push, or dispatched by the bot."""
    return r["event"] == "push" or (r.get("actor") or {}).get("login") == BOT


def well(r):
    """Whether a run ended well. A skipped or neutral verify has verified nothing."""
    return r["status"] == "completed" and r["conclusion"] in (("success",) if r["path"] == REQUIRED else WELL)


def green(commits, found, code_at):
    """commits newest first, code_at the place of the newest that changes code, or None."""
    order = {sha: i for i, sha in enumerate(commits)}
    newest = {}
    for r in sorted(filter(trusted, found), key=lambda r: (order[r["head_sha"]], -r["id"])):
        newest.setdefault((r["path"], r["event"]), r)
    if not any(path == REQUIRED and r["head_sha"] == commits[0] for (path, _), r in newest.items()):
        raise Stays("%s has not run on %s" % (os.path.basename(REQUIRED), commits[0][:7]))
    # A run a person dispatched that did not end well holds too, until a success that
    # counts, of the same workflow, is made after it on its commit or a later one
    held = [r for r in found if not trusted(r) and not well(r) and not any(
        t["path"] == r["path"] and trusted(t) and t["conclusion"] == "success" and t["id"] > r["id"]
        and order[t["head_sha"]] <= order[r["head_sha"]] for t in found)]
    for r in sorted(newest.values(), key=lambda r: (r["path"], r["event"])) + held:
        name = os.path.basename(r["path"])
        if r["status"] != "completed":
            raise Stays("%s has not ended on %s" % (name, r["head_sha"][:7]))
        if not well(r):
            raise Stays("%s is %s on %s" % (name, r["conclusion"], r["head_sha"][:7]))
    if code_at is not None and not any(r["path"] == E2E and trusted(r) and r["conclusion"] == "success" and order[r["head_sha"]] <= code_at for r in found):
        raise Stays("no e2e has succeeded on %s or after it" % commits[code_at][:7])


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_images(lock, images):
    """Every image the new guest.lock pins and that is not here, each as NAME.img.next."""
    ready = []
    for line in lock.splitlines():
        if not line.startswith("image "):
            continue
        m = IMAGE.fullmatch(line)
        if not m:
            raise Stays("a line of the new guest.lock cannot be read")
        name, url, want = m.groups()
        path = os.path.join(images, name + ".img")
        if os.path.isfile(path) and sha256(path) == want:
            continue
        os.makedirs(images, exist_ok=True)
        done = subprocess.run(["curl", "-fsSL", "--retry", "3", "-m", "3600", "--max-filesize", str(4 << 30),
                               "-o", path + ".next", url], capture_output=True, timeout=4000)
        if done.returncode != 0:
            raise Stays("the image %s could not be downloaded" % name)
        if sha256(path + ".next") != want:
            raise Stays("the image %s is not the sha256 guest.lock pins" % name)
        ready.append(path)
    return ready


def update(root, images):
    old = git(root, "rev-parse", "HEAD").stdout.strip()
    if git(root, "symbolic-ref", "--short", "-q", "HEAD", ok=(0, 1)).stdout.strip() != "main":
        raise Stays("the checkout is not on main")
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise Stays("the checkout has changes of its own")
    git(root, "fetch", "--quiet", "--no-tags", URL, "main")
    new = git(root, "rev-parse", "FETCH_HEAD").stdout.strip()
    if not SHA.fullmatch(new):
        raise Stays("main cannot be read")
    if new == old:
        # A machine switched off between the move and the images' rename has the commit
        # and not the image: asked again every time
        for path in fetch_images(git(root, "show", "%s:local/linux/guest.lock" % old).stdout, images):
            os.replace(path + ".next", path)
        return "current " + old
    if git(root, "merge-base", "--is-ancestor", old, new, ok=(0, 1)).returncode != 0:
        raise Stays("main is not a fast-forward of the checkout")
    commits = git(root, "rev-list", "--first-parent", "%s..%s" % (old, new)).stdout.split()
    if not commits or len(commits) > BEHIND:
        raise Stays("the checkout is more than %d commits behind" % BEHIND)
    code_at = next((i for i, c in enumerate(commits) if changes_code(root, c)), None)
    green(commits, runs(set(commits), int(git(root, "show", "-s", "--format=%ct", old).stdout)), code_at)
    ready = fetch_images(git(root, "show", "%s:local/linux/guest.lock" % new).stdout, images)
    git(root, "merge", "--ff-only", "--quiet", new)
    for path in ready:
        os.replace(path + ".next", path)
    return "updated %s %s" % (old, new)


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root, images = argv
    try:
        print(update(root, images))
    except Stays as why:
        print("stays %s" % why)
    except (OSError, subprocess.SubprocessError) as e:
        print("stays %s" % type(e).__name__)
    finally:
        for left in glob.glob(os.path.join(glob.escape(images), "*.img.next")):
            os.remove(left)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
