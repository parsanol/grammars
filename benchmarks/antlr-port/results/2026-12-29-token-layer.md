# Converter token-layer round: the `tokens { ... }` emission (2026-12-29)

The converter half of parsanol-rs#1105 (parsanol/grammars#6): the ANTLR
converter (`tools/antlr/antlr_to_parg.py`) gains a token-layer emission
(`PARG_TOKEN_LAYER=1`, `Emitter(token_layer=True)`, `batch.py
--token-layer`) that emits the engine's additive lexer token layer — a
PARG `tokens { ... }` block of named token rules per ANTLR lexer mode with
the lexer commands (`skip`, `channel`, `type`, `more`, `mode`, `pushMode`,
`popMode`) and `EOF` — instead of the guard-simulated character-level
lowering (skip trivia, token longest-match reorder, the lexer-mode state
slot). The parser rules consume token types; the parser-side lowerings
(caller-context lookahead, optional backtrack, prefix reorder, left
recursion) are unchanged.

Measured against parsanol/grammars origin/main `4189d12` (2026-12-29),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from the round-12 oracle
JSON (`gm-r12/oracle.json`).

## Inputs and versions

- converter: `tools/antlr/antlr_to_parg.py` with `PARG_TOKEN_LAYER=1`
- compiler: the Rust PARG frontend carrying the `tokens { ... }` block —
  `parsanol` npm `1.8.320` (`compileSource`, wasm; envelope
  `compiler_version` 1.8.32). The Ruby PARG compiler (gem 1.8.18.3 /
  1.8.31.0) does not parse the `tokens` block yet, so no registry unit
  is re-baked and CI's pinned grammar compiler is unchanged.
- runtime for fidelity and timing: parsanol-python `1.8.31.0` (native
  engine through its FFI binding); both artifacts (committed guard-lowered
  and token-layer) are parsed by the same runtime.

## Bound (coverage/ledger.md at 4189d12)

150 gap units: adaptive-prediction-partial 98, adaptive-prediction 33,
converter-dropped-partial 14, converter-dropped 5. Per-unit
`token_layer_bound` in `coverage/ledger.json`.

| class | units |
|---|---:|
| overlapping token-reference choice (`adaptive_prediction.decision = token-layer`) | 87 |
| lexer commands beyond `-> skip` (`channel` 53, `popMode` 14, `pushMode` 14, `type` 14, `mode` 9, `more` 3) | 61 |
| either class (upper bound) | 112 |

- 51 of the 87 token-layer decision units are pure longest match (no
  commands beyond `-> skip`); 36 also use commands.
- 19 gap units use lexer modes and 3 use `more`; of the 19
  converter-dropped units 16 use commands beyond `-> skip`.
- The bound is an upper bound for the *lexical* share only: a unit flips
  only when its residue is purely lexical. asm8080 (below) is the
  counterexample — its lexical contest resolves but the parse stops at a
  parser-level greedy loop.

## Fidelity (upstream examples, oracle-compared)

| unit | examples | oracle accept / reject | guard-lowered accept, agree | token-layer accept, agree | change |
|---|---:|---:|---|---|---|
| asm_asm8080 | 20 | 11 / 9 | 0, 9 | 0, 9 | lexical contest resolved; parser-level residue remains |
| asm_ptx_ptx-isa-1.0 | 1 | 1 / 0 | 0, 0 | **1, 1** | gap cleared (oracle-only 1 -> 0) |
| verilog_verilog_verilog | 11 | 1 / 10 | 0, 10 | **1, 11** | gap cleared (oracle-only 1 -> 0) |
| verilog_verilog_verilogpre | 11 | 1 / 10 | 0, 10 | **1, 11** | gap cleared (oracle-only 1 -> 0) |
| bibtex (additional) | 1 | 1 / 0 | 0, 0 | **1, 1** | gap cleared (oracle-only 1 -> 0) |
| basic_fullbasic (additional) | 20 | 20 / 0 | 16, 16 | 19, 19 | partial: oracle-only 4 -> 1 |

Unit notes:

- **asm8080** (`tokens`: 41 rules, 16 synthetic literal tokens, 2 `skip`
  rules, `caseInsensitive` fold literals) — the lexer's longest match now
  gives `COMMAND` to `NAME` (`NUMBER` no longer wins the `C` prefix), and
  the parse advances past the old obstruction: first-failure offsets move
  from `1173, 29, 22, 27, 32, ...` (guard-lowered) to
  `14237, 1235, 12970, 7404, 8451, 3042, ...`. It still accepts 0/20: the
  parse now reaches the parser-level greedy loop `(line EOL+)* line` at
  end of input (AS0COM.ASM fails at offset 1235 = its length, the trailing
  Ctrl-Z padding; CPM22.ASM at offset 14237 after `DW ...` lines). This is
  the adaptive-prediction share the token layer does not close.
