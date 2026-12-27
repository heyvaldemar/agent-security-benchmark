# A new machine for the night leg, in one sitting

What the owner does once on a Linux machine that runs `local/linux/` (ADR 7). **Steps 1 and 3 are withdrawn.** They made a deploy key on this repository and probed its fence, and the probe showed the fence does not hold (ADR 7). Until the receiving scheme is built the machine pushes nothing: do not make the key, and remove any deploy key already added. The records stay on the machine and `status.json` says so. Everything here is the owner's: the key is made on the machine and its private half never leaves it, and nothing below is run by an agent.

Before starting: the machine has run `local/linux/install.sh` and its timer is on, and the checkout is at the commit the owner chose. Below, `CHECKOUT` is the checkout's absolute path.

## 1 and 3. Withdrawn

The key, the ssh entry and the probes of the fence are not done: see the top of this page and ADR 7. The steps come back, for the receiving repository, with the scheme.

## 4. A run, and the first push once the scheme exists

While the scheme is not built the timer pushes nothing: `status.json` says "not pushed: ... there is no ssh host entry asb-github", and that is right. Once it is built, nothing else is needed: the timer pushes what waits at the end of a run, one branch for each record (`local-runs/<date>-linux<id>`), and the workflow `local-runs.yml` signs what arrives, on its own schedule. To start one by hand:

```bash
systemctl --user start asb-night.service
```

`status.json` in `~/.local/state/agent-security-benchmark/linux/` says what was pushed, or why not ("not pushed: ... there is no ssh host entry asb-github", or "NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"). Records already pushed are marked in `linux/pushed/`; to see what is still waiting, `ls` the records directory against it.
