#!/usr/bin/env python3
"""Add the Semalume parser-rule captures (`--captures semalume-cst`) to a
grammar that already carries the semalume token captures, without
re-running the whole converter.

The converter's `semalume-cst` profile wraps every parser rule body in
`( body ) as <rule>` (a left-recursive rule wraps each non-recursive
alternative instead).  A grammar whose committed source is an older
converter generation can gain the same parser-rule captures in place: the
parse language is unchanged (a `Named` wrapper adds a capture node, not a
match), so the acceptance and corpora stay valid while Semalume path
selectors can address declarations (`path "**.messageDef.**"`).

Usage:
  python3 tools/antlr/cst_captures.py grammars/<unit>.parg [--out FILE]
  (default: rewrite the file in place; prints the capture counts)
"""
import argparse
import re
import sys

RULE_RE = re.compile(r"^  ([a-z_][A-Za-z0-9_]*) = (.*)$")
# Rules that are not parser rules: `trivia` is the skip rule and `skip` is
# the skip declaration (it must stay a bare rule reference).  The emitter's
# own `__antlr_*` rules (the token-layer entry wrapper) are not parser rules.
SKIP_RULES = {"trivia", "skip"}


def split_top_level(text, sep=" / "):
    """Split `text` at top-level occurrences of `sep` (outside () [] and
    outside double-quoted string literals)."""
    parts = []
    depth = 0
    in_str = False
    esc = False
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif depth == 0 and text.startswith(sep, i):
            parts.append(text[start:i])
            i += len(sep)
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return parts


def is_left_recursive(rule, branches):
    """True when a top-level alternative starts with a bare ref to `rule`."""
    ref = re.compile(r"^%s(?![A-Za-z0-9_])" % re.escape(rule))
    return any(ref.match(branch.strip()) for branch in branches)


def add_captures(source):
    """Return (new_source, stats) with the parser-rule captures added."""
    lines = source.split("\n")
    out = []
    captured = 0
    lr_rules = 0
    changed_header = False
    for line in lines:
        if (not changed_header
                and line.startswith("# Capture profile: semalume (")
                and "parser rule captures" not in line):
            line = ("# Capture profile: semalume-cst (lexer token captures "
                    "+ parser rule captures; parser literals -> token rules).")
            changed_header = True
            out.append(line)
            continue
        m = RULE_RE.match(line)
        if not m:
            out.append(line)
            continue
        name, body = m.group(1), m.group(2)
        if name in SKIP_RULES or name.startswith("__"):
            out.append(line)
            continue
        if body.rstrip().endswith("as %s" % name) and \
                body.rstrip().endswith(") as %s" % name):
            # already carries the parser-rule capture (re-run)
            out.append(line)
            continue
        branches = split_top_level(body)
        if is_left_recursive(name, branches):
            lr_rules += 1
            ref = re.compile(r"^%s(?![A-Za-z0-9_])" % re.escape(name))
            wrapped = []
            for branch in branches:
                stripped = branch.strip()
                if ref.match(stripped) or stripped.endswith(") as %s" % name):
                    wrapped.append(stripped)
                else:
                    wrapped.append("( %s ) as %s" % (stripped, name))
            out_line = "  %s = %s" % (name, " / ".join(wrapped))
            if out_line == line or " / ".join(wrapped) == body:
                out.append(line)
                continue
            out.append(out_line)
            captured += 1
        else:
            out.append("  %s = ( %s ) as %s" % (name, body, name))
            captured += 1
    stats = {"captured": captured, "left_recursive": lr_rules}
    return "\n".join(out), stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("grammar")
    ap.add_argument("--out", default=None,
                    help="output path (default: rewrite the grammar in place)")
    args = ap.parse_args()
    src = open(args.grammar, encoding="utf-8").read()
    new, stats = add_captures(src)
    out = args.out or args.grammar
    open(out, "w", encoding="utf-8").write(new)
    print("%s: %d parser rules captured (%d left-recursive), %d -> %d lines"
          % (args.grammar, stats["captured"], stats["left_recursive"],
             len(src.splitlines()), len(new.splitlines())))


if __name__ == "__main__":
    sys.exit(main())
