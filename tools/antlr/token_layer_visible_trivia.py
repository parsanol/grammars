#!/usr/bin/env python3
"""Make hidden comment tokens visible in a token-layer deep grammar.

Token-layer grammars (`tokens { ... }` additive lexer, rs#1105) keep
whitespace and comments out of the parser-visible stream with lexer
commands (`-> skip`, `-> channel(...)`).  PARG drops captures on skipped
and non-default-channel tokens, so comment leaves never reach the parse
tree.  This pass rewrites the grammar so comments are parser-visible
captured tokens:

* for each selected token rule, strip `skip`/`channel(...)` commands,
  keep `type(T)`, and wrap the body as `( body ) as T` (T is the emitted
  token type, so mode copies emitting `type(X)` share capture key X);
* add a parser rule `trivia = * ( T1 / T2 / ... )`;
* pad every parser rule with optional `[ trivia ]` at consuming
  boundaries using the same rewrite visible_trivia.py applies to
  `skip = trivia` grammars, so comments are accepted wherever hidden
  tokens were.

Usage:
  python3 tools/antlr/token_layer_visible_trivia.py grammars/X.parg --out FILE
  [--tokens LINE_COMMENT,DM_LINE_COMMENT]

Without --tokens, token rules whose names contain COMMENT are selected.
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import visible_trivia as V  # noqa: E402

_TOK_RULE_RE = re.compile(r"^(\s*)([A-Z_][A-Z0-9_]*) = (.*)$")


def _emitted_type(name, commands):
    for cmd in commands:
        m = re.match(r"type\(([A-Za-z_][A-Za-z0-9_]*)\)$", cmd.strip())
        if m:
            return m.group(1)
    return name


def _canonical_type(name, all_selected, commands):
    """Map a mode-specific copy (DM_LINE_COMMENT) to the token type its
    parser rules expect (LINE_COMMENT) when a selected rule name is a
    suffix and the rule has no explicit type command."""
    for cmd in commands:
        m = re.match(r"type\(([A-Za-z_][A-Za-z0-9_]*)\)$", cmd.strip())
        if m:
            return m.group(1)
    for other in sorted(all_selected, key=len, reverse=True):
        if other != name and name.endswith(other):
            return other
    return name


def add_token_layer_visible_trivia(source, selected=None):
    lines = source.split("\n")
    if not any(l.startswith("  tokens {") for l in lines):
        return source, {"changed": 0}
    out_lines = []
    in_tokens = False
    visible_types = []
    seen_rules = []
    # Discover the selected token rule names first so mode copies can be
    # mapped to their canonical emitted type.
    all_selected = set(selected) if selected is not None else set()
    if selected is None:
        for l in lines:
            m = _TOK_RULE_RE.match(l)
            if m and "COMMENT" in m.group(2):
                all_selected.add(m.group(2))
    for line in lines:
        if line.startswith("  tokens {"):
            in_tokens = True
            out_lines.append(line)
            continue
        if in_tokens:
            m = _TOK_RULE_RE.match(line)
            if m:
                indent, name, rest = m.groups()
                want = (name in selected) if selected is not None else ("COMMENT" in name)
                if want:
                    if " -> " in rest:
                        body, cmd_text = rest.split(" -> ", 1)
                    else:
                        body, cmd_text = rest, ""
                    body = body.strip()
                    cmds = [c.strip() for c in cmd_text.split(",") if c.strip()]
                    emitted = _canonical_type(name, all_selected, cmds)
                    keep = [c for c in cmds
                            if not (c == "skip" or c.startswith("channel("))]
                    if emitted != name and not any(c.startswith("type(") for c in keep):
                        keep.append("type(%s)" % emitted)
                    if not re.search(r" as [A-Za-z_][A-Za-z0-9_]*$", body):
                        body = "( %s ) as %s" % (body, emitted)
                    cmds2 = (" -> " + ", ".join(keep)) if keep else ""
                    line = "%s%s = %s%s" % (indent, name, body, cmds2)
                    seen_rules.append(name)
                    if emitted not in visible_types:
                        visible_types.append(emitted)
            out_lines.append(line)
            if line.startswith("  }") and not line.startswith("    "):
                in_tokens = False
            continue
        out_lines.append(line)
    if not visible_types:
        return source, {"changed": 0}

    lines = "\n".join(out_lines).split("\n")
    gi = next(i for i, l in enumerate(lines) if l.startswith("grammar "))
    trivia_line = "  trivia = * ( %s )" % " / ".join(visible_types)
    lines.insert(gi + 1, trivia_line)

    changed = 0
    out_lines = []
    in_tokens = False
    in_test = False
    for line in lines:
        if line.startswith("  tokens {"):
            in_tokens = True
            out_lines.append(line)
            continue
        if in_tokens:
            out_lines.append(line)
            if line.startswith("  }") and not line.startswith("    "):
                in_tokens = False
            continue
        if V._TEST_BLOCK_RE.match(line):
            in_test = True
            out_lines.append(line)
            continue
        if in_test:
            if line.startswith("  }"):
                in_test = False
            out_lines.append(line)
            continue
        m = V._RULE_RE.match(line)
        if not m or m.group(1):
            out_lines.append(line)
            continue
        name = m.group(2)
        if (name in V._NON_PARSER_NAMES or name.startswith("__")
                or name == "trivia"):
            out_lines.append(line)
            continue
        rest = m.group(3)
        body, capture = V._split_capture(rest.strip())
        suffix = rest[rest.rfind(" as "):] if capture is not None else ""
        try:
            expr = V.parse_expr(body)
        except V.ParseError:
            out_lines.append(line)
            continue
        new_expr = V._pad(expr, True, True, name)
        out_lines.append("  %s = %s%s" % (name, V.render(new_expr), suffix))
        changed += 1
    return "\n".join(out_lines), {
        "changed": 1,
        "changed_rules": changed,
        "visible_members": visible_types,
        "token_rules": seen_rules,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("grammar")
    ap.add_argument("--out")
    ap.add_argument("--tokens", help="comma-separated token rule names")
    args = ap.parse_args()
    text = open(args.grammar).read()
    selected = set(args.tokens.split(",")) if args.tokens else None
    new_text, stats = add_token_layer_visible_trivia(text, selected)
    print("token_layer_visible_trivia: %r" % stats)
    if args.out:
        open(args.out, "w").write(new_text)
    elif stats.get("changed"):
        open(args.grammar, "w").write(new_text)


if __name__ == "__main__":
    main()
