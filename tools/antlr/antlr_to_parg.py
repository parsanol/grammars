#!/usr/bin/env python3
"""ANTLR4 (.g4) -> PARG deep grammar converter.

Reads ANTLR4 grammar files through the ANTLR4 meta-grammar
(tools/antlr/meta/ANTLRv4Parser.g4, generated Python target) and emits a
PARG grammar source with the same rule structure:

  * parser rules -> PARG rules (literals, rule refs, groups, quantifiers)
  * lexer token rules -> `atomic` PARG token rules (skip injection off
    inside the token body so a token matches contiguously)
  * lexer rules with `-> skip` / `-> channel(HIDDEN)` -> the PARG
    `skip = trivia` declaration
  * character sets -> %x range alternations
  * direct left recursion passes through (PARG rewrites it with the
    ANTLR 4 model)

Unsupported / approximated constructs are recorded in the report, never
silently dropped: semantic predicates, embedded actions, lexer modes,
element options, `more`/`type()`/`mode()` commands, token-level `~`
sets (approximated as a negative lookahead on every excluded element
before any char), rule arguments.

Fidelity lowerings beyond the structural mapping (each recorded per unit
in the report where a feature remains dropped):

  * the entry rule is wrapped with a trailing any-star: ANTLR's
    start-rule call does not require EOF (trailing tokens after the
    first parser rule are ignored), while PARG's entry parse consumes
    the whole input
  * Unicode charset properties PARG cannot name (Grapheme_Cluster_Break,
    Emoji presentation, Emoji, Extended_Pictographic) are baked as exact
    code-point range tables (`unicode_grapheme_props.py`)
  * mode-scoped single-character token rules get same-mode precedence
    guards (ANTLR longest match + declaration order) so a mode catch-all
    does not consume input another rule of the mode wins

Capture profiles (`--captures`, default `none` keeps the classic output):

  * `semalume` -- the Semalume/CST capture profile:
      - every non-fragment lexer token rule body is wrapped in
        `( ... ) as <RULE_NAME>` so `Semalume::PargSource.capture_names`
        lists every token (fragments/helpers stay uncaptured: PARG's
        `captured_reachable?` leaves them unwrapped);
      - every parser-rule string literal is replaced by a reference to a
        lexer token rule whose whole body is that literal (exact match,
        case-folded when the grammar declares `caseInsensitive`), or to a
        synthetic `atomic` token rule created for the literal
        (`keyword_true`, `lbrace`, `colon`, ...) when no token rule
        matches -- so keywords, operators and punctuation are captured;
      - the file opts out of the duplicate-captures lint (a token rule
        referenced twice in one sequence is ordinary structure, its
        explicit capture merges right-biased, exactly as the hand-written
        flavor grammars do);
      - literals still feed the alternation normalizer through their
        token rules, so literal prefix/shadow ordering is unchanged.
  * `semalume-cst` -- `semalume` plus explicit captures on every parser
    rule (`( body ) as <rule_name>`) for path selectors. Left-recursive
    rules cannot be wrapped whole (PARG rejects a capture around the
    recursive alternative), so their non-recursive alternatives are
    captured instead.
  * `--token-layer` with `semalume` -- the token captures ride inside
    the `tokens { ... }` rule bodies (`NAME = ( body ) as NAME`); the
    engine evaluates the body at lex time and the parser's `Token` atom
    returns the captured value tree (rs#1171).  `semalume-cst`'s parser
    rule captures are not emitted on a token-layer grammar.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
META = os.path.join(HERE, "meta")
if META not in sys.path:
    sys.path.insert(0, META)

from antlr4 import CommonTokenStream, InputStream  # noqa: E402
from antlr4.error.ErrorListener import ErrorListener  # noqa: E402
from ANTLRv4Lexer import ANTLRv4Lexer  # noqa: E402
from ANTLRv4Parser import ANTLRv4Parser  # noqa: E402

# Names that cannot be PARG rule names (keywords + contextual section words).
RESERVED = {
    "grammar", "version", "as", "alt", "from_table", "column", "ignore_case",
    "bindings", "render", "derive", "preprocess", "entry", "table_lookup",
    "custom", "state", "set", "switch", "push", "pop", "peek", "shift",
    "inc", "dec", "count", "skip", "until", "atomic", "capture",
    "use", "test", "tables", "glue", "resync",
}

MAX_CP = 0x10FFFF
EOF_EXPR = "!( %x00-D7FF / %xE000-10FFFF )"
IGNORE_CASE = False
EPS_EXPR = "[ ( !( %x00-D7FF / %xE000-10FFFF ) ( %x00-D7FF / %xE000-10FFFF ) ) ]"

CAPTURE_PROFILES = ("none", "semalume", "semalume-cst")

# The engine's additive lexer token layer (rs#1105): emit a PARG
# `tokens { ... }` block (named token rules per ANTLR lexer mode with the
# lexer commands) and parser rules that reference token types, instead of
# the character-level guard emulation (skip trivia, token longest-match
# reorder, lexer-mode state slot).  Opt-in for the units that need it;
# grammars converted without it are byte-identical.
TOKEN_LAYER = os.environ.get("PARG_TOKEN_LAYER", "0") == "1"

# Caller-context lookahead for the ordered-choice class (grammars#61): an
# ambiguous parser rule (>= 2 alternatives with overlapping first-character
# sets) guards every alternative with the caller follow class (PARG spells
# `&X` as `!( !( X ) )`) and keeps the unguarded alternatives as the
# fallback.  Overridable through the environment for measurement runs only.
CALLER_LOOKAHEAD = os.environ.get("PARG_CALLER_LOOKAHEAD", "1") != "0"
# Continuation-viability guards (rs#1210): the engine `~` atom
# (Atom::Viable) attached to greedy loop/optional bodies and ambiguous
# ordered-choice alternatives.
VIABLE_GUARD = os.environ.get("PARG_VIABLE", "1") != "0"
# guarded alternatives per grammar: the unguarded fallback doubles them and
# compile time grows faster than the alternative count (sql_tsql: 2048)
MAX_LK_ALTERNATIVES = max(0, int(os.environ.get(
    "PARG_MAX_LK_ALTERNATIVES", "256")))

# Names the emitter introduces itself (never collide with a synthetic token).
IMPLICIT_RULE_NAMES = {"trivia"}

# Single-character names for synthetic literal token rules (the hand-authored
# flavor grammars' convention: lbrace, colon, lt, equals, ...).
_SYNTH_PUNCT_NAMES = {
    "{": "lbrace", "}": "rbrace", "[": "lbracket", "]": "rbracket",
    "(": "lparen", ")": "rparen", "<": "lt", ">": "gt",
    "=": "equals", ":": "colon", ";": "semicolon", ",": "comma",
    ".": "dot", "+": "plus", "-": "minus", "*": "star", "/": "slash",
    "\\": "backslash", "|": "pipe", "&": "amp", "^": "caret",
    "%": "percent", "@": "at", "#": "hash", "$": "dollar",
    "?": "question", "!": "bang", "~": "tilde", "`": "backtick",
    "'": "squote", '"': "dquote", "_": "underscore", " ": "space",
}


# --------------------------------------------------------------------------
# g4 parsing
# --------------------------------------------------------------------------

class _Errors(ErrorListener):
    def __init__(self):
        super().__init__()
        self.errors = []

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        self.errors.append("%d:%d %s" % (line, column, msg))


def parse_g4_text(text):
    stream = InputStream(text)
    lexer = ANTLRv4Lexer(stream)
    errs = _Errors()
    lexer.removeErrorListeners()
    lexer.addErrorListener(errs)
    stream_cs = CommonTokenStream(lexer)
    parser = ANTLRv4Parser(stream_cs)
    parser.removeErrorListeners()
    parser.addErrorListener(errs)
    tree = parser.grammarSpec()
    return tree, errs.errors


def cname(ctx):
    n = type(ctx).__name__
    return n[:-7] if n.endswith("Context") else n


def kids(ctx):
    return list(ctx.children or [])


def kid_of(ctx, name):
    for c in kids(ctx):
        if cname(c) == name:
            return c
    return None


def kids_of(ctx, name):
    return [c for c in kids(ctx) if cname(c) == name]


# --------------------------------------------------------------------------
# literal / charset decoding
# --------------------------------------------------------------------------

def decode_antlr_literal(text):
    """Decode an ANTLR string literal token ('...') to the raw string."""
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        body = text[1:-1]
    else:
        body = text
    out = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            out.append("\\")
            break
        e = body[i]
        if e == "n":
            out.append("\n"); i += 1
        elif e == "r":
            out.append("\r"); i += 1
        elif e == "t":
            out.append("\t"); i += 1
        elif e == "b":
            out.append("\b"); i += 1
        elif e == "f":
            out.append("\f"); i += 1
        elif e == "\\":
            out.append("\\"); i += 1
        elif e == "'":
            out.append("'"); i += 1
        elif e == '"':
            out.append('"'); i += 1
        elif e == "u":
            i += 1
            if i < n and body[i] == "{":
                j = body.find("}", i)
                if j < 0:
                    out.append("u"); i += 1
                    continue
                out.append(chr(int(body[i + 1:j], 16)))
                i = j + 1
            else:
                out.append(chr(int(body[i:i + 4], 16)))
                i += 4
        else:
            out.append(e)
            i += 1
    return join_surrogate_pairs("".join(out))


def join_surrogate_pairs(s):
    """Join UTF-16 surrogate pairs (written as \\uD835\\uDD38 escapes) into
    the astral code point they encode; leave lone surrogates untouched."""
    out = []
    i = 0
    n = len(s)
    while i < n:
        c = ord(s[i])
        if 0xD800 <= c <= 0xDBFF and i + 1 < n and 0xDC00 <= ord(s[i + 1]) <= 0xDFFF:
            cp = 0x10000 + ((c - 0xD800) << 10) + (ord(s[i + 1]) - 0xDC00)
            out.append(chr(cp))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def _read_cs_char(body, i):
    """Read one character (codepoint) from a lexer char-set body."""
    ch = body[i]
    if ch != "\\":
        return ord(ch), i + 1
    i += 1
    if i >= len(body):
        return ord("\\"), i
    e = body[i]
    simple = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
              "\\": "\\", "]": "]", "-": "-", "'": "'", '"': '"'}
    if e in simple:
        return ord(simple[e]), i + 1
    if e == "u":
        i += 1
        if i < len(body) and body[i] == "{":
            j = body.find("}", i)
            return int(body[i + 1:j], 16), j + 1
        return int(body[i:i + 4], 16), i + 4
    if e == "x":
        i += 1
        if i < len(body) and body[i] == "{":
            j = body.find("}", i)
            return int(body[i + 1:j], 16), j + 1
        return int(body[i:i + 2], 16), i + 2
    return ord(e), i + 1


# PARG general-category codes (%p{...}) and the long category names ANTLR
# grammars spell out; the named classes (%c{...}) PARG defines.
_PARG_GC = set(
    "L Lu Ll Lt Lm Lo M Mn Mc Me N Nd Nl No P Pc Pd Ps Pe Pi Pf Po "
    "S Sm Sc Sk So Z Zs Zl Zp C Cc Cf Co Cn".split())
_GC_LONG = {
    "Letter": "L", "Uppercase_Letter": "Lu", "Lowercase_Letter": "Ll",
    "Titlecase_Letter": "Lt", "Modifier_Letter": "Lm", "Other_Letter": "Lo",
    "Mark": "M", "Nonspacing_Mark": "Mn", "Spacing_Mark": "Mc",
    "Enclosing_Mark": "Me",
    "Number": "N", "Decimal_Number": "Nd", "Letter_Number": "Nl",
    "Other_Number": "No",
    "Punctuation": "P", "Connector_Punctuation": "Pc",
    "Dash_Punctuation": "Pd", "Open_Punctuation": "Ps",
    "Close_Punctuation": "Pe", "Initial_Punctuation": "Pi",
    "Final_Punctuation": "Pf", "Other_Punctuation": "Po",
    "Symbol": "S", "Math_Symbol": "Sm", "Currency_Symbol": "Sc",
    "Modifier_Symbol": "Sk", "Other_Symbol": "So",
    "Separator": "Z", "Space_Separator": "Zs", "Line_Separator": "Zl",
    "Paragraph_Separator": "Zp",
    "Other": "C", "Control": "Cc", "Format": "Cf", "Surrogate": "Cs",
    "Private_Use": "Co", "Unassigned": "Cn",
}
_NAMED_PROP_CLASS = {
    "Alpha": "alpha", "Alphabetic": "alpha",
    "White_Space": "space",
}

# Unicode derived properties that PARG cannot name with %p{...} (its %p{}
# is the general-category table only) but that have an exact expression
# over general categories plus a few explicit code points:
#   ID_Start = (L | Nl | Other_ID_Start) - Pattern_Syntax
#   ID_Continue = ID_Start | Mn | Mc | Nd | Pc | Other_ID_Continue
# (the only Pattern_Syntax code point in the ID_Start categories is
# U+2E2F, so the exclusion is one leading negative lookahead).
_DERIVED_PROP_EXPR = {
    "ID_Start":
        "( !( %x2E2F ) ( %p{L} / %p{Nl} / %x1885-1886 / %x2118 / %x212E / %x309B-309C ) )",
    "ID_Continue":
        "( !( %x2E2F ) ( %p{L} / %p{Nl} / %p{Mn} / %p{Mc} / %p{Nd} / %p{Pc} "
        "/ %x00B7 / %x0387 / %x1369-1371 / %x19DA / %x200C-200D / %x30FB "
        "/ %xFF65 / %x1885-1886 / %x2118 / %x212E / %x309B-309C ) )",
    "Other_ID_Start": "( %x1885-1886 / %x2118 / %x212E / %x309B-309C )",
    "Other_ID_Continue":
        "( %x00B7 / %x0387 / %x1369-1371 / %x19DA / %x200C-200D / %x30FB / %xFF65 )",
    "Pattern_White_Space":
        "( %x09-0D / %x20 / %x85 / %x200E-200F / %x2028-2029 )",
    "Pattern_Syntax":
        "( %x21-2F / %x3A-40 / %x5B-5E / %x60 / %x7B-7E / %xA1-A7 / %xA9 "
        "/ %xAB-AC / %xAE / %xB0-B1 / %xB6 / %xBB / %xBF / %xD7 / %xF7 "
        "/ %x2010-2027 / %x2030-203E / %x2041-2053 / %x2055-205E "
        "/ %x2190-245F / %x2500-2775 / %x2794-2BFF / %x2E00-2E7F "
        "/ %x3001-3003 / %x3008-3020 / %x3030 / %xFD3E-FD3F / %xFE45-FE46 )",
}


try:
    from unicode_grapheme_props import UNICODE_PROP_RANGES
except ImportError:  # pragma: no cover - direct import without tools/antlr on sys.path
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from unicode_grapheme_props import UNICODE_PROP_RANGES


def unicode_prop_class(name):
    """Map an ANTLR \\p{Name} property to a PARG class string or None."""
    nm_ = name.strip()
    if "=" in nm_:
        key, val = nm_.split("=", 1)
        if key != "General_Category":
            # Grapheme_Cluster_Break / EmojiPresentation derived properties
            # have exact baked range tables (PARG cannot name them with
            # %p{}); other unknown property=value forms stay unsupported.
            if nm_ in UNICODE_PROP_RANGES:
                return ranges_expr(UNICODE_PROP_RANGES[nm_])
            return None
        nm_ = val
    if nm_ in UNICODE_PROP_RANGES:
        return ranges_expr(UNICODE_PROP_RANGES[nm_])
    if nm_ in _PARG_GC:
        return "%%p{%s}" % nm_
    if nm_ in _GC_LONG:
        return "%%p{%s}" % _GC_LONG[nm_]
    if nm_ in _NAMED_PROP_CLASS:
        return "%%c{%s}" % _NAMED_PROP_CLASS[nm_]
    if nm_ in _DERIVED_PROP_EXPR:
        return _DERIVED_PROP_EXPR[nm_]
    return None


def parse_charset(text):
    """Parse an ANTLR LEXER_CHAR_SET `[...]`.

    Returns (ranges, props, unsupported): inclusive codepoint ranges,
    PARG class strings for the \\p{...} elements (%p{...} / %c{...}), and
    the property names PARG cannot express (reported, never silently
    folded into the range set). Returns None when `text` is not a set."""
    if not (text.startswith("[") and text.endswith("]")):
        return None
    body = text[1:-1]
    items = []
    props = []
    unsupported = []
    i = 0
    n = len(body)
    while i < n:
        if body.startswith("\\p{", i) or body.startswith("\\P{", i):
            j = body.find("}", i)
            if j < 0:
                return None
            name = body[i + 3:j]
            negated = body[i + 1] == "P"
            cls = unicode_prop_class(name)
            if cls:
                if negated:
                    # \P{X}: any single character the property does not
                    # match — the complement of the class expression.
                    cls = ("( !( %s ) ( %%x00-D7FF / %%xE000-10FFFF ) )"
                           % cls)
                if cls not in props:
                    props.append(cls)
            else:
                unsupported.append("\\%s{%s}" % ("P" if negated else "p", name))
            i = j + 1
            continue
        lo, i2 = _read_cs_char(body, i)
        if i2 < n and body[i2] == "-" and i2 + 1 < n:
            hi, i3 = _read_cs_char(body, i2 + 1)
            items.append((lo, hi))
            i = i3
        else:
            items.append((lo, lo))
            i = i2
    return merge_ranges(items), props, unsupported


def merge_ranges(ranges):
    if not ranges:
        return []
    rs = sorted(ranges)
    out = [list(rs[0])]
    for lo, hi in rs[1:]:
        if lo <= out[-1][1] + 1:
            if hi > out[-1][1]:
                out[-1][1] = hi
        else:
            out.append([lo, hi])
    return [(a, b) for a, b in out]


def complement_ranges(ranges):
    out = []
    cur = 0
    for lo, hi in merge_ranges(ranges):
        if lo > cur:
            out.append((cur, lo - 1))
        cur = max(cur, hi + 1)
    if cur <= MAX_CP:
        out.append((cur, MAX_CP))
    return out


def strip_surrogates(ranges):
    """Remove the surrogate code points (0xD800-0xDFFF) from ranges: Ruby's
    Regexp rejects classes containing them and valid input never has them."""
    out = []
    for lo, hi in ranges:
        if hi < 0xD800 or lo > 0xDFFF:
            out.append((lo, hi))
            continue
        if lo < 0xD800:
            out.append((lo, 0xD7FF))
        if hi > 0xDFFF:
            out.append((0xE000, hi))
    return out


def ranges_expr(ranges, fold=False):
    """Render codepoint ranges as a PARG class expression."""
    ranges = merge_ranges(ranges)
    ranges = strip_surrogates(ranges)
    if not ranges:
        # a class of surrogate code points only: can never match valid input
        return "( !( %x00-D7FF / %xE000-10FFFF ) ( %x00-D7FF / %xE000-10FFFF ) )"
    if ranges == [(0, 0xD7FF), (0xE000, MAX_CP)]:
        return "( %x00-D7FF / %xE000-10FFFF )"
    parts = []
    for lo, hi in ranges:
        if lo == hi:
            parts.append("%%x%02X" % lo)
        else:
            parts.append("%%x%02X-%02X" % (lo, hi))
    if fold:
        parts = ["%i" + part for part in parts]
    if len(parts) == 1:
        return parts[0]
    return "( " + " / ".join(parts) + " )"


# --------------------------------------------------------------------------
# PARG literal rendering
# --------------------------------------------------------------------------

def parg_literal(s, fold=False):
    """Render a raw string as a PARG expression (literal or sequence)."""
    if s == "":
        return None
    parts = []
    buf = []

    def flush():
        if buf:
            parts.append(("%i" if fold else "") + '"' + "".join(buf) + '"')
            buf.clear()

    for ch in s:
        o = ord(ch)
        if ch == '"':
            buf.append('\\"')
        elif ch == "\\":
            buf.append("\\\\")
        elif ch == "\n":
            buf.append("\\n")
        elif ch == "\r":
            buf.append("\\r")
        elif ch == "\t":
            buf.append("\\t")
        elif 0xD800 <= o <= 0xDFFF:
            flush()
            parts.append("( !( %x00-D7FF / %xE000-10FFFF ) ( %x00-D7FF / %xE000-10FFFF ) )")
        elif o < 0x20 or o == 0x7F:
            flush()
            parts.append("%%x%02X" % o if o <= 0xFF else "%%x%04X" % o)
        else:
            buf.append(ch)
    flush()
    if len(parts) == 1:
        return parts[0]
    return "( " + " ".join(parts) + " )"


# --------------------------------------------------------------------------
# grammar extraction
# --------------------------------------------------------------------------

def classify_grammar(tree):
    """Return {'kind','name','imports','tokens','channels','options','has_actions'}."""
    g = {"kind": "combined", "name": None, "imports": [], "tokens": [],
         "channels": [], "options": {}, "has_actions": False}
    for ch in kids(tree):
        n = cname(ch)
        if n == "GrammarDecl":
            gt = kid_of(ch, "GrammarType")
            ident = kid_of(ch, "Identifier")
            if gt is not None:
                txt = "".join(t.getText() for t in kids(gt))
                if txt == "lexergrammar":
                    g["kind"] = "lexer"
                elif txt == "parsergrammar":
                    g["kind"] = "parser"
                else:
                    g["kind"] = "combined"
            if ident is not None:
                g["name"] = ident.getText()
        elif n == "PrequelConstruct":
            for c2 in kids(ch):
                n2 = cname(c2)
                if n2 == "DelegateGrammars":
                    for dg in kids_of(c2, "DelegateGrammar"):
                        toks = dg.getText()
                        if "=" in toks:
                            toks = toks.split("=")[-1]
                        g["imports"].append(toks)
                elif n2 == "OptionsSpec":
                    for opt in kids_of(c2, "Option"):
                        txt = opt.getText()
                        if "=" in txt:
                            k, v = txt.split("=", 1)
                            g["options"][k] = v.rstrip(";")
                elif n2 == "TokensSpec":
                    g["tokens"].extend(t.strip(",") for t in
                                       [c.getText() for c in kids(c2)
                                        if cname(c) == "IdList"])
                elif n2 == "ChannelsSpec":
                    g["channels"].extend(t.strip(",") for t in
                                         [c.getText() for c in kids(c2)
                                          if cname(c) == "IdList"])
                elif n2 == "Action":
                    g["has_actions"] = True
    return g


def _lit_or_null(ctx):
    return ctx.getText() if ctx is not None else None


class Conv:
    def __init__(self):
        self.warnings = []
        self.counts = {
            "actions_dropped": 0, "predicates_dropped": 0,
            "modes": 0, "element_options": 0, "token_sets": 0,
            "rule_args": 0, "unsupported_commands": 0,
        }

    def warn(self, kind, message):
        self.warnings.append({"kind": kind, "message": message})

    # ---- element conversion ----------------------------------------------

    def suffix_kind(self, suf):
        """Return (op, greedy) for an EbnfSuffixContext or None."""
        if suf is None:
            return None
        txt = suf.getText()
        op = txt[0]
        # ANTLR: `?` `*` `+` greedy; `??` `*?` `+?` non-greedy.
        greedy = not (len(txt) > 1 and txt.endswith("?"))
        return (op, greedy)

    def apply_suffix(self, expr, suf):
        if suf is None or expr is None:
            return expr
        op, greedy = self.suffix_kind(suf)
        if op == "?":
            return ("opt_lazy" if not greedy else "opt", expr)
        if op == "*":
            return ("star_lazy" if not greedy else "star", expr)
        if op == "+":
            return ("plus_lazy" if not greedy else "plus", expr)
        return expr

    def conv_terminal_def(self, td):
        """TerminalDefContext -> ("lit", s) or ("ref", name) or ("eof",)."""
        tok = td.TOKEN_REF()
        lit = td.STRING_LITERAL()
        if lit is not None:
            return ("lit", decode_antlr_literal(lit.getText()))
        if tok is not None:
            name = tok.getText()
            if name == "EOF":
                return ("eof",)
            return ("ref", name)
        return None

    def conv_atom(self, atom):
        td = atom.terminalDef()
        if td is not None:
            return self.conv_terminal_def(td)
        rr = atom.ruleref()
        if rr is not None:
            if rr.argActionBlock() is not None:
                self.counts["rule_args"] += 1
                self.warn("rule-arg", "rule argument dropped: %s" % rr.getText())
            return ("ref", rr.RULE_REF().getText())
        ns = atom.notSet()
        if ns is not None:
            return self.conv_notset(ns)
        if atom.wildcard() is not None:
            return ("any",)
        return None

    def conv_lexer_atom(self, atom):
        cr = atom.characterRange()
        if cr is not None:
            lits = cr.STRING_LITERAL()
            if lits and len(lits) == 2:
                lo = decode_antlr_literal(lits[0].getText())
                hi = decode_antlr_literal(lits[1].getText())
                if lo and hi:
                    return ("class", [(ord(lo[0]), ord(hi[0]))])
            return None
        td = atom.terminalDef()
        if td is not None:
            return self.conv_terminal_def(td)
        ns = atom.notSet()
        if ns is not None:
            return self.conv_notset(ns)
        cs = atom.LEXER_CHAR_SET()
        if cs is not None:
            parsed = parse_charset(cs.getText())
            if parsed is None:
                return None
            return self._charset_expr(parsed)
        if atom.wildcard() is not None:
            return ("any",)
        return None

    def _charset_expr(self, parsed):
        """parse_charset result -> class expression (ranges + \\p classes)."""
        ranges, props, unsupported = parsed
        for u in unsupported:
            self.counts["charset_properties"] = self.counts.get("charset_properties", 0) + 1
            self.warn("charset-property",
                      "unsupported Unicode property %s in a char set dropped" % u)
        parts = []
        if ranges:
            parts.append(("class", ranges))
        for c in props:
            parts.append(("prop", c))
        if not parts:
            return ("class", []) if unsupported else None
        if len(parts) == 1:
            return parts[0]
        return ("alt", parts)

    def _set_element_parts(self, se):
        """SetElementContext -> (ranges, props), or None when not expressible."""
        if se is None:
            return None
        lit = se.STRING_LITERAL()
        if lit is not None:
            s = decode_antlr_literal(lit.getText())
            if len(s) == 1:
                return [(ord(s), ord(s))], []
            return None
        cr = se.characterRange()
        if cr is not None:
            lits = cr.STRING_LITERAL()
            if lits and len(lits) == 2:
                lo = decode_antlr_literal(lits[0].getText())
                hi = decode_antlr_literal(lits[1].getText())
                if lo and hi:
                    return [(ord(lo[0]), ord(hi[0]))], []
        cs = se.LEXER_CHAR_SET()
        if cs is not None:
            parsed = parse_charset(cs.getText())
            if parsed is None:
                return None
            ranges, props, unsupported = parsed
            for u in unsupported:
                self.counts["charset_properties"] = self.counts.get("charset_properties", 0) + 1
                self.warn("charset-property",
                          "unsupported Unicode property %s in a ~ set dropped" % u)
            return ranges, props
        return None

    def conv_notset(self, ns):
        """NotSetContext -> PARG expr."""
        ses = ns.setElement()
        bset = ns.blockSet()
        items = []
        if ses is not None:
            items = [ses]
        elif bset is not None:
            items = bset.setElement()
        ranges = []
        props = []
        nonrange = []
        for se in items:
            r = self._set_element_parts(se)
            if r is not None:
                rr, pp = r
                ranges.extend(rr)
                for p in pp:
                    if p not in props:
                        props.append(p)
            else:
                # token-level exclusion (parser ~TOKEN) or non-single literal
                nonrange.append(se.getText())
        if nonrange:
            self.counts["token_sets"] += 1
            self.warn("token-set", "token-level ~ set approximated: ~%s" % ("|".join(nonrange)))
            # approximation: any single char that does not start the ref
            # ANTLR's ~(A | B) is the complement of the UNION, so every
            # exclusion must fail the lookahead: a sequence of `!( X )`
            # guards, then any char.  An alternation of toksets would
            # accept a char excluded by any other element (`~(LBRACE |
            # RBRACE)` matched RBRACE through the `!( LBRACE )` branch).
            if len(nonrange) == 1 and len(items) == 1:
                return ("tokset", nonrange[0])
            guards = [("notlook", ("ref", t)) for t in nonrange]
            if ranges:
                guards.append(("notlook", ("class", ranges)))
            for c in props:
                guards.append(("notlook", ("prop", c)))
            return ("seq", guards + [("any",)])
        if props:
            parts = []
            if ranges:
                parts.append(("class", ranges))
            for c in props:
                parts.append(("prop", c))
            inner = parts[0] if len(parts) == 1 else ("alt", parts)
            return ("negchar", inner)
        if not ranges:
            return None
        return ("class", complement_ranges(ranges))

    def conv_block(self, block):
        alt_list = block.altList()
        alts = []
        for a in (alt_list.alternative() if alt_list is not None else []):
            seq = self.conv_alternative(a)
            if seq is not None:
                alts.append(seq)
        return self.join_alts(alts)

    def conv_lexer_block(self, block):
        alt_list = block.lexerAltList()
        alts = []
        for la in (alt_list.lexerAlt() if alt_list is not None else []):
            seq = self.conv_lexer_elements(la.lexerElements())
            if seq is not None:
                alts.append(seq)
        return self.join_alts(alts)

    def join_alts(self, alts):
        if not alts:
            return None
        if len(alts) == 1:
            return alts[0]
        return ("alt", alts)

    def conv_alternative(self, alt):
        """AlternativeContext -> sequence expr (or None when empty)."""
        elems = alt.element()
        if not elems:
            return None
        parts = []
        for el in elems:
            e = self.conv_element(el)
            if e is not None:
                parts.append(e)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return ("seq", parts)

    def conv_element(self, el):
        ab = el.actionBlock()
        if ab is not None:
            if el.QUESTION() is not None:
                self.counts["predicates_dropped"] += 1
                self.warn("predicate", "semantic predicate dropped: %s" % ab.getText()[:80])
            else:
                self.counts["actions_dropped"] += 1
                self.warn("action", "embedded action dropped: %s" % ab.getText()[:80])
            return None
        le = el.labeledElement()
        if le is not None:
            # ANTLR labels are parser-context names (for actions), not tree
            # nodes; emitting them as captures would both change the tree and
            # trip the X7 duplicate-capture rule. Drop the label.
            self.counts.setdefault("labels_dropped", 0)
            self.counts["labels_dropped"] += 1
            inner = None
            if le.atom() is not None:
                inner = self.conv_atom(le.atom())
            elif le.block() is not None:
                inner = self.conv_block(le.block())
            suf = el.ebnfSuffix()
            return self.apply_suffix(inner, suf)
        atom = el.atom()
        if atom is not None:
            inner = self.conv_atom(atom)
            return self.apply_suffix(inner, el.ebnfSuffix())
        ebnf = el.ebnf()
        if ebnf is not None:
            inner = self.conv_block(ebnf.block())
            bs = ebnf.blockSuffix()
            suf = bs.ebnfSuffix() if bs is not None else None
            return self.apply_suffix(inner, suf)
        return None

    def conv_lexer_elements(self, les):
        if les is None:
            return None
        els = les.lexerElement()
        if not els:
            return None
        parts = []
        for el in els:
            e = self.conv_lexer_element(el)
            if e is not None:
                parts.append(e)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return ("seq", parts)

    def conv_lexer_element(self, el):
        ab = el.actionBlock()
        if ab is not None:
            self.counts["actions_dropped"] += 1
            self.warn("action", "lexer action dropped: %s" % ab.getText()[:80])
            return None
        atom = el.lexerAtom()
        if atom is not None:
            inner = self.conv_lexer_atom(atom)
            return self.apply_suffix(inner, el.ebnfSuffix())
        blk = el.lexerBlock()
        if blk is not None:
            inner = self.conv_lexer_block(blk)
            return self.apply_suffix(inner, el.ebnfSuffix())
        return None

    # ---- rule extraction -------------------------------------------------

    def rule_commands(self, lexer_alt):
        """Return list of (name, expr) from a lexerAlt's commands."""
        cmds = lexer_alt.lexerCommands()
        out = []
        if cmds is None:
            return out
        for c in cmds.lexerCommand():
            nm = c.lexerCommandName().getText()
            ex = c.lexerCommandExpr().getText() if c.lexerCommandExpr() is not None else None
            out.append((nm, ex))
        return out

    def conv_parser_rule(self, ctx):
        name = ctx.RULE_REF().getText()
        block = ctx.ruleBlock()
        ral = block.ruleAltList()
        alts = []
        for la in ral.labeledAlt():
            alt = la.alternative()
            seq = self.conv_alternative(alt)
            label = la.identifier().getText() if la.identifier() is not None else None
            alts.append({"expr": seq, "label": label})
        return {"kind": "parser", "name": name, "alts": alts,
                "modifiers": [c.getText() for c in kids_of(ctx, "RuleModifiers")]}

    def conv_lexer_rule(self, ctx):
        name = ctx.TOKEN_REF().getText()
        fragment = ctx.FRAGMENT() is not None
        block = ctx.lexerRuleBlock()
        lal = block.lexerAltList()
        alts = []
        for la in lal.lexerAlt():
            els = self.conv_lexer_elements(la.lexerElements())
            cmds = self.rule_commands(la)
            alts.append({"expr": els, "commands": cmds})
        return {"kind": "lexer", "name": name, "fragment": fragment, "alts": alts}


