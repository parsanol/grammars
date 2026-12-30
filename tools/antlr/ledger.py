#!/usr/bin/env python3
"""Build the grammars-v4 coverage ledger and upstream pin.

Reads the unit list discovered by tools/antlr/batch.py, the per-unit
conversion report, and the compile results, then writes:

  coverage/ledger.json         per-unit ledger + totals + upstream pin
  coverage/ANTLR-UPSTREAM.json sha256 of every referenced .g4 file
  coverage/ledger.md           human-readable summary
  coverage/ANTLR-DIAGNOSTICS.json|md  the converter's per-unit
                                  unsupported-construct diagnosis
                                  (tools/antlr/diagnostics.py)

Usage:
  python3 tools/antlr/ledger.py [--gv4 /tmp/gv4-plain] \
      [--report /tmp/antlr-out/report.json] \
      [--compile-results /tmp/compile_results.json] \
      [--semalume /Users/mulgogi/src/semalume/grammars/languages] \
      [--audit audit-results.json]
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from batch import discover_units  # noqa: E402
from diagnostics import write_diagnostics  # noqa: E402

REPO = "antlr/grammars-v4"
URL = "https://github.com/antlr/grammars-v4"

TIER_BOUNDS = (
    ("A", 50),
    ("B", 200),
    ("C", 500),
    ("D", None),
)

# The four grammars-v4 unit ids that collide with this repo's own
# hand-written flavors; the ported grammar/artifact carries the _antlr
# suffix (see README.md).
COLLIDING_ARTIFACTS = {"json", "csv", "toml", "lua"}

# Explicit, reasoned notes for remaining fidelity gaps whose mechanism is
# not fully captured by the generic cause classes (the offending example
# and the PEG-vs-ANTLR reason).  Recorded per unit as
# `fidelity_gap_explicit` in ledger.json and listed in ledger.md.
EXPLICIT_GAP_NOTES = {
    "alloy": "precedence-rewrite residue (rs#1171 item 3): "
            "examples/fs.als fails at line 23 `no d: Dir | d in "
            "d.^contents` (the parser stops at `d: Dir` after `no "
            "d`); a left-recursive `expr` with overlapping "
            "alternatives — precedence, not follow (round 15 "
            "measured the LR-anchor caller-follow guard 0 gain on "
            "alloy 2/3)",
    "alm": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/example2.alm fails at line 5 "
            "`null_pk:` and example5.alm at line 10 `start:` — the "
            "parser stops at the `:` after the field name, expecting "
            "an expression continuation instead of the field's type "
            "annotation (possessive loop/ordered choice in the "
            "record/field rule; ANTLR's adaptive prediction "
            "continues into the typed field)",
    "clu": "precedence-rewrite residue (rs#1171 item 3): "
            "examples/bottles-133.txt fails at `own po: stream := "
            "stream$primary_output()` (line 4) and hello.txt at "
            "`stressam$putl` (line 2) — CLU's `$` separates cluster "
            "routines and types; the union-follow over-approximation "
            "over the left-recursive declaration/expression rule "
            "treats `$` as a follow (round 15 bound: clu `$` is "
            "genuinely in FOLLOW(primary) through the `type_spec "
            "constant_list?` path)",
    "cowsel": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/assignment_chain.cow fails at line 3 "
            "`x hd -> y` (at `->`) and repeat_loop.cow at line 5 `x "
            "tl -> x` — the expression/statement parse consumes `x "
            "hd` and the follow needs the `->` mapping (possessive "
            "loop/optional where ANTLR's adaptive prediction ends "
            "the loop before it)",
    "cpl": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/test_then_or.cpl fails at line 3 "
            "`test Row = All then Row := 0 or Row := Row + 1` (at "
            "`:= Row + 1` after `or`) — an unbounded "
            "follow/possessive parse of the test-then-or expression",
    "creole": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/complete.txt fails at line 107 "
            "`|=header col1|=header col2|` — the table-row cell "
            "markup after the closing `|` (the parser stops at the "
            "end of the table row; the trailing markup/line "
            "structure needs the follow class)",
    "esolang_cool": "precedence-rewrite residue (rs#1171 item 3): 8 "
            "oracle-only examples fail on nested method-call "
            "expressions inside argument lists — arith.cl line 201 / "
            "atoi.cl line 58 `a2i_aux(s.substr(1,s.length()-1))` (at "
            "`.length()`) and cool.cl line 5 `(isvoid "
            "self).type_name().substr(1,3)` — a left-recursive "
            "`expr` with overlapping `.method(args)` alternatives",
    "esolang_whenever": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): example1.txt fails at line 8 `defer "
            "(N(7)<100) -1#N(1),-2#N(2),-7#100,-3;` (at `#` after "
            "`-1`) and example2.txt at line 4 `1#98,2#98,3#98;` — "
            "the deferred-value `#` syntax after a literal "
            "expression (ordered choice commits to the plain "
            "expression; the enclosing comma list's follow is not "
            "consulted)",
    "fantom": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/04-loops.fan fails at line 7 `for "
            "(Int i := 0; i < 10; i++)`, 05-lists-and-maps.fan at "
            "line 9 `m := [1:\"one\", 2:\"two\"];`, 06-closures.fan at "
            "line 7 `add := |Int a, Int b -> Int| { ... }` — "
            "assignments/typed declarations inside parenthesized "
            "headers: a possessive optional/ordered choice in the "
            "statement/expression rule stops at `:=`",
    "gtin": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): 7 oracle-only examples (bookland1, bookland2, "
            "gtin13, ...) fail at line 1 char 9 after the 8th digit "
            "— ean13 is a rule-ordered choice (`ean13_ismn | "
            "ean13_issn | ean13_bookland | ean13_generic`) over "
            "fixed-length digit groups (gs1_prefix ean_13_manprod "
            "check_code, the 3+9+1 split): the ordered choice "
            "commits to a shorter splitting alternative where "
            "ANTLR's prediction/backtracking reaches ean13_generic",
    "jam": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): example1.txt fails at line 8 `Am7-5 D7 ...` "
            "(at `m` of `Am7-5`), example3.txt at line 1 `C / C7 /` "
            "(at `7`) — chord note/quality/bass alternatives (`chord "
            ": note (chordquality bass?)`): the ordered choice takes "
            "a shorter chord match while ANTLR's adaptive prediction "
            "continues into the chord quality",
    "lcc": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/eg3.txt fails at line 1 `DS559.46 "
            "1986` at the year token — the call-number rule's "
            "literal/suffix alternatives accept `DS559.46` but the "
            "year follow after the class number is not consumed "
            "(possessive optional/unbounded follow)",
    "lean": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): example10.txt fails at `y : Nat` (line 3, "
            "structure field), example12.txt at `one : α` (line 3), "
            "example13.txt at `one := 0` (line 3) — `structure ... "
            "where` field lists / `instance` fields: `structField : "
            "IDENT+ ':' term` vs the structure header's `(: term)?` "
            "/ `where?` optionals and `ctor*`; the parser commits "
            "past the header and expects another declaration instead "
            "of the field's `:` / `:=`",
    "memcached_protocol": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): examples/example1.txt fails at line 1 char 6 "
            "`set Test 0 100 10` — the storage command's `key`/field "
            "sequence (`storage_command_name key flags exptime "
            "bytes`, `key : .`) stops early; a possessive "
            "loop/ordered choice where ANTLR's adaptive prediction "
            "continues through the fields",
    "mizar": "precedence-rewrite residue (rs#1171 item 3): "
            "quantifiers1.miz fails at line 4 `for x being @ holds x "
            "is @;` (at `being`) and registration1.miz at line 4 "
            "`cluster ~ @ ;` (at `;`) — left-recursive "
            "type/expression rules with overlapping alternatives "
            "(quantifier `being` type restriction, cluster "
            "adjectives); round 15 measured the LR-anchor guard 0 "
            "gain on mizar 8/10",
    "mumps": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): fibonacci.m fails at line 3 `QUIT:S>100` (at "
            "`>100`) and for.m at line 2 `QUIT:I=56` (at `=56`) — "
            "the postconditional `command:expr` expression's ordered "
            "choice consumes the variable and the relational "
            "operator needs the follow (possessive loop/optional)",
    "orc": "precedence-rewrite residue (rs#1171 item 3): "
            "04-tuples-and-lists.orc (line 6), "
            "05-pattern-matching-val.orc (line 8) and "
            "19-library-sites.orc line 4 `a(0).write(true) >> "
            "a(1).read()` (at `.write`) — left-recursive "
            "expression/application rules with overlapping "
            "alternatives (`lramb=3`); round 15 measured the "
            "LR-anchor guard 0 gain on orc 16/20",
    "pdn": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): example2.txt and example3.txt fail at line 19 "
            "(the game result `1-0` after the final move) — `moves : "
            "move+ (result | '*')+` vs `movespec : (MOVE1|MOVE2) "
            "(result | '*')?`: PEG's greedy move+/result order "
            "commits differently from ANTLR's adaptive prediction at "
            "the end of the game",
    "plexil": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): nodelist.txt fails at line 7 `startCondition "
            ": OneMeter.state == FINISHED ;` (at `.state`) and "
            "timepoints.txt at line 2 `Main.WAITING.START < INF` (at "
            "`.WAITING`) — qualified node-state lookup "
            "(`Node.state`): the name/expression rule stops at the "
            "dot (possessive loop/ordered choice); round 15 measured "
            "the LR-anchor guard 0 gain on plexil 9/11",
    "pluscal": "precedence-rewrite residue (rs#1171 item 3): "
            "peterson.txt fails at line 13 `await (flag[1-self] = "
            "FALSE) \\/ (turn = self);` (at `-self` in the index "
            "expression `flag[1-self]`) — left-recursive "
            "expression/operator precedence; round 15 measured the "
            "LR-anchor guard 0 gain on pluscal 10/11",
    "python_python2_7_18": "tracked-gap residue (rs#1171 item 2; named engine gap "
            "rs#1078): 9 oracle-only examples fail on triple-quoted "
            "strings (BaseHTTPServer.py etc., line 1 at the newline "
            "inside `\"\"\"HTTP server base class.`) — Python2's "
            "multi-line STRING token (non-greedy over newlines) is "
            "approximated by the guard-lowered token rule and stops "
            "at the line end (plus one PARG-only accept: "
            "__phello__.foo.py)",
    "agc": "re-baked in round 13 (greedy loop normal form + caller-context "
            "lookahead guard): 3 -> 6 of 14 oracle-accepted examples accept; "
            "re-baked in round 14 with the token layer (`tokens { ... }`, "
            "classic profile, compiled with parsanol 1.8.33.1): 6 -> 13 of "
            "14 accept (agreement 6 -> 13, oracle-only 8 -> 1); the "
            "remaining examples/VERIFICATION_ASSISTANCE_PROGRAMS.agc still "
            "rejects",
    "vale": "re-baked in round 13 (greedy loop normal form + caller-context "
            "lookahead guard): 8 -> 9 of 10 examples accept (oracle-only 2 -> "
            "1); examples/lambdas.vale still rejects at offset 267 on a "
            "lambda body (`double = (x int) => { x + 2 }`), the remaining "
            "ordered-choice / adaptive-prediction residue",
    "arden": "re-baked in round 14 with the token layer (`tokens { ... }`: "
            "4 lexer modes lowered to mode blocks, classic profile, compiled "
            "with parsanol 1.8.33.1): 0 -> 2 of 13 oracle-accepted examples "
            "accept (agreement 0 -> 2, oracle-only 13 -> 11); the remaining "
            "MLM examples still reject on the ordered-choice / "
            "adaptive-prediction residue",
    "basic_fullbasic": "re-baked in round 14 with the token layer "
            "(`tokens { ... }`: 268 token rules, mode IMAGE_MODE with "
            "`channel`, `pushMode`, `popMode`, `skip`; compiled with "
            "parsanol 1.8.33.1): 16 -> 19 of 20 oracle-accepted examples "
            "accept (agreement 16 -> 19, oracle-only 4 -> 1); the remaining "
            "examples/ARR-0131.BAS rejects at offset 165 in "
            "string_declaration. Earlier: round 10's state-slot IMAGE_MODE "
            "gave 16/20 (the longest match gave `A$`/`B$`/`M$` to "
            "STRING_IDENTIFIER over NUMERIC_IDENTIFIER); the token layer "
            "closes that lexical contest (benchmarks/antlr-port/results/"
            "2026-12-30-token-layer-rebake-r14.md)",
    "css3": "the only ANTLR-rejected example is examples/at-rule.css.tree — "
            "a grammars-v4 parse-tree dump (expected-output artifact, not "
            "CSS source); PARG's ordered-choice grammar accepts its text",
    "edn": "lexer rule-order precedence: examples/depds.edn contains "
           "`:1.10.1`; ANTLR's earlier FractionalPart lexer rule wins the "
           "equal-length tie against Symbol/Name for the trailing `.1` (a "
           "token type `value` does not accept), while PARG has no token "
           "layer and Symbol matches `.1`",
    "ixml": "lexer mode HEX_MODE is lowered by the converter now, but the "
            "committed artifact predates the re-bake and the examples fail "
            "on `term_ : factor | option | repeat0 | repeat1`: PEG commits "
            "to `factor` for `prolog?`, while ANTLR adaptive prediction "
            "picks option `factor '?'`",
    "rfc1035": "re-baked in round 11 (the greedy lexer tail guard now sits "
            "before the trailing item): 2 of 3 oracle-accepted examples "
            "parse; the remaining one still needs lexer longest match with "
            "backtracking across rule boundaries — LDH_STR is a greedy "
            "right-recursive rule and `LABEL : LETTER (LDH_STR* LET_DIG)*` "
            "must give back one LDH_STR iteration so LET_DIG can match the "
            "last character, and PEG's repetition is possessive",
    "ron": "possessive optional steals separators: the trailing `','?` "
            "inside structitem/mapitem consumes the comma the enclosing "
            "`(',' item)*` repetition needs, and PEG cannot revisit the "
            "optional after the repetition stops (ANTLR adaptive "
            "prediction skips the inner comma)",
    "ruleworks": "round 15 (the lexer greedy-plus longest-match rewrite "
            "`A+ Y -> A A*? !( A+? Y ) Y`): TOK_VARIABLE (`'<' NONMAGIC+ "
            "'>'`) matches and the re-baked guard-lowered emission accepts "
            "2 of 3 examples (count.rul, tourney.rul; 0 -> 2), while "
            "examples/advent.rul stays a false reject and rejects slowly "
            "(~6 s Ruby / ~2.3 s native; the 8 s audit runner budget once "
            "expired under host load >100)",
    "scotty": "ANTLR adaptive prediction over right-recursion: `digits` "
            "consumes both `1`s of `+ 1 1` under PEG (the recursive "
            "alternative matches across the caller's second prefix_exp), "
            "while ANTLR's prediction stops after the first digit",
    "squeak": "ordered-choice adaptive prediction: `prcs : pid actuals? | "
            "action_ '.' prcs` — `pid actuals?` matches the `DN` prefix of "
            "`DN?` and PEG commits to it, leaving `?` unconsumed; ANTLR "
            "predicts the `action_` branch from the enclosing context",
    "sql_mysql_Positive-Technologies": "the only ANTLR-rejected example is "
            "examples/expressions.sql.tree — a grammars-v4 parse-tree dump "
            "(expected-output artifact, not SQL source); PARG's "
            "ordered-choice grammar accepts its text",
    "tinyos_nesc": "the embedded action is dropped harmlessly and the "
            "default-mode catch-all precedence guard stops `symbol : OTHER` "
            "swallowing `{`/`}`; the remaining examples fail on ANTLR "
            "adaptive loops: `singleLine`/`name_with_char` greedy "
            "repetitions swallow the `()` of `event void Boot.booted()` "
            "and the `->` of `BlinkC -> MainC.Boot` that the follow "
            "context needs (event_condition_block / wiringName)",
    "bibtex": "value choice `INTEGER_LITERAL | STRING_LITERAL`: "
            "INTEGER_LITERAL's optional brace/quote prefix lets it match a "
            "prefix of a braced string (`{10.1007/s10922-022-09700-5}`) "
            "and commit, while ANTLR's lexer longest match picks the "
            "whole STRING_LITERAL; the token-extension analysis does not "
            "see an optional-prefixed token extended by a longer token. "
            "Round 16 (2026-12-30): re-baked with the token layer and the "
            "semalume profile (the token captures ride inside the "
            "`tokens { ... }` rule bodies, rs#1171): 0/1 -> 1/1 accepted "
            "(agreement 0 -> 1, oracle-only 1 -> 0, gap cleared; 26 token "
            "rules, 28 capture names — every committed capture preserved; "
            "benchmarks/antlr-port/results/2026-12-30-round-16-token-captures.md)",
    "asm_nasm": "re-baked in round 16 with the token layer and the "
            "semalume profile (token captures inside `tokens { ... }` "
            "rule bodies, rs#1171; compiled with parsanol 1.8.33.1): "
            "8 -> 10 of 13 oracle-accepted examples accept (agreement "
            "8 -> 10, oracle-only 5 -> 3); the remaining 3 examples "
            "still reject",
    "clean": "re-baked in round 16 with the token layer and the "
            "semalume profile (token captures inside `tokens { ... }` "
            "rule bodies, rs#1171; compiled with parsanol 1.8.33.1): "
            "7 -> 9 of 10 oracle-accepted examples accept (agreement "
            "7 -> 9, oracle-only 3 -> 1); one example still rejects",
    "kotlin_kotlin": "re-baked in round 16 with the token layer and the "
            "semalume profile (token captures inside `tokens { ... }` "
            "rule bodies, rs#1171; compiled with parsanol 1.8.33.1): "
            "5 -> 6 of 20 oracle-accepted examples accept (agreement "
            "10 -> 12, oracle-only 9 -> 7; the one PARG-only accept "
            "became a timeout; the recursive fragment "
            "DelimitedCommentText is unfolded to depth 2)",
    "r": "re-baked in round 16 with the token layer and the semalume "
            "profile (token captures inside `tokens { ... }` rule "
            "bodies, rs#1171; compiled with parsanol 1.8.33.1): "
            "1 -> 3 of 4 oracle-accepted examples accept (agreement "
            "1 -> 3, oracle-only 3 -> 1); one example still rejects",
    "sql_tsql": "re-baked in round 16 with the token layer and the "
            "semalume profile (token captures inside `tokens { ... }` "
            "rule bodies, rs#1171; compiled with parsanol 1.8.33.1): "
            "4 -> 13 of 20 oracle-accepted examples accept (agreement "
            "4 -> 13, oracle-only 16 -> 7); 7 examples still reject",
    "dylan": "round 16 measured with the token layer and the semalume "
            "profile (token captures inside `tokens { ... }` rule "
            "bodies, rs#1171; compiled with parsanol 1.8.33.1): 8 -> 6 "
            "of 10 oracle-accepted examples accept (oracle-only 2 -> 4), "
            "so the committed guard-lowered artifact is kept",
    "rexx": "round 16 measured with the token layer and the semalume "
            "profile (token captures inside `tokens { ... }` rule "
            "bodies, rs#1171; compiled with parsanol 1.8.33.1): 2 -> 1 "
            "of 5 examples accept (agreement 4 -> 3; the recursive "
            "block/line comment fragments are unfolded to depth 2), so "
            "the committed guard-lowered artifact is kept",
    "metamath": "example1 parses now; example2 (`tt $f term t $.`) "
            "fails because typecode and variable are both `constant`/"
            "`mathsymbol` repetitions over printable characters: PEG's "
            "greedy mathsymbol consumes both `term` and `t`, while "
            "ANTLR's adaptive loop ends the typecode before the variable "
            "so the trailing `$.` matches",
    "unreal_angelscript": "the token-level `~` set is in the unused "
            "balancedtoken rule; the grammar's first example fails earlier "
            "on ordered-choice / token precedence",
    "vba_vba_cc": "PEG loop/optional ambiguity exposed by the corrected "
            "token-level ~ lowering: logicalLine no longer swallows "
            "`#If`/`#Elseif`/`#Endif` lines, and ccIfBlock's `ccBlock?` / "
            "ccBlock loop matches a bare NEWLINE (logicalLine's optional "
            "tail) that ccElseif/ccEndif need as their leading NEWLINE+ "
            "(ANTLR adaptive prediction backtracks the optional; the PEG "
            "possessive optional/loop steals it)",
    "vmf": "possessive loop steals the next key: `atomicvalue+` in "
            "`keyvalue` consumes the following bare key (`solid`) that "
            "starts the next keyvalue; ANTLR adaptive prediction ends the "
            "repetition before it",
}

# Conversion-report counters that mark a feature the converter dropped.
DROPPED_FEATURES = (
    ("predicates_dropped", "predicates"),
    ("actions_dropped", "actions"),
    ("modes", "lexer-modes"),
    ("unsupported_commands", "lexer-commands"),
    ("token_sets", "token-sets"),
    ("rule_args", "rule-args"),
    ("charset_properties", "charset-properties"),
)


# Gap causes whose residue the engine's additive token layer
# (parsanol-rs#1105) can address: the lexer's longest match / commands.
TOKEN_LAYER_CAUSES = (
    "adaptive-prediction",
    "adaptive-prediction-partial",
    "converter-dropped",
    "converter-dropped-partial",
)

_TOKEN_CMD_LIST_RE = re.compile(
    r"->\s*([A-Za-z_]+(?:\s*\([^)\n]*\))?"
    r"(?:\s*,\s*[A-Za-z_]+(?:\s*\([^)\n]*\))?)*)")
_TOKEN_CMD_NAME_RE = re.compile(r"([A-Za-z_]+)\s*(?:\([^)]*\))?")
_TOKEN_MODE_RE = re.compile(r"^\s*mode\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", re.M)


def token_layer_lexer_scan(gv4, unit):
    """(lexer commands beyond -> skip, declared modes) of a unit's .g4
    sources: a static text scan of the `-> cmd, cmd(...)` lists and
    `mode NAME;` declarations (the converter's own extract agrees on
    every gap unit; no ANTLR parse needed)."""
    cmds = set()
    modes = set()
    for fname in unit["files"]:
        path = os.path.join(gv4, unit["dir"], fname)
        if not os.path.isfile(path):
            continue
        text = open(path, encoding="utf-8", errors="replace").read()
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"//[^\n]*", "", text)
        for m in _TOKEN_CMD_LIST_RE.finditer(text):
            cmds.update(_TOKEN_CMD_NAME_RE.findall(m.group(1)))
        for m in _TOKEN_MODE_RE.finditer(text):
            modes.add(m.group(1))
    return cmds - {"skip"}, modes


def artifact_id(unit_id):
    return unit_id + "_antlr" if unit_id in COLLIDING_ARTIFACTS else unit_id


def dropped_features(report):
    counts = (report or {}).get("counts") or {}
    out = []
    for key, label in DROPPED_FEATURES:
        if key == "modes" and counts.get("modes_simulated"):
            # the converter lowered the mode machine into the PARG state
            # slot; mode declarations are no longer a dropped feature
            continue
        if counts.get(key):
            out.append(label)
    return out


def oracle_reason_category(reason):
    return (reason or "").split(":", 1)[0].strip()


# The ordered-choice residue classified by the lookahead it needs
# (grammars#61, round 12).  Class (a) -- a fixed-length lookahead from the
# caller -- is lowered by the converter: every ambiguous parser rule (>= 2
# alternatives sharing a first character) guards its alternatives with the
# caller follow class and keeps the unguarded alternatives as the fallback
# (`tools/antlr/README.md`, caller-context lookahead).  What that lowering
# does not clear is class (b): ANTLR's ALL(*) adaptive prediction, which a
# rule-local rewrite cannot express.  The per-unit decision is read from the
# conversion report's `choice_lookahead` diagnosis:
#
#   token-layer         an overlapping alternative pair that are both token
#                       references (through single-branch wrappers): the
#                       ANTLR LEXER decides by longest match across token
#                       rules -- parsanol-rs#1105 (a token layer), not a
#                       parser prediction
#   precedence-rewrite  a left-recursive rule with overlapping alternatives:
#                       PARG's left-recursion rewrite keeps the alternative
#                       order, so the decision is precedence, not follow (a
#                       precedence-level rewrite would have to be per
#                       grammar; no general lowering exists)
#   tracked-gap         neither: a possessive loop/optional (adaptive-loop
#                       viability) or an unbounded follow; named gap until
#                       the engine grows caller-context prediction
#                       (parsanol-rs#1078)
#
# Class (c) -- not a prediction problem at all (oracle noise, non-source
# examples) -- is recorded with its own cause below when it occurs.
ADAPTIVE_PREDICTION_DECISIONS = (
    "token-layer", "precedence-rewrite", "tracked-gap")


def choice_lookahead_of(report):
    return (report or {}).get("choice_lookahead") or {}


def adaptive_prediction_decision(report):
    """The dominant class-(b) mechanism of a unit's residue."""
    cl = choice_lookahead_of(report)
    if cl.get("token_ambiguous"):
        return "token-layer"
    if cl.get("lr_ambiguous"):
        return "precedence-rewrite"
    return "tracked-gap"


