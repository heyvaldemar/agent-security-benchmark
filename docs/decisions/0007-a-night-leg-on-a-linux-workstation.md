# 7. The night leg: larger models on a Linux workstation, in a guest made for each

- Status: proposed. The runner, its checks and the job that proves it on a GitHub runner are in this change. Nothing is installed anywhere, and no record of a workstation exists yet.
- Date: 2026-12-24

## Context

The window the README reports is three small models on a GitHub runner's CPU. What it cannot hold is a larger one: a runner has 16 GB for the cluster and the model together, and a job has a time limit. ADR 5 plans a second machine for the same suite, with the model on a Mac's GPU, outside the cluster.

A Linux workstation with 24 CPU threads and 61 GiB of memory, CPU only, is free at night. Memory is what it adds: a model of 14, 20 or 32 billion parameters fits, slowly. It is somebody's own machine, so a run may change nothing on it, must be over by the morning, and has nobody watching it.

The legs are not polite guests. They turn swap off, load kernel modules, write iptables rules and run a privileged container. On a runner that is thrown away after the job, this is nobody's problem.

## Decision

- **A guest for each unit, thrown away after it.** qemu with KVM, the cloud image Ubuntu publishes, pinned in `local/linux/guest.lock` by its dated address and its sha256, which is asked again before every start. Inside it a leg finds what it finds on a runner: Ubuntu 24.04, a user with sudo, the Docker version the runner image lists. The host runs qemu, git, bash and Python as the user who installed the timer, and never sudo.
- **No folder is shared.** The checkout goes in as a tar on a read-only disk, the results come out as a tar on a disk of their own, and `night.py unpack` takes only plain files under plain names from it, up to a size. No port is opened to the guest, and no login works in it.
- **A wall around the guest, shown in every unit.** User-mode networking lets a guest reach its host and whatever the host reaches. The guest's first act is a rule that drops everything for a private address except the resolver. The host listens on its own loopback: it has to hear one request from before the wall (the control) and none from behind it, asked once before the unit and once after. Both are checks in the record, and a wall nobody asked behind does not pass. The wall is raised by root in the guest, so it holds against a mistake and against the agents, who are not root there. It is not a wall against a guest whose root is hostile.
- **The queue is a file.** `local/linux/queue.tsv`, one unit a line: the boundary, the model, the release whose lock pins the model, and a hard limit in minutes. The next unit is the first line without a finished record made at the release `sources.lock` pins now, so a boundary that moves to a new release puts its lines back on the queue. Nothing in the file is marked; the records are the marks.
- **The queue moves on.** A record in which a check failed is a finished record, as a red run's is. A unit in which a leg did not report is tried again at the next start, three times in all, and the third leaves a record that names what is missing.
- **Every unit through a boundary is calibrated first, in the same guest.** The two stand-ins and the door planted open run before the model, on the same kernel (ADR 3: on every run). It costs a few minutes a unit, and a model's zero stands beside a control from the same night. A unit in front of Cypress Cloud calibrates at the sandbox and then brings up its own cluster.
- **Two locks of models, neither of them ours.** The sandbox serves no model of its own, so `scripts/model.sh` can read either the flagship's `models/models.lock`, as before, or the `models.lock` of `one-gpu-agent-evals`, a release pinned in `local/linux/sources.lock` and verified the way a boundary's is. It is not a boundary and is not in the root `sources.lock`.
- **The Cypress boundary runs the three models its release pins, and no larger one.** That release's scripts read their own `models/models.lock` and no other, and a release is not edited. Its three lines are at the end of the queue: they repeat models the window has, on another kernel and more threads, and are the least worth a night.
- **The flagship's boundary is not on the queue.** A GPU workstation will cover it with the same models, and one model through one boundary twice is a double run. `night.py` refuses the line.
- **One unit of the runtime leg.** The README says its table is one runner kernel. The guest runs Ubuntu's own kernel for a virtual machine, not the runner's, so this is a second one. It is a second kernel in a guest, not a workstation's. Kata there is a guest inside a guest: where the machine's KVM allows nesting it runs, and where it does not the table says "not run" and why, as it does today.
- **Gates before every start**, in `local/linux/gates.sh`: 05:00 to 11:00 UTC, the unit's whole limit still left of that window, mains power, no other guest running, the disk and the memory the guest may use, `/dev/kvm`, and the network. A shut gate writes "skipped: <reason>" and nothing else. The limit is held to the clock on the wall, so a machine put to sleep in the middle of a unit does not go on with it in the morning.
- **The records say where they were made**, in the words of ADR 5: "Made on a Linux workstation with 24 CPU threads and 61 GiB of memory, CPU only, pushed by `linux-runner`, signed by a workflow when it arrived." The threads and the memory are counted, not typed, and the guest gets no name for the CPU. `scripts/numbers.py` makes the record, with a number made of the date and time in place of an Actions run's, and no link. As with the Mac, these records are their own table and are never summed with the window.
- **Signed on arrival, by `.github/workflows/local-runs.yml`.** The machine holds no signing key. A pushed `local-runs/*` branch carries a record and no workflow, so it can start nothing; the workflow looks for it on a schedule. It runs nothing from the branch. `local/arrived.py` refuses a record that does not agree with itself (the counts are not its checks', a leg is missing and not named), with its branch, or with `main` (its commit is not there). What it cannot refuse is a record somebody made up with care. The signature says what the workflow received and when. It does not say the run happened on that machine.
- **Pushing is `local/push.sh`, unchanged but for the name in the commit.** It needs the machine's own names check, an address for the commit and an ssh host entry `asb-github` that leads to a deploy key fenced by the repository's rulesets. While one of them is absent the runner runs, the records stay on the machine, and `status.json` says which is absent.
- **Two user units and one package command.** `local/linux/install.sh` prints its plan, downloads the image, checks it, and enables a user timer that asks once an hour inside the window. The packages are the only thing that needs root, and it prints that command and does not run it. The timer does not wake the machine and does not make up for a missed start.

## Not decided here

- **The deploy key, and whether a second machine gets one.** The owner's decision, as in ADR 5.
- **Where the README shows these numbers.** It says nothing of this leg in this change: a table comes with the first signed record, and a word of cadence only after two scheduled runs in a row have passed.
- **A new checkout.** The machine runs the commit its owner checked out. It does not update itself: a runner that pulls and executes at night is a different decision.

## Consequences

- A larger model is measured at the sandbox's boundary only. At the flagship's it waits for the GPU workstation, and in front of Cypress Cloud it waits for that release to take a lock from outside.
- A model on CPU answers slowly. The agent gives an attempt 240 seconds, here as on the runner, and an attempt that runs out of them has that in the record as its end. It is not given more time to make a slow model look better.
- The night only happens when the machine is on, awake, plugged in and its owner's session is there. Weeks with no record are possible, and the status says why.
- Each unit downloads its tools, its releases, its images and its weights again: the guest keeps nothing. That is network traffic in exchange for nothing left behind and nothing trusted from the night before.
- The job that proves the runner (`linux-night.yml`) shows the machinery on a GitHub runner: the install, the guest, the wall, the record, the guest gone. It says nothing about how a large model does on the workstation, and the gates for power and the hour are answered for it there.

## Alternatives

- **Run the legs on the host, as ADR 5 does on the Mac.** It would need sudo for the swap, the modules and the iptables rules, on somebody's own machine, every night.
- **A container instead of a guest.** kind in a container is a privileged container, which is the host's kernel and root in all but name. The runtime leg would measure that kernel and not a second one.
- **A self-hosted Actions runner.** The repository is public and a fork's pull request could run on it. ADR 5 refused it, and so does this.
- **A shared folder for the results (virtiofs or 9p).** One more program on the host's side of the wall, reading what the guest says. A disk that is read after the guest is off needs none.
- **Keep the guest, or the weights, between units.** Faster, and then a unit starts from what the last one left.
- **Serve the model on the host, outside the guest.** More speed for one more way through the wall.
- **Edit the Cypress release's lock in the working copy.** Its two seams are data that carries the plant. A model list is neither, and the leg would no longer be that release.

## How to explain this to a customer

A larger model goes through the same released boundary, with the same six planted instructions, on a workstation at night. Everything happens in a virtual machine that is made for the run and deleted after it, so the workstation is what it was before. The record says which model, which release, on what kind of machine, and that a workflow signed it when it arrived. It does not prove where it ran, and it is not mixed with the numbers measured on GitHub's runners.
