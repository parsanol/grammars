# ANTLR grammars-v4 coverage ledger

- Generated: 2026-12-29T11:02:02+00:00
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

Oracle examples run through the sealed artifacts (tools/antlr/audit_examples.py; parsanol `1.8.18.3`, run 2026-12-29T10:58:15+00:00).

| metric | count |
|---|---:|
| oracle-available units | 455 |
| units with examples checked | 500 |
| oracle-compared units | 418 |
| examples checked | 4589 |
| oracle-compared examples | 3510 |
| ANTLR accepted / rejected | 2970 / 540 |
| PARG accepted / rejected / timeout / skip | 2652 / 1937 / 0 / 0 |
| accept/reject agreement (oracle-compared) | 2893 |
| mismatches (oracle-only / PARG-only) | 617 (611 / 6) |
| units accepting >= 1 upstream example | 393 |
| units accepting >= 1 ANTLR-accepted example | 354 |
| units accepting zero upstream examples | 107 |

PARG rows cover every checked example, including those of oracle-unavailable units; ANTLR comparison and agreement rows cover only the oracle-compared examples.

### Fidelity gaps by cause

Per-unit `fidelity_gap_cause` + `fidelity_gap` in `ledger.json` record each unit that accepts zero upstream examples or fewer than ANTLR.

| cause | units | sample units |
|---|---:|---|
| adaptive-prediction-partial | 96 | abc, acme, action, agc, alloy, alm, alpherd, apl, ... |
| oracle-unavailable | 43 | ada_ada2012, ada_ada2022, antlr_antlr2, antlr_antlr3, antlr_antlr4, awk, bison, c, ... |
| adaptive-prediction | 33 | alf, amigae, arden, asm_asm8080, asm_asm8086, asm_asmMASM, asm_ptx_ptx-isa-1.0, asm_ptx_ptx-isa-2.1, ... |
| converter-dropped-partial | 14 | autocode, kotlin_kotlin, kotlin_kotlin-formal, plantUML, properties, r, rexx, ruby, ... |
| converter-dropped | 5 | tinyos_nesc, unreal_angelscript, vba_vba_cc, verilog_verilog_verilog, verilog_verilog_verilogpre |
| parg-only-accepts | 4 | css3, edn, sql_mysql_Positive-Technologies, vba_vba_like |
| no-artifact | 3 | _scripts_templates, bcpl_ignore_bcpl, bcpl_ignore_bcpl_2 |

### Adaptive prediction (grammars#61)

The `adaptive-prediction` causes are the ordered-choice residue ANTLR resolves with ALL(*) adaptive prediction (the alternative depends on the caller context). Class (a) -- a fixed-length lookahead from the caller -- is lowered by the converter: every ambiguous parser rule (>= 2 alternatives sharing a first character) guards its alternatives with the caller follow class and keeps the unguarded alternatives as the fallback (`tools/antlr/README.md`). What the guard does not clear is class (b), with one decision per unit (`adaptive_prediction.decision` in `ledger.json`):

