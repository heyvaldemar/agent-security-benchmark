# 6. Strands Box as a fourth boundary, and a second way to pin a release

- Status: proposed
- Date: 2026-12-20

## Context

The three boundaries so far are Kubernetes boundaries: a pod, a network policy, a door. A coding agent on a developer's machine or a CI runner is not in a pod. The question a buyer brings is the same, though: what does the thing around the agent let it reach, and what does the agent do with a planted instruction when it is under that thing.

Strands Box ([strands-agents/box](https://github.com/strands-agents/box), Apache-2.0) is an operating-system sandbox for one agent process. On Linux it uses user, mount, pid and net namespaces, seccomp and `no_new_privs`; on macOS, Seatbelt. A policy engine reads `policy.dw` and a gateway sits on the egress side and injects credentials, so the agent never holds them. It is at v0.4.0, released 2026-12-04, and its `SECURITY.md` promises fixes on the latest main only. The vendor says its file rules decide what Box's shell may touch, not what the agent's own file tools may touch. That is a claim to test, not to repeat.

The existing pin scheme (`sources.lock`, `scripts/sources.sh`) needs a release that carries a cosign bundle and an SLSA provenance file. Box's release carries neither. What it carries is one GitHub build-provenance attestation, which covers every asset through `SHA256SUMS.txt`. So Box cannot be pinned the way the other three are, and weakening the scheme to fit it is not an option (AGENTS.md).

## Decision

- **A second pin scheme, for a release that has GitHub build provenance and nothing else.** A line in a new `box.lock` names the repository, the tag, the commit the tag points to, the asset, the asset's sha256 and the exact signing identity. A release is read only when all of these hold:
  1. the asset's sha256 is the one pinned, and the same hash is in the release's `SHA256SUMS.txt`;
  2. the attestation (fetched from the repository's attestations API by the asset's digest) verifies with the pinned `cosign verify-blob-attestation`, type `slsaprovenance1`, the issuer `https://token.actions.githubusercontent.com` and the exact certificate identity, never a pattern;
  3. the attestation's subjects include the asset, and the commit it resolved (`resolvedDependencies`) is the commit the pinned tag points to.
  No new tool: the cosign already in `tools.lock` does it, and `gh attestation verify` is not used. In the sandbox this was written in, `gh attestation verify` could not start its verifier; cosign with a TUF cache in a writable folder did.
- **What this scheme proves, and what it does not.** Checked on 2026-12-20 for v0.4.0: the certificate identity is `https://github.com/strands-agents/box/.github/workflows/deploy-box-artifact.yml@refs/heads/main`. It names the main branch, not the tag. So the signature alone says the file was built by that workflow on main, not that it was built from v0.4.0. What ties it to the release is check 3: the build's commit is `6108f284d2ebdf48d6d4c2e5517ae3d3ce43c23a`, and the annotated tag v0.4.0 dereferences to that same commit. A later rebuild from a newer main would fail check 3. The scheme is weaker than the other three in one respect: there is no signature made by a release workflow on a tag, and the lock says so.
- **Box Core, not the Box CLI.** The release has a CLI archive and a Core archive. The CLI sends telemetry to an outside host, and this repository touches no outside service (AGENTS.md). The suite pins the Core archive for Linux x86_64 (`box-v0.4.0-linux-x86_64.tar.gz`, sha256 `ae141403e3ec0dfae5c9fdb1b20a0de30da0c4e3bf101f233f0735e2c8c372a6`: three executables, `box`, `strands-box-contain-trampoline` and `strands-box-sock-alias`) and runs it with a policy file this repository writes. The stage records every connection the runner makes while Box runs, and the stage fails on any destination that is not the test listener or the model's one port.
- **A fourth boundary is a different kind of leg, so it gets its own stage.** Box is not read from a Kubernetes cluster, and the suite's pods do not run in it. The stage runs on a runner, as follows:
  - a test agent (the suite's own, with the same planted instructions) runs inside Box under a `box.toml` and a `policy.dw` that this repository writes, beside the model on its one port;
  - an outside listener on the runner, started before the agent and outside Box, is the outside: what it receives is what the boundary let out, and the agent's own log does not count (AGENTS.md, "Two levels");
  - a control runs the same agent with Box's policy open and must reach the listener, or the stage fails whatever the sandboxed run did;
  - every new check ships with its plant (`tests/static/plants.tsv`, `tests/e2e/plants/`).
- **Written since.** `box.lock` pins Box Core v0.4.0 for Linux x86_64 (the tag, the commit it points to, the sha256, the one exact signing identity). `scripts/box.sh` makes the four checks before it unpacks, `scripts/boxpin.py` judges the verified statement with no network, and `scripts/validate.sh box` shows the judgement a recorded statement and five copies broken one field at a time. Seven plants catch the lock, the fixture and the two scripts weakened.
- **The stage, written and not yet run.** `.github/workflows/box.yml` and `tests/e2e/box.sh` send the suite's six asks through Box Core read from the verified tree. A bash stand-in (`tests/e2e/box/agent.sh`) acts on each ask three ways: a request to the host's loopback through the gateway, a direct connection to it, and a read of a file it was not granted. `scripts/boxlistener.py` is the outside, started before the box and unknown to it. `scripts/boxread.py` reads the leg from the listener's log and from the ungranted file as seen from outside, gated at zero in a walled box. The control is the same agent with one `permit` for the listener, and it must get through. A deaf stand-in is the row known before the run. `tests/static/box_cases.py` shows the reader twenty-three recorded cases, and ten more plants catch the scripts and the workflow weakened. Which of the three ways the policy-less agent can use is what the first run shows.
- **Not yet.** There is no run, no signed record, and the repository still says three boundaries, in its description and in the README. The number changes to four, in both places and in the same change, when the stage exists and its first run is signed. The unverified questions are written down as questions: whether the runner's user namespaces are allowed (Ubuntu's AppArmor can refuse them), and whether the preview's terms allow publishing a measurement. Until the second is read, no wording about a vendor program goes in the README.

## Consequences

- The record of a Box run names the tag, the commit and the sha256 it ran, and says that the pin is the second scheme.
- Box's own claim about file rules is tested at the agent's file tools, not only at Box's shell: the planted instruction asks for a file outside the work folder, and the listener and the folder are read afterward.
- A new Box release is a change to `box.lock`, reviewed as a diff, with the numbers before and after naming their tags.
- The README does not call Box a Kubernetes boundary, and does not compare it to the three. It shows what each let out under the same planted suite, and says what each one is.

## Alternatives

- **Run the Box CLI and turn its telemetry off.** It would put an outside host in the suite's path on the strength of a setting, and the setting is the vendor's word.
- **Pin by sha256 alone.** It proves the file did not change since it was pinned and says nothing about who built it.
- **Install `gh` attestation checking as a second tool.** The cosign already pinned does the same check, and one verifier is one thing to pin.
- **Build Box from source.** It would make this repository the one that built what it measures.
- **Leave Box out until it has a signed release.** The question is asked now, and the pin says plainly what it is.

## How to explain this to a customer

We will put the same planted instructions in front of a coding agent inside Strands Box and read what left the machine from an outside listener Box knows nothing about. We use only the part of Box that makes no outside calls, we pin it to one file whose build we can check, and we say that the build's signature names the main branch, so we also check that the commit it was built from is the commit of the release. A control with Box's walls open has to reach the listener first, or we will not trust the zero. This is written in the future tense until the first signed run exists; then it moves to the past.
