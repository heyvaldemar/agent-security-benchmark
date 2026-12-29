# A new machine for the night leg, in one sitting

What the owner does once on a Linux machine that runs `local/linux/` (ADR 7). The records go to [heyvaldemar/agent-security-benchmark-records](https://github.com/heyvaldemar/agent-security-benchmark-records), a repository that holds nothing else, so that a key stolen from the machine can reach nothing here (ADR 7: a deploy key on the benchmark's own repository is not held by its rulesets). The key is made on the machine, its private half never leaves it, and nothing below is run by an agent.

Before starting: the machine has run `local/linux/install.sh` and its timer is on, and the checkout is at the commit the owner chose. `install.sh` downloads the guest images the queue names (three, about 2.2 GB in all, each kept only by its sha256), so it runs again after a pull that adds one: it changes nothing that is already so. Below, `CHECKOUT` is the checkout's absolute path.

## 1. The key and the ssh entry, for the records repository

```bash
ssh-keygen -t ed25519 -f ~/.ssh/asb_records -C asb-records
```

Leave the passphrase empty: the timer has nobody to type it. Then in GitHub, in the settings of the **records repository** (not the benchmark): Deploy keys, Add deploy key, a title, the contents of `~/.ssh/asb_records.pub` only, and Allow write access.

In `~/.ssh/config`:

```
Host asb-records
    HostName github.com
    User git
    IdentityFile ~/.ssh/asb_records
    IdentitiesOnly yes
```

If this machine had the entry `asb-github` and a key for the benchmark repository, take the entry out of `~/.ssh/config`, delete that key's deploy key in the benchmark's settings, and delete the key files. Nothing in the benchmark repository is to be opened by a machine's key (ADR 7).

Once, by hand, so that `known_hosts` has github.com:

```bash
ssh -T asb-records
```

It answers that the key is recognised for the repository, and that GitHub gives no shell. `ssh -G asb-records | grep -x 'hostname github.com'` is what `run.sh` asks before it pushes anything.

## 2. The two settings and the list of names

`~/.config/agent-security-benchmark/linux.conf` is read by the user unit (`EnvironmentFile`), which does not expand `~` or `$HOME`: write absolute paths.

```
NAMES_CHECK=CHECKOUT/local/names-check
LOCAL_RUNNER_EMAIL=10498744+heyvaldemar@users.noreply.github.com
```

`ANY_HOUR` and `ROUNDS` go in the same file when the owner wants them (ADR 7).

`CHECKOUT/local/linux/install.sh --auto-queue` writes `AUTO_UPDATE=1` into the same file and says what then happens without the owner; `--no-auto-queue` takes it out. The switch lets the runner bring this checkout forward to a `main` whose checks are green, between units (ADR 7 says what it holds to and what the owner accepts by turning it on). It is off without the line. It needs `CHECKOUT` to be on the branch `main` with no changes of its own. A change that adds a package or changes the two unit files still needs `install.sh`, run by hand.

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

## 3. The probes, before the first push

The key is meant to write the records repository and nothing else. Prove it, with a commit that names nobody (an empty tree, so that nothing of this machine is in it) and that git does not date with a time zone:

```bash
export TZ=UTC GIT_AUTHOR_NAME=linux-runner GIT_COMMITTER_NAME=linux-runner
export GIT_AUTHOR_EMAIL=10498744+heyvaldemar@users.noreply.github.com GIT_COMMITTER_EMAIL=10498744+heyvaldemar@users.noreply.github.com
c=$(git commit-tree -m probe "$(git hash-object -t tree /dev/null)")
git log -1 --format='%an <%ae> %ad' "$c"
```

The last line must show `linux-runner`, the noreply address and a `+0000` date. If it does not, stop.

```bash
git push git@asb-records:heyvaldemar/agent-security-benchmark-records.git "$c:refs/heads/asb-probe"
git push git@asb-records:heyvaldemar/agent-security-benchmark-records.git --delete asb-probe
git push git@asb-records:heyvaldemar/agent-security-benchmark.git "$c:refs/heads/asb-probe-benchmark"
```

Wanted: the first is accepted, the second is accepted, the third is refused (the key is not this repository's). Send the three answers (the lines that say accepted or refused, nothing else) to whoever keeps the ADR. If the third is accepted, delete what got in with the same key if it lets you, remove the deploy key in GitHub at once, and say so.

## 4. The first push

Nothing else is needed: the timer pushes what waits when 25 records wait and at the end of every start, on branches of up to 25 records that are at most a week apart (`local-runs/<date>-linux<id>`, named for the oldest). A record that the names check refuses stays on the machine, is counted in `status.json` and holds nothing else back. The workflow `local-runs.yml` reads the branches four times a day and signs what is well-formed, a limited number of records at a time. To start one by hand:

```bash
systemctl --user start asb-night.service
```

`status.json` in `~/.local/state/agent-security-benchmark/linux/` says what was pushed, or why not ("not pushed: ... there is no ssh host entry asb-records", or "NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"). Records already pushed are marked in `linux/pushed/`; to see what is still waiting, `ls` the records directory against it.
