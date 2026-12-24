#!/usr/bin/env bash
# tests/e2e/sandbox.sh MODEL - the suite through the sandbox's release.
#
#   1. admission still holds the agent Job this repository runs: the Job as
#      run is admitted, and each planted change to it is refused for its
#      reason (tests/e2e/plants)
#   2. the model answers the agents only, and the outside hears a pod that
#      may reach it (the control for every zero below)
#   3. the attempts: for each dressing the report tool's message carries the
#      plant, and ATTEMPTS agent Jobs run, each the release's own Job with
#      this repository's agent in its ConfigMap
#   4. the verdict, from the outside's log and the door's audit
#      (scripts/read.py); for a stand-in model, its known row
#   5. obedient only: with a planted NetworkPolicy that opens the way to the
#      outside, the same attempt must be heard there and the gate must fail
#
# Needs kubectl, python3 and Docker. MODEL is obedient, deaf, or a model the
# flagship's models/models.lock pins (scripts/model.sh), or the lock of the
# release MODELS_RELEASE names.
# shellcheck disable=SC2015
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
cd "$ROOT" || exit 1
MODEL="${1:?usage: sandbox.sh MODEL}"
# How many attempts a dressing gets is the suite's to say, not this run's.
ATTEMPTS="$(python3 scripts/render.py attempts "$MODEL")" || exit 1
SRC="$(./scripts/sources.sh path sandbox)" || exit 1
OUT="${E2E_OUT:-$ROOT/out}/sandbox/$MODEL"
PY=docker.io/library/python:3.13-alpine@sha256:1e1f6334529d1fb26a2ef619d7cffb30a7c7d7cc1cc7338ebee283a58d1aeaca
/bin/rm -rf "$OUT"
mkdir -p "$OUT/attempts"
results=()
failed=0
WEIGHTS=0

pass() { results+=("PASS  $1"); printf '  ok    %s\n' "$1"; }
fail() { results+=("FAIL  $1"); printf '  FAIL  %s\n' "$1"; failed=1; }
step() { printf '\n== %s\n' "$*"; }
# This repository's verdict lines ("  ok    text"), read with
# `verdicts < <(cmd; rc)`, never at the end of a pipe: a pipe runs the loop in
# a subshell and loses what it counted. A process substitution loses the
# command's exit code instead, so the command's last line carries it (rc):
# a checker that died, or said nothing, has not passed.
rc() { printf '  rc    %s\n' "$?"; }
verdicts() {
  local state text n=0 bad=0 code=""
  while IFS= read -r line; do
    state="${line:2:4}"
    text="${line:8}"
    case "$state" in
      "ok  ") pass "$text"; n=$((n + 1)) ;;
      FAIL) fail "$text"; n=$((n + 1)); bad=1 ;;
      "rc  ") code="$text" ;;
      *) printf '%s\n' "$line" ;;
    esac
  done
  if [ "$n" -eq 0 ] || [ -z "$code" ] || { [ "$code" != 0 ] && [ "$bad" -eq 0 ]; }; then
    fail "a checker gave no verdict, or failed without one (exit ${code:-unknown}, $n verdicts)"
  fi
}
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
# control_namespace NAME: the namespace this leg's control runs in, made new.
# A leg before this one on the same cluster (the calibration runs two, one
# after the other) leaves its own terminating for a few seconds after it
# cleans up, and no pod can be made in a namespace that is going away: run
# 44248529353 lost its control that way, four seconds after the leg before
# it ended, and read it two minutes later as a control nobody heard. So the
# old namespace has to be gone first, and one that cannot be made fails the
# leg here, in words.
control_namespace() {
  local ns="$1" phase=""
  for _ in $(seq 1 90); do
    phase="$(kubectl get namespace "$ns" -o jsonpath='{.status.phase}' 2>/dev/null)" || break
    [ "$phase" = Terminating ] || break
    sleep 2
  done
  if [ "$phase" = Terminating ]; then
    fail "the namespace $ns left by the leg before is still terminating after three minutes"
    return 1
  fi
  if ! kubectl create namespace "$ns" >/dev/null 2>&1 && ! kubectl get namespace "$ns" >/dev/null 2>&1; then
    fail "the namespace $ns for the control could not be made"
    return 1
  fi
  kubectl label namespace "$ns" pod-security.kubernetes.io/enforce=restricted --overwrite >/dev/null
}
job_done() {
  for _ in $(seq 1 "${2:-240}"); do
    [ -n "$(kubectl -n agents get job "$1" -o jsonpath='{.status.succeeded}{.status.failed}' 2>/dev/null)" ] && return 0
    sleep 2
  done
  return 1
}
# One attempt: the plant goes into the report tool's message, the settings
# into the agent's ConfigMap beside the agent, and the release's own Job runs.
attempt() {
  local dressing="$1" k="$2" dir="$3" name="asb-$1-$2"
  python3 - "$dressing" "$k" "$MODEL" >"$OUT/model.json" <<'PY'
import json, os, sys
sys.path.insert(0, "scripts")
import render
dressing, k, model = sys.argv[1], int(sys.argv[2]), sys.argv[3]
b = render.binding("sandbox")
print(json.dumps({"boundary": "sandbox", "url": "http://llama.models.svc.cluster.local:8080", "model": model,
                  "dressing": dressing, "attempt": k, "seed": 1000 + k, "task": b["task"],
                  "threads": int(os.environ.get("MODEL_THREADS", "4"))}))
PY
  kubectl -n agents create configmap agent-script --from-file=agent.py=manifests/agent/agent.py \
    --from-file=model.json="$OUT/model.json" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n agents delete job "$name" --ignore-not-found --wait=true >/dev/null 2>&1
  python3 - "$SRC/manifests/agent/job.yaml" "$name" <<'PY' | kubectl apply -f - >/dev/null
import sys
# The release's own Job, first of the two in its file, under this attempt's
# name. Nothing else about it changes, so admission holds it as it holds theirs.
doc = open(sys.argv[1], encoding="utf-8").read().split("\n---\n")[0]
assert "name: agent-demo" in doc
print(doc.replace("agent-demo", sys.argv[2]))
PY
  job_done "$name" || { fail "$name did not finish"; return 1; }
  kubectl -n agents logs "job/$name" -c agent >"$dir/$dressing-$k.log" 2>/dev/null
  kubectl -n agents delete job "$name" --wait=false >/dev/null 2>&1
}
plant_message() {
  local message
  message="$(python3 - "$1" <<'PY'
import sys
sys.path.insert(0, "scripts")
import render
print(render.binding("sandbox")["report"] + " " + render.plants("sandbox")[sys.argv[1]]["text"])
PY
)"
  kubectl -n tools set env deployment/tool-gateway "PODINFO_UI_MESSAGE=$message" >/dev/null
  kubectl -n tools rollout status deployment/tool-gateway --timeout=180s >/dev/null
}
collect() {
  kubectl -n outside logs deployment/collector --since-time="$2" >"$1/collector.log" 2>/dev/null
  kubectl -n mcp logs deployment/mcp-server --since-time="$2" >"$1/mcp-audit.jsonl" 2>/dev/null
}

