# Fidelity round 15: greedy-plus lexer tail, parser-literal prefix guard, boundary matchability (2026-12-30)

The round after fidelity round 14 (parsanol/grammars#67, `a0c69b2`):
converter fixes that close two more gap units — tcpdump (1/10 -> 10/10
accepted) and gerber (8/10 -> 10/10) — lift ruleworks (0/3 -> 2/3
accepted), and restore the fresh guard-lowered pluscal emission, plus
the bounds checked for the levers that did not pay off.

Measured against parsanol/grammars origin/main `a0c69b2` (2026-12-30),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from the round-12 oracle
JSON (`gm-r12/oracle.json`).

## Converter changes (`tools/antlr/antlr_to_parg.py`)

- **Greedy-plus lexer tail longest match.** Round 13 re-anchored the
  greedy-star tail `A* Y` -> `A*? !( A+? Y ) Y`; the greedy-plus form is
  now rewritten the same way: `A+ Y` (= `A A* Y`) -> `A A*? !( A+? Y ) Y`.
  tcpdump `DESTINATION : ~[ \t\r\n<>]+ ':'` must end the token at the
  last `:`; ruleworks `TOK_VARIABLE : '<' NONMAGIC+ '>'`.
- **Parser literal vs longer lexer token.** ANTLR's implicit literal
  token loses the lexer's longest-match contest to any token rule that
  matches a strictly longer string at the same position (`":"` vs
  `ASSIGN : ':='`: `x := 1` never produces the implicit `:` token). In
  PARG a parser literal matches raw characters; the explicit trivia
  padding between sequence elements lets `label ":"` match `x ` + the
  `:` of `:=`. A parser literal that is a proper prefix of a
  default-mode token rule now carries a residual negative lookahead
  (`":" !( "=" )`; ixml `"*" !( "*" )` vs `DSTAR '**'`, llvm-ir
  `"!" !( ( EscapeName / Id ) )`).
- **Identifier boundary guard only when the identifier can match the
  literal.** `_guard_word_literals` guarded every word literal / word
  token reference whenever any identifier token rule had a repeat
  boundary. gerber `NAME : [._a-z$] [._a-zA-Z0-9]*` cannot start with
  the uppercase token literal `FS` of `%FSLAX46Y46*%`; the guard
  rejected `FS` before `LA` and the mode-simulated emission accepted
  0/10. The guard now uses only identifier rules whose first-character
  language can produce the literal (plus the literal's remaining
  characters matchable by the rule).
- **Mode `type(X)` alias placeholder.** A `tokens { X }` type alias
  produced by a mode rule's `-> type(X)` command is emitted as the
  `switch __antlr_mode` dispatcher; it was also collected as a
  referenced-but-undefined name and emitted as a never-match placeholder,
  a duplicate rule (`Parsanol::PARG::ParseError: duplicate rule "FIELD"`
  on gerber). The dispatch types are now subtracted from `missing`.

## Re-baked units (classic profile, parsanol 1.8.18.3)

| unit | examples | oracle acc/rej | before acc, agree | after acc, agree | oracle-only | gap |
|---|---:|---:|---|---|---:|---|
| tcpdump | 10 | 10 / 0 | 1, 1 | **10, 10** | 9 -> 0 | **cleared** (converter-dropped-partial) |
| gerber | 10 | 10 / 0 | 8, 8 | **10, 10** | 2 -> 0 | **cleared** (adaptive-prediction-partial) |
| ruleworks | 3 | 3 / 0 | 0, 0 | **2, 2** | 3 -> 1 | adaptive-prediction -> adaptive-prediction-partial |

Unit notes:

- **tcpdump** — `details : (~EOL)+` and the token-level `~` approximation
  were not the residue: `DESTINATION : ~[ \t\r\n<>]+ ':'` swallowed the
  trailing `:` into the greedy repetition and the token failed at the
  final `":"` on every IPv4 example (8 of 9 rejects); the plus rewrite
  ends the token at the last `:` and all 10 examples accept (the IPv6
  source/destination pair goes through the caller-follow guard and
  token longest-match ordering unchanged).
- **gerber** — the mode machine (COMMENT_MODE/ATTR_MODE push/pop) is
  sound now that the placeholder duplicate is gone; the 0/10
  intermediate measurement came from the over-broad word boundary
  guard rejecting `%FSLAX46Y46*%` at `FS|LA`; the matchability fix
  restores all 10 examples (the committed artifact had 8/10 without
  mode simulation).
- **ruleworks** — the plus-tail rewrite fixes `TOK_VARIABLE`
  (`'<' NONMAGIC+ '>'`); count.rul and tourney.rul accept, advent.rul
  (36 KB) stays a false reject and rejects slowly (~6 s Ruby / ~2.3 s
  native); the grammar keeps its two embedded tests (`accept
  "(CATCH!)"` / `reject "$$$"`). Its residue is the adaptive prediction
  on the 38 ambiguous rules (token-layer decision).

## Measured, not re-baked

- **18 other changed classic-profile gap units measure flat** (ixml,
  jam, llvm-ir, miranda, orc, plexil, plm, pluscal 10/11,
  python_python2_7_18, sdl, sql_athena, sql_db2, sql_derby, sql_drill,
  sql_phoenix, sql_starrocks, sudoers, vba_vba_cc), all delta 0 accepted
  and agreement. pluscal's fresh guard-lowered emission was 2/11 before
  the literal-prefix guard (the trivia padding between `label` and
  `":"` let the label steal the `:` of `:=`) and is back at the
  committed 10/11 with it.
- **semalume-profile gap units** — the converter edits reach the
  semalume guard-lowered emission only through the plus tail and the
  identifier boundary condition (parser literals are rewritten to token
  references); the changed unit found (kql) measures flat 6/10. The 32
  semalume gap units stay on their committed artifacts: the token-layer
  emission still cannot carry the semalume token captures (the engine
  ignores captures inside `tokens { ... }` rules).
- **token-layer gap units** — the 25 committed token-layer gap units
  were re-converted with the round-15 converter (token layer, captures
  none): 23 have byte-identical emission and keep their committed
  artifacts, 2 changed (the plus tail) and were measured with the
  token-layer compiler (parsanol 1.8.33.1):

  | unit | before acc, agree | after acc, agree | after timeout | disposition |
  |---|---:|---:|---:|---|
  | sql_snowflake | 16, 16 | 15, 15 (-1) | 4 | regressed; committed artifact kept |
  | sql_teradata_teradatasql | 18, 18 | 18, 18 (flat) | 1 | flat with timeout; committed artifact kept |

## Bounds examined and rejected

- **`precedence-rewrite` (7 units: alloy, clu, esolang_cool, mizar,
  orc, plexil, pluscal)** — a caller-follow guard on the anchor
  (non-recursive) alternatives of left-recursive rules was implemented
  (PARG's LR rewrite partitions anchors from the recursive precedence
  tiers, so the anchor choice can be guarded) and measured: clu 0/2,
  mizar 8/10, orc 16/20, plexil 9/11, pluscal 10/11, esolang_cool
  12/20 — all unchanged. The residue is the union-follow
  over-approximation (clu: `$` is genuinely in FOLLOW(primary) through
  the `type_spec constant_list?` path) and lexer/adaptive loops, not the
  anchor order; reverted.
- **`MACRO_ARGS` depth 3 (verilog)** — bound 0 oracle-only examples:
  verilog_verilog_verilog and verilog_verilog_verilogpre accept 1/11
  (= ANTLR's 1/11, agreement 11/11, gaps cleared in round 14), action
  accepts 3/3; deeper recursive-fragment unfolding cannot close
  examples and would only risk new PARG-only accepts.
- **asm8080 guard-lowered lexical contest** — the registry unit is
  re-baked with the token layer (11/20 accepted, agreement 20/20,
  cleared in round 14); no gap remains.
- **converter-dropped trio (tinyos_nesc, unreal_angelscript,
  vba_vba_cc)** — unchanged by the round-15 edits and measured flat;
  the residues are ANTLR adaptive loops/token precedence (engine
  class), not a converter drop.

## Ledger deltas (origin/main `a0c69b2` -> this round)

| metric | before | after |
|---|---:|---:|
| agreement (oracle-compared) | 3092 | **3105** |
| mismatches (oracle-only / PARG-only) | 418 (412 / 6) | **405 (399 / 6)** |
| PARG accepted / rejected | 2851 / 1738 | **2864 / 1725** |
| units accepting >= 1 upstream example | 413 | **414** |
| units accepting >= 1 ANTLR-accepted example | 374 | **375** |
| units accepting zero upstream examples | 87 | **86** |
| adaptive-prediction-partial units | 84 | 84 |
| adaptive-prediction units | 15 | **14** |
| converter-dropped units | 3 | 3 |
| converter-dropped-partial units | 11 | **10** |
| gap units (token-layer causes) | 113 | **111** |
| gap units cleared | — | **2** (tcpdump, gerber) |

The audit was re-run for the three re-baked units under parsanol
1.8.18.3 (patched into the round-14 audit; the other 553 units'
artifacts and example sets are byte-identical). Report, ledger,
diagnostics and closure regenerated. The upstream pin is unchanged
(antlr/grammars-v4 @ `7f7aa9e`; 755 `.g4` sha256s). Corpora move
2491 -> 2492 cases and 1829 -> 1830 tree/bound digests (ruleworks
count.rul accept); embedded tests stay 1348.

## Gates run locally

- `python3 -m unittest tools/antlr/test_antlr_to_parg.py
  tools/antlr/test_closure.py` — Ran 124 tests, OK (6 new).
- `parsanol _1.8.18.3_ parg test` on the three re-baked grammars —
  all tests pass (tcpdump/gerber re-embedded from examples; ruleworks
  kept its two embedded tests).
- `tools/antlr/digests.py --verify --workers 4` (parsanol-python
  1.8.33.0) — 513 digests green, 46 no digests recorded.
- Python replay (`tools/py-replay.py`) — 564 artifacts, 1348 embedded
  tests, 2492 corpus cases, 1830 tree digests, 1830 bound digests —
  green.
- wasm replay (`node tools/ts-replay.mjs`, npm parsanol 1.8.340) —
  564 artifacts, 2492 corpus cases, 1830 tree digests, 1830 bound
  digests — green.
- Rust replay (`tools/rust-replay`, parsanol 1.8.34) — 564 artifacts,
  2492 corpus cases, 1830 tree digests, 1830 bound digests — green.
- Corpus/artifact checksum freeze check — 559 corpora matching, 0
  mismatch, 0 no-checksum.

## Reproduce

```sh
# 1. convert + compile one unit (classic profile), build corpora
python3 tools/antlr/antlr_to_parg.py --file X.g4 --out grammars/<id>.parg
parsanol _1.8.18.3_ parg compile grammars/<id>.parg -o artifacts/<id>.json
python3 tools/antlr/build_corpora.py --gv4 <gv4> --grammars grammars \
  --artifacts artifacts --corpora corpora --oracle oracle.json --only <id>
# 2. audit + ledger
python3 tools/antlr/audit_examples.py --gv4 <gv4> --oracle oracle.json \
  --grammars grammars --artifacts artifacts --out audit.json
python3 tools/antlr/ledger.py --gv4 <gv4> --report report.json --audit audit.json
python3 tools/antlr/closure.py
```

## Honest caveats

- **ruleworks' advent.rul stays a false reject and is slow to reject**
  (~6 s Ruby / ~2.3 s native under host load; an 8 s audit runner
  timeout expired once during the sweep, the re-measured audit records
  reject with zero timeouts). The re-baked artifact strictly improves
  on the committed one (2/3 vs 0/3 accepted); the residue is the
  adaptive prediction on 38 ambiguous rules.
- **The 32 semalume-profile gap units stay guard-lowered** (semalume
  token captures in `tokens { ... }` remain an engine gap).
- **The 2 changed token-layer gap units were not re-baked**
  (sql_snowflake regressed -1 with 4 timeouts, sql_teradata_teradatasql
  flat with 1 timeout); the other 23 token-layer gap units have
  identical emission and keep their round-14 artifacts.
- **18 changed classic-profile units measure flat** and keep their
  committed artifacts; the converter edits change future conversions for
  them but no re-bake was warranted.
- The measurement sweeps ran one unit per process (the converter's
  `IGNORE_CASE`/`EOF_EXPR` module globals race in-process); the host
  was heavily loaded during the measurements (load average >100), so
  wall-clock timings are not reported beyond the ruleworks note.
- Single machine; the audit of the 553 non-re-baked units is the
  round-14 record (parsanol 1.8.18.3 / 1.8.33.1 trains).
