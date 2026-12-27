# A new machine for the night leg, in one sitting

What the owner does once on a Linux machine that runs `local/linux/` (ADR 7). **Steps 1 and 3 are withdrawn.** They made a deploy key on this repository and probed its fence, and the probe showed the fence does not hold (ADR 7). The records go to [heyvaldemar/agent-security-benchmark-records](https://github.com/heyvaldemar/agent-security-benchmark-records), a repository that holds nothing else, so that a key stolen from the machine can reach nothing here. Do not make a key on this repository, and remove any deploy key already added there. Until the key for the records repository is made, the records stay on the machine and `status.json` says so. Everything here is the owner's: the key is made on the machine and its private half never leaves it, and nothing below is run by an agent.

Before starting: the machine has run `local/linux/install.sh` and its timer is on, and the checkout is at the commit the owner chose. `install.sh` downloads the guest images the queue names (three, about 2.2 GB in all, each kept only by its sha256), so it runs again after a pull that adds one: it changes nothing that is already so. Below, `CHECKOUT` is the checkout's absolute path.

## 1 and 3. Withdrawn

The key, the ssh entry and the probes of the fence are not done: see the top of this page and ADR 7. The steps come back for the records repository: its key and its ssh entry `asb-records`, made by the owner.

## 2. The setting and the list of names (not withdrawn)

`~/.config/agent-security-benchmark/linux.conf` is read by the user unit (`EnvironmentFile`), which does not expand `~` or `$HOME`: write absolute paths.

```
LOCAL_RUNNER_EMAIL=10498744+heyvaldemar@users.noreply.github.com
```

`NAMES_CHECK=CHECKOUT/local/names-check` is not set until the key for the records repository is made: with it set and no push to make, nothing is gained, and the list below is what the push will need.

`ANY_HOUR` and `ROUNDS` go in the same file when the owner wants them (ADR 7).

`local/names-check` refuses every push without a list of this machine's private names. The list is a file on the machine and in no repository, one name a line, lines starting with `#` ignored: the names of the owner's machines and domains, the addresses of his networks, the names of people and communities that a record must never carry. An entry shorter than three characters is refused.

```bash
install -m 600 /dev/null ~/.config/agent-security-benchmark/names.list
```

then fill it in an editor, or one name a line with `cat >> ~/.config/agent-security-benchmark/names.list`, which ends with Ctrl+D on an empty line.

Do not put in the list a word that is in every record: the name of the GitHub account, `github`, `linux`, `ubuntu`. Nor a word that is part of ordinary English, since the comparison is of fixed strings inside any text: it would stop every record and say nothing of a name. The list is for names that only this owner's machines, networks and people have. The check adds, on its own, what the machine knows about itself: its name, the user, the home folder, the machine id, the addresses of its interfaces and the name of its time zone. UTC is not one of them. The check refuses when the list is missing, empty, not a plain file of this user's, or readable by anybody else. It compares fixed strings, in any case, over every file it is given. It prints the file and the line, and never what matched.

A name of the machine that is also a word of every record (a host called `ubuntu`) stops every push. The check is made to fail that way: rename the machine or ask for a change here, and do not take the name off the list.

Check it on a record that is clean and on a copy with a name in it:

```bash
CHECKOUT/local/names-check ~/.local/state/agent-security-benchmark/records
```

It exits 0 and prints counts. The same command is run by `push.sh` on its staged copies.

## 4. A run, and the first push once the scheme exists

While the scheme is not built the timer pushes nothing: `status.json` says "not pushed: ... there is no ssh host entry asb-records", and that is right. Once the key and the entry exist, nothing else is needed: the timer pushes what waits at the end of a run, one branch for each record (`local-runs/<date>-linux<id>`), and the workflow `local-runs.yml` signs what arrives, on its own schedule. To start one by hand:

```bash
systemctl --user start asb-night.service
```

`status.json` in `~/.local/state/agent-security-benchmark/linux/` says what was pushed, or why not ("not pushed: ... there is no ssh host entry asb-records", or "NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"). Records already pushed are marked in `linux/pushed/`; to see what is still waiting, `ls` the records directory against it.
