# 8. What isolation costs: the same pod under runc, gVisor and Kata

- Status: proposed. The question and the method are in this change. The stand, its rules file and its plants are not written, and nothing has been measured.
- Date: 2026-12-30

## Context

ADR 4 asks what each runtime refuses, and ADR 7 asks it on more kernels. Neither says what a team pays for the refusal. An architect needs to know how many agent sandboxes fit on a node. A CTO needs to know what moving from runc to gVisor or Kata costs in machines and in waiting. A comparison that shows only what is closed makes the strongest runtime look free.

## Decision

A mode of this benchmark (`cost`), on the cluster, the gVisor install and the Kata pins the runtime leg already uses. No new repository. Every image is pinned by sha256, and the pod is the same under each runtime: only the RuntimeClass differs.

Four measures, each with a control that has to show a difference:

| Measure | How it is taken | Repeats and count | Control |
|---|---|---|---|
| Time to ready | From the create request to the pod's Ready condition, by the observer's monotonic clock. The image is already on the node. Pods start one at a time | One start discarded, then 10. Median, and the slowest | A runc pod with an init container that sleeps 5 s has to read at least 4 s slower |
| Memory per sandbox | The node's `MemAvailable` before 10 idle pods and 60 s after the last is Ready, divided by 10. Read again after each pod has done the work below once. Never from a pod's limit or request | 3 rounds. Median of the three | A runc pod that holds 200 MiB more has to read at least 150 MiB more per pod |
| How many fit | Idle pods added one at a time until one is not Ready in 120 s, or the node has less than 1 GiB available, or there are 200 | Once per runtime in a run, on an emptied node. The count, and what refused first, from the pod's events and the node | Pods that request a fifth of the node's memory have to stop at 5 or fewer, refused by the scheduler for memory |
| Time of ordinary work | In an `emptyDir`: unpack an archive of many small files, compile them, start many short processes. The archive is made in the pod by the standard library, with a fixed seed, so nothing is downloaded. Each phase is timed in the pod, and the whole also from outside | 5 rounds, the runtimes taken in turn (runc, gVisor, Kata, runc, ...). Median per phase | A runc pod limited to a quarter of a CPU has to read at least twice as slow |

- **A control that is not seen fails the run.** The stand is then not able to tell a difference of that size, and its other numbers for that measure are not used.
- **What has to be out of the way.** The kubelet's limit of pods on a node is raised above 200, so that a setting is not reported as the answer, and the record says what it was raised from and to. Swap is off. A Pod overhead declared by a RuntimeClass is left as the release declares it, written into the record, because the scheduler counts it.
- **A sandbox that does not start is not a number.** A runtime whose pods do not start is "not run" with the reason, as in ADR 4. A measure with fewer than its repeats is "not run", and no median is taken over what did arrive.
- **Kata in a guest is nested, and every Kata number says so.** Wherever this stand runs today, the node is itself a virtual machine or a runner, so Kata's machine is a machine inside one. Its times are printed with the word "nested" beside each, and no ratio of Kata's speed to runc's or gVisor's is computed or published. The record carries `nested`, read from the node and not typed.
- **The rules are in `main` before the first record.** The counts, the limits and the controls above go into one file beside `runtimes/variants.json`, with the pods, in the change that adds the stand, and are not edited after the first record. A later change to them starts a new series.
- **Where the numbers come from.** The workstation of the night leg, by lines of `local/linux/queue.tsv`, which reach it through `main`. A leg on a GitHub runner shows that the stand and its controls work, and its numbers are not cited. A line stops at three records (ADR 7).
- **Nothing is published before the records are signed and the numbers have been checked against them.** No table and no sentence in the README until then.

## Consequences

- One runtime's numbers are one node's: its CPU, its memory, its kernel. The record carries the node's CPU count and memory, the guest's size and the versions of containerd, runc, gVisor and Kata, and a number is read with them.
- "How many fit" is counted with idle pods. It is the runtime's share, not the number of agents: an agent brings its own memory, which is added to the memory per sandbox.
- The work is a stand-in. Compiling Python files is not building a C or a Java project, and there is no network traffic and no heavy disk write in it. It says what many small files and many short processes cost, and no more.
- Idle memory is a floor. A guest machine takes pages as they are used and may not give them back, which is why memory is read again after the work.
- gVisor is measured as the pinned release sets it up (its platform and its file system settings), not as it could be tuned.
- Kata is measured with QEMU. Cloud Hypervisor is not in this mode.
- Nothing here is the cost of a cluster: no control plane, no network policy, no image pull, no bill. Money is computed by the reader from their own price of a node.
- A run fills a node on purpose, so it stays in a guest or on a runner that is thrown away, and never on a machine that serves something else.

## Alternatives

- **Take the figures from the vendors.** They are measured on other nodes, with other pods, and not side by side.
- **Read memory from the pod's cgroup.** Under gVisor and Kata much of what a sandbox costs is outside the pod's own processes, and what is counted where differs by runtime. The node's difference counts it wherever it is.
- **An existing load tool.** It would be one more thing to pin and verify, and the four measures are a short script each over `kubectl` and the node's `/proc`.
- **A real project as the work.** It needs a download and a toolchain image, and its own changes would move the number.
- **Compare Kata's speed anyway, with a note.** A note under a table is not read with the ratio that gets quoted.

## How to explain this to a customer

The same small container is started under a plain runtime, under gVisor and under Kata, on the same machine. We measure how long it takes to come up, how much of the machine's memory each one takes, how many fit before something gives way and what that something is, and how long an ordinary piece of work takes. Before we believe a difference, the stand has to find one we put there on purpose. Kata runs here as a virtual machine inside a virtual machine, which makes it slower than on bare metal, so its speed is not set against the others.
