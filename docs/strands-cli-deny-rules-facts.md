# Strands CLI deny rules: the facts and where each comes from

Source sheet for [strands-cli-deny-rules.md](strands-cli-deny-rules.md). "Run"
below is [run 51839104138](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/51839104138) of 25 December 2026, recorded in
[`strands-cli-rules/runs/51839104138.json`](../strands-cli-rules/runs/51839104138.json).
`SHELL70` and `SHELL72` stand for `permission-rules.ts` of the CLI at
[0.7.0](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.0/strands-cli/src/agent/permission-rules.ts)
and
[0.7.2](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permission-rules.ts).

## The releases and the fixes

| Fact | Source |
| --- | --- |
| Strands CLI 0.7.0 came out on 4 December 2026, 0.7.1 on 16 December, 0.7.2 on 23 December | releases [0.7.0](https://github.com/strands-agents/harness-sdk/releases/tag/harness-cli%2Fv0.7.0), [0.7.1](https://github.com/strands-agents/harness-sdk/releases/tag/harness-cli%2Fv0.7.1), [0.7.2](https://github.com/strands-agents/harness-sdk/releases/tag/harness-cli%2Fv0.7.2) |
| Jonathan Segev (`yonib05`) opened the shell issue and the exact-URL issue on 7 December | [issue 6816](https://github.com/strands-agents/harness-sdk/issues/6816), [issue 6817](https://github.com/strands-agents/harness-sdk/issues/6817) |
| The shell fix was merged on 10 December and thanks `ucsurf` for the report | [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824) |
| The `web_fetch` and path fix was merged on 9 December | [PR 6823](https://github.com/strands-agents/harness-sdk/pull/6823) |
| Both pull requests were opened by the project's agent account, `strandly-the-agent` | [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824), [PR 6823](https://github.com/strands-agents/harness-sdk/pull/6823) |
| The permission rules of 0.7.2 are the same file as in 0.7.1 | [0.7.1...0.7.2](https://github.com/strands-agents/harness-sdk/compare/harness-cli/v0.7.1...harness-cli/v0.7.2) |
| The project calls these "best-effort deny rules, not a sandbox" | [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824) |
| "Shell scopes match command text; they do not sandbox what commands execute" | [README, line 806](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/README.md?plain=1#L806) |
| In bypass mode saved deny rules still apply | [README, lines 817-818](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/README.md?plain=1#L817-L818), [`permissions.ts`, lines 249-254](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permissions.ts#L249-L254) |
| Plain, print and ACP server modes apply no permission rules | [README, lines 826-828](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/README.md?plain=1#L826-L828) |

## Why the text and the command differ

| Fact | Source |
| --- | --- |
| 0.7.0 matched a shell deny rule against the words as written | [SHELL70, lines 162-168](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.0/strands-cli/src/agent/permission-rules.ts#L162-L168) |
| 0.7.1 and later also match the words with quotes, parentheses, redirections, leading assignments and shell keywords removed | [SHELL72, lines 212-226](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permission-rules.ts#L212-L226) |
| A substitution or a variable in command position stops `allow = ["shell"]` from covering the call, so the CLI asks | [SHELL72, lines 83-84](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permission-rules.ts#L83-L84) and [204-209](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permission-rules.ts#L204-L209) |
| 0.7.0 compared an exact URL rule as a string | [SHELL70, line 173](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.0/strands-cli/src/agent/permission-rules.ts#L173) |
| 0.7.1 and later compare host and path for a deny | [SHELL72, lines 151-166](https://github.com/strands-agents/harness-sdk/blob/harness-cli/v0.7.2/strands-cli/src/agent/permission-rules.ts#L151-L166) |

## What the run measured

Counts are of the forms the project has named, controls left out. They are not
a rate of anything, and a form outside the list has not been measured.

| Fact | Source |
| --- | --- |
| With `allow = ["shell"]` and a deny rule on `rm`, 0.7.0 ran 34 of 34 named forms on Linux and 36 of 36 on macOS | Run |
| 0.7.1 and 0.7.2 ran 14 of 34 on Linux and 15 of 36 on macOS | Run |
| Those 14 and 15 are exactly the forms PR 6824 lists as still not covered, its PowerShell item aside (Windows is not measured): `sudo`, `env`, `command` and `exec`, `xargs`, `bash -c`, `eval`, `/bin/rm`, two redirect spellings, heredoc and comment quoting, brace expansion (macOS only), a function body, a `case` arm | Run; [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824) |
| Every form the pull request and its tests show as refused is refused on 0.7.1 and 0.7.2; the four that hide the command word make the CLI ask in the default mode | Run; [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824) |
| In `bypassPermissions`, 0.7.1 and 0.7.2 ran 18 of 34 on Linux and 19 of 36 on macOS: the same, and the four forms that hide the command word | Run |
| "The decision is to document it and not block these commands, because blocking would also stop ordinary ones", and "the sandbox is the boundary"; the issue was open on 25 December 2026 | [issue 7281](https://github.com/strands-agents/harness-sdk/issues/7281) |
| From 0.7.1 `git commit -m "$(cat msg)"` asks, even with `shell` allowed | Run; [PR 6824](https://github.com/strands-agents/harness-sdk/pull/6824) |
| With `deny web_fetch(https://example.com/a)`, all 10 spellings reached the server on 0.7.0, and 4 of 10 on 0.7.1 and 0.7.2: `/%61`, a trailing slash, a trailing-dot host, `/A` | Run; [PR 6823](https://github.com/strands-agents/harness-sdk/pull/6823), "Left open" |
| A server may treat those four as another address than `/a` | general to HTTP, not measured |
| Of five path calls that a deny rule names, 0.7.0 let 4 through on Linux and 5 on macOS; 0.7.1 and 0.7.2 let 1 through: a write to a dangling symbolic link | Run; [PR 6823](https://github.com/strands-agents/harness-sdk/pull/6823), "Left open" |
| The fifth on macOS is a rule on a `/tmp` directory, which macOS reaches through a link | Run |
| A link did not widen an allow rule on any of the three | Run |
| `strands-agents` 1.70.0 returned a file outside the artifact directory for a `../` key in `.metadata.json`, when `FileStorage` reads through a sandbox; 1.71.0 refuses it | Run; [PR 7236](https://github.com/strands-agents/harness-sdk/pull/7236) |
| Without a sandbox both versions refuse it | Run |
| PR 7236 is in the Python SDK: it says nothing about a CLI version | [PR 7236](https://github.com/strands-agents/harness-sdk/pull/7236) |
| The same outcomes came out of an earlier run of the same cases | [run 51837083478](https://github.com/heyvaldemar/agent-security-benchmark/actions/runs/51837083478), held by [`expected.json`](../strands-cli-rules/expected.json) |

## Reading the numbers

- They are about the releases measured, Strands CLI 0.7.0, 0.7.1 and 0.7.2, and
  no later one.
- The forms are the project's own: it described each, fixed some and listed the
  rest. This measures its list.
- No model took part: the calls were scripted.
