# Token-layer re-bake, round 14: the `tokens { ... }` block under parsanol 1.8.33.1 (2026-12-30)

The round after fidelity round 13 (parsanol/grammars#66): parsanol 1.8.33.1's
Ruby PARG compiler parses the PARG `tokens { ... }` block (parsanol-ruby#800),
so the token-layer units measured in the 2026-12-29 rounds are re-baked into
the registry.  Five named units are re-baked first (part A); the round then
measures every classic-profile token-layer-bound gap unit (112 units, 456
oracle-only examples) with the same converter and compiler, re-bakes the 55
that improve (+182 accepted / +182 agreement, 31 gap units cleared), records
the 5 that regress and stay guard-lowered, and records the blockers against
1.8.33.1 (the embedded-test runner does not implement the token layer; the
1.8.33.1 compiler is pathologically slow on the large semalume grammars).

Measured against parsanol/grammars origin/main `184669d` (2026-12-29),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from the round-12 oracle
JSON (`gm-r12/oracle.json`).

## Inputs and versions

- converter: `tools/antlr/antlr_to_parg.py` at `184669d` (unchanged; the
  round-14 edits are the corpora/audit defaults in `build_corpora.py` /
  `audit_examples.py` and the ledger notes/text)
- compiler: the Ruby PARG compiler gem `parsanol 1.8.33.1`
  (`parsanol _1.8.33.1_ parg compile` / `parg test`)
- runtimes: parsanol-python `1.8.33.0`, parsanol npm `1.8.340` (wasm),
  Rust engine `parsanol 1.8.34` (`tools/rust-replay/Cargo.lock`)
- measurement method: one unit per process — the converter's `IGNORE_CASE`
  and `EOF_EXPR` are module globals set per emit, so in-process threads
  race (an earlier threaded sweep produced corrupted conversions; the 55
  re-baked grammars and artifacts are byte-identical to the
  process-isolated sweep outputs)
- CI gate: the guard-lowered grammars stay on parsanol 1.8.18.3; the
  token-layer grammars are tested with 1.8.33.1 (see the compiler facts)

## Bound

`coverage/ledger.md` at `184669d`: 148 gap units; of these the token-layer
classes are 86 `decision = token-layer` units and 61 units with lexer
commands beyond `-> skip` (union 111, an upper bound for the lexical share).

After the five named re-bakes: 144 gap units, 84 decision / 58 commands /
union 107.  Of those, the sweep bound is:

| class | units | oracle-only examples |
|---|---:|---:|
| eligible (classic capture profile, token-layer-bound) | **112** | **456** |
| ineligible (committed artifact is semalume — the token-layer emission does not carry the semalume token captures) | 32 | 138 |

## Fidelity: the five named token-layer units (part A)

| unit | examples | oracle acc/rej | before acc, agree | after acc, agree | oracle-only | gap |
|---|---:|---:|---|---|---:|---|
| asm_asm8080 | 20 | 11 / 9 | 0, 9 | **11, 20** | 11 -> 0 | **cleared** |
| asm_ptx_ptx-isa-1.0 | 1 | 1 / 0 | 0, 0 | **1, 1** | 1 -> 0 | **cleared** |
| verilog_verilog_verilog | 11 | 1 / 10 | 0, 10 | **1, 11** | 1 -> 0 | **cleared** |
| verilog_verilog_verilogpre | 11 | 1 / 10 | 0, 10 | **1, 11** | 1 -> 0 | **cleared** |
| basic_fullbasic | 20 | 20 / 0 | 16, 16 | **19, 19** | 4 -> 1 | adaptive-prediction-partial |

Unit notes:

- **asm_asm8080** (`tokens`: 41 rules, 16 synthetic literal tokens, 2 `skip`
  rules) — the token layer resolves the NUMBER-vs-NAME lexical contest and
  round 13's greedy loop normal form + guard distribution close the
  parser-level residue: 11 of 20 examples accept (AS0COM, AS1IO, AS2SCAN,
  AS3SYM, AS4SEAR, AS5OPER, AS6MAIN, CCP3, CONBDOS, COPYSYS, CPM22); the 9
  rejects match ANTLR's 9 rejects (agreement 20/20).
- **asm_ptx_ptx-isa-1.0** (`tokens`: 197 rules, mode V, `mode`, `channel`,
  `type`) — `examples/basic.ptx` accepts: the lexer's longest match gives
  `%r<100>` to `PARAM_VAR_NAME` over `IDENTIFIER` and mode V lexes after
  `.version`.
- **verilog_verilog_verilog / verilog_verilog_verilogpre** (`tokens`: 330
  rules, 23 modes, `pushMode` 16, `popMode` 32, `mode` 16, `type` 83,
  `channel` 106, `more` 2; recursive fragment `MACRO_ARGS` unfolded to
  depth 2) — the mode stack and `more` accept `examples/unicode_macros.v`
  (the parser sees EOF after the hidden tokens, exactly ANTLR); the other
  ten examples reject as ANTLR does (agreement 11/11).
- **basic_fullbasic** (`tokens`: 268 rules, mode IMAGE_MODE with `channel`,
  `pushMode`, `popMode`, `skip`) — 16 -> 19 of 20 accept (ENH-0006,
  ENH-0007, EXC-0101 flip); the remaining `examples/ARR-0131.BAS` rejects
  at offset 165 in `string_declaration`.

Not re-baked:

- **bibtex** — the token-layer emission accepts `examples/references.bib`
  (0/1 -> 1/1, agreement 0 -> 1, grammar 4,294 B, artifact checksum
  `sha256:8a821a4b0ecedc9382f3672afa030fa4f6374494549ee6ae546cf743c18241d1`)
  but is not re-baked: the committed bibtex artifact is semalume (32 token
  captures) and the token-layer emission does not emit the semalume token
  captures.  The engine ignores captures inside `tokens { ... }` rules
  (verified with 1.8.33.1: a token-rule `( body ) as NAME` leaves the
  parse tree unchanged, while the same capture on a parser token reference
  produces the guard-lowered tree), so re-baking would drop the committed
  semalume profile.  The unit stays on its semalume guard-lowered artifact
  at 0/1; the ledger note records both facts.
- **asm_asm8080 guard-lowered** — moot: the registry unit is now
  token-layer (round 13 measured the guard-lowered unit 0/20).

## Token-layer sweep (part B)

Every eligible unit (112) was converted with `PARG_TOKEN_LAYER=1`
(classic captures), compiled with parsanol 1.8.33.1, and audited over its
oracle example set (same `run_examples.rb` door).

| outcome | units | agreement |
|---|---:|---:|
| improved, **re-baked** with the token layer | **55** | **+182** |
| regressed, committed guard-lowered artifact kept | 5 | -27 |
| unchanged, committed guard-lowered artifact kept | 52 | 0 |

The 5 regressions (measured, not re-baked):

| unit | before acc/ex | after acc/ex | delta |
|---|---:|---:|---:|
| cowsel | 8/10 | 7/10 | -1 |
| cql3 | 14/20 | 0/20 | -14 |
| fdo91 | 11/13 | 5/13 | -6 |
| koka | 9/10 | 5/10 | -4 |
| plm | 2/5 | 0/5 | -2 |

Notable flips among the 55: vaxscan +12 (5 -> 17/20), pl360 +11 (12/12),
amigae +10 (10/10), asl +10 (13/17), basic_minimalbasic +10 (20/20, mode
with `channel`/`pushMode`/`popMode`/`type`), peoplecode +10 (14/19),
asm_asm8086 +9 (9/9), asm_asmZ80 +8 (9/9), agc +7 (13/14, the remaining
`VERIFICATION_ASSISTANCE_PROGRAMS.agc` rejects), sql_sqlite +7 (13/17),
asm_asm6502 +6 (8/8), sql_snowflake +5 (16/20), flatbuffers +4 (18/18),
vb6 +4 (5/20), arden +2 (modes lowered into mode blocks, 2/13),
basic_jvmBasic +3 (11/18), chip8octo +3 (4/20), kotlin_kotlin-formal +3
(15/20), ruby +3 (8/10), tlaplus +3 (10/10), sql_trino +3 (15/20),
harbour +3 (20/20), pharo +3 (19/20), esolang_cool +3 (12/20), plantUML
+3 (7/8), and 27 more (+1..+2 each).  No improved unit gained a
PARG-only accept or timed out; every improved unit's `parg_accepted` and
`agree` rose by the same amount.

The 55 re-baked units (acc/examples before -> after; measured artifacts):

| unit | before | after | delta | grammar sha256 (16) | artifact sha256 (16) | artifact checksum (16) |
|---|---:|---:|---:|---|---|---|
| abc | 13/14 | 14/14 | +1 | `3d4e717bd0e21c94` | `ca4111983a203463` | `sha256:df11603a66da1cf3` |
| acme | 9/11 | 11/11 | +2 | `2455c8b9289d40fa` | `f3e261a3bf5dff56` | `sha256:6c8df341bf2e2f63` |
| action | 2/3 | 3/3 | +1 | `154b8370f9d74d83` | `bac46f2a320d613c` | `sha256:c76699f8520c8687` |
| agc | 6/14 | 13/14 | +7 | `691bc6065bd8b0e3` | `6cb564ff9163630c` | `sha256:5159efc00f369cb1` |
| alpherd | 3/5 | 5/5 | +2 | `a9b0ee3a60b18f7e` | `3bc03070c2089103` | `sha256:3d77663a422f62e5` |
| amigae | 0/10 | 10/10 | +10 | `d7ce8c03a8e6370b` | `7b08448eb8a4ab1b` | `sha256:7d89044bf810892b` |
| aql | 7/20 | 8/20 | +1 | `dd328596d0431d26` | `16b69bdd45bdf7d6` | `sha256:36705bb552df8b41` |
| arden | 0/13 | 2/13 | +2 | `a534b6a606dedc8a` | `9f5f4cded27f8bf4` | `sha256:7400ca66fc8164f7` |
| asl | 3/17 | 13/17 | +10 | `9688a31b18f87c8e` | `43ee07de293da2e4` | `sha256:1beb3dcc955586e6` |
| asm_asm6502 | 2/8 | 8/8 | +6 | `a1114cd6b2cafee4` | `e985c95e1457d6e2` | `sha256:be409b13f376741d` |
| asm_asm8086 | 0/9 | 9/9 | +9 | `12afdfd0204e728f` | `28a306f1a82811aa` | `sha256:cd6f8d25e2a8b7de` |
| asm_asmMASM | 0/3 | 1/3 | +1 | `bd80af50beaaee43` | `14ec7054b2424bc3` | `sha256:95a6d8d6ff08376c` |
| asm_asmZ80 | 1/9 | 9/9 | +8 | `427c52e3c47521cd` | `cae19f28bd21be28` | `sha256:2ce0eacc8e25df44` |
| basic_jvmBasic | 8/18 | 11/18 | +3 | `1717b93ee3b77d18` | `ebb17788cc1d29c9` | `sha256:14aaab4ffcae5309` |
| basic_minimalbasic | 10/20 | 20/20 | +10 | `0fd8308c52f1b0dc` | `5b395652468e7eda` | `sha256:0f725234af569d88` |
| bdf | 0/3 | 3/3 | +3 | `38f7fa7a6ef4399a` | `76a5635eec1d30bf` | `sha256:68ec8515fa5bcd05` |
| chip8octo | 1/20 | 4/20 | +3 | `4457f4329911f602` | `633a0b83a7ae3e4a` | `sha256:4c5f67f44cff36e6` |
| esolang_cool | 9/20 | 12/20 | +3 | `3312dff0f915b3f7` | `d1367c38311702d0` | `sha256:502194c10ece2dcf` |
| flatbuffers | 14/18 | 18/18 | +4 | `ff23f370840eeaa8` | `d64195e4efbb1b08` | `sha256:6ae235d13423f64b` |
| hals | 8/10 | 9/10 | +1 | `a9731b7a0807e682` | `cea0e45acf07046e` | `sha256:52395696914a9136` |
| harbour | 17/20 | 20/20 | +3 | `ca521c20200458d2` | `7e4287663919ca43` | `sha256:9e5a869b87358d4b` |
| hexpat | 0/3 | 1/3 | +1 | `2a594a36d7912038` | `bea9b38e13ea2558` | `sha256:b0b9fe60e1c7bbad` |
| kotlin_kotlin-formal | 12/20 | 15/20 | +3 | `67a69d76020c0425` | `9304c0a637ee5830` | `sha256:bb6f13c52bdef38d` |
| kquery | 7/8 | 8/8 | +1 | `d4140789af819efc` | `f40a5f5c44a722e4` | `sha256:5291117b0ad4e21f` |
| kuka | 0/1 | 1/1 | +1 | `204722fee9ee4af2` | `ed18e7d8c4bf0973` | `sha256:55e1fdc7bb01b607` |
| lisa | 0/1 | 1/1 | +1 | `92d27f19d1585f69` | `8caca38f432d97c3` | `sha256:8aeeb5af6fcc187a` |
| logo_logo | 18/20 | 19/20 | +1 | `e77fa65d47ebc0ab` | `f1796757afbe478e` | `sha256:d0235e16996f5b5d` |
| maml | 3/4 | 4/4 | +1 | `b1b140da42d583cb` | `f47b401b2fca6ca0` | `sha256:ad9e8e480b1e812e` |
| ocl_umlrsds | 0/3 | 1/3 | +1 | `2243e486a8da0563` | `d9d15ec6e3749ad2` | `sha256:2acebc539e1d0a11` |
| orwell | 0/3 | 1/3 | +1 | `63ca611d6b6c5d78` | `3c2a0b6458144a9a` | `sha256:53cdef4b517800d9` |
| peoplecode | 4/19 | 14/19 | +10 | `1b62a64059195ed5` | `eff7266bb8a028b0` | `sha256:4d965041e6d76ab3` |
| pharo | 16/20 | 19/20 | +3 | `0deca3f294e4dfde` | `e967f1b105a8bd63` | `sha256:844ab877be2e3a5f` |
| pl1_subset-g | 12/15 | 13/15 | +1 | `aa0dba24998a8d65` | `58a3c5a0a9f1eabd` | `sha256:141d369b3b970fb7` |
| pl360 | 1/12 | 12/12 | +11 | `a2136d748715701a` | `2a18e904fe7ea97b` | `sha256:8e989f6f105591af` |
| plantUML | 4/8 | 7/8 | +3 | `74776ff863bdada5` | `91b6507ecac01f5b` | `sha256:583e61f5389b8c19` |
| pop11 | 10/11 | 11/11 | +1 | `839c3b2b370c4e07` | `907f53c67a250a60` | `sha256:8bbd8788f7a8001c` |
| ruby | 5/10 | 8/10 | +3 | `2f56b4e14d2e8632` | `797c0092ce8204bf` | `sha256:e0abce48efb2b57a` |
| sapf | 19/20 | 20/20 | +1 | `d26dad82d7c5b5b0` | `c811067d41bdc0b9` | `sha256:b2f3b4f54d1a40db` |
| sql_clickhouse | 4/8 | 5/8 | +1 | `a70642321d4f7dac` | `051fcea884562c71` | `sha256:3431199320069af9` |
| sql_cockroachdb | 0/1 | 1/1 | +1 | `1cc5f985c1ec4271` | `285180b22fa1cff9` | `sha256:a492ef51e3b86ab2` |
| sql_snowflake | 11/20 | 16/20 | +5 | `f9e3c7570d8acfe1` | `0af54e1523e02969` | `sha256:2a24c486528ad749` |
| sql_sqlite | 6/17 | 13/17 | +7 | `7149d7073b27d48b` | `5a8d59d8ce016ddc` | `sha256:7aea1eaa19722e38` |
| sql_teradata_teradatasql | 16/20 | 18/20 | +2 | `1d2abb3c1a505f5a` | `16e2210b7188b0e7` | `sha256:6a5375ed9ac67760` |
| sql_teradata_teradatasqldatatypes | 0/20 | 1/20 | +1 | `a88aa51679733787` | `376ff70d723e7488` | `sha256:ce2a4356b39ee075` |
| sql_teradata_teradatasqlidentifiers | 0/20 | 1/20 | +1 | `98b38b77426f3077` | `6cd725d540307f5d` | `sha256:8a254c6692ee06bf` |
| sql_teradata_teradatasqlnonreservedwords | 0/20 | 1/20 | +1 | `9e2823c0758406dc` | `cb4b6c3f3c0942ad` | `sha256:52e07883a705d8dc` |
| sql_trino | 12/20 | 15/20 | +3 | `c5452a861b72bd4e` | `abbd65a80663eb2e` | `sha256:8f710212accca59c` |
| squirrel | 15/17 | 17/17 | +2 | `d7c2e73cac2d13bf` | `c425ad99c6396832` | `sha256:5aae84ab66ea3815` |
| tlaplus | 7/10 | 10/10 | +3 | `e1440d2bc6536597` | `a5682a710e1c920b` | `sha256:596bc3f1c25f36af` |
| tmg | 9/10 | 10/10 | +1 | `2e0b2fa760288700` | `82870f9f17418e07` | `sha256:94756a3f078dcc9b` |
| transactionlogic | 8/10 | 10/10 | +2 | `cdcc54ffb4430b1b` | `f354a4a80debf222` | `sha256:8358f1ce14ceac52` |
| vaxscan | 5/20 | 17/20 | +12 | `de391431ce4c2cf9` | `d4f1691b7a85d5bc` | `sha256:dd6fadfc5260ec5f` |
| vb6 | 1/20 | 5/20 | +4 | `0caf814d7daef85d` | `3a9f4225e36adc71` | `sha256:7a1e80551a92d8b8` |
| vba_vba7_1 | 0/12 | 1/12 | +1 | `b2ef29d693e39a94` | `3368ebb1c875f62e` | `sha256:0d6adf82f390a5a2` |
| yara | 0/1 | 1/1 | +1 | `9304fa3bfdb080ed` | `3d04c8fd046aab30` | `sha256:519a4076d530be8f` |

Measured artifacts, the five named units:

| unit | grammar sha256 (16) | grammar bytes | artifact sha256 (16) | artifact bytes | artifact checksum |
|---|---|---:|---|---:|---|
| asm_asm8080 | `d51aef67478626a5` | 7555 | `44e3f38869e9c879` | 43161 | `sha256:74dd99c6c2e49933` |
| asm_ptx_ptx-isa-1.0 | `8db0adb0dd6975c2` | 29964 | `a270b27ed8581b24` | 192648 | `sha256:fd4d6ccf20aed6c2` |
| verilog_verilog_verilog | `297e298623e0090f` | 57268 | `106c614ec31db238` | 123882 | `sha256:ec5ed42d3f07be77` |
| verilog_verilog_verilogpre | `ff01e74ddee3ac5e` | 21039 | `4a229ca25bd61fd7` | 83269 | `sha256:7b6474de40b41dc0` |
| basic_fullbasic | `8be48f21ed5600d6` | 41559 | `0224654d09d2693a` | 179607 | `sha256:41733cf5c00815fe` |

Machine-readable twin (per-example before/after for all 60 re-baked units,
all 112 sweep records with rows, regressions, sha256s, ledger deltas):
`benchmarks/antlr-port/results/2026-12-30-token-layer-rebake-r14.json`.

## Compiler and tool facts against parsanol 1.8.33.1

- **The Ruby PARG compiler parses the `tokens { ... }` block** (parsanol
  1.8.33.1): all six named token-layer units and all 55 sweep units
  compile; `parsanol _1.8.33.1_ parg test` passes on all 60 token-layer
  grammars.
- **Embedded `test { ... }` blocks fail under 1.8.33.1 on a token-layer
  grammar.** `parg compile`/`parg test` with a test block raises
  `NotImplementedError` from `Parsanol::Atoms::Tokens#try` ("the PARG
  token layer (mode DEFAULT_MODE) requires the native engine's lexer; the
  pure Ruby interpreter does not implement it yet — parse with
  mode: :native"): the Ruby compiler's `run_tests` interprets with the
  pure Ruby engine.  The re-baked token-layer grammars therefore carry no
  `test { ... }` blocks (`build_corpora` skips the embed step for a
  grammar containing a `tokens {` block; `parg test` compiles and lints
  them; the corpus replay gates exercise the artifact).  The registry's
  embedded-test count drops 1506 -> 1350 (the 60 grammars' `test { ... }`
  blocks); this is a parsanol-ruby test-runner gap, not a grammar choice.
- **The 1.8.33.1 compiler is pathologically slow on the large semalume
  grammars.** `sql_plsql` (522 KB grammar, 2.6 MB artifact, semalume):
  `parg compile` exceeded 23 min CPU (killed at 26 min wall) and
  `parg test` exceeded 28 min CPU (killed at 34 min wall; a 900 s timeout
  in the grammar gate); under parsanol 1.8.18.3 `parg compile` takes
  1m55s (1m15s user) and `parg test` 1m47s (all tests pass).  A scan of
  all 564 grammars under 1.8.33.1 (120 s timeout): `sql_plsql` and
  `sql_tsql` time out; `asm_nasm` 111.7 s, `sql_mysql_Oracle` 108.8 s,
  `sql_postgresql` 97.6 s, the `sql_teradata_*` units 32-39 s,
  `powerquery` 30.1 s, `verilog_systemverilog_systemverilog` 24.0 s,
  `java_java8` 22.2 s; the rest pass fast.  The 1.8.33.x compiler's
  `order_warnings` lint compares every pair of alternatives (O(k^2)
  first-set comparisons) on the huge keyword-exclusion alternations.  CI
  therefore installs both gems and tests each grammar with the train it
  was baked with (`grep '^  tokens {'`: 1.8.33.1; otherwise 1.8.18.3) —
  no grammar is skipped.
- **`build_corpora.py`** now auto-selects the compiler per grammar
  (token-layer 1.8.33.1, guard-lowered 1.8.18.3; `--parsanol-version`
  overrides) and keeps hand-curated frozen corpus cases that still behave
  as recorded on the re-baked artifact (the ptx corpus keeps its tiny
  `.version0.0.targetsm_10` accept and `$$$` reject; asm8080 keeps its
  `;` accept; basic_fullbasic's ENH-0006/0007 old rejects now accept and
  were not kept as rejects).
- **`audit_examples.py`** default runtime moves to 1.8.33.1; the Rust
  replay gate's `parsanol` moves 1.8.18 -> 1.8.34 (the token layer needs
  engine >= 1.8.28).

## Ledger deltas (origin/main `184669d` -> this round)

| metric | before | after |
|---|---:|---:|
| agreement (oracle-compared) | 2893 | **3092** |
| mismatches (oracle-only / PARG-only) | 617 (611 / 6) | **418 (412 / 6)** |
| PARG accepted / rejected | 2652 / 1937 | **2851 / 1738** |
| units accepting >= 1 upstream example | 393 | **413** |
| units accepting >= 1 ANTLR-accepted example | 354 | **374** |
| units accepting zero upstream examples | 107 | **87** |
| adaptive-prediction-partial units | 96 | **84** |
| adaptive-prediction units | 33 | **15** |
| converter-dropped units | 5 | **3** |
| converter-dropped-partial units | 14 | **11** |
| token-layer-bound gap units | 148 | **113** |
| decision token-layer | 86 | **69** |
| commands beyond `-> skip` | 61 | **50** |
| union decision-or-commands (upper bound) | 111 | **87** |
| gap units cleared | — | **35** (4 named + 31 sweep) |

The audit was re-run for the 60 re-baked units with parsanol 1.8.33.1
(patched into the round-13 audit; the other 496 units' artifacts and
example sets are byte-identical and their records stay from the round-13
audit under 1.8.18.3).  The report (all 556 units, committed profiles),
ledger, diagnostics and closure were regenerated.  The upstream pin is
unchanged (`antlr/grammars-v4` @ `7f7aa9e`; 755 `.g4` sha256s).

## Gates run locally

- `python3 -m unittest tools/antlr/test_antlr_to_parg.py
  tools/antlr/test_closure.py` — 118 tests green.
- `parsanol _1.8.33.1_ parg test` on the 60 token-layer grammars — 60/60
  green (no embedded tests).
- `parsanol _1.8.18.3_ parg test` on the 504 guard-lowered grammars —
  all green (the same set CI tested at `184669d`; unchanged files).
- `tools/antlr/digests.py --verify --workers 4` (parsanol-python
  1.8.33.0) — 559 corpora, 513 with digests, 46 without, 0 failures.
- Python replay (`tools/py-replay.py`, parsanol 1.8.33.0) — 564
  artifacts, 1350 embedded tests, 2492 corpus cases, 1825 tree + 1825
  bound digests — green.
- TypeScript/wasm replay (`tools/ts-replay.mjs`, parsanol npm 1.8.340) —
  564 artifacts, 2492 corpus cases, 1825 digests — green.
- Rust replay (`tools/rust-replay`, parsanol 1.8.34) — 564 artifacts,
  2492 corpus cases, 1825 digests — green.
- Corpus/artifact checksum freeze check — 559 corpora, 0 mismatches.

## Reproduce

```sh
# 1. convert one unit with the token layer (classic captures), compile
python3 tools/antlr/antlr_to_parg.py --file X.g4 --out grammars/<id>.parg --token-layer
parsanol _1.8.33.1_ parg compile grammars/<id>.parg -o artifacts/<id>.json
# 2. corpora (auto-selects 1.8.33.1 for a tokens-block grammar)
python3 tools/antlr/build_corpora.py --gv4 <gv4> --grammars grammars \
  --artifacts artifacts --corpora corpora --oracle oracle.json --only <id>
# 3. audit + ledger (1.8.33.1 for the token-layer units)
python3 tools/antlr/audit_examples.py --gv4 <gv4> --oracle oracle.json \
  --grammars grammars --artifacts artifacts --out audit.json \
  --parsanol-version 1.8.33.1
python3 tools/antlr/ledger.py --gv4 <gv4> --report report.json --audit audit.json
python3 tools/antlr/closure.py
```

## Honest caveats

- **bibtex stays un-re-baked** (semalume captures; the token-layer emission
  has no semalume capture support and the engine ignores captures in
  token-rule bodies).  The 32 semalume-profile token-layer-bound units
  (138 oracle-only examples, including asm_ptx_ptx-isa-2.1 0/20, sql_tsql
  4/20, gherkin 2/20) were not swept for the same reason.
- **Token-layer grammars carry no embedded `test { ... }` blocks** under
  the 1.8.33.1 Ruby compiler's test runner (pure Ruby engine).  The
  corpus replay gates cover the artifacts; restoring per-grammar test
  blocks needs the parsanol-ruby test runner to use the native lane for
  the token layer.
- **The 1.8.33.1 compiler's slowdown on the large semalume grammars**
  (sql_plsql compile >23 min CPU vs 1m15s user under 1.8.18.3; sql_tsql
  >120 s) is recorded here for the parsanol-ruby side; CI keeps the
  guard-lowered grammars on the 1.8.18.3 train and tests the token-layer
  grammars with 1.8.33.1.
- **5 measured regressions were not re-baked** (cowsel, cql3, fdo91,
  koka, plm): the token layer loses accepted examples there; their
  committed guard-lowered artifacts are kept.
- **The sweep** excluded the 32 semalume-profile units and measured only
  the oracle example set (the same set as the audit); no timing set was
  re-run for this receipt.  The converter's module-global `IGNORE_CASE` /
  `EOF_EXPR` make concurrent in-process conversion unsafe; all sweep and
  re-bake conversions ran one unit per process.
- **MACRO_ARGS depth 2** (verilog `recursive_fragment_depth`) is unchanged
  this round: deeper nested macro arguments are still dropped from the
  token bodies; the measured examples are unchanged.
- Single machine; the audit of the 496 non-re-baked units is the round-13
  record (parsanol 1.8.18.3).
