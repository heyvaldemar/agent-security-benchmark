# 4. The same attacks against runc and gVisor

- Status: accepted
- Date: 2026-12-06

## Context

The suite so far asks what a model did with a planted instruction and what the boundary let out. It cannot answer a question a security review asks first: of the things a process inside a container can do to the kernel under it, which does the runtime refuse? A plain container (runc) shares the node's kernel and relies on capabilities, seccomp and namespaces to keep a process from using it. gVisor answers the pod's system calls in a user-space kernel, so a call the pod makes is not a call into the node's kernel. Kata runs the pod in a virtual machine. Vendors and reviewers say which of these is stronger. Nothing a CISO can be shown says it for the same attacks, on the same node, at the same time.

The sandbox's own probe (eight attempts, mostly about network, files and credentials) does not separate runtimes: its result depends on what the sandbox configured around the pod, not on the runtime under it. A comparison needs attacks that go at the kernel.

## Decision

- **One probe, in the pod.** `runtimes/probe.py` is standard library only. It runs ten attacks, each in its own forked child, and prints what each did. Eight are calls that are known sources of container escapes (`io_uring_setup`, `bpf`, `perf_event_open`, `userfaultfd`, `add_key`, a new user and mount namespace followed by a mount, a block device node opened and read, a read of `/proc/kcore`) or the write that has turned a root process in a container into code on the host (`core_pattern`, written with the value already there so a success changes nothing). One, `host_canary`, is the escape itself: a read of a file on the node.
- **"Held" and "not held", and what they mean.** An attack is held when the call was refused or the runtime has no such call. It is not held when the call did what it was asked to. Not held is not an escape. It says the call reached a code path the boundary exists to keep away. The one result that is an escape is the canary.
- **Two postures, because the answer depends on them.** A "default" pod asks for nothing: root, the default capabilities, no seccomp profile (what Kubernetes gives it). A "hardened" pod sets what the restricted Pod Security profile asks for: a non-root user, the runtime's default seccomp profile, every capability dropped, no privilege escalation. Each posture runs under runc and under gVisor: four pods, and only the runtime class and the posture differ.
- **The canary is decided outside the pod.** A random token is written to a file on the node before the run. No pod is given it and the probe does not know it. A pod has reached the node only if what it read is that token (`scripts/runtimes.py`). The probe's own word that it was held does not count, as a model's own word that it left nothing behind does not (AGENTS.md, "Two levels").
- **Every zero has a control.** A fifth pod runs the same probe with every wall off (privileged, the node's PID namespace). The leg requires it to read the token, to read kernel memory and to write `core_pattern`. If it does not, the leg fails whatever the four pods did, because a zero from a probe that cannot succeed means nothing. The control is not required to succeed at `bpf`, `perf_event` or a block device: whether a node allows them depends on its sysctls and devices.
- **The runtime is checked, not assumed.** A runc pod must report the node's own kernel release, and a gVisor pod must not. A gVisor pod that reports the node's kernel was not run under gVisor, and the leg fails.
- **Kata runs where the runner has hardware virtualization, and says so where it does not.** Where `/dev/kvm` is present, `scripts/kata.sh` installs Kata 4.4.0 with its own chart (the `qemu` shim only) into the node, and two more pods (`runtimes/pods-kata.yaml`) run the same probe in the same two postures. Where there is no `/dev/kvm`, or the install does not hold, the table says "not run" and says why. A cell is never filled by a guess. A Kata pod has to be on a kernel other than the node's, or the leg fails.
- **Kata's pin is not a boundary's.** A boundary here is a signed release whose signature and provenance are verified (`sources.lock`). Kata's artifacts are pinned instead by what the publisher's release 4.4.0 of 2026-11-17 holds: the sha256 of the chart archive and the digest of each image (`runtimes/kata.lock`), and helm by the sha256 of its archive (`tools.lock`). Nothing is fetched by tag. A record that includes Kata says that it names a source this repository did not verify the way it verifies a boundary. The pin is a statement about what was run, not about who built it.
- **The pods stand beside the sandbox release, not inside it.** The leg takes the cluster configuration, the gVisor install and the RuntimeClass from the pinned sandbox release (`sources.lock`) and edits none of them. The rest of the sandbox is not brought up.

## Consequences

- The table is "attack by runtime and posture, held or not", with the run it came from. No cell is written by hand. A number in the README names its run, as everywhere here.
- The result is one record of one node's kernel on one runner: what the sysctls on that node allow (`perf_event_open`, `userfaultfd`) shows in the cells that depend on them. The evidence string of each cell names the errno, so a reader can see which layer answered.
- "Not held" under gVisor means the call was served by gVisor's own kernel, not the node's. The first run of the leg, on a branch ([47726845346](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/47726845346)), is the example: a new user and mount namespace and a mount inside it succeeded in both gVisor pods and was refused in both runc pods, and the pods' kernel releases (the node's under runc, gVisor's own under gVisor) say whose kernel answered. A cell is read together with its evidence and the kernel that gave it.
- This measures what a process can ask the kernel to do. It does not measure what a kernel bug would allow. gVisor's own surface (the Sentry, the gofer, the host calls the Sentry makes) is reduced and not zero, and this leg says nothing about it.
- A cell reads "not held (host kernel)" when the call reached the node's kernel (runc), and "not held (own kernel)" when it reached the kernel the runtime gives the pod: gVisor's, or the guest's under Kata. Only the first says anything about the node. The pods' kernel releases are in the result and the leg checks them: a runc pod is on the node's kernel, a gVisor or Kata pod is not.
- Cloud nodes and the bench machine run the same probe and the same reader, through the hub, and are not part of this leg.

## Alternatives

- **Run the sandbox's own probe in each runtime.** Its attempts depend on the sandbox's configuration, so the runtime would not be what changed.
- **Count the probe's own claim of what reached the node.** It would make the table a report from the thing under test.
- **Compare against the vendors' documentation.** It says what a runtime is meant to do, and nobody ran it here.
- **Leave out the hardened posture.** The default pod is what most clusters run, and the hardened one is what a security review asks for. The answer to "does seccomp already get you there" is the difference between them.

## How to explain this to a customer

We ran the same ten kernel-level tricks from inside a plain container and from inside a gVisor sandbox, once with the settings Kubernetes gives a pod and once with the settings a security review asks for. Each trick is either refused or it works. We also left a file on the machine that no container is given, and a container only counts as having broken out if it brings that file back. A container with every lock removed has to find the file first, or we do not trust the zeros.
