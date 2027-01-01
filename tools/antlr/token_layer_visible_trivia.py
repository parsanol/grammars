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

_TOK_RULE_RE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_]*) = (.*)$")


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


def add_token_layer_visible_trivia(source, selected=None, no_head_pad=None):
    no_head_pad = set(no_head_pad or ())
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
            if m and "comment" in m.group(2).lower():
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
                want = (name in selected) if selected is not None else ("comment" in name.lower())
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
    trivia_line = "  trivia = 1* ( %s )" % " / ".join(visible_types)
    lines.insert(gi + 1, trivia_line)

    # A rule that is not left-recursive is padded at its own head, so its
    # first consumed token already absorbs leading comments; adding another
    # `[ trivia ]` before a reference to it would put two nullable optionals
    # back to back, which the token-layer parser mis-handles (kotlin
    # `factory().size`). Track which rules absorb leading trivia and skip
    # the redundant call-site padding.
    parsed_rules = {}
    in_tokens = False
    in_test = False
    for line in lines:
        if line.startswith("  tokens {"):
            in_tokens = True
            continue
        if in_tokens:
            if line.startswith("  }") and not line.startswith("    "):
                in_tokens = False
            continue
        m = V._RULE_RE.match(line)
        if not m or m.group(1):
            continue
        name = m.group(2)
        if (name in V._NON_PARSER_NAMES or name.startswith("__")
                or name == "trivia"):
            continue
        rest = m.group(3)
        body, capture = V._split_capture(rest.strip())
        try:
            expr = V.parse_expr(body)
        except V.ParseError:
            continue
        parsed_rules[name] = (expr, capture, rest)

    lead_absorb = set()
    for name, (expr, capture, rest) in parsed_rules.items():
        if not V._leftmost_ref(expr, name):
            lead_absorb.add(name)

    def pad(node, lead, head, rule_name):
        k = node[0]
        if V._is_trivia_opt(node):
            return node
        if k in ("not", "pos"):
            return node
        if k in ("ref", "range", "lit"):
            if lead and not (head and k == "ref" and node[1] == rule_name):
                if k == "ref" and node[1] in lead_absorb:
                    return node
                return ("seq", [V.T, node])
            return node
        if k == "group":
            return ("group", pad(node[1], lead, head, rule_name))
        if k == "opt":
            return ("opt", pad(node[1], lead, head, rule_name))
        if k == "named":
            return ("named", node[1], pad(node[2], lead, head, rule_name))
        if k == "rep":
            return ("rep", node[1], pad(node[2], True, False, rule_name))
        if k == "alt":
            return ("alt", [pad(b, lead, head, rule_name) for b in node[1]])
        if k == "seq":
            items = node[1]
            out = []
            prev_was_trivia = False
            for i, item in enumerate(items):
                if V._is_trivia_opt(item):
                    out.append(item)
                    prev_was_trivia = True
                    continue
                lead_i = (lead if i == 0 else True) and not prev_was_trivia
                head_i = head if i == 0 else False
                out.append(pad(item, lead_i, head_i, rule_name))
                prev_was_trivia = False
            return ("seq", out)
        return node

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
        new_expr = pad(expr, True, True, name)
        rendered = V.render(new_expr)
        if name in no_head_pad:
            rendered = rendered.replace("[ trivia ] ", "", 1)
        out_lines.append("  %s = %s%s" % (name, rendered, suffix))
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
    ap.add_argument("--no-head-pad",
                    help="comma-separated parser rules whose first [ trivia ] "
                         "is removed (workaround for token-layer head padding)")
    args = ap.parse_args()
    text = open(args.grammar).read()
    selected = set(args.tokens.split(",")) if args.tokens else None
    no_head = set(args.no_head_pad.split(",")) if args.no_head_pad else None
    new_text, stats = add_token_layer_visible_trivia(text, selected, no_head)
    print("token_layer_visible_trivia: %r" % stats)
    if args.out:
        open(args.out, "w").write(new_text)
    elif stats.get("changed"):
        open(args.grammar, "w").write(new_text)


if __name__ == "__main__":
    main()