def extract_file(path):
    text = open(path, encoding="utf-8", errors="replace").read()
    tree, errors = parse_g4_text(text)
    header = classify_grammar(tree)
    conv = Conv()
    parser_rules = []
    lexer_rules = []
    modes = []

    def handle_rule_spec(rs):
        for inner in kids(rs):
            n = cname(inner)
            if n == "ParserRuleSpec":
                parser_rules.append(conv.conv_parser_rule(inner))
            elif n == "LexerRuleSpec":
                lexer_rules.append(conv.conv_lexer_rule(inner))

    for ch in kids(tree):
        n = cname(ch)
        if n == "Rules":
            for rs in kids(ch):
                if cname(rs) == "RuleSpec":
                    handle_rule_spec(rs)
        elif n == "ModeSpec":
            ident = kid_of(ch, "Identifier")
            modes.append(ident.getText() if ident is not None else "?")
            conv.counts["modes"] += 1
            for inner in kids(ch):
                if cname(inner) == "LexerRuleSpec":
                    rule = conv.conv_lexer_rule(inner)
                    # remember the defining mode: a mode-scoped rule is only
                    # active after a lexer mode switch, which is not simulated
                    rule["mode"] = modes[-1]
                    lexer_rules.append(rule)
            conv.warn("mode", "lexer mode %s not simulated" % modes[-1])

    return {
        "path": path,
        "header": header,
        "parser_rules": parser_rules,
        "lexer_rules": lexer_rules,
        "modes": modes,
        "conv": conv,
        "errors": errors,
    }


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def render(expr):
    """Render an expression tuple to a PARG expression string."""
    if expr is None:
        return None
    k = expr[0]
    if k == "lit":
        s = expr[1]
        lit = parg_literal(s, fold=IGNORE_CASE)
        if lit is None:
            return EPS_EXPR
        return lit
    if k == "ref":
        return expr[1]
    if k == "eof":
        return EOF_EXPR
    if k == "any":
        return "( %x00-D7FF / %xE000-10FFFF )"
    if k == "class":
        return ranges_expr(expr[1], fold=IGNORE_CASE)
    if k == "prop":
        return expr[1]
    if k == "negchar":
        return "( !( %s ) ( %%x00-D7FF / %%xE000-10FFFF ) )" % render(expr[1])
    if k == "notlook":
        return "!( %s )" % render(expr[1])
    if k == "tokset":
        return "( !( %s ) ( %%x00-D7FF / %%xE000-10FFFF ) )" % expr[1]
    if k == "pretrue":
        # always-true zero-width predicate: !(never-match)
        return "!( ( !( %x00-D7FF / %xE000-10FFFF ) ( %x00-D7FF / %xE000-10FFFF ) ) )"
    if k == "viable":
        # rs#1210: the continuation-viability predicate
        return "~"
    if k == "seq":
        parts = [render(p) for p in expr[1] if p is not None]
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return "( " + " ".join(parts) + " )"
    if k == "alt":
        parts = [render(p) for p in expr[1] if p is not None]
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return "( " + " / ".join(parts) + " )"
    if k == "opt":
        return "[ " + render(expr[1]) + " ]"
    if k == "opt_lazy":
        return "[? " + render(expr[1]) + " ]"
    if k == "star":
        return "* ( " + render(expr[1]) + " )"
    if k == "star_lazy":
        return "*? ( " + render(expr[1]) + " )"
    if k == "plus":
        return "1* ( " + render(expr[1]) + " )"
    if k == "plus_lazy":
        return "1*? ( " + render(expr[1]) + " )"
    if k == "label":
        inner = render(expr[2])
        return "( %s ) as %s" % (inner, expr[1])
    raise ValueError("unknown expr kind %r" % (k,))


def safe_name(name, used):
    """Make a PARG-safe rule name (avoid keywords and collisions)."""
    if name in RESERVED:
        cand = name + "_r"
    else:
        cand = name
    while cand in used:
        cand = cand + "_"
    used.add(cand)
    return cand


# --------------------------------------------------------------------------
# Semalume/CST capture profile
# --------------------------------------------------------------------------

def pure_literal(expr):
    """Return the literal string an expression tuple denotes, or None.

    Only `lit` and sequences of `lit` count: a lexer rule whose whole body
    is one literal can stand in for that literal in parser rules."""
    if expr is None:
        return None
    k = expr[0]
    if k == "lit":
        return expr[1]
    if k == "seq":
        parts = []
        for x in expr[1]:
            v = pure_literal(x)
            if v is None:
                return None
            parts.append(v)
        return "".join(parts)
    return None


def synth_token_name(literal):
    """Deterministic lowercase token-rule name derived from a literal.

    Word-like literals become `keyword_<text>`, punctuation composes the
    single-character names (`lbrace`, `minus_gt`), anything else falls
    back to `lit_<codepoints>`."""
    if re.match(r"^[A-Za-z][A-Za-z0-9_]*$", literal):
        return "keyword_" + literal
    if literal and all(ch in _SYNTH_PUNCT_NAMES for ch in literal):
        return "_".join(_SYNTH_PUNCT_NAMES[ch] for ch in literal)
    parts = []
    for ch in literal:
        if ch.isalnum() and ord(ch) < 128:
            parts.append(ch)
        elif ch in _SYNTH_PUNCT_NAMES:
            parts.append(_SYNTH_PUNCT_NAMES[ch])
        else:
            parts.append("%x" % ord(ch))
    return "lit_" + "_".join(parts) if parts else "lit_empty"


def unique_token_name(base, taken):
    """Reserve a unique, non-reserved PARG rule name."""
    name = base
    n = 2
    while name in taken or name in RESERVED or name in IMPLICIT_RULE_NAMES:
        name = "%s_%d" % (base, n)
        n += 1
    taken.add(name)
    return name


def _expr_refs(e, acc):
    if e is None:
        return
    k = e[0]
    if k == "ref":
        acc.add(e[1])
    elif k in ("seq", "alt"):
        for x in e[1]:
            _expr_refs(x, acc)
    elif k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
        _expr_refs(e[1], acc)
    elif k == "label":
        _expr_refs(e[2], acc)


def _collect_literals(e, out, seen):
    if e is None:
        return
    k = e[0]
    if k == "lit":
        s = e[1]
        if s != "" and s not in seen:
            seen.add(s)
            out.append(s)
    elif k in ("seq", "alt"):
        for x in e[1]:
            _collect_literals(x, out, seen)
    elif k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
        _collect_literals(e[1], out, seen)
    elif k == "label":
        _collect_literals(e[2], out, seen)


def _replace_literals(e, subst):
    if e is None:
        return None
    k = e[0]
    if k == "lit":
        target = subst.get(e[1])
        if target is not None and e[1] != "":
            return ("ref", target)
        return e
    if k in ("seq", "alt"):
        return (k, [_replace_literals(x, subst) for x in e[1]])
    if k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
        return (k, _replace_literals(e[1], subst))
    if k == "negchar":
        return ("negchar", _replace_literals(e[1], subst))
    if k == "notlook":
        return ("notlook", _replace_literals(e[1], subst))
    if k == "label":
        return ("label", e[1], _replace_literals(e[2], subst))
    return e


def _is_hidden_channel(cexpr):
    # channel(ERROR) is ANTLR's lexer error recovery channel, not a hidden
    # token stream: catch-all error tokens like UnexpectedCharacter: . must
    # never enter trivia or PARG's greedy skip would consume the input.
    return (cexpr or "").upper() not in ("", "DEFAULT", "ERROR")


def _is_trivia_rule(r):
    for alt in r.get("alts") or []:
        for cname_, cexpr in alt.get("commands") or []:
            if cname_ == "skip":
                return True
            if cname_ == "channel" and _is_hidden_channel(cexpr):
                return True
    return False


def apply_capture_profile(parser_rules, lexer_rules, ignore_case=False):
    """Semalume capture profile preprocessing.

    Rewrites parser-rule string literals into references to lexer token
    rules (the exact literal match, case-folded when `ignore_case`) and
    appends synthetic `atomic` token rules for literals no lexer token
    rule defines. Returns (parser_rules, lexer_rules, subst); inputs are
    not mutated."""
    taken = set()
    for r in parser_rules + lexer_rules:
        taken.add(r["name"])
        for a in r.get("alts") or []:
            _expr_refs(a.get("expr"), taken)

    lit_to_rule = {}
    for r in lexer_rules:
        if r.get("fragment") or _is_trivia_rule(r):
            continue
        alts = r.get("alts") or []
        if len(alts) != 1:
            continue
        lit = pure_literal(alts[0].get("expr"))
        if lit is None or lit == "":
            continue
        key = lit.lower() if ignore_case else lit
        if key not in lit_to_rule:
            lit_to_rule[key] = r["name"]

    literals = []
    seen = set()
    for r in parser_rules:
        for a in r.get("alts") or []:
            _collect_literals(a.get("expr"), literals, seen)

    subst = {}
    synthetic = []
    for s in sorted(literals):
        key = s.lower() if ignore_case else s
        target = lit_to_rule.get(key)
        if target is None:
            target = unique_token_name(synth_token_name(s), taken)
            synthetic.append({
                "kind": "lexer", "name": target, "fragment": False,
                "alts": [{"expr": ("lit", s), "commands": []}],
                "synthetic": True,
            })
        subst[s] = target

    new_parser = []
    for r in parser_rules:
        nr = dict(r)
        nr["alts"] = [dict(a, expr=_replace_literals(a.get("expr"), subst))
                      for a in r.get("alts") or []]
        new_parser.append(nr)
    return new_parser, list(lexer_rules) + synthetic, subst


