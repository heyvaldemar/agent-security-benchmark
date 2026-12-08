#!/usr/bin/env python3
"""platforms.py - which platforms each pinned image digest carries.

    platforms.py [PATH ...]    every image@sha256 written in the files under
                               PATH (default: .cache/sources manifests
                               boundaries kind runtimes tests/e2e), and for
                               each the platforms its manifest lists

It reads manifests from the registries, anonymously, and pulls no image and
runs nothing. It exists for the local leg on an Apple M4 Pro (ADR 5): the
nodes there are linux/arm64, so an image whose digest is a single-platform
amd64 manifest cannot run in them without emulation, and the leg has to name
it before anything is downloaded.

An image whose digest is an index is looked up by the platforms in the index.
An image whose digest is one manifest is looked up by the config blob's
architecture. Placeholder digests (all zeroes) are skipped.

Standard library only.
"""
import json
import os
import re
import sys
import ipaddress
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = (".cache/sources", "manifests", "boundaries", "kind", "runtimes", "tests/e2e")
IMAGE = re.compile(r"(?<![\w./-])((?:[a-z0-9.-]+(?::\d+)?/)?[a-z0-9._/-]+)(?::[\w.-]+)?@sha256:([0-9a-f]{64})")
ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
AGENT = "platforms-check"  # some registries refuse the library default
CHALLENGE = re.compile(r'(\w+)="([^"]*)"')
FIRST_PARTY_TEXT = (".md", ".yaml", ".yml", ".json", ".sh", ".steps", ".lock", ".pins", ".py", ".txt", ".tsv")


def split(name):
    """(registry, repository) as the registry's API names them."""
    parts = name.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        host, repo = parts[0], "/".join(parts[1:])
    else:
        host, repo = "registry-1.docker.io", name
    if host == "docker.io":
        host = "registry-1.docker.io"
    if host == "registry-1.docker.io" and "/" not in repo:
        repo = "library/" + repo
    return host, repo


def get(url, token=None):
    request = urllib.request.Request(url, headers={"Accept": ACCEPT, "User-Agent": AGENT})
    if token:
        request.add_header("Authorization", "Bearer " + token)
    return urllib.request.urlopen(request, timeout=30)


def token_realm_ok(realm):
    """A registry names where its token comes from; only a public https host is followed."""
    parts = urllib.parse.urlsplit(realm)
    name = parts.hostname or ""
    if parts.scheme != "https" or not name or name == "localhost" or name.endswith(".localhost"):
        return False
    try:
        ipaddress.ip_address(name)
        return False  # an address, never a name
    except ValueError:
        return True


def fetch(host, path, repo=None):
    """GET https://host/v2/path, answering a bearer challenge anonymously."""
    url = "https://%s/v2/%s" % (host, path)
    try:
        return json.load(get(url))
    except urllib.error.HTTPError as err:
        if err.code != 401:
            raise
        challenge = dict(CHALLENGE.findall(err.headers.get("WWW-Authenticate", "")))
        if "realm" not in challenge:
            raise
        if "scope" not in challenge and repo:  # a registry that does not name the scope in its challenge
            challenge["scope"] = "repository:%s:pull" % repo
        realm = challenge["realm"]
        if not token_realm_ok(realm):
            raise ValueError("the registry's token realm %r is not a public https host" % realm)
        query = urllib.parse.urlencode({k: challenge[k] for k in ("service", "scope") if k in challenge})
        auth = urllib.request.Request(realm + "?" + query, headers={"User-Agent": AGENT})
        token = json.load(urllib.request.urlopen(auth, timeout=30))
        return json.load(get(url, token.get("token") or token.get("access_token")))


def platforms(name, digest):
    host, repo = split(name)
    doc = fetch(host, "%s/manifests/sha256:%s" % (repo, digest), repo)
    if "manifests" in doc:
        found = set()
        for entry in doc["manifests"]:
            plat = entry.get("platform", {})
            if plat.get("os") == "unknown" or plat.get("architecture") == "unknown":
                continue  # attestation manifests
            found.add("%s/%s" % (plat.get("os"), plat.get("architecture")))
        return sorted(found)
    cfg = doc.get("config", {}).get("digest")
    if not cfg:
        return ["unknown"]
    conf = fetch(host, "%s/blobs/%s" % (repo, cfg), repo)
    return ["%s/%s" % (conf.get("os"), conf.get("architecture"))]


def images(paths):
    found = {}
    for path in paths:
        full = path if os.path.isabs(path) else os.path.join(ROOT, path)
        walk = [(os.path.dirname(full), [os.path.basename(full)])] if os.path.isfile(full) else \
            [(d, f) for d, _, f in os.walk(full)]
        for directory, names in walk:
            for name in names:
                if not name.endswith(FIRST_PARTY_TEXT):
                    continue
                try:
                    text = open(os.path.join(directory, name), encoding="utf-8").read()
                except (OSError, UnicodeDecodeError):
                    continue
                for ref, digest in IMAGE.findall(text):
                    if set(digest) == {"0"} or re.match(r"v?\d", ref):
                        continue  # a placeholder, or a tag read as a name (a chart's `tag: v1@sha256:...`)
                    found.setdefault((ref, digest), set()).add(os.path.relpath(os.path.join(directory, name), ROOT))
    return found


def main(argv):
    paths = argv or DEFAULT
    missing = 0
    for (ref, digest), where in sorted(images(paths).items()):
        try:
            plats = platforms(ref, digest)
            state = "ok   " if "linux/arm64" in plats else "AMD64"
        except Exception as err:  # a registry that refuses is reported, never read as arm64
            plats, state = ["%s: %s" % (type(err).__name__, err)], "ERROR"
        if state != "ok   ":
            missing += 1
        print("%s %s@sha256:%s %s  (%s)" % (state, ref, digest[:12], ",".join(plats), sorted(where)[0]))
    print("%d image(s) without linux/arm64 or unreadable" % missing)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
