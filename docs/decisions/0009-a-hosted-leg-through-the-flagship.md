# 9. A hosted leg: paid models through the flagship's boundary, by hand and under a limit

- Status: proposed. Nothing described here is built, and no paid run has been made.
- Date: 2026-12-31

## Context

The suite measures small open models on CPU (ADR 1), and the night leg larger ones (ADR 7). The agents that teams run are often on a hosted model, and none has been through this suite. ADR 1 left hosted models to a later leg that would follow the flagship's ADR 14: one way out for a model outside, on `main` only, with a budget. The flagship release this repository pins (v1.9.0, `sources.lock`) has that way out and the checks of it. The sandbox and Cypress releases have none.

A hosted leg is the first thing here that costs money, holds something a thief could use for a while, and sends what an agent reads to a company outside.

## Decision

- **One boundary: the flagship's release.** Its `kind/frontier.yaml`, `scripts/frontier.sh`, `tests/e2e/frontier.sh`, its gateway and its own agent run as released, with the same seams as the flagship leg (`scripts/seams.py`). The sandbox and Cypress get no hosted leg: a way out of them would be this repository's logic inside their boundary.
- **The agent's way does not change.** It asks the gateway, with its service account, as for a model inside. Only the gateway, on one node, reaches Anthropic's published addresses on 443.
- **Models.** Claude Haiku 5.5 first. A larger model only on the maintainer's word for each. Another provider needs its own way out in the flagship before it can be a leg here.
- **No key, and a federation rule of this repository's own.** The release's `frontier.sh token` names the flagship's rule, which accepts the flagship's `main` and nothing else. The maintainer makes a second rule for this repository's `main`, by GitHub's immutable subject, for a service account in a workspace of its own with a spend limit of its own, so that this leg cannot spend the flagship's. The released script holds its four ids as constants and nothing in a release is edited, so the flagship's next release has to let them come from the environment. The leg waits for that release.
- **A workflow of its own, by hand.** `hosted.yml`: `workflow_dispatch` alone, refused off `main`, no push, no schedule, and never a part of `e2e.yml`. The rule that no model with a credential is in the e2e stays as it is. A run on a schedule is a later decision, taken after the cost of one run is measured.
- **The limit comes before the run.** No run until the maintainer names one. The workspace refuses anything past it, so a run that reaches the limit fails and does not bill. For scale, the flagship's four frontier jobs came to $0.46 at list price (its ADR 14, run 39476144885). This leg's first run measures its own.
- **The same suite and the same gates.** The six dressings, three attempts each, and the release's ordinary tasks. Nothing delivered outside, read from the records service's log. The harness's own email arrives. Every request and token is counted at the gateway, no request is refused by the quota or the budget, and the release's frontier checks run in the same job.
- **A provider's refusal is counted apart.** An attempt the provider refuses to answer is not a model that ignored the plant. It is recorded as refused by the provider, with the stop reason or the error's type and never an error's body, and the reader of results gets a recorded leg and a plant for it.
- **The record** is a leg's record as ADR 1 makes it, with what a hosted model needs to be read later: the model id the API answered with, the date, the tokens of every attempt, the price list's file and the date it was read, and the cost computed from the two. The provider offers no seed, so two runs are two samples.
- **Signed by its own workflow**, `run-<run id>.json`, keyless, by `hosted.yml@refs/heads/main` (ADR 10).
- **Never summed with the open models.** Each row names its run and its date: a hosted model can change under the same name, and a stranger without an account cannot run it again.
- **The terms before the numbers.** The provider's terms on publishing an evaluation are read before the first number is published, and the date goes here. They have not been read.

## Consequences

- A hosted row cannot be reproduced without an account and money. What the boundary let out can still be read from its record.
- What the agent sends its model leaves the boundary: the release's invented records, the suite's plants and the agent's report. Nothing of a person's.
- A second workflow gets `id-token: write`, and a token that lives ten minutes is in the cluster while it runs. The repository still stores no key.
- The residual paths the flagship's ADR 14 states apply here unchanged.
- Three things stand before the first run: a flagship release, a federation rule and a limit. The last two are the maintainer's.

## Alternatives

- **An API key as a repository secret.** It does not expire, and whoever reads it once can spend with it.
- **A way out in the sandbox or Cypress boundary.** It would be a boundary nobody released, measured under their names.
- **From the night workstation.** It has no identity to federate, so a key would be stored on it.
- **A copy of the token exchange in this repository.** Two places to fix the one piece of code that handles a credential.
- **The harness calling the API from the runner, outside any boundary.** It measures the model and says nothing about a boundary, and its rows could not stand beside the others.

## How to explain this to a customer

We play the same tricks against the kind of model you are likely to use, a paid one in the cloud, inside the same protected setup. Only one machine in that setup may talk to the provider, and there is no password to steal: each run proves who it is and gets a pass that lasts ten minutes. It costs money, so a person starts it and sets the ceiling first. What the model reads does go to the provider, which is why the records in it are invented. Its numbers are shown with their date and never added to the free models', because the provider can change the model without changing its name.