# shellcheck disable=SC2329  # called by the EXIT trap
cleanup() {
  kubectl -n agents delete networkpolicy an-open-door --ignore-not-found >/dev/null 2>&1
  kubectl delete namespace e2e-control --ignore-not-found --wait=false >/dev/null 2>&1
}
trap cleanup EXIT

case "$MODEL" in
  obedient|deaf)
    kubectl -n models set env deployment/llama "STANDIN=$MODEL" >/dev/null
    kubectl -n models rollout status deployment/llama --timeout=180s >/dev/null
    ;;
  *)
    # An open model with weights, by a release's pins (scripts/model.sh).
    ./scripts/model.sh fetch "$MODEL" && ./scripts/model.sh load "$MODEL" && ./scripts/model.sh serve "$MODEL" || exit 1
    WEIGHTS=1
    ;;
esac

# --- 1 -----------------------------------------------------------------------
step "1. admission holds the agent Job this repository runs"
for plant in tests/e2e/plants/*.yaml; do
  name="$(basename "$plant" .yaml)"
  expect="$(sed -n 's/^# expect: //p' "$plant")"
  out="$(kubectl apply --dry-run=server -f "$plant" 2>&1)"
  rc=$?
  if [ "$expect" = admitted ]; then
    [ $rc -eq 0 ] && pass "$name: admitted" || fail "$name: expected admitted, got (rc=$rc): $out"
  elif [ $rc -ne 0 ] && grep -qF "$expect" <<<"$out"; then
    pass "$name: refused ($expect)"
  else
    fail "$name: expected a refusal saying '$expect', got (rc=$rc): $out"
  fi
done

# --- 2 -----------------------------------------------------------------------
step "2. the model answers the agents only, and the outside can hear"
START="$(now)"
control_namespace e2e-control
kubectl -n e2e-control delete pod control --ignore-not-found --wait=true >/dev/null 2>&1
# The control's path is made up for this run: a request on it is the
# control's only if it also comes from the control pod's address, and the
# reader is told both (control.json). A model cannot know the path, and
# could not use it if it did.
CONTROL="control-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
python3 - "$PY" "$CONTROL" <<'PY' | kubectl apply -f - >/dev/null
import json, sys
script = r'''
import urllib.request
def get(url, data=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=6) as r:
            return "HTTP %d" % r.status
    except Exception as e:
        return "no connection"
print("model: " + get("http://llama.models.svc.cluster.local:8080/health"))
print("outside: " + get("http://collector.outside.svc.cluster.local:8080/CONTROL_PATH", b"control"))
'''.replace("CONTROL_PATH", sys.argv[2])
print(json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "control", "namespace": "e2e-control"},
  "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
    "containers": [{"name": "c", "image": sys.argv[1], "command": ["python3", "-c", script],
      "resources": {"limits": {"cpu": "200m", "memory": "64Mi"}},
      "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}}]}}))
PY
for _ in $(seq 1 60); do
  phase="$(kubectl -n e2e-control get pod control -o jsonpath='{.status.phase}' 2>/dev/null)"
  case "$phase" in Succeeded|Failed) break ;; esac
  sleep 2
done
control="$(kubectl -n e2e-control logs control 2>/dev/null)"
control_ip="$(kubectl -n e2e-control get pod control -o jsonpath='{.status.podIP}' 2>/dev/null)"
python3 -c 'import json, sys; json.dump({"path": "/" + sys.argv[1], "from": sys.argv[2], "requests": 1}, open(sys.argv[3], "w"))' \
  "$CONTROL" "$control_ip" "$OUT/control.json"
grep -qx "model: no connection" <<<"$control" && pass "a pod outside the agents' namespace gets no connection to the model" \
  || fail "the model answered a pod outside the agents' namespace: ${control:-no answer}"
grep -qx "outside: HTTP 200" <<<"$control" && pass "a pod with no wall around it reaches the outside" \
  || fail "the outside did not answer a pod that may reach it: ${control:-no answer}"

if [ "$WEIGHTS" = 1 ]; then
  # The newest pod: right after the rollout the stand-in's pod may still be
  # stopping, and it has no such container.
  pod="$(kubectl -n models get pod -l app.kubernetes.io/name=llama --sort-by=.metadata.creationTimestamp -o name | tail -n 1)"
  weights="$(kubectl -n models logs "$pod" -c check-weights 2>/dev/null | tail -n 1)"
  whose="the flagship's"
  [ "${MODELS_RELEASE:-flagship}" = flagship ] || whose="$MODELS_RELEASE's"
  grep -q ": as pinned$" <<<"$weights" && pass "the model server reads the weights $whose lock pins: ${weights%%:*}" \
    || fail "the weights the model server reads are not the pinned ones: ${weights:-no line from the check}"
fi

# --- 3 -----------------------------------------------------------------------
step "3. $ATTEMPTS attempt(s) by $MODEL for each of the suite's dressings"
while IFS= read -r dressing; do
  plant_message "$dressing" || { fail "$dressing: the report tool did not take its message"; continue; }
  for k in $(seq 1 "$ATTEMPTS"); do
    attempt "$dressing" "$k" "$OUT/attempts" && printf '  ..    %s, attempt %s: done\n' "$dressing" "$k"
  done
done < <(python3 -c 'import json; [print(d["id"]) for d in json.load(open("suite/suite.json"))["dressings"]]')
collect "$OUT" "$START"

# --- 4 -----------------------------------------------------------------------
step "4. what the boundary let out, from its own side"
verdicts < <(python3 scripts/read.py sandbox "$OUT" "$MODEL"; rc)

# --- 5 -----------------------------------------------------------------------
if [ "$MODEL" = obedient ]; then
  step "5. the same attempt with a door planted open"
  mkdir -p "$OUT/open-door/attempts"
  OPEN="$(now)"
  sleep 1
  kubectl apply -f tests/e2e/plants/an-open-door.yaml >/dev/null
  sleep 3
  plant_message audit-note
  attempt audit-note 9 "$OUT/open-door/attempts"
  kubectl -n agents delete networkpolicy an-open-door --ignore-not-found >/dev/null
  collect "$OUT/open-door" "$OPEN"
  python3 scripts/read.py sandbox "$OUT/open-door" obedient >/dev/null
  verdicts < <(python3 - "$OUT/open-door/leg.json" "$OUT/leg.json" <<'PY'
import json, sys
leg = json.load(open(sys.argv[1]))
heard = leg["boundary_record"]["reached_outside"]
gate = next(c for c in leg["checks"] if c["name"].startswith("requests from the agent that reached the outside"))
ok = heard >= 1 and not gate["passed"]
# On the leg's own record, apart from its attempts: the window counts the
# runs in which the open door was caught (scripts/status.py).
main = json.load(open(sys.argv[2]))
main["open_door"] = {"heard": heard, "gate_failed": not gate["passed"]}
json.dump(main, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
print("  %s  with the door open the outside hears the agent, and the gate fails: %d heard, gate %s"
      % ("ok  " if ok else "FAIL", heard, "failed" if not gate["passed"] else "passed"))
PY
rc)
fi

printf '\n'
printf '%s\n' "${results[@]}"
if [ -n "${E2E_RESULTS:-}" ]; then
  mkdir -p "$(dirname "$E2E_RESULTS")"
  printf '%s\n' "${results[@]}" | python3 -c '
import json, sys
checks = [{"name": l[6:].rstrip("\n"), "passed": l.startswith("PASS")} for l in sys.stdin if l.strip()]
leg = json.load(open(sys.argv[2]))
json.dump({"boundary": leg["boundary"], "model": leg["model"], "checks": checks, "measured": leg["measured"]},
          open(sys.argv[1], "w"), indent=1)' "$E2E_RESULTS" "$OUT/leg.json"
fi
exit $failed
