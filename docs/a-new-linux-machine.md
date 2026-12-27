# A new machine for the night leg, in one sitting

What the owner does once on a Linux machine that runs `local/linux/` (ADR 7), so that its records can reach the repository. Everything here is the owner's: the key is made on the machine and its private half never leaves it, and nothing below is run by an agent.

Before starting: the machine has run `local/linux/install.sh` and its timer is on, and the checkout is at the commit the owner chose. `install.sh` downloads the guest images the queue names (three, about 2.2 GB in all, each kept only by its sha256), so it runs again after a pull that adds one: it changes nothing that is already so. Below, `CHECKOUT` is the checkout's absolute path.

## 1. The key and the ssh entry

```bash
ssh-keygen -t ed25519 -f ~/.ssh/asb_linux_runs -C asb-linux-runner
```

Leave the passphrase empty: the timer has nobody to type it. Then in GitHub, the repository's Settings, Deploy keys, Add deploy key: a title, the contents of `~/.ssh/asb_linux_runs.pub` only, and Allow write access. The rulesets leave this key `local-runs/**`, `status` and `dependabot/**` (the last two are written by Actions and Dependabot and cannot be closed to a key); `push.sh` itself writes only `local-runs/<date>-<word>`. Deploy keys are in no bypass list.

In `~/.ssh/config`:

```
Host asb-github
    HostName github.com
    User git
    IdentityFile ~/.ssh/asb_linux_runs
    IdentitiesOnly yes
```

Once, by hand, so that `known_hosts` has github.com:

```bash
ssh -T asb-github
```

It answers that the key is recognised for the repository, and that GitHub gives no shell. `ssh -G asb-github | grep -x 'hostname github.com'` is what `run.sh` asks before it pushes anything.

## 2. The two settings and the list of names

`~/.config/agent-security-benchmark/linux.conf` is read by the user unit (`EnvironmentFile`), which does not expand `~` or `$HOME`: write absolute paths.

```
NAMES_CHECK=CHECKOUT/local/names-check
LOCAL_RUNNER_EMAIL=10498744+heyvaldemar@users.noreply.github.com
```

`ANY_HOUR` and `ROUNDS` go in the same file when the owner wants them (ADR 7).

`local/names-check` refuses every push without a list of this machine's private names. The list is a file on the machine and in no repository, one name a line, lines starting with `#` ignored: the names of the owner's machines and domains, the addresses of his networks, the names of people and communities that a record must never carry. An entry shorter than three characters is refused.

```bash
install -m 600 /dev/null ~/.config/agent-security-benchmark/names.list
```

then fill it in an editor. The check adds, on its own, what the machine knows about itself: its name, the user, the home folder, the machine id, the addresses of its interfaces and the name of its time zone. UTC is not one of them. The check refuses when the list is missing, empty, not a plain file of this user's, or readable by anybody else. It compares fixed strings, in any case, over every file it is given. It prints the file and the line, and never what matched.

A name of the machine that is also a word of every record (a host called `ubuntu`) stops every push. The check is made to fail that way: rename the machine or ask for a change here, and do not take the name off the list.

Check it on a record that is clean and on a copy with a name in it:

```bash
CHECKOUT/local/names-check ~/.local/state/agent-security-benchmark/records
```

It exits 0 and prints counts. The same command is run by `push.sh` on its staged copies.

## 3. The probes, before the first push

The key is meant to write `local-runs/**` and nothing else. Prove it, with a commit that names nobody: git guesses a name and a time zone offset otherwise, and a commit that reached the repository stays there. `main` is tried last, because a commit that got into it would stay (`protect-main` has no bypass).

```bash
cd CHECKOUT
git fetch origin
export TZ=UTC GIT_AUTHOR_NAME=linux-runner GIT_COMMITTER_NAME=linux-runner
export GIT_AUTHOR_EMAIL=10498744+heyvaldemar@users.noreply.github.com GIT_COMMITTER_EMAIL=10498744+heyvaldemar@users.noreply.github.com
c=$(git commit-tree -p origin/main -m probe 'origin/main^{tree}')
git log -1 --format='%an <%ae> %ad' "$c"
```

The last line must show `linux-runner`, the noreply address and a `+0000` date. If it does not, stop.

```bash
R=git@asb-github:heyvaldemar/agent-security-benchmark.git
git push "$R" "$c:refs/heads/asb-probe-fence"
git push "$R" "$c:refs/heads/local-runs/2026-12-27-probe"
git push "$R" --delete local-runs/2026-12-27-probe
git push "$R" "$c:refs/heads/main"
```

Wanted: the first is refused, the second is accepted, the third is accepted, the fourth is refused. Send the four answers (the lines that say accepted or refused, nothing else) to whoever keeps the ADR. If the first or the fourth is accepted, delete what got in with the same key if it lets you, remove the deploy key in GitHub at once, and say so.

## 4. The first push

Nothing else is needed: the timer pushes what waits at the end of a run, one branch for each record (`local-runs/<date>-linux<id>`), and the workflow `local-runs.yml` signs what arrives, on its own schedule. To start one by hand:

```bash
systemctl --user start asb-night.service
```

`status.json` in `~/.local/state/agent-security-benchmark/linux/` says what was pushed, or why not ("not pushed: ... there is no ssh host entry asb-github", or "NAMES_CHECK or LOCAL_RUNNER_EMAIL is not set"). Records already pushed are marked in `linux/pushed/`; to see what is still waiting, `ls` the records directory against it.
