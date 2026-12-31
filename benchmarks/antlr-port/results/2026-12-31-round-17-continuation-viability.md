# Round 17: the continuation-viability predicate `~` — closing the ANTLR ALL(*) tracked-gap units (2026-12-31)

The round after fidelity round 16 (parsanol/grammars#69/#70, `ac4944b`):
the engine gains the exact construct behind ANTLR's ALL(*) adaptive
prediction — the continuation-viability predicate `Atom::Viable` (PARG
`~`, parsanol-rs#1210) — and the ANTLR converter attaches it after greedy
loop/optional bodies whose first characters overlap their follow, after
ambiguous nested ordered-choice branches, and after ambiguous rule-level
alternatives (the unguarded branches stay as fallback, so the accepted
language is unchanged). The 25 named round-16 units (18 tracked-gap + 7
precedence-rewrite) were swept: 12 tracked-gap units clear and are
re-baked, mizar improves 8/10 -> 9/10, the other 12 measure flat.

Measured against parsanol/grammars origin/main `ac4944b` (2026-12-31),
ANTLR grammars-v4 @ `7f7aa9e`, oracle outcomes from the round-12 oracle
JSON (`gm-r12/oracle.json`).

## Engine change (parsanol/parsanol-rs#1222, merged `f36a642c02b0`; parsanol-ruby#816, merged `e548abb`)

`Atom::Viable {}` (PARG spelling `~`) — zero-width, consumes nothing,
yields nil; succeeds iff the active continuation — the pending tail of
every enclosing sequence and repetition (another iteration or the loop
exit) up to the root — can complete the parse from the current position.

- `portable/parser/mod.rs`: the walker's continuation-frame stack
  (`ContFrame::Seq` / `ContFrame::Rep`), a rolling frames fingerprint, the
  recursive probe (`parse_viable` / `probe_from`) memoized under
  (position, frames fingerprint, capture signature), and viable-dependent
  atoms memoized under (position, atom, frames fingerprint, consume_all).
  Repetition counts in frames are normalized to the exit/iterate
  thresholds, so loop iterations share memo keys. The probe runs in its
  own recursion budget, elides nested capture scopes for capture-inert
  grammars, and viable grammars always take the explicit 64 MiB worker
  stack. The probe chain has a depth cap (256 debug / 2048 release / 2048
  wasm); past it the probe accepts provisionally and the outermost probe
  drops its context-keyed memos.
- `portable/parser_analysis.rs`: the ancestor closure of `Viable`.
- bytecode VM: declines the atom (`UnsupportedFeature`; the front door
  falls back to the walker); never certified as a mask/DFA leaf.
- PARG frontends: Rust (`parg/frontend/*`) and Ruby (parsanol-ruby#816)
  parse `~`; both constrained-decoding exports reject it by name
  (`continuation viability guard (~)`); the pure-Ruby engine declines with
  a named `NotImplementedError` (parse with `mode: :native`).
- Specs: 7 engine tests in `parsanol/tests/viable_predicate.rs`,
  2 export-parity fixtures (`synthetic:viable*`), 5 Ruby specs.

## Converter change (`tools/antlr/antlr_to_parg.py`)

the continuation-viability guard `~` (Atom::Viable, parsanol-rs#1210): attached after a greedy repetition/optional body whose first characters overlap its follow, after each branch of an ambiguous nested ordered choice, and after each alternative of an ambiguous rule-level choice (unguarded branches kept as fallback); negative lookahead bodies are not descended into; alternatives of mutually recursive rules (Tarjan SCC >= 2) are not guarded (loop/optional guards carry those decisions; a directly self-recursive rule keeps them); token-layer, semalume and lazy-repetition grammars keep the old lowering; PARG_VIABLE=0 disables the pass; reported as viable_guard.

- `build_corpora.py`: viable-guarded grammars embed no `test { ... }`
  block — the Ruby compiler's embedded-test runner interprets with the
  pure-Ruby engine, which declines `~`; `parsanol parg test` compiles and
  lints them and the corpus replay gates exercise the artifact. The
  default compiler train for a `~` grammar is the released 1.8.42.0.
- `.github/workflows/parg-conformance.yml` + new `tools/antlr/grammar_version.rb`:
  `PARSANOL_VIABLE_VERSION` (1.8.42.0) selects the train for `~`-carrying grammars; the
  TS/wasm replay gate runs `node --stack-size=4000 tools/ts-replay.mjs`
  (V8 runs wasm frames on its host stack, ~10 KB per nested probe).

## Sweep: 25 named units (before = committed round-16 ledger; after = this round's converter + released engine)

| unit | before acc/ex | before agree | after acc/ex | after agree | after oracle-only | after PARG-only | disposition |
|---|---:|---:|---:|---:|---:|---:|---|
| alm | 3/5 | 3 | 5/5 | 5 | 0 | 0 | re-baked |
| cowsel | 8/10 | 8 | 10/10 | 10 | 0 | 0 | re-baked |
| cpl | 10/11 | 10 | 11/11 | 11 | 0 | 0 | re-baked |
| creole | 6/7 | 6 | 7/7 | 7 | 0 | 0 | re-baked |
| esolang_whenever | 3/5 | 3 | 5/5 | 5 | 0 | 0 | re-baked |
| gtin | 3/20 | 13 | 10/20 | 20 | 0 | 0 | re-baked |
| jam | 4/6 | 4 | 6/6 | 6 | 0 | 0 | re-baked |
| lcc | 8/9 | 8 | 9/9 | 9 | 0 | 0 | re-baked |
| mizar | 8/10 | 8 | 9/10 | 9 | 1 | 0 | re-baked (partial) |
| mumps | 7/11 | 9 | 9/11 | 11 | 0 | 0 | re-baked |
| pdn | 1/3 | 1 | 3/3 | 3 | 0 | 0 | re-baked |
| scotty | 0/1 | 0 | 1/1 | 1 | 0 | 0 | re-baked |
| vmf | 0/1 | 0 | 1/1 | 1 | 0 | 0 | re-baked |
| alloy | 2/3 | 2 | 2/3 | 2 | 1 | 0 | flat; committed artifact kept |
| arden | 2/13 | 2 | 2/13 | 2 | 11 | 0 | flat; committed artifact kept |
| clu | 0/2 | 0 | 0/2 | 0 | 2 | 0 | flat; committed artifact kept |
| esolang_cool | 12/20 | 12 | 12/20 | 12 | 8 | 0 | flat; committed artifact kept |
| fantom | 8/12 | 8 | 8/12 | 8 | 4 | 0 | flat; committed artifact kept |
| lean | 17/20 | 17 | 17/20 | 17 | 3 | 0 | flat; committed artifact kept |
| memcached_protocol | 0/1 | 0 | 0/1 | 0 | 1 | 0 | flat; committed artifact kept |
| orc | 16/20 | 16 | 16/20 | 16 | 4 | 0 | flat; committed artifact kept |
| plexil | 9/11 | 9 | 9/11 | 9 | 2 | 0 | flat; committed artifact kept |
| pluscal | 10/11 | 10 | 10/11 | 10 | 1 | 0 | flat; committed artifact kept |
| python_python2_7_18 | 11/20 | 10 | 11/20 | 10 | 9 | 1 | flat; committed artifact kept |
| rfc1035 | 2/6 | 5 | 2/6 | 5 | 1 | 0 | flat; committed artifact kept |

Totals over the 25: accepted 150 -> 175, agreement 164 -> 189, oracle-only 73 -> 48, PARG-only 1 -> 1.

The no-guard baseline (the same converter with `PARG_VIABLE=0`, the same
engine) reproduces the round-16 ledger on all 25 units: every acceptance
and agreement delta above comes from the `~` guard pass.

Cleared (12): alm, cowsel, cpl, creole, esolang_whenever, gtin, jam, lcc, mumps, pdn, scotty, vmf.
Partial (1): mizar 8/10 -> 9/10 (quantifiers1.miz remains oracle-only).

### Residual units (flat) and their named reasons

- **alloy** (2/3 accepted, agreement 2): precedence-rewrite residue (rs#1171 item 3): examples/fs.als fails at line 23 `no d: Dir | d in d.^contents` (the parser stops at `d: Dir` after `no d`); a left-recursive `expr` with overlapping alternatives — precedence, not follow (round 15 measured the LR-anchor caller-follow guard 0 gain on alloy 2/3)
- **arden** (2/13 accepted, agreement 2): re-baked in round 14 with the token layer (`tokens { ... }`: 4 lexer modes lowered to mode blocks, classic profile, compiled with parsanol 1.8.33.1): 0 -> 2 of 13 oracle-accepted examples accept (agreement 0 -> 2, oracle-only 13 -> 11); the remaining MLM examples still reject on the ordered-choice / adaptive-prediction residue
- **clu** (0/2 accepted, agreement 0): precedence-rewrite residue (rs#1171 item 3): examples/bottles-133.txt fails at `own po: stream := stream$primary_output()` (line 4) and hello.txt at `stressam$putl` (line 2) — CLU's `$` separates cluster routines and types; the union-follow over-approximation over the left-recursive declaration/expression rule treats `$` as a follow (round 15 bound: clu `$` is genuinely in FOLLOW(primary) through the `type_spec constant_list?` path)
- **esolang_cool** (12/20 accepted, agreement 12): precedence-rewrite residue (rs#1171 item 3): 8 oracle-only examples fail on nested method-call expressions inside argument lists — arith.cl line 201 / atoi.cl line 58 `a2i_aux(s.substr(1,s.length()-1))` (at `.length()`) and cool.cl line 5 `(isvoid self).type_name().substr(1,3)` — a left-recursive `expr` with overlapping `.method(args)` alternatives
- **fantom** (8/12 accepted, agreement 8): tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/04-loops.fan fails at line 7 `for (Int i := 0; i < 10; i++)`, 05-lists-and-maps.fan at line 9 `m := [1:"one", 2:"two"];`, 06-closures.fan at line 7 `add := |Int a, Int b -> Int| { ... }` — assignments/typed declarations inside parenthesized headers: a possessive optional/ordered choice in the statement/expression rule stops at `:=`
- **lean** (17/20 accepted, agreement 17): tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): example10.txt fails at `y : Nat` (line 3, structure field), example12.txt at `one : α` (line 3), example13.txt at `one := 0` (line 3) — `structure ... where` field lists / `instance` fields: `structField : IDENT+ ':' term` vs the structure header's `(: term)?` / `where?` optionals and `ctor*`; the parser commits past the header and expects another declaration instead of the field's `:` / `:=`
- **memcached_protocol** (0/1 accepted, agreement 0): tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): examples/example1.txt fails at line 1 char 6 `set Test 0 100 10` — the storage command's `key`/field sequence (`storage_command_name key flags exptime bytes`, `key : .`) stops early; a possessive loop/ordered choice where ANTLR's adaptive prediction continues through the fields
- **orc** (16/20 accepted, agreement 16): precedence-rewrite residue (rs#1171 item 3): 04-tuples-and-lists.orc (line 6), 05-pattern-matching-val.orc (line 8) and 19-library-sites.orc line 4 `a(0).write(true) >> a(1).read()` (at `.write`) — left-recursive expression/application rules with overlapping alternatives (`lramb=3`); round 15 measured the LR-anchor guard 0 gain on orc 16/20
- **plexil** (9/11 accepted, agreement 9): tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): nodelist.txt fails at line 7 `startCondition : OneMeter.state == FINISHED ;` (at `.state`) and timepoints.txt at line 2 `Main.WAITING.START < INF` (at `.WAITING`) — qualified node-state lookup (`Node.state`): the name/expression rule stops at the dot (possessive loop/ordered choice); round 15 measured the LR-anchor guard 0 gain on plexil 9/11
- **pluscal** (10/11 accepted, agreement 10): precedence-rewrite residue (rs#1171 item 3): peterson.txt fails at line 13 `await (flag[1-self] = FALSE) \/ (turn = self);` (at `-self` in the index expression `flag[1-self]`) — left-recursive expression/operator precedence; round 15 measured the LR-anchor guard 0 gain on pluscal 10/11
- **python_python2_7_18** (11/20 accepted, agreement 10): tracked-gap residue (rs#1171 item 2; named engine gap rs#1078): 9 oracle-only examples fail on triple-quoted strings (BaseHTTPServer.py etc., line 1 at the newline inside `"""HTTP server base class.`) — Python2's multi-line STRING token (non-greedy over newlines) is approximated by the guard-lowered token rule and stops at the line end (plus one PARG-only accept: __phello__.foo.py)
- **rfc1035** (2/6 accepted, agreement 5): re-baked in round 11 (the greedy lexer tail guard now sits before the trailing item): 2 of 3 oracle-accepted examples parse; the remaining one still needs lexer longest match with backtracking across rule boundaries — LDH_STR is a greedy right-recursive rule and `LABEL : LETTER (LDH_STR* LET_DIG)*` must give back one LDH_STR iteration so LET_DIG can match the last character, and PEG's repetition is possessive

## Re-baked units

| unit | grammar sha256 (16) | artifact sha256 (16) | artifact checksum (16) |
|---|---|---|---|
| alm | `8c25eebc13341ba5` | `49f1b49644f5ea45` | `sha256:7d20423a0e4822ea` |
| cowsel | `b268b5f7b1f6ad3f` | `926a260fec01e28d` | `sha256:e77b9b6c6766aec2` |
| cpl | `d6977c98d64f3101` | `3959df2484c9c99c` | `sha256:3d820622beff05dc` |
| creole | `84dde654a434d742` | `8ad319f8e95145bc` | `sha256:96b064eb74fe78f5` |
| esolang_whenever | `1750ed54667bb23f` | `dd711ba6831d5968` | `sha256:ee93f78d9890107d` |
| gtin | `15261ed12ba6c29b` | `12fbb74ca18059ff` | `sha256:8adabaa886dd1669` |
| jam | `53447a8746ab9bca` | `b79b576ba45d21f4` | `sha256:23ce76954f5facd0` |
| lcc | `932281b77f0a3dd7` | `021ab75da691f985` | `sha256:e4a2a843a0ea1c90` |
| mizar | `f0a89512465d2b89` | `5e3d1c1d0d015aa5` | `sha256:c6a121e921727291` |
| mumps | `e0a377b2f67fa97f` | `a20555f268df2ccf` | `sha256:3c0a9ecddf044d8e` |
| pdn | `1ad9f91de67710c3` | `5d0af82453686019` | `sha256:9971e06e3f5c0027` |
| scotty | `199f9f8cfa719c35` | `cc8c657d3c16f770` | `sha256:db6003622c8d2af5` |
| vmf | `3014ec83e8b972d7` | `c96d1aed3943f051` | `sha256:aac4c8c0fb57a2b0` |

Each grammar was converted with the working-tree converter and compiled
by the released parsanol 1.8.42.0; the conversion is deterministic (the re-bake
output is byte-identical to the sweep's conversion). The re-baked `.parg`
files carry no embedded `test { ... }` block (see above).

## Ledger (ac4944b -> round 17)

| metric | before | after |
|---|---:|---:|
| agree | 3170 | 3195 |
| mismatches | 340 | 315 |
| oracle_only | 334 | 309 |
| parg_only | 5 | 5 |
| parg_accepted | 2928 | 2953 |
| units_accepting_upstream_example | 417 | 419 |
| units_zero_accept | 83 | 81 |

Gap causes: adaptive-prediction 11 -> 9, adaptive-prediction-partial 77 -> 67, converter-dropped 3 -> 3, converter-dropped-partial 7 -> 7, no-artifact 3 -> 3, oracle-unavailable 43 -> 43, parg-only-accepts 4 -> 4.
Upstream pin unchanged.

## Gates run locally

- unit_tests: python3 -m unittest tools/antlr/test_antlr_to_parg.py tools/antlr/test_closure.py — 127 tests green
- parg_test: parsanol _1.8.42.0_ parg test on the 13 re-baked grammars — 13/13 green (they carry no embedded test block; the pure-Ruby engine declines ~)
- freeze_check: corpus/artifact checksum freeze check — 559 corpora, 559 matching, 0 mismatch
- rust_replay: grammars-replay built against parsanol 1.8.42 — 564 artifacts, 2,489 corpus cases, 1,862 tree + 1,862 bound digests green
- python_replay: tools/py-replay.py with parsanol 1.8.42.0 (fresh venv) — 564 artifacts, 1,280 embedded tests, 2,489 corpus cases, 1,862 tree + 1,862 bound digests green
- wasm_replay: tools/ts-replay.mjs with npm parsanol 1.8.420, node --stack-size=4000 — 564 artifacts, 2,489 corpus cases, 1,862 tree + 1,862 bound digests green
- native_sweep: the 13 re-baked units' audit through the released gem 1.8.42.0 (run_examples.rb) equals the release-binary sweep on all 25 units; the no-guard baseline (PARG_VIABLE=0, same engine) reproduces the round-16 ledger on all 25
- corpora_equivalence: build_corpora.py re-run with the published Python 1.8.42.0 wheel reproduces the 13 frozen corpora byte-identically (digests included)

## Honest caveats

- The probe chain depth tracks the input length (one nested probe per pending guarded decision): vmf's 44 KB example1 needs 1434 levels (native release cap 2048, accepted exactly with capped=false); pdn example3 needs 202, jam example1 106, creole complete.txt 370. Native engines run viable grammars on the 64 MiB worker stack; wasm runs on the host stack (V8 default ~100 levels, the Node replay gate raises it with --stack-size=4000). Inputs deeper than the host stack allow (vmf example1 in a browser) are outside the wasm runtime's reach; the corpus accept cases are all <= 4000 bytes and within the raised Node budget.
- Viable-guarded grammars carry no embedded test { ... } blocks: the Ruby compiler's embedded test runner uses the pure-Ruby engine, which declines ~ (NotImplementedError); parsanol parg test compiles and lints them, and the corpus replay gates exercise the artifact.
- Engine 1.8.42 (its rs#1211 LR loop-tail rewind) changes the parse tree (45 accept-case tree digests, 0 bound-output digests, 0 accept/reject outcomes) of 19 non-target units: action, amigae, aql, asm_asm8080, bdf, esolang_cool, flatbuffers, harbour, kuka, logo_logo, maml, peoplecode, pop11, sql_clickhouse, sql_snowflake, sql_sqlite, sql_trino, vb6, yara. Their corpus digests were re-baked for engine 1.8.42 by parsanol/grammars#76 (already on main; tools/rust-replay pin 1.8.39 -> 1.8.42); round 17 is rebased on it and its own 13 corpora/digests sit on the same native-engine sidecar. Their grammars and artifacts are unchanged.
- The 12 cleared units' fidelity_gap_explicit notes were removed from tools/antlr/ledger.py's EXPLICIT_GAP_NOTES (they no longer have a gap); mizar's note is narrowed to its remaining example.
- The re-baked grammars' artifacts carry compiler_version 1.8.42.0 (the released gem); the ledger audit was measured with the same gem (Ruby runner, native engine).

## Reproduce

```sh
# 1. convert one unit with the viability guard, compile with the released gem
python3 tools/antlr/antlr_to_parg.py --file X.g4 --out grammars/<id>.parg
parsanol _1.8.42.0_ parg compile grammars/<id>.parg -o artifacts/<id>.json
# 2. corpora (auto-selects the 1.8.42 train for a ~ grammar; no test block)
python3 tools/antlr/build_corpora.py --gv4 <gv4> --grammars grammars \
  --artifacts artifacts --corpora corpora --oracle oracle.json --only <id>
# 3. digests (sidecar) and merge
(cd tools/rust-replay && cargo run --release -- --digests /tmp/digests.json)
python3 tools/antlr/digests.py --engine-digests /tmp/digests.json --only <id>
# 4. audit + ledger + closure
python3 tools/antlr/audit_examples.py --gv4 <gv4> --oracle oracle.json \
  --grammars grammars --artifacts artifacts --out audit.json \
  --parsanol-version 1.8.42.0
python3 tools/antlr/ledger.py --gv4 <gv4> --report report.json --audit audit.json
python3 tools/antlr/closure.py
```

