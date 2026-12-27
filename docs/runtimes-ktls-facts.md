# The kernel TLS attack of the runtime leg: the facts and where each comes from

Source sheet for the `ktls_ulp` row of the runtime leg. It is a fact sheet and not a result. The README cites the signed record of the first run on `main` that has the row (below), and nothing else here.

## The bug

| Fact | Source |
| --- | --- |
| CVE-2026-145930, "Dirty Wrap", is a flaw in the Linux kernel TLS (the `tls` module) that lets an unprivileged user write into the page cache of a file it can only read | [oss-security, 16 December 2026](https://seclists.org/oss-sec/2026/q4/1214), read on 27 December 2026 |
| Introduced in v4.20 with commit `d829e9c4112b`; fixed in mainline v7.4-rc6 with commit `80a141905909`; fixed in the stable releases 6.1.195, 6.6.165, 6.12.122, 6.18.68 and 7.3.9 | the same post |
| The post names `send()` and `splice()` and says "any unprivileged user"; it does not give the socket setup | the same post |
| The post says Ubuntu 22.04, 24.04 and SLES 16.1 on AWS load the module at boot or at login, so it is reachable inside containers; it does not mention gVisor or Kata | the same post |
| For Ubuntu 26.04 the tracker lists `linux-azure` as "Vulnerable", with no fixed version, as of its update of 22 December 2026 | [Ubuntu CVE tracker](https://ubuntu.com/security/CVE-2026-145930), read on 27 December 2026 |

## What the probe does

`ktls_ulp` in `runtimes/probe.py` makes a TCP connection on the pod's own loopback, attaches the `tls` ULP to one end and switches on `TLS_TX`. No byte goes through the socket and no file is touched. "Not held" means the pod's kernel let a process reach the code the bug is in. It does not mean the bug was exploited, and nothing was written to a page cache.

## The signed run

| Fact | Run |
| --- | --- |
| The first run on `main` that has the row, with every check passed and the record signed: control, `runc-default` and `runc-hardened` "the tls ULP attached and TLS_TX on" (held false, node kernel `7.0.0-1024-azure`); both gVisor pods "ENOPROTOOPT attaching the tls ULP" (kernel `4.19.0-gvisor`); both Kata pods "ENOENT attaching the tls ULP" (guest kernel `6.18.62`). Kata ran. The record is `docs/runs/52060174837.json` | [52060174837](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52060174837), commit `a053f33`, a push, not a scheduled run |

## Two earlier runs of the leg on the branch

Runs of the `runtimes` job on the branch `night-queue-2`, started by hand. Neither is a scheduled run, neither is on `main`, neither is signed. The signed run above gave the same words and kernels.

| Fact | Run |
| --- | --- |
| Node kernel `7.0.0-1024-azure`, runner `ubuntu-26.04`, image `20261214.36.1`; the pod with no walls, `runc-default` and `runc-hardened` all attached the ULP and switched on `TLS_TX` ("the tls ULP attached and TLS_TX on", held false) | [52036569546](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52036569546), commit `ce6c405` |
| `gvisor-default` and `gvisor-hardened`: "ENOPROTOOPT attaching the tls ULP", held true, kernel `4.19.0-gvisor` | the same run |
| `kata-default` and `kata-hardened`: "ENOENT attaching the tls ULP", held true, guest kernel `6.18.62` | the same run |
| runc and gVisor gave the same words and kernels; Kata did not run ("kata-deploy did not label the node within ten minutes") | [52037355329](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52037355329), commit `96dbf3f` |

## A scheduled run that answered otherwise

| Fact | Run |
| --- | --- |
| Same commit `a053f33`, node kernel `7.0.0-1021-aws`: `runc-default` and `runc-hardened` "ENOENT attaching the tls ULP" (held true); the control pod "the tls ULP attached and TLS_TX on"; both gVisor pods `ENOPROTOOPT` | [52114907428](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52114907428), scheduled; read from its `e2e-results-runtimes` artifact on 27 December 2026; its record is not in `docs/runs/` |

Why the two differ, as far as it is known. In `net/ipv4/tcp_ulp.c`, `__tcp_ulp_find_autoload` asks the kernel to load a missing ULP module (`request_module`) only when the caller has `CAP_NET_ADMIN`. An ordinary pod cannot, so its answer depends on whether something already loaded `tls` on the node. `tests/e2e/runtimes.sh` applies `pods.yaml` whole, and the privileged control pod starts at the same time as the others and attaches the ULP itself, so on the first node it may have loaded the module for them, or it may have been loaded before anything ran. The record cannot tell which.

The stand that records the module's state before and after the pods and runs the control last has since given three states of a node, none of them signed: on `7.0.0-1024-azure` the module was not loaded before the pods and both runc pods got `ENOENT` until it was loaded ([52123995343](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52123995343)); on `7.0.0-1021-aws` the same, and the control loaded it ([52124917360](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52124917360)); on `7.0.0-1024-azure` again the module was loaded before the pods, nobody in the run having loaded it, and both runc pods got through in the first pass ([52126134874](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/52126134874)). So the state of the node decides the answer, and it is not the same on every run of one kernel. "A neighbour with full rights loaded it" is one way to get there, not the only one. Of the signed run 52060174837 it can be said that the module was loaded when the pods ran; not by whom.

## What may and may not be said of it

- The row does not say how far a hardened pod gets on a node where the module is not loaded. Two nodes gave two answers for the same commit.
- The node's kernel is not a fixed build: Ubuntu lists `linux-azure` for 26.04 as vulnerable. "Before the fix" needs that source and its date.
- Both runc pods reached kernel TLS in the signed run. That says what a node with the module loaded lets a pod do, not what pod settings stop: in the scheduled run below, on another node, neither runc pod got past `ENOENT`. "The pod's settings did not stop it" is not to be written until the stand shows the module's state (see below).
- gVisor: its own network stack does not know the option (`ENOPROTOOPT`). That is a refusal by the runtime's kernel, not a patched Linux.
- Kata: the refusal is `ENOENT` from an unprivileged pod, which says the `tls` module was not loaded in the guest, not that the guest kernel lacks it: that would need the guest kernel's config. The guest kernel `6.18.62` is older than the fixed `6.18.68`, so it was not stopped because the kernel is fixed, and it is the guest's kernel, not the node's. The table reads "no kTLS on the node" for an `ENOENT` only where the pod with no walls was refused too, which is not so for Kata here.
- Kata ran in two of the three runs. No word of cadence: the signed run is a push, not a scheduled run.
