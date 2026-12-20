#!/usr/bin/env python3
"""Grammar-directed test generator for the ANTLR-ported PARG grammars.

Every compiled deep PARG grammar should carry at least one test.  For each
unit that has none (no embedded `test { ... }` accept and no corpus accept
case), this tool:

  1. reads the PARG grammar source and synthesizes candidate inputs by
     bounded derivation from the entry rule (alternatives explored, literal
     and character-class representatives, repetitions at their minimum,
     optionals skipped or taken once, left recursion unrolled through the
     candidate fixpoint);
  2. adds a few tiny hand-written snippets for well-known languages and the
     unit's grammars-v4 `examples/` files (the whole directory, not only the
     <=20 oracle subset);
  3. checks the candidates against the compiled artifact through
     tools/antlr/run_examples.rb (batched, bounded per-item timeout);
  4. writes a deterministic JSON manifest of accepted inputs per unit.

Usage:
  python3 tools/antlr/gen_tests.py --gv4 /tmp/gv4-plain \
      --grammars /tmp/rebake/grammars --artifacts /tmp/rebake/artifacts \
      --corpora /tmp/rebake/corpora --oracle /tmp/antlr-oracle/results.json \
      --manifest /tmp/rebake/gen-tests-manifest.json \
      --report /tmp/rebake/gen-tests-report.json [--only id1,id2,...] \
      [--jobs N]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run_examples.rb")


# ---------------------------------------------------------------------------
# PARG source tokenizer (mirrors lib/parsanol/parg/lexer.rb)
# ---------------------------------------------------------------------------

TOKEN_RE = re.compile(
    r"(?P<newline>\r?\n)"
    r"|(?P<ws>[ \t]+)"
    r"|(?P<doc>\#\#[^\n]*)"
    r"|(?P<comment>\#[^\n]*)"
    r"|(?P<hex>%x[0-9A-Fa-f]{2,6}(?:-[0-9A-Fa-f]{2,6}|(?:\.[0-9A-Fa-f]{2,6})+)?)"
    r"|(?P<category>%p\{[A-Za-z]{1,2}\})"
    r"|(?P<named_class>%c\{[A-Za-z_][A-Za-z0-9_]*\})"
    r"|(?P<shorthand>\\[wWdDsS])"
    r"|(?P<boundary>\\[bB])"
    r"|(?P<istr>%i\"(?:[^\"\\]|\\.)*\")"
    r"|(?P<sstr>%s\"(?:[^\"\\]|\\.)*\")"
    r"|(?P<fold>%i(?!\"))"
    r"|(?P<unfold>%s(?!\"))"
    r"|(?P<str>\"(?:[^\"\\]|\\.)*\")"
    r"|(?P<arrow>->)"
    r"|(?P<num>\d+)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<punct>[=/()\[\]{}*!&:,.<>?-])"
)

TOKEN_NEWLINE = "newline"
TOKEN_STR = "str"
TOKEN_NUM = "num"
TOKEN_IDENT = "ident"
TOKEN_PUNCT = "punct"

_DROPPED = ("ws", "comment", "doc")
_STRIP_PREFIX = ("hex", "istr", "sstr")


class Token:
    __slots__ = ("type", "value")

    def __init__(self, type_, value):
        self.type = type_
        self.value = value

    def __repr__(self):
        return "Token(%s, %r)" % (self.type, self.value)


def tokenize(text):
    toks = []
    pos = 0
    n = len(text)
    while pos < n:
        m = TOKEN_RE.match(text, pos)
        if not m:
            raise PargParseError(
                "unexpected character %r at offset %d" % (text[pos], pos)
            )
        kind = m.lastgroup
        raw = m.group()
        pos = m.end()
        if kind in _DROPPED:
            continue
        value = raw[2:] if kind in _STRIP_PREFIX else raw
        toks.append(Token(kind, value))
    return toks


class PargParseError(Exception):
    pass


class UnsupportedConstruct(Exception):
    pass


# ---------------------------------------------------------------------------
# PARG expression parser (the rule-body subset the converter emits)
# ---------------------------------------------------------------------------

KEYWORDS = frozenset(
    "grammar as alt from_table column ignore_case bindings render derive "
    "preprocess entry table_lookup custom state set switch push pop peek "
    "shift inc dec count skip until atomic capture".split()
)
STATE_KEYWORDS = frozenset(
    "state set push pop peek shift inc dec count copy eq switch alt "
    "until from_table".split()
)

_UNESCAPE = {"n": "\n", "t": "\t", "r": "\r"}


def unquote(raw):
    body = raw[2:] if raw.startswith("%") else raw
    body = body[1:-1]
    return re.sub(r"\\(.)", lambda m: _UNESCAPE.get(m.group(1), m.group(1)),
                  body)


def parse_hex(spec):
    """`%x` payload (leading `%x` already stripped) -> class/seq node."""
    if "-" in spec:
        lo, hi = spec.split("-", 1)
        return ("class", ((int(lo, 16), int(hi, 16)),))
    if "." in spec:
        parts = spec.split(".")
        return ("seq", tuple(
            ("class", ((int(p, 16), int(p, 16)),)) for p in parts))
    o = int(spec, 16)
    return ("class", ((o, o),))


class Grammar:
    def __init__(self, name, rules, entries, atomic, test_accepts,
                 test_rejects, skip_node):
        self.name = name
        self.rules = rules
        self.entries = entries
        self.atomic = atomic
        self.test_accepts = test_accepts
        self.test_rejects = test_rejects
        self.skip_node = skip_node


class PargParser:
    def __init__(self, text):
        self.toks = tokenize(text)
        self.i = 0
        self.brace_depth = 0

    # -- token helpers -----------------------------------------------------
    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def advance(self):
        t = self.peek()
        if t is None:
            raise PargParseError("unexpected end of input")
        self.i += 1
        return t

    def at_punct(self, ch):
        t = self.peek()
        return t is not None and t.type == TOKEN_PUNCT and t.value == ch

    def is_ident(self, name):
        t = self.peek()
        return t is not None and t.type == TOKEN_IDENT and t.value == name

    def accept_punct(self, ch):
        if self.at_punct(ch):
            self.advance()
            return True
        return False

    def expect_punct(self, ch):
        t = self.advance()
        if t.type != TOKEN_PUNCT or t.value != ch:
            raise PargParseError("expected %r, got %s:%r"
                                 % (ch, t.type, t.value))
        return t

    def expect_type(self, typ):
        t = self.advance()
        if t.type != typ:
            raise PargParseError("expected %s, got %s:%r"
                                 % (typ, t.type, t.value))
        return t

    def ident(self):
        return self.expect_type(TOKEN_IDENT).value

    def skip_newlines(self):
        while self.peek() is not None and self.peek().type == TOKEN_NEWLINE:
            self.advance()

    # -- grammar -----------------------------------------------------------
    def parse_grammar(self):
        self.skip_newlines()
        if not self.is_ident("grammar"):
            raise PargParseError("grammar header expected")
        self.advance()
        gname = self.ident()
        if not self.is_ident("version"):
            raise PargParseError("version expected")
        self.advance()
        self.expect_type(TOKEN_STR)
        if self.is_ident("edition"):
            self.advance()
            t = self.peek()
            if t is None or t.type not in ("num", "str"):
                raise PargParseError("edition value expected")
            self.advance()
        self.expect_punct("{")

        rules = {}
        entries = {}
        atomic = set()
        test_accepts = 0
        test_rejects = 0
        skip_node = None

        while True:
            self.skip_newlines()
            t = self.peek()
            if t is None:
                raise PargParseError("unterminated grammar")
            if t.type == TOKEN_PUNCT and t.value == "}":
                self.advance()
                break
            if self.is_ident("test") and self._is_test_section():
                self.advance()
                if self.peek() is not None and self.peek().type == TOKEN_IDENT:
                    self.advance()
                a, r = self._parse_test_block()
                test_accepts += a
                test_rejects += r
                continue
            if self.is_ident("entry"):
                self.advance()
                ename = self.ident()
                self.expect_punct(":")
                rule = self.ident()
                entries[ename] = rule
                continue
            if (self.is_ident("skip") and self.peek(1) is not None
                    and self.peek(1).type == TOKEN_PUNCT
                    and self.peek(1).value == "="):
                self.advance()
                self.advance()
                skip_node = self.parse_choice(False)
                # optional `capture:` suffix on the skip declaration
                if (self.is_ident("capture") and self.peek(1) is not None
                        and self.peek(1).type == TOKEN_PUNCT
                        and self.peek(1).value == ":"):
                    self.advance()
                    self.advance()
                    self.ident()
                continue
            is_atomic = False
            if self.is_ident("atomic"):
                self.advance()
                is_atomic = True
            name = self.ident()
            self.expect_punct("=")
            if self.at_punct("{"):
                self.advance()
                self.brace_depth += 1
                node = self.parse_choice(False)
                self.brace_depth -= 1
                self.expect_punct("}")
            else:
                node = self.parse_choice(False)
            if name in rules:
                raise PargParseError("duplicate rule %r" % name)
            rules[name] = node
            if is_atomic:
                atomic.add(name)
        return Grammar(gname, rules, entries, atomic, test_accepts,
                       test_rejects, skip_node)

    def _is_test_section(self):
        t1 = self.peek(1)
        if t1 is None:
            return False
        if t1.type == TOKEN_PUNCT and t1.value == "{":
            return True
        if t1.type == TOKEN_IDENT:
            t2 = self.peek(2)
            if t2 is not None and t2.type == TOKEN_PUNCT and t2.value == "{":
                return True
        return False

    def _parse_test_block(self):
        self.expect_punct("{")
        depth = 1
        accepts = 0
        rejects = 0
        while depth > 0:
            t = self.advance()
            if t.type == TOKEN_PUNCT and t.value == "{":
                depth += 1
            elif t.type == TOKEN_PUNCT and t.value == "}":
                depth -= 1
            elif depth == 1 and t.type == TOKEN_IDENT:
                if t.value == "accept":
                    accepts += 1
                elif t.value == "reject":
                    rejects += 1
        return accepts, rejects

    # -- expressions -------------------------------------------------------
    def skip_body_ws(self, nested):
        if nested or self.brace_depth > 0:
            while (self.peek() is not None
                   and self.peek().type == TOKEN_NEWLINE):
                self.advance()

    def stop_element(self, nested):
        t = self.peek()
        if t is None:
            return True
        if t.type == TOKEN_NEWLINE:
            return self.brace_depth == 0 and not nested
        if t.type == TOKEN_PUNCT and t.value in ("/", ")", "]", "}"):
            return True
        if t.type == TOKEN_IDENT and t.value == "capture":
            t1 = self.peek(1)
            if (t1 is not None and t1.type == TOKEN_PUNCT
                    and t1.value == ":"):
                return True
        return False

    def parse_choice(self, nested):
        branches = [self.parse_seq(nested)]
        while True:
            self.skip_body_ws(nested)
            if self.at_punct("/"):
                self.advance()
                branches.append(self.parse_seq(nested))
            else:
                break
        return branches[0] if len(branches) == 1 else ("alt", tuple(branches))

    def parse_seq(self, nested):
        self.skip_body_ws(nested)
        items = [self.parse_element(nested)]
        while True:
            self.skip_body_ws(nested)
            if self.stop_element(nested):
                break
            items.append(self.parse_element(nested))
        return items[0] if len(items) == 1 else ("seq", tuple(items))

    def parse_element(self, nested):
        t = self.peek()
        if t is None:
            raise PargParseError("unexpected end of sequence")
        if t.type == TOKEN_NUM:
            self.advance()
            n = int(t.value)
            if self.at_punct("*"):
                self.advance()
                mx = None
                if self.peek() is not None and self.peek().type == TOKEN_NUM:
                    mx = int(self.advance().value)
                lazy = self.accept_punct("?")
                body = self.parse_rep_body(nested)
                return ("rep", body, n, mx, lazy)
            lazy = self.accept_punct("?")
            body = self.parse_rep_body(nested)
            return ("rep", body, n, n, lazy)
        if t.type == TOKEN_PUNCT and t.value == "*":
            self.advance()
            mx = None
            if self.peek() is not None and self.peek().type == TOKEN_NUM:
                mx = int(self.advance().value)
            lazy = self.accept_punct("?")
            body = self.parse_rep_body(nested)
            return ("rep", body, 0, mx, lazy)
        return self.parse_postfixed(nested)

    def parse_rep_body(self, nested):
        sign, behind = self.parse_guard_sign()
        node = self.parse_primary(nested)
        if sign is not None:
            node = ("pred", sign, node, behind)
        return node

    def parse_guard_sign(self):
        t = self.peek()
        if t is not None and t.type == TOKEN_PUNCT and t.value in ("!", "&"):
            self.advance()
            positive = t.value == "&"
            behind = self.accept_punct("<")
            return positive, behind
        return None, False

    def parse_postfixed(self, nested):
        sign, behind = self.parse_guard_sign()
        node = self.parse_primary(nested)
        if sign is not None:
            node = ("pred", sign, node, behind)
        return self.capture_postfix(node)

    def capture_postfix(self, node):
        t = self.peek()
        if t is not None and t.type == TOKEN_IDENT and t.value == "as":
            self.advance()
            name = self.ident()
            return ("cap", name, node)
        return node

    def _state_op_shape(self, kind):
        nxt = self.peek()
        if nxt is None or nxt.type != TOKEN_IDENT:
            return False
        after = self.peek(1)
        if (kind == "eq" and after is not None
                and after.type == TOKEN_PUNCT and after.value == "."):
            after = self.peek(3)
        if after is None or after.type != TOKEN_PUNCT:
            return False
        return after.value == ("=" if kind == "eq" else "->")

    def parse_primary(self, nested):
        t = self.advance()
        if t.type in (TOKEN_STR, "sstr"):
            return ("lit", unquote(t.value), False)
        if t.type == "istr":
            return ("lit", unquote(t.value), True)
        if t.type == "hex":
            return parse_hex(t.value)
        if t.type == "category":
            return ("cat", t.value[3:-1])
        if t.type == "named_class":
            return ("named", t.value[3:-1])
        if t.type == "shorthand":
            return ("short", t.value[1])
        if t.type == "boundary":
            return ("bound", t.value[1] == "b")
        if t.type in ("fold", "unfold"):
            node = self.parse_primary(nested)
            if node[0] == "lit":
                return ("lit", node[1], t.type == "fold")
            return node
        if t.type == TOKEN_PUNCT:
            if t.value == "(":
                node = self.parse_choice(True)
                self.expect_punct(")")
                return node
            if t.value == "[":
                lazy = self.accept_punct("?")
                node = self.parse_choice(True)
                self.expect_punct("]")
                return ("opt", node, lazy)
            raise PargParseError("unexpected %r in expression" % t.value)
        if t.type == TOKEN_IDENT:
            if t.value == "until":
                s = unquote(self.expect_type(TOKEN_STR).value)
                return ("until", s)
            if t.value in ("eq", "copy"):
                # contextual state-op keywords: only the full operator shape
                # is the keyword; a plain rule named `eq` stays a reference
                if self._state_op_shape(t.value):
                    raise UnsupportedConstruct("state op %r" % t.value)
                return ("ref", t.value)
            if t.value in STATE_KEYWORDS:
                raise UnsupportedConstruct("state op %r" % t.value)
            if t.value in KEYWORDS:
                raise UnsupportedConstruct("keyword %r" % t.value)
            return ("ref", t.value)
        raise PargParseError("unexpected token %s:%r" % (t.type, t.value))


def parse_parg(text):
    return PargParser(text).parse_grammar()


# ---------------------------------------------------------------------------
# Grammar-directed candidate synthesis
# ---------------------------------------------------------------------------

PREF_CHARS = ("a", "b", "0", "1", "A", "Z", " ", "_", "\n", "!", "x", "9")

SHORT_REPS = {
    "w": ["a", "0"],
    "W": ["!", " "],
    "d": ["0", "1"],
    "D": ["a", "!"],
    "s": [" ", "\n"],
    "S": ["a", "0"],
}


def _in_ranges(o, ranges):
    for lo, hi in ranges:
        if lo <= o <= hi:
            return True
    return False


def class_reps(ranges):
    out = []
    for ch in PREF_CHARS:
        if _in_ranges(ord(ch), ranges):
            out.append(ch)
            if len(out) >= 2:
                return out
    for lo, hi in ranges:
        for o in range(lo, min(hi, lo + 8) + 1):
            if 0xD800 <= o <= 0xDFFF:
                continue
            if o > 0x10FFFF:
                break
            out.append(chr(o))
            break
        if out:
            break
    return out


def category_reps(code):
    c = code[0] if code else "L"
    return {"L": ["a"], "N": ["0"], "P": ["!"], "Z": [" "],
            "S": ["+"], "M": ["a"], "C": [" "]}.get(c, ["a"])


def named_reps(name):
    n = name.lower()
    if "digit" in n or "decimal" in n or "number" in n:
        return ["0"]
    if "space" in n:
        return [" "]
    if "upper" in n:
        return ["A"]
    if "punct" in n:
        return ["!"]
    if "letter" in n or "alpha" in n or "lower" in n:
        return ["a"]
    return ["a"]


def until_chars(delim):
    out = [""]
    for ch in ("a", "b", "x", "0", " ", "_"):
        if not delim or ch != delim[0]:
            out.append(ch)
            break
    return out


def _order(s):
    # Empty string first (an optional node must keep its skip option),
    # then meaningful (non-blank) candidates before bare whitespace
    # derivations of an optional `[ trivia ]` so those cannot crowd the
    # real language tokens out of the capped candidate lists, then
    # shortest, then lexical.
    if s == "":
        return (0, 0, "")
    return (2 if not s.strip() else 1, len(s), s)


def _dedupe_sort_cap(items, K):
    items.sort(key=_order)
    out = []
    seen = set()
    for s in items:
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= K:
            break
    return out


def _combine(lists, K, L):
    acc = [""]
    for lst in lists:
        if not lst:
            return []
        out = []
        seen = set()
        for a in acc:
            for b in lst:
                s = a + b
                if len(s) <= L and s not in seen:
                    seen.add(s)
                    out.append(s)
        out.sort(key=_order)
        if len(out) > K:
            del out[K:]
        acc = out
        if not acc:
            return []
    return acc


def expand(node, env, K, L):
    """Expand one AST node to <=K candidate strings under env (rule -> list)."""
    kind = node[0]
    if kind == "lit":
        s = node[1]
        return [s] if len(s) <= L else []
    if kind == "class":
        return class_reps(node[1])
    if kind == "cat":
        return category_reps(node[1])
    if kind == "named":
        return named_reps(node[1])
    if kind == "short":
        return list(SHORT_REPS.get(node[1], ["a"]))
    if kind == "bound":
        return ["", " "]
    if kind == "ref":
        return env.get(node[1], [])
    if kind == "seq":
        return _combine([expand(c, env, K, L) for c in node[1]], K, L)
    if kind == "alt":
        out = []
        seen = set()
        for br in node[1]:
            for s in expand(br, env, K, L):
                if s not in seen:
                    seen.add(s)
                    out.append(s)
        return _dedupe_sort_cap(out, K)
    if kind == "opt":
        inner = expand(node[1], env, K, L)
        return _dedupe_sort_cap([""] + inner, K)
    if kind == "rep":
        body, mn, mx, _lazy = node[1], node[2], node[3], node[4]
        child = expand(body, env, K, L)
        if not child:
            return [""] if mn == 0 else []
        counts = []
        if mn == 0:
            counts.append(0)
            counts.append(1)
            if mx is None or mx >= 2:
                counts.append(2)
        else:
            counts.append(mn)
            if mx is None or mx >= mn + 1:
                counts.append(mn + 1)
        out = []
        seen = set()
        for n in counts:
            if mx is not None and n > mx:
                continue
            if n == 0:
                copies = [""]
            else:
                if n > 16:
                    continue
                copies = _combine([child] * n, K, L)
            for s in copies:
                if s not in seen:
                    seen.add(s)
                    out.append(s)
        return _dedupe_sort_cap(out, K)
    if kind == "pred":
        return [""]
    if kind == "cap":
        return expand(node[2], env, K, L)
    if kind == "until":
        return until_chars(node[1])
    return []


def collect_refs(node, out):
    stack = [node]
    while stack:
        n = stack.pop()
        k = n[0]
        if k == "ref":
            out.add(n[1])
        elif k in ("seq", "alt"):
            stack.extend(n[1])
        elif k in ("opt", "rep"):
            stack.append(n[1])
        elif k in ("pred", "cap"):
            stack.append(n[2])


def _sccs(rules):
    """Tarjan SCCs of the rule-reference graph, dependencies first.

    Returns (sccs, refs) where refs[name] is the sorted list of rule names
    the rule references.  Tarjan emits a component after all components it
    depends on, so a plain forward walk is a valid evaluation order.
    """
    refs = {}
    for name, node in rules.items():
        r = set()
        collect_refs(node, r)
        refs[name] = sorted(x for x in r if x in rules)
    index = 0
    indices = {}
    low = {}
    stack = []
    onstack = set()
    sccs = []
    for root in rules:
        if root in indices:
            continue
        indices[root] = low[root] = index
        index += 1
        stack.append(root)
        onstack.add(root)
        work = [(root, iter(refs[root]))]
        while work:
            v, it = work[-1]
            descended = False
            for w in it:
                if w not in indices:
                    indices[w] = low[w] = index
                    index += 1
                    stack.append(w)
                    onstack.add(w)
                    work.append((w, iter(refs[w])))
                    descended = True
                    break
                if w in onstack and indices[w] < low[v]:
                    low[v] = indices[w]
            if descended:
                continue
            work.pop()
            if low[v] == indices[v]:
                comp = []
                while True:
                    w = stack.pop()
                    onstack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                sccs.append(comp)
            if work:
                p = work[-1][0]
                if low[v] < low[p]:
                    low[p] = low[v]
    return sccs, refs


def synthesize(rules, entry, K=24, L=200, max_scc_iters=24,
               cpu_budget=8.0):
    """Candidate strings for the entry rule (shortest first).

    Rules are evaluated in SCC order (dependencies first).  An acyclic
    rule is expanded once from its dependencies' final candidate lists.
    A recursive component (direct left recursion) is iterated to fixpoint:
    a left-recursive alternative composes candidates from the previous
    iteration, unrolling the recursion until the <=K shortest strings
    stabilize.
    """
    sccs, refs = _sccs(rules)
    env = {}
    events = 0
    hit_cap = False
    started = time.process_time()
    for comp in sccs:
        if time.process_time() - started > cpu_budget:
            hit_cap = True
            break
        names = sorted(comp)
        if len(names) == 1 and names[0] not in refs[names[0]]:
            name = names[0]
            env[name] = expand(rules[name], env, K, L)
            events += 1
            continue
        for name in names:
            env[name] = []
        converged = False
        for _ in range(max_scc_iters):
            if time.process_time() - started > cpu_budget:
                hit_cap = True
                break
            changed = False
            for name in names:
                new = expand(rules[name], env, K, L)
                events += 1
                if new != env[name]:
                    env[name] = new
                    changed = True
            if not changed:
                converged = True
                break
        if not converged:
            hit_cap = True
        if hit_cap and time.process_time() - started > cpu_budget:
            break
    return env.get(entry, []), hit_cap, events


def candidate_key(s):
    # non-blank first, then non-empty, then shortest, then lexicographic
    return (not s.strip(), len(s) == 0, len(s), s)


# ---------------------------------------------------------------------------
# Hand-written tiny snippets for well-known languages (fallback only)
# ---------------------------------------------------------------------------

SNIPPETS = {
    "c": [
        "int main(void) { return 0; }",
        "int x;",
    ],
    "python_python2": ["x = 1\n"],
    "python_python2-js": ["x = 1\n"],
    "python_python3": ["x = 1\n"],
    "python_python3_14": ["x = 1\n"],
    "javascript_ecmascript_CSharp": ["var x = 1;"],
    "javascript_ecmascript_CSharpSharwell": ["var x = 1;"],
    "javascript_ecmascript_Go": ["var x = 1;"],
    "javascript_ecmascript_JavaScript": ["var x = 1;"],
    "javascript_ecmascript_Python3": ["var x = 1;"],
    "javascript_ecmascript_TypeScript": ["var x = 1;"],
    "graphql": ["{ a }"],
    "bibtex": ["@article{a, title={x}}"],
    "lisp": ["(a)"],
    "sgf": ["(;FF[4])"],
    "pgn": ["1. e4 *"],
    "cmake": ["project(x)"],
    "fasta": [">x\nACGT\n"],
    "pddl": ["(define (domain d))"],
    "webidl": ["interface A {};"],
    "xpath_xpath20": ["a"],
    "xpath_xpath4": ["a"],
    "vmf": ["a b"],
    "logo_ucb-logo": ["fd 10"],
    "pmmn": ["inc(0);"],
    "restructuredtext": ["Title\n=====\n"],
    "stl": ["solid x endsolid x"],
    "evm-bytecode": ["00"],
    "asm_asm8086": ["nop"],
    "asm_asmRISCV": ["nop"],
    "asm_masm": ["nop"],
    "asm_ptx_ptx-isa-1.0": ["nop;"],
    "asm_ptx_ptx-isa-2.1": ["nop;"],
    "joss": ["1.1 x."],
    "bcl": ["00"],
    "tcpheader": ["\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"],
    "tl": ["⊥"],
    "databank": ["0\n0\n1\n"],
    "stellaris": ["a=b"],
    "cayenne": ["a"],
}


# ---------------------------------------------------------------------------
# Artifact checking through tools/antlr/run_examples.rb
# ---------------------------------------------------------------------------


class BatchRunner:
    def __init__(self, item_timeout, wall_timeout):
        self.item_timeout = item_timeout
        self.wall_timeout = wall_timeout
        self._lock = threading.Lock()
        self._counter = 0

    def _names(self, workdir):
        with self._lock:
            self._counter += 1
            n = self._counter
        return (os.path.join(workdir, "m%d.json" % n),
                os.path.join(workdir, "o%d.json" % n))

    def run(self, artifact, entry, items, workdir):
        """items: list of dicts with id/path. Returns dict id -> status."""
        if not items:
            return {}, None
        mf, of = self._names(workdir)
        with open(mf, "w", encoding="utf-8") as fh:
            json.dump([{"file": it["id"], "path": it["path"]} for it in items],
                      fh)
        env = os.environ.copy()
        env["EXAMPLE_TIMEOUT"] = str(self.item_timeout)
        if os.path.exists(of):
            os.remove(of)
        try:
            r = subprocess.run(
                ["ruby", RUNNER, artifact, entry, mf, of],
                capture_output=True, text=True,
                timeout=self.wall_timeout, env=env)
        except subprocess.TimeoutExpired:
            return {it["id"]: "timeout" for it in items}, "runner wall timeout"
        if r.returncode != 0 or not os.path.exists(of):
            if len(items) == 1:
                err = (r.stderr or r.stdout or "").strip()[-200:]
                return {items[0]["id"]: "error"}, err
            mid = len(items) // 2
            left, err1 = self.run(artifact, entry, items[:mid], workdir)
            right, err2 = self.run(artifact, entry, items[mid:], workdir)
            out = dict(left)
            out.update(right)
            return out, err1 or err2
        try:
            with open(of, encoding="utf-8") as fh:
                res = json.load(fh)
        except (OSError, ValueError) as exc:
            return {it["id"]: "error" for it in items}, str(exc)[:200]
        return {x["file"]: x.get("status", "error") for x in res}, None


# ---------------------------------------------------------------------------
# Example-file harvesting
# ---------------------------------------------------------------------------


def example_dir_for(gv4, oracle, uid):
    info = oracle.get(uid) or {}
    d = info.get("dir")
    if not d:
        alt = uid.replace("_", "/")
        if os.path.isdir(os.path.join(gv4, alt)):
            d = alt
        else:
            return None
    return os.path.join(gv4, d)


def list_example_files(gv4, oracle, uid, max_files=40, max_size=4000):
    root = example_dir_for(gv4, oracle, uid)
    if not root:
        return []
    exdir = os.path.join(root, "examples")
    if not os.path.isdir(exdir):
        return []
    entries = []
    for dirpath, dirnames, filenames in os.walk(exdir):
        dirnames.sort()
        filenames.sort()
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            if size <= 0 or size > max_size:
                continue
            entries.append((size, os.path.relpath(p, root), p))
    entries.sort(key=lambda t: (t[0], t[1]))
    out = []
    for size, rel, p in entries:
        if len(out) >= max_files:
            break
        try:
            with open(p, "rb") as fh:
                data = fh.read()
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "\x00" in text:
            continue
        out.append({"rel": rel, "path": p, "text": text, "size": size})
    return out


# ---------------------------------------------------------------------------
# Per-unit orchestration
# ---------------------------------------------------------------------------


def classify_unit(grammar_path, corpus_path):
    """Return (class, test_accepts, test_rejects, corpus_accepts, corpus_rejects)."""
    text = ""
    try:
        with open(grammar_path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        pass
    test_accepts = test_rejects = 0
    try:
        g = parse_parg(text)
        test_accepts = g.test_accepts
        test_rejects = g.test_rejects
    except Exception:  # noqa: BLE001 - classification fallback
        # textual fallback: look for an `accept "` line inside the test block
        m = re.search(r"\n\s*test(?:\s+\w+)?\s*\{(.*)\n\s*\}", text, re.S)
        if m:
            body = m.group(1)
            test_accepts = len(re.findall(r"^\s*accept\s", body, re.M))
            test_rejects = len(re.findall(r"^\s*reject\s", body, re.M))
    corpus_accepts = corpus_rejects = 0
    try:
        with open(corpus_path, encoding="utf-8") as fh:
            corpus = json.load(fh)
        for c in corpus.get("cases", []):
            if c.get("kind") == "accept":
                corpus_accepts += 1
            elif c.get("kind") == "reject":
                corpus_rejects += 1
    except (OSError, ValueError):
        pass
    has_accept = test_accepts > 0 or corpus_accepts > 0
    has_any = (test_accepts + test_rejects + corpus_accepts
               + corpus_rejects) > 0
    if has_accept:
        cls = "ok"
    elif has_any:
        cls = "reject-only"
    else:
        cls = "no-test"
    return cls, test_accepts, test_rejects, corpus_accepts, corpus_rejects


def process_unit(uid, args):
    """Generate + check candidates for one unit. Returns a report record."""
    gpath = os.path.join(args["grammars"], uid + ".parg")
    apath = os.path.join(args["artifacts"], uid + ".json")
    cpath = os.path.join(args["corpora"], uid, "corpus.json")
    rec = {"id": uid, "status": "no-grammar"}
    if not os.path.isfile(gpath) or not os.path.isfile(apath):
        return rec, None
    try:
        with open(gpath, encoding="utf-8") as fh:
            gtext = fh.read()
        grammar = parse_parg(gtext)
    except (PargParseError, UnsupportedConstruct, OSError) as exc:
        rec["status"] = "parse-error"
        rec["reason"] = str(exc)[:200]
        return rec, None

    try:
        cls, ta, tr, ca, cr = classify_unit(gpath, cpath)
    except Exception:  # noqa: BLE001
        cls, ta, tr, ca, cr = "unknown", 0, 0, 0, 0
    rec["class"] = cls

    # Artifact entry name (all compiled artifacts expose `main`) vs the
    # grammar rule the entry points at (synthesis start rule).
    entry_name = "main" if "main" in grammar.entries else (
        next(iter(grammar.entries), "main"))
    entry = grammar.entries.get(entry_name)
    if entry is None:
        # last-resort: first rule declared
        entry = next(iter(grammar.rules), None)
    if entry is None or entry not in grammar.rules:
        rec["status"] = "no-entry"
        rec["reason"] = "entry rule %r not found" % (entry,)
        return rec, None
    rec["entry"] = entry
    rec["entry_name"] = entry_name

    runner = BatchRunner(args["item_timeout"], args["wall_timeout"])
    workdir = tempfile.mkdtemp(prefix="gentests-%s-" % uid)
    rec["checked"] = 0

    accepted = []  # list of dicts {input, source}
    checked_inputs = set()
    first_error = None

    def _write_candidate(text, tag, idx):
        p = os.path.join(workdir, "%s-%d.txt" % (tag, idx))
        with open(p, "wb") as fh:
            fh.write(text.encode("utf-8"))
        return p

    def check_chunk(items):
        """items: list of (id, path, text, source). Returns True if accept."""
        nonlocal first_error
        if not items:
            return False
        payload = [{"id": it[0], "path": it[1], "text": it[2],
                    "source": it[3]} for it in items]
        statuses, err = runner.run(apath, entry_name, payload, workdir)
        if err and first_error is None:
            first_error = err
        rec["checked"] += len(payload)
        for it in payload:
            st = statuses.get(it["id"])
            if st == "accept" and it["text"] not in checked_inputs:
                checked_inputs.add(it["text"])
                accepted.append({"input": it["text"],
                                 "source": it["source"]})
        return bool(accepted)

    # -- tier 1: grammar-derived candidates ------------------------------
    synth_cands, hit_cap, events = synthesize(
        grammar.rules, entry, K=args["k"], L=args["l"],
        max_scc_iters=args["max_scc_iters"],
        cpu_budget=args["synth_budget"])
    rec["synth_cands"] = len(synth_cands)
    rec["fixpoint_events"] = events
    if hit_cap:
        rec["fixpoint_cap"] = True
    cands = sorted(set(synth_cands), key=candidate_key)

    def synth_items(cands_list, tag_prefix, start_idx):
        out = []
        for j, s in enumerate(cands_list):
            out.append(("%s:%d" % (tag_prefix, start_idx + j),
                        _write_candidate(s, tag_prefix, start_idx + j),
                        s, "synthesis"))
        return out

    # batch 1: shortest few synthesized candidates
    batch1 = synth_items(cands[:min(12, len(cands))], "syn", 0)
    if check_chunk(batch1):
        rec["status"] = "accepted"
    else:
        # -- snippets -----------------------------------------------------
        snip_list = SNIPPETS.get(uid, [])
        snip_items = []
        for j, s in enumerate(snip_list):
            snip_items.append(("snip:%d" % j,
                               _write_candidate(s, "snip", j), s,
                               "snippet"))
        if snip_items and check_chunk(snip_items):
            rec["status"] = "accepted"

    if rec.get("status") != "accepted":
        # rest of tier-1 synthesis candidates
        rest = cands[12:]
        items = synth_items(rest[:max(0, 48 - 12)], "syn", 12)
        if items and check_chunk(items):
            rec["status"] = "accepted"

    if rec.get("status") != "accepted" and not args["no_examples"]:
        examples = list_example_files(
            args["gv4"], args["oracle"], uid,
            max_files=args["examples"])
        ex_items = []
        for j, ex in enumerate(examples):
            ex_items.append(("ex:%d" % j, ex["path"], ex["text"],
                             "example:" + ex["rel"]))
        rec["example_files"] = len(ex_items)
        if ex_items and check_chunk(ex_items[:32]):
            rec["status"] = "accepted"
        if (rec.get("status") != "accepted" and len(ex_items) > 32
                and check_chunk(ex_items[32:64])):
            rec["status"] = "accepted"

    if rec.get("status") != "accepted" and args["deep"]:
        # -- tier 2: deeper synthesis -------------------------------------
        deep_cands, hit_cap2, events2 = synthesize(
            grammar.rules, entry, K=args["k"] * 4, L=max(args["l"], 1200),
            max_scc_iters=args["max_scc_iters"],
            cpu_budget=args["synth_budget"] * 2)
        rec["deep_cands"] = len(deep_cands)
        if hit_cap2:
            rec["deep_cap"] = True
        seen = set(cands)
        extra = sorted((s for s in set(deep_cands) if s not in seen),
                       key=candidate_key)
        rec["deep_extra"] = len(extra)
        # check in chunks of 32
        for off in range(0, min(len(extra), 96), 32):
            chunk = synth_items(extra[off:off + 32], "deep", off)
            if check_chunk(chunk):
                rec["status"] = "accepted"
                break

    # -- results ----------------------------------------------------------
    if accepted:
        accepted.sort(key=lambda a: candidate_key(a["input"]))
        rec["status"] = "accepted"
        rec["accepted"] = accepted[:5]
        rec["shortest_accept"] = accepted[0]["input"]
        rec["shortest_accept_source"] = accepted[0]["source"]
    elif rec.get("status") not in ("accepted",):
        rec["status"] = "no-accept"
        if first_error:
            rec["runner_error"] = first_error

    # cleanup workdir files (only temp files we created)
    try:
        for fn in os.listdir(workdir):
            os.remove(os.path.join(workdir, fn))
        os.rmdir(workdir)
    except OSError:
        pass

    rec["accepted"] = (rec.get("accepted") or [])
    return rec, {
        "id": uid,
        "accepts": [
            {"input": a["input"], "length": len(a["input"]),
             "source": a["source"]}
            for a in rec.get("accepted", [])
        ],
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def load_oracle(path):
    out = {}
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for r in json.load(fh):
                out[r.get("id")] = r
    return out


def all_units(args):
    ids = sorted(
        f[:-5] for f in os.listdir(args.grammars) if f.endswith(".parg"))
    if args.only:
        if args.only.startswith("@"):
            with open(args.only[1:], encoding="utf-8") as fh:
                want = {l.strip() for l in fh if l.strip()}
        else:
            want = {x for x in args.only.split(",") if x}
        ids = [i for i in ids if i in want]
    elif args.select in ("no-test", "reject-only", "needs-accept"):
        picked = []
        for uid in ids:
            cls = classify_unit(
                os.path.join(args.grammars, uid + ".parg"),
                os.path.join(args.corpora, uid, "corpus.json"))[0]
            if args.select == "needs-accept":
                if cls in ("no-test", "reject-only"):
                    picked.append(uid)
            elif cls == args.select:
                picked.append(uid)
        ids = picked
    if args.limit:
        ids = ids[: args.limit]
    return ids


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--gv4", default="/tmp/gv4-plain")
    ap.add_argument("--grammars", required=True)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--corpora", required=True)
    ap.add_argument("--oracle", default=None)
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--only", default=None,
                    help="comma-separated ids, or @file with one id per line")
    ap.add_argument("--select", default="needs-accept",
                    choices=["all", "needs-accept", "no-test", "reject-only"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--item-timeout", type=float, default=45.0)
    ap.add_argument("--wall-timeout", type=float, default=1800.0)
    ap.add_argument("--examples", type=int, default=40,
                    help="max small example files per unit to try")
    ap.add_argument("--no-examples", action="store_true")
    ap.add_argument("--no-deep", dest="deep", action="store_false",
                    default=True)
    ap.add_argument("--k", type=int, default=24)
    ap.add_argument("--l", type=int, default=1000)
    ap.add_argument("--max-scc-iters", type=int, default=24)
    ap.add_argument("--synth-budget", type=float, default=12.0,
                    help="CPU-seconds per synthesis call")
    ap.add_argument("--parse-check", action="store_true",
                    help="parse every grammar source and print stats")
    args = ap.parse_args(argv)

    if args.parse_check:
        bad = 0
        kinds = {}
        for fn in sorted(os.listdir(args.grammars)):
            if not fn.endswith(".parg"):
                continue
            p = os.path.join(args.grammars, fn)
            try:
                with open(p, encoding="utf-8") as fh:
                    g = parse_parg(fh.read())
                if not g.entries:
                    print("NO-ENTRY", fn)
                count_kinds(g.rules, kinds)
            except Exception as exc:  # noqa: BLE001
                bad += 1
                print("PARSE-FAIL", fn, type(exc).__name__, exc)
        print("parse ok, failures:", bad)
        print("rule-node kinds:", dict(sorted(kinds.items())))
        return 0 if bad == 0 else 1

    oracle = load_oracle(args.oracle)
    ids = all_units(args)
    if not ids:
        print("no units selected")
        return 1
    print("units:", len(ids), flush=True)

    cfg = {
        "gv4": args.gv4, "grammars": args.grammars,
        "artifacts": args.artifacts, "corpora": args.corpora,
        "oracle": oracle, "k": args.k, "l": args.l,
        "deep": args.deep, "no_examples": args.no_examples,
        "examples": args.examples, "max_scc_iters": args.max_scc_iters,
        "synth_budget": args.synth_budget,
        "item_timeout": args.item_timeout,
        "wall_timeout": args.wall_timeout,
    }

    records = []
    manifest = {}

    def _emit(rec, man):
        records.append(rec)
        if man is not None:
            manifest[man["id"]] = man["accepts"]
        print("%s %s %s%s" % (
            rec["id"], rec.get("class", "-"), rec["status"],
            (" src=%s" % rec.get("shortest_accept_source", ""))
            if rec.get("shortest_accept_source") else ""), flush=True)
        if args.report:
            with open(args.report, "w", encoding="utf-8") as fh:
                json.dump({"records": records}, fh, indent=1)
        if args.manifest:
            with open(args.manifest, "w", encoding="utf-8") as fh:
                json.dump({"units": manifest}, fh, indent=1)

    if args.jobs <= 1:
        for uid in ids:
            rec, man = _safe_process(uid, cfg)
            _emit(rec, man)
    else:
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        with ctx.Pool(args.jobs) as pool:
            for rec, man in pool.imap_unordered(
                    _pool_worker, [(uid, cfg) for uid in ids]):
                _emit(rec, man)

    accepted = sum(1 for r in records if r["status"] == "accepted")
    print("done: %d/%d accepted" % (accepted, len(records)), flush=True)
    return 0


def _safe_process(uid, cfg):
    try:
        return process_unit(uid, cfg)
    except Exception as exc:  # noqa: BLE001 - one unit must not kill a run
        return ({"id": uid, "status": "error",
                 "reason": "%s: %s" % (type(exc).__name__, exc)}, None)


def _pool_worker(item):
    uid, cfg = item
    return _safe_process(uid, cfg)


def count_kinds(rules, kinds):
    def walk(n):
        kinds[n[0]] = kinds.get(n[0], 0) + 1
        k = n[0]
        if k in ("seq", "alt"):
            for c in n[1]:
                walk(c)
        elif k in ("opt", "rep"):
            walk(n[1])
        elif k in ("pred", "cap"):
            walk(n[2])
    for node in rules.values():
        walk(node)


if __name__ == "__main__":
    sys.exit(main())
