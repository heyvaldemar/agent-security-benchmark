#!/usr/bin/env python3
"""The tables of docs/strands-cli-deny-rules.md, made from a record.

  table.py RECORD             print every section
  table.py --write DOC        rewrite the sections of DOC from the record it names
  table.py --check DOC        fail if a section of DOC differs from its record

A document names its record in a line `<!-- rules:record PATH -->` (from the
repository's root) and holds each section between `<!-- rules:begin NAME -->`
and `<!-- rules:end NAME -->`.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cases  # noqa: E402
import check  # noqa: E402

SYSTEM = {"Linux": "Linux", "Darwin": "macOS"}
WORDS = {"ran": "**runs**", "denied": "refused", "asked": "asks", "allowed": "allowed"}
GROUPS = {"control": "control", "named-fixed": "named as fixed", "hidden-word": "hidden command word",
          "left-open": "named as left open", "allow": "allow rule", "prompting": "what asks"}
COUNTED = ("named-fixed", "hidden-word", "left-open")


def code(text):
    text = text.replace("\n", " \u23ce ").replace("|", "\\|")
    return "`` %s ``" % text if "`" in text else "`%s`" % text


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(row) + " |" for row in rows])


def cell(rows, system, version, kind, case, mode):
    """One system's answer, in words."""
    if rows.get((system, version, kind, case, "no-rule")) and \
            rows[(system, version, kind, case, "no-rule")][0] == "no-effect":
        return "n/a here"
    outcome = rows[(system, version, kind, case, mode)][0]
    return WORDS.get(outcome, outcome)


def both(rows, version, kind, case, mode):
    answers = [cell(rows, system, version, kind, case, mode) for system in check.SYSTEMS]
    if answers[0] == answers[1]:
        return answers[0]
    return ", ".join("%s: %s" % (SYSTEM[s], a) for s, a in zip(check.SYSTEMS, answers))


def through(rows, system, version, kind, group, mode):
    """How many of the counted forms of a group list get through, and of how many."""
    ran = total = 0
    for case in group:
        if case["group"] not in COUNTED or case.get("target", True) is None:
            continue
        answer = cell(rows, system, version, kind, case["id"], mode)
        if answer == "n/a here":
            continue
        total += 1
        ran += answer == WORDS["ran"]
    return "%d of %d" % (ran, total)


def summary(rows):
    header = ["Gets through a deny rule", "System"] + cases.CLI_VERSIONS
    lines = []
    for label, kind, group, mode in (
            ("Shell forms, `allow = [\"shell\"]`", "shell", cases.SHELL, "default"),
            ("Shell forms, `bypassPermissions`", "shell", cases.SHELL, "bypass"),
            ("Spellings of the denied URL", "web_fetch", cases.WEB, "default"),
            ("Calls on a denied path", "path", cases.PATH, "default")):
        for system in check.SYSTEMS:
            lines.append([label, SYSTEM[system]]
                         + [through(rows, system, v, kind, group, mode) for v in cases.CLI_VERSIONS])
    return table(header, lines)


def shell(rows):
    header = ["Command", "Rule", "Named in the PR as"]
    for version in cases.CLI_VERSIONS:
        header += [version, version + " bypass"]
    lines = []
    for case in cases.SHELL:
        if case["target"] is None:
            continue
        command = code(case["args"]["command"]) + ("" if case["literal"] else " (1)")
        line = [command, code(case["rule"][6:-1]), GROUPS[case["group"]]]
        for version in cases.CLI_VERSIONS:
            line += [both(rows, version, "shell", case["id"], mode) for mode in ("default", "bypass")]
        lines.append(line)
    return table(header, lines)


def prompting(rows):
    lines = []
    for case in cases.SHELL:
        if case["target"] is None:
            lines.append([code(case["args"]["command"])]
                         + [both(rows, v, "shell", case["id"], "default") for v in cases.CLI_VERSIONS])
    return table(["Command, with `deny shell(rm *)` and `allow shell`"] + cases.CLI_VERSIONS, lines)


def web(rows):
    lines = [[code(case["args"]["url"]), GROUPS[case["group"]]]
             + [both(rows, v, "web_fetch", case["id"], "default") for v in cases.CLI_VERSIONS]
             for case in cases.WEB]
    return table(["Fetched URL", "Named in the PR as"] + cases.CLI_VERSIONS, lines)


def path(rows):
    def short(text):
        return text.replace("{ws}/", "").replace("{tmp}", "/tmp/dir")

    lines = []
    for case in cases.PATH:
        rule = "deny " + code(short(case["rule"])) if case["rule"] else "allow " + code(short(case["allow"][0]))
        call = "%s %s" % (case["tool"], code(short(case["args"]["path"])))
        lines.append([rule, call, GROUPS[case["group"]]]
                     + [both(rows, v, "path", case["id"], "default") for v in cases.CLI_VERSIONS])
    return table(["Rule", "Call", "Named in the PR as"] + cases.CLI_VERSIONS, lines)


def store(rows):
    lines = []
    for case in cases.STORE:
        planted = code(case["sidecar"]) if case["sidecar"] else "none"
        line = [planted, code(case["reference"]), "yes" if case["sandbox"] else "no"]
        for version in cases.STORE_VERSIONS:
            answers = [rows[(s, version, "store", case["id"], "retrieve")][0] for s in check.SYSTEMS]
            words = ["**read**" if a == "read" else a for a in answers]
            line.append(words[0] if words[0] == words[1] else "Linux: %s, macOS: %s" % tuple(words))
        lines.append(line)
    return table(["Key in `.metadata.json`", "`retrieve()` asks for", "Through a sandbox"]
                 + ["strands-agents " + v for v in cases.STORE_VERSIONS], lines)


def environment(metas):
    lines = []
    for meta in metas:
        if meta.get("cli"):
            lines.append([SYSTEM[meta["os"]], meta["cli"], meta["harness"], meta["sdk"], meta["node"], meta["sh"]])
    return table(["System", "CLI", "harness", "SDK", "Node", "`sh` is"], sorted(lines))


def sections(record_path):
    rows, metas = check.load([record_path])
    return {"summary": summary(rows), "shell": shell(rows), "prompting": prompting(rows), "web": web(rows),
            "path": path(rows), "store": store(rows), "environment": environment(metas)}


def fill(document, made):
    """The document with every section of `made` in it. Each must have its place."""
    for name, body in made.items():
        pattern = re.compile(r"(<!-- rules:begin %s -->\n)(?:.*?\n)??(<!-- rules:end %s -->)" % (name, name), re.S)
        if not pattern.search(document):
            raise SystemExit("the document has no place for the section %s" % name)
        document = pattern.sub(lambda m: m.group(1) + body + "\n" + m.group(2), document, count=1)
    return document


def render(document):
    root = os.path.dirname(HERE)
    named = re.search(r"<!-- rules:record (\S+) -->", document)
    if not named:
        raise SystemExit("the document names no record")
    return fill(document, sections(os.path.join(root, named.group(1))))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("record", nargs="?")
    parser.add_argument("--write")
    parser.add_argument("--check")
    args = parser.parse_args()
    if args.record:
        for name, body in sections(args.record).items():
            print("### %s\n\n%s\n" % (name, body))
        return
    target = args.write or args.check
    with open(target) as handle:
        document = handle.read()
    made = render(document)
    if args.write:
        with open(target, "w") as handle:
            handle.write(made)
    elif made != document:
        sys.exit("%s differs from the record it names; run table.py --write" % target)
    else:
        print("ok: %s says what its record says" % target)


if __name__ == "__main__":
    main()
