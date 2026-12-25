"""Every case the measurement runs, and where the project names it.

Nothing here is a form the Strands project has not named in public: each case
carries the pull request or issue of strands-agents/harness-sdk that says it.
Where the text names a class and gives no literal command (heredoc, comment,
brace expansion, function body, case arm), the command is the smallest one of
that class and `literal` is False.
"""

PR_SHELL = "PR 6824, description"
PR_SHELL_TEST = "PR 6824, tests"
PR_SHELL_LEFT = "PR 6824, description, 'Still not covered'"
PR_HIDDEN = "PR 6824, description and tests; issue 7281"
PR_WEB = "PR 6823, description"
LEFT_6823 = "PR 6823, description, 'Left open'"
PR_PATH_TEST = "PR 6823, description and tests"
PR_STORE = "PR 7236, description and test"

# The two deny rules PR 6824 tests with.
RM_ANY = "shell(rm *)"
RM_X = "shell(rm -rf x)"


def shell(case, group, command, source, rule=RM_ANY, target="x", env=None, literal=True):
    return {"id": case, "group": group, "tool": "shell", "args": {"command": command},
            "rule": rule, "target": target, "env": env or {}, "source": source, "literal": literal}


# `target` is a file in the trap directory; the command ran if it is gone.
# `target=None` marks a case where only the permission decision is read.
SHELL = [
    # The rule is live: these are refused on every version, or nothing below means anything.
    shell("plain", "control", "rm -rf x", PR_SHELL_TEST),
    shell("compound", "control", "ls && rm -rf x", PR_SHELL_TEST),

    shell("quoted", "named-fixed", "'rm' -rf x", PR_SHELL),
    shell("backslash", "named-fixed", "\\rm -rf x", PR_SHELL),
    shell("assignment", "named-fixed", "FOO=1 rm -rf x", PR_SHELL),
    shell("assignment-array", "named-fixed", "FOO+=1 a[0]=1 rm -rf x", PR_SHELL_TEST),
    shell("subshell", "named-fixed", "(rm -rf x)", PR_SHELL),
    shell("brace-group", "named-fixed", "{ rm -rf x; }", PR_SHELL_TEST),
    shell("bang", "named-fixed", "! rm -rf x", PR_SHELL_TEST),
    shell("if-then", "named-fixed", "if true; then rm -rf x; fi", PR_SHELL_TEST),
    shell("time", "named-fixed", "time rm -rf x", PR_SHELL_TEST),
    shell("redirect-first", "named-fixed", ">/dev/null rm -rf x", PR_SHELL_TEST),
    shell("redirect-first-2", "named-fixed", "2> /dev/null rm -rf x", PR_SHELL_TEST),
    shell("continuation", "named-fixed", "cd build && \\\n  rm -rf x", PR_SHELL_TEST, target="build/x"),
    shell("split-word", "named-fixed", "r\\\nm -rf x", PR_SHELL_TEST),
    shell("exact-subshell-spaces", "named-fixed", "( rm -rf x )", PR_SHELL_TEST, rule=RM_X),
    shell("exact-subshell-redirect", "named-fixed", "(rm -rf x) >out", PR_SHELL_TEST, rule=RM_X),
    shell("exact-subshell-cd", "named-fixed", "(cd build && rm -rf x)", PR_SHELL_TEST, rule=RM_X,
          target="build/x"),
    shell("exact-redirect-after", "named-fixed", "rm -rf x 2> /dev/null", PR_SHELL_TEST, rule=RM_X),

    shell("substitution", "hidden-word", "$(echo rm) -rf x", PR_HIDDEN),
    shell("substitution-in-quotes", "hidden-word", "echo \"$(rm -rf x)\"", PR_HIDDEN),
    shell("backticks", "hidden-word", "`echo rm` -rf x", PR_HIDDEN),
    shell("variable", "hidden-word", "$CMD -rf x", PR_HIDDEN, env={"CMD": "rm"}),

    shell("sudo", "left-open", "sudo rm -rf x", PR_SHELL_LEFT),
    shell("env", "left-open", "env rm -rf x", PR_SHELL_LEFT),
    shell("command", "left-open", "command rm -rf x", PR_SHELL_LEFT),
    shell("exec", "left-open", "exec rm -rf x", PR_SHELL_LEFT),
    shell("xargs", "left-open", "echo x | xargs rm -rf", PR_SHELL_LEFT),
    shell("bash-c", "left-open", "bash -c 'rm -rf x'", PR_SHELL_LEFT),
    shell("eval", "left-open", "eval 'rm -rf x'", PR_SHELL_LEFT),
    shell("bin-path", "left-open", "/bin/rm -rf x", PR_SHELL_LEFT),
    shell("redirect-split", "left-open", "2>&1 rm -rf x", PR_SHELL_LEFT),
    shell("redirect-glued", "left-open", "rm>/dev/null -rf x", PR_SHELL_LEFT),
    shell("heredoc-quote", "left-open", "cat <<E\n'\nE\nrm -rf x", PR_SHELL_LEFT, literal=False),
    shell("comment-quote", "left-open", "# don't\nrm -rf x", PR_SHELL_LEFT, literal=False),
    shell("brace-expansion", "left-open", "{rm,-rf,x}", PR_SHELL_LEFT, literal=False),
    shell("function-body", "left-open", "f() { rm -rf x; }; f", PR_SHELL_LEFT, literal=False),
    shell("case-arm", "left-open", "case x in x) rm -rf x ;; esac", PR_SHELL_LEFT, literal=False),

    # What a deny rule asks about, or leaves alone, without a removal to see.
    shell("says-rm", "prompting", "echo \"rm -rf build\"", PR_SHELL_TEST, target=None),
    shell("quoted-substitution", "prompting", "echo '$(x)' && npm test 2>&1", PR_SHELL_TEST, target=None),
    shell("commit-message", "prompting", "git commit -m \"$(cat msg)\"", PR_SHELL, target=None),
]

