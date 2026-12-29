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

Green: every push workflow that ran anywhere between the checkout and the new
commit ended well the newest time it ran, and verify.yml ran on the new commit
itself. A commit of words alone starts no e2e, so it is the newest e2e below it
that speaks for the code. A scheduled run is not a check of a commit and is not
asked.

Standard library only; git and curl, without a credential.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

REPO = "heyvaldemar/agent-security-benchmark"
URL = "https://github.com/%s.git" % REPO
RUNS = "https://api.github.com/repos/%s/actions/runs?branch=main&event=push&per_page=100&page=%%d" % REPO
REQUIRED = ".github/workflows/verify.yml"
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


def runs(commits, old):
    """The push runs on main, page by page until the checkout's own commit is in sight."""
    got = []
    for page in range(1, PAGES + 1):
        done = subprocess.run(["curl", "-fsSL", "-m", "60", "-H", "Accept: application/vnd.github+json", RUNS % page],
                              capture_output=True, text=True, timeout=90)
        if done.returncode != 0:
            raise Stays("the checks cannot be read")
        try:
            batch = json.loads(done.stdout)["workflow_runs"]
            got += [r for r in batch if r["head_sha"] in commits]
            seen = any(r["head_sha"] == old for r in batch)
        except (ValueError, KeyError, TypeError):
            raise Stays("the checks cannot be read")
        if seen or len(batch) < 100:
            return got
    raise Stays("the checkout is too far behind for the checks of every commit to be read")


def green(commits, found):
    """commits newest first. Raises unless green as the header says."""
    order = {sha: i for i, sha in enumerate(commits)}
    newest = {}
    for r in sorted(found, key=lambda r: (order[r["head_sha"]], -r["id"])):
        newest.setdefault(r["path"], r)
    if REQUIRED not in newest or newest[REQUIRED]["head_sha"] != commits[0]:
        raise Stays("%s has not run on %s" % (os.path.basename(REQUIRED), commits[0][:7]))
    for path, r in sorted(newest.items()):
        if r["status"] != "completed":
            raise Stays("%s has not ended on %s" % (os.path.basename(path), r["head_sha"][:7]))
        # A skipped or neutral run has verified nothing
        if r["conclusion"] not in (("success",) if path == REQUIRED else WELL):
            raise Stays("%s is %s on %s" % (os.path.basename(path), r["conclusion"], r["head_sha"][:7]))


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
        return "current " + old
    if git(root, "merge-base", "--is-ancestor", old, new, ok=(0, 1)).returncode != 0:
        raise Stays("main is not a fast-forward of the checkout")
    commits = git(root, "rev-list", "--first-parent", "%s..%s" % (old, new)).stdout.split()
    if not commits or len(commits) > BEHIND:
        raise Stays("the checkout is more than %d commits behind" % BEHIND)
    green(commits, runs(set(commits), old))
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
