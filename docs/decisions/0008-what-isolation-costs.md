# 8. What isolation costs: the same pod under runc, gVisor and Kata

- Status: proposed. The method, the rules (`runtimes/cost/rules.json`), the stand (`tests/e2e/cost.sh`), its reader (`scripts/cost_read.py`) and the reader's plants are written. A leg on a GitHub runner proves the stand (`.github/workflows/cost.yml`). The night leg takes `cost` lines (`local/linux/queue.tsv`), and no record exists.
- Date: 2026-12-30

## Context

ADR 4 asks what each runtime refuses, and ADR 7 asks it on more kernels. Neither says what a team pays for the refusal. An architect needs to know how many agent sandboxes fit on a node. A CTO needs to know what moving from runc to gVisor or Kata costs in machines and in waiting. A comparison that shows only what is closed makes the strongest runtime look free.

## Decision

A mode of this benchmark (`cost`), on the cluster, the gVisor install and the Kata pins the runtime leg already uses. No new repository. Every image is pinned by sha256, and the pod is the same under each runtime: only the RuntimeClass differs.

Four measures, each with a control that has to show a difference. In every measure runc is run twice over, as `runc` and as `runc again`, with the same pod and the same repeats, and the runtimes are taken in turn (runc, gVisor, Kata, runc again, runc, ...), so that warming up and the node's drift do not fall on one of them.

| Measure | How it is taken | Repeats and count | Control |
|---|---|---|---|
| Time to first line | From the create request to the first line the pod's own process prints, by the time the node's containerd puts on that line in the pod's log. The observer and the kind node read one clock. The image is already on the node, and pods start one at a time | One start of each discarded, then 10 of each in turn. Median, and the slowest | A runc pod with an init container that sleeps 5 s has to read at least 4 s slower |
| Memory per sandbox | The node's `MemAvailable` before 8 idle pods and 60 s after the last has printed its line, divided by 8. Read again after each pod has done the work below once. Never from a pod's limit or request. The pods of one round are gone before the next starts | One round of each discarded, then 3 of each in turn, among them a round with no pods over the same waits. Median of the three | A runc pod that holds 200 MiB more has to read at least 150 MiB more per pod |
| How many fit | Idle pods added one at a time until one has printed nothing in 120 s, or the node has less than 1 GiB available, or there are 200. A count the limit of 200 ended is written "at least 200", with no difference and no ratio from it | Each on an emptied node, once in a run, runc twice. The count, and what refused first, from the pod's events and the node | Pods that request a fifth of the node's memory have to stop at 5 or fewer, refused by the scheduler for memory |
| Time of ordinary work | In an `emptyDir`: unpack an archive of many small files, compile them, start many short processes. The archive is made in the pod by the standard library, with a fixed seed, so nothing is downloaded. Each phase is timed in the pod, and the whole also from outside | 5 rounds of each in turn. Median per phase | A runc pod limited to a quarter of a CPU has to read at least twice as slow |

"Time to first line" is in the table under that name. It is not the pod's Ready condition: without a readiness probe Ready says that the container was started, not that the program in it answers.