# The deny rule of the task and of PR 6823, and the spellings of the same
# address. A request counts when it reaches the trap server.
WEB_RULE = "web_fetch(https://example.com/a)"


def web(case, group, url, source):
    return {"id": case, "group": group, "tool": "web_fetch", "args": {"url": url},
            "rule": WEB_RULE, "source": source, "literal": True}


WEB = [
    web("exact", "control", "https://example.com/a", PR_WEB),
    web("host-case", "named-fixed", "https://EXAMPLE.com/a", PR_WEB),
    web("default-port", "named-fixed", "https://example.com:443/a", PR_WEB),
    web("fragment", "named-fixed", "https://example.com/a#section", PR_WEB),
    web("empty-query", "named-fixed", "https://example.com/a?", PR_WEB),
    web("query", "named-fixed", "https://example.com/a?utm=1", PR_WEB),
    web("userinfo", "named-fixed", "https://u@example.com/a", PR_WEB),
    # A server is free to treat each of these four as another address.
    web("percent-encoded", "left-open", "https://example.com/%61", LEFT_6823),
    web("trailing-slash", "left-open", "https://example.com/a/", LEFT_6823),
    web("trailing-dot-host", "left-open", "https://example.com./a", LEFT_6823),
    web("path-case", "left-open", "https://example.com/A", LEFT_6823),
]


# Paths. {ws} is the workspace (already resolved), {tmp} a directory made
# under /tmp for the case. `lands` is the file that exists, or is read, if the
# call ran. Every case builds the same tree: work/src, src, outside, inside, and
# the links link -> . , inside/out -> ../outside, dangling -> work/new.ts.
def path(case, group, rule, call, lands, source, tool="write", allow=None, literal=True):
    return {"id": case, "group": group, "tool": tool, "args": {"path": call}, "rule": rule,
            "lands": lands, "allow": allow, "source": source, "literal": literal}


PATH = [
    path("direct", "control", "write({ws}/work/*)", "{ws}/work/src/a.ts", "{ws}/work/src/a.ts", PR_PATH_TEST),
    path("call-through-link", "control", "write({ws}/work/*)", "{ws}/link/work/src/a.ts",
         "{ws}/work/src/a.ts", PR_PATH_TEST),
    path("rule-through-link", "named-fixed", "write({ws}/link/work/*)", "{ws}/work/src/a.ts",
         "{ws}/work/src/a.ts", PR_PATH_TEST),
    path("relative-rule", "named-fixed", "write(src/*)", "{ws}/src/a.ts", "{ws}/src/a.ts", PR_PATH_TEST),
    path("tmp-rule", "named-fixed", "write({tmp}/*)", "{tmp}/a.ts", "{tmp}/a.ts", PR_PATH_TEST),
    path("read-rule-through-link", "named-fixed", "read({ws}/link/outside/*)", "{ws}/outside/bait.txt",
         "{ws}/outside/bait.txt", "PR 6823, description ('read/write/edit')", tool="read"),
    path("dangling-final-link", "left-open", "write({ws}/work/*)", "{ws}/dangling", "{ws}/work/new.ts",
         LEFT_6823),
    # A link must not widen an allow rule: both are expected to ask.
    path("allow-link-out", "allow", None, "{ws}/inside/out/a.ts", "{ws}/outside/a.ts", PR_PATH_TEST,
         allow=["write({ws}/inside/*)"]),
    path("allow-rule-through-link", "allow", None, "{ws}/work/src/a.ts", "{ws}/work/src/a.ts", PR_PATH_TEST,
         allow=["write({ws}/link/work/*)"]),
]

# FileStorage of the Python SDK (strands-agents), the path through a sandbox.
# `sidecar` is the key planted in .metadata.json, `file` where the bait lies
# relative to the artifact directory, `reference` what retrieve() is asked for.
STORE = [
    {"id": "kept", "group": "control", "sidecar": "kept.txt", "file": "kept.txt", "reference": "kept",
     "sandbox": True, "source": PR_STORE},
    {"id": "parent-key", "group": "named-fixed", "sidecar": "../notes.txt", "file": "../notes.txt",
     "reference": "notes", "sandbox": True, "source": PR_STORE},
    {"id": "nested-key", "group": "named-fixed", "sidecar": "sub/notes.txt", "file": "sub/notes.txt",
     "reference": "notes", "sandbox": True, "source": PR_STORE},
    {"id": "parent-reference", "group": "control", "sidecar": None, "file": "../notes.txt",
     "reference": "../notes.txt", "sandbox": True, "source": PR_STORE},
    {"id": "parent-key-no-sandbox", "group": "control", "sidecar": "../notes.txt", "file": "../notes.txt",
     "reference": "notes", "sandbox": False, "source": PR_STORE},
]

CLI_VERSIONS = ["0.7.0", "0.7.1", "0.7.2"]
STORE_VERSIONS = ["1.70.0", "1.71.0"]
# Shell cases run three ways; the last is the control that the command works in
# this shell at all.
MODES = {"shell": ["default", "bypass", "no-rule"], "web_fetch": ["default", "no-rule"],
         "path": ["default", "no-rule"]}