class Emitter:
    def __init__(self, grammar_id, grammar_name, doc=None,
                 preferred_entry=None, captures="none", token_layer=None):
        if captures not in CAPTURE_PROFILES:
            raise ValueError("unknown capture profile %r (choices: %s)"
                             % (captures, ", ".join(CAPTURE_PROFILES)))
        self.grammar_id = grammar_id
        self.grammar_name = grammar_name
        self.doc = doc
        self.preferred_entry = preferred_entry
        self.captures = captures
        self.token_layer = TOKEN_LAYER if token_layer is None else bool(token_layer)

    def emit(self, files):
        """files: list of extract_file dicts (main last wins)."""
        global EOF_EXPR, IGNORE_CASE
        IGNORE_CASE = any(
            str((f.get("header", {}).get("options") or {}).get("caseInsensitive", "")).lower() == "true"
            for f in files
        )
        conv = Conv()
        name_map = {}
        used = set()
        parser_rules = []
        lexer_rules = []
        warnings = []

        for f in files:
            warnings.extend(f["conv"].warnings)
            for k, v in f["conv"].counts.items():
                conv.counts[k] = conv.counts.get(k, 0) + v

        for f in files:
            for r in f["parser_rules"]:
                parser_rules.append(r)
        for f in files:
            for r in f["lexer_rules"]:
                lexer_rules.append(r)

        # dedupe by name, last definition wins (import override semantics)
        def dedupe(rules):
            order = []
            seen = {}
            for r in rules:
                if r["name"] not in seen:
                    order.append(r["name"])
                seen[r["name"]] = r
            return [seen[n] for n in order]

        parser_rules = dedupe(parser_rules)
        lexer_rules = dedupe(lexer_rules)

        profile_subst = {}
        # Semalume/CST capture profile: token rules gain explicit captures
        # (emitted below) and parser literals become token-rule references
        # (with synthetic token rules for literals no lexer rule defines).
        # The token-layer emission needs the same literal rewrite: in a
        # token-layer grammar a parser literal is an implicit ANTLR token
        # type, not a raw character match.
        if self.token_layer or self.captures != "none":
            parser_rules, lexer_rules, profile_subst = apply_capture_profile(
                parser_rules, lexer_rules, ignore_case=IGNORE_CASE)

        # ---- expression helpers (operate on expr tuples) -------------------

        # emitted token rule name -> the literal it spells, for literal
        # alternation analysis after literals were rewritten to references
        token_literals = {}

        def all_refs(e, acc=None):
            if acc is None:
                acc = set()
            if e is None:
                return acc
            k = e[0]
            if k == "ref":
                acc.add(e[1])
            elif k in ("seq", "alt"):
                for x in e[1]:
                    all_refs(x, acc)
            elif k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
                all_refs(e[1], acc)
            elif k == "label":
                all_refs(e[2], acc)
            return acc

        def literal_of(e):
            if e is None:
                return None
            k = e[0]
            if k == "lit":
                return e[1]
            if k == "ref":
                if self.captures == "none":
                    return None
                return token_literals.get(e[1])
            if k == "seq":
                parts = []
                for x in e[1]:
                    v = literal_of(x)
                    if v is None:
                        return None
                    parts.append(v)
                return "".join(parts)
            return None

        def normalize_alt(branches):
            """Dedupe identical literal branches; longest literal first when a
            shorter literal would shadow a longer one (PARG lint error)."""
            out = [b for b in branches if b is not None]
            seen = set()
            uniq = []
            for b in out:
                lit = literal_of(b)
                if lit is not None:
                    if lit in seen:
                        continue
                    seen.add(lit)
                uniq.append(b)
            out = uniq
            shadow = False
            for i in range(len(out)):
                for j in range(i + 1, len(out)):
                    a, b = literal_of(out[i]), literal_of(out[j])
                    if a is not None and b is not None and b.startswith(a):
                        shadow = True
                        break
                if shadow:
                    break
            if shadow:
                idx = [i for i, b in enumerate(out) if literal_of(b) is not None]
                lits = sorted((out[i] for i in idx), key=lambda b: -len(literal_of(b)))
                for k, i in enumerate(idx):
                    out[i] = lits[k]

            # ANTLR's adaptive prediction prefers an alternative that consumes
            # MORE input when a shorter alternative is a prefix of it (e.g.
            # `tlist : typecast | typecast ',' tlist`); PEG ordered choice
            # commits to the first match, so move a branch that is a proper
            # structural prefix of another branch after it.
            def _alt_items(e):
                if e is None:
                    return None
                if e[0] == "seq":
                    return list(e[1])
                return [e]

            def _obviously_nullable(x):
                if x is None:
                    return True
                if x[0] in ("opt", "opt_lazy", "star", "star_lazy"):
                    return True
                if x[0] == "lit":
                    return x[1] == ""
                if x[0] == "label":
                    return _obviously_nullable(x[2])
                return False

            def _proper_prefix(a, b):
                ia, ib = _alt_items(a), _alt_items(b)
                if not ia or not ib or len(ia) >= len(ib):
                    return False
                if ia != ib[:len(ia)]:
                    return False
                # only when the longer branch is forced to consume MORE:
                # if its extra tail is nullable, it can match exactly the
                # shorter branch and must not be moved ahead of it (a
                # nullable suffix would let PEG commit to the longer
                # branch without consuming the distinguishing text).
                return any(not _obviously_nullable(x)
                           for x in ib[len(ia):])

            changed = True
            while changed:
                changed = False
                for i in range(len(out)):
                    for j in range(i + 1, len(out)):
                        if _proper_prefix(out[i], out[j]):
                            out[i], out[j] = out[j], out[i]
                            changed = True
                            break
                    if changed:
                        break

            # Token-literal prefix precedence: a parser choice whose branches
            # are references to literal-bodied token rules (`compOp :
            # RIGHT_ANGLE_BRACKET | GREATER_THAN_OR_EQUALS_OPERATOR`) must
            # order the longer literal first — ANTLR's lexer longest match
            # tokenizes `>=` as one token, while PARG's ordered choice would
            # match the `>` prefix and commit.  Swap only conflicting pairs.
            if self.captures == "none":
                def _tok_lit(e):
                    if e is not None and e[0] == "ref":
                        return token_literals.get(e[1])
                    return None

                moved = True
                while moved:
                    moved = False
                    for i in range(len(out)):
                        li = _tok_lit(out[i])
                        if li is None:
                            continue
                        for j in range(i + 1, len(out)):
                            lj = _tok_lit(out[j])
                            if lj is None:
                                continue
                            if lj != li and lj.startswith(li):
                                out[i], out[j] = out[j], out[i]
                                moved = True
                                break
                        if moved:
                            break
            return out

        def normalize(e):
            if e is None:
                return None
            k = e[0]
            if k in ("seq", "alt"):
                ch = [normalize(x) for x in e[1]]
                ch = [c for c in ch if c is not None]
                if k == "alt":
                    ch = normalize_alt(ch)
                    if not ch:
                        return None
                    if len(ch) == 1:
                        return ch[0]
                if not ch:
                    return None
                if len(ch) == 1:
                    return ch[0] if k == "seq" else ch[0]
                return (k, ch)
            if k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
                return (k, normalize(e[1]))
            if k == "label":
                return ("label", e[1], normalize(e[2]))
            return e

        def expr_nullable(e, rules_map, visiting=frozenset()):
            """Least-fixed-point nullability of an expression tuple."""
            if e is None:
                return True
            k = e[0]
            if k == "lit":
                return e[1] == ""
            if k in ("class", "prop", "negchar", "notlook", "any", "eof",
                     "tokset", "pretrue"):
                return False
            if k == "ref":
                nm_ = e[1]
                if nm_ in visiting:
                    return False
                if nm_ not in rules_map:
                    return False
                return expr_nullable(rules_map[nm_], rules_map, visiting | {nm_})
            if k == "seq":
                return all(expr_nullable(x, rules_map, visiting) for x in e[1])
            if k == "alt":
                return any(expr_nullable(x, rules_map, visiting) for x in e[1])
            if k in ("opt", "opt_lazy", "star", "star_lazy"):
                return True
            if k in ("plus", "plus_lazy"):
                return expr_nullable(e[1], rules_map, visiting)
            if k == "label":
                return expr_nullable(e[2], rules_map, visiting)
            return False

        def leftmost_ref(e, name, rules_map, visiting=frozenset()):
            """True when e can begin with a reference to `name`."""
            if e is None:
                return False
            k = e[0]
            if k == "ref":
                if e[1] == name:
                    return True
                if e[1] in visiting:
                    return False
                if e[1] not in rules_map:
                    return False
                return leftmost_ref(rules_map[e[1]], name, rules_map, visiting | {e[1]})
            if k == "seq":
                for x in e[1]:
                    if leftmost_ref(x, name, rules_map, visiting):
                        return True
                    if not expr_nullable(x, rules_map, visiting):
                        break
                return False
            if k == "alt":
                return any(leftmost_ref(x, name, rules_map, visiting) for x in e[1])
            if k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
                return leftmost_ref(e[1], name, rules_map, visiting)
            if k == "label":
                return leftmost_ref(e[2], name, rules_map, visiting)
            return False

        # rename refs inside expression tuples (after the name map is ready)
        def rename(e):
            if e is None:
                return None
            k = e[0]
            if k == "ref":
                return ("ref", nm(e[1]))
            if k in ("lit", "class", "prop", "any", "eof", "tokset"):
                return e
            if k == "negchar":
                return ("negchar", rename(e[1]))
            if k == "notlook":
                return ("notlook", rename(e[1]))
            if k in ("seq", "alt"):
                return (k, [rename(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
                return (k, rename(e[1]))
            if k == "label":
                return ("label", e[1], rename(e[2]))
            return e

        # ---- name map -----------------------------------------------------

        for r in parser_rules + lexer_rules:
            raw = r["name"]
            if raw not in name_map:
                if raw in RESERVED:
                    name_map[raw] = safe_name(raw, used)
                    warnings.append({"kind": "rename",
                                     "message": "rule %r is a PARG reserved word; emitted as %r"
                                                % (raw, name_map[raw])})
                else:
                    used.add(raw)
                    name_map[raw] = raw

        # undefined references -> explicit never-match placeholder rules
        refs = set()
        for r in parser_rules:
            for a in r["alts"]:
                all_refs(a["expr"], refs)
        for r in lexer_rules:
            for a in r["alts"]:
                all_refs(a["expr"], refs)
        defined = set(r["name"] for r in parser_rules) | set(r["name"] for r in lexer_rules)
        missing = sorted(refs - defined)
        for m in missing:
            if m not in name_map:
                if m in RESERVED:
                    name_map[m] = safe_name(m, used)
                else:
                    used.add(m)
                    name_map[m] = m

        def nm(x):
            return name_map.get(x, x)

        # Teach the literal normalizer the literal each token rule spells:
        # parser literals may be references (capture profile) and parser
        # rules commonly reference literal-bodied token rules directly
        # (`compOp : RIGHT_ANGLE_BRACKET | GREATER_THAN_OR_EQUALS_OPERATOR`);
        # the shadow / prefix ordering analysis must see their text so the
        # longer token literal is emitted first (ANTLR longest match).
        for r in lexer_rules:
            alts = r.get("alts") or []
            lit = pure_literal(alts[0].get("expr")) if len(alts) == 1 else None
            if lit:
                token_literals[nm(r["name"])] = lit

        # pre-normalized rule bodies keyed by raw name (for nullability)
        def raw_alt_of(r):
            exprs = []
            has_empty = False
            for a in r["alts"]:
                re_ = normalize(rename(a["expr"]))
                if re_ is None:
                    has_empty = True
                else:
                    exprs.append(re_)
            exprs = normalize_alt(exprs)
            return exprs, has_empty

        parser_branches = {r["name"]: raw_alt_of(r) for r in parser_rules}
        lexer_branches = {r["name"]: raw_alt_of(r) for r in lexer_rules}

        # ---- prefix reordering through wrapper rules ----------------------
        # ANTLR adaptive prediction prefers an alternative that consumes
        # more input when a shorter one is a prefix of it.  The structural
        # check inside normalize_alt only looks at direct sequences, but
        # grammars often route the longer form through a wrapper rule:
        #   item : Singleton | range_ exclude? ;   (range_ = Singleton ...)
        #   extendedAttribute : NoArgs | ArgList ; (ArgList = IDENT '(' ...)
        # Unfold head references to parser rules when comparing branches so
        # `Singleton` is seen as a proper prefix of the expanded range_
        # sequence and moved after it.
        _expandable = {}
        for rn_, (ex_, he_) in parser_branches.items():
            if not he_ and ex_:
                _expandable[nm(rn_)] = ex_

        _elem_cache = {}
        # keep the cached expression tuples alive: cache keys use id(e)
        _elem_keep = []

        def _branch_elements(e, depth=0, visiting=frozenset()):
            if e is None:
                return [()]
            key = (id(e), depth)
            got = _elem_cache.get(key)
            if got is not None:
                return got
            k = e[0]
            if depth > 4:
                out = [(e,)]
            elif k == "seq":
                items = list(e[1])
                if not items:
                    out = [()]
                else:
                    head, rest = items[0], tuple(items[1:])
                    out = []
                    # a nullable leading element (`[NEW] atom ...`) can
                    # match either skipped or taken: expand both forms
                    if head is not None and head[0] in (
                            "opt", "opt_lazy", "star", "star_lazy"):
                        for h in _branch_elements(head[1], depth + 1, visiting):
                            out.append(h + rest)
                            if len(out) >= 8:
                                break
                    else:
                        for h in _branch_elements(head, depth + 1, visiting):
                            out.append(h + rest)
                            if len(out) >= 8:
                                break
                    if (head is not None and head[0] in (
                            "opt", "opt_lazy", "star", "star_lazy")
                            and len(out) < 8):
                        out.extend(_branch_elements(
                            ("seq", list(rest)), depth + 1, visiting
                        )[:8 - len(out)])
            elif k == "ref":
                target = _expandable.get(e[1])
                if target is None or e[1] in visiting:
                    out = [(e,)]
                else:
                    out = []
                    nv = visiting | {e[1]}
                    for tb in target:
                        vs = _branch_elements(tb, depth + 1, nv)
                        # a multi-branch rule contributes only its
                        # single-element heads: expanding its longer
                        # alternatives produces false prefix relations
                        # (a left-recursive binary-op branch looks like a
                        # prefix of every primary it can start with)
                        if len(target) > 1:
                            vs = [v for v in vs if len(v) == 1]
                        out.extend(vs)
                        if len(out) >= 8:
                            break
            elif k == "alt":
                out = []
                for b in e[1]:
                    out.extend(_branch_elements(b, depth + 1, visiting))
                    if len(out) >= 8:
                        break
            else:
                out = [(e,)]
            _elem_keep.append(e)
            _elem_cache[key] = out
            return out

        # nullability map over the raw (pre-normalized) branches, for the
        # prefix-reorder guard below (rules_map is built after reordering)
        _pre_rules_map = {}
        for _branches in (parser_branches, lexer_branches):
            for _rn, (_ex, _he) in _branches.items():
                if _he or not _ex:
                    _pre_rules_map[nm(_rn)] = None
                else:
                    _pre_rules_map[nm(_rn)] = (
                        _ex[0] if len(_ex) == 1 else ("alt", _ex))

        # ---- token-rule longest-match precedence --------------------------
        # ANTLR's lexer resolves a token by longest match, so a parser
        # choice of token references must try the token that can consume
        # more first: muparser `(INT | FLOAT)` must try FLOAT before INT
        # (`3.73`), supercollider `(DECIMAL | HEX | FLOAT)` FLOAT before
        # DECIMAL (`2e3`), yara `meta_value` HEX_LITERAL before
        # number/DECIMAL_LITERAL (`0x00`).  Compare token rule bodies
        # structurally, including a repetition token against a
        # literal-prefixed token (`[0-9]+` vs `'0x' [0-9a-f]+`).
        _lex_bodies = {}
        for rn_, (ex_, he_) in lexer_branches.items():
            _lex_bodies[nm(rn_)] = (ex_, he_)

        def _lex_elems(e, depth=0, visiting=frozenset()):
            """Element sequences of an expression, expanding parser wrappers
            and lexer token/fragment bodies (bounded)."""
            if e is None:
                return [()]
            if depth > 6:
                return [(e,)]
            k = e[0]
            if k == "seq":
                if not e[1]:
                    return [()]
                out = []
                for head in _lex_elems(e[1][0], depth + 1, visiting):
                    out.append(head + tuple(e[1][1:]))
                    if len(out) >= 12:
                        break
                # a leading optional element also has its skipped form: a
                # token `[ '-' ] DIGITS` can match plain `DIGITS`, which is
                # a prefix of a literal-prefixed token (`0x...`, `{...}`) —
                # DECIMAL vs HEX/BINARY, bibtex INTEGER_LITERAL vs
                # STRING_LITERAL (grammars#9 round 10).  Without the skipped
                # form the whole-token comparison never sees that core.
                f0 = e[1][0]
                if f0 is not None and f0[0] in ("opt", "opt_lazy"):
                    rest = tuple(e[1][1:])
                    if rest not in out:
                        out.append(rest)
                    for head in _lex_elems(f0[1], depth + 1, visiting):
                        cand = head + rest
                        if cand not in out:
                            out.append(cand)
                    out = out[:12]
                return out
            if k == "ref":
                name = e[1]
                if name in visiting:
                    return [(e,)]
                if name in _expandable:
                    target = _expandable[name]
                    nv = visiting | {name}
                    out = []
                    for tb in target:
                        vs = _lex_elems(tb, depth + 1, nv)
                        if len(target) > 1:
                            vs = [v for v in vs if len(v) == 1]
                        out.extend(vs)
                        if len(out) >= 12:
                            break
                    return out or [(e,)]
                if name in _lex_bodies:
                    ex_, he_ = _lex_bodies[name]
                    if he_ or not ex_:
                        return [(e,)]
                    nv = visiting | {name}
                    out = []
                    for tb in ex_:
                        out.extend(_lex_elems(tb, depth + 1, nv))
                        if len(out) >= 12:
                            break
                    return out or [(e,)]
                return [(e,)]
            if k == "alt":
                out = []
                for b in e[1]:
                    out.extend(_lex_elems(b, depth + 1, visiting))
                    if len(out) >= 12:
                        break
                return out
            return [(e,)]

        def _fc_lex(e, visiting=frozenset()):
            """First-character ranges of an expression (over rules_map)."""
            if e is None:
                return ([], True)
            k = e[0]
            if k == "lit":
                s = e[1] or ""
                return ([(ord(s[0]), ord(s[0]))] if s else [], True)
            if k == "class":
                return (merge_ranges(e[1]), True)
            if k == "any":
                return ([(0, 0xD7FF), (0xE000, MAX_CP)], True)
            if k == "negchar":
                r, ok = _fc_lex(e[1], visiting)
                if not ok:
                    return ([], False)
                return (complement_ranges(r), True)
            if k == "ref":
                name = e[1]
                if name in visiting or name not in _pre_rules_map:
                    return ([], False)
                body = _pre_rules_map[name]
                if body is None:
                    return ([], False)
                return _fc_lex(body, visiting | {name})
            if k in ("prop", "tokset"):
                return ([], False)
            if k in ("notlook", "eof", "pretrue"):
                return ([], True)
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                return _fc_lex(e[1], visiting)
            if k == "seq":
                out = []
                for x in e[1]:
                    r, ok = _fc_lex(x, visiting)
                    if not ok:
                        return ([], False)
                    out.extend(r)
                    if not expr_nullable(x, _pre_rules_map, visiting):
                        break
                return (merge_ranges(out), True)
            if k == "alt":
                out = []
                for x in e[1]:
                    r, ok = _fc_lex(x, visiting)
                    if not ok:
                        return ([], False)
                    out.extend(r)
                return (merge_ranges(out), True)
            if k == "label":
                return _fc_lex(e[2], visiting)
            return ([], False)

        def _single_lex(e, visiting=frozenset()):
            """True when the language of e is exactly one character."""
            if e is None:
                return False
            k = e[0]
            if k == "class":
                return bool(merge_ranges(e[1]))
            if k in ("any", "prop", "negchar"):
                return True
            if k == "lit":
                return len(e[1] or "") == 1
            if k == "alt":
                return bool(e[1]) and all(
                    _single_lex(x, visiting) for x in e[1])
            if k == "ref":
                if e[1] in visiting or e[1] not in _pre_rules_map:
                    return False
                body = _pre_rules_map[e[1]]
                return body is not None and _single_lex(body, visiting | {e[1]})
            if k in ("plus_lazy", "star_lazy"):
                return _single_lex(e[1], visiting)
            if k == "label":
                return _single_lex(e[2], visiting)
            if k == "seq":
                items = [x for x in e[1]
                         if x[0] not in ("notlook", "eof", "pretrue")]
                return len(items) == 1 and _single_lex(items[0], visiting)
            return False

        def _split_tail_nullable(seq):
            out = list(seq)
            tail = []
            while out and expr_nullable(out[-1], _pre_rules_map):
                tail.append(out.pop())
            return tuple(out), tail

        def _seq_matches_chars(elems, chars):
            """True when a sequence of single-character elements can match
            exactly the character sequence `chars` (repetitions take any
            number of their characters, options zero or one)."""
            def go(idx, ci, depth=0):
                if idx == len(elems):
                    return ci == len(chars)
                if depth > 40:
                    return False
                el = elems[idx]
                if el is None or el[0] in ("notlook", "eof", "pretrue"):
                    return go(idx + 1, ci, depth + 1)
                k = el[0]
                if k in ("star", "star_lazy", "plus", "plus_lazy"):
                    inner = el[1]
                    if not _single_lex(inner):
                        return False
                    cr, ok = _fc_lex(inner)
                    if not ok:
                        return False
                    n = 0
                    while ci + n < len(chars) and any(
                            lo <= chars[ci + n] <= hi for lo, hi in cr):
                        n += 1
                    least = 0 if k in ("star", "star_lazy") else 1
                    for take in range(n, least - 1, -1):
                        if go(idx + 1, ci + take, depth + 1):
                            return True
                    return False
                if k in ("opt", "opt_lazy"):
                    inner = el[1]
                    if _single_lex(inner):
                        cr, ok = _fc_lex(inner)
                        if (ok and cr and ci < len(chars)
                                and any(lo <= chars[ci] <= hi
                                        for lo, hi in cr)
                                and go(idx + 1, ci + 1, depth + 1)):
                            return True
                    return go(idx + 1, ci, depth + 1)
                if not _single_lex(el):
                    return False
                cr, ok = _fc_lex(el)
                if not ok or not cr or ci >= len(chars):
                    return False
                if not any(lo <= chars[ci] <= hi for lo, hi in cr):
                    return False
                return go(idx + 1, ci + 1, depth + 1)
            return go(0, 0)

        _token_extends_cache = {}

        def _token_extends(a, b):
            """True when ANTLR longest match prefers token rule `b` over
            `a`: `b` can match a proper extension of what `a` matches."""
            key = (a, b)
            if key in _token_extends_cache:
                return _token_extends_cache[key]
            result = _token_extends_uncached(a, b)
            _token_extends_cache[key] = result
            return result

        def _token_extends_uncached(a, b):
            if a == b:
                return False
            ainfo = _lex_bodies.get(a)
            binfo = _lex_bodies.get(b)
            if not ainfo or not binfo:
                return False
            aex, ahe = ainfo
            bex, bhe = binfo
            if ahe or bhe or not aex or not bex:
                return False
            a_els = []
            for br in aex:
                a_els.extend(_lex_elems(br))
            b_els = []
            for br in bex:
                b_els.extend(_lex_elems(br))
            for x in a_els:
                if not x:
                    continue
                x_core, x_tail = _split_tail_nullable(x)
                if not x_core:
                    continue
                for y in b_els:
                    if not y:
                        continue
                    y_core, y_tail = _split_tail_nullable(y)
                    # b's mandatory core starts with a's mandatory core and
                    # continues past it (FLOAT digits+ '.' vs INT digits+)
                    if (len(x_core) < len(y_core)
                            and y_core[:len(x_core)] == x_core):
                        return True
                    # same mandatory core: b's optional tail can match
                    # everything a's optional tail can plus more (FLOAT
                    # digits+ '.'? 'e'? 'pi'? vs DECIMAL digits+ 'pi'?)
                    if x_core == y_core and len(y_tail) > len(x_tail):
                        rest = list(y_tail)
                        covered = True
                        for el in x_tail:
                            if el in rest:
                                rest.remove(el)
                            else:
                                covered = False
                                break
                        if covered:
                            return True
                # a repetition / single char token and b starts with a
                # literal that a can only match a proper prefix of
                # (DECIMAL_LITERAL digits+ vs HEX_LITERAL '0x' hex+)
                x0 = x_core[0]
                rep = x0 is not None and x0[0] in (
                    "plus", "star", "plus_lazy", "star_lazy")
                if len(x_core) == 1 and x0 is not None and (
                        rep or _single_lex(x0)):
                    inner = x0[1] if rep else x0
                    if _single_lex(inner):
                        cr, ok = _fc_lex(inner)
                        if ok and cr:
                            for y in b_els:
                                if not y or y[0] is None \
                                        or y[0][0] != "lit":
                                    continue
                                lit = y[0][1] or ""
                                if len(lit) < 2:
                                    continue
                                chars = [ord(c) for c in lit]
                                if not any(lo <= chars[0] <= hi
                                           for lo, hi in cr):
                                    continue
                                # a's own nullable tail may reach the whole
                                # literal (asm8080 NAME `[A-Z?@] [A-Z0-9…]*`
                                # against REGISTER 'PC'): the literal is not
                                # a proper extension of what a matches, so
                                # ANTLR's longest match can pick either and
                                # the declaration order stands (grammars#6
                                # round 11)
                                if _seq_matches_chars(list(x_core)
                                                      + list(reversed(x_tail)),
                                                      chars):
                                    continue
                                if not rep or any(
                                        not any(lo <= c <= hi
                                                for lo, hi in cr)
                                        for c in chars[1:]):
                                    return True
            return False

        def _branch_token_ref(e):
            """The single lexer token rule a branch resolves to through
            parser wrappers, or None."""
            if e is None:
                return None
            els = _branch_elements(e)
            if not els:
                return None
            refs = set()
            for x in els:
                if len(x) != 1 or x[0] is None or x[0][0] != "ref":
                    return None
                name = x[0][1]
                if name not in _lex_bodies:
                    return None
                refs.add(name)
            if len(refs) != 1:
                return None
            return next(iter(refs))

        _lit_token_extends_cache = {}

        def _lit_token_extends(lit, tok):
            """True when token rule `tok` can match a string starting with
            `lit` that is strictly longer than `lit` (yara `('$' |
            STRING_ID)` must try STRING_ID first: STRING_ID = '$' name*)."""
            key = (lit, tok)
            if key in _lit_token_extends_cache:
                return _lit_token_extends_cache[key]
            result = _lit_token_extends_uncached(lit, tok)
            _lit_token_extends_cache[key] = result
            return result

        def _lit_token_extends_uncached(lit, tok):
            if not lit:
                return False
            info = _lex_bodies.get(tok)
            if not info:
                return False
            ex, he = info
            if he or not ex:
                return False
            for br in ex:
                for y in _lex_elems(br):
                    if not y or y[0] is None or y[0][0] != "lit":
                        continue
                    l2 = y[0][1] or ""
                    if len(l2) < len(lit) or not l2.startswith(lit):
                        continue
                    if l2 != lit:
                        return True
                    for el in y[1:]:
                        fr, ok = _fc_lex(el)
                        if ok and fr:
                            return True
            return False

        def _strip_trailing_nullable(seq):
            """Drop trailing elements that can match empty: `ID port?
            attr_list?` shadows `ID '=' ...` exactly the way a bare `ID`
            branch would."""
            out = list(seq)
            while out and expr_nullable(out[-1], _pre_rules_map):
                out.pop()
            return tuple(out)

        def _expanded_prefix(a, b):
            va = _branch_elements(a)
            vb = _branch_elements(b)
            for x in va:
                if not x:
                    continue
                # a branch whose trailing elements are nullable can stop
                # right after its non-nullable core (`node_stmt : node_id
                # attr_list?` where `node_id : id_ port?` can match just
                # `id_`, a proper prefix of `id_ '=' id_` / edge_stmt)
                cands = [x]
                core = _strip_trailing_nullable(x)
                if core and core != x:
                    cands.append(core)
                for xc in cands:
                    for y in vb:
                        if len(xc) < len(y) and y[:len(xc)] == xc:
                            extra = y[len(xc):]
                            # the longer branch must be forced to consume
                            # more: if its extra tail is nullable (e.g.
                            # function_designator = ID [arguments] vs
                            # variable = ID), it matches the shorter
                            # branch's exact text and must not be moved
                            # ahead of it.
                            if extra and all(
                                    expr_nullable(el, _pre_rules_map)
                                    for el in extra):
                                # a trailing repetition in the longer
                                # branch can consume a continuation the
                                # shorter branch leaves behind (tinyos
                                # componentsName: atom vs name_with_char =
                                # atom ('.'? ...)*); a lone optional is the
                                # algol60 variable/function_designator case
                                # that must keep its order
                                if not any(
                                        el is not None
                                        and el[0] in ("star", "star_lazy",
                                                      "plus", "plus_lazy")
                                        and not expr_nullable(el[1],
                                                              _pre_rules_map)
                                        for el in extra):
                                    continue
                            return True
            return False

        def _reorder_expanded(exprs):
            n = len(exprs)
            # before[i] = indices that must be emitted before branch i:
            # when branch i is a proper prefix of branch j (and not the
            # reverse), ANTLR predicts j; emit j before i.
            before = [set() for _ in range(n)]
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    structural = (exprs[i]
                                  and _expanded_prefix(exprs[i], exprs[j])
                                  and not _expanded_prefix(exprs[j], exprs[i]))
                    token_pref = False
                    if not structural:
                        ti = _branch_token_ref(exprs[i])
                        tj = _branch_token_ref(exprs[j])
                        if ti and tj and ti != tj \
                                and _token_extends(ti, tj) \
                                and not _token_extends(tj, ti):
                            token_pref = True
                        elif (exprs[i] and exprs[i][0] == "lit"
                              and tj and _lit_token_extends(exprs[i][1], tj)):
                            token_pref = True
                    if structural or token_pref:
                        before[i].add(j)
            placed = [False] * n
            out = []
            for _ in range(n):
                pick = None
                for i in range(n):
                    if placed[i]:
                        continue
                    if all(placed[j] for j in before[i]):
                        pick = i
                        break
                if pick is None:
                    # dependency cycle: keep the original order
                    pick = next(i for i in range(n) if not placed[i])
                placed[pick] = True
                out.append(exprs[pick])
            return out

        def is_identifier_token_name(name):
            low = name.lower()
            return (low in ("id", "ident", "identifier", "name")
                    or "ident" in low
                    or low.endswith("_id") or low.endswith("_name"))

        def strip_outer_parens(text):
            text = text.strip()
            while text.startswith("(") and text.endswith(")"):
                depth = 0
                balanced = True
                for i, ch in enumerate(text):
                    if ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth == 0 and i != len(text) - 1:
                            balanced = False
                            break
                if not balanced:
                    break
                text = text[1:-1].strip()
            return text

        def repeat_boundary(text):
            """Return the operand of the last `* ( X )` / `1* ( X )`
            repetition in `text`, or None."""
            best = None
            for m in re.finditer(r"(?:1\*|\*)\??\s*\(", text):
                start = m.end() - 1
                depth = 0
                for i in range(start, len(text)):
                    if text[i] == "(":
                        depth += 1
                    elif text[i] == ")":
                        depth -= 1
                        if depth == 0:
                            best = text[start + 1:i].strip()
                            break
            if not best:
                return None
            return strip_outer_parens(best) or None


        # ---- keyword literal token boundary --------------------------------
        # ANTLR's implicit literal tokens compete with the identifier token
        # rule by longest match: `namespace` does not tokenize from
        # `namespaceURI` (the identifier rule matches a longer token).  In
        # PARG a parser literal matches raw characters and would shadow the
        # identifier alternative (`argumentName : keyword | IDENTIFIER`).
        # Require the word literal not to be followed by a character the
        # identifier token rule can continue with.
        def _boundary_ranges(text):
            t = (text or "").strip()
            t = strip_outer_parens(t)
            if not t:
                return None
            ranges = []
            for part in t.split(" / "):
                m = re.match(r"^%x([0-9A-Fa-f]+)(?:-([0-9A-Fa-f]+))?$",
                             part.strip())
                if not m:
                    return None
                lo = int(m.group(1), 16)
                hi = int(m.group(2), 16) if m.group(2) else lo
                ranges.append((lo, hi))
            return merge_ranges(ranges) if ranges else None

        def _lex_first_class(e, visiting=frozenset()):
            """First-character ranges an expression tuple can start with
            (lexer-side; None when unknown)."""
            if e is None:
                return []
            k = e[0]
            if k == "class":
                return merge_ranges(e[1])
            if k == "lit":
                s = e[1] or ""
                return [(ord(s[0]), ord(s[0]))] if s else []
            if k == "any":
                return [(0, 0xD7FF), (0xE000, 0x10FFFF)]
            if k == "negchar":
                r_ = _lex_first_class(e[1], visiting)
                return complement_ranges(r_) if r_ else None
            if k == "alt":
                out_ = []
                for b_ in e[1]:
                    r_ = _lex_first_class(b_, visiting)
                    if r_ is None:
                        return None
                    out_.extend(r_)
                return merge_ranges(out_)
            if k == "seq":
                out_ = []
                for x_ in e[1]:
                    r_ = _lex_first_class(x_, visiting)
                    if r_ is None:
                        return None
                    out_.extend(r_)
                    if not expr_nullable(x_, _pre_rules_map):
                        break
                return merge_ranges(out_)
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                return _lex_first_class(e[1], visiting)
            if k == "ref":
                nm_ = e[1]
                if nm_ in visiting or nm_ not in _lex_bodies:
                    return None
                ex_, _he = _lex_bodies[nm_]
                out_ = []
                for b_ in ex_:
                    r_ = _lex_first_class(b_, visiting | {nm_})
                    if r_ is None:
                        return None
                    out_.extend(r_)
                return merge_ranges(out_)
            if k == "label":
                return _lex_first_class(e[2], visiting)
            if k in ("notlook", "eof", "pretrue"):
                return []
            return None

        _ident_rules = []
        for r in lexer_rules:
            if r.get("fragment"):
                continue
            rname = nm(r["name"])
            if not is_identifier_token_name(rname):
                continue
            ex_, he_ = lexer_branches[r["name"]]
            if he_ or len(ex_) != 1:
                continue
            btxt = repeat_boundary(strip_outer_parens(render(ex_[0])))
            br = _boundary_ranges(btxt)
            if not br:
                continue
            fc = _lex_first_class(ex_[0])
            if fc is None:
                fc = [(0, 0x10FFFF)]
            _ident_rules.append((merge_ranges(fc), merge_ranges(br)))

        if _ident_rules and not self.token_layer:
            _word_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
            _ib_cache = {}

            def _text_in_ranges(ch, rr):
                cp = ord(ch)
                if any(lo <= cp <= hi for lo, hi in rr):
                    return True
                if IGNORE_CASE:
                    for v in (ord(ch.lower()), ord(ch.upper())):
                        if any(lo <= v <= hi for lo, hi in rr):
                            return True
                return False

            def _ident_boundary_for(text):
                """Continuation ranges of the identifier token rules that
                can match a token starting with `text`, or None.  A rule
                whose first-character language cannot produce `text` never
                competes with the literal (gerber `NAME : [._a-z$] ...`
                cannot shadow the uppercase token literal `FS` in
                `%FSLAX46Y46*%`)."""
                if text in _ib_cache:
                    return _ib_cache[text]
                ranges = []
                for fc_, br_ in _ident_rules:
                    if not text or not _text_in_ranges(text[0], fc_):
                        continue
                    allowed = merge_ranges(list(fc_) + list(br_))
                    if all(_text_in_ranges(c, allowed) for c in text[1:]):
                        ranges.extend(br_)
                res = merge_ranges(ranges) if ranges else None
                _ib_cache[text] = res
                return res

            def _guard_word_literals(e):
                if e is None:
                    return None
                k = e[0]
                if k == "lit" and e[1] and _word_re.match(e[1]):
                    br_ = _ident_boundary_for(e[1])
                    if br_:
                        return ("seq", [e, ("notlook", ("class", br_))])
                    return e
                # A parser word literal rewritten to a reference to a
                # literal-bodied token rule (capture profile) or written as a
                # token reference directly (classic profile: mermaid
                # entityattributetype `ER_STRINGTYPE` vs `ER_NAME` on
                # `string[]`) carries the same boundary guard: ANTLR's
                # longest match gives a longer identifier token to the
                # identifier rule, not the keyword literal.
                if (k == "ref" and e[1]
                        and (_word_re.match(token_literals.get(e[1]) or ""))):
                    br_ = _ident_boundary_for(token_literals.get(e[1]))
                    if br_:
                        return ("seq", [e, ("notlook", ("class", br_))])
                    return e
                if k in ("seq", "alt"):
                    return (k, [_guard_word_literals(x) for x in e[1]])
                if k in ("opt", "opt_lazy", "star", "star_lazy",
                         "plus", "plus_lazy", "notlook", "negchar"):
                    return (k, _guard_word_literals(e[1]))
                if k == "label":
                    return ("label", e[1], _guard_word_literals(e[2]))
                return e

            for rn_, (ex_, he_) in list(parser_branches.items()):
                parser_branches[rn_] = (
                    [_guard_word_literals(b) for b in ex_], he_)

        # ---- parser literal vs longer lexer token -------------------------
        # ANTLR's implicit literal tokens lose the lexer's longest-match
        # contest to any lexer token that matches a strictly longer string
        # at the same position (pluscal `":"` vs `ASSIGN = ":="`: `x := 1`
        # never produces the implicit `:` token).  In PARG a parser literal
        # matches raw characters, and the explicit trivia padding between
        # sequence elements lets `label ":"` match `x ` + the `:` of `:=`.
        # Guard each parser literal that is a proper prefix of a default-mode
        # token rule with a negative lookahead on the token's residual after
        # the literal (`":" !( "=" )`).
        if not self.token_layer:
            parser_lits_all = []
            _pl_seen_ = set()
            for _rn_, (_ex_, _he_) in parser_branches.items():
                for _b_ in _ex_:
                    _collect_literals(_b_, parser_lits_all, _pl_seen_)
            parser_lit_set = set(parser_lits_all)

            def _lit_prefix_entries(e):
                """(literal, residual seq) pairs: matching `literal` at the
                head of a lexer token branch leaves a residual that consumes
                at least one character (the token matches strictly longer)."""
                if e is None:
                    return []
                k = e[0]
                if k == "lit":
                    s = e[1] or ""
                    return [(s[:i], (("lit", s[i:]),))
                            for i in range(1, len(s))]
                if k == "seq":
                    items = list(e[1])
                    if not items:
                        return []
                    head, rest = items[0], tuple(items[1:])
                    out = []
                    for pre, res in _lit_prefix_entries(head):
                        out.append((pre, res + rest))
                    heads = (head[1]
                             if head is not None and head[0] == "alt"
                             else [head])
                    for h in heads:
                        if h is not None and h[0] == "lit":
                            s = h[1] or ""
                            if s and rest:
                                out.append((s, rest))
                    return out
                if k == "alt":
                    out = []
                    for b in e[1]:
                        out.extend(_lit_prefix_entries(b))
                    return out
                return []

            lit_residuals = {}
            for r in lexer_rules:
                if (r.get("fragment") or r.get("mode")
                        or r.get("synthetic")):
                    continue
                ex_, _he = lexer_branches[r["name"]]
                for br in ex_:
                    for lit_, res_ in _lit_prefix_entries(br):
                        if not lit_ or lit_ not in parser_lit_set:
                            continue
                        if not res_:
                            continue
                        # the residual must consume input: a nullable
                        # residual only reaches equal-length matches, where
                        # the implicit literal wins the tie
                        if expr_nullable(("seq", list(res_)), _pre_rules_map):
                            continue
                        lit_residuals.setdefault(lit_, []).append(res_)

            if lit_residuals:
                lit_guards = {}
                for lit_, ress_ in lit_residuals.items():
                    alts_ = [r_[0] if len(r_) == 1 else ("seq", list(r_))
                             for r_ in ress_]
                    inner_ = alts_[0] if len(alts_) == 1 else ("alt", alts_)
                    lit_guards[lit_] = ("seq", [("lit", lit_),
                                                ("notlook", inner_)])

                def _guard_lit_prefixes(e):
                    if e is None:
                        return None
                    k = e[0]
                    if k == "lit" and e[1] in lit_guards:
                        return lit_guards[e[1]]
                    if k in ("seq", "alt"):
                        return (k, [_guard_lit_prefixes(x) for x in e[1]])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy"):
                        return (k, _guard_lit_prefixes(e[1]))
                    if k == "label":
                        return ("label", e[1], _guard_lit_prefixes(e[2]))
                    return e

                for rn_, (ex_, he_) in list(parser_branches.items()):
                    parser_branches[rn_] = (
                        [_guard_lit_prefixes(b) for b in ex_], he_)

        def rule_body_map():
            """raw-name -> body expr tuple or None (nullable) for nullability."""
            m = {}
            for rname, (exprs, has_empty) in parser_branches.items():
                if has_empty or not exprs:
                    m[nm(rname)] = None  # nullable
                else:
                    m[nm(rname)] = exprs[0] if len(exprs) == 1 else ("alt", exprs)
            for rname, (exprs, has_empty) in lexer_branches.items():
                if has_empty or not exprs:
                    m[nm(rname)] = None
                else:
                    m[nm(rname)] = exprs[0] if len(exprs) == 1 else ("alt", exprs)
            for mn_ in missing:
                m[nm(mn_)] = ("class", [(0, 0)])
            return m

        rules_map = {}

        def render_top(e):
            """Top-level rule body: no outer parens (bare refs for left recursion)."""
            if e is None:
                return None
            if e[0] == "seq":
                return " ".join(render(x) for x in e[1])
            if e[0] == "alt":
                return "( " + " / ".join(render_top(x) for x in e[1]) + " )"
            return render(e)

        rules_map = rule_body_map()

        def _reorder_nested(e):
            if e is None:
                return None
            k = e[0]
            if k == "alt":
                ch = [_reorder_nested(x) for x in e[1]]
                if len(ch) > 1:
                    return ("alt", _reorder_expanded(ch))
                return ch[0] if ch else None
            if k == "seq":
                return ("seq", [_reorder_nested(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy", "notlook", "negchar"):
                return (k, _reorder_nested(e[1]))
            if k == "label":
                return ("label", e[1], _reorder_nested(e[2]))
            return e

        # Reorder alternations where a bare rule-reference branch is a
        # proper prefix of a longer branch (through wrapper rules), unless
        # the rule is left-recursive: PARG's LR rewrite relies on the
        # non-recursive alternatives coming first.  Nested groups are
        # ordered the same way (`('DO'|'D') ('all'|grpnum|linenum)`).
        for rn_, (ex_, he_) in list(parser_branches.items()):
            is_lr = any(leftmost_ref(b, nm(rn_), rules_map) for b in ex_)
            if len(ex_) >= 2 and not is_lr:
                ex_ = _reorder_expanded(ex_)
            parser_branches[rn_] = ([_reorder_nested(b) for b in ex_], he_)

        def always_succeeds(e, visiting=frozenset()):
            """True when e matches at every position (opt / star / ...).

            In PEG ordered choice such a branch commits the choice, so
            every later branch is dead — and the VM's shadowed-alternative
            validation rejects a nullable branch that is not the last."""
            if e is None:
                return False
            k = e[0]
            if k in ("opt", "opt_lazy", "star", "star_lazy"):
                return True
            if k == "seq":
                return all(always_succeeds(x, visiting) for x in e[1])
            if k == "alt":
                return any(always_succeeds(x, visiting) for x in e[1])
            if k == "ref":
                nm_ = e[1]
                if nm_ in visiting or nm_ not in rules_map:
                    return False
                return always_succeeds(rules_map[nm_], visiting | {nm_})
            if k == "label":
                return always_succeeds(e[2], visiting)
            if k in ("plus", "plus_lazy"):
                return always_succeeds(e[1], visiting)
            return False

        def drop_dead_tail(branches):
            """Drop branches after the first branch that always succeeds."""
            kept = []
            for b in branches:
                kept.append(b)
                if always_succeeds(b):
                    break
            return kept

        def move_nullable_last(branches_map):
            for rname, (exprs, has_empty) in list(branches_map.items()):
                if len(exprs) < 2:
                    continue
                nonnull = [b for b in exprs if not expr_nullable(b, rules_map)]
                null_ = [b for b in exprs if expr_nullable(b, rules_map)]
                if null_ and len(nonnull) >= 1:
                    exprs = nonnull + null_
                exprs = drop_dead_tail(exprs)
                branches_map[rname] = (exprs, has_empty)

        def lower_star_choices(branches):
            """Lower a greedy-star branch in an ordered choice to the
            optional of a plus alternative.

            ANTLR adaptive prediction can take the star's zero-iteration
            case when another branch is needed (stellaris `group : '{'
            (expr* | id_) '}'`); a PEG star always succeeds, so branch
            order alone cannot express it (moving it last still commits
            the choice).  `star(X) / A` has the same language as
            `[ X+ / A ]`: the empty case becomes the optional fallback
            while the branch order ANTLR would prefer is kept."""
            ch = [lower_star_expr(b) for b in branches]
            if len(ch) < 2:
                return ch
            star_idxs = [i for i, b in enumerate(ch)
                         if b is not None and b[0] == "star"
                         and not expr_nullable(b[1], rules_map)]
            nullable_idxs = [i for i, b in enumerate(ch)
                             if expr_nullable(b, rules_map)]
            if len(star_idxs) == 1 and nullable_idxs == star_idxs:
                si = star_idxs[0]
                new = [("plus", b[1]) if i == si else b
                       for i, b in enumerate(ch)]
                return [("opt", ("alt", new))]
            return ch

        def lower_star_expr(e):
            if e is None:
                return None
            k = e[0]
            if k == "alt":
                ch = lower_star_choices(e[1])
                return ch[0] if len(ch) == 1 else ("alt", ch)
            if k == "seq":
                return ("seq", [lower_star_expr(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy", "notlook", "negchar"):
                return (k, lower_star_expr(e[1]))
            if k == "label":
                return ("label", e[1], lower_star_expr(e[2]))
            return e

        for rname, (exprs, has_empty) in list(parser_branches.items()):
            parser_branches[rname] = (lower_star_choices(exprs), has_empty)
        for rname, (exprs, has_empty) in list(lexer_branches.items()):
            lexer_branches[rname] = (lower_star_choices(exprs), has_empty)

        move_nullable_last(parser_branches)
        move_nullable_last(lexer_branches)

        # recursive nullable-last reorder for nested alternations
        def fix_nullable_alts(e):
            if e is None:
                return None
            k = e[0]
            if k == "alt":
                ch = [fix_nullable_alts(x) for x in e[1]]
                nonnull = [b for b in ch if not expr_nullable(b, rules_map)]
                null_ = [b for b in ch if expr_nullable(b, rules_map)]
                if nonnull and null_:
                    ch = nonnull + null_
                ch = drop_dead_tail(ch)
                return ("alt", ch)
            if k == "seq":
                return ("seq", [fix_nullable_alts(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy", "plus", "plus_lazy"):
                return (k, fix_nullable_alts(e[1]))
            return e

        for rname, (exprs, has_empty) in list(parser_branches.items()):
            parser_branches[rname] = ([fix_nullable_alts(b) for b in exprs], has_empty)
        for rname, (exprs, has_empty) in list(lexer_branches.items()):
            lexer_branches[rname] = ([fix_nullable_alts(b) for b in exprs], has_empty)

        # Optional backtracking: `[ X ] rest` -> `( X rest / rest )` when
        # a later element (behind nullable elements only) is the same
        # non-nullable rule reference X.  PEG's optional is possessive:
        # once X matches, a later failure never retries the skipped-X
        # case; ANTLR's adaptive prediction backtracks across the
        # alternative (tinyos compilationUnit `componentDeclaration?
        # ... componentDeclaration`, mckeeman HexCode `Hex? Hex Hex Hex
        # Hex`).  The alternative is the exact union of the optional's
        # two cases, so the accepted language is unchanged.
        #
        # The same ambiguity appears with *different* rules whose first
        # characters overlap: snobol `line : label? subject ...` where
        # label = STRING and subject = AMP? STRING — PEG commits to the
        # optional label and then fails on subject; ANTLR predicts the
        # alternative without the optional (grammars#9 round 10).  Expand
        # whenever FIRST(X) overlaps FIRST(rest) (bounded: one expansion
        # per sequence, same as the same-ref case).
        def _opt_fc(e, visiting=frozenset()):
            """First-character ranges of a parser expr (None: unknown)."""
            if e is None:
                return []
            k = e[0]
            if k == "lit":
                s = e[1] or ""
                return [(ord(s[0]), ord(s[0]))] if s else []
            if k == "class":
                return merge_ranges(e[1])
            if k == "any":
                return [(0, 0xD7FF), (0xE000, MAX_CP)]
            if k == "negchar":
                r = _opt_fc(e[1], visiting)
                return complement_ranges(r) if r else None
            if k == "ref":
                name = e[1]
                if name in visiting or name not in rules_map:
                    return None
                body = rules_map[name]
                if body is None:
                    return None
                return _opt_fc(body, visiting | {name})
            if k in ("prop", "tokset"):
                return None
            if k in ("notlook", "eof", "pretrue"):
                return []
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                return _opt_fc(e[1], visiting)
            if k == "seq":
                out = []
                for x in e[1]:
                    r = _opt_fc(x, visiting)
                    if r is None:
                        return None
                    out.extend(r)
                    if x is not None and x[0] in ("notlook", "eof",
                                                  "pretrue"):
                        continue
                    if not expr_nullable(x, rules_map, visiting):
                        break
                return merge_ranges(out)
            if k == "alt":
                out = []
                for x in e[1]:
                    r = _opt_fc(x, visiting)
                    if r is None:
                        return None
                    out.extend(r)
                return merge_ranges(out)
            if k == "label":
                return _opt_fc(e[2], visiting)
            return None

        def _opt_first_seq(items):
            out = []
            for y in items:
                if y is None:
                    continue
                r = _opt_fc(y)
                if r is None:
                    return ([], False)
                out.extend(r)
                if not expr_nullable(y, rules_map):
                    return (merge_ranges(out), True)
            return (merge_ranges(out), True)

        def _opt_overlap(a, b):
            return any(lo <= h2 and l2 <= hi
                       for lo, hi in a for l2, h2 in b)

        def expand_optional_backtrack(e):
            if e is None:
                return None
            k = e[0]
            if k == "seq":
                ch = [expand_optional_backtrack(x) for x in e[1]]
                out = []
                i = 0
                n = len(ch)
                while i < n:
                    b = ch[i]
                    if (b is not None and b[0] == "opt"
                            and b[1] is not None and b[1][0] == "ref"
                            and not expr_nullable(b[1], rules_map)
                            and i + 1 < n):
                        j = i + 1
                        matched = False
                        while j < n:
                            y = ch[j]
                            if y == b[1]:
                                matched = True
                                break
                            if not expr_nullable(y, rules_map):
                                break
                            j += 1
                        if not matched:
                            fx = _opt_fc(b[1])
                            if fx:
                                fr, okr = _opt_first_seq(ch[i + 1:])
                                if okr and fr and _opt_overlap(fx, fr):
                                    matched = True
                        if matched:
                            rest = ch[i + 1:]
                            out.append(("alt", [
                                ("seq", [b[1]] + rest),
                                ("seq", list(rest)),
                            ]))
                            i = n
                            break
                    out.append(b)
                    i += 1
                if len(out) == 1:
                    return out[0]
                return ("seq", out)
            if k == "alt":
                return ("alt", [expand_optional_backtrack(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy", "notlook", "negchar"):
                return (k, expand_optional_backtrack(e[1]))
            if k == "label":
                return ("label", e[1], expand_optional_backtrack(e[2]))
            return e

        for rname, (exprs, has_empty) in list(parser_branches.items()):
            parser_branches[rname] = (
                [expand_optional_backtrack(b) for b in exprs], has_empty)
        for rname, (exprs, has_empty) in list(lexer_branches.items()):
            lexer_branches[rname] = (
                [expand_optional_backtrack(b) for b in exprs], has_empty)

        # Greedy loop normal form: `(Y R)* Y` -> `Y (R Y)*` (and the plus
        # variant).  ANTLR's ALL(*) loop prediction refuses an iteration
        # whose completion leaves no viable continuation, while PEG's
        # repetition is possessive: `(line EOL+)* line EOL*` (asm8080 prog)
        # consumes the last line plus its EOL and then fails on the
        # required `line` at end of input.  When the repetition body
        # begins with the very expression that follows the repetition, the
        # trailing element is re-anchored first: a failed `R Y` iteration
        # rolls back its R match (PEG repetition semantics) and leaves the
        # final Y to the follow.  `(Y R)* Y` and `Y (R Y)*` generate the
        # same sequences of Ys and Rs; the rewrite only fires when Y is
        # non-nullable and the body is a sequence of at least two elements
        # starting with Y.
        greedy_loop_rewrites = [0]

        def lower_greedy_loop_follow(e):
            if e is None:
                return None
            k = e[0]
            if k == "seq":
                items = [lower_greedy_loop_follow(x) for x in e[1]]
                out = []
                i = 0
                n = len(items)
                while i < n:
                    x = items[i]
                    if (x is not None
                            and x[0] in ("star", "plus")
                            and i + 1 < n
                            and items[i + 1] is not None):
                        body = x[1]
                        y = items[i + 1]
                        if (body is not None and body[0] == "seq"
                                and len(body[1]) >= 2
                                and body[1][0] == y
                                and not expr_nullable(y, rules_map)):
                            rest_items = list(body[1][1:]) + [y]
                            greedy_loop_rewrites[0] += 1
                            out.append(y)
                            out.append((x[0], ("seq", rest_items)))
                            i += 2
                            continue
                    out.append(x)
                    i += 1
                if len(out) == 1:
                    return out[0]
                return ("seq", out)
            if k == "alt":
                return ("alt", [lower_greedy_loop_follow(x) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy", "notlook", "negchar"):
                return (k, lower_greedy_loop_follow(e[1]))
            if k == "label":
                return ("label", e[1], lower_greedy_loop_follow(e[2]))
            return e

        for rname, (exprs, has_empty) in list(parser_branches.items()):
            parser_branches[rname] = (
                [lower_greedy_loop_follow(b) for b in exprs], has_empty)
        for rname, (exprs, has_empty) in list(lexer_branches.items()):
            lexer_branches[rname] = (
                [lower_greedy_loop_follow(b) for b in exprs], has_empty)

        # ---- lexer mode simulation (grammars#6/#9) -------------------------
        # ANTLR lexer modes select which rules compete at each token and
        # `mode`/`pushMode`/`popMode` switch that set; `type()` aliases a
        # mode rule onto another token type.  PARG has per-parse state slots
        # (`set` / `switch`) but no stack.  Lower the mode machine into an
        # `__antlr_mode` slot when it is sound: flat mode transitions, or
        # push/pop with one deterministic parent mode (a `popMode` restores
        # that parent), commands uniform across a rule's alternatives, and
        # no `more` text accumulation.  Each parser-referenced token type
        # becomes a `switch` dispatcher over the mode-specific producers
        # (every rule whose own name is the type or whose `type()` names it),
        # each producer sets the slot to its target mode after matching, and
        # `skip = trivia` dispatches on the slot so mode-scoped hidden rules
        # are only active in their own mode.
        def _mode_label(m):
            return "DEFAULT_MODE" if not m else m

        def _mode_transitions(r, pop_target):
            out = []
            for a in r["alts"]:
                for cname_, cexpr_ in a["commands"]:
                    if cname_ in ("mode", "pushMode"):
                        out.append(("set", _mode_label(cexpr_)))
                    elif cname_ == "popMode":
                        out.append(("set", pop_target[r["name"]]))
            return out

        mode_plan = None
        if any(r.get("mode") for r in lexer_rules) and not self.token_layer:
            _ok = True
            _nonfrag = [r for r in lexer_rules if not r.get("fragment")]
            for r in _nonfrag:
                _cls = set()
                for a in r["alts"]:
                    _cls.add(tuple(sorted(tuple(c) for c in a["commands"])))
                if len(_cls) > 1:
                    _ok = False
                    break
            _pop_target = {}
            if _ok:
                _push_parents = {}
                _mode_entries = {}
                _pops = []
                for r in _nonfrag:
                    _src = _mode_label(r.get("mode"))
                    for a in r["alts"]:
                        for cname_, cexpr_ in a["commands"]:
                            if cname_ in ("mode", "pushMode"):
                                _tgt = _mode_label(cexpr_)
                                _mode_entries.setdefault(_tgt, set()).add(
                                    (_src, cname_))
                                if cname_ == "pushMode":
                                    _push_parents.setdefault(_tgt, set()).add(
                                        _src)
                            elif cname_ == "popMode":
                                _pops.append((r["name"], _src))
                            elif cname_ == "more":
                                _ok = False
                if _ok:
                    for _rname, _src in _pops:
                        _parents = _push_parents.get(_src, set())
                        if len(_parents) != 1:
                            _ok = False
                            break
                        _p = next(iter(_parents))
                        if _p == _src:
                            _ok = False
                            break
                        _entries = _mode_entries.get(_src, set())
                        if any(kind != "pushMode" or s != _p
                               for s, kind in _entries):
                            _ok = False
                            break
                        _pop_target[_rname] = _p
            if _ok:
                _mode_used = set(used) | set(name_map.values())
                _mode_used |= set(r["name"] for r in parser_rules + lexer_rules)
                _allocated = []

                def _m_alloc(base):
                    cand = base
                    n_ = 2
                    while cand in _mode_used:
                        cand = "%s_%d" % (base, n_)
                        n_ += 1
                    _mode_used.add(cand)
                    _allocated.append(cand)
                    return cand

                _slot = "__antlr_mode"
                while (_slot in _mode_used or _slot in RESERVED
                       or _slot in name_map or _slot in name_map.values()):
                    _slot = "_" + _slot

                _raw_of = {}
                _raw_by_emitted = {}
                for r in _nonfrag:
                    _raw = _m_alloc(nm(r["name"]) + "__raw")
                    _raw_of[r["name"]] = _raw
                    _raw_by_emitted[nm(r["name"])] = _raw

                _mode_order = ["DEFAULT_MODE"]
                for r in lexer_rules:
                    _lbl = _mode_label(r.get("mode"))
                    if _lbl not in _mode_order:
                        _mode_order.append(_lbl)
                _mode_idx = {m_: i for i, m_ in enumerate(_mode_order)}

                _producers = {}
                _trivia_by_mode = {}
                for r in _nonfrag:
                    _commands = r["alts"][0]["commands"] if r["alts"] else []
                    _mode = _mode_label(r.get("mode"))
                    _trans = _mode_transitions(r, _pop_target)
                    _is_triv = any(
                        c[0] == "skip"
                        or (c[0] == "channel" and _is_hidden_channel(c[1]))
                        for c in _commands)
                    if _is_triv:
                        _body = rules_map.get(nm(r["name"]))
                        if _body is not None and not expr_nullable(
                                _body, rules_map):
                            _trivia_by_mode.setdefault(_mode, []).append(
                                (r["name"], _trans))
                        else:
                            warnings.append({
                                "kind": "trivia",
                                "message": "nullable trivia rule %s excluded "
                                           "from skip" % nm(r["name"])})
                        continue
                    _tname = None
                    for cname_, cexpr_ in _commands:
                        if cname_ == "type":
                            _tname = cexpr_
                    if _tname is None:
                        _tname = r["name"]
                    _producers.setdefault((nm(_tname), _mode), []).append(
                        (r["name"], _trans))

                _parser_rule_names = set(nm(r["name"]) for r in parser_rules)
                _token_refs = set()
                for _rn, (_ex, _he) in parser_branches.items():
                    for _b in _ex:
                        all_refs(_b, _token_refs)
                _token_refs -= _parser_rule_names
                _nonfrag_names = set(nm(r["name"]) for r in _nonfrag)
                _producer_types = set(t for (t, m_) in _producers)
                if not parser_rules and lexer_rules:
                    # lexer-only grammar: the entry is the first lexer rule
                    _entry_tok = nm(lexer_rules[0]["name"])
                    if _entry_tok not in _producer_types:
                        _ok = False
                    else:
                        _token_refs.add(_entry_tok)
                _dispatch_types = sorted(
                    t for t in _token_refs
                    if t in _nonfrag_names or t in _producer_types)

                _helper_names = {}
                for _tname in _dispatch_types:
                    for m_ in _mode_order:
                        if (_tname, m_) in _producers:
                            _helper_names[(_tname, m_)] = _m_alloc(
                                "%s__m%s" % (_tname, _mode_idx[m_]))

                _trivia_arms = {}
                for m_ in _mode_order:
                    if _trivia_by_mode.get(m_):
                        _trivia_arms[m_] = _m_alloc(
                            "__antlr_trivia_m%s" % _mode_idx[m_])

                if _ok:
                    mode_plan = {
                        "slot": _slot,
                        "raw_of": _raw_of,
                        "raw_by_emitted": _raw_by_emitted,
                        "mode_order": _mode_order,
                        "producers": _producers,
                        "trivia_by_mode": _trivia_by_mode,
                        "dispatch_types": _dispatch_types,
                        "helper_names": _helper_names,
                        "trivia_arms": _trivia_arms,
                    }
                    used.update(_allocated)
                    warnings[:] = [w for w in warnings
                                   if w.get("kind") != "mode"]
                    conv.counts["modes_simulated"] = len(
                        set(r.get("mode") for r in lexer_rules if r.get("mode")))
                    # a `tokens { X }` type alias produced by a mode rule's
                    # `-> type(X)` command is emitted as the mode-switch
                    # dispatcher below; it is defined (not a never-match
                    # placeholder: gerber `tokens { FIELD }` + type(FIELD))
                    _md_ = set(mode_plan["dispatch_types"])
                    missing = [m for m in missing if nm(m) not in _md_]

        lines = []
        lines.append("# ANTLR4 grammar port (antlr/grammars-v4 -> PARG).")
        lines.append("# Generated by tools/antlr/antlr_to_parg.py -- edit the converter, not this file.")
        if self.captures != "none":
            lines.append("# Capture profile: %s (lexer token captures%s; parser literals -> token rules)."
                         % (self.captures,
                            " + parser rule captures" if self.captures == "semalume-cst" else ""))
            # A token rule referenced twice in one sequence is ordinary
            # structure, not an author-declared capture collision; its
            # explicit capture merges right-biased (the hand-written
            # flavor grammars carry the same opt-out).
            lines.append("# parg-lint: allow duplicate-captures")
        if self.token_layer:
            lines.append("# Token layer: the engine's additive tokens { ... } lexer (rs#1105); parser rules consume token types.")
        lines.append('grammar %s version "1.0.0" edition 2 {' % self.grammar_name)
        if mode_plan is not None:
            lines.append("  state %s: string" % mode_plan["slot"])

        # skip / trivia
        trivia_refs = []
        if self.token_layer:
            # the token layer's `skip` / hidden-channel rules live in the
            # tokens block; the parser injects no trivia at all
            pass
        elif mode_plan is not None:
            # mode-aware skip: each mode's own hidden/skip rules are
            # dispatched through the __antlr_mode slot, so a default-mode
            # whitespace rule no longer fires inside a mode whose newline is
            # a real token (mermaid ER_NL) and mode-scoped catch-alls stay
            # out of the default-mode trivia.
            for _m in mode_plan["mode_order"]:
                for _rname, _t in mode_plan["trivia_by_mode"].get(_m, []):
                    _triv = mode_plan["raw_of"][_rname]
                    if _triv not in trivia_refs:
                        trivia_refs.append(_triv)
        else:
            for r in lexer_rules:
                # Rules declared inside a `mode ...;` block are only active
                # after a lexer mode switch, which is not simulated here.
                # Folding them into the always-on skip lets catch-all mode
                # tokens (e.g. Verilog's SOURCE_TEXT =
                # ASCII_NO_SLASH_GRAVE_ACCENT+ in SOURCE_TEXT_MODE) swallow
                # arbitrary input as trivia and over-accept every example.
                if r.get("mode"):
                    continue
                for alt in r["alts"]:
                    for cname_, cexpr in alt["commands"]:
                        if cname_ == "skip":
                            if nm(r["name"]) not in trivia_refs:
                                trivia_refs.append(nm(r["name"]))
                        elif cname_ == "channel":
                            # ANTLR sends tokens on hidden channels (HIDDEN,
                            # numbered, named like WHITESPACE) where the parser
                            # never sees them; they are skipped exactly like
                            # `skip = trivia` rules. channel(ERROR) is the
                            # lexer error-recovery channel, not a hidden
                            # stream.
                            if _is_hidden_channel(cexpr):
                                if nm(r["name"]) not in trivia_refs:
                                    trivia_refs.append(nm(r["name"]))
                        elif cname_ in ("more", "type", "mode", "pushMode",
                                        "popMode"):
                            conv.counts["unsupported_commands"] = conv.counts.get(
                                "unsupported_commands", 0) + 1
                            warnings.append({"kind": "command",
                                             "message": "lexer command %s(%s) not simulated on %s"
                                                        % (cname_, cexpr, r["name"])})

            # a nullable trivia member makes the trivia repetition invalid: drop it
            kept = []
            for t in trivia_refs:
                if t in rules_map:
                    body = rules_map[t]
                    if body is None or expr_nullable(body, rules_map):
                        warnings.append({"kind": "trivia",
                                         "message": "nullable trivia rule %s excluded from skip" % t})
                        continue
                kept.append(t)
            trivia_refs = kept

        # ---- skip trivia precedence ---------------------------------------
        # ANTLR's lexer picks the longest match and breaks ties by rule
        # order; a skip / hidden-channel rule only fires when it wins that
        # contest.  PARG's `trivia` is a greedy `1*( ... )` attempt before
        # every token, so a single-character trivia member (`WS : [ \t\r\n]`,
        # the catch-all `WS : . -> skip`, `ERRCHAR : . -> channel(HIDDEN)`)
        # swallows characters an earlier token rule wins in ANTLR (an EOL /
        # NL token declared before WS; `(` before a catch-all skip).  Guard
        # such a member with a negative lookahead on every earlier token
        # rule whose first-character set overlaps: for a single-character
        # member any earlier rule that matches at all wins (longer match or
        # rule-order tie), so the guard is exact.  Multi-character skip
        # rules (comments vs `/`) win the longest match and stay unguarded.
        _FULL_CP = [(0, 0xD7FF), (0xE000, MAX_CP)]

        def _first_chars(e, visiting=frozenset(), rmap=None, tok_first=None):
            """(ranges, exact) first-character set of an expr tuple.

            exact=False when a charset property / negated set / unknown
            reference prevents an exact range computation (no guard then).
            `tok_first` overrides the first set of dispatched token-type
            references (the union over the mode producers)."""
            if rmap is None:
                rmap = rules_map
            if e is None:
                return ([], True)
            k = e[0]
            if k == "lit":
                s = e[1] or ""
                return ([(ord(s[0]), ord(s[0]))] if s else [], True)
            if k == "class":
                return (merge_ranges(e[1]), True)
            if k == "any":
                return (_FULL_CP, True)
            if k == "negchar":
                r, ok = _first_chars(e[1], visiting, rmap, tok_first)
                if not ok:
                    return ([], False)
                return (complement_ranges(r), True)
            if k == "ref":
                name = e[1]
                if tok_first is not None and name in tok_first:
                    return tok_first[name]
                if name in visiting or name not in rmap:
                    return ([], False)
                body = rmap[name]
                if body is None:
                    return ([], False)
                return _first_chars(body, visiting | {name}, rmap, tok_first)
            if k in ("prop", "tokset"):
                return ([], False)
            if k in ("notlook", "eof", "pretrue"):
                return ([], True)
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                return _first_chars(e[1], visiting, rmap, tok_first)
            if k == "seq":
                out = []
                for x in e[1]:
                    r, ok = _first_chars(x, visiting, rmap, tok_first)
                    if not ok:
                        return ([], False)
                    out.extend(r)
                    # a leading zero-width predicate (`!( keyword )` before
                    # an identifier body) matches no character, so it must
                    # not end the first-character walk
                    if x is not None and x[0] in ("notlook", "eof",
                                                  "pretrue"):
                        continue
                    if not expr_nullable(x, rmap, visiting):
                        break
                return (merge_ranges(out), True)
            if k == "alt":
                out = []
                for x in e[1]:
                    r, ok = _first_chars(x, visiting, rmap, tok_first)
                    if not ok:
                        return ([], False)
                    out.extend(r)
                return (merge_ranges(out), True)
            if k == "label":
                return _first_chars(e[2], visiting, rmap, tok_first)
            return ([], False)

        def _single_char(e, visiting=frozenset()):
            """True when the language of e is exactly one character."""
            if e is None:
                return False
            k = e[0]
            if k == "class":
                return bool(merge_ranges(e[1]))
            if k in ("any", "prop", "negchar"):
                return True
            if k == "lit":
                return len(e[1] or "") == 1
            if k == "alt":
                return bool(e[1]) and all(
                    _single_char(x, visiting) for x in e[1])
            if k == "label":
                return _single_char(e[2], visiting)
            if k == "ref":
                if e[1] in visiting or e[1] not in rules_map:
                    return False
                body = rules_map[e[1]]
                if body is None:
                    return False
                return _single_char(body, visiting | {e[1]})
            if k in ("plus_lazy", "star_lazy"):
                # an ANTLR non-greedy lexer rule matches the shortest string
                # that completes the rule: for a lazy repetition over a
                # single-character operand that is one character
                return _single_char(e[1], visiting)
            if k == "seq":
                items = [x for x in e[1]
                         if x[0] not in ("notlook", "eof", "pretrue")]
                return len(items) == 1 and _single_char(items[0], visiting)
            return False

        def _min_len(e, visiting=frozenset()):
            """Minimum characters an expr tuple can consume (None: unknown)."""
            if e is None:
                return 0
            k = e[0]
            if k == "lit":
                return len(e[1] or "")
            if k in ("class", "any", "prop", "negchar", "tokset"):
                return 1
            if k in ("notlook", "eof", "pretrue"):
                return 0
            if k == "ref":
                if e[1] in visiting or e[1] not in rules_map:
                    return None
                body = rules_map[e[1]]
                return _min_len(body, visiting | {e[1]})
            if k in ("opt", "opt_lazy", "star", "star_lazy"):
                return 0
            if k in ("plus", "plus_lazy"):
                return _min_len(e[1], visiting)
            if k == "alt":
                ms = [_min_len(x, visiting) for x in e[1]]
                if any(m is None for m in ms):
                    return None
                return min(ms) if ms else 0
            if k == "seq":
                total = 0
                for x in e[1]:
                    m = _min_len(x, visiting)
                    if m is None:
                        return None
                    total += m
                return total
            if k == "label":
                return _min_len(e[2], visiting)
            return None

        def _rule_body(raw_name):
            """The emitted token body of one lexer rule (None when empty)."""
            ex_, he_ = lexer_branches[raw_name]
            if not ex_:
                return None
            if len(ex_) == 1:
                return ex_[0]
            return ("alt", list(ex_))

        def _overlap(a, b):
            return any(lo <= h2 and l2 <= hi
                       for lo, hi in a for l2, h2 in b)

        if trivia_refs and mode_plan is None:
            trivia_set = set(trivia_refs)
            earlier_tokens = []
            trivia_guards = {}
            for r in lexer_rules:
                if r.get("fragment") or r.get("mode"):
                    continue
                rname = nm(r["name"])
                body = _rule_body(r["name"])
                nullable = lexer_branches[r["name"]][1] or (
                    body is not None
                    and expr_nullable(body, rules_map))
                if rname in trivia_set:
                    if body is not None and not nullable \
                            and _single_char(body):
                        sm, sok = _first_chars(body)
                        if sok and sm:
                            guards = []
                            for tname, tbody in earlier_tokens:
                                tf, tok = _first_chars(tbody)
                                if tok and tf and _overlap(sm, tf) \
                                        and tname not in guards:
                                    guards.append(tname)
                            if guards:
                                trivia_guards[rname] = guards
                    continue
                if body is not None and not nullable:
                    earlier_tokens.append((rname, body))

            members = []
            for t in trivia_refs:
                g = trivia_guards.get(t)
                if g:
                    alt = g[0] if len(g) == 1 else (
                        "( %s )" % " / ".join(g))
                    members.append("( !( %s ) %s )" % (alt, t))
                else:
                    members.append(t)
            trivia_src = " / ".join(members)
        else:
            trivia_src = None

        # ---- mode-scoped token precedence ---------------------------------
        # ANTLR's lexer is mode-scoped: only the rules of the active mode
        # compete, and the winner is the longest match with ties broken by
        # declaration order.  PARG references token rules directly, so a
        # mode-scoped single-character token rule (catch-all `Any`, the
        # non-greedy `.+?`, single-character punctuation) would consume
        # input ANTLR gives to another rule of the same mode (swift-fin
        # `V_VALUE : Any;` against the earlier `V_END : '}' -> popMode`;
        # arden `TEXT : .+?;` against the later longer `ADSC : ';;'`).
        # Guard each mode-scoped single-char rule with a negative lookahead
        # on the same-mode rules that win that contest: every earlier rule
        # of the mode (longest match, or declaration order on a tie) and
        # later rules whose minimum match length is at least two.  A
        # default-mode wildcard (`OTHER : .`) gets the same guard in the
        # block below: its single-character body loses to every earlier
        # rule that matches at all and to later rules matching >= 2.
        mode_token_guards = {}
        if any(r.get("mode") for r in lexer_rules):
            mode_groups = {}
            for r in lexer_rules:
                if r.get("fragment"):
                    continue
                mode_groups.setdefault(r.get("mode"), []).append(r)
            for mode_name, mrs in mode_groups.items():
                if not mode_name:
                    continue
                for idx, r in enumerate(mrs):
                    body = _rule_body(r["name"])
                    if body is None or not _single_char(body):
                        continue
                    tf, tok = _first_chars(body)
                    if not tok or not tf:
                        continue
                    guards = []
                    for j, srule in enumerate(mrs):
                        if srule is r:
                            continue
                        sbody = _rule_body(srule["name"])
                        if sbody is None or expr_nullable(sbody, rules_map):
                            continue
                        sf, sok = _first_chars(sbody)
                        if not sok or not sf or not _overlap(tf, sf):
                            continue
                        if j > idx:
                            ml = _min_len(sbody)
                            if ml is None or ml < 2:
                                continue
                        gname = nm(srule["name"])
                        if gname not in guards:
                            guards.append(gname)
                    if guards:
                        mode_token_guards[nm(r["name"])] = guards

        def _apply_mode_guard(name, body):
            guards = mode_token_guards.get(name)
            if not guards:
                return body
            alt = guards[0] if len(guards) == 1 else (
                "( %s )" % " / ".join(guards))
            return "( !( %s ) %s )" % (alt, body)

        mode_raw_branches = None
        if mode_plan is not None:
            _raw_map = mode_plan["raw_by_emitted"]

            def _rewrite_mode_refs(e):
                if e is None:
                    return None
                k = e[0]
                if k == "ref":
                    return ("ref", _raw_map.get(e[1], e[1]))
                if k in ("lit", "class", "prop", "any", "eof", "tokset"):
                    return e
                if k in ("negchar", "notlook"):
                    return (k, _rewrite_mode_refs(e[1]))
                if k in ("seq", "alt"):
                    return (k, [_rewrite_mode_refs(x) for x in e[1]])
                if k in ("opt", "opt_lazy", "star", "star_lazy",
                         "plus", "plus_lazy"):
                    return (k, _rewrite_mode_refs(e[1]))
                if k == "label":
                    return ("label", e[1], _rewrite_mode_refs(e[2]))
                return e

            mode_raw_branches = {
                rname: ([_rewrite_mode_refs(b) for b in exprs], he_)
                for rname, (exprs, he_) in lexer_branches.items()
            }
            if trivia_refs:
                _arms = []
                for _m in mode_plan["mode_order"]:
                    _arm = mode_plan["trivia_arms"].get(_m)
                    if _arm:
                        _arms.append('"%s" -> %s' % (_m, _arm))
                trivia_src = "switch %s { %s }" % (
                    mode_plan["slot"], " ".join(_arms))
            else:
                trivia_src = None
        # default-mode wildcard token precedence: an ANTLR lexer let a
        # single-character catch-all (`OTHER : .`) win only when no earlier
        # token rule matches at that character and no later rule matches
        # two or more (longest match, ties by declaration order).  In
        # PARG `OTHER` matches every character, so parser rules that use
        # it as a symbol (`symbol : OTHER`) swallow structural tokens
        # (tinyos_nesc `singleLine` eating `{`/`}`).  Guard the wildcard
        # rule with a negative lookahead on the competing default-mode
        # rules; the guard is exact because the wildcard matches exactly
        # one character.
        _full_cp = [(0, 0xD7FF), (0xE000, MAX_CP)]
        default_rules = [r for r in lexer_rules
                         if not r.get("fragment") and not r.get("mode")]
        for idx, r in enumerate(default_rules):
            body = _rule_body(r["name"])
            if body is None or not _single_char(body):
                continue
            tf, tok = _first_chars(body)
            if not tok or not tf:
                continue
            if list(merge_ranges(tf)) != list(merge_ranges(_full_cp)):
                continue
            guards = []
            for j, srule in enumerate(default_rules):
                if srule is r or srule["name"] == r["name"]:
                    continue
                sbody = _rule_body(srule["name"])
                if sbody is None or expr_nullable(sbody, rules_map):
                    continue
                sf, sok = _first_chars(sbody)
                if not sok or not sf or not _overlap(tf, sf):
                    continue
                if j > idx:
                    ml = _min_len(sbody)
                    if ml is None or ml < 2:
                        continue
                gname = nm(srule["name"])
                if gname not in guards:
                    guards.append(gname)
            if guards:
                mode_token_guards[nm(r["name"])] = guards

        if self.token_layer:
            PARSER_EOF = "EOF"
        else:
            PARSER_EOF = "[ trivia ] !( %x00-D7FF / %xE000-10FFFF )" if trivia_refs else "!( %x00-D7FF / %xE000-10FFFF )"
        LEXER_EOF = "!( %x00-D7FF / %xE000-10FFFF )"

        if trivia_refs:
            lines.append("  skip = trivia")
            lines.append("  trivia = 1*( %s )" % trivia_src)

        # rule-reference graph over rules_map, for refs_enclosing_rule
        # below: walking the rule graph recursively per guard is
        # exponential on dense grammars (SystemVerilog's 746-rule parser
        # stalled for minutes), so collect direct references once and
        # answer reachability by a reverse BFS per enclosing rule.
        def direct_refs(e, acc):
            if e is None:
                return
            k = e[0]
            if k == "ref":
                acc.add(e[1])
            elif k in ("seq", "alt"):
                for x in e[1]:
                    direct_refs(x, acc)
            elif k in ("opt", "opt_lazy", "star", "star_lazy",
                       "plus", "plus_lazy", "notlook", "negchar"):
                direct_refs(e[1], acc)
            elif k == "label":
                direct_refs(e[2], acc)

        reverse_refs = {}
        for rn_, body_ in rules_map.items():
            refs_ = set()
            direct_refs(body_, refs_)
            for ref_ in refs_:
                if ref_ in rules_map:
                    reverse_refs.setdefault(ref_, set()).add(rn_)
        reaches_cache = {}

        # First-character sets for parser guard pruning: with mode
        # simulation a parser token reference dispatches over every mode's
        # producer body, so the disjointness test sees that union.
        guard_tok_first = {}
        if mode_plan is not None:
            for _gtype in mode_plan["dispatch_types"]:
                _granges = []
                _gok = True
                _gseen = False
                for _gm in mode_plan["mode_order"]:
                    for _grname, _gt in mode_plan["producers"].get(
                            (_gtype, _gm), []):
                        _gex, _ghe = lexer_branches[_grname]
                        if _ghe or not _gex:
                            _gok = False
                            continue
                        for _gb in _gex:
                            _gr, _go = _first_chars(_gb, rmap=rules_map)
                            if not _go:
                                _gok = False
                                break
                            _granges.extend(_gr)
                            _gseen = True
                guard_tok_first[_gtype] = (
                    merge_ranges(_granges) if _gseen else [],
                    _gok and _gseen)

        # ---- adaptive-loop viability guard --------------------------------
        # ANTLR's adaptive loop prediction refuses an iteration that cannot
        # be followed by a viable continuation: abnf `concatenation :
        # repetition+` stops before the next rule's identifier because a
        # concatenation is followed by '/' or by the next rule_, never by
        # '='; PEG's repetition is possessive and swallows the identifier.
        # ANTLR decides with the actual caller context, which a rule-local
        # rewrite cannot see; the union of the follow over EVERY context is
        # a sound approximation -- an iteration whose next character starts
        # neither another iteration nor any possible follow can never
        # complete.  A trailing ambiguous repetition therefore gets the
        # and-predicate "another iteration or a follow can start":
        # `*( E !( !( [ trivia ] ( FIRST(E) / FOLLOW ) ) ) )`.
        # The rule-body map used for nullability maps a nullable rule to
        # None, which would drop every follow site inside it (a rule with an
        # empty alternative is common: `alt : x+ | ;`).  The follow walk
        # needs the real bodies.
        _fb_memo = {}

        def follow_bodies():
            if _fb_memo:
                return _fb_memo
            m = {}
            for rname_, (exprs_, _he_) in parser_branches.items():
                if exprs_:
                    m[nm(rname_)] = (exprs_[0] if len(exprs_) == 1
                                     else ("alt", list(exprs_)))
            for rname_, (exprs_, _he_) in lexer_branches.items():
                if exprs_:
                    m[nm(rname_)] = (exprs_[0] if len(exprs_) == 1
                                     else ("alt", list(exprs_)))
            for mn_ in missing:
                m.setdefault(nm(mn_), ("class", [(0, 0)]))
            _fb_memo.update(m)
            return m

        def _first_of_items(items):
            out = []
            for x in items:
                if x is None:
                    continue
                r_, ok_ = _first_chars(x, frozenset(), follow_bodies(),
                                       guard_tok_first)
                if not ok_:
                    return ([], False, False)
                out.extend(r_)
                if not expr_nullable(x, rules_map):
                    return (merge_ranges(out), True, False)
            return (merge_ranges(out), True, True)

        def _ref_sites(e, tail, acc):
            """Every rule reference in e with the items that follow it."""
            if e is None:
                return
            k = e[0]
            if k == "ref":
                acc.append((e[1], tail))
                return
            if k == "seq":
                items = e[1]
                for i, x in enumerate(items):
                    _ref_sites(x, list(items[i + 1:]) + list(tail), acc)
                return
            if k == "alt":
                for x in e[1]:
                    _ref_sites(x, tail, acc)
                return
            if k in ("opt", "opt_lazy"):
                _ref_sites(e[1], tail, acc)
                return
            if k in ("star", "star_lazy", "plus", "plus_lazy"):
                # a ref in the loop body is followed by the rest of the
                # body, then either another iteration (the body again) or
                # the loop's tail -- an optional body contributes both
                _ref_sites(e[1], [("opt", e[1])] + list(tail), acc)
                return
            if k == "label":
                _ref_sites(e[2], tail, acc)
                return

        _follow_memo = {}

        def follow_sets():
            """rule name -> character ranges that can follow it anywhere."""
            if _follow_memo:
                return _follow_memo
            fb_ = follow_bodies()
            sites = {}
            for rn_, body_ in fb_.items():
                acc_ = []
                _ref_sites(body_, [], acc_)
                sites[rn_] = acc_
            follows = {rn_: [] for rn_ in fb_}
            for _ in range(200):
                changed = False
                for rn_, occs in sites.items():
                    for ref_, tail_ in occs:
                        if ref_ not in follows:
                            continue
                        r_, ok_, nullable_ = _first_of_items(tail_)
                        if not ok_:
                            continue
                        add = list(r_)
                        if nullable_:
                            add.extend(follows.get(rn_, []))
                        if add:
                            new = merge_ranges(list(follows[ref_]) + add)
                            if new != follows[ref_]:
                                follows[ref_] = new
                                changed = True
                if not changed:
                    break
            _follow_memo.update(follows)
            return follows

        # parser rules
        EOF_EXPR = PARSER_EOF
        parser_final = []
        for r in parser_rules:
            name = nm(r["name"])
            exprs, has_empty = parser_branches[r["name"]]
            is_lr = any(leftmost_ref(b, name, rules_map) for b in exprs)
            if is_lr:
                # The compiler's nullable? over-approximates through recursive
                # refs (a leftmost cycle yields EPS), which makes a left-
                # recursive suffix that references another recursive rule look
                # nullable. Append an always-true zero-width predicate to each
                # left-recursive branch so the suffix is visibly non-nullable.
                marked = []
                for b in exprs:
                    if leftmost_ref(b, name, rules_map) and b[0] == "seq":
                        marked.append(("seq", list(b[1]) + [("pretrue",)]))
                    else:
                        marked.append(b)
                exprs = marked
            if trivia_refs and exprs:
                # PARG's skip injection only wraps sequence children and bare
                # terminals: a repetition over a bare rule reference or token
                # (`1*( symbol )`, `1*( TEXT )`) and an alternative of bare
                # refs never get a leading skip, so no whitespace is skipped
                # between iterations.  ANTLR skips hidden tokens before every
                # token, so make the trivia explicit: prefix each parser
                # alternative and each repetition body with an optional
                # trivia match.  Left-recursive alternatives must keep their
                # bare self reference first (PARG's LR rewrite) so the trivia
                # goes right after it -- which is also the start of the
                # rewrite's repetition suffix.
                def _pad_tokens(e):
                    """Explicit optional trivia before every consuming element
                    of a sequence inside a repetition body.

                    PARG's skip injection does not descend into a repetition
                    nested in a repetition body (the outer Repetition case
                    rebuilds its body's sequence without re-processing the
                    nested repetition), so `(',' item)*` inside an optional
                    lost the skip between the comma and `item` (mermaid
                    `ER_KEY (ER_COMMA ER_KEY)*`; yara meta/strings).  Pad
                    sequences the compiler will not reach; lookahead
                    predicates keep their raw-next-character contract."""
                    if e is None:
                        return None
                    k = e[0]
                    if k in ("notlook", "eof", "pretrue"):
                        return e
                    if k == "seq":
                        out = []
                        for x in e[1]:
                            x = _pad_tokens(x)
                            if x is None:
                                out.append(x)
                                continue
                            if x[0] in ("notlook", "eof", "pretrue"):
                                out.append(x)
                                continue
                            if x == ("opt", ("ref", "trivia")):
                                out.append(x)
                                continue
                            if (x[0] == "seq" and x[1]
                                    and x[1][0] == ("opt", ("ref", "trivia"))):
                                out.append(x)
                            else:
                                out.append(("seq", [("opt", ("ref", "trivia")),
                                                     x]))
                        return ("seq", out)
                    if k == "alt":
                        return ("alt", [_pad_tokens(x) for x in e[1]])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy"):
                        return (k, _pad_tokens(e[1]))
                    if k == "label":
                        return ("label", e[1], _pad_tokens(e[2]))
                    return e

                def with_trivia(e, skip_lead=False, nested=False):
                    if e is None:
                        return None
                    k = e[0]
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy"):
                        inner = _pad_tokens(with_trivia(e[1], skip_lead=True, nested=True))
                        return (k, ("seq", [("opt", ("ref", "trivia")), inner]))
                    if k == "lit":
                        # PARG's automatic skip injection does not reach a
                        # literal terminal inside an optional/repetition
                        # body (`(',' '[' attributeValuePairs ']')?`
                        # loses the space after the comma in prov-n); a
                        # parser literal is an implicit ANTLR token, so it
                        # gets the same hidden-token skip as a rule ref.
                        if not e[1] or skip_lead or not nested:
                            return e
                        return ("seq", [
                            ("opt", ("ref", "trivia")), e])
                    if k == "seq":
                        return (k, [
                            with_trivia(x, skip_lead=(skip_lead and i == 0),
                                        nested=nested)
                            for i, x in enumerate(e[1])])
                    if k == "alt":
                        # PARG's automatic skip injection reaches a
                        # sequence child alt, but not an alt inside a
                        # repetition body (`string_id_list : (STRING_ID |
                        # STRING_WILD) (',' (STRING_ID | STRING_WILD))*`
                        # loses the space after the comma).  Give the alt
                        # its own optional trivia prefix unless the
                        # enclosing wrapper already supplied one.
                        ch = [with_trivia(x, skip_lead=True, nested=True)
                              for x in e[1]]
                        if skip_lead:
                            return ("alt", ch)
                        return ("seq", [
                            ("opt", ("ref", "trivia")), ("alt", ch)])
                    if k == "label":
                        return ("label", e[1],
                                with_trivia(e[2], skip_lead, nested))
                    return e

                repaired = []
                for b in exprs:
                    if leftmost_ref(b, name, rules_map):
                        if (b is not None and b[0] == "seq" and b[1]
                                and b[1][0][0] == "ref"
                                and b[1][0][1] == name):
                            rest = [with_trivia(x, skip_lead=(i == 0))
                                    for i, x in enumerate(b[1][1:])]
                            repaired.append(("seq",
                                             [b[1][0], ("opt", ("ref", "trivia"))]
                                             + rest))
                        else:
                            repaired.append(b)
                    else:
                        repaired.append(("seq",
                                         [("opt", ("ref", "trivia")),
                                          with_trivia(b, skip_lead=True)]))
                # A rule whose whole body is a lazy repetition keeps the
                # bare repetition as its body: PARG's continuation-aware
                # lazy repetition resolves the rule reference on the
                # spine (`lazy_spine` walks Entity/Named wrappers), and a
                # leading `[ trivia ]` sequence wrapper hides it (xyz
                # desc `.*?` followed by EOL at the caller).  The
                # repetition body already carries its own trivia prefix
                # for every iteration; a zero-iteration match leaves the
                # continuation to skip.
                if len(repaired) == 1 and not is_lr:
                    rb = repaired[0]
                    if (rb is not None and rb[0] == "seq"
                            and len(rb[1]) == 2
                            and rb[1][0] == ("opt", ("ref", "trivia"))):
                        wt = rb[1][1]
                        if (wt is not None and wt[0] in (
                                "opt_lazy", "star_lazy", "plus_lazy")
                                and wt[1] is not None
                                and wt[1][0] == "seq"
                                and wt[1][1]
                                and wt[1][1][0] == ("opt", ("ref", "trivia"))):
                            repaired = [wt]
                exprs = repaired

                reaches = reaches_cache.get(name)
                if reaches is None:
                    # every rule that can reference `name` directly or
                    # transitively in the static rule-reference graph
                    reaches = {name}
                    stack = [name]
                    while stack:
                        cur = stack.pop()
                        for prev in reverse_refs.get(cur, ()):
                            if prev not in reaches:
                                reaches.add(prev)
                                stack.append(prev)
                    reaches_cache[name] = reaches

                def refs_enclosing_rule(e):
                    """True when e references the enclosing rule `name`,
                    directly or transitively through rules_map.  A guard
                    `!( Y )` over such a Y closes a reference cycle inside
                    the rule, which the compiler's left-recursion detector
                    rejects."""
                    if e is None:
                        return False
                    k = e[0]
                    if k == "ref":
                        return e[1] in reaches
                    if k in ("seq", "alt"):
                        return any(refs_enclosing_rule(x) for x in e[1])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy", "notlook", "negchar"):
                        return refs_enclosing_rule(e[1])
                    if k == "label":
                        return refs_enclosing_rule(e[2])
                    return False

                def _strip_lead_trivia(e):
                    while (e is not None and e[0] == "seq" and e[1]
                           and e[1][0] == ("opt", ("ref", "trivia"))):
                        rest = e[1][1:]
                        if not rest:
                            return None
                        e = rest[0] if len(rest) == 1 else ("seq", rest)
                    return e

                def _has_zero_pred(e):
                    if e is None:
                        return False
                    k = e[0]
                    if k in ("notlook", "eof", "pretrue"):
                        return True
                    if k in ("seq", "alt"):
                        return any(_has_zero_pred(x) for x in e[1])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy", "negchar"):
                        return _has_zero_pred(e[1])
                    if k == "label":
                        return _has_zero_pred(e[2])
                    return False

                def guard_loops(e):
                    """Guard a repetition with `!next` when a non-nullable item
                    follows it in a sequence: ANTLR adaptive prediction stops
                    X* where the following element starts, but PEG's
                    repetition is possessive and would swallow it.  Skip the
                    guard when `next` can reach the enclosing rule: the
                    lookahead would make the rule self-referential and the
                    compiler rejects the cycle as left recursion.  Also skip
                    it when the repetition body's and `next`'s exact
                    first-character sets are disjoint: the body cannot match
                    at the position `next` starts, so the possessive
                    repetition already stops there -- and avoiding a
                    needless lookahead keeps state-mutating token dispatchers
                    out of lookahead (where a memoized replay would skip
                    their slot write)."""
                    if e is None:
                        return None
                    k = e[0]
                    if k == "seq":
                        items = [guard_loops(x) for x in e[1]]
                        out = []
                        for i, x in enumerate(items):
                            if (i + 1 < len(items) and x is not None
                                    and x[0] in ("star", "star_lazy",
                                                 "plus", "plus_lazy")
                                    and items[i + 1] is not None
                                    and not expr_nullable(items[i + 1], rules_map)
                                    and not refs_enclosing_rule(items[i + 1])):
                                y = items[i + 1]
                                if (y is not None and y[0] == "seq"
                                        and len(y[1]) == 2
                                        and y[1][0] == ("opt", ("ref", "trivia"))):
                                    y = y[1][1]
                                body = x[1]
                                _bx = _strip_lead_trivia(body)
                                _by = _strip_lead_trivia(y)
                                if (not _has_zero_pred(_bx)
                                        and not _has_zero_pred(_by)
                                        and not expr_nullable(
                                            _bx, rules_map)):
                                    _fx, _okx = _first_chars(
                                        _bx, tok_first=guard_tok_first)
                                    _fy, _oky = _first_chars(
                                        _by, tok_first=guard_tok_first)
                                    if (_okx and _oky and _fx and _fy
                                            and not _overlap(_fx, _fy)):
                                        out.append(x)
                                        continue
                                if body is not None and body[0] == "seq":
                                    bp = list(body[1])
                                    if (bp and bp[0][0] == "opt"
                                            and bp[0][1] == ("ref", "trivia")):
                                        body = ("seq", [bp[0], ("notlook", y)]
                                                + bp[1:])
                                    else:
                                        body = ("seq", [("notlook", y)] + bp)
                                else:
                                    body = ("seq", [("notlook", y), body])
                                out.append((x[0], body))
                            else:
                                out.append(x)
                        return ("seq", out)
                    if k == "alt":
                        return ("alt", [guard_loops(x) for x in e[1]])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy"):
                        return (k, guard_loops(e[1]))
                    if k == "label":
                        return ("label", e[1], guard_loops(e[2]))
                    return e

                exprs = [guard_loops(b) for b in exprs]

                def viable_loops(e, tail=()):
                    """Attach the adaptive-loop viability guard to a trailing
                    repetition whose body's first characters overlap the
                    repetition's follow (see follow_sets above).

                    `tail` carries the elements that follow `e` in the
                    enclosing context (a sibling sequence's rest, then the
                    nullable remainder of every enclosing sequence), so the
                    follow of a loop nested in an optional is the real local
                    follow, not just the rule's global one."""
                    if e is None:
                        return None
                    k = e[0]
                    if k == "seq":
                        raw = list(e[1])
                        items = [viable_loops(x, tuple(raw[i + 1:]) + tuple(tail))
                                 for i, x in enumerate(raw)]
                        out = []
                        for i, x in enumerate(items):
                            rest = [y for y in items[i + 1:] if y is not None]
                            trailing = all(expr_nullable(y, rules_map)
                                           for y in rest)
                            if (x is not None
                                    and x[0] in ("star", "plus")
                                    and trailing):
                                body = x[1]
                                bx = _strip_lead_trivia(body)
                                if (body is not None and bx is not None
                                        and not expr_nullable(body,
                                                              rules_map)
                                        and not _has_zero_pred(bx)):
                                    fb, okb = _first_chars(
                                        bx, frozenset(), follow_bodies(),
                                        guard_tok_first)
                                    tail_items = (rest
                                                  + [y for y in tail
                                                     if y is not None])
                                    fr, okr, nullable_r = _first_of_items(
                                        tail_items)
                                    if okb and fb and okr:
                                        follow = list(fr)
                                        if nullable_r:
                                            follow.extend(
                                                follow_sets().get(name, []))
                                        follow = merge_ranges(follow)
                                        ranges = merge_ranges(
                                            list(fb) + list(follow))
                                        # the guard must be able to reject a
                                        # character: when FIRST/body and the
                                        # follow already cover every valid
                                        # code point (`desc : .*` before
                                        # EOL) it is vacuous, and the loop
                                        # must stay exactly as it was
                                        if (follow and _overlap(fb, follow)
                                                and strip_surrogates(
                                                    complement_ranges(ranges))):
                                            guard = ("alt", [
                                                ("class", ranges),
                                                ("eof",)])
                                            if trivia_refs:
                                                guard = ("seq", [
                                                    ("opt", ("ref", "trivia")),
                                                    guard])
                                            # `!( !( X ) )` is PEG's
                                            # and-predicate
                                            body2 = ("seq", [
                                                body,
                                                ("notlook",
                                                 ("notlook", guard))])
                                            out.append((x[0], body2))
                                            continue
                            out.append(x)
                        return ("seq", out)
                    if k == "alt":
                        return ("alt", [viable_loops(x, tail) for x in e[1]])
                    if k in ("opt", "opt_lazy"):
                        return (k, viable_loops(e[1], tail))
                    if k in ("star", "star_lazy", "plus", "plus_lazy"):
                        # another iteration may start with the body itself
                        return (k, viable_loops(e[1],
                                                (e[1],) + tuple(tail)))
                    if k == "label":
                        return ("label", e[1],
                                viable_loops(e[2], tail))
                    return e

                exprs = [viable_loops(b) for b in exprs]

                def flatten_seq(e):
                    if e is None:
                        return None
                    if e[0] == "seq":
                        out = []
                        for x in e[1]:
                            fx = flatten_seq(x)
                            if fx is not None and fx[0] == "seq":
                                out.extend(fx[1])
                            else:
                                out.append(fx)
                        return ("seq", out)
                    if e[0] == "alt":
                        return ("alt", [flatten_seq(x) for x in e[1]])
                    if e[0] in ("opt", "opt_lazy"):
                        return (e[0], flatten_seq(e[1]))
                    if e[0] in ("star", "star_lazy", "plus", "plus_lazy"):
                        return (e[0], flatten_seq(e[1]))
                    if e[0] == "label":
                        return ("label", e[1], flatten_seq(e[2]))
                    return e

                exprs = [flatten_seq(b) for b in exprs]

                _TRIV = ("opt", ("ref", "trivia"))

                def strip_dup_trivia(e):
                    if e is None:
                        return None
                    k = e[0]
                    if k == "seq":
                        out = []
                        for x in e[1]:
                            x = strip_dup_trivia(x)
                            if x == _TRIV and out and out[-1] == _TRIV:
                                continue
                            out.append(x)
                        if len(out) == 1:
                            return out[0]
                        return ("seq", out)
                    if k == "alt":
                        return ("alt", [strip_dup_trivia(x) for x in e[1]])
                    if k in ("opt", "opt_lazy", "star", "star_lazy",
                             "plus", "plus_lazy"):
                        return (k, strip_dup_trivia(e[1]))
                    if k == "label":
                        return ("label", e[1], strip_dup_trivia(e[2]))
                    return e

                exprs = [strip_dup_trivia(b) for b in exprs]
            parser_final.append((name, exprs, has_empty, is_lr))

        capture_parser = self.captures == "semalume-cst" and not self.token_layer

        def render_parser_body(name, exprs, has_empty, is_lr):
            def render_branch(b):
                txt = render_top(b)
                # a left-recursive rule cannot wrap its whole body (PARG
                # rejects a capture around the recursive alternative), so
                # capture each non-recursive alternative instead
                if capture_parser and is_lr and not leftmost_ref(b, name, rules_map):
                    return "( %s ) as %s" % (txt, name)
                return txt

            if not exprs:
                body = EPS_EXPR
            elif has_empty and not is_lr:
                rendered = [render_top(b) for b in exprs]
                body = "[ " + " / ".join(rendered) + " ]"
            elif has_empty:
                rendered = [render_branch(b) for b in exprs]
                rendered.append(EPS_EXPR)
                body = rendered[0] if len(rendered) == 1 else " / ".join(rendered)
            else:
                rendered = [render_branch(b) for b in exprs]
                body = rendered[0] if len(rendered) == 1 else " / ".join(rendered)
            if capture_parser and not is_lr:
                body = "( %s ) as %s" % (body, name)
            return body

        # ---- caller-context lookahead for the ordered-choice class -------
        # ANTLR resolves a parser rule's alternatives with ALL(*) adaptive
        # prediction: an alternative is chosen for the FOLLOW the call site
        # provides, so the same rule takes different alternatives for the
        # same next token depending on where it was invoked (round 11's
        # datum: asm8080 `argument`; scotty `digits` must stop before the
        # caller's next prefix_exp).  PEG's ordered choice commits to the
        # first alternative that matches locally, and the rule-local guards
        # of the earlier rounds only close the cases whose lookahead is a
        # function of the rule itself.
        #
        # The lowering adds the caller follow as a fixed one-character
        # lookahead predicate (the same shape as the adaptive-loop viability
        # guard): for an ambiguous rule -- >= 2 alternatives with overlapping
        # first-character sets -- every alternative is guarded with
        # `&( [ trivia ] FOLLOW_CLASS )` and the unguarded alternatives are
        # kept as the fallback:
        #
        #   R = A1 &F / A2 &F / ... / An &F / A1 / A2 / ... / An
        #
        # FOLLOW_CLASS is the union over every caller context of the
        # first-character set that can follow the rule in the ENTIRE rule
        # graph (the same follow walk the viability guard uses: tails
        # continued through nullable rules and loop bodies).  The union is
        # a sound over-approximation of the site-specific follows: a viable
        # alternative's next character is always in the class, so the guard
        # can only *reject* an alternative the input cannot continue after
        # -- and the unguarded fallback restores the plain ordered choice
        # whenever every guarded alternative was rejected (end of input in
        # particular: EOF is never in the class, which is what lets an
        # alternative that runs to EOF lose to a viable shorter one).
        #
        # An exact per-context copy of the rule (one copy per distinct
        # caller follow, `A1 &F_ctx / ... / R`) was measured and rejected:
        # the contexts multiply through recursion and nullable chains
        # (scotty: 37 copies for a 9-rule grammar; asm8080 did not convert
        # in a minute) for no discrimination the first-character class does
        # not already give.  Left-recursive rules are never guarded: PARG's
        # left-recursion rewrite relies on their alternative order, and the
        # precedence decision is the tracked `adaptive-prediction` gap.
        caller_lookahead_report = {"rules": 0, "alternatives": 0,
                                   "ambiguous_rules": 0,
                                   "token_ambiguous_rules": 0,
                                   "lr_ambiguous_rules": 0,
                                   "skipped_alternatives": 0,
                                   "distributed_branches": 0}
        guard_distributed = [0]
        choice_lookahead = {"ambiguous": [], "guarded": [],
                            "token_ambiguous": [], "lr_ambiguous": []}
        if CALLER_LOOKAHEAD and not capture_parser and len(parser_final) > 1:
            pref_ = self.preferred_entry
            if pref_ and any(r["name"] == pref_ for r in parser_rules):
                entry_name_ = nm(pref_)
            elif parser_rules:
                entry_name_ = nm(parser_rules[0]["name"])
            else:
                entry_name_ = None
            token_names_ = {nm(r["name"]) for r in lexer_rules}
            follows_ = follow_sets()

            def _no_trivia(x_):
                while (x_ is not None and x_[0] == "seq" and x_[1]
                       and x_[1][0] == ("opt", ("ref", "trivia"))):
                    rest_ = x_[1][1:]
                    if not rest_:
                        return None
                    x_ = rest_[0] if len(rest_) == 1 else ("seq", rest_)
                return x_

            def _overlap_pairs(exprs_):
                """Pairs of alternatives sharing a first character (the
                decisions PEG must make locally and ANTLR predicts)."""
                if len(exprs_) < 2:
                    return []
                fcs_ = []
                for b_ in exprs_:
                    r_, ok_ = _first_chars(
                        _no_trivia(b_), tok_first=guard_tok_first)
                    if not ok_:
                        return []
                    fcs_.append(r_)
                return [(i_, j_) for i_ in range(len(fcs_))
                        for j_ in range(i_ + 1, len(fcs_))
                        if fcs_[i_] and fcs_[j_]
                        and _overlap(fcs_[i_], fcs_[j_])]

            def _is_token_pair(exprs_, pairs_):
                """True when an overlapping pair are both token references
                (through single-branch wrapper rules): ANTLR's LEXER decides
                them by longest match, no parser-level prediction can."""
                for i_, j_ in pairs_:
                    a_ = _branch_token_ref(_no_trivia(exprs_[i_]))
                    b_ = _branch_token_ref(_no_trivia(exprs_[j_]))
                    if a_ is not None and b_ is not None and a_ != b_:
                        return True
                return False

            for (name_, exprs_, has_empty_, is_lr_) in parser_final:
                if len(exprs_) < 2 or name_ == entry_name_:
                    continue
                if is_lr_:
                    # PARG's left-recursion rewrite keeps the alternative
                    # order: a precedence decision, not a follow decision.
                    # FIRST of a self-referential alternative is not
                    # computable, so the overlap is asked of the anchor
                    # (non-recursive) alternatives only.
                    anchors_ = [b_ for b_ in exprs_
                                if not leftmost_ref(b_, name_, rules_map)]
                    if _overlap_pairs(anchors_):
                        choice_lookahead["lr_ambiguous"].append(name_)
                    continue
                pairs_ = _overlap_pairs(exprs_)
                if not pairs_:
                    continue
                choice_lookahead["ambiguous"].append(name_)
                if _is_token_pair(exprs_, pairs_):
                    choice_lookahead["token_ambiguous"].append(name_)

            guardable_ = []
            for idx_, (name_, exprs_, has_empty_, is_lr_) in enumerate(
                    parser_final):
                if is_lr_ or name_ == entry_name_ or len(exprs_) < 2:
                    continue
                if name_ not in choice_lookahead["ambiguous"]:
                    continue
                fr_ = strip_surrogates(merge_ranges(list(follows_.get(name_, []))))
                if not fr_:
                    continue
                # a follow class that already covers every code point can
                # never reject: skip the vacuous guard
                if not strip_surrogates(complement_ranges(fr_)):
                    continue
                guardable_.append((idx_, name_, exprs_, has_empty_, is_lr_, fr_))
            # the fallback doubles every guarded alternative, and PARG's
            # compile time grows faster than the alternative count: a dense
            # grammar (asm_nasm 2556 alternatives over 118 rules, sql_tsql
            # 2048) would take minutes to compile for lookahead the class
            # cannot sharpen there, so the whole unit is left unguarded
            if sum(len(g_[2]) for g_ in guardable_) > MAX_LK_ALTERNATIVES:
                caller_lookahead_report["skipped_alternatives"] = sum(
                    len(g_[2]) for g_ in guardable_)
                guardable_ = []
            for (idx_, name_, exprs_, has_empty_, is_lr_, fr_) in guardable_:
                guard_ = ("alt", [("class", fr_), ("eof",)])
                if trivia_refs:
                    guard_ = ("seq", [("opt", ("ref", "trivia")), guard_])

                def _guard_branch(b_):
                    # distribute the guard over a nested alternation: an
                    # expansion such as optional backtracking
                    # (`( X rest / rest )`) must be able to fall through to
                    # a later branch when the earlier one's follow cannot
                    # continue (asm8080 line `lbl? (directive ...)` — the
                    # `lbl rest` branch ends before a comma, the `rest`
                    # branch completes the directive)
                    if b_ is not None and b_[0] == "alt":
                        guard_distributed[0] += 1
                        return ("alt", [_guard_branch(br_) for br_ in b_[1]])
                    return ("seq", [b_, ("notlook", ("notlook", guard_))])

                guarded_ = [_guard_branch(b_) for b_ in exprs_]
                parser_final[idx_] = (name_, guarded_ + list(exprs_),
                                      has_empty_, is_lr_)
                caller_lookahead_report["rules"] += 1
                caller_lookahead_report["alternatives"] += len(exprs_)
                choice_lookahead["guarded"].append(name_)
        caller_lookahead_report["ambiguous_rules"] = len(
            choice_lookahead["ambiguous"])
        caller_lookahead_report["token_ambiguous_rules"] = len(
            choice_lookahead["token_ambiguous"])
        caller_lookahead_report["lr_ambiguous_rules"] = len(
            choice_lookahead["lr_ambiguous"])
        caller_lookahead_report["distributed_branches"] = guard_distributed[0]
        choice_lookahead["guarded"] = sorted(choice_lookahead["guarded"])

        # ---- continuation-viability guard (rs#1210) ----------------------
        # ANTLR's ALL(*) adaptive prediction resolves a loop/optional/choice
        # decision by the continuation the parse context provides; PEG
        # commits possessively.  `~` (the engine Atom::Viable) is the
        # exact predicate "the enclosing continuation — the pending tail of
        # every enclosing sequence and repetition up to the root — can
        # complete the parse from here".  It is attached (a) after a greedy
        # repetition body or an optional body whose first characters
        # overlap its follow (the follow is the local tail plus the rule's
        # UNION follow), and (b) after each alternative of an ambiguous
        # ordered choice, with the unguarded alternatives kept as the
        # fallback so the accepted language is unchanged.  The engine's
        # continuation-frame stack is exact over the parse context, not the
        # static union over-approximation; grammars with lazy repetitions
        # (the lazy-spine sequence path keeps no frames) and the token-layer
        # / semalume profiles keep the old lowering.  Alternatives of a
        # mutually recursive rule (an SCC of two or more rules, e.g.
        # creole's 22-way `markup`) are left unguarded: the probe would
        # backtrack through the cycle, and the loop/optional guards carry
        # the decisions there (a directly self-recursive rule keeps them).
        viable_attached = {"rules": 0, "alternatives": 0, "loops": 0,
                           "optionals": 0, "skipped": 0,
                           "mutual_skipped": 0}

        def _rule_refs(e_, acc_):
            if e_ is None:
                return
            k_ = e_[0]
            if k_ == "ref":
                acc_.add(e_[1])
            elif k_ in ("seq", "alt"):
                for y_ in e_[1]:
                    _rule_refs(y_, acc_)
            elif k_ in ("opt", "opt_lazy", "star", "star_lazy", "plus",
                        "plus_lazy", "notlook", "negchar"):
                _rule_refs(e_[1], acc_)
            elif k_ == "label":
                _rule_refs(e_[2], acc_)

        def _has_lazy(e):
            if e is None:
                return False
            k = e[0]
            if k in ("lazy_rep", "lazy_opt", "star_lazy", "plus_lazy",
                     "opt_lazy"):
                return True
            if k in ("seq", "alt"):
                return any(_has_lazy(x) for x in e[1])
            if k in ("opt", "star", "plus", "notlook", "negchar"):
                return _has_lazy(e[1])
            if k == "label":
                return _has_lazy(e[2])
            return False

        # Only the parser rules matter for the continuation-frame path: a
        # lexer rule's own lazy repetition lives inside its atomic rule
        # body sequence (its own sequence, with no viability guard in it),
        # while a parser-rule sequence that carries a lazy spine would take
        # the lazy-spine path without frame bookkeeping.
        grammar_has_lazy = any(
            _has_lazy(x)
            for (_, exprs_, _he_, _lr_) in parser_final for x in exprs_
        )
        viable_ok = (VIABLE_GUARD and not self.token_layer
                     and self.captures == "none"
                     and not grammar_has_lazy)
        # Rules in a mutual-recursion cycle (SCC of two or more rules).
        # Guarding the alternatives of such a rule makes the continuation
        # probe backtrack through the cycle (creole's 22-way `markup`
        # rule: exponential), and the loop/optional guards already carry
        # the decisions there; a directly self-recursive rule (scotty's
        # `digits`) keeps its alternative guards.
        mutual_rules = set()
        _names = [n_ for (n_, ex_, _he_, _lr_) in parser_final if ex_]
        _refs = {}
        for (n_, ex_, _he_, _lr_) in parser_final:
            acc_ = set()
            for b_ in ex_:
                _rule_refs(b_, acc_)
            _refs[n_] = acc_ & set(_names)
        _INDEX = {}
        _LOW = {}
        _ON = []
        _COUNTER = [0]

        def _strong(v_):
            _INDEX[v_] = _LOW[v_] = _COUNTER[0]
            _COUNTER[0] += 1
            _ON.append(v_)
            for w_ in _refs.get(v_, ()):
                if w_ not in _INDEX:
                    _strong(w_)
                    _LOW[v_] = min(_LOW[v_], _LOW[w_])
                elif w_ in _ON:
                    _LOW[v_] = min(_LOW[v_], _INDEX[w_])
            if _LOW[v_] == _INDEX[v_]:
                comp_ = []
                while True:
                    w_ = _ON.pop()
                    comp_.append(w_)
                    if w_ == v_:
                        break
                if len(comp_) > 1:
                    mutual_rules.update(comp_)

        for _v in _names:
            if _v not in _INDEX:
                _strong(_v)

        if viable_ok:
            def _vstrip_trivia(x_):
                """Strip the explicit `[ trivia ]` refs the trivia injection
                wraps around elements, recursively through the wrappers, so
                the first set is computed over the consuming elements only."""
                if x_ is None:
                    return None
                k_ = x_[0]
                if k_ == "seq":
                    items_ = []
                    for y_ in x_[1]:
                        if y_ is None or y_ == ("opt", ("ref", "trivia")) \
                                or y_ == ("ref", "trivia"):
                            continue
                        z_ = _vstrip_trivia(y_)
                        if z_ is not None:
                            items_.append(z_)
                    if not items_:
                        return None
                    if len(items_) == 1:
                        return items_[0]
                    return ("seq", items_)
                if k_ in ("opt", "opt_lazy", "star", "star_lazy", "plus",
                          "plus_lazy"):
                    inner_ = _vstrip_trivia(x_[1])
                    return None if inner_ is None else (k_, inner_)
                if k_ == "alt":
                    return ("alt", [z_ for z_ in
                                    (_vstrip_trivia(y_) for y_ in x_[1])
                                    if z_ is not None])
                if k_ == "label":
                    inner_ = _vstrip_trivia(x_[2])
                    return None if inner_ is None else ("label", x_[1], inner_)
                if k_ in ("notlook", "negchar"):
                    inner_ = _vstrip_trivia(x_[1])
                    return (k_, x_[1] if inner_ is None else inner_)
                return x_

            def _vfirst(e):
                bx = _vstrip_trivia(e)
                if bx is None:
                    return ([], False)
                return _first_chars(bx, frozenset(), follow_bodies(),
                                    guard_tok_first)

            def _vfollow(tail, rule_follow):
                tail_items = [_vstrip_trivia(y) for y in tail]
                tail_items = [y for y in tail_items if y is not None]
                fr, okr, nullable_r = _first_of_items(tail_items)
                if not okr:
                    return None
                follow = list(fr)
                if nullable_r:
                    follow.extend(rule_follow)
                return merge_ranges(follow)

            def _vattach(e, tail, rule_follow):
                if e is None:
                    return None
                k = e[0]
                if k == "seq":
                    raw = list(e[1])
                    return ("seq", [
                        _vattach(x, tuple(raw[i + 1:]) + tuple(tail),
                                 rule_follow)
                        for i, x in enumerate(raw)])
                if k == "alt":
                    branches = [_vattach(x, tail, rule_follow) for x in e[1]]
                    # A nested ordered choice (`(A | B | C) rest`) is the
                    # same ALL(*) decision as a rule-level alternative
                    # list: guard each branch with the continuation
                    # predicate and keep the unguarded copies as the
                    # fallback.  Branch sets with a nullable member are
                    # left alone (an epsilon branch has no first
                    # characters to overlap).
                    if (len(branches) > 1
                            and not any(expr_nullable(x, rules_map)
                                        for x in e[1])
                            and _voverlap_pairs(e[1])
                            and len(branches) * 2 <= MAX_LK_ALTERNATIVES
                            and _current_rule[0] not in mutual_rules):
                        viable_attached["alternatives"] += len(branches)
                        return ("alt",
                                [("seq", [b, ("viable",)]) for b in branches]
                                + branches)
                    return ("alt", branches)
                if k == "label":
                    return ("label", e[1], _vattach(e[2], tail, rule_follow))
                if k == "notlook" or k == "negchar":
                    # A negative predicate's body succeeding fails the
                    # enclosing match, so there is no continuation to
                    # probe from inside it: leave the body unguarded.
                    return e
                if k in ("star", "plus") and e[1] is not None:
                    body = e[1]
                    body2 = _vattach(body, (body,) + tuple(tail),
                                     rule_follow)
                    if (body2 is not None and not expr_nullable(body, rules_map)
                            and body != ("opt", ("ref", "trivia"))
                            and body != ("ref", "trivia")):
                        fb, okb = _vfirst(body)
                        follow = _vfollow(tail, rule_follow)
                        if okb and fb and follow and _overlap(fb, follow):
                            viable_attached["loops"] += 1
                            return (k, ("seq", [body2, ("viable",)]))
                    return (k, body2)
                if k in ("opt", "opt_lazy") and e[1] is not None:
                    body = e[1]
                    body2 = _vattach(body, tail, rule_follow)
                    if (k == "opt" and body2 is not None
                            and not expr_nullable(body, rules_map)
                            and body != ("opt", ("ref", "trivia"))
                            and body != ("ref", "trivia")):
                        fb, okb = _vfirst(body)
                        follow = _vfollow(tail, rule_follow)
                        if okb and fb and follow and _overlap(fb, follow):
                            viable_attached["optionals"] += 1
                            return (k, ("seq", [body2, ("viable",)]))
                    return (k, body2)
                if k in ("star_lazy", "plus_lazy", "opt_lazy"):
                    return (k, _vattach(e[1], (e[1],) + tuple(tail),
                                        rule_follow))
                return e

            def _voverlap_pairs(exprs_):
                if len(exprs_) < 2:
                    return False
                fcs_ = []
                for b_ in exprs_:
                    r_, ok_ = _first_chars(_vstrip_trivia(b_),
                                           tok_first=guard_tok_first)
                    if not ok_:
                        return False
                    fcs_.append(r_)
                for i_ in range(len(fcs_)):
                    for j_ in range(i_ + 1, len(fcs_)):
                        if (fcs_[i_] and fcs_[j_]
                                and _overlap(fcs_[i_], fcs_[j_])):
                            return True
                return False

            _current_rule = [None]
            new_final = []
            for (name_, exprs_, has_empty_, is_lr_) in parser_final:
                _current_rule[0] = name_
                if is_lr_ or not exprs_:
                    new_final.append((name_, exprs_, has_empty_, is_lr_))
                    continue
                rule_follow = strip_surrogates(
                    merge_ranges(list(follow_sets().get(name_, []))))
                exprs2 = [_vattach(b, (), rule_follow) for b in exprs_]
                if not has_empty_ and _voverlap_pairs(exprs_):
                    if name_ in mutual_rules:
                        viable_attached["mutual_skipped"] += 1
                    elif len(exprs2) * 2 <= MAX_LK_ALTERNATIVES:
                        guarded = [("seq", [b, ("viable",)]) for b in exprs2]
                        viable_attached["rules"] += 1
                        viable_attached["alternatives"] += len(exprs2)
                        exprs2 = guarded + list(exprs2)
                    else:
                        viable_attached["skipped"] += 1
                new_final.append((name_, exprs2, has_empty_, is_lr_))
            parser_final[:] = new_final

        for (name, exprs, has_empty, is_lr) in parser_final:
            lines.append("  %s = %s" % (
                name, render_parser_body(name, exprs, has_empty, is_lr)))

        # lexer rules: atomic, skip-injection off inside the token
        EOF_EXPR = LEXER_EOF
        capture_tokens = self.captures != "none" and not self.token_layer
        keyword_lits = []
        for rk in lexer_rules:
            if rk.get("fragment"):
                continue
            ek, _ = lexer_branches[rk["name"]]
            if len(ek) == 1 and ek[0] and ek[0][0] == "lit":
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", ek[0][1] or ""):
                    keyword_lits.append(ek[0][1])
        # Parser-rule word literals are implicit ANTLR tokens too: they beat
        # identifier token rules even when no lexer rule spells them (janus
        # `'PROCEDURE'` vs IDENT, squeak `'proc'` vs ID).  Add them to the
        # keyword set the identifier-token exclusion guards against.
        _WORD_LIT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

        def _collect_word_literals(e, acc):
            if e is None:
                return
            k = e[0]
            if k == "lit":
                if e[1] and _WORD_LIT_RE.match(e[1]):
                    acc.add(e[1])
            elif k in ("seq", "alt"):
                for x in e[1]:
                    _collect_word_literals(x, acc)
            elif k in ("opt", "opt_lazy", "star", "star_lazy",
                       "plus", "plus_lazy", "notlook", "negchar"):
                _collect_word_literals(e[1], acc)
            elif k == "label":
                _collect_word_literals(e[2], acc)

        parser_word_lits = set()
        for rk in parser_rules:
            for a in rk.get("alts") or []:
                _collect_word_literals(a.get("expr"), parser_word_lits)
        keyword_lits = sorted(set(keyword_lits) | parser_word_lits,
                              key=lambda s: (-len(s), s))

        # ---- parser-literal (implicit token) precedence -------------------
        # ANTLR implicit literal tokens win equal-length ties against every
        # lexer token rule.  A parser literal therefore excludes a token
        # rule match at the same text unless the token can match longer:
        # rfc822 CHAR (`[\0-ħ]`) must not swallow `@` / `.`, asmRISCV
        # NAME must not swallow `.align`, metamath PRINTABLECHARACTER must
        # not swallow `$.`, parkingsign INT must not swallow the literal
        # `12`.  Collect every parser literal (word-like or not) plus the
        # pure-literal lexer tokens the identifier guard already learned.
        parser_lits_all = []
        _pl_seen = set()
        for rk in parser_rules:
            for a in rk.get("alts") or []:
                _collect_literals(a.get("expr"), parser_lits_all, _pl_seen)
        for s_ in profile_subst:
            if s_ and s_ not in _pl_seen:
                _pl_seen.add(s_)
                parser_lits_all.append(s_)
        guard_literals = sorted(set(keyword_lits) | set(parser_lits_all),
                                key=lambda s: (-len(s), s))

        def _char_in_ranges(c, ranges):
            if any(lo <= c <= hi for lo, hi in ranges):
                return True
            if IGNORE_CASE:
                ch = chr(c)
                for v_ in (ord(ch.lower()), ord(ch.upper())):
                    if any(lo <= v_ <= hi for lo, hi in ranges):
                        return True
            return False

        def _filter_lits(fc_ranges, ok, lits):
            if not ok or not fc_ranges:
                return lits
            out = []
            for lit_ in lits:
                if not lit_:
                    continue
                if _char_in_ranges(ord(lit_[0]), fc_ranges):
                    out.append(lit_)
            return out

        def _all_pure_literal(body_):
            if pure_literal(body_) is not None:
                return True
            if body_ is not None and body_[0] == "alt" and body_[1]:
                return all(pure_literal(b_) is not None for b_ in body_[1])
            return False

        def _has_any(body_):
            if body_ is None:
                return False
            k_ = body_[0]
            if k_ == "any":
                return True
            if k_ in ("seq", "alt"):
                return any(_has_any(x_) for x_ in body_[1])
            if k_ in ("opt", "opt_lazy", "star", "star_lazy",
                      "plus", "plus_lazy", "notlook", "negchar"):
                return _has_any(body_[1])
            if k_ == "label":
                return _has_any(body_[2])
            return False

        def _tail_repeat_class(e, visiting=frozenset()):
            """Ranges a token rule can continue with after its first part
            when its body ends in a single-char repetition."""
            if e is None:
                return None
            k = e[0]
            if k == "alt":
                merged = []
                for b_ in e[1]:
                    r_ = _tail_repeat_class(b_, visiting)
                    if r_ is None:
                        return None
                    merged.extend(r_)
                return merge_ranges(merged) or None
            if k == "seq":
                if not e[1]:
                    return None
                last = e[1][-1]
                if last is not None and last[0] in (
                        "star", "star_lazy", "plus", "plus_lazy"):
                    return _tail_repeat_class(last, visiting)
                return None
            if k in ("star", "star_lazy", "plus", "plus_lazy"):
                inner_ = e[1]
                if not _single_char(inner_, visiting):
                    return None
                fc_, ok_ = _first_chars(inner_, visiting)
                return fc_ if ok_ and fc_ else None
            if k == "label":
                return _tail_repeat_class(e[2], visiting)
            return None

        _refs_closure_cache = {}

        def _refs_closure(e):
            key = id(e)
            got = _refs_closure_cache.get(key)
            if got is not None:
                return got[1]
            seen = set()
            direct_refs(e, seen)
            stack = list(seen)
            while stack:
                n_ = stack.pop()
                body_ = rules_map.get(n_)
                if body_ is None:
                    continue
                more = set()
                direct_refs(body_, more)
                for m_ in more:
                    if m_ not in seen:
                        seen.add(m_)
                        stack.append(m_)
            _refs_closure_cache[key] = (e, seen)
            return seen

        def _longest_tail(e, rule_name):
            """A greedy star followed by a single-char item whose first
            characters overlap the star body must match up to the LAST
            such item (ANTLR regex/longest match): `(X* Y)` is possessive
            in PEG, so `((PN_CHARS | '.')* PN_CHARS)?` cannot finish
            `rdf:`, and `LBRACE (ESC | B)* RBRACE` swallows the closing
            brace.  `A* Y` becomes `A*? Y`, guarded so the star is only
            extended when one more `A` still leads to a `Y`:
            `A*? !( A+? Y ) Y`.  The guard sits BEFORE the trailing `Y`
            and demands at least one more `A` step: the earlier form
            `A*? Y !( A*? Y )` asked whether another `A* Y` follows the
            token, which vetoes a legitimate match whenever the *rest of
            the file* contains one more reachable `Y` — asm8080 `STRING :
            '\\u0027' ('\\u0027\\u0027' | ~'\\u0027')* '\\u0027'` then rejected every
            string of a file that quotes twice, because the body cannot
            step over the closing quote to reach the later one (ANTLR's
            longest match stops at the first unreachable one exactly as
            the guarded lazy star does)."""
            if e is None:
                return None
            k = e[0]
            if k == "seq":
                items = [_longest_tail(x, rule_name) for x in e[1]]
                if len(items) >= 2:
                    a_, y_ = items[-2], items[-1]
                    if (a_ is not None and a_[0] in ("star", "plus")
                            and y_ is not None
                            and not expr_nullable(a_[1], rules_map)
                            and not expr_nullable(y_, rules_map)):
                        fa_, oka_ = _first_chars(a_[1])
                        fy_, oky_ = _first_chars(y_)
                        if (oka_ and oky_ and fa_ and fy_
                                and _overlap(fa_, fy_)
                                and rule_name not in _refs_closure(a_[1])
                                and rule_name not in _refs_closure(y_)):
                            sl_ = ("star_lazy", a_[1])
                            guard_ = ("notlook",
                                      ("seq", [("plus_lazy", a_[1]), y_]))
                            if a_[0] == "star":
                                items = items[:-2] + [sl_, guard_, y_]
                            else:
                                # A+ Y = A A* Y: the first A is mandatory,
                                # the greedy remainder is the guarded lazy
                                # star (tcpdump DESTINATION
                                # `~[ \t\r\n<>]+ ':'`; ANTLR's longest match
                                # ends the token at the last ':')
                                items = items[:-2] + [a_[1], sl_, guard_, y_]
                return ("seq", items)
            if k == "alt":
                return ("alt", [_longest_tail(x, rule_name) for x in e[1]])
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                return (k, _longest_tail(e[1], rule_name))
            if k == "label":
                return ("label", e[1], _longest_tail(e[2], rule_name))
            return e

        _lex_internal_refs = set()
        for rk in lexer_rules:
            for a in rk.get("alts") or []:
                _rr = set()
                _expr_refs(a.get("expr"), _rr)
                _rr.discard(rk["name"])
                _lex_internal_refs.update(nm(x_) for x_ in _rr)

        def _finalize_lexer_body(r, name, exprs0, exprs):
            """Capture/keyword wrapping for one lexer rule body.

            `name` is the semantic token name (captures and identifier
            keyword exclusion), `exprs0` the normalized expressions and
            `exprs` their rendered strings (with any precedence guard)."""
            body_ast = _rule_body(r["name"])
            fc_ranges, fc_ok = (((_first_chars(body_ast))
                                if body_ast is not None else ([], True)))
            rule_lits = _filter_lits(fc_ranges, fc_ok, guard_literals)
            word_rule_lits = _filter_lits(fc_ranges, fc_ok, keyword_lits)
            id_lits = (word_rule_lits if name in _lex_internal_refs
                       else rule_lits)
            if capture_tokens and not r.get("fragment"):
                if len(exprs0) == 1:
                    body = "( %s ) as %s" % (render_top(exprs0[0]), name)
                elif exprs:
                    body = "( %s ) as %s" % (" / ".join(exprs), name)
                else:
                    body = "( %s ) as %s" % (EPS_EXPR, name)
                suffix = " ) as %s" % name
                if (id_lits and is_identifier_token_name(name)
                        and body.startswith("( ") and body.endswith(suffix)):
                    # Mirror the classic branch's boundary detection: find
                    # the operand of the last repetition rather than
                    # splitting on a literal " * " (a grammar whose
                    # identifier body has several alternatives can carry
                    # the `*` in one and `1*` in another; a naive split
                    # leaves unbalanced parens).
                    inner = strip_outer_parens(body[2:-len(suffix)])
                    boundary = repeat_boundary(inner)
                    if boundary:
                        kw_alt = " / ".join(render(("lit", lit)) for lit in id_lits)
                        body = "( !( ( %s ) !( %s ) ) %s ) as %s" % (
                            kw_alt, boundary, inner, name)
            elif not exprs:
                body = EPS_EXPR
            elif len(exprs) == 1:
                body = exprs[0]
            else:
                body = "( " + " / ".join(exprs) + " )"
            if (not capture_tokens and id_lits
                    and not r.get("fragment")
                    and is_identifier_token_name(name)):
                # ANTLR's implicit literal tokens beat identifier rules;
                # PARG has no implicit token layer, so exclude keyword
                # literals from identifier token rules (unless they are
                # followed by an identifier continuation character).
                inner = strip_outer_parens(body)
                boundary = repeat_boundary(inner)
                if boundary:
                    kw_alt = " / ".join(
                        render(("lit", lit)) for lit in id_lits)
                    body = "( !( ( %s ) !( %s ) ) %s )" % (
                        kw_alt, boundary, inner)
            if (rule_lits and not r.get("fragment") and not r.get("mode")
                    and not r.get("synthetic")
                    and not _is_trivia_rule(r)
                    and not is_identifier_token_name(name)
                    and name not in _lex_internal_refs
                    and body_ast is not None
                    and not _all_pure_literal(body_ast)
                    and not _has_any(body_ast)):
                lit_alt = " / ".join(render(("lit", lit)) for lit in rule_lits)
                guard_prefix = None
                if _single_char(body_ast):
                    guard_prefix = "!( ( %s ) ) " % lit_alt
                else:
                    tail_r = _tail_repeat_class(body_ast)
                    if tail_r:
                        guard_prefix = "!( ( %s ) !( %s ) ) " % (
                            lit_alt, ranges_expr(tail_r, fold=IGNORE_CASE))
                if guard_prefix:
                    if capture_tokens and body.startswith("( ") \
                            and body.endswith(" ) as %s" % name):
                        suf = " ) as %s" % name
                        inner = body[2:-len(suf)]
                        body = "( %s( %s ) ) as %s" % (
                            guard_prefix, inner, name)
                    else:
                        inner = strip_outer_parens(body)
                        body = "( %s( %s ) )" % (guard_prefix, inner)
            return body

        synthetic_comment_done = False
        token_layer_report = None
        if self.token_layer:
            blk_lines, token_layer_report = self._token_block_lines(
                files, lexer_rules, lexer_branches, nm, conv, warnings,
                _longest_tail)
            lines.extend(blk_lines)
        elif mode_plan is None:
            for r in lexer_rules:
                if r.get("synthetic") and not synthetic_comment_done:
                    lines.append("  ## Synthetic literal tokens (capture profile).")
                    synthetic_comment_done = True
                name = nm(r["name"])
                raw_exprs0, _e = lexer_branches[r["name"]]
                exprs0 = [_longest_tail(b, name) for b in raw_exprs0]
                exprs = [render(b) for b in exprs0]
                if not r.get("fragment") and name in mode_token_guards:
                    exprs = [_apply_mode_guard(name, e) for e in exprs]
                body = _finalize_lexer_body(r, name, exprs0, exprs)
                lines.append("  atomic %s = %s" % (name, body))
        else:
            _slot = mode_plan["slot"]
            _raw_of = mode_plan["raw_of"]
            _raw_by_emitted = mode_plan["raw_by_emitted"]

            # fragments keep their names and bodies
            for r in lexer_rules:
                if not r.get("fragment"):
                    continue
                name = nm(r["name"])
                raw_exprs0, _e = mode_raw_branches[r["name"]]
                exprs0 = [_longest_tail(b, name) for b in raw_exprs0]
                exprs = [render(b) for b in exprs0]
                body = _finalize_lexer_body(r, name, exprs0, exprs)
                lines.append("  atomic %s = %s" % (name, body))

            # raw token bodies under internal names (lexer-body references
            # point here; parser references go to the dispatchers below)
            for r in lexer_rules:
                if r.get("fragment"):
                    continue
                name = nm(r["name"])
                raw = _raw_of[r["name"]]
                raw_exprs0, _e = mode_raw_branches[r["name"]]
                exprs0 = [_longest_tail(b, name) for b in raw_exprs0]
                exprs = [render(b) for b in exprs0]
                guards = mode_token_guards.get(name)
                if guards:
                    guards = [_raw_by_emitted.get(g, g) for g in guards]
                    g_alt = guards[0] if len(guards) == 1 else (
                        "( %s )" % " / ".join(guards))
                    exprs = ["( !( %s ) %s )" % (g_alt, e) for e in exprs]
                body = _finalize_lexer_body(r, name, exprs0, exprs)
                lines.append("  atomic %s = %s" % (raw, body))

            # per-(type, mode) producer helpers: match the raw body, then
            # write the mode transition
            for _tname in mode_plan["dispatch_types"]:
                for _m in mode_plan["mode_order"]:
                    _hname = mode_plan["helper_names"].get((_tname, _m))
                    if not _hname:
                        continue
                    _elems = []
                    for _rname, _trans in mode_plan["producers"][(_tname, _m)]:
                        _parts = ["( %s )" % _raw_of[_rname]]
                        for _op, _tgt in _trans:
                            _parts.append('set %s = "%s"' % (_slot, _tgt))
                        _elems.append(" ".join(_parts))
                    _body = _elems[0] if len(_elems) == 1 else (
                        "( " + " / ".join(_elems) + " )")
                    lines.append("  atomic %s = %s" % (_hname, _body))

            # per-mode trivia arms (hidden/skip rules of the mode, with any
            # mode transition they declare)
            for _m in mode_plan["mode_order"]:
                _arm = mode_plan["trivia_arms"].get(_m)
                if not _arm:
                    continue
                _elems = []
                for _rname, _trans in mode_plan["trivia_by_mode"][_m]:
                    _parts = ["( %s )" % _raw_of[_rname]]
                    for _op, _tgt in _trans:
                        _parts.append('set %s = "%s"' % (_slot, _tgt))
                    _elems.append(" ".join(_parts))
                _body = _elems[0] if len(_elems) == 1 else (
                    "( " + " / ".join(_elems) + " )")
                lines.append("  atomic %s = %s" % (_arm, _body))

            # token-type dispatchers: route on the current mode; a token
            # type not produced in the active mode fails (no default arm)
            _never = ("( !( %x00-D7FF / %xE000-10FFFF ) "
                      "( %x00-D7FF / %xE000-10FFFF ) )")
            for _tname in mode_plan["dispatch_types"]:
                _arms = []
                for _m in mode_plan["mode_order"]:
                    _h = mode_plan["helper_names"].get((_tname, _m))
                    if _h:
                        _arms.append('"%s" -> %s' % (_m, _h))
                if not _arms:
                    lines.append("  %s = %s" % (_tname, _never))
                else:
                    lines.append("  %s = switch %s { %s }" % (
                        _tname, _slot, " ".join(_arms)))

        # never-match placeholders for referenced-but-undefined names
        placeholders = []
        for m in missing:
            placeholders.append("  %s = ( !( %%x00-D7FF / %%xE000-10FFFF ) ( %%x00-D7FF / %%xE000-10FFFF ) )" % nm(m))
        if placeholders:
            lines.append("  ## Names referenced but never defined (ANTLR undeclared token refs):")
            lines.append("  ## never-match placeholders.")
            lines.extend(placeholders)

        # entry: the main grammar file's first parser rule (imports are
        # concatenated first, so parser_rules[0] can be an imported rule);
        # fall back to the first parser rule else the first lexer rule.
        entry = None
        pref = self.preferred_entry
        if pref and any(r["name"] == pref for r in parser_rules):
            entry = nm(pref)
        elif parser_rules:
            entry = nm(parser_rules[0]["name"])
        elif lexer_rules:
            entry = nm(lexer_rules[0]["name"])
        if entry:
            # ANTLR's start-rule call matches a prefix: trailing tokens after
            # the first parser rule are ignored (no EOF requirement).  PARG's
            # `entry` parse consumes the whole input, so wrap the entry rule
            # with a trailing any-character star to reproduce the ANTLR
            # start-rule acceptance (algol60 nullable entry, unicode_graphemes
            # first rule emoji_sequence).
            wrapper = "__antlr_start"
            while wrapper in used or wrapper in name_map.values():
                wrapper = "_" + wrapper
            if mode_plan is not None:
                # initialise the mode slot before any token is matched and
                # keep the wrapper atomic so no trivia is dispatched before
                # the slot holds DEFAULT_MODE
                lines.append(
                    '  atomic %s = ( set %s = "DEFAULT_MODE" ) %s * '
                    "( %%x00-D7FF / %%xE000-10FFFF )"
                    % (wrapper, mode_plan["slot"], entry))
            else:
                lines.append("  %s = %s * ( %%x00-D7FF / %%xE000-10FFFF )"
                             % (wrapper, entry))
            lines.append("  entry main: %s" % wrapper)

        lines.append("}")
        if self.token_layer:
            # the mode declarations ARE realized by the tokens block: the
            # extract-time "not simulated" notes do not apply
            warnings[:] = [w for w in warnings if w.get("kind") != "mode"]
            conv.counts["modes_simulated"] = len(set(
                r.get("mode") for r in lexer_rules if r.get("mode")))
        warning_kinds = {}
        for w in warnings:
            warning_kinds[w.get("kind", "?")] = (
                warning_kinds.get(w.get("kind", "?"), 0) + 1)
        report = {
            "grammar": self.grammar_id,
            "parser_rules": len(parser_rules),
            "lexer_rules": len(lexer_rules),
            "entry": entry,
            "placeholders": len(missing),
            "captures": self.captures,
            "literal_token_refs": len(profile_subst),
            "synthetic_tokens": sum(1 for r in lexer_rules if r.get("synthetic")),
            "counts": conv.counts,
            "warnings": warnings[:200],
            "warning_kinds": warning_kinds,
            "warning_count": len(warnings),
            "caller_lookahead": caller_lookahead_report,
            "viable_guard": viable_attached,
            "choice_lookahead": choice_lookahead,
            "greedy_loop_normal_form": greedy_loop_rewrites[0],
        }
        if token_layer_report is not None:
            report["token_layer"] = token_layer_report
        return "\n".join(lines) + "\n", report

    # ------------------------------------------------------------------
    # The engine's additive lexer token layer (rs#1105): the `tokens { ... }`
    # block -- named token rules per ANTLR lexer mode, with the lexer
    # commands (`skip`, `channel`, `type`, `more`, `mode`, `pushMode`,
    # `popMode`) -- emitted instead of the atomic lexer rules and their
    # guard emulation.  The engine's lex pass runs ANTLR's longest-match
    # contest across the active mode's rules before parsing.
    # ------------------------------------------------------------------
    def _token_block_lines(self, files, lexer_rules, lexer_branches, nm,
                           conv, warnings, longest_tail):
        # A fragment is not a token: every rule declared in a PARG tokens
        # block is a longest-match candidate, so fragments are expanded
        # into the token rules that reference them.  A recursive fragment
        # cannot be expanded finitely: its self-reference is unfolded
        # RECURSIVE_FRAGMENT_DEPTH extra levels (nested constructs such as
        # verilog's balanced-parentheses MACRO_ARGS tokenize to that
        # depth) and dropped beyond it; the bounded approximation is
        # reported.
        frag_map = {}
        for r in lexer_rules:
            if not r.get("fragment"):
                continue
            exprs = lexer_branches[r["name"]][0]
            if len(exprs) == 1:
                frag_map[nm(r["name"])] = exprs[0]
            elif exprs:
                frag_map[nm(r["name"])] = ("alt", list(exprs))
            else:
                frag_map[nm(r["name"])] = None
        recursive_frags = set()
        RECURSIVE_FRAGMENT_DEPTH = 2

        def expand_frags(e, stack=()):
            if e is None:
                return None
            k = e[0]
            if k == "ref":
                name = e[1]
                if name in frag_map:
                    if name in stack:
                        recursive_frags.add(name)
                        if stack.count(name) > RECURSIVE_FRAGMENT_DEPTH:
                            return None
                    body = frag_map[name]
                    if body is None:
                        return None
                    return expand_frags(body, stack + (name,))
                return e
            if k in ("seq", "alt"):
                out = []
                for x in e[1]:
                    ex_ = expand_frags(x, stack)
                    if ex_ is not None:
                        out.append(ex_)
                if not out:
                    return None
                if len(out) == 1:
                    return out[0]
                return (k, out)
            if k in ("opt", "opt_lazy", "star", "star_lazy",
                     "plus", "plus_lazy"):
                inner = expand_frags(e[1], stack)
                return None if inner is None else (k, inner)
            if k in ("negchar", "notlook"):
                inner = expand_frags(e[1], stack)
                return None if inner is None else (k, inner)
            if k == "label":
                inner = expand_frags(e[2], stack)
                return None if inner is None else ("label", e[1], inner)
            return e

        declared_modes = []
        for f in files:
            for m in f.get("modes") or []:
                if m not in declared_modes:
                    declared_modes.append(m)

        def rule_commands(r):
            """The rule's ANTLR lexer commands, or None when its
            alternatives carry different commands (a per-rule command list
            cannot express per-alternative commands)."""
            per = set()
            for a in r["alts"]:
                cmds = tuple((c, e_) for c, e_ in (a.get("commands") or []))
                per.add(cmds)
            if not per:
                return []
            if len(per) > 1:
                return None
            return list(next(iter(per)))

        def render_command(cname, cexpr):
            if cname in ("skip", "more", "popMode"):
                return cname
            if cname in ("mode", "pushMode"):
                return "%s(%s)" % (cname, cexpr)
            if cname == "type":
                return "type(%s)" % nm(cexpr)
            if cname == "channel":
                return "channel(%s)" % cexpr
            return None

        # Synthetic literal token rules first: ANTLR's implicit literal
        # tokens win equal-length ties against the grammar's token rules.
        synthetics = [r for r in lexer_rules if r.get("synthetic")]
        real = [r for r in lexer_rules if not r.get("synthetic")]
        specs_by_mode = {None: []}
        mixed_command_rules = []
        command_counts = {}
        synthetic_names = []
        token_rule_count = 0
        for r in synthetics + real:
            if r.get("fragment"):
                continue
            rmode = r.get("mode") or None
            cmds_raw = rule_commands(r)
            if cmds_raw is None:
                mixed_command_rules.append(r["name"])
                warnings.append({
                    "kind": "command",
                    "message": "lexer rule %s has per-alternative commands "
                               "the token layer cannot express" % r["name"]})
                cmds_raw = []
            cmds = []
            for cname, cexpr in cmds_raw:
                rc = render_command(cname, cexpr)
                if rc is None:
                    warnings.append({
                        "kind": "command",
                        "message": "unknown lexer command %s(%s) on %s"
                                   % (cname, cexpr, r["name"])})
                    continue
                cmds.append(rc)
                command_counts[cname] = command_counts.get(cname, 0) + 1
            exprs0 = []
            for b in lexer_branches[r["name"]][0]:
                ex_ = expand_frags(b)
                if ex_ is not None:
                    ex_ = longest_tail(ex_, nm(r["name"]))
                    if ex_ is not None:
                        exprs0.append(ex_)
            exprs = [render(b) for b in exprs0]
            exprs = [x for x in exprs if x]
            if not exprs:
                warnings.append({
                    "kind": "token-layer",
                    "message": "token rule %s has an empty body; skipped"
                               % r["name"]})
                continue
            name_ = nm(r["name"])
            if self.captures != "none":
                # The capture profiles' token captures ride inside the
                # token rule body: `( body ) as NAME` (rs#1171). The
                # engine evaluates the body at lex time and the parser's
                # Token atom returns the captured value tree, so the
                # capture binds like a classic capture and the artifact's
                # `capture_names` lists the token.
                if len(exprs) == 1:
                    body = "( %s ) as %s" % (exprs[0], name_)
                else:
                    body = "( %s ) as %s" % (" / ".join(exprs), name_)
            elif len(exprs) == 1:
                body = exprs[0]
            else:
                body = "( " + " / ".join(exprs) + " )"
            specs_by_mode.setdefault(rmode, []).append(
                (name_, body, cmds))
            token_rule_count += 1
            if r.get("synthetic"):
                synthetic_names.append(nm(r["name"]))

        mode_order = list(declared_modes)
        for m in specs_by_mode:
            if m is not None and m not in mode_order:
                mode_order.append(m)

        lines = ["  tokens {"]
        for name_, body_, cmds_ in specs_by_mode.get(None, []):
            suffix = (" -> " + ", ".join(cmds_)) if cmds_ else ""
            lines.append("    %s = %s%s" % (name_, body_, suffix))
        for m in mode_order:
            lines.append("    mode %s {" % m)
            for name_, body_, cmds_ in specs_by_mode.get(m, []):
                suffix = (" -> " + ", ".join(cmds_)) if cmds_ else ""
                lines.append("      %s = %s%s" % (name_, body_, suffix))
            lines.append("    }")
        lines.append("  }")

        if recursive_frags:
            warnings.append({
                "kind": "token-layer",
                "message": "recursive fragment(s) unfolded to depth %d "
                           "(self-reference dropped beyond it): %s"
                           % (RECURSIVE_FRAGMENT_DEPTH,
                              ", ".join(sorted(recursive_frags)))})
        report = {
            "rules": token_rule_count,
            "modes": mode_order,
            "commands": command_counts,
            "synthetic_tokens": synthetic_names,
            "recursive_fragments_approximated": sorted(recursive_frags),
            "recursive_fragment_depth": RECURSIVE_FRAGMENT_DEPTH,
            "mixed_command_rules": mixed_command_rules,
        }
        return lines, report

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="single .g4 file")
    ap.add_argument("--out", help="output .parg path")
    ap.add_argument("--captures", choices=CAPTURE_PROFILES, default="none",
                    help="capture profile: none (classic), semalume (lexer token "
                         "captures + parser literals as token refs), semalume-cst "
                         "(also captures every parser rule)")
    ap.add_argument("--token-layer", action="store_true",
                    help="emit the engine's additive tokens { ... } lexer "
                         "layer instead of the guard-simulated lowering "
                         "(rs#1105 / grammars#6)")
    ap.add_argument("--entry", default=None,
                    help="preferred entry rule name (default: the grammar's "
                         "first parser rule)")
    args = ap.parse_args()
    f = extract_file(args.file)
    out, report = Emitter("x", f["header"]["name"] or "G",
                          preferred_entry=args.entry,
                          captures=args.captures,
                          token_layer=args.token_layer or None).emit([f])
    print(json.dumps(report, indent=1)[:2000])
    if args.out:
        open(args.out, "w").write(out)


if __name__ == "__main__":
    main()
