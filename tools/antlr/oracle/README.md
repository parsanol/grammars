# ANTLR4 reference oracle

Runs the real ANTLR 4 tool (4.13.2, Python3 target) over grammars-v4 grammar
units and records the reference accept/reject outcome (and token count) for
each example. Used to compare PARG ports against real ANTLR4 behavior.

## Requirements

- `java` on PATH (OpenJDK 21 verified)
- ANTLR 4.13.2 complete jar at `/tmp/antlr-tool/antlr-4.13.2-complete.jar`
  (override with `--jar` or `$ANTLR_JAR`; downloaded automatically from
  Maven Central if missing)
- Python 3 with the `antlr4` Python runtime 4.13.2 (`import antlr4`)
- a grammars-v4 checkout (e.g. `/tmp/gv4-plain`)
- `tools/antlr/batch.py` next to this directory (its `discover_units()` is
  used for batch mode / unit resolution)

## Usage

Single grammar unit (prints a JSON result to stdout):

```
python3 tools/antlr/oracle/run_oracle.py /tmp/gv4-plain/json
```

Add `--out <file>` to also write that result to a file.

Batch over a grammars-v4 checkout:

```
python3 tools/antlr/oracle/run_oracle.py \
    --gv4 /tmp/gv4-plain \
    --out /tmp/antlr-oracle/results.json \
    --workers 6 [--limit N]
```

Batch mode writes:

- `<out>` — JSON list of per-unit results
- `SUMMARY.md` (next to `<out>`, also printed to stdout) — units attempted,
  oracle availability, example accept/reject totals, and the top
  oracle-unavailable reasons
- `summary.json` (next to `<out>`) — the same summary as JSON

Optional: `--timeout SECONDS` (per-unit worker timeout, default 240),
`--jar PATH`.

## What happens per unit

1. The unit's `.g4` files are copied to a temp dir (lexer grammars first,
   then combined, then parser grammars, so `tokenVocab` resolves) and the
   ANTLR tool runs from that dir:
   `java -jar <jar> -Dlanguage=Python3 -o gen <files...>`.
2. Generated `<Grammar>Parser` / `<Grammar>Lexer` classes are imported
   in-process (one fresh Python subprocess per unit in batch mode, which
   isolates generated module names, crashes, and semantic-action side
   effects).
3. For every example file under `<unit>/examples/` (recursively, at most 20
   files per unit, files over 100 KB skipped, non-UTF-8 files skipped):
   `InputStream -> Lexer -> CommonTokenStream -> Parser`, then the FIRST
   parser rule in the grammar is called (ANTLR's start-rule convention; the
   generator's `ruleNames[0]`). Error listeners are attached to both lexer
   and parser and count syntax errors without printing.
4. `accepted` = zero lexer + parser syntax errors; `errors` = that count;
   `tokens` = token-stream size excluding EOF.

Example filenames ending in `.errors` are grammars-v4's expected-failure
cases; the oracle records the ACTUAL outcome (it does not force the
expectation). The summary reports how many `.errors` files were rejected as
expected / unexpectedly accepted, and how many regular examples were
unexpectedly rejected.

Lexer-only units are tokenized with the lexer alone (accepted = no lexer
errors, tokens = token count).

### superClass support files

The Python3 target emits `from <Base> import <Base>` for grammars with
`superClass = <Base>`. If such a module is missing, the oracle looks for
`<Base>.py` in the unit directory (preferring a `Python`/`Python3` target
subdirectory), copies it and its sibling `.py` helpers into the generated
directory, and retries the import.

## Result schema

Per unit:

```json
{
  "id": "json",
  "dir": "json",
  "available": true,
  "reason": "",
  "generated": true,
  "examples": [
    {"file": "examples/example1.json", "accepted": true, "errors": 0, "tokens": 65}
  ]
}
```

- `generated`: the ANTLR tool exited 0 and produced Python files.
- `available`: generated AND the generated Parser/Lexer imported and could
  be run. When false, `reason` is a concise one-liner prefixed with a
  category:
  - `generate: ...` — ANTLR tool failure (`error(NNN): ...`), timeout, or
    missing generated class
  - `import: <ExcType>: ...` — generated code could not be imported (e.g.
    Java actions copied verbatim, missing Java class/base)
  - `runtime: <ExcType>: ...` — generated code raised an uncaught Python
    exception while parsing (e.g. Java semantics in a predicate)
  - `timeout: ...` / `worker: ...` — per-unit subprocess timeout / crash
- `examples` is `[]` for unavailable units and for units with no
  `examples/` directory.

## Notes

- Line endings / whitespace in examples are passed through unchanged.
- One unit is processed by one worker subprocess so a crashing or hanging
  generated parser cannot take down the batch; hung units are killed at
  `--timeout` and recorded as unavailable.
- The tool only reads the grammars-v4 checkout and writes into its temp
  dirs and the `--out` location.
