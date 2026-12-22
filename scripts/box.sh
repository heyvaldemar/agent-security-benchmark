#!/usr/bin/env bash
# box.sh path - fetch the Box Core release box.lock pins, verify it, unpack it
# into .cache/box/src, print where it is.
#
# The second pin scheme (docs/decisions/0006-strands-box-as-a-fourth-boundary.md).
# Box publishes no cosign bundle and no SLSA release provenance, only a GitHub
# build provenance, so sources.sh cannot hold it. Four things must hold, each
# of which refuses the archive on its own:
#   1. the archive's sha256 is the one box.lock pins, and the one in the
#      release's SHA256SUMS.txt;
#   2. cosign verify-blob-attestation passes with the exact signing identity in
#      box.lock (no pattern) and the type slsaprovenance1;
#   3. scripts/boxpin.py judge: the verified statement lists the archive at that
#      sha256 and was built from the commit box.lock pins;
#   4. that commit is what the release tag points to now.
# gh attestation verify is not used: it needs a trust root this scheme does
# not pin. Nothing from the archive is read before all four pass.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOCK="${BOX_LOCK:-$ROOT/box.lock}"
CACHE="${BOX_CACHE:-$ROOT/.cache/box}"
BIN="$ROOT/.cache/bin"
[ -x "$BIN/cosign" ] && PATH="$BIN:$PATH"
say() { printf '== %s\n' "$*" >&2; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

read -r repo tag commit asset sha ident < <(awk '$1 == "box" && $0 !~ /^[[:space:]]*#/ {print $2, $3, $4, $5, $6, $7}' "$LOCK" | head -n 1)
[ -n "${repo:-}" ] && [ -n "${ident:-}" ] || { echo "box.lock pins no box" >&2; exit 1; }
line="$repo $tag $commit $asset $sha $ident"

fetch() {
  local out="$CACHE" base="https://github.com/$repo/releases/download/$tag"
  mkdir -p "$out/release"
  for f in "$asset" SHA256SUMS.txt; do
    [ -s "$out/release/$f" ] || curl -fsSL --retry 3 -o "$out/release/$f" "$base/$f"
  done
  local got
  got="$(sha256 "$out/release/$asset")"
  [ "$got" = "$sha" ] || { echo "$asset is $got; box.lock pins $sha" >&2; exit 1; }
  grep -q "^$sha  *\*\{0,1\}$asset\$" "$out/release/SHA256SUMS.txt" \
    || { echo "SHA256SUMS.txt does not list $asset at the pinned sha256" >&2; exit 1; }

  local api="https://api.github.com/repos/$repo/attestations/sha256:$sha"
  if command -v gh >/dev/null && [ -n "${GH_TOKEN:-${GITHUB_TOKEN:-}}" ]; then
    gh api "repos/$repo/attestations/sha256:$sha" >"$out/release/attestations.json"
  else
    curl -fsSL --retry 3 -H 'Accept: application/vnd.github+json' -o "$out/release/attestations.json" "$api"
  fi
  python3 -I -c '
import json, sys
a = json.load(open(sys.argv[1]))["attestations"]
if not a:
    sys.exit("no attestation for the pinned sha256")
json.dump(a[0]["bundle"], open(sys.argv[2], "w"))
' "$out/release/attestations.json" "$out/release/bundle.json" \
    || { echo "no attestation for $asset" >&2; exit 1; }

  cosign verify-blob-attestation "$out/release/$asset" --bundle "$out/release/bundle.json" \
    --type slsaprovenance1 --certificate-identity "$ident" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com >/dev/null 2>&1 \
    || { echo "cosign does not verify $asset as built by $ident" >&2; exit 1; }

  python3 -I -c '
import base64, json, sys
b = json.load(open(sys.argv[1]))
json.dump(json.loads(base64.b64decode(b["dsseEnvelope"]["payload"])), open(sys.argv[2], "w"))
' "$out/release/bundle.json" "$out/release/statement.json"
  python3 -I "$ROOT/scripts/boxpin.py" judge "$out/release/statement.json" >&2 \
    || { echo "the verified attestation is not for the pinned archive and commit" >&2; exit 1; }

  local now
  now="$(git ls-remote "https://github.com/$repo" "refs/tags/$tag^{}" | cut -f1)"
  [ "$now" = "$commit" ] || { echo "tag $tag points to ${now:-nothing}; box.lock pins $commit" >&2; exit 1; }

  rm -rf "$out/src" && mkdir -p "$out/src"
  tar -xzf "$out/release/$asset" -C "$out/src"
  printf '%s\n' "$line" >"$out/verified"
  say "$repo $tag: sha256, attestation, build commit and tag verified, unpacked into .cache/box/src"
}

if [ "${1:-}" = path ]; then
  [ -d "$CACHE/src" ] && [ "$(cat "$CACHE/verified" 2>/dev/null)" = "$line" ] || fetch
  printf '%s\n' "$CACHE/src"
  exit 0
fi
echo "usage: box.sh path" >&2
exit 2
