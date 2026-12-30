# Round 16: token captures inside `tokens { ... }` rule bodies — the semalume-profile sweep (2026-12-30)

The round after fidelity round 15 (parsanol/grammars#68, `8ad53f6`): the
engine's token layer now binds captures inside token rule bodies like
classic captures, and the ANTLR converter's token-layer emission carries
the semalume token captures inside its `tokens { ... }` rules. The 32
semalume-profile token-layer-bound gap units — ineligible for the token
layer in round 14 because their committed artifacts are semalume — were
swept with the token layer for the first time: 18 improved and are
re-baked, 12 measure flat, 2 regressed and keep their committed
guard-lowered artifacts.

Measured against parsanol/grammars origin/main `8ad53f6` (2026-12-30),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from the round-12 oracle
JSON (`gm-r12/oracle.json`).

## Engine change (parsanol/parsanol-rs#1182, branch commit `e324f12`)

The lexer token layer (rs#1105) evaluated a token rule body's captures
during the lex pass and discarded them: `( body ) as NAME` compiled to an
`Atom::Named` atom in the rule body (both the Rust and Ruby frontends
already emitted it), but the parser's `Token` atom returned only the
token's text span, so the parse tree carried no capture. The change:

- the lex pass retains the winning candidate's raw value tree for token
  rules whose body reaches an `Atom::Named` capture, allocated in the
  parser's arena (additive `token_layer::lex_into`; the public `lex`
  keeps its signature and retains no values);
- the parser's `Token` atom returns that tree in place of the text span,
  so the capture binds exactly as if the body were parsed inline;
- top-level `Alternative` arms stay separate longest-match candidates:
  `Named`/`Entity` wrappers peeled above the alternatives are lifted
  around the contest and re-applied to the winning arm's value, so
  `( A / B ) as NAME` keeps maximal munch;
- skipped and hidden-channel tokens carry no value (the parser never
  consumes them, matching skip trivia in a guard-lowered grammar); a
  `more` chain binds the emitting rule's captures; a capture-free token
  layer keeps its exact prior tree (verified: the 1,780 non-re-baked
  accept-case tree digests are unchanged under the new engine).

Specs: 6 engine specs in `parsanol/tests/token_layer.rs` (classic-capture
tree parity, longest match across a captured rule's alternatives,
skipped/hidden captures dropped, nested token-rule captures, `more`-chain
capture, capture-free parity) and 4 PARG-text specs in
`parsanol/tests/parg_tokens_block.rs` (compiled `Named` atoms +
`capture_names` scan, tree equality with the guard-lowered grammar,
captured-alternative longest match, capture-free layer, and the
Rust-vs-Ruby frontend wire parity for a captured tokens block).

## Converter change (`tools/antlr/antlr_to_parg.py`)

- **Semalume token captures in the tokens block.** With a capture profile
  active and `--token-layer`, `_token_block_lines` wraps every
  non-fragment token rule body in `( body ) as NAME` (single-arm bodies
  and multi-arm top-level alternatives alike); fragments are expanded,
  not emitted, so they stay uncaptured. `captures=none` emission is
  byte-identical to round 15 (the `TokenLayerEmissionTest` suite).
- The `semalume-cst` parser-rule captures are not emitted on a
  token-layer grammar.

## Semalume-profile sweep: 32 token-layer-bound gap units

Every unit was converted with the worktree converter
(`token_layer=True`, the capture profile of its committed `.parg`),
compiled with parsanol 1.8.33.1 (the CI token-layer compiler), and
audited over its oracle example set (same `run_examples.rb` door as
rounds 14-15).

| unit | examples | after acc/ex | before acc, agree | after acc, agree | after oracle-only | delta acc | disposition |
|---|---:|---:|---|---|---:|---:|---|
| alloy | 3 | 2/3 | 2, 2 | 2, 2 | 1 | +0 | flat; committed artifact kept |
| apl | 12 | 10/12 | 10, 10 | 10, 10 | 2 | +0 | flat; committed artifact kept |
| asm_nasm | 13 | 10/13 | 8, 8 | 10, 10 | 3 | +2 | re-baked |
| asm_ptx_ptx-isa-2.1 | 20 | 0/20 | 0, 0 | 0, 0 | 20 | +0 | flat; committed artifact kept |
| bibtex | 1 | 1/1 | 0, 0 | 1, 1 | 0 | +1 | re-baked |
| bicep | 11 | 9/11 | 9, 9 | 9, 9 | 2 | +0 | flat; committed artifact kept |
| capnproto | 8 | 8/8 | 7, 7 | 8, 8 | 0 | +1 | re-baked |
| clean | 10 | 9/10 | 7, 7 | 9, 9 | 1 | +2 | re-baked |
| codeql | 9 | 2/9 | 0, 7 | 2, 9 | 0 | +2 | re-baked |
| croc | 5 | 1/5 | 1, 1 | 1, 1 | 4 | +0 | flat; committed artifact kept |
| dylan | 10 | 6/10 | 8, 8 | 6, 6 | 4 | -2 | regressed; committed artifact kept |
| fantom | 12 | 8/12 | 8, 8 | 8, 8 | 4 | +0 | flat; committed artifact kept |
| gherkin | 20 | 20/20 | 2, 2 | 20, 20 | 0 | +18 | re-baked |
| idl | 2 | 2/2 | 1, 1 | 2, 2 | 0 | +1 | re-baked |
| json5 | 5 | 5/5 | 3, 3 | 5, 5 | 0 | +2 | re-baked |
| kotlin_kotlin | 20 | 6/20 | 5, 10 | 6, 12 | 7 | +1 | re-baked |
| kql | 10 | 10/10 | 6, 6 | 10, 10 | 0 | +4 | re-baked |
| lean | 20 | 17/20 | 17, 17 | 17, 17 | 3 | +0 | flat; committed artifact kept |
| modelica | 4 | 4/4 | 2, 2 | 4, 4 | 0 | +2 | re-baked |
| moo | 7 | 7/7 | 0, 0 | 7, 7 | 0 | +7 | re-baked |
| odin | 2 | 1/2 | 1, 1 | 1, 1 | 1 | +0 | flat; committed artifact kept |
| promql | 20 | 16/20 | 16, 16 | 16, 16 | 4 | +0 | flat; committed artifact kept |
| properties | 4 | 4/4 | 2, 2 | 4, 4 | 0 | +2 | re-baked |
| r | 4 | 3/4 | 1, 1 | 3, 3 | 1 | +2 | re-baked |
| rexx | 5 | 1/5 | 2, 4 | 1, 3 | 2 | -1 | regressed; committed artifact kept |
| solidity | 2 | 1/2 | 1, 1 | 1, 1 | 1 | +0 | flat; committed artifact kept |
| sql_tsql | 20 | 13/20 | 4, 4 | 13, 13 | 7 | +9 | re-baked |
| tcl | 10 | 7/10 | 7, 7 | 7, 7 | 3 | +0 | flat; committed artifact kept |
| teal | 3 | 3/3 | 1, 1 | 3, 3 | 0 | +2 | re-baked |
| terraform | 15 | 15/15 | 12, 12 | 15, 15 | 0 | +3 | re-baked |
| thrift | 20 | 20/20 | 17, 17 | 20, 20 | 0 | +3 | re-baked |
| wren | 8 | 2/8 | 2, 2 | 2, 2 | 6 | +0 | flat; committed artifact kept |

Totals: 18 improved (+64 accepted, +65 agreement, PARG-only accepts
6 -> 5; one new timeout on kotlin_kotlin — one example it previously
accepts out of line with ANTLR now times out under the 180 s audit
budget), 12 flat, 2 regressed (dylan -2, rexx -1). 13 gap
units cleared (bibtex, capnproto, codeql, gherkin, idl, json5, kql,
modelica, moo, properties, teal, terraform, thrift); 5 remain partial
(asm_nasm 3, clean 1, kotlin_kotlin 7, r 1, sql_tsql 7 oracle-only).

## Re-baked units (token layer + semalume captures, parsanol 1.8.33.1)

| unit | grammar sha256 (16) | artifact sha256 (16) | artifact checksum (16) |
|---|---|---|---|
| asm_nasm | `0b12938f666ef4ed` | `ffa6e8ec055b0758` | `sha256:e1162be3d6c7e141` |
| bibtex | `823e0d5fa24410e2` | `33944d9e6555a895` | `sha256:0e7b0b22ce22eb0f` |
| capnproto | `5e01bea3b552650a` | `6d189a2aa9a1ab82` | `sha256:db7e7f7b800dbe22` |
| clean | `73137baa539aa825` | `2bd153440ee6ac24` | `sha256:138fea36f8d82d67` |
| codeql | `1cf8787f61776316` | `46f0d831e0edf34d` | `sha256:c56c6dfe817e87a4` |
| gherkin | `2523e881eb16d30c` | `54216094f84e49e2` | `sha256:cc6ba6242a4da301` |
| idl | `df2ce76ab216a648` | `0d3c701bc398fb2a` | `sha256:d8fc7f370daece07` |
| json5 | `5594af2327875bac` | `24902067e4a15659` | `sha256:88a1f3a98e307a3d` |
| kotlin_kotlin | `e6cd591e41964cbc` | `8a04b9253c23372f` | `sha256:328f10337b779eab` |
| kql | `7f80924364e4ae59` | `7cb5a71e86d4e7ce` | `sha256:bbc9b9cae831a076` |
| modelica | `cd2849c884dcbda2` | `258d6a3ad94f1872` | `sha256:bb9d87e263f00bb4` |
| moo | `33cdf8cfd67d156c` | `9c0775d31dd39348` | `sha256:d02c475118895866` |
| properties | `f84bad32ceb75ba4` | `d2813c1d6669a7b2` | `sha256:be7ee64b7a95f9e1` |
| r | `30b9a64b2907caf9` | `a8e40ca763f4e62a` | `sha256:7ef440c5f6d10054` |
| sql_tsql | `b69adad62022e738` | `f3c6992a338e0b2e` | `sha256:ef0154fcabf6bbe2` |
| teal | `6a13671713f64895` | `4654ad62d63bf848` | `sha256:48dca0b889a9507d` |
| terraform | `0e1f13632963e2f2` | `eb7947e83980b0fa` | `sha256:94b94e421a51fffc` |
| thrift | `6246774b4b77ba47` | `57a14095c2076a8f` | `sha256:98ebc390f90a164b` |

Each artifact was compiled by parsanol 1.8.33.1; the conversion is
deterministic (the re-bake output is byte-identical to the sweep's
conversion and artifact). The semalume token captures are present in the
artifact's `Named` atoms: no committed capture name is lost on any of the
32 units (the token-layer artifacts add the token rule names that the
guard-lowered emission left uncaptured, plus edition-2 implicit
rule-name captures — see caveats).

## Measured, not re-baked

- **Flat (12):** alloy, apl, asm_ptx_ptx-isa-2.1, bicep, croc, fantom,
  lean, odin, promql, solidity, tcl, wren — delta 0 accepted and
  agreement on the oracle example set; committed guard-lowered artifacts
  kept (round-14/15 policy).
- **Regressed (2):** dylan 8 -> 6 of 10 accepted (oracle-only 2 -> 4),
  rexx 2 -> 1 of 5 (agreement 4 -> 3; recursive comment fragments
  unfolded to depth 2); committed guard-lowered artifacts kept.

## Ledger (8ad53f6 -> round 16)

| metric | before | after |
|---|---:|---:|
| agree | 3105 | 3170 |
| mismatches | 405 | 340 |
| oracle_only | 399 | 334 |
| parg_only | 6 | 5 |
| parg_accepted | 2864 | 2928 |
| units_accepting_upstream_example | 414 | 417 |
| units_zero_accept | 86 | 83 |

Gap causes: adaptive-prediction-partial 84 -> 77, adaptive-prediction
14 -> 11, converter-dropped-partial 10 -> 7, converter-dropped 3 -> 3
(gap units 111 -> 98; 13 cleared). Token-layer bound after: gap units
98, decision token-layer 63, commands beyond skip 40, union 74.
Upstream pin unchanged; lite-tier closure regenerated.

## Gates run locally

- `python3 -m unittest tools/antlr/test_antlr_to_parg.py
  tools/antlr/test_closure.py` — 127 tests green (3 new converter tests).
- `parsanol _1.8.33.1_ parg test` on the 18 re-baked grammars — 18/18
  green (token-layer grammars carry no embedded test blocks).
- Corpus/artifact checksum freeze check — 559 corpora, 559 matching,
  0 mismatch.
- Digest bake + replay with the NEW engine (`tools/rust-replay` built
  against parsanol-rs#1182 `e324f12`): the sidecar was baked over all 564
  artifacts / 2495 corpus cases and the recorded digests re-verified —
  1852 tree + 1852 bound digests green (all 1,780 non-re-baked
  accept-case tree digests reproducible unchanged under the new engine).
- Digests verify under the released Python runtime 1.8.33.0: 18 corpus
  digest failures — exactly the 18 re-baked units, tree_hash only (the
  released engine has no token-rule capture binding).

## Honest caveats

- **The 4-runtime replay needs the engine release.** The 18 re-baked
  units' corpus tree digests were baked with parsanol-rs#1182; the
  registry's python/wasm/ruby replay gates reproduce them only after the
  engine rides the all-runtimes train — parsanol-rs#1182 merged at
  2026-12-30T11:31Z, after the v1.8.37 release cut (release PR #1184,
  v1.8.38) — and `tools/rust-replay`'s parsanol pin is bumped. Until then
  `digests.py --verify` under 1.8.33.0 fails exactly those 18 units.
- **Tree shape vs the guard-lowered semalume artifacts.** The token-layer
  semalume artifacts carry edition-2 implicit rule-name captures on
  parser rules whose body references a token type (the compilers'
  `produces_capture` analysis sees a `Token` atom as opaque, so e.g.
  bibtex's `key = IDENTIFIER` becomes `Named(key, Token(IDENTIFIER))`).
  Every committed capture name is preserved (checked against the
  committed artifacts: no missing names on any of the 32 units) and the
  token captures bind, but the tree has extra outer rule-name keys
  relative to the guard-lowered shape, and some token names differ where
  the lexer's longest match legitimately chooses a different token (kql
  PROPERTY_TOKEN over UNQUOTED_STRING_VALUE, r ASSIGN over
  COMPARATOR+ADD_SUB).
- **Compile cost.** The 1.8.33.1 Ruby compiler compiles the 18 re-baked
  grammars in ~1.5 min total on this host; sql_tsql (609 parser rules,
  1207 token rules) is the largest.
- **Recursive fragments:** kotlin_kotlin (`DelimitedCommentText`) and
  teal (`NESTED_STR`) unfold a recursive fragment to depth 2; the
  measured examples are unchanged.
- **Audit runtime:** acceptance/rejection was measured with parsanol
  1.8.33.1 (`run_examples.rb`); the capture binding changes values/trees
  only, not accept/reject.

## Reproduce

```sh
# 1. convert one unit with the token layer + semalume captures, compile
python3 tools/antlr/antlr_to_parg.py --file X.g4 --out grammars/<id>.parg --token-layer --captures semalume
parsanol _1.8.33.1_ parg compile grammars/<id>.parg -o artifacts/<id>.json
# 2. corpora (auto-selects 1.8.33.1 for a tokens-block grammar)
python3 tools/antlr/build_corpora.py --gv4 <gv4> --grammars grammars \
  --artifacts artifacts --corpora corpora --oracle oracle.json --only <id>
# 3. digests with the rs#1182 engine (sidecar) and merge
(cd tools/rust-replay && cargo run --release -- --digests /tmp/digests.json)
python3 tools/antlr/digests.py --engine-digests /tmp/digests.json --only <id>
# 4. audit + ledger
python3 tools/antlr/audit_examples.py --gv4 <gv4> --oracle oracle.json \
  --grammars grammars --artifacts artifacts --out audit.json \
  --parsanol-version 1.8.33.1
python3 tools/antlr/ledger.py --gv4 <gv4> --report report.json --audit audit.json
python3 tools/antlr/closure.py
```