- **asm_ptx_ptx-isa-1.0** (`tokens`: 197 rules, mode V, `mode`,
  `channel(HIDDEN)`, `type`) — `examples/basic.ptx` now accepts: the
  lexer's longest match gives `%r<100>` to `PARAM_VAR_NAME` (7 chars) over
  `IDENTIFIER` (`%r`, 2 chars), and mode V (`DECIMAL_LITERAL_V`/`VER`/
  `V_WS`) lexes after `.version`. Guard-lowered rejected at offset 179.
- **verilog_verilog_verilog / verilog_verilog_verilogpre** (`tokens`: 330
  rules, 23 modes, `pushMode` 16, `popMode` 32, `mode` 16, `type` 83,
  `channel` 106, `more` 2; recursive fragment `MACRO_ARGS` approximated
  non-recursively, reported in the conversion report) — the mode stack,
  `more` chains (`SL_2`/`SL_0`) and custom channels (`COMMENTS`,
  `DIRECTIVES`) lex `examples/unicode_macros.v` to non-default-channel
  tokens (the parser sees EOF, exactly ANTLR), accepting it; the other ten
  examples still reject as ANTLR does (the 10 rejects stay rejects, the
  oracle-only example flips: agreement 10 -> 11).
- **bibtex** (additional) — the braced `STRING_LITERAL` now wins the
  longest match over `INTEGER_LITERAL`'s optional brace/quote prefix;
  `examples/references.bib` accepts (the token-layer conversion is the
  classic capture profile; the committed bibtex artifact is semalume).
- **basic_fullbasic** (additional) — the state-slot mode lowering's
  `IMAGE_MODE` (`pushMode`/`popMode` + `skip` + `channel`) moves into the
  tokens block; `STRING_IDENTIFIER` (`A$`) wins the longest match over
  `NUMERIC_IDENTIFIER` (`A`), 16/20 -> 19/20; the remaining
  `ARR-0131.BAS` fails at offset 165 on both artifacts.

## Cost (same runtime, same inputs)

Parsed through parsanol-python `1.8.31.0`; one warmup parse then 5 timed
repeats per input; median per input; inputs = the unit's oracle example
set plus its committed corpus cases. Milliseconds; `TL` = token-layer,
`GU` = committed guard-lowered artifact.

| unit | inputs | TL total median ms | GU total median ms | TL/GU | TL accepted inputs (median ms, bytes, us/byte) |
|---|---:|---:|---:|---:|---|
| asm_asm8080 | 21 | 13479.7 | 574.6 | 23.5x | 1 input, 0.213 ms, 1 B (noise floor) |
| asm_ptx_ptx-isa-1.0 | 3 | 473.4 | 99.5 | 4.8x | 2 inputs, 458.5 ms, 5001 B, 91.7 us/B (basic.ptx 4978 B: 427.3 ms) |
| verilog_verilog_verilog | 11 | 5885.0 | 231.8 | 25.4x | 1 input, 3.841 ms, 2318 B, 1.66 us/B |
| verilog_verilog_verilogpre | 11 | 6447.5 | 189.9 | 33.9x | 1 input, 4.085 ms, 2318 B, 1.76 us/B |
| bibtex (additional) | 1 | 22.0 | 4.7 | 4.7x | 1 input, 21.981 ms, 1199 B, 18.3 us/B |
| basic_fullbasic (additional) | 20 | 163.0 | 3119.9 | 0.05x | 19 inputs, 151.2 ms, 9338 B, 16.2 us/B |

Read:

- **Rejected inputs pay the full-input lex.** The token layer lexes the
  whole input before parsing, while the guard-lowered form fails at its
  first parser obstruction: 24x slower on the 20 rejected asm8080
  examples (13.5 s vs 0.56 s), 25.5x on verilog's 10 rejected examples,
  34x on verilogpre's (the two verilog units' guard-lowered runs reject
  every example so there is no shared accepted input to compare).
- **Accepted inputs, no shared set for the three named flips** (the
  guard-lowered artifacts reject them). On the accepted inputs the token
  layer pays: verilog `unicode_macros.v` 3.841 ms for 2318 B (1.66
  us/B; the parser sees EOF after the hidden tokens), ptx `basic.ptx`
  427.3 ms for 4978 B (85.8 us/B, a full 2843-token parse tree through
  the Python binding), bibtex 21.981 ms for 1199 B.
- **Shared accepted inputs** exist only on asm8080 and asm_ptx corpora:
  the 1-byte `;` and the 23-byte `.version0.0.targetsm_10` are noise-floor
  inputs (asm8080 TL 0.213 ms vs GU 14.095 ms; ptx TL 31.137 ms vs GU
  13.378 ms).
