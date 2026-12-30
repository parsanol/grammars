# ANTLR grammars-v4 coverage ledger

- Generated: 2026-12-30T12:15:30+00:00
- Upstream: antlr/grammars-v4 @ `7f7aa9e10e45596fd3620718409fc998b3664ec7` (2026-12-18T17:14:08-06:00)
- Pinned grammar files: 755 (sha256 in `coverage/ANTLR-UPSTREAM.json`)

## Totals

| metric | count |
|---|---:|
| units | 556 |
| units with examples | 505 |
| lite matched | 239 |
| compile ok | 552 |
| compile failed | 2 |
| compile unknown | 2 |

## Fidelity (ANTLR oracle vs PARG artifacts)

Oracle examples run through the sealed artifacts (tools/antlr/audit_examples.py; parsanol `1.8.33.1`, run 2026-12-30T11:42:45+00:00).

| metric | count |
|---|---:|
| oracle-available units | 455 |
| units with examples checked | 500 |
| oracle-compared units | 418 |
| examples checked | 4589 |
| oracle-compared examples | 3510 |
| ANTLR accepted / rejected | 2970 / 540 |
| PARG accepted / rejected / timeout / skip | 2928 / 1660 / 1 / 0 |
| accept/reject agreement (oracle-compared) | 3170 |
| mismatches (oracle-only / PARG-only) | 340 (334 / 5) |
| units accepting >= 1 upstream example | 417 |
| units accepting >= 1 ANTLR-accepted example | 378 |
| units accepting zero upstream examples | 83 |

PARG rows cover every checked example, including those of oracle-unavailable units; ANTLR comparison and agreement rows cover only the oracle-compared examples.

### Fidelity gaps by cause

Per-unit `fidelity_gap_cause` + `fidelity_gap` in `ledger.json` record each unit that accepts zero upstream examples or fewer than ANTLR.

| cause | units | sample units |
|---|---:|---|
| adaptive-prediction-partial | 77 | agc, alloy, alm, apl, aql, arden, asl, asm_asmMASM, ... |
| oracle-unavailable | 43 | ada_ada2012, ada_ada2022, antlr_antlr2, antlr_antlr3, antlr_antlr4, awk, bison, c, ... |
| adaptive-prediction | 11 | alf, asm_ptx_ptx-isa-2.1, bliss, blyx, clu, corundum, ixml, memcached_protocol, ... |
| converter-dropped-partial | 7 | autocode, rexx, solidity, sql_sqlite, sql_starrocks, tcl, toml |
| parg-only-accepts | 4 | css3, edn, sql_mysql_Positive-Technologies, vba_vba_like |
| converter-dropped | 3 | tinyos_nesc, unreal_angelscript, vba_vba_cc |
| no-artifact | 3 | _scripts_templates, bcpl_ignore_bcpl, bcpl_ignore_bcpl_2 |

### Adaptive prediction (grammars#61)

The `adaptive-prediction` causes are the ordered-choice residue ANTLR resolves with ALL(*) adaptive prediction (the alternative depends on the caller context). Class (a) -- a fixed-length lookahead from the caller -- is lowered by the converter: every ambiguous parser rule (>= 2 alternatives sharing a first character) guards its alternatives with the caller follow class and keeps the unguarded alternatives as the fallback (`tools/antlr/README.md`). What the guard does not clear is class (b), with one decision per unit (`adaptive_prediction.decision` in `ledger.json`):