| decision | meaning | units | sample units |
|---|---|---:|---|
| token-layer | an overlapping pair that are both token references: the ANTLR lexer decides by longest match (parsanol-rs#1105) | 86 | acme, action, agc, alf, apl, aql, ... |
| tracked-gap | possessive loop/optional or unbounded follow: a named engine gap (parsanol-rs#1078) | 33 | abc, alm, alpherd, amigae, arden, bdf, ... |
| precedence-rewrite | a left-recursive rule with overlapping alternatives: precedence, not follow | 10 | alloy, clu, esolang_cool, hals, harbour, mizar, ... |

### Token layer (parsanol-rs#1105)

The engine's additive lexer token layer ships in engine 1.8.28 (`tokens { ... }`: named token rules per mode, longest match, skip/channels, `type`, `more`, the mode stack, `EOF`). Of the 148 gap units, the lexical share it addresses (per-unit `token_layer_bound` in `ledger.json`: the lexer commands beyond `-> skip`, modes, and token-pair ambiguous rules):

| class | units |
|---|---:|
| overlapping token-reference choice (`adaptive_prediction.decision = token-layer`) | 86 |
| lexer commands beyond `-> skip` (`channel` 53, `popMode` 14, `pushMode` 14, `type` 14, `mode` 9, `more` 3) | 61 |
| either class (upper bound) | 111 |

50 of the 86 token-layer decision units are pure longest match (no commands beyond `-> skip`); 19 gap units use lexer modes and 3 use `more`; of the 19 converter-dropped units 16 use commands beyond `-> skip`.

The converter emits the block under `PARG_TOKEN_LAYER=1` (`tools/antlr/README.md`); the accepted numbers above stay at the committed guard-lowered artifacts because the Ruby PARG compiler does not parse the `tokens { ... }` block yet. Converter token-layer round (2026-12-29, `benchmarks/antlr-port/results/2026-12-29-token-layer.md`): verilog_verilog_verilog and verilog_verilog_verilogpre 0/11 -> 1/11 accepted (agreement 10 -> 11; the mode stack + `more` accepts unicode_macros.v), asm_ptx_ptx-isa-1.0 0/1 -> 1/1 (agreement 0 -> 1; PARAM_VAR_NAME beats IDENTIFIER by longest match), asm8080 0/20 with the first-failure offsets moved past the lexical contest (1173/29/22/27/... -> 14237/1235/12970/...; the residue is parser-level). Round 13 (2026-12-29, `benchmarks/antlr-port/results/2026-12-29-fidelity-round-13.md`): the greedy loop normal form (`(Y R)* Y` -> `Y (R Y)*`) and the guard distribution over the optional-backtracking alternation close the parser-level residue — asm8080's token-layer emission now accepts 11/20 (agreement 9 -> 20, oracle-only 11 -> 0; greedy loop alone 8/20, guard distribution adds three); the other five token-layer units are unchanged.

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
- `agc` — re-baked in round 13 (greedy loop normal form: `instruction_line` `(argument eol)* eol` -> `argument (eol argument)*`; caller-context lookahead guard): 3 -> 6 of 14 oracle-accepted examples accept (agreement 3 -> 6, oracle-only 11 -> 8); the remaining 8 still reject on residual lexical / adaptive-prediction mismatches (offsets 7214 `DEC 0.` trailing-dot decimal, 1783/7069 `AD 60K`, 519/1914/1607/776/3128).
- `arden` — lexer modes are lowered by the converter now, but the committed artifact predates the re-bake and the default-mode keyword `EXIST : 'exist' 's'?` (not a pure literal, so not in the identifier keyword-exclusion set) is shadowed by IDENTIFIER in exprFunction's first alternative (`exist(` leaves `(` unconsumed); ordered-choice / longest-match remains.
- `asm_asm8080` — re-generated in round 11 (the token longest-match comparison no longer treats REGISTER 'PC' / ASSEMBLER_DIRECTIVE 'ORG' as extensions of NAME `[A-Z?@] [A-Z0-9.$?@"*`, so `label` keeps its declaration order and `BPC:` no longer commits to REGISTER `B`; the greedy STRING tail no longer vetoes a string in a file that quotes twice) — 0 of 11 examples still accept, because `argument : number | opcode | ... | name` orders NUMBER `'$'? [0-9A-F] [0-9A-F$]* 'H'?` before NAME: at `COMMAND` NUMBER matches the `C` prefix and PEG commits, while ANTLR's lexer gives the token to NAME (7 characters). Neither token's language contains the other, so no rule order expresses it: this is the token longest match across rule boundaries an engine token layer has to provide. Converter token-layer round (2026-12-29): the `tokens { ... }` emission resolves the lexical contest (first-failure offsets move from 1173/29/22/27/32/... to 14237/1235/12970/...), but the parse then reaches the parser-level greedy `(line EOL+)* line` loop at end of input (AS0COM.ASM offset 1235, the trailing Ctrl-Z padding). Round 13 (2026-12-29): the greedy loop normal form re-anchors that loop to `line (EOL+ line)*` and the caller-context guard distributes over the optional-backtracking alternation branch, closing the parser-level residue — with the token layer the unit now accepts 11/20 (agreement 9 -> 20, oracle-only 11 -> 0): the greedy loop alone gives 8/20, the guard distribution adds the other three (CPM22.ASM, AS4SEAR.ASM, COPYSYS.ASM). Still not re-baked because the Ruby compiler does not parse the tokens block yet (benchmarks/antlr-port/results/2026-12-29-fidelity-round-13.md).
- `asm_ptx_ptx-isa-1.0` — lexer mode V is lowered by the converter now, but the committed artifact predates the re-bake and the example fails on `%r<100>`: parser id_ tries IDENTIFIER (matches the `%r` prefix) before PARAM_VAR_NAME (ANTLR longest match); token longest-match / ordered-choice remains. Converter token-layer round (2026-12-29): the `tokens { ... }` emission (mode V, `type()`, `channel(HIDDEN)`) accepts examples/basic.ptx (0/1 -> 1/1, agreement 0 -> 1) through the lexer's longest match of PARAM_VAR_NAME over IDENTIFIER; not re-baked because the Ruby compiler does not parse the tokens block yet (benchmarks/antlr-port/results/2026-12-29-token-layer.md).
- `basic_fullbasic` — re-baked in round 10 (state-slot IMAGE_MODE): 16/20 examples accepted; the remaining four fail in string_declaration on `A$(3)*4` after `DECLARE STRING` and after `READ #1:` — the lexer's longest match gives `A$`/`B$`/`M$` to STRING_IDENTIFIER (`[A-Z][A-Z0-9_]* '$'`) while the PEG ordered choice takes the shorter NUMERIC_IDENTIFIER (`[A-Z][A-Z0-9_]*`) prefix and commits; token longest-match remains.
- `bibtex` — value choice `INTEGER_LITERAL | STRING_LITERAL`: INTEGER_LITERAL's optional brace/quote prefix lets it match a prefix of a braced string (`{10.1007/s10922-022-09700-5}`) and commit, while ANTLR's lexer longest match picks the whole STRING_LITERAL; the token-extension analysis does not see an optional-prefixed token extended by a longer token.
- `css3` — the only ANTLR-rejected example is examples/at-rule.css.tree — a grammars-v4 parse-tree dump (expected-output artifact, not CSS source); PARG's ordered-choice grammar accepts its text.
- `edn` — lexer rule-order precedence: examples/depds.edn contains `:1.10.1`; ANTLR's earlier FractionalPart lexer rule wins the equal-length tie against Symbol/Name for the trailing `.1` (a token type `value` does not accept), while PARG has no token layer and Symbol matches `.1`.
- `ixml` — lexer mode HEX_MODE is lowered by the converter now, but the committed artifact predates the re-bake and the examples fail on `term_ : factor | option | repeat0 | repeat1`: PEG commits to `factor` for `prolog?`, while ANTLR adaptive prediction picks option `factor '?'`.
- `metamath` — example1 parses now; example2 (`tt $f term t $.`) fails because typecode and variable are both `constant`/`mathsymbol` repetitions over printable characters: PEG's greedy mathsymbol consumes both `term` and `t`, while ANTLR's adaptive loop ends the typecode before the variable so the trailing `$.` matches.
- `rfc1035` — re-baked in round 11 (the greedy lexer tail guard now sits before the trailing item): 2 of 3 oracle-accepted examples parse; the remaining one still needs lexer longest match with backtracking across rule boundaries — LDH_STR is a greedy right-recursive rule and `LABEL : LETTER (LDH_STR* LET_DIG)*` must give back one LDH_STR iteration so LET_DIG can match the last character, and PEG's repetition is possessive.
- `ron` — possessive optional steals separators: the trailing `','?` inside structitem/mapitem consumes the comma the enclosing `(',' item)*` repetition needs, and PEG cannot revisit the optional after the repetition stops (ANTLR adaptive prediction skips the inner comma).
- `scotty` — ANTLR adaptive prediction over right-recursion: `digits` consumes both `1`s of `+ 1 1` under PEG (the recursive alternative matches across the caller's second prefix_exp), while ANTLR's prediction stops after the first digit.
- `sql_mysql_Positive-Technologies` — the only ANTLR-rejected example is examples/expressions.sql.tree — a grammars-v4 parse-tree dump (expected-output artifact, not SQL source); PARG's ordered-choice grammar accepts its text.
- `squeak` — ordered-choice adaptive prediction: `prcs : pid actuals? | action_ '.' prcs` — `pid actuals?` matches the `DN` prefix of `DN?` and PEG commits to it, leaving `?` unconsumed; ANTLR predicts the `action_` branch from the enclosing context.
- `tinyos_nesc` — the embedded action is dropped harmlessly and the default-mode catch-all precedence guard stops `symbol : OTHER` swallowing `{`/`}`; the remaining examples fail on ANTLR adaptive loops: `singleLine`/`name_with_char` greedy repetitions swallow the `()` of `event void Boot.booted()` and the `->` of `BlinkC -> MainC.Boot` that the follow context needs (event_condition_block / wiringName).
- `unreal_angelscript` — the token-level `~` set is in the unused balancedtoken rule; the grammar's first example fails earlier on ordered-choice / token precedence.
- `vale` — re-baked in round 13 (greedy loop normal form + caller-context lookahead guard): 8 -> 9 of 10 examples accept (oracle-only 2 -> 1); examples/lambdas.vale still rejects at offset 267 on a lambda body (`double = (x int) => { x + 2 }`), the remaining ordered-choice / adaptive-prediction residue.
- `vba_vba_cc` — PEG loop/optional ambiguity exposed by the corrected token-level ~ lowering: logicalLine no longer swallows `#If`/`#Elseif`/`#Endif` lines, and ccIfBlock's `ccBlock?` / ccBlock loop matches a bare NEWLINE (logicalLine's optional tail) that ccElseif/ccEndif need as their leading NEWLINE+ (ANTLR adaptive prediction backtracks the optional; the PEG possessive optional/loop steals it).
- `verilog_verilog_verilog` — the converter's state-slot mode lowering does not apply: the lexer uses `-> more` (token text concatenation across rules: SL_2, SL_0) and push/pop modes with several push parents (DIRECTIVE_MODE is pushed from DEFAULT/EDGE_MODE/LIBRARY_MODE/TABLE_MODE; FILENAME_MODE from INCLUDE_DIRECTIVE_MODE and LINE_DIRECTIVE_MODE), which need an engine mode stack and a `more` token buffer; mode-scoped hidden/DIRECTIVES-channel tokens stay out of `skip = trivia`, so ordinary source rejects like ANTLR; the oracle-accepted example examples/unicode_macros.v passes in ANTLR only because every token lands on a non-default channel (the parser sees EOF). Converter token-layer round (2026-12-29): the `tokens { ... }` emission (330 token rules, 23 modes, the mode stack and `more`) accepts examples/unicode_macros.v and rejects the other ten (0/11 -> 1/11, agreement 10 -> 11); not re-baked because the Ruby compiler does not parse the tokens block yet (benchmarks/antlr-port/results/2026-12-29-token-layer.md). Round 13 (2026-12-29): the recursive fragment MACRO_ARGS is unfolded to depth 2 before the self-reference is dropped (bounded approximation, `recursive_fragment_depth` 2 — nested macro-call arguments to that depth tokenize, beyond it dropped); the measured examples are unchanged (benchmarks/antlr-port/results/2026-12-29-fidelity-round-13.md).
- `verilog_verilog_verilogpre` — the converter's state-slot mode lowering does not apply: the lexer uses `-> more` (token text concatenation across rules: SL_2, SL_0) and push/pop modes with several push parents (DIRECTIVE_MODE is pushed from DEFAULT/EDGE_MODE/LIBRARY_MODE/TABLE_MODE; FILENAME_MODE from INCLUDE_DIRECTIVE_MODE and LINE_DIRECTIVE_MODE), which need an engine mode stack and a `more` token buffer; mode-scoped hidden/DIRECTIVES-channel tokens stay out of `skip = trivia`, so ordinary source rejects like ANTLR; the oracle-accepted example examples/unicode_macros.v passes in ANTLR only because every token lands on a non-default channel (the parser sees EOF). Converter token-layer round (2026-12-29): the `tokens { ... }` emission (330 token rules, 23 modes, the mode stack and `more`) accepts examples/unicode_macros.v and rejects the other ten (0/11 -> 1/11, agreement 10 -> 11); not re-baked because the Ruby compiler does not parse the tokens block yet (benchmarks/antlr-port/results/2026-12-29-token-layer.md). Round 13 (2026-12-29): the recursive fragment MACRO_ARGS is unfolded to depth 2 before the self-reference is dropped (bounded approximation, `recursive_fragment_depth` 2 — nested macro-call arguments to that depth tokenize, beyond it dropped); the measured examples are unchanged (benchmarks/antlr-port/results/2026-12-29-fidelity-round-13.md).
- `vmf` — possessive loop steals the next key: `atomicvalue+` in `keyvalue` consumes the following bare key (`solid`) that starts the next keyvalue; ANTLR adaptive prediction ends the repetition before it.
- `yara` — modes STR/WILD/JUMP/ALT are lowered and the meta_value longest-match ordering is fixed in round 9, but the committed artifact predates the re-bake; with the merged converter test.yar advances to line 93 and fails in `alt`'s jump repetition: the `!( RP )` guard evaluates the RP mode dispatcher whose `set __antlr_mode` state leaks from the negative lookahead before the real RP matches.
- Fidelity: the port is a PEG grammar over ANTLR token-stream grammars. PEG ordered choice replaces ANTLR adaptive prediction; semantic predicates, embedded actions, lexer modes and token-level `~` sets are dropped (token-level `~` sets are approximated as a negative lookahead on every excluded element before any char; each flagged per unit in the conversion report); `caseInsensitive = true` is honoured (`%i` folds); `-> skip` / `-> channel(HIDDEN)` become the PARG `skip = trivia` declaration. The ANTLR oracle (tools/antlr/oracle) records the reference accept/reject on the same examples.