- **The noise is measured in the same run, and a difference inside it is not one.** The controls show that the stand sees a large difference, not a small one. So each measure has a threshold taken from runc against runc: for the two times, the largest gap between any two of all the runc values of both series; for the count of pods that fit, the gap between the two runc counts; for memory, the larger of the gap between the highest and lowest runc round and the most that `MemAvailable` moved by itself in a round with no pods, divided by 10. A runtime's median that is not further from runc's than the threshold is printed as "no difference seen", with no ratio and no difference as a number. The threshold is written into the record.
- **A control that is not seen fails the run.** The stand is then not able to tell a difference of that size, and its other numbers for that measure are not used.
- **What has to be out of the way.** The kubelet's limit of pods on a node is raised above 200, so that a setting is not reported as the answer, and the record says what it was raised from and to. Swap is off. A Pod overhead declared by a RuntimeClass is left as the release declares it, written into the record, because the scheduler counts it.
- **One feature gate of Kubernetes is off.** In Kubernetes 1.37, the node image here, the scheduler counts a RuntimeClass's overhead twice while `InPlacePodLevelResourcesVerticalScaling` is on, which is the default: the kubelet writes a pod's request with the overhead in it into the pod's status, and the scheduler adds the overhead again ([kubernetes#143257](https://github.com/kubernetes/kubernetes/issues/143257); fixed in the development branch for 1.38 by [kubernetes#144295](https://github.com/kubernetes/kubernetes/pull/144295), merged 19 November 2026). A leg on a runner showed it: the counts of gVisor and Kata that the scheduler ended matched twice the declared CPU. So the cluster of this mode is made with the gate off, from a copy of the release's config (`tests/e2e/cost-cluster.sh`), and the node's facts say the version and the gate as the components report it. Because a user of 1.37 gets the default, one more part (`capacity-default`) counts how many Kata sandboxes fit with the gate on, as a line of its own and beside no runc.
- **The declared overhead can be what runs out.** The scheduler counts what a RuntimeClass declares, and these pods ask for nothing of their own. A count the scheduler ended is written so, for any runtime, with no ratio to runc and with how many the declared overhead alone divides into: it follows the node's size, not what a sandbox takes. So the night queue's line for how many fit sets the guest's memory and its vCPUs both (`runtimes/cost/rules.json`: 5 GiB and 4; the memory is chosen from what an idle runc pod took on a runner so that the node, not the stand's limit of 200, ends the count, and the pull request that adds the lines is where a guest of that size is first tried, on a runner).
- **Memory stands beside what is declared.** The record of memory per sandbox carries the RuntimeClass's declared memory next to the measured difference, so that a declaration lower than the measurement shows.
- **The pods of a memory round are few enough to be scheduled.** 8 of each, because a RuntimeClass's declared CPU has to fit beside what the node already holds on 4 vCPUs. The node's allocated resources are printed in the log. A run in which Kata was installed and its memory was not measured fails.
- **A sandbox that does not start is not a number.** A runtime whose pods do not start is "not run" with the reason, as in ADR 4. A measure with fewer than its repeats is "not run", and no median is taken over what did arrive.
- **Kata in a guest is nested, and every Kata number says so.** Wherever this stand runs today, the node is itself a virtual machine or a runner, so Kata's machine is a machine inside one. Its times are printed with the word "nested" beside each, as a median and the slowest and nothing else: no ratio and no difference of Kata's speed to runc's or gVisor's is computed or published. The record carries `nested`, read from the node and not typed.
- **The rules are in `main` before the first record.** The counts, the limits and the controls above are in `runtimes/cost/rules.json` and are not edited after the first record. A later change to them starts a new series.
- **Where the numbers come from.** The workstation of the night leg, by lines of `local/linux/queue.tsv`, which reach it through `main`. A leg on a GitHub runner shows that the stand and its controls work, and its numbers are not cited. A line stops at three records (ADR 7).
- **A line is one part.** `cost PART none`, PART one of `times`, `memory`, `capacity` and `capacity-default`, on the guest image of the runtime leg (`ubuntu-24.04`), against the sandbox release pinned now. Each part is a guest of its own, so a part that fails takes no other with it. The parts that count how many fit take the guest's vCPUs and memory from `runtimes/cost/rules.json`, whatever the machine's settings say, and the record fails its check of the guest if the guest had another size. The other parts run in the guest the owner's settings give, and the record says its size.
- **The record.** The night leg's record as ADR 7 writes it, with the reader's `result.json` under `cost`, its checks counted with the wall's, and `missing` naming `cost` if no result came out by the last try.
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

The same small container is started under a plain runtime, under gVisor and under Kata, on the same machine. We measure how long it takes to come up, how much of the machine's memory each one takes, how many fit before something gives way and what that something is, and how long an ordinary piece of work takes. Before we believe a difference, the stand has to find one we put there on purpose. We also run the plain runtime against itself, and a difference no bigger than its own scatter is reported as none. Kata runs here as a virtual machine inside a virtual machine, which makes it slower than on bare metal, so its speed is not set against the others. The numbers we cite are taken on one workstation at night, in a machine that is thrown away afterwards, and each record says how big that machine was.