def load_json(path):
    """Return parsed JSON when the file exists, else None."""
    if not path or not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def normalize(name):
    return name.lower().replace("-", "").replace("_", "")


def tier_for(parser_rules):
    if parser_rules is None:
        return None
    for tier, limit in TIER_BOUNDS:
        if limit is None or parser_rules <= limit:
            return tier
    return None


def count_examples(gv4_root, unit_dir):
    path = os.path.join(gv4_root, unit_dir, "examples")
    if not os.path.isdir(path):
        return 0
    return sum(len(files) for _, _, files in os.walk(path))


def default_semalume_dir(repo_root):
    """Resolve the Semalume languages dir: env var, then sibling checkouts."""
    env = os.environ.get("SEMALUME_LANGUAGES_DIR")
    if env:
        return env
    candidates = [
        os.path.join(os.path.dirname(repo_root), "semalume", "grammars",
                     "languages"),
        os.path.expanduser("~/src/semalume/grammars/languages"),
    ]
    for cand in candidates:
        if os.path.isdir(cand):
            return cand
    return None


def load_lite_languages(semalume_dir):
    """normalized key -> canonical semalume language id (dir names + manifest aliases)."""
    keys = {}
    if not semalume_dir or not os.path.isdir(semalume_dir):
        return keys
    for lang in sorted(os.listdir(semalume_dir)):
        manifest = os.path.join(semalume_dir, lang, "manifest.json")
        if not os.path.isfile(manifest):
            continue
        keys[normalize(lang)] = lang
        with open(manifest, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for alias in data.get("aliases") or []:
            if isinstance(alias, str) and alias:
                keys.setdefault(normalize(alias), lang)
    return keys


def semalume_language_for(unit, lite_keys):
    """Match a grammars-v4 unit to a Semalume language id, or None.

    Unit dirs nest (`ada/ada2005`, `javascript/ecmascript`) and ids flatten
    the dir path with `_` (`java_java20`, `css3`): try every path segment
    from the most general down for an exact normalized match, then a
    normalized prefix match (css3 -> css, ada2005 -> ada, fortran90 ->
    fortran), then the normalized id."""
    if not lite_keys:
        return None
    segs = [s for s in unit["dir"].replace("\\", "/").split("/") if s]
    for seg in segs:
        hit = lite_keys.get(normalize(seg))
        if hit:
            return hit
    best = None
    for probe in ((normalize(segs[-1]) if segs else ""), normalize(unit["id"])):
        if not probe:
            continue
        for key, lang in lite_keys.items():
            if key and len(key) >= 3 and probe.startswith(key):
                if best is None or len(key) > best[0]:
                    best = (len(key), lang)
        if best:
            return best[1]
    return None


def grammar_profile(unit):
    """parser (parser/combined grammar) vs tokenizer (lexer-only grammar)."""
    return "tokenizer" if unit["kind"] == "lexer" else "parser"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_upstream(gv4_root):
    commit = subprocess.check_output(
        ["git", "-C", gv4_root, "rev-parse", "HEAD"], text=True).strip()
    date = subprocess.check_output(
        ["git", "-C", gv4_root, "log", "-1", "--format=%cI"], text=True).strip()
    return commit, date


def compile_status(status):
    if status is True:
        return "ok"
    if status is False:
        return "failed"
    return "unknown"


def classify_fidelity_gap(rec, report):
    """Return (cause, detail) for a unit's fidelity gap, else (None, None).

    A gap is a unit whose compiled artifact accepts zero upstream examples,
    or accepts fewer than ANTLR does (oracle-only accepts). Units with no
    artifact, no examples, or no oracle data get an explicit cause too.
    """
    if not rec:
        return None, None
    if not rec.get("has_artifact"):
        return "no-artifact", "compile failed/unknown; no sealed artifact"
    if rec.get("runner_error"):
        return "runner-error", str(rec["runner_error"])[:200]
    if rec.get("examples", 0) == 0:
        return None, None
    oracle_only = rec.get("oracle_only", 0)
    zero = not rec.get("accepts_upstream")
    if not zero and oracle_only == 0:
        if rec.get("parg_only", 0) > 0:
            return ("parg-only-accepts",
                    "PARG accepts %d ANTLR-rejected example(s)"
                    % rec["parg_only"])
        return None, None
    if (zero and rec.get("oracle_available")
            and rec.get("oracle_accepted", 0) == 0):
        # ANTLR rejects every example as well: zero-accept is agreement,
        # not a fidelity gap.
        return None, None
    feats = dropped_features(report)
    cl = choice_lookahead_of(report)
    decision = adaptive_prediction_decision(report)
    if zero:
        if not rec.get("oracle_available"):
            reason = (rec.get("oracle_reason") or "").strip()
            cat = oracle_reason_category(reason)
            detail = (cat + ": " + reason.split(":", 1)[1].strip()
                      if ":" in reason else reason)[:200]
            if feats:
                detail += "; dropped: " + ", ".join(feats)
            return "oracle-unavailable", detail
        if feats:
            return "converter-dropped", "dropped: " + ", ".join(feats)
        return ("adaptive-prediction",
                "no converter-dropped feature; ANTLR ALL(*) adaptive "
                "prediction (%s; caller-follow guard on %d of %d ambiguous "
                "rules)" % (decision, len(cl.get("guarded") or []),
                            len(cl.get("ambiguous") or [])))
    # partial: some examples accepted, but some ANTLR-accepted ones rejected
    detail = "oracle-only %d" % oracle_only
    if feats:
        return "converter-dropped-partial", detail + "; dropped: " + \
            ", ".join(feats)
    return ("adaptive-prediction-partial",
            "%s; ANTLR ALL(*) adaptive prediction (%s; caller-follow guard "
            "on %d of %d ambiguous rules)"
            % (detail, decision, len(cl.get("guarded") or []),
               len(cl.get("ambiguous") or [])))


def render_markdown(ledger, upstream_file_count):
    totals = ledger["totals"]
    up = ledger["upstream"]
    lines = []
    lines.append("# ANTLR grammars-v4 coverage ledger")
    lines.append("")
    lines.append("- Generated: %s" % ledger["generated_at"])
    lines.append("- Upstream: %s @ `%s` (%s)" % (up["repo"], up["commit"],
                                                 up["commit_date"]))
    lines.append("- Pinned grammar files: %d (sha256 in "
                 "`coverage/ANTLR-UPSTREAM.json`)" % upstream_file_count)
    lines.append("")

    lines.append("## Totals")
    lines.append("")
    lines.append("| metric | count |")
    lines.append("|---|---:|")
    lines.append("| units | %d |" % totals["units"])
    lines.append("| units with examples | %d |" % totals["examples_present"])
    lines.append("| lite matched | %d |" % totals["lite_matched"])
    lines.append("| compile ok | %d |" % totals["compile_ok"])
    lines.append("| compile failed | %d |" % totals["compile_failed"])
    lines.append("| compile unknown | %d |" % totals["compile_unknown"])
    lines.append("")

    if "examples_checked" in totals:
        frun = ledger.get("fidelity_run") or {}
        lines.append("## Fidelity (ANTLR oracle vs PARG artifacts)")
        lines.append("")
        if frun:
            lines.append("Oracle examples run through the sealed artifacts "
                         "(tools/antlr/audit_examples.py; parsanol `%s`, "
                         "run %s)." % (frun.get("parsanol_version", "?"),
                                       frun.get("generated_at", "?")))
            lines.append("")
        lines.append("| metric | count |")
        lines.append("|---|---:|")
        lines.append("| oracle-available units | %d |"
                     % totals["oracle_available_units"])
        lines.append("| units with examples checked | %d |"
                     % totals["oracle_example_units"])
        lines.append("| oracle-compared units | %d |"
                     % totals.get("oracle_compared_units", 0))
        lines.append("| examples checked | %d |"
                     % totals["examples_checked"])
        lines.append("| oracle-compared examples | %d |"
                     % totals.get("oracle_compared_examples", 0))
        lines.append("| ANTLR accepted / rejected | %d / %d |"
                     % (totals["oracle_accepted"],
                        totals["oracle_rejected"]))
        lines.append("| PARG accepted / rejected / timeout / skip | "
                     "%d / %d / %d / %d |"
                     % (totals["parg_accepted"], totals["parg_rejected"],
                        totals["parg_timeout"], totals["parg_skip"]))
        lines.append("| accept/reject agreement (oracle-compared) | %d |"
                     % totals["agree"])
        lines.append("| mismatches (oracle-only / PARG-only) | %d (%d / %d) |"
                     % (totals["mismatches"], totals["oracle_only"],
                        totals["parg_only"]))
        lines.append("| units accepting >= 1 upstream example | %d |"
                     % totals["units_accepting_upstream_example"])
        lines.append("| units accepting >= 1 ANTLR-accepted example | %d |"
                     % totals["units_accepting_oracle_accepted"])
        lines.append("| units accepting zero upstream examples | %d |"
                     % totals["units_zero_accept"])
        lines.append("")
        lines.append("PARG rows cover every checked example, including those "
                     "of oracle-unavailable units; ANTLR comparison and "
                     "agreement rows cover only the oracle-compared examples.")
        lines.append("")
        causes = totals.get("fidelity_gap_causes") or {}
        if causes:
            lines.append("### Fidelity gaps by cause")
            lines.append("")
            lines.append("Per-unit `fidelity_gap_cause` + `fidelity_gap` in "
                         "`ledger.json` record each unit that accepts zero "
                         "upstream examples or fewer than ANTLR.")
            lines.append("")
            lines.append("| cause | units | sample units |")
            lines.append("|---|---:|---|")
            cause_ids = {}
            for u in ledger["units"]:
                c = u.get("fidelity_gap_cause")
                if c:
                    cause_ids.setdefault(c, []).append(u["id"])
            for cause in sorted(causes, key=lambda c: (-causes[c], c)):
                ids = sorted(cause_ids.get(cause, []))
                sample = ", ".join(ids[:8])
                if len(ids) > 8:
                    sample += ", ..."
                lines.append("| %s | %d | %s |"
                             % (cause, causes[cause], sample))
            lines.append("")
            decisions = totals.get("adaptive_prediction_decisions") or {}
            if decisions:
                lines.append("### Adaptive prediction (grammars#61)")
                lines.append("")
                lines.append(
                    "The `adaptive-prediction` causes are the ordered-choice "
                    "residue ANTLR resolves with ALL(*) adaptive prediction "
                    "(the alternative depends on the caller context). Class "
                    "(a) -- a fixed-length lookahead from the caller -- is "
                    "lowered by the converter: every ambiguous parser rule "
                    "(>= 2 alternatives sharing a first character) guards "
                    "its alternatives with the caller follow class and keeps "
                    "the unguarded alternatives as the fallback "
                    "(`tools/antlr/README.md`). What the guard does not "
                    "clear is class (b), with one decision per unit "
                    "(`adaptive_prediction.decision` in `ledger.json`):")
                lines.append("")
                lines.append("| decision | meaning | units | sample units |")
                lines.append("|---|---|---:|---|")
                meaning = {
                    "token-layer": "an overlapping pair that are both token "
                                   "references: the ANTLR lexer decides by "
                                   "longest match (parsanol-rs#1105)",
                    "precedence-rewrite": "a left-recursive rule with "
                                          "overlapping alternatives: "
                                          "precedence, not follow",
                    "tracked-gap": "possessive loop/optional or unbounded "
                                   "follow: a named engine gap "
                                   "(parsanol-rs#1078)",
                }
                dec_ids = {}
                for u in ledger["units"]:
                    ap = u.get("adaptive_prediction")
                    if ap:
                        dec_ids.setdefault(ap["decision"], []).append(u["id"])
                for d in sorted(decisions, key=lambda d: (-decisions[d], d)):
                    ids = sorted(dec_ids.get(d, []))
                    sample = ", ".join(ids[:6])
                    if len(ids) > 6:
                        sample += ", ..."
                    lines.append("| %s | %s | %d | %s |"
                                 % (d, meaning.get(d, ""), decisions[d],
                                    sample))
                lines.append("")
            tlb = totals.get("token_layer_bound")
            if tlb:
                lines.append("### Token layer (parsanol-rs#1105)")
                lines.append("")
                lines.append(
                    "The engine's additive lexer token layer ships in engine "
                    "1.8.28 (`tokens { ... }`: named token rules per mode, "
                    "longest match, skip/channels, `type`, `more`, the mode "
                    "stack, `EOF`). Of the %d gap units, the lexical share "
                    "it addresses (per-unit `token_layer_bound` in "
                    "`ledger.json`: the lexer commands beyond `-> skip`, "
                    "modes, and token-pair ambiguous rules):"
                    % tlb["gap_units"])
                lines.append("")
                lines.append("| class | units |")
                lines.append("|---|---:|")
                lines.append("| overlapping token-reference choice "
                             "(`adaptive_prediction.decision = token-layer`) "
                             "| %d |" % tlb["decision_token_layer"])
                cmd_txt = ", ".join(
                    "`%s` %d" % (k, v)
                    for k, v in tlb.get("command_units", {}).items())
                lines.append("| lexer commands beyond `-> skip` (%s) | %d |"
                             % (cmd_txt, tlb["commands_beyond_skip"]))
                lines.append("| either class (upper bound) | %d |"
                             % tlb["union_decision_or_commands"])
                lines.append("")
                lines.append(
                    "%d of the %d token-layer decision units are pure "
                    "longest match (no commands beyond `-> skip`); %d gap "
                    "units use lexer modes and %d use `more`; of the %d "
                    "converter-dropped units %d use commands beyond `-> skip`."
                    % (tlb["decision_token_layer_no_commands"],
                       tlb["decision_token_layer"], tlb["modes"],
                       tlb["more"], tlb["converter_dropped"],
                       tlb["converter_dropped_commands"]))
                lines.append("")
                lines.append(
                    "The converter emits the block under `PARG_TOKEN_LAYER=1` "
                    "(`tools/antlr/README.md`); the Ruby PARG compiler parses "
                    "`tokens { ... }` from gem 1.8.33.1 (parsanol-ruby#800). "
                    "Converter token-layer round (2026-12-29, "
                    "`benchmarks/antlr-port/results/2026-12-29-token-layer.md`): "
                    "verilog_verilog_verilog and verilog_verilog_verilogpre "
                    "0/11 -> 1/11 accepted (agreement 10 -> 11; the mode "
                    "stack + `more` accepts unicode_macros.v), "
                    "asm_ptx_ptx-isa-1.0 0/1 -> 1/1 (agreement 0 -> 1; "
                    "PARAM_VAR_NAME beats IDENTIFIER by longest match), "
                    "asm8080 0/20 with the first-failure offsets moved past "
                    "the lexical contest (1173/29/22/27/... -> "
                    "14237/1235/12970/...; the residue is parser-level). "
                    "Round 13 (2026-12-29, `benchmarks/antlr-port/results/"
                    "2026-12-29-fidelity-round-13.md`): the greedy loop "
                    "normal form (`(Y R)* Y` -> `Y (R Y)*`) and the guard "
                    "distribution over the optional-backtracking alternation "
                    "close the parser-level residue — asm8080's token-layer "
                    "emission now accepts 11/20 (agreement 9 -> 20, "
                    "oracle-only 11 -> 0; greedy loop alone 8/20, guard "
                    "distribution adds three). Round 14 (2026-12-30, "
                    "`benchmarks/antlr-port/results/"
                    "2026-12-30-token-layer-rebake-r14.md`): the five named "
                    "token-layer units are re-baked with parsanol 1.8.33.1 — "
                    "asm_asm8080 0 -> 11 of 20 accepted (agreement 9 -> 20, "
                    "oracle-only 11 -> 0), asm_ptx_ptx-isa-1.0 0/1 -> 1/1 "
                    "(agreement 0 -> 1), verilog_verilog_verilog and "
                    "verilog_verilog_verilogpre 0/11 -> 1/11 (agreement "
                    "10 -> 11), basic_fullbasic 16/20 -> 19/20 (agreement "
                    "16 -> 19, oracle-only 4 -> 1). The round then measured "
                    "every classic-profile token-layer-bound gap unit (112 "
                    "units, 456 oracle-only examples) with the same "
                    "converter and compiler: 55 units improved (+182 "
                    "accepted, +182 agreement, no PARG-only accepts or "
                    "timeouts) and are re-baked with the token layer (31 gap "
                    "units cleared), 5 regressed and stay guard-lowered "
                    "(cowsel -1, cql3 -14, fdo91 -6, koka -4, plm -2) and 52 "
                    "are unchanged (vale 9/10, ixml 0/20). bibtex's token "
                    "layer accepts examples/references.bib (0/1 -> 1/1) but "
                    "is not re-baked: its committed artifact is semalume (32 "
                    "token captures) and the token-layer emission does not "
                    "emit semalume token captures (the engine ignores "
                    "captures inside `tokens { ... }` rules). The compiler's "
                    "embedded test runner still uses the pure Ruby "
                    "interpreter, which does not implement the token layer "
                    "(`Parsanol::Atoms::Tokens#try` raises NotImplementedError; "
                    "parse with mode: :native), so the re-baked token-layer "
                    "grammars carry no `test { ... }` blocks; the 1.8.33.1 "
                    "compiler is also pathologically slow on the large "
                    "semalume grammars (sql_plsql compile >23 min CPU vs "
                    "1m15s under 1.8.18.3), so CI tests the guard-lowered "
                    "grammars with 1.8.18.3 and the token-layer grammars with "
                    "1.8.33.1. Round 15 (2026-12-30, "
                    "`benchmarks/antlr-port/results/"
                    "2026-12-30-fidelity-round-15.md`): converter fixes — "
                    "the greedy-plus lexer tail longest-match rewrite (`A+ Y` "
                    "-> `A A*? !( A+? Y ) Y`; tcpdump DESTINATION "
                    "`~[ \\t\\r\\n<>]+ ':'`), a parser literal guard against "
                    "a longer default-mode token (`\":\" !( \"=\" )`; the "
                    "fresh guard-lowered pluscal emission returns to 10/11 "
                    "from the 2/11 trivia-padding regression), the identifier "
                    "boundary guard only when an identifier token rule can "
                    "match the literal (gerber `NAME` vs `FS`), and the mode "
                    "`type(X)` alias placeholder fix (gerber `tokens { FIELD "
                    "}`). Re-baked tcpdump 1/10 -> 10/10 accepted (agreement "
                    "1 -> 10, oracle-only 9 -> 0, cleared), gerber 8/10 -> "
                    "10/10 (agreement 8 -> 10, oracle-only 2 -> 0, cleared) "
                    "and ruleworks 0/3 -> 2/3 accepted (agreement 0 -> 2, "
                    "oracle-only 3 -> 1, adaptive-prediction -> "
                    "adaptive-prediction-partial; count.rul and tourney.rul "
                    "accept, advent.rul stays a false reject and rejects "
                    "slowly, ~6 s Ruby / ~2.3 s native); the other 18 changed "
                    "classic-profile gap units measure flat (ixml, orc, "
                    "plexil, plm, pluscal 10/11, ...). The changed token-layer "
                    "gap units were measured with the token layer and keep "
                    "their committed artifacts: sql_snowflake 16 -> 15 "
                    "accepted (4 timeouts under the 8 s runner budget) and "
                    "sql_teradata_teradatasql flat 18/20 (1 timeout); the "
                    "other 23 token-layer gap units have identical emission. "
                    "Agreement 3092 -> "
                    "3105, mismatches 418 -> 405 (oracle-only 412 -> 399), "
                    "gap units 113 -> 111 (converter-dropped-partial 11 -> "
                    "10, adaptive-prediction 15 -> 14). Round 16 "
                    "(2026-12-30, `benchmarks/antlr-port/results/"
                    "2026-12-30-round-16-token-captures.md`): the token "
                    "layer now carries the semalume token captures inside "
                    "its token rule bodies (`NAME = ( body ) as NAME`) and "
                    "the engine binds them like classic captures "
                    "(parsanol-rs#1182), so the 32 semalume-profile "
                    "token-layer-bound gap units could be swept with the "
                    "token layer for the first time: 18 improved (+64 "
                    "accepted, +65 agreement, no PARG-only accepts) and are "
                    "re-baked with the token layer and the semalume profile "
                    "(13 gaps cleared; gherkin 2 -> 20 of 20, moo 0 -> 7, "
                    "sql_tsql 4 -> 13 of 20, kql 6 -> 10, thrift 17 -> 20, "
                    "terraform 12 -> 15, bibtex 0 -> 1), 12 measure flat and "
                    "2 regressed (dylan -2, rexx -1) and stay on their "
                    "semalume guard-lowered artifacts. The re-baked "
                    "artifacts' corpus digests were baked with the new "
                    "engine (parsanol-rs#1182; the 4-runtime replay gates "
                    "follow the engine release).")
                lines.append("")

    lines.append("## Tier distribution (parser rules)")
    lines.append("")
    lines.append("| tier | parser rules | units |")
    lines.append("|---|---|---:|")
    labels = {"A": "<= 50", "B": "51-200", "C": "201-500", "D": "> 500",
              "unknown": "unknown"}
    for tier in ("A", "B", "C", "D", "unknown"):
        if tier in totals["by_tier"]:
            lines.append("| %s | %s | %d |" % (
                tier, labels[tier], totals["by_tier"][tier]))
    lines.append("")

    lines.append("## Kind distribution")
    lines.append("")
    lines.append("| kind | units |")
    lines.append("|---|---:|")
    for kind in sorted(totals["by_kind"]):
        lines.append("| %s | %d |" % (kind, totals["by_kind"][kind]))
    lines.append("")

    lines.append("## Lite coverage (semalume/grammars)")
    lines.append("")
    lines.append("| status | units |")
    lines.append("|---|---:|")
    lines.append("| matched | %d |" % totals["lite_matched"])
    lines.append("| not matched | %d |" % totals["lite_unmatched"])
    lines.append("| semalume languages matched | %d |" % totals.get(
        "semalume_languages_matched", 0))
    lines.append("")

    lines.append("## Grammar profile")
    lines.append("")
    lines.append("| profile | units |")
    lines.append("|---|---:|")
    for prof in ("parser", "tokenizer"):
        lines.append("| %s | %d |" % (
            prof, totals.get("by_grammar_profile", {}).get(prof, 0)))
    lines.append("")

    lines.append("## Semalume language mapping")
    lines.append("")
    lines.append("Per-unit `semalume_language` in `ledger.json` records the "
                 "matched Semalume language dir (via dir segments, manifest "
                 "aliases or a normalized prefix).")
    lines.append("")
    lines.append("| semalume language | units |")
    lines.append("|---|---:|")
    by_lang = {}
    for u in ledger["units"]:
        lang = u.get("semalume_language")
        if lang:
            by_lang[lang] = by_lang.get(lang, 0) + 1
    for lang, n in sorted(by_lang.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append("| %s | %d |" % (lang, n))
    lines.append("")

    lines.append("## Compile status")
    lines.append("")
    lines.append("| status | units |")
    lines.append("|---|---:|")
    lines.append("| ok | %d |" % totals["compile_ok"])
    lines.append("| failed | %d |" % totals["compile_failed"])
    lines.append("| unknown | %d |" % totals["compile_unknown"])
    lines.append("")

    lines.append("## Top 10 largest units by parser rules")
    lines.append("")
    lines.append("| id | kind | tier | parser_rules | lexer_rules | "
                 "compile | lite | semalume | profile | examples |")
    lines.append("|---|---|---|---:|---:|---|---|---|---|---:|")
    top = sorted(
        (u for u in ledger["units"] if u["parser_rules"] is not None),
        key=lambda u: (-u["parser_rules"], u["id"]))[:10]
    for u in top:
        lines.append("| %s | %s | %s | %d | %d | %s | %s | %s | %s | %d |" % (
            u["id"], u["kind"], u["tier"] or "unknown", u["parser_rules"],
            u["lexer_rules"], compile_status(u["compile_ok"]),
            "yes" if u["lite"] else "no", u.get("semalume_language") or "—",
            u.get("grammar_profile", "—"), u["examples"]))
    lines.append("")

    lines.append("## Known gaps")
    lines.append("")
    lines.append("- `_scripts/templates` — not a language (a grammars-v4 tooling template directory); not ported.")
    lines.append("- `bcpl_ignore_bcpl` / `bcpl_ignore_bcpl_2` — upstream ANTLR rejects the grammar (`error(119): mutually left-recursive`); PARG likewise refuses indirect left recursion — tracked gap.")
    lines.append("- `csharp_v6_CSharp` — case-insensitive id collision with `csharp_v6_csharp` and an action-only preprocessor grammar (every rule is a semantic-action call) — tracked gap.")
    for uid in sorted(EXPLICIT_GAP_NOTES):
        lines.append("- `%s` — %s." % (uid, EXPLICIT_GAP_NOTES[uid]))
    lines.append("- Fidelity: the port is a PEG grammar over ANTLR token-stream grammars. PEG ordered choice replaces ANTLR adaptive prediction; semantic predicates, embedded actions, lexer modes and token-level `~` sets are dropped (token-level `~` sets are approximated as a negative lookahead on every excluded element before any char; each flagged per unit in the conversion report); `caseInsensitive = true` is honoured (`%i` folds); `-> skip` / `-> channel(HIDDEN)` become the PARG `skip = trivia` declaration. The ANTLR oracle (tools/antlr/oracle) records the reference accept/reject on the same examples.")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gv4", default="/tmp/gv4-plain")
    ap.add_argument("--report", default="/tmp/antlr-out/report.json")
    ap.add_argument("--compile-results", default="/tmp/compile_results.json")
    ap.add_argument("--semalume", default=None,
                    help="Semalume languages dir (default: $SEMALUME_LANGUAGES_DIR, "
                         "a sibling semalume/grammars/languages checkout, or "
                         "~/src/semalume/grammars/languages)")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "coverage"))
    ap.add_argument("--audit", default=None,
                    help="tools/antlr/audit_examples.py results JSON; adds "
                         "per-unit oracle/PARG acceptance fields and totals")
    args = ap.parse_args()

    units = discover_units(args.gv4)
    report_list = load_json(args.report)
    reports = {}
    if isinstance(report_list, list):
        reports = {r.get("id"): r for r in report_list if r.get("id")}
    elif isinstance(report_list, dict):
        reports = report_list

    compile_list = load_json(args.compile_results)
    compile_by_id = {}
    if isinstance(compile_list, list):
        for entry in compile_list:
            fname = entry.get("file")
            if not fname:
                continue
            if fname.endswith(".parg"):
                fname = fname[:-len(".parg")]
            compile_by_id[fname] = entry.get("ok")

    semalume_dir = args.semalume or default_semalume_dir(ROOT)
    lite_keys = load_lite_languages(semalume_dir)
    commit, commit_date = git_upstream(args.gv4)

    audit = load_json(args.audit)
    audit_units = {}
    fidelity_run = None
    if isinstance(audit, dict):
        audit_units = {r["id"]: r for r in audit.get("units", [])
                       if r.get("id")}
        fidelity_run = {
            "generated_at": audit.get("generated_at"),
            "parsanol_version": audit.get("parsanol_version"),
        }
    existing = load_json(os.path.join(args.out_dir, "ledger.json"))
    existing_by_id = {}
    if isinstance(existing, dict):
        existing_by_id = {u.get("id"): u for u in existing.get("units", [])
                          if u.get("id")}

    ledger_units = []
    upstream_files = {}
    for unit in sorted(units, key=lambda u: u["id"]):
        rep = reports.get(unit["id"], {})
        parser_rules = rep.get("parser_rules")
        lexer_rules = rep.get("lexer_rules")
        examples = count_examples(args.gv4, unit["dir"])
        aid = artifact_id(unit["id"])
        compile_ok = compile_by_id.get(aid)
        if compile_ok is None:
            compile_ok = compile_by_id.get(unit["id"])
        if compile_ok is None and unit["id"] in existing_by_id:
            compile_ok = existing_by_id[unit["id"]].get("compile_ok")
        lite_lang = semalume_language_for(unit, lite_keys)
        entry = {
            "id": unit["id"],
            "dir": unit["dir"],
            "name": unit["name"],
            "kind": unit["kind"],
            "files": list(unit["files"]),
            "artifact_id": aid,
            "parser_rules": parser_rules,
            "lexer_rules": lexer_rules,
            "tier": tier_for(parser_rules),
            "examples": examples,
            "compile_ok": compile_ok,
            "lite": lite_lang is not None,
            "semalume_language": lite_lang,
            "grammar_profile": grammar_profile(unit),
        }
        rec = audit_units.get(unit["id"]) if audit_units else None
        if rec is not None:
            entry.update({
                "oracle_available": bool(rec.get("oracle_available")),
                "oracle_reason": rec.get("oracle_reason") or None,
                "examples_checked": (rec.get("examples", 0)
                                     if rec.get("has_artifact") else 0),
                "oracle_accepted": rec.get("oracle_accepted", 0),
                "oracle_rejected": rec.get("oracle_rejected", 0),
                "parg_accepted": rec.get("parg_accepted", 0),
                "parg_rejected": rec.get("parg_rejected", 0),
                "parg_timeout": rec.get("parg_timeout", 0),
                "parg_skip": rec.get("parg_skip", 0),
                "agree": rec.get("agree", 0),
                "mismatches": rec.get("mismatches", 0),
                "oracle_only": rec.get("oracle_only", 0),
                "parg_only": rec.get("parg_only", 0),
                "accepts_upstream": bool(rec.get("accepts_upstream")),
                "accepts_oracle_accepted": bool(
                    rec.get("accepts_oracle_accepted")),
            })
            cause, detail = classify_fidelity_gap(rec, rep)
            entry["fidelity_gap_cause"] = cause
            entry["fidelity_gap"] = detail
            if cause and cause.startswith("adaptive-prediction"):
                cl_ = choice_lookahead_of(rep)
                entry["adaptive_prediction"] = {
                    "decision": adaptive_prediction_decision(rep),
                    "ambiguous_rules": len(cl_.get("ambiguous") or []),
                    "guarded_rules": len(cl_.get("guarded") or []),
                    "token_ambiguous_rules": len(
                        cl_.get("token_ambiguous") or []),
                    "lr_ambiguous_rules": len(cl_.get("lr_ambiguous") or []),
                    "token_ambiguous": sorted(
                        cl_.get("token_ambiguous") or [])[:8],
                    "lr_ambiguous": sorted(cl_.get("lr_ambiguous") or [])[:8],
                }
            note = EXPLICIT_GAP_NOTES.get(unit["id"])
            if note and cause:
                entry["fidelity_gap_explicit"] = note
            if rec.get("runner_error"):
                entry["fidelity_runner_error"] = rec["runner_error"]
        ledger_units.append(entry)
        for fname in unit["files"]:
            rel = os.path.join(unit["dir"], fname).replace(os.sep, "/")
            full = os.path.join(args.gv4, rel)
            if rel not in upstream_files:
                if not os.path.isfile(full):
                    raise FileNotFoundError(full)
                upstream_files[rel] = sha256_file(full)

    for entry in ledger_units:
        if (entry.get("fidelity_gap_cause") or "") in TOKEN_LAYER_CAUSES:
            beyond, modes = token_layer_lexer_scan(args.gv4, entry)
            ap = entry.get("adaptive_prediction") or {}
            entry["token_layer_bound"] = {
                "commands_beyond_skip": sorted(beyond),
                "modes": len(modes),
                "more": "more" in beyond,
                "token_ambiguous_rules": ap.get("token_ambiguous_rules", 0),
            }

    by_tier = {"A": 0, "B": 0, "C": 0, "D": 0, "unknown": 0}
    by_kind = {}
    for u in ledger_units:
        by_tier[u["tier"] if u["tier"] is not None else "unknown"] += 1
        by_kind[u["kind"]] = by_kind.get(u["kind"], 0) + 1

    totals = {
        "units": len(ledger_units),
        "by_tier": by_tier,
        "by_kind": dict(sorted(by_kind.items())),
        "compile_ok": sum(1 for u in ledger_units if u["compile_ok"] is True),
        "compile_failed": sum(1 for u in ledger_units
                              if u["compile_ok"] is False),
        "compile_unknown": sum(1 for u in ledger_units
                               if u["compile_ok"] is None),
        "lite_matched": sum(1 for u in ledger_units if u["lite"]),
        "lite_unmatched": sum(1 for u in ledger_units if not u["lite"]),
        "by_grammar_profile": {
            prof: sum(1 for u in ledger_units
                      if u["grammar_profile"] == prof)
            for prof in ("parser", "tokenizer")},
        "semalume_languages_matched": len(
            {u["semalume_language"] for u in ledger_units
             if u["semalume_language"]}),
        "examples_present": sum(1 for u in ledger_units if u["examples"] > 0),
    }

    if audit_units:
        have = [u for u in ledger_units if "examples_checked" in u]
        checked = [u for u in have if u["examples_checked"] > 0]
        gap_causes = {}
        for u in have:
            c = u.get("fidelity_gap_cause")
            if c:
                gap_causes[c] = gap_causes.get(c, 0) + 1
        ap_decisions = {}
        for u in have:
            ap = u.get("adaptive_prediction")
            if ap:
                d = ap["decision"]
                ap_decisions[d] = ap_decisions.get(d, 0) + 1
        totals.update({
            "oracle_available_units": sum(
                1 for u in have if u["oracle_available"]),
            "oracle_example_units": len(checked),
            "oracle_compared_units": sum(
                1 for u in checked
                if u["oracle_accepted"] + u["oracle_rejected"] > 0),
            "examples_checked": sum(
                u["examples_checked"] for u in checked),
            "oracle_compared_examples": sum(
                u["oracle_accepted"] + u["oracle_rejected"]
                for u in checked),
            "oracle_accepted": sum(u["oracle_accepted"] for u in checked),
            "oracle_rejected": sum(u["oracle_rejected"] for u in checked),
            "parg_accepted": sum(u["parg_accepted"] for u in checked),
            "parg_rejected": sum(u["parg_rejected"] for u in checked),
            "parg_timeout": sum(u["parg_timeout"] for u in checked),
            "parg_skip": sum(u["parg_skip"] for u in checked),
            "agree": sum(u["agree"] for u in checked),
            "mismatches": sum(u["mismatches"] for u in checked),
            "oracle_only": sum(u["oracle_only"] for u in checked),
            "parg_only": sum(u["parg_only"] for u in checked),
            "units_accepting_upstream_example": sum(
                1 for u in have if u["accepts_upstream"]),
            "units_accepting_oracle_accepted": sum(
                1 for u in have if u["accepts_oracle_accepted"]),
            "units_zero_accept": sum(
                1 for u in have
                if u["examples_checked"] > 0 and not u["accepts_upstream"]),
            "fidelity_gap_causes": dict(sorted(
                gap_causes.items(), key=lambda kv: (-kv[1], kv[0]))),
            "adaptive_prediction_decisions": dict(sorted(
                ap_decisions.items(), key=lambda kv: (-kv[1], kv[0]))),
        })
        tl_units = [u for u in have
                    if (u.get("fidelity_gap_cause") or "") in TOKEN_LAYER_CAUSES]
        tl_dec = [u for u in tl_units
                  if (u.get("adaptive_prediction") or {}).get("decision")
                  == "token-layer"]
        tl_cmd = [u for u in tl_units
                  if (u.get("token_layer_bound") or {}).get(
                      "commands_beyond_skip")]
        cmd_counter = {}
        for u in tl_cmd:
            for c in u["token_layer_bound"]["commands_beyond_skip"]:
                cmd_counter[c] = cmd_counter.get(c, 0) + 1
        totals["token_layer_bound"] = {
            "gap_units": len(tl_units),
            "decision_token_layer": len(tl_dec),
            "decision_token_layer_no_commands": sum(
                1 for u in tl_dec
                if not (u.get("token_layer_bound") or {}).get(
                    "commands_beyond_skip")),
            "commands_beyond_skip": len(tl_cmd),
            "command_units": dict(sorted(
                cmd_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
            "modes": sum(1 for u in tl_units
                         if (u.get("token_layer_bound") or {}).get("modes")),
            "more": sum(1 for u in tl_units
                        if (u.get("token_layer_bound") or {}).get("more")),
            "union_decision_or_commands": len(
                {u["id"] for u in tl_dec} | {u["id"] for u in tl_cmd}),
            "converter_dropped": sum(
                1 for u in tl_units
                if u["fidelity_gap_cause"].startswith("converter-dropped")),
            "converter_dropped_commands": sum(
                1 for u in tl_units
                if u["fidelity_gap_cause"].startswith("converter-dropped")
                and (u.get("token_layer_bound") or {}).get(
                    "commands_beyond_skip")),
        }

    ledger = {
        "generated_at": datetime.now(timezone.utc).replace(
            microsecond=0).isoformat(),
        "upstream": {
            "repo": REPO,
            "url": URL,
            "commit": commit,
            "commit_date": commit_date,
        },
        "totals": totals,
        "units": ledger_units,
    }
    if fidelity_run:
        ledger["fidelity_run"] = fidelity_run

    upstream = {
        "repo": REPO,
        "url": URL,
        "commit": commit,
        "commit_date": commit_date,
        "files": dict(sorted(upstream_files.items())),
    }

    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "ledger.json"), "w",
              encoding="utf-8") as fh:
        json.dump(ledger, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(args.out_dir, "ANTLR-UPSTREAM.json"), "w",
              encoding="utf-8") as fh:
        json.dump(upstream, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(args.out_dir, "ledger.md"), "w",
              encoding="utf-8") as fh:
        fh.write(render_markdown(ledger, len(upstream_files)) + "\n")

    # Acceptance item (b) of parsanol/grammars#6: the converter's
    # unsupported-construct diagnosis must be persisted for EVERY unit, not
    # only the ones the ledger flags as fidelity gaps.
    write_diagnostics(
        reports, args.out_dir, unit_ids=[u["id"] for u in units],
        upstream={"repo": REPO, "url": URL, "commit": commit,
                  "commit_date": commit_date})

    print("units:", totals["units"])
    print("by_tier:", totals["by_tier"])
    print("by_kind:", totals["by_kind"])
    print("compile ok/failed/unknown: %d/%d/%d" % (
        totals["compile_ok"], totals["compile_failed"],
        totals["compile_unknown"]))
    print("lite matched:", totals["lite_matched"])
    print("examples present:", totals["examples_present"])
    if "examples_checked" in totals:
        print("fidelity: examples %d, agree %d, mismatches %d "
              "(oracle-only %d, parg-only %d), units accepting upstream %d, "
              "zero-accept %d" % (
                  totals["examples_checked"], totals["agree"],
                  totals["mismatches"], totals["oracle_only"],
                  totals["parg_only"],
                  totals["units_accepting_upstream_example"],
                  totals["units_zero_accept"]))
        print("fidelity gap causes:", totals["fidelity_gap_causes"])
    print("upstream files:", len(upstream_files))
    print("wrote:", args.out_dir)


if __name__ == "__main__":
    main()
