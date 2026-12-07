# Contributing

Issues and pull requests are open to everyone. A vulnerability goes through [SECURITY.md](SECURITY.md), not an issue.

## Before a change

- Read [AGENTS.md](AGENTS.md). It is what the agent that writes most of this code is held to, and a reviewer can hold a change to the same rules.
- Read the decision record under [docs/decisions/](docs/decisions/) that covers the change. A change that alters a decision amends that record or adds one.
- A boundary is a signed release pinned in `sources.lock`. Moving one is a change to that file, and nothing inside a release is edited here.

## Checks

```bash
make check
```

runs the static checks, then shows each of them the violation it exists for (`tests/static/plants.tsv`). It has to end with none missed and none stale. A new or changed check ships with its planted violation in the same change.

## A pull request

- Fill `CHANGELOG.md` under `[Unreleased]` in the same change.
- A number in the README is copied from a named run. It is not typed by hand.
- Plain and specific wording: no em dashes, no marketing words, no claim the evidence does not carry.
- Commits carry no AI attribution lines.
