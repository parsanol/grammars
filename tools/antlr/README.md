# ANTLR grammars-v4 -> PARG port tooling

Converts the [antlr/grammars-v4](https://github.com/antlr/grammars-v4)
grammar collection into PARG deep grammars (pinned at
`7f7aa9e10e45596fd3620718409fc998b3664ec7`, 2026-12-18: 556 grammar units
across 422 language groups).

| file | purpose |
|---|---|
| `antlr_to_parg.py` | the converter: reads a `.g4` through the ANTLR4 meta-grammar (`meta/ANTLRv4Parser.g4`, generated Python target) and emits a PARG grammar source + a report |
| `batch.py` | discovers the grammar units in a grammars-v4 checkout (combined / parser+lexer / import families) and converts them into `grammars/<id>.parg` + `report.json` |
| `oracle/run_oracle.py` | the ANTLR4 reference harness: runs the real ANTLR 4 tool (4.13.2, Python3 target) on the unit's `examples/` and records accept/reject/token counts |
| `run_examples.rb` | runs example inputs through a compiled PARG artifact (accept/reject/timeout) |
| `build_corpora.py` | builds `corpora/<id>/corpus.json`, embeds a small `test { ... }` block where possible, and recompiles the artifact |
| `ledger.py` | rebuilds `coverage/ledger.json` + `coverage/ANTLR-UPSTREAM.json` + `coverage/ledger.md` |

## Unit ids

`<grammars-v4 directory path, '/' -> '_'>` (`java_java`, `sql_postgresql`,
`cpp_cpp14`, ...). The four ids that collide with this repo's own
hand-written flavors (`json`, `csv`, `toml`, `lua`) are suffixed
`_antlr` (the canonical flavors keep their names).

## Conversion rules

- parser rules -> PARG rules (literals, rule refs, groups, `? * +` as the
  PARG prefix repetition forms, optional `[ ... ]`); direct left
  recursion passes through (PARG rewrites it with the ANTLR 4 model; an
  always-true zero-width predicate trails the recursive suffix so the
  nullable? check never mistakes a recursive suffix for a nullable one);
- lexer token rules -> `atomic` PARG rules (skip injection off inside a
  token); `-> skip` / `-> channel(HIDDEN)` rules become the PARG
  `skip = trivia` declaration;
- character sets -> `%x` range alternations (surrogate code points
  stripped: Ruby's Regexp rejects them);
- `EOF` -> `[ trivia ] !( %x00-D7FF / %xE000-10FFFF )` in parser rules
  (the trivia ref is the PARG trailing-skip hook), `!( ... )` in lexer
  rules;
- labels (`x=rule`), alt labels (`#label`) and element options are
  dropped (ANTLR labels are not tree nodes);
- semantic predicates, embedded actions, lexer modes, `more`/`type()`/
  `mode()` commands, token-level `~` sets and rule arguments are
  recorded in the per-unit report, never silently dropped.

## Usage

```sh
# convert every unit (one output per grammars-v4 grammar unit)
python3 tools/antlr/batch.py --gv4 /path/to/grammars-v4 --out-dir /tmp/out/grammars --report /tmp/out/report.json
# reference oracle
python3 tools/antlr/oracle/run_oracle.py --gv4 /path/to/grammars-v4 --out /tmp/oracle.json
# corpus + in-file tests (compiled artifacts in --artifacts)
python3 tools/antlr/build_corpora.py --gv4 /path/to/grammars-v4 \
  --grammars /tmp/out/grammars --artifacts /tmp/out/artifacts --corpora /tmp/out/corpora \
  --oracle /tmp/oracle.json
# ledger
python3 tools/antlr/ledger.py --gv4 /path/to/grammars-v4
```
