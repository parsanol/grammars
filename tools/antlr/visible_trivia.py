#!/usr/bin/env python3
"""Make hidden-channel comments/punctuation visible in a generated deep grammar.

The ANTLR converter lowers `-> skip` / `-> channel(HIDDEN)` lexer rules into
`skip = trivia` with `trivia = 1*( WS / LINE_COMMENT / ... )`.  PARG's skip
wrapper consumes trivia capture-free (`Atom::Trivia`), so comments (and other
hidden-channel tokens the Semalume tokenizer contract expects, e.g. GraphQL
commas) never appear in the parse tree; Semalume reports unparsed gaps and
formatting refuses documents that carry comments.

This pass rewrites a generated grammar so the hidden tokens are matched by
explicit `[ trivia ]` references instead of the engine's skip wrapper:

* the `skip = trivia` declaration is removed;
* the `trivia` rule keeps its language but whitespace-only members are
  replaced by uncaptured raw copies (`__trivia_ws_<NAME>`), while every
  non-whitespace member stays captured (wrapped as `( ( MEMBER ) as MEMBER )`
  when the member rule itself has no `as` capture);
* every consuming boundary in every parser rule gets an optional
  `[ trivia ]` prefix (the same placement the engine's skip injection used,
  including repetition bodies, alternatives, optionals and groups), so
  whitespace/comments can appear wherever ANTLR allowed hidden tokens and
  comments are captured as token leaves.

The pass is textual and idempotent: a grammar without `skip = trivia` is
returned unchanged.

Usage:
  python3 tools/antlr/visible_trivia.py grammars/<unit>.parg [--out FILE]
"""

import argparse
import re
import sys

