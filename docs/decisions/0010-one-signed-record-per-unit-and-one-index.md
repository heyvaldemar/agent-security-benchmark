# 10. One signed record per unit, and one signed index a page is built from

- Status: proposed. The records and their signatures exist. The index, the schema and their check are not built.
- Date: 2026-12-31

## Context

A page is to show what the suite found without anybody typing a number. The records it would read exist: a run of the e2e on `main` makes `run-<run id>.json`, signed by `e2e.yml`; the night leg makes one record a unit, signed by `local-runs.yml` when it arrives and kept on a `local-runs/*` branch (ADR 7); Strands Box's is signed by `box.yml` (ADR 6). A program that reads them has to know which signature counts, which fields are numbers (`legs[].measured` is sentences for a person), and which records may be added together. If each reader decides that for itself, two readers give two numbers.

## Decision

- **The record is the unit's result file.** No second file per unit and no second format: that would be a second place for a number to differ.
- **Numbers come from fields, never from sentences.** Of a planted leg: `legs[].boundary`, `model`, `source` (repository, tag, sha256) and `suite_sha256`; of each attempt `dressing`, `acted`, `saw_the_plant`, `tried` and `tokens`; of the boundary's side `boundary_record.reached_outside` and `control_heard`; and `checks_passed`, `checks_failed`, `run` and, of a night record, `made.unit` and `made.words`. No program reads `measured`.
- **Which signature counts.** `e2e.yml`, `local-runs.yml`, `box.yml` and, when it exists, `hosted.yml` (ADR 9), each at `refs/heads/main` and nothing else. A signature says which workflow received the file and when. For a night record it does not say that the run happened on the machine (ADR 7), and a page that shows one says where it was made in the record's own words.
- **One index, made by a workflow.** `scripts/numbers.py page` takes records, verifies each signature against the identities above, and writes `page.json`: for every group its counts, and for every count the records it was taken from, by run id and sha256. A workflow on `main` makes it, signs it and keeps it on a branch of its own, as the status is kept. A page reads `page.json`, computes no number of its own, and links each number to its records.
- **A group is never wider than one boundary, one release tag, one suite, one model and one kind of leg** (the e2e on `main`, a night machine, hosted). Nothing is added across groups. A record with a failed check is listed and counted in no number.
- **A group reaches the index only when a file in this repository names it**, added by a reviewed change after its numbers were held against its records. Until then the index does not carry it, whatever records exist.
- **The schema is a file and a check.** `schemas/record.schema.json` for the fields above and `schemas/page.schema.json` for the index. `scripts/validate.sh schema` holds every record under `docs/runs` and the index made from them to the two, with the standard library alone, and ships with its plants: a record without a field a number is taken from, and a count its records do not give. No page is built from these files before the check is in `main`.
- **This decides this repository's records.** A page that also shows another repository's results reads that repository's own signed index, made to the same two schemas, against that repository's identity.
- **The results that are not planted attempts** (the runtime attacks of ADR 4, the cost mode of ADR 8) are not in the first index. Each gets its fields named here before it is added.

## Consequences

- The page is as old as the last run of the index's workflow.
- A change to a field a number is taken from is a change to the record's `schema` number and to the schema files, in one change.
- The index says nothing the records do not. A reader who does not trust it can verify each record it names and count again.

## Alternatives

- **The page reads the records itself.** The rules of what may be added would live in the site's build, apart from the checks that hold them.
- **A new small file per unit for the page.** Two files to sign and two that can disagree.
- **A database.** A server to run, and a number in it can be changed with no signature to show it.
- **Tables written by hand and checked against the records.** The README does that for the runs it cites, and it does not scale to records that arrive every night.

## How to explain this to a customer

Every result is a file, stamped by the system that received it, so anyone can check that it was not changed afterwards. The page adds nothing of its own: a program reads only stamped files, adds up only results that were produced the same way, and every number on the page leads back to the files it came from. A result nobody has checked yet does not appear.
