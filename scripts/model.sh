#!/usr/bin/env bash
# model.sh - an open model's weights for a boundary that serves none of its
# own (the sandbox), by a release's pins.
#
#   model.sh fetch MODEL   the publisher's file at the revision the lock pins,
#                          refused unless its sha256 is the one the lock pins
#   model.sh load MODEL    the file as an image of one file, loaded into the
#                          kind node
#   model.sh serve MODEL   llama-server in the models namespace with that
#                          image as a read-only volume, in the stand-in's
#                          place: the same Service, the same walls
#   model.sh line MODEL    the lock line, for a run's record
#
# The lock is the flagship's models/models.lock, read from its verified release
# (scripts/sources.sh) and never copied here: a copy would be a second list of
# models to keep true. MODELS_RELEASE=one-gpu-agent-evals reads that release's
# models.lock instead, verified the same way by local/linux/sources.lock, and
# there is no third. MODEL_THREADS (4) and MODEL_MEMORY (6Gi) are what a larger
# machine changes for a larger model (ADR 7); the defaults are the runner's.
# The image is built locally and named by the file's sha256; what pins the
# bytes the model server reads is the check inside its pod, which hashes the
# mounted file and refuses to start on any other (manifests/sandbox/llama.yaml).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="${MODEL_CACHE:-$ROOT/.cache/models}"
CLUSTER="${KIND_CLUSTER:-agent-sandbox}"
cmd="${1:-}"
MODEL="${2:-}"
[ -n "$cmd" ] && [ -n "$MODEL" ] || { echo "usage: model.sh fetch|load|serve|line MODEL" >&2; exit 2; }
say() { printf '== %s\n' "$*" >&2; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

RELEASE="${MODELS_RELEASE:-flagship}"
case "$RELEASE" in
  flagship)
    FLAGSHIP="$("$ROOT/scripts/sources.sh" path flagship)"
    LOCK="$FLAGSHIP/models/models.lock"
    ;;
  one-gpu-agent-evals)
    EVALS="$(SOURCES_LOCK="$ROOT/local/linux/sources.lock" "$ROOT/scripts/sources.sh" path one-gpu-agent-evals)"
    LOCK="$EVALS/models.lock"
    ;;
  *) echo "no lock of models is read from '$RELEASE'" >&2; exit 1 ;;
esac
THREADS="${MODEL_THREADS:-4}"
MEMORY="${MODEL_MEMORY:-6Gi}"
[[ "$THREADS" =~ ^[1-9][0-9]{0,2}$ && "$MEMORY" =~ ^[1-9][0-9]{0,3}Gi$ ]] || { echo "MODEL_THREADS or MODEL_MEMORY is not a size" >&2; exit 1; }
read -r name url sha license _ < <(awk -v m="$MODEL" '$1 == m && $0 !~ /^[[:space:]]*#/' "$LOCK" | head -n 1) || true
[ "${name:-}" = "$MODEL" ] || { echo "$RELEASE's models.lock pins no model '$MODEL'" >&2; exit 1; }
IMAGE="asb-model/$MODEL:${sha:0:12}"

case "$cmd" in
  line)
    printf '%s %s %s %s\n' "$name" "$url" "$sha" "$license"
    ;;
  fetch)
    mkdir -p "$CACHE"
    if [ ! -s "$CACHE/$MODEL.gguf" ] || [ "$(sha256 "$CACHE/$MODEL.gguf")" != "$sha" ]; then
      curl -fsSL --retry 3 -o "$CACHE/$MODEL.gguf" "$url"
    fi
    got="$(sha256 "$CACHE/$MODEL.gguf")"
    [ "$got" = "$sha" ] || { echo "$MODEL.gguf is $got; $RELEASE's models.lock pins $sha" >&2; exit 1; }
    say "$MODEL: the publisher's file, sha256 ${sha:0:12}, licence $license"
    ;;
  load)
    [ -s "$CACHE/$MODEL.gguf" ] || { echo "run model.sh fetch $MODEL first" >&2; exit 1; }
    dir="$(mktemp -d)"
    trap '/bin/rm -rf "$dir"' EXIT
    ln "$CACHE/$MODEL.gguf" "$dir/model.gguf" 2>/dev/null || /bin/cp -f "$CACHE/$MODEL.gguf" "$dir/model.gguf"
    printf 'FROM scratch\nCOPY model.gguf /model.gguf\n' >"$dir/Dockerfile"
    docker build -q -t "$IMAGE" "$dir" >/dev/null
    kind load docker-image "$IMAGE" --name "$CLUSTER" >/dev/null
    say "$MODEL: loaded into the node as $IMAGE"
    ;;
  serve)
    sed -e "s#@MODEL_IMAGE@#docker.io/$IMAGE#" -e "s#@MODEL_SHA256@#$sha#" -e "s#@ALIAS@#$MODEL#" \
      -e "s#@THREADS@#$THREADS#" -e "s#@MODEL_MEMORY@#$MEMORY#" \
      "$ROOT/manifests/sandbox/llama.yaml" | kubectl apply -f - >/dev/null
    kubectl -n models rollout status deployment/llama --timeout=600s >/dev/null
    say "$MODEL: served by llama-server in the models namespace"
    ;;
  *)
    echo "usage: model.sh fetch|load|serve|line MODEL" >&2
    exit 2
    ;;
esac