# ---------------------------------------------------------------------------
# PARG expression parser (the subset the ANTLR converter emits in parser
# rules: sequences, ` / ` alternations, `( ... )` groups, `[ ... ]`
# optionals, `*`/`1*`/`*?`/`1*?` repetitions, `!`/`&` lookaheads, refs,
# `%x`/`%p` character classes and string literals).
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<rep>\d+\*\??|\*\??)
  | (?P<not>!)
  | (?P<pos>&)
  | (?P<lparen>\()
  | (?P<rparen>\))
  | (?P<optopen>\[)
  | (?P<optclose>\])
  | (?P<alt>/)
  | (?P<range>(?:%i)?%(?:x[0-9A-Fa-f]+(?:-[0-9A-Fa-f]+)?
                  |u[0-9A-Fa-f]+(?:-[0-9A-Fa-f]+)?
                  |[pc]\{[^}]*\}))
  | (?P<str>(?:%[is])?(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'))
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<other>.)
""", re.X)

_ITEM_KINDS = {"ident", "range", "str", "lparen", "optopen", "not", "pos", "rep"}


class ParseError(ValueError):
    pass


def _tokenize(text):
    out = []
    pos = 0
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise ParseError("cannot tokenize at %d: %r" % (pos, text[pos:pos + 20]))
        kind = m.lastgroup
        pos = m.end()
        if kind == "ws":
            continue
        if kind == "other":
            raise ParseError("unexpected character %r in %r" % (m.group(), text[:80]))
        out.append((kind, m.group()))
    return out


class _Parser:
    def __init__(self, tokens, text):
        self.toks = tokens
        self.i = 0
        self.text = text

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        e = self.parse_alt()
        if self.i != len(self.toks):
            raise ParseError("trailing tokens in %r" % self.text[:120])
        return e

    def parse_alt(self):
        branches = [self.parse_seq()]
        while self.peek()[0] == "alt":
            self.take()
            branches.append(self.parse_seq())
        return branches[0] if len(branches) == 1 else ("alt", branches)

    def parse_seq(self):
        items = []
        while self.peek()[0] in _ITEM_KINDS:
            items.append(self.parse_item())
        if not items:
            raise ParseError("empty sequence in %r" % self.text[:120])
        return items[0] if len(items) == 1 else ("seq", items)

    def parse_item(self):
        kind, text = self.peek()
        if kind == "rep":
            self.take()
            node = ("rep", text, self.parse_atom())
        elif kind == "not":
            self.take()
            node = ("not", self.parse_atom())
        elif kind == "pos":
            self.take()
            node = ("pos", self.parse_atom())
        else:
            node = self.parse_atom()
        return self.parse_postfix(node)

    def parse_postfix(self, node):
        while self.peek() == ("ident", "as"):
            self.take()
            kind, name = self.take()
            if kind != "ident":
                raise ParseError("expected capture name after 'as' in %r"
                                 % self.text[:120])
            node = ("named", name, node)
        return node

    def parse_atom(self):
        kind, text = self.take()
        if kind == "lparen":
            inner = self.parse_alt()
            if self.take()[0] != "rparen":
                raise ParseError("unclosed '(' in %r" % self.text[:120])
            return ("group", inner)
        if kind == "optopen":
            inner = self.parse_alt()
            if self.take()[0] != "optclose":
                raise ParseError("unclosed '[' in %r" % self.text[:120])
            return ("opt", inner)
        if kind == "ident":
            return ("ref", text)
        if kind == "range":
            return ("range", text)
        if kind == "str":
            return ("lit", text)
        raise ParseError("unexpected token %r in %r" % (text, self.text[:120]))


def parse_expr(text):
    text = text.strip()
    return _Parser(_tokenize(text), text).parse()


def _operand(node):
    if node[0] == "group":
        return render(node)
    return "( %s )" % render(node)


def render(node):
    k = node[0]
    if k == "alt":
        return " / ".join(render(x) for x in node[1])
    if k == "seq":
        return " ".join(render(x) for x in node[1])
    if k == "group":
        return "( %s )" % render(node[1])
    if k == "opt":
        inner = node[1]
        if inner[0] in ("ref", "range", "lit", "group"):
            return "[ %s ]" % render(inner)
        return "[ %s ]" % _operand(inner)
    if k == "rep":
        return "%s %s" % (node[1], _operand(node[2]))
    if k == "not":
        return "!" + _operand(node[1])
    if k == "pos":
        return "&" + _operand(node[1])
    if k == "named":
        inner = node[2]
        if inner[0] == "group":
            return "%s as %s" % (render(inner), node[1])
        return "( %s ) as %s" % (render(inner), node[1])
    if k in ("ref", "range", "lit"):
        return node[1]
    raise ValueError("unknown node %r" % (node,))


# ---------------------------------------------------------------------------
# Trivia analysis
# ---------------------------------------------------------------------------

_WS_LITERAL_CHARS = set(" \t\r\n\v\f")


def _range_codepoints(text):
    """Codepoint interval for a PARG class token, or None if not a simple
    codepoint range (e.g. `%p{Zs}` is handled explicitly)."""
    if text == "%p{Zs}":
        # Unicode space separators: all whitespace.
        return (0x20, 0x20), True
    if text.startswith("%p{") or text.startswith("%c{"):
        return None, False
    if text.startswith("%i"):
        text = text[2:]
    m = re.match(r"^%(?:x|u)([0-9A-Fa-f]+)(?:-([0-9A-Fa-f]+))?$", text)
    if not m:
        return None, False
    lo = int(m.group(1), 16)
    hi = int(m.group(2), 16) if m.group(2) else lo
    return (lo, hi), True


def _literal_codepoints(text):
    if text.startswith("%i") or text.startswith("%s"):
        text = text[2:]
    body = text[1:-1]
    out = []
    i = 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            mapping = {"t": "\t", "n": "\n", "r": "\r", "f": "\f",
                       "v": "\v", "0": "\0", "\\": "\\", '"': '"', "'": "'"}
            if nxt in mapping:
                out.append(ord(mapping[nxt]))
                i += 2
                continue
            if nxt == "x" and i + 3 < len(body):
                out.append(int(body[i + 2:i + 4], 16))
                i += 4
                continue
            if nxt == "u":
                if i + 2 < len(body) and body[i + 2] == "{":
                    end = body.index("}", i + 3)
                    out.append(int(body[i + 3:end], 16))
                    i = end + 1
                    continue
                out.append(int(body[i + 2:i + 6], 16))
                i += 6
                continue
            out.append(ord(nxt))
            i += 2
            continue
        out.append(ord(c))
        i += 1
    return out


def _is_ws_cp(cp):
    return cp in (0x00, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0xA0, 0x1680) or \
        0x2000 <= cp <= 0x200A or cp in (0x2028, 0x2029, 0x202F, 0x205F, 0x3000)


def _expr_whitespace_only(node, defs, seen):
    k = node[0]
    if k == "ref":
        name = node[1]
        if name in seen or name not in defs:
            return False
        return _expr_whitespace_only(defs[name]["expr"], defs, seen | {name})
    if k == "range":
        iv, ok = _range_codepoints(node[1])
        if not ok or iv is None:
            return False
        lo, hi = iv
        # Only the explicit `%p{Zs}` special case may be a wide range.
        if hi - lo > 0x10 and node[1] != "%p{Zs}":
            # check sampled/every codepoint for modest ranges
            return all(_is_ws_cp(cp) for cp in range(lo, hi + 1))
        return all(_is_ws_cp(cp) for cp in range(lo, hi + 1))
    if k == "lit":
        return all(_is_ws_cp(cp) for cp in _literal_codepoints(node[1]))
    if k in ("seq", "alt"):
        return all(_expr_whitespace_only(x, defs, seen) for x in node[1])
    if k in ("group", "opt", "rep"):
        return _expr_whitespace_only(node[-1], defs, seen)
    # lookaheads do not consume; treat as non-whitespace
    return False


def _collect_refs(node, out):
    k = node[0]
    if k == "ref":
        out.append(node[1])
    elif k in ("seq", "alt"):
        for x in node[1]:
            _collect_refs(x, out)
    elif k in ("group", "opt"):
        _collect_refs(node[1], out)
    elif k == "rep":
        _collect_refs(node[2], out)
    elif k == "named":
        _collect_refs(node[2], out)
    elif k in ("not", "pos"):
        _collect_refs(node[1], out)
    return out


def _is_pure_refs(node):
    k = node[0]
    if k == "ref":
        return True
    if k in ("seq", "alt"):
        return all(_is_pure_refs(x) for x in node[1])
    if k in ("group", "named"):
        return _is_pure_refs(node[-1])
    return False


def _dedup(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


# ---------------------------------------------------------------------------
# Grammar rewriting
# ---------------------------------------------------------------------------

_RULE_RE = re.compile(r"^  (atomic\s+)?([A-Za-z_][A-Za-z0-9_]*) = (.*)$")
_TEST_BLOCK_RE = re.compile(r"^  test(\s+[A-Za-z_][A-Za-z0-9_]*)?\s*\{$")
_CAPTURE_SUFFIX_RE = re.compile(r"^(.*?)\s+as\s+([A-Za-z_][A-Za-z0-9_]*)$", re.S)

_NON_PARSER_NAMES = {"skip", "entry", "test", "state", "tokens", "glue"}


def _split_capture(rest):
    m = _CAPTURE_SUFFIX_RE.match(rest)
    if m:
        return m.group(1), m.group(2)
    return rest, None


def _collect_defs(lines):
    defs = {}
    in_test = False
    depth = 0
    in_tokens = False
    for idx, line in enumerate(lines):
        if _TEST_BLOCK_RE.match(line):
            in_test = True
            continue
        if in_test:
            if line.startswith("  }"):
                in_test = False
            continue
        if line.startswith("  tokens {"):
            in_tokens = True
            continue
        if in_tokens:
            if line.startswith("  }"):
                in_tokens = False
            continue
        m = _RULE_RE.match(line)
        if not m:
            continue
        is_atomic = bool(m.group(1))
        name = m.group(2)
        if name in _NON_PARSER_NAMES:
            continue
        rest = m.group(3).strip()
        body, capture = _split_capture(rest)
        try:
            expr = parse_expr(body)
        except ParseError:
            expr = None
        if name in defs and not is_atomic:
            continue
        defs[name] = {
            "line": idx,
            "atomic": is_atomic,
            "rest": rest,
            "body": body,
            "capture": capture,
            "expr": expr,
            "raw": line,
        }
    return defs


def _classify_member(name, defs, stack=()):
    """Return ('ws', [leaf names]) / ('visible', [leaf names]).

    Pure-reference aliases that mix whitespace and visible members are
    flattened to their leaves (the skip split needs the whitespace part
    separated); aliases of one kind stay as the single member so its own
    capture survives."""
    if name not in defs:
        return ("visible", [name])
    d = defs[name]
    expr = d["expr"]
    if expr is None:
        return ("visible", [name])
    if _is_pure_refs(expr) and name not in stack:
        refs = _dedup(_collect_refs(expr, []))
        if refs:
            parts = [_classify_member(r, defs, stack + (name,)) for r in refs]
            kinds = {p[0] for p in parts}
            if len(kinds) == 1:
                return (parts[0][0], [name])
            # mixed alias: the whitespace side must be separated from the
            # visible side, so expand to the leaves.
            out = []
            for p in parts:
                out.extend(p[1])
            return ("mixed", _dedup(out))
    ws = _expr_whitespace_only(expr, defs, frozenset(stack) | {name})
    return ("ws" if ws else "visible", [name])


def _resolve_trivia_members(names, defs):
    """Expand mixed aliases and return (ws_members, visible_members) in order."""
    ws, visible = [], []
    for name in names:
        kind, leaves = _classify_member(name, defs)
        if kind == "ws":
            for l in leaves:
                if l not in ws:
                    ws.append(l)
        elif kind == "visible":
            for l in leaves:
                if l not in visible:
                    visible.append(l)
        else:  # mixed
            for l in leaves:
                k2, leaves2 = _classify_member(l, defs)
                target = ws if k2 == "ws" else visible
                for l2 in leaves2:
                    if l2 not in target:
                        target.append(l2)
    return ws, visible


def _raw_body(name, defs, ws_set, out_helpers):
    """Build (and register) the uncaptured raw copy of a whitespace rule."""
    raw_name = "__trivia_ws_" + name
    if raw_name in out_helpers:
        return raw_name
    d = defs[name]
    expr = d["expr"]
    if expr is None:
        raise ParseError("cannot parse whitespace rule body: %s" % d["body"])

    def subst(node):
        k = node[0]
        if k == "ref":
            if node[1] in ws_set:
                return ("ref", _raw_body(node[1], defs, ws_set, out_helpers))
            return node
        if k in ("seq", "alt"):
            return (k, [subst(x) for x in node[1]])
        if k in ("group", "opt"):
            return (k, subst(node[1]))
        if k == "named":
            return ("named", node[1], subst(node[2]))
        if k == "rep":
            return ("rep", node[1], subst(node[2]))
        if k in ("not", "pos"):
            return (k, subst(node[1]))
        return node

    body = render(subst(expr))
    out_helpers[raw_name] = "  atomic %s = %s" % (raw_name, body)
    return raw_name


def _leftmost_ref(node, name):
    k = node[0]
    if k == "ref":
        return node[1] == name
    if k in ("group", "opt"):
        return _leftmost_ref(node[1], name)
    if k == "seq":
        return bool(node[1]) and _leftmost_ref(node[1][0], name)
    if k == "alt":
        return any(_leftmost_ref(b, name) for b in node[1])
    if k == "rep":
        return _leftmost_ref(node[2], name)
    if k == "named":
        return _leftmost_ref(node[2], name)
    return False


T = ("opt", ("ref", "trivia"))


def _is_trivia_opt(node):
    return node == T


def _pad(node, lead, head, rule_name):
    k = node[0]
    if _is_trivia_opt(node):
        return node
    if k in ("not", "pos"):
        # lookahead contract: the raw next character, no trivia padding
        return node
    if k in ("ref", "range", "lit"):
        if lead and not (head and k == "ref" and node[1] == rule_name):
            return ("seq", [T, node])
        return node
    if k == "group":
        return ("group", _pad(node[1], lead, head, rule_name))
    if k == "opt":
        return ("opt", _pad(node[1], lead, head, rule_name))
    if k == "named":
        return ("named", node[1], _pad(node[2], lead, head, rule_name))
    if k == "rep":
        # every iteration begins at a hidden-token boundary
        return ("rep", node[1], _pad(node[2], True, False, rule_name))
    if k == "alt":
        return ("alt", [_pad(b, lead, head, rule_name) for b in node[1]])
    if k == "seq":
        items = node[1]
        out = []
        prev_was_trivia = False
        for i, item in enumerate(items):
            if _is_trivia_opt(item):
                out.append(item)
                prev_was_trivia = True
                continue
            lead_i = (lead if i == 0 else True) and not prev_was_trivia
            head_i = head if i == 0 else False
            out.append(_pad(item, lead_i, head_i, rule_name))
            prev_was_trivia = False
        return ("seq", out)
    return node


def add_visible_trivia(source):
    """Rewrite one generated grammar; returns (new_text, stats)."""
    lines = source.split("\n")
    skip_idx = None
    trivia_idx = None
    for i, line in enumerate(lines):
        if line == "  skip = trivia":
            skip_idx = i
        elif line.startswith("  trivia = "):
            trivia_idx = i
    if skip_idx is None:
        # Already transformed (or never used hidden trivia): untouched, so a
        # second pass is a no-op.
        return source, {"changed": 0}
    if trivia_idx is None:
        raise ParseError("skip = trivia without a trivia rule")

    defs = _collect_defs(lines)
    trivia_def = defs.get("trivia")
    if trivia_def is None or trivia_def["expr"] is None:
        raise ParseError("cannot parse trivia rule")
    member_names = _dedup(_collect_refs(trivia_def["expr"], []))
    ws_members, visible_members = _resolve_trivia_members(member_names, defs)
    ws_set = set(ws_members)

    helpers = {}
    raw_names = [_raw_body(n, defs, ws_set, helpers) for n in ws_members]

    parts = []
    for raw in raw_names:
        parts.append(raw)
    for v in visible_members:
        if v.startswith("__"):
            # internal helper rule: hidden, uncaptured, and never padded
            parts.append(v)
            continue
        d = defs.get(v)
        if d is not None and d["capture"] is not None:
            parts.append(v)
        else:
            # the member rule has no capture of its own: wrap it so its
            # hidden tokens appear as leaves under the member's name
            n = v
            parts.append("( ( %s ) as %s )" % (n, n))
    trivia_line = "  trivia = 1*( %s )" % " / ".join(parts)

    # rewrite parser rules
    changed_rules = 0
    out_lines = []
    in_test = False
    in_tokens = False
    for idx, line in enumerate(lines):
        if idx == skip_idx:
            continue
        if idx == trivia_idx:
            for hline in helpers.values():
                out_lines.append(hline)
            out_lines.append(trivia_line)
            continue
        if _TEST_BLOCK_RE.match(line):
            in_test = True
            out_lines.append(line)
            continue
        if in_test:
            if line.startswith("  }"):
                in_test = False
            out_lines.append(line)
            continue
        if line.startswith("  tokens {"):
            in_tokens = True
            out_lines.append(line)
            continue
        if in_tokens:
            if line.startswith("  }"):
                in_tokens = False
            out_lines.append(line)
            continue
        m = _RULE_RE.match(line)
        if not m:
            out_lines.append(line)
            continue
        if m.group(1):  # atomic token rule
            out_lines.append(line)
            continue
        name = m.group(2)
        if name in _NON_PARSER_NAMES or name.startswith("__"):
            out_lines.append(line)
            continue
        rest = m.group(3)
        body, capture = _split_capture(rest.strip())
        if capture is not None:
            suffix = rest[rest.rfind(" as "):]
        else:
            suffix = ""
        try:
            expr = parse_expr(body)
        except ParseError:
            out_lines.append(line)
            continue
        new_expr = _pad(expr, True, True, name)
        out_lines.append("  %s = %s%s" % (name, render(new_expr), suffix))
        changed_rules += 1

    final = out_lines
    stats = {
        "changed": 1,
        "changed_rules": changed_rules,
        "ws_members": ws_members,
        "visible_members": visible_members,
        "helpers": len(helpers),
    }
    return "\n".join(final), stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("grammar")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    src = open(args.grammar, encoding="utf-8").read()
    new, stats = add_visible_trivia(src)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(new)
    else:
        sys.stdout.write(new)
    print("visible_trivia: %s" % stats, file=sys.stderr)


if __name__ == "__main__":
    main()
