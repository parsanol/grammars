# Fidelity round 13: greedy-loop normal form, guard distribution, recursive-fragment depth (2026-12-29)

The converter round after the token-layer emission (parsanol/grammars#6):
`tools/antlr/antlr_to_parg.py` gains the greedy-loop normal form, the
caller-context guard distribution over nested alternation branches, and a
bounded recursive-fragment unfold for the token layer; 4 guard-lowered
units flip and are re-baked; the token-layer re-measure of the six named
units closes asm8080 (0/20 -> 11/20 accepted, agreement 9 -> 20).

Measured against parsanol/grammars origin/main `66898ae` (2026-12-29),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from gm-r12/oracle.json
(`benchmarks/antlr-port/results/2026-12-29-token-layer.json` for the
token-layer before-state).

## Inputs and versions

- converter: `tools/antlr/antlr_to_parg.py` at this PR
- guard-lowered fidelity: the pinned Ruby PARG compiler gem
  `parsanol 1.8.18.3` (`parsanol _1.8.18.3_ parg compile`), same as the
  ledger audit
- token-layer fidelity: the Rust PARG frontend carrying the `tokens
  { ... }` block — `parsanol` npm `1.8.320` (`compileSource` wasm;
  envelope `compiler_version` 1.8.32) — parsed by parsanol-python
  `1.8.31.0`, the same pair as the token-layer receipt

## Converter changes

- **Greedy loop normal form** (`greedy_loop_normal_form`):
  `(Y R)* Y` -> `Y (R Y)*` and `(Y R)+ Y` -> `Y (R Y)+` when Y is
  non-nullable and the repetition body is a sequence of at least two
  elements starting with the very expression that follows the repetition.
  ANTLR's ALL(*) loop prediction refuses an iteration whose completion
  leaves no viable continuation, while PEG's repetition is possessive:
  asm8080 `prog : EOL* ((line EOL+)* line EOL*)? EOF` consumes the last
  line plus its EOL and then fails on the required `line` at end of input
  (`(line EOL+)* line` and `line (EOL+ line)*` generate the same sequences
  of lines and EOLs; a failed `R Y` iteration rolls back its R match and
  leaves the final Y to the follow). 90 of the 555 guard-lowered
  conversions differ from origin/main `66898ae` (the greedy rewrite, plus
  the guard distribution in units without skip trivia).
- **Guard distribution** (`caller_lookahead.distributed_branches`): the
  caller-context lookahead guard distributes over a nested alternation
  branch — the optional-backtracking expansion `( X rest / rest )` (asm8080
  `line : lbl? (instruction | directive | macrocall) ...`) — so the earlier
  sub-branch's failed guard falls through to the next sub-branch. In the
  guard-lowered emission a branch is wrapped in `[ trivia ] ( X / Y )` and
  the single outer guard stays; in the token-layer emission (no trivia)
  the branch is a bare alt and the distribution fires (asm8080 1, ptx 2).
- **Recursive fragment depth** (`recursive_fragment_depth`, token layer):
  a recursive fragment is unfolded `RECURSIVE_FRAGMENT_DEPTH` (2) extra
  levels before the self-reference is dropped (was: dropped immediately).
  Verilog's `MACRO_ARGS` (balanced parentheses) tokenizes 3 nested levels
  in `MACRO_USAGE` / `MACRO_NAME` instead of 1; reported as
  `recursive_fragments_approximated` + `recursive_fragment_depth`,
  bounded approximation (deeper nesting is dropped).

## Fidelity: re-baked guard-lowered units (4 units, oracle-compared)

| unit | examples | oracle acc/rej | before acc, agree | after acc, agree | oracle-only | gap |
|---|---:|---:|---|---|---:|---|
| agc | 14 | 14 / 0 | 3, 3 | **6, 6** | 11 -> 8 | adaptive-prediction-partial |
| pascal | 16 | 16 / 0 | 7, 7 | **16, 16** | 9 -> 0 | **cleared** |
| uuencoding | 10 | 10 / 0 | 1, 1 | **10, 10** | 9 -> 0 | **cleared** |
| vale | 10 | 10 / 0 | 8, 8 | **9, 9** | 2 -> 1 | adaptive-prediction-partial |

- **agc** (`greedy_loop_normal_form` 1): `instruction_line`
  `(argument eol)* eol` -> `argument (eol argument)*`; three examples
  flip (ERASABLE_ASSIGNMENTS, INTERRUPT_TRANSFER_ROUTINES,
  SUM-CHECK_END_OF_RECORD_MARKS). The remaining 8 reject on residual
  lexical / adaptive mismatches (offsets 7214 `DEC 0.`, 1783/7069
  `AD 60K`, 519/1914/1607/776/3128).
- **pascal** (`semalume` capture profile; `greedy_loop_normal_form` 1,
  plus the round-12 caller-context guards on its newly converted rules):
  9 examples flip, agreement 16/16 — gap cleared.
- **uuencoding** (`greedy_loop_normal_form` 1): `uu` was
  `(DATA EOL)* DATA [EOL]`, now `DATA (EOL DATA)* [EOL]`; 9 examples
  flip, agreement 10/10 — gap cleared. The corpus's embedded test block
  is rebuilt accordingly.
- **vale** (`greedy_loop_normal_form` 1): collections.vale flips; the
  remaining lambdas.vale rejects at offset 267 on a lambda body
  (`double = (x int) => { x + 2 }`).

Measured but not re-baked:

- `sql_teradata_teradatasql`: the greedy rewrite moves
  `examples/dcl/grant_sql_form.sql` from reject to timeout (>8 s) with no
  accept change (16/20) — the committed artifact is kept.
- `sql_teradata_teradatasqlddl`: re-conversion old -> new moves agreement
  18 -> 19 (one timeout -> reject), but the committed artifact already
  agrees 20/20 — kept.
- `asm_asm8080` guard-lowered: CPM22.ASM timeout -> reject, accepts stay
  0/20 (the lexical NUMBER-vs-NAME contest is the residue); the
  token-layer emission carries the flip below.

## Token-layer re-measure (same six units, same compiler/runtime)

| unit | examples | oracle acc/rej | TL before acc, agree | TL after acc, agree | change |
|---|---:|---:|---|---|---|
| asm_asm8080 | 20 | 11 / 9 | 0, 9 | **11, 20** | gap cleared (oracle-only 11 -> 0) |
| asm_ptx_ptx-isa-1.0 | 1 | 1 / 0 | 1, 1 | 1, 1 | unchanged |
| verilog_verilog_verilog | 11 | 1 / 10 | 1, 11 | 1, 11 | unchanged |
| verilog_verilog_verilogpre | 11 | 1 / 10 | 1, 11 | 1, 11 | unchanged |
| bibtex | 1 | 1 / 0 | 1, 1 | 1, 1 | unchanged |
| basic_fullbasic | 20 | 20 / 0 | 19, 19 | 19, 19 | unchanged (ARR-0131.BAS rejects at 165) |

asm8080 token-layer attribution (same wasm compiler + python runtime,
each variant one converter change disabled):

| variant | accepted | agree | oracle-only |
|---|---:|---:|---:|
| both changes | **11 / 20** | **20** | 0 |
| greedy loop only (no distribution) | 8 / 20 | 17 | 3 |
| guard distribution only (no greedy loop) | 0 / 20 | 9 | 11 |
| neither | 0 / 20 | 9 | 11 |

The greedy-loop rewrite is necessary (without it 0/20); the guard
distribution adds the last three accepts: CPM22.ASM (offset 14237),
AS4SEAR.ASM (3042), COPYSYS.ASM (2258). The token-layer emission of
asm8080 is 41 token rules, 16 synthetic literal tokens, 2 skip rules
(7555 grammar bytes); ptx 197 token rules / mode V; verilog 330 rules /
23 modes (MACRO_ARGS depth 2); bibtex 26; basic_fullbasic 268 rules /
mode IMAGE_MODE.

## MACRO_ARGS approximation

`MACRO_ARGS` (verilog's only recursive lexer fragment) is unfolded to
depth 2 (`recursive_fragment_depth`: 2): the token bodies of
`MACRO_USAGE` / `MACRO_NAME` gain 3 nested balanced-parenthesis levels
(was 1 in the token-layer round, self-reference dropped immediately).
The measured examples are unchanged (nested macro-call arguments to
depth 2 tokenize; deeper nesting is still dropped). Recorded in the
unit notes (`verilog_verilog_verilog`, `verilog_verilog_verilogpre`),
the converter report and `tools/antlr/README.md`.

## Ledger deltas (origin/main `66898ae` -> this round)

| metric | before | after |
|---|---:|---:|
| agreement (oracle-compared) | 2871 | **2893** |
| mismatches (oracle-only / PARG-only) | 639 (633 / 6) | **617 (611 / 6)** |
| PARG accepted / rejected | 2630 / 1959 | **2652 / 1937** |
| adaptive-prediction-partial units | 98 | **96** |
| token-layer gap units | 150 | **148** |
| decision token-layer | 87 | **86** |
| union decision-or-commands (upper bound) | 112 | **111** |

pascal and uuencoding clear their gap (`adaptive-prediction-partial` 98 ->
96). The audit was re-run for the 4 re-baked units only (patched into the
round-12 audit; the other 552 units' artifacts and example sets are
byte-identical), then the report (all 556 units, committed profiles),
ledger, diagnostics and closure were regenerated. The upstream pin is
unchanged (`antlr/grammars-v4` @ `7f7aa9e`; 755 `.g4` sha256s re-pinned
identically).

## Gates run locally

- `python3 -m unittest tools/antlr/test_antlr_to_parg.py` — 112 tests
  green (5 new: greedy star/plus re-anchor, nullable follower left alone,
  guard distribution over an alternation branch and the trivia-wrapped
  single guard; the recursive-fragment test now pins depth 2).
- `parsanol _1.8.18.3_ parg test` on the 4 re-baked grammars — all tests
  pass.
- `python3 tools/antlr/digests.py --verify` — every corpus digest green,
  0 failures.
- Python replay (`tools/py-replay.py`, parsanol 1.8.31.0) — 564
  artifacts, 1506 embedded tests, 2495 corpus cases, 1769 tree + 1769
  bound digests — green.
- TypeScript/wasm replay (`tools/ts-replay.mjs`, parsanol npm 1.8.250) —
  564 artifacts, 2495 corpus cases, 1769 digests — green.
- Rust replay (`tools/rust-replay`, `cargo run --release`) — 564
  artifacts, 2495 corpus cases, 1769 digests — green.

The digest count moves 1763 -> 1769 and the corpus cases 2496 -> 2495:
the 4 rebuilt corpora select different cases (agc 4, pascal 5,
uuencoding 5, vale 6) with 6 more accept-case digests.

## Measured artifacts

| unit | grammar sha256 (16) | grammar bytes | artifact sha256 (16) | artifact bytes | artifact checksum |
|---|---:|---:|---:|---:|---|
| agc | `8717b4faf93fbfa3` | 35100 | `fc0e5f740796cc2e` | 215256 | `sha256:099c31d656db6e5f` |
| pascal | `1a9be114b8f731c6` | 20846 | `2b29bf53f15c672b` | 130999 | `sha256:e6523235c0e2cb06` |
| uuencoding | `780a559df491221e` | 841 | `5b8b8b63a539a1f9` | 4342 | `sha256:ebb8fc3b548dad53` |
| vale | `c9388716205600e5` | 19746 | `a5b270028cbf6848` | 147422 | `sha256:d4c36c4bc7d0b49b` |

Machine-readable twin (per-example before/after, token-layer rows and
offsets, attribution variants, sha256s): `benchmarks/antlr-port/results/
2026-12-29-fidelity-round-13.json`.

## Reproduce

```sh
# 1. convert with the round-13 converter (committed capture profile)
python3 tools/antlr/antlr_to_parg.py ...   # via batch.convert_unit
# 2. guard-lowered compile (pinned gem) + oracle comparison
parsanol _1.8.18.3_ parg compile grammars/<id>.parg -o artifacts/<id>.json
python3 tools/antlr/audit_examples.py --gv4 <gv4> --oracle oracle.json \
  --grammars grammars --artifacts artifacts --out audit.json
# 3. token layer: PARG_TOKEN_LAYER=1 conversion, compile with the wasm
#    compiler (npm parsanol 1.8.320 compileSource), parse with
#    parsanol-python 1.8.31.0 (see the receipt's JSON twin)
```

## Honest caveats

- **The token-layer units stay un-re-baked.** The Ruby PARG compiler
  (`Parsanol::PARG`, gem 1.8.18.3 / 1.8.31.0) does not parse the `tokens
  { ... }` block; CI's grammar gate pins that compiler, so the registry
  stays on the committed guard-lowered grammars/artifacts. The asm8080
  token-layer flips are recorded in the ledger's token-layer section and
  unit note; they flip in the ledger when the Ruby compiler accepts the
  block.
- The recursive-fragment unfold is a bounded approximation (depth 2), not
  a general nested-argument lexer: deeper nesting in macro call
  arguments is dropped by construction and reported.
- Guard-lowered asm8080 remains 0/20 (the lexical NUMBER-vs-NAME contest
  is the token layer's job); the round fixes the parser-level greedy
  loop, not the lexical lowering.
- Single machine; the token-layer re-measure ran the same oracle example
  set (no timing set was re-run for this receipt).