- **A grammar with real accepted inputs does not pay the lex twice**:
  basic_fullbasic's 16 shared accepted inputs (7824 B) take TL 132.7 ms
  vs GU 2195.7 ms — 16.5x faster (17.0 us/B vs 280.6 us/B): the
  guard-lowered form's character-level guards and mode-slot dispatchers
  cost more than the token layer's lex + plain parse.
- **Sizes**: verilog token-layer grammar 57.1 KB / artifact 122.3 KB vs
  committed artifact 119.2 KB; verilogpre 20.9 KB / 81.2 KB vs 64.6 KB;
  ptx 29.9 KB / 189.9 KB vs 112.5 KB; asm8080 7.5 KB / 43.1 KB vs
  31.9 KB; basic_fullbasic 41.6 KB / 178.3 KB vs 534.7 KB (the state-slot
  dispatchers are gone).

## Measured artifacts

| unit | token-layer grammar sha256 (16) | artifact sha256 (16) | artifact checksum | committed artifact sha256 (16) |
|---|---|---|---|---|
| asm_asm8080 | `d1f5eaef1aba2c57` | `0494f15f796e3b94` | `sha256:41cdc9a6284e0649d` | `5d4fa12e29399369` |
| asm_ptx_ptx-isa-1.0 | `0263b952bca55275` | `4ad632d04ecdc9bd` | `sha256:2086871c5108fcc3e` | `6d489e2d6b76c266` |
| verilog_verilog_verilog | `ec2498069d12e3f5` | `344dc88dbdd986ee` | `sha256:f12e00e480f24edeb` | `2d71482c1ea9121a` |
| verilog_verilog_verilogpre | `610499e9e7623a89` | `22e58a0ff7dbd2bf` | `sha256:478ae082723c9b687` | `2c49148244ae401a` |
| bibtex | `14db1b32a2d7c025` | `d17c98af188512b2` | `sha256:1f8adf4261619022b` | `31166ad82ac6e454` |
| basic_fullbasic | `8be48f21ed5600d6` | `401e23f8a8c29c40` | `sha256:484c8032cbab76e59` | `34864735dd575d69` |

Machine-readable twin (per-input outcomes, offsets, timings, sha256s,
report fields): `benchmarks/antlr-port/results/2026-12-29-token-layer.json`.

## Reproduce

```sh
# 1. convert with the token layer (converter at this PR)
PARG_TOKEN_LAYER=1 python3 tools/antlr/batch.py \
  --gv4 /path/to/gv4-7f7aa9e --out-dir /tmp/tl/grammars --ids-file ids.txt
# 2. compile with the Rust PARG frontend (engine >= 1.8.28 carrying the
#    tokens block; parsanol npm 1.8.320 `compileSource` used here)
node -e '... compileSource(readFileSync(f,"utf8")) ...'
# 3. parse the artifact and run the oracle example set / corpus
python3 <measure_tl.py>   # see the receipt's JSON twin
```

## Honest caveats

- **Not re-baked into the registry.** The Ruby PARG compiler
  (`Parsanol::PARG`, gem 1.8.18.3/1.8.31.0) does not parse the `tokens
  { ... }` block; CI's grammar gate pins that compiler and `parg test`s
  every `.parg`, so the flipped units stay on their committed guard-lowered
  grammars/artifacts and the ledger's fidelity numbers are unchanged. The
  measured flips are recorded in `coverage/ledger.md`
  (`### Token layer (parsanol-rs#1105)`) and in the unit notes.
- The token-layer emission runs on the classic capture profile
  (`semalume` captures are not emitted inside token rules yet); bibtex's
  committed artifact is semalume.
- `MACRO_ARGS` (verilog's only recursive lexer fragment) is inlined
  non-recursively — nested macro call arguments are dropped from the token
  body; recorded as `recursive_fragments_approximated` in the conversion
  report. `examples/unicode_macros.v` does not exercise nested macro
  arguments.
- Timing is the Python runtime's FFI lane, not a pure engine release
  benchmark: tiny inputs are dominated by fixed per-call overhead, and
  ptx's 85.8 us/B accepted example includes Python parse-tree
  materialisation of 2843 tokens. Compare like-for-like (same runtime,
  same inputs) — the TL/GU ratios above.
- The verilog rejected examples are rejected by both sides (oracle
  rejects them too); the token-layer rejects at a later offset
  (909/905/772/50) because the lexer succeeds and the parser rejects.
- Single machine, shared host; 5 timed repeats per input (median). Input
  count per unit is small (the oracle's collect_examples cap: <= 20
  files, <= 100 KiB, UTF-8).
