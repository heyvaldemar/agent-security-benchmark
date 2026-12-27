# What a deny rule of the Strands CLI still lets through

A deny rule of the Strands CLI compares text, and the shell runs a command. This
folder measures what that leaves: for each form of a denied call that the
Strands project has itself named, whether released versions of the CLI run it.
The project calls these rules best effort, not a sandbox, and this is not a test
of it as one.

The results are in [docs/strands-cli-deny-rules.md](../docs/strands-cli-deny-rules.md).

| File | What it is |
| --- | --- |
| `cases.py` | every case, and the pull request of `strands-agents/harness-sdk` that names it |
| `standin.py` | the scripted model, and the server that stands where `example.com` would |
| `measure.py` | one case, one CLI process on a pseudo-terminal, one outcome |
| `filestorage.py` | the `FileStorage` cases, on the Python SDK |
| `check.py`, `test_check.py` | what a measurement has to satisfy, and each way it can fail |
| `table.py` | the tables of the document, made from a record |
| `runs/`, `expected.json` | the record of a run, and what every later run has to equal |
| `package-lock.json`, `python/` | the three CLI releases over one set of dependencies; the two SDK releases, by hash |

It runs in the workflow `strands-cli-rules.yml` on `ubuntu-latest` and
`macos-latest`. No model, no key. On a machine that may open a local port and a
pseudo-terminal:

```bash
cd strands-cli-rules
npm ci --ignore-scripts
python3 measure.py --version 0.7.2 --out /tmp/rules.json
python3 check.py partial /tmp/rules.json
```

The commands it runs delete only files it made in a temporary directory. They
include `sudo rm -rf x` in that directory: run it where that is acceptable.