| decision | meaning | units | sample units |
|---|---|---:|---|
| token-layer | an overlapping pair that are both token references: the ANTLR lexer decides by longest match (parsanol-rs#1105) | 63 | agc, alf, apl, aql, asl, asm_asmMASM, ... |
| tracked-gap | possessive loop/optional or unbounded follow: a named engine gap (parsanol-rs#1078) | 18 | alm, arden, cowsel, cpl, creole, esolang_whenever, ... |
| precedence-rewrite | a left-recursive rule with overlapping alternatives: precedence, not follow | 7 | alloy, clu, esolang_cool, mizar, orc, plexil, ... |

### Token layer (parsanol-rs#1105)

The engine's additive lexer token layer ships in engine 1.8.28 (`tokens { ... }`: named token rules per mode, longest match, skip/channels, `type`, `more`, the mode stack, `EOF`). Of the 98 gap units, the lexical share it addresses (per-unit `token_layer_bound` in `ledger.json`: the lexer commands beyond `-> skip`, modes, and token-pair ambiguous rules):

| class | units |
|---|---:|
| overlapping token-reference choice (`adaptive_prediction.decision = token-layer`) | 63 |
| lexer commands beyond `-> skip` (`channel` 35, `popMode` 8, `pushMode` 8, `type` 5, `mode` 3) | 40 |
| either class (upper bound) | 74 |

34 of the 63 token-layer decision units are pure longest match (no commands beyond `-> skip`); 9 gap units use lexer modes and 0 use `more`; of the 10 converter-dropped units 8 use commands beyond `-> skip`.

The converter emits the block under `PARG_TOKEN_LAYER=1` (`tools/antlr/README.md`); the Ruby PARG compiler parses `tokens { ... }` from gem 1.8.33.1 (parsanol-ruby#800). Converter token-layer round (2026-12-29, `benchmarks/antlr-port/results/2026-12-29-token-layer.md`): verilog_verilog_verilog and verilog_verilog_verilogpre 0/11 -> 1/11 accepted (agreement 10 -> 11; the mode stack + `more` accepts unicode_macros.v), asm_ptx_ptx-isa-1.0 0/1 -> 1/1 (agreement 0 -> 1; PARAM_VAR_NAME beats IDENTIFIER by longest match), asm8080 0/20 with the first-failure offsets moved past the lexical contest (1173/29/22/27/... -> 14237/1235/12970/...; the residue is parser-level). Round 13 (2026-12-29, `benchmarks/antlr-port/results/2026-12-29-fidelity-round-13.md`): the greedy loop normal form (`(Y R)* Y` -> `Y (R Y)*`) and the guard distribution over the optional-backtracking alternation close the parser-level residue — asm8080's token-layer emission now accepts 11/20 (agreement 9 -> 20, oracle-only 11 -> 0; greedy loop alone 8/20, guard distribution adds three). Round 14 (2026-12-30, `benchmarks/antlr-port/results/2026-12-30-token-layer-rebake-r14.md`): the five named token-layer units are re-baked with parsanol 1.8.33.1 — asm_asm8080 0 -> 11 of 20 accepted (agreement 9 -> 20, oracle-only 11 -> 0), asm_ptx_ptx-isa-1.0 0/1 -> 1/1 (agreement 0 -> 1), verilog_verilog_verilog and verilog_verilog_verilogpre 0/11 -> 1/11 (agreement 10 -> 11), basic_fullbasic 16/20 -> 19/20 (agreement 16 -> 19, oracle-only 4 -> 1). The round then measured every classic-profile token-layer-bound gap unit (112 units, 456 oracle-only examples) with the same converter and compiler: 55 units improved (+182 accepted, +182 agreement, no PARG-only accepts or timeouts) and are re-baked with the token layer (31 gap units cleared), 5 regressed and stay guard-lowered (cowsel -1, cql3 -14, fdo91 -6, koka -4, plm -2) and 52 are unchanged (vale 9/10, ixml 0/20). bibtex's token layer accepts examples/references.bib (0/1 -> 1/1) but is not re-baked: its committed artifact is semalume (32 token captures) and the token-layer emission does not emit semalume token captures (the engine ignores captures inside `tokens { ... }` rules). The compiler's embedded test runner still uses the pure Ruby interpreter, which does not implement the token layer (`Parsanol::Atoms::Tokens#try` raises NotImplementedError; parse with mode: :native), so the re-baked token-layer grammars carry no `test { ... }` blocks; the 1.8.33.1 compiler is also pathologically slow on the large semalume grammars (sql_plsql compile >23 min CPU vs 1m15s under 1.8.18.3), so CI tests the guard-lowered grammars with 1.8.18.3 and the token-layer grammars with 1.8.33.1. Round 15 (2026-12-30, `benchmarks/antlr-port/results/2026-12-30-fidelity-round-15.md`): converter fixes — the greedy-plus lexer tail longest-match rewrite (`A+ Y` -> `A A*? !( A+? Y ) Y`; tcpdump DESTINATION `~[ \t\r\n<>]+ ':'`), a parser literal guard against a longer default-mode token (`":" !( "=" )`; the fresh guard-lowered pluscal emission returns to 10/11 from the 2/11 trivia-padding regression), the identifier boundary guard only when an identifier token rule can match the literal (gerber `NAME` vs `FS`), and the mode `type(X)` alias placeholder fix (gerber `tokens { FIELD }`). Re-baked tcpdump 1/10 -> 10/10 accepted (agreement 1 -> 10, oracle-only 9 -> 0, cleared), gerber 8/10 -> 10/10 (agreement 8 -> 10, oracle-only 2 -> 0, cleared) and ruleworks 0/3 -> 2/3 accepted (agreement 0 -> 2, oracle-only 3 -> 1, adaptive-prediction -> adaptive-prediction-partial; count.rul and tourney.rul accept, advent.rul stays a false reject and rejects slowly, ~6 s Ruby / ~2.3 s native); the other 18 changed classic-profile gap units measure flat (ixml, orc, plexil, plm, pluscal 10/11, ...). The changed token-layer gap units were measured with the token layer and keep their committed artifacts: sql_snowflake 16 -> 15 accepted (4 timeouts under the 8 s runner budget) and sql_teradata_teradatasql flat 18/20 (1 timeout); the other 23 token-layer gap units have identical emission. Agreement 3092 -> 3105, mismatches 418 -> 405 (oracle-only 412 -> 399), gap units 113 -> 111 (converter-dropped-partial 11 -> 10, adaptive-prediction 15 -> 14). Round 16 (2026-12-30, `benchmarks/antlr-port/results/2026-12-30-round-16-token-captures.md`): the token layer now carries the semalume token captures inside its token rule bodies (`NAME = ( body ) as NAME`) and the engine binds them like classic captures (parsanol-rs#1182), so the 32 semalume-profile token-layer-bound gap units could be swept with the token layer for the first time: 18 improved (+64 accepted, +65 agreement, no PARG-only accepts) and are re-baked with the token layer and the semalume profile (13 gaps cleared; gherkin 2 -> 20 of 20, moo 0 -> 7, sql_tsql 4 -> 13 of 20, kql 6 -> 10, thrift 17 -> 20, terraform 12 -> 15, bibtex 0 -> 1), 12 measure flat and 2 regressed (dylan -2, rexx -1) and stay on their semalume guard-lowered artifacts. The re-baked artifacts' corpus digests were baked with the new engine (parsanol-rs#1182; the 4-runtime replay gates follow the engine release).

## Tier distribution (parser rules)

| tier | parser rules | units |
|---|---|---:|
| A | <= 50 | 348 |
| B | 51-200 | 148 |
| C | 201-500 | 46 |
| D | > 500 | 14 |
| unknown | unknown | 0 |

## Kind distribution

| kind | units |
|---|---:|
| combined | 334 |
| lexer | 2 |
| parser | 220 |

## Lite coverage (semalume/grammars)

| status | units |
|---|---:|
| matched | 239 |
| not matched | 317 |
| semalume languages matched | 125 |

## Grammar profile

| profile | units |
|---|---:|
| parser | 554 |
| tokenizer | 2 |

## Semalume language mapping

Per-unit `semalume_language` in `ledger.json` records the matched Semalume language dir (via dir segments, manifest aliases or a normalized prefix).

| semalume language | units |
|---|---:|
| sql | 41 |
| gas | 11 |
| javascript | 10 |
| java | 9 |
| csharp | 6 |
| python | 6 |
| ada | 5 |
| swift | 4 |
| verilog | 4 |
| xpath | 4 |
| antlr | 3 |
| cpp | 3 |
| objective_c | 3 |
| qbasic | 3 |
| r | 3 |
| bibtex | 2 |
| cobol | 2 |
| eiffel | 2 |
| fortran | 2 |
| glsl | 2 |
| kotlin | 2 |
| ocl | 2 |
| protobuf | 2 |
| racket | 2 |
| robot_framework | 2 |
| scala | 2 |
| smalltalk | 2 |
| turtle | 2 |
| vhdl | 2 |
| abnf | 1 |
| alloy | 1 |
| apex | 1 |
| apl | 1 |
| aspectj | 1 |
| awk | 1 |
| bicep | 1 |
| blueprint | 1 |
| bnf | 1 |
| brainfuck | 1 |
| c | 1 |
| capnp | 1 |
| clean | 1 |
| clojure | 1 |
| cmake | 1 |
| codeql | 1 |
| common_lisp | 1 |
| croc | 1 |
| css | 1 |
| cypher | 1 |
| dart | 1 |
| desktop | 1 |
| dot | 1 |
| dylan | 1 |
| ebnf | 1 |
| elixir | 1 |
| erlang | 1 |
| fan | 1 |
| floscript | 1 |
| gdscript | 1 |
| gherkin | 1 |
| go | 1 |
| graphql | 1 |
| haskell | 1 |
| html | 1 |
| http | 1 |
| icon | 1 |
| idl | 1 |
| json | 1 |
| json5 | 1 |
| koka | 1 |
| kql | 1 |
| lean | 1 |
| less | 1 |
| limbo | 1 |
| llvm | 1 |
| lua | 1 |
| make | 1 |
| matlab | 1 |
| miniscript | 1 |
| modelica | 1 |
| modula2 | 1 |
| moocode | 1 |
| odin | 1 |
| pascal | 1 |
| pddl | 1 |
| peg | 1 |
| php | 1 |
| pike | 1 |
| postscript | 1 |
| prolog | 1 |
| promql | 1 |
| properties | 1 |
| red | 1 |
| redcode | 1 |
| rego | 1 |
| restructuredtext | 1 |
| rexx | 1 |
| ruby | 1 |
| rust | 1 |
| sas | 1 |
| scss | 1 |
| sgf | 1 |
| sieve | 1 |
| snobol | 1 |
| snowball | 1 |
| solidity | 1 |
| sparql | 1 |
| spice | 1 |
| stan | 1 |
| supercollider | 1 |
| tcl | 1 |
| teal | 1 |
| terraform | 1 |
| thrift | 1 |
| tnt | 1 |
| toml | 1 |
| velocity | 1 |
| wast | 1 |
| webidl | 1 |
| wren | 1 |
| xml | 1 |
| xquery | 1 |
| yara | 1 |
| zig | 1 |
| zone | 1 |

## Compile status

| status | units |
|---|---:|
| ok | 552 |
| failed | 2 |
| unknown | 2 |

## Top 10 largest units by parser rules

| id | kind | tier | parser_rules | lexer_rules | compile | lite | semalume | profile | examples |
|---|---|---|---:|---:|---|---|---|---|---:|
| sql_plsql | parser | D | 1238 | 2493 | ok | yes | sql | parser | 190 |
| sql_db2 | parser | D | 1028 | 920 | ok | yes | sql | parser | 2 |
| edif300 | combined | D | 832 | 11 | ok | no | — | parser | 1 |
| sql_cockroachdb | parser | D | 808 | 732 | ok | yes | sql | parser | 1 |
| sql_mysql_Oracle | parser | D | 754 | 903 | ok | yes | sql | parser | 40 |
| sql_mysql_Oracle_original | parser | D | 754 | 903 | ok | yes | sql | parser | 0 |
| verilog_systemverilog_systemverilog | parser | D | 746 | 519 | ok | yes | verilog | parser | 120 |
| sql_postgresql | parser | D | 721 | 618 | ok | yes | sql | parser | 214 |
| sql_snowflake | parser | D | 700 | 1000 | ok | yes | sql | parser | 55 |
| sql_teradata_teradatasql | parser | D | 646 | 1251 | ok | yes | sql | parser | 85 |

## Known gaps

- `_scripts/templates` — not a language (a grammars-v4 tooling template directory); not ported.
- `bcpl_ignore_bcpl` / `bcpl_ignore_bcpl_2` — upstream ANTLR rejects the grammar (`error(119): mutually left-recursive`); PARG likewise refuses indirect left recursion — tracked gap.
- `csharp_v6_CSharp` — case-insensitive id collision with `csharp_v6_csharp` and an action-only preprocessor grammar (every rule is a semantic-action call) — tracked gap.
- `agc` — re-baked in round 13 (greedy loop normal form + caller-context lookahead guard): 3 -> 6 of 14 oracle-accepted examples accept; re-baked in round 14 with the token layer (`tokens { ... }`, classic profile, compiled with parsanol 1.8.33.1): 6 -> 13 of 14 accept (agreement 6 -> 13, oracle-only 8 -> 1); the remaining examples/VERIFICATION_ASSISTANCE_PROGRAMS.agc still rejects.
- `alloy` — precedence-rewrite residue (rs#1171 item 3): examples/fs.als fails at line 23 `no d: Dir | d in d.^contents` (the parser stops at `d: Dir` after `no d`); a left-recursive `expr` with overlapping alternatives — precedence, not follow (round 15 measured the LR-anchor caller-follow guard 0 gain on alloy 2/3).
- `alm` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/example2.alm fails at line 5 `null_pk:` and example5.alm at line 10 `start:` — the parser stops at the `:` after the field name, expecting an expression continuation instead of the field's type annotation (possessive loop/ordered choice in the record/field rule; ANTLR's adaptive prediction continues into the typed field).
- `arden` — re-baked in round 14 with the token layer (`tokens { ... }`: 4 lexer modes lowered to mode blocks, classic profile, compiled with parsanol 1.8.33.1): 0 -> 2 of 13 oracle-accepted examples accept (agreement 0 -> 2, oracle-only 13 -> 11); the remaining MLM examples still reject on the ordered-choice / adaptive-prediction residue.
- `asm_nasm` — re-baked in round 16 with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 8 -> 10 of 13 oracle-accepted examples accept (agreement 8 -> 10, oracle-only 5 -> 3); the remaining 3 examples still reject.
- `basic_fullbasic` — re-baked in round 14 with the token layer (`tokens { ... }`: 268 token rules, mode IMAGE_MODE with `channel`, `pushMode`, `popMode`, `skip`; compiled with parsanol 1.8.33.1): 16 -> 19 of 20 oracle-accepted examples accept (agreement 16 -> 19, oracle-only 4 -> 1); the remaining examples/ARR-0131.BAS rejects at offset 165 in string_declaration. Earlier: round 10's state-slot IMAGE_MODE gave 16/20 (the longest match gave `A$`/`B$`/`M$` to STRING_IDENTIFIER over NUMERIC_IDENTIFIER); the token layer closes that lexical contest (benchmarks/antlr-port/results/2026-12-30-token-layer-rebake-r14.md).
- `bibtex` — value choice `INTEGER_LITERAL | STRING_LITERAL`: INTEGER_LITERAL's optional brace/quote prefix lets it match a prefix of a braced string (`{10.1007/s10922-022-09700-5}`) and commit, while ANTLR's lexer longest match picks the whole STRING_LITERAL; the token-extension analysis does not see an optional-prefixed token extended by a longer token. Round 16 (2026-12-30): re-baked with the token layer and the semalume profile (the token captures ride inside the `tokens { ... }` rule bodies, rs#1171): 0/1 -> 1/1 accepted (agreement 0 -> 1, oracle-only 1 -> 0, gap cleared; 26 token rules, 28 capture names — every committed capture preserved; benchmarks/antlr-port/results/2026-12-30-round-16-token-captures.md).
- `clean` — re-baked in round 16 with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 7 -> 9 of 10 oracle-accepted examples accept (agreement 7 -> 9, oracle-only 3 -> 1); one example still rejects.
- `clu` — precedence-rewrite residue (rs#1171 item 3): examples/bottles-133.txt fails at `own po: stream := stream$primary_output()` (line 4) and hello.txt at `stressam$putl` (line 2) — CLU's `$` separates cluster routines and types; the union-follow over-approximation over the left-recursive declaration/expression rule treats `$` as a follow (round 15 bound: clu `$` is genuinely in FOLLOW(primary) through the `type_spec constant_list?` path).
- `cowsel` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/assignment_chain.cow fails at line 3 `x hd -> y` (at `->`) and repeat_loop.cow at line 5 `x tl -> x` — the expression/statement parse consumes `x hd` and the follow needs the `->` mapping (possessive loop/optional where ANTLR's adaptive prediction ends the loop before it).
- `cpl` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/test_then_or.cpl fails at line 3 `test Row = All then Row := 0 or Row := Row + 1` (at `:= Row + 1` after `or`) — an unbounded follow/possessive parse of the test-then-or expression.
- `creole` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/complete.txt fails at line 107 `|=header col1|=header col2|` — the table-row cell markup after the closing `|` (the parser stops at the end of the table row; the trailing markup/line structure needs the follow class).
- `css3` — the only ANTLR-rejected example is examples/at-rule.css.tree — a grammars-v4 parse-tree dump (expected-output artifact, not CSS source); PARG's ordered-choice grammar accepts its text.
- `dylan` — round 16 measured with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 8 -> 6 of 10 oracle-accepted examples accept (oracle-only 2 -> 4), so the committed guard-lowered artifact is kept.
- `edn` — lexer rule-order precedence: examples/depds.edn contains `:1.10.1`; ANTLR's earlier FractionalPart lexer rule wins the equal-length tie against Symbol/Name for the trailing `.1` (a token type `value` does not accept), while PARG has no token layer and Symbol matches `.1`.
- `esolang_cool` — precedence-rewrite residue (rs#1171 item 3): 8 oracle-only examples fail on nested method-call expressions inside argument lists — arith.cl line 201 / atoi.cl line 58 `a2i_aux(s.substr(1,s.length()-1))` (at `.length()`) and cool.cl line 5 `(isvoid self).type_name().substr(1,3)` — a left-recursive `expr` with overlapping `.method(args)` alternatives.
- `esolang_whenever` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): example1.txt fails at line 8 `defer (N(7)<100) -1#N(1),-2#N(2),-7#100,-3;` (at `#` after `-1`) and example2.txt at line 4 `1#98,2#98,3#98;` — the deferred-value `#` syntax after a literal expression (ordered choice commits to the plain expression; the enclosing comma list's follow is not consulted).
- `fantom` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/04-loops.fan fails at line 7 `for (Int i := 0; i < 10; i++)`, 05-lists-and-maps.fan at line 9 `m := [1:"one", 2:"two"];`, 06-closures.fan at line 7 `add := |Int a, Int b -> Int| { ... }` — assignments/typed declarations inside parenthesized headers: a possessive optional/ordered choice in the statement/expression rule stops at `:=`.
- `gtin` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): 7 oracle-only examples (bookland1, bookland2, gtin13, ...) fail at line 1 char 9 after the 8th digit — ean13 is a rule-ordered choice (`ean13_ismn | ean13_issn | ean13_bookland | ean13_generic`) over fixed-length digit groups (gs1_prefix ean_13_manprod check_code, the 3+9+1 split): the ordered choice commits to a shorter splitting alternative where ANTLR's prediction/backtracking reaches ean13_generic.
- `ixml` — lexer mode HEX_MODE is lowered by the converter now, but the committed artifact predates the re-bake and the examples fail on `term_ : factor | option | repeat0 | repeat1`: PEG commits to `factor` for `prolog?`, while ANTLR adaptive prediction picks option `factor '?'`.
- `jam` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): example1.txt fails at line 8 `Am7-5 D7 ...` (at `m` of `Am7-5`), example3.txt at line 1 `C / C7 /` (at `7`) — chord note/quality/bass alternatives (`chord : note (chordquality bass?)`): the ordered choice takes a shorter chord match while ANTLR's adaptive prediction continues into the chord quality.
- `kotlin_kotlin` — re-baked in round 16 with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 5 -> 6 of 20 oracle-accepted examples accept (agreement 10 -> 12, oracle-only 9 -> 7; the one PARG-only accept became a timeout; the recursive fragment DelimitedCommentText is unfolded to depth 2).
- `lcc` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/eg3.txt fails at line 1 `DS559.46 1986` at the year token — the call-number rule's literal/suffix alternatives accept `DS559.46` but the year follow after the class number is not consumed (possessive optional/unbounded follow).
- `lean` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): example10.txt fails at `y : Nat` (line 3, structure field), example12.txt at `one : α` (line 3), example13.txt at `one := 0` (line 3) — `structure ... where` field lists / `instance` fields: `structField : IDENT+ ':' term` vs the structure header's `(: term)?` / `where?` optionals and `ctor*`; the parser commits past the header and expects another declaration instead of the field's `:` / `:=`.
- `memcached_protocol` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/example1.txt fails at line 1 char 6 `set Test 0 100 10` — the storage command's `key`/field sequence (`storage_command_name key flags exptime bytes`, `key : .`) stops early; a possessive loop/ordered choice where ANTLR's adaptive prediction continues through the fields.
- `metamath` — example1 parses now; example2 (`tt $f term t $.`) fails because typecode and variable are both `constant`/`mathsymbol` repetitions over printable characters: PEG's greedy mathsymbol consumes both `term` and `t`, while ANTLR's adaptive loop ends the typecode before the variable so the trailing `$.` matches.
- `mizar` — precedence-rewrite residue (rs#1171 item 3): quantifiers1.miz fails at line 4 `for x being @ holds x is @;` (at `being`) and registration1.miz at line 4 `cluster ~ @ ;` (at `;`) — left-recursive type/expression rules with overlapping alternatives (quantifier `being` type restriction, cluster adjectives); round 15 measured the LR-anchor guard 0 gain on mizar 8/10.
- `mumps` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): fibonacci.m fails at line 3 `QUIT:S>100` (at `>100`) and for.m at line 2 `QUIT:I=56` (at `=56`) — the postconditional `command:expr` expression's ordered choice consumes the variable and the relational operator needs the follow (possessive loop/optional).
- `orc` — precedence-rewrite residue (rs#1171 item 3): 04-tuples-and-lists.orc (line 6), 05-pattern-matching-val.orc (line 8) and 19-library-sites.orc line 4 `a(0).write(true) >> a(1).read()` (at `.write`) — left-recursive expression/application rules with overlapping alternatives (`lramb=3`); round 15 measured the LR-anchor guard 0 gain on orc 16/20.
- `pdn` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): example2.txt and example3.txt fail at line 19 (the game result `1-0` after the final move) — `moves : move+ (result | '*')+` vs `movespec : (MOVE1|MOVE2) (result | '*')?`: PEG's greedy move+/result order commits differently from ANTLR's adaptive prediction at the end of the game.
- `plexil` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): nodelist.txt fails at line 7 `startCondition : OneMeter.state == FINISHED ;` (at `.state`) and timepoints.txt at line 2 `Main.WAITING.START < INF` (at `.WAITING`) — qualified node-state lookup (`Node.state`): the name/expression rule stops at the dot (possessive loop/ordered choice); round 15 measured the LR-anchor guard 0 gain on plexil 9/11.
- `pluscal` — precedence-rewrite residue (rs#1171 item 3): peterson.txt fails at line 13 `await (flag[1-self] = FALSE) \/ (turn = self);` (at `-self` in the index expression `flag[1-self]`) — left-recursive expression/operator precedence; round 15 measured the LR-anchor guard 0 gain on pluscal 10/11.
- `python_python2_7_18` — tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): 9 oracle-only examples fail on triple-quoted strings (BaseHTTPServer.py etc., line 1 at the newline inside `"""HTTP server base class.`) — Python2's multi-line STRING token (non-greedy over newlines) is approximated by the guard-lowered token rule and stops at the line end (plus one PARG-only accept: __phello__.foo.py).
- `r` — re-baked in round 16 with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 1 -> 3 of 4 oracle-accepted examples accept (agreement 1 -> 3, oracle-only 3 -> 1); one example still rejects.
- `rexx` — round 16 measured with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 2 -> 1 of 5 examples accept (agreement 4 -> 3; the recursive block/line comment fragments are unfolded to depth 2), so the committed guard-lowered artifact is kept.
- `rfc1035` — re-baked in round 11 (the greedy lexer tail guard now sits before the trailing item): 2 of 3 oracle-accepted examples parse; the remaining one still needs lexer longest match with backtracking across rule boundaries — LDH_STR is a greedy right-recursive rule and `LABEL : LETTER (LDH_STR* LET_DIG)*` must give back one LDH_STR iteration so LET_DIG can match the last character, and PEG's repetition is possessive.
- `ron` — possessive optional steals separators: the trailing `','?` inside structitem/mapitem consumes the comma the enclosing `(',' item)*` repetition needs, and PEG cannot revisit the optional after the repetition stops (ANTLR adaptive prediction skips the inner comma).
- `ruleworks` — round 15 (the lexer greedy-plus longest-match rewrite `A+ Y -> A A*? !( A+? Y ) Y`): TOK_VARIABLE (`'<' NONMAGIC+ '>'`) matches and the re-baked guard-lowered emission accepts 2 of 3 examples (count.rul, tourney.rul; 0 -> 2), while examples/advent.rul stays a false reject and rejects slowly (~6 s Ruby / ~2.3 s native; the 8 s audit runner budget once expired under host load >100).
- `scotty` — ANTLR adaptive prediction over right-recursion: `digits` consumes both `1`s of `+ 1 1` under PEG (the recursive alternative matches across the caller's second prefix_exp), while ANTLR's prediction stops after the first digit.
- `sql_mysql_Positive-Technologies` — the only ANTLR-rejected example is examples/expressions.sql.tree — a grammars-v4 parse-tree dump (expected-output artifact, not SQL source); PARG's ordered-choice grammar accepts its text.
- `sql_tsql` — re-baked in round 16 with the token layer and the semalume profile (token captures inside `tokens { ... }` rule bodies, rs#1171; compiled with parsanol 1.8.33.1): 4 -> 13 of 20 oracle-accepted examples accept (agreement 4 -> 13, oracle-only 16 -> 7); 7 examples still reject.
- `squeak` — ordered-choice adaptive prediction: `prcs : pid actuals? | action_ '.' prcs` — `pid actuals?` matches the `DN` prefix of `DN?` and PEG commits to it, leaving `?` unconsumed; ANTLR predicts the `action_` branch from the enclosing context.
- `tinyos_nesc` — the embedded action is dropped harmlessly and the default-mode catch-all precedence guard stops `symbol : OTHER` swallowing `{`/`}`; the remaining examples fail on ANTLR adaptive loops: `singleLine`/`name_with_char` greedy repetitions swallow the `()` of `event void Boot.booted()` and the `->` of `BlinkC -> MainC.Boot` that the follow context needs (event_condition_block / wiringName).
- `unreal_angelscript` — the token-level `~` set is in the unused balancedtoken rule; the grammar's first example fails earlier on ordered-choice / token precedence.
- `vale` — re-baked in round 13 (greedy loop normal form + caller-context lookahead guard): 8 -> 9 of 10 examples accept (oracle-only 2 -> 1); examples/lambdas.vale still rejects at offset 267 on a lambda body (`double = (x int) => { x + 2 }`), the remaining ordered-choice / adaptive-prediction residue.
- `vba_vba_cc` — PEG loop/optional ambiguity exposed by the corrected token-level ~ lowering: logicalLine no longer swallows `#If`/`#Elseif`/`#Endif` lines, and ccIfBlock's `ccBlock?` / ccBlock loop matches a bare NEWLINE (logicalLine's optional tail) that ccElseif/ccEndif need as their leading NEWLINE+ (ANTLR adaptive prediction backtracks the optional; the PEG possessive optional/loop steals it).
- `vmf` — possessive loop steals the next key: `atomicvalue+` in `keyvalue` consumes the following bare key (`solid`) that starts the next keyvalue; ANTLR adaptive prediction ends the repetition before it.
- Fidelity: the port is a PEG grammar over ANTLR token-stream grammars. PEG ordered choice replaces ANTLR adaptive prediction; semantic predicates, embedded actions, lexer modes and token-level `~` sets are dropped (token-level `~` sets are approximated as a negative lookahead on every excluded element before any char; each flagged per unit in the conversion report); `caseInsensitive = true` is honoured (`%i` folds); `-> skip` / `-> channel(HIDDEN)` become the PARG `skip = trivia` declaration. The ANTLR oracle (tools/antlr/oracle) records the reference accept/reject on the same examples.

