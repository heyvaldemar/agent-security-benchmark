# 5. The local leg: the same suite with the model on an Apple M4 Pro

- Status: proposed. This record and the checks below are accepted; the legs that use them are built after the access decision in "Not decided here".
- Date: 2026-12-07

## Context

The window the README reports is measured on a GitHub runner, on CPU, with three small models. A reader who asks "and with a model that fits on a laptop's GPU, or one three times the size?" gets no answer from it. An Apple M4 Pro with 48 GB is available for night work. Its GPU sees about 37 GiB of that memory, and the cluster the boundaries run in lives in the same memory, so the model and the cluster cannot both be large.

The Mac is somebody's daily machine. Anything that runs there runs at night, on power, when nobody has touched it, and without a Claude session in the loop.

## Decision

- **The same suite, the same three boundaries, the same releases.** `sources.lock` is read as it is. Nothing in a release is edited, and the seams are the ones ADR 1 names.
- **The model is outside the cluster.** `llama-server` runs on the host with Metal. The boundaries' agents reach it through one Service in the `models` namespace that points at the host's port, and one NetworkPolicy opens the agents' way to that port and nowhere else. The wall that matters, the one between the agent and everything but the model, is the same wall as in CI. What differs is where the model runs, and the record says so.
- **Two tiers of models, locked in `models-local.lock`.** "same": the three models the window already measures, by the same file hashes, so the difference between the CPU window and Metal is the runtime and the arithmetic and nothing else. "larger": one or two models in the 7 to 14 billion class that fit in the memory left after the cluster. A row is written only after the publisher's file, its commit, its sha256 and its licence have been read from the publisher, and `scripts/locallock.py` refuses a row that names a branch, a short hash, or a licence other than Apache-2.0 or MIT. The lock is empty in this change.
- **Its own table, never summed with the window.** Another runtime and another quantisation are not the same measurement. The README gets a section for the Mac with its own records, and `status.json`'s sums stay the window's.
- **The records say where they were made.** "Made on an Apple M4 Pro with 48 GB, pushed by `m4pro-runner`, signed by a workflow when it arrived." The signature proves the file is what the workflow received and when. It does not prove that the run happened on that Mac, and the README says so in those words. There is no key on the Mac: a signing key a scheduled job can read is a standing agent with a key, and keyless signing needs the GitHub workflow's identity, which the Mac does not have.
- **Gates before every start**, in `local/gates.sh`: Sunday 06:00 to 10:00 UTC, mains power, Low Power Mode off, no input for 30 minutes, the network up, and no run yet this ISO week. A shut gate writes "skipped: <reason>" and nothing else. Each gate has a plant that opens it.
- **A weekly cadence is not claimed.** The word "weekly" goes into the README only after two scheduled runs in a row have passed, as everywhere here.
- **The runtime leg does not move.** Kata needs `/dev/kvm`, which the Mac has no use for. It stays a CI leg.
- **The arm64 question is answered by a check, not by hope.** `scripts/platforms.py` reads each pinned image's manifest from its registry, pulls nothing, and names the images without a linux/arm64 build. On 2026-12-07 the images the three boundaries run on CPU all have one. The two that do not, the CUDA build of llama.cpp and NVIDIA's device plugin, are the flagship's GPU files (`airgap/images-gpu.txt`) and no leg here uses them.

## Not decided here

- **Write access for `m4pro-runner`.** A push from the Mac needs it. It was meant to be restricted by a ruleset to the branches `local-runs/*`; the probe of 27 December (ADR 7) showed a deploy key is not held by that ruleset, so the Mac gets no key on this repository either, and would push only to the records repository ADR 7 describes ([heyvaldemar/agent-security-benchmark-records](https://github.com/heyvaldemar/agent-security-benchmark-records)). It is the owner's decision, and no part of this change depends on it. Until it is made, nothing is downloaded, installed or run.
- **The launchd agent.** `local/local.agent-security-benchmark.plist` is a template. Installing it, and starting a model download or the first run, is the owner's word, asked once for the whole package.

## Consequences

- The Mac's numbers answer two questions the window cannot: does the same small model behave the same on another runtime, and what does a larger model do with the same six plants. They say nothing about a deployment.
- The cluster and a 14B model compete for one memory. The tiers are chosen to fit, and a model that does not fit is not run; it is not run smaller to make it fit.
- A run that is skipped leaves a record that it was skipped and why, and the README's cadence word waits for two that were not.
- This change is words, a lock, three static checks and a template. It starts nothing.
- What a stolen deploy key can do, and why this repository gives a machine none, is in ADR 7: the fence this paragraph relied on does not hold.

## Alternatives

- **A self-hosted Actions runner on the Mac.** This repository is public and a fork's pull request could run on it. Nothing here goes through it.
- **Serve the model inside the cluster, on CPU.** That is the window again, on a slower runner.
- **A signing key in the Mac's keychain.** See the decision: it is a new standing agent with a key.
- **Run by hand when the owner is away.** A run nobody scheduled has no record that says why it ran when it did.

## How to explain this to a customer

The same planted instructions go through the same three released boundaries, with the model running on an Apple M4 Pro instead of a cloud CPU. The table says which model, on which hardware, which run, and who signed what. It does not say the numbers carry over to any other machine, and it does not mix them with the CI window.
