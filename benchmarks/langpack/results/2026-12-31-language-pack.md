# The language pack: 733 lite languages + 556 ANTLR-port units, packed and indexed (2026-12-31)

Dated receipt for parsanol/grammars#74 (SOTA 2028 sixth edition, umbrella
parsanol/parsanol-rs#1226). The pack is the indexed distribution of this
registry: `pack/index.json` plus one packed PARG artifact (`.pargc`,
format v2 / `PARGBIN1`) per lite language and per sealed deep artifact.
The builder is `tools/pack/build_pack.py` (spec: `tools/pack/README.md`);
the runtime door is `parsanol.langs` in parsanol-python.

## Build provenance

| | |
|---|---|
| registry | parsanol/grammars @ `d3e6938257a83845873107de1cae02b7b5d94236` (later PR commits touch only `tools/pack`, `.github` and docs) |
| inputs digest | `sha256:55d7fb7d87f452013cea08069af0fcf43ddec5c4eecbce8453dc7ab4bc674555` (lite manifests + grammars + semantics, closure, ledger, artifacts, grammars) |
| compiler (lite) | parsanol CLI 1.8.41.0, `parg compile --strip-metadata` |
| packer (deep + lite) | parsanol Python runtime, engine 1.8.41, `PargArtifact.pack` (format v2) |
| host | macOS arm64, 10 CPUs, load average 430–650 during the runs (heavily shared host) |
| build time | 1274.8 s (first full build, 32 jobs, 22:26–22:48 local); 942.1 s (second build, 22:40–22:56, run concurrently with the first) |

## Counts

| metric | count |
|---|---:|
| lite languages (Semalume tokenizers) | 733 |
| ANTLR grammars-v4 units (ledger) | 556 |
| — with a sealed artifact | 552 |
| — without (`bcpl_ignore_bcpl`, `bcpl_ignore_bcpl_2` upstream-invalid, `_scripts_templates` compile failed, `csharp_v6_csharp` compile unknown) | 4 |
| hand-written deep flavors | 12 |
| deep artifacts packed (552 + 12) | 564 |
| packed artifacts total (733 + 564) | 1,297 |
| closure: deep languages | 125 (mapped to 239 units; 29 multi-unit) |
| closure: tracked gaps | 608 |
| gap languages with a hand-written flavor (primary = flavor) | 8 |
| languages whose primary is the lite tokenizer | 600 |
| deep closure languages without a packed deep artifact | 0 |

## Sizes

| | bytes | files |
|---|---:|---:|
| `pack/index.json` | 1,364,142 | 1 (838 extension keys, 92 filename literals) |
| `pack/lite/*.pargc` | 37,439,718 | 733 |
| `pack/deep/*.pargc` | 53,042,946 | 564 |
| **pack total** | **91,846,806** | **1,298** |

## Determinism

- Builder tests (`python3 -m unittest tools/pack/test_build_pack.py`):
  derivation 4/4, build integration 6/6 — including two builds over a
  synthetic registry byte-identical, and a snapshot proving the build
  writes only its output directory.
- Full-pack A/B: a second full build into `/tmp/lp-pack-b` (same registry
  inputs — `inputs_sha256` identical, `sha256:55d7fb7d…674555` — same
  compiler and engine, HEAD one docs-only commit later):
  **all 1,297 `.pargc` files byte-identical** (`diff -r` reports only
  `index.json`); the index is identical except the `provenance.repo_commit`
  field (d3e6938 vs aadfa30 — the commit recorded at build time) and its
  copies in the language records — i.e. at a fixed commit the index is a
  pure function of the inputs.
- CI (`.github/workflows/language-pack.yml`): runs the tests, builds a
  9-language subset twice and `diff -r`s the two trees, then
  `verify_pack.py` on the result. Compiler and packer versions are pinned.
- Compile spot check: `abnf.parg` compiled twice byte-identical.

## Verification

- `verify_pack.py --pack pack`: **ok** — all 1,297 artifact records name
  a file whose SHA-256 equals the index; no stray `.pargc`; counts
  733 languages / 733 lite / 564 deep / 556 units / 12 flavors.
- Source hashes: 564/564 sealed artifacts' `source_hash` equal
  `grammars/<artifact>.parg`; 733/733 compiled lite envelopes'
  `source_hash` equal `lite/grammars/<id>.parg` (the builder checks both,
  refusing to pack on a mismatch).
- Registry drift observed (pre-existing, not changed): 94 of 733
  `lite/manifests/*.json` declare a stale `artifacts.grammar.source_hash`
  (the pack records the actual source file digest it compiled; the
  733 semantics hashes all match).
- `smoke.py --pack pack`: **17/17** top languages — a valid sample parses
  and an invalid sample is rejected:

| language | primary artifact | tier |
|---|---|---|
| json | json | flavor |
| toml | toml | flavor |
| lua | lua | flavor |
| ini | ini | flavor |
| python | python_python2_7_18 | deep |
| javascript | javascript_javascript | deep |
| java | java_java | deep |
| cpp | cpp_cpp14 | deep |
| rust | rust | deep |
| ruby | ruby | deep |
| go | golang | deep |
| html | html | deep |
| xml | xml | deep |
| r | r | deep |
| abnf | abnf | deep |
| sql | sql_informix-sql | deep |
| bibtex | bibcode | deep |

(json/toml/lua/ini are the hand-written deep flavors; the rest are the
closure's highest-evidence units — e.g. python's is
`python_python2_7_18`, the only python unit that accepted upstream
examples; `python_python3` remains available via `unit=`.)

## Per-language load time through `parsanol.langs`

Method (`tools/pack/measure.py`, Python 3.10.5, engine 1.8.41, host
load 430–549 on 10 CPUs — CPU columns are comparable, wall times are
load-contaminated):

- **warm**: `parsanol.langs.open(name)` in one process with the index
  already decoded (language records cached), CPU time, min of 5 reps
  (median in parentheses);
- **cold**: a fresh Python interpreter per rep (`import parsanol` +
  `langs.open(name)`), min of 3: child CPU via rusage, and the open
  call's own CPU inside the child (index decode + SHA-256 + packed
  engine load);
- index decode (1.36 MB JSON): **6.11 ms** min / 7.58 ms median CPU.

| language | tier | primary artifact | artifact bytes | warm CPU ms (median) | cold child CPU ms | cold open CPU ms |
|---|---|---|---:|---:|---:|---:|
| json | flavor | json | 11,457 | 0.110 (0.130) | 44.5 | 10.12 |
| toml | flavor | toml | 16,516 | 0.138 (0.195) | 49.6 | 9.82 |
| lua | flavor | lua | 22,457 | 0.187 (0.235) | 49.5 | 10.24 |
| ini | flavor | ini | 6,317 | 0.102 (0.142) | 46.6 | 10.43 |
| python | deep | python_python2_7_18 | 72,981 | 0.207 (0.265) | 51.0 | 10.20 |
| javascript | deep | javascript_javascript | 112,552 | 0.313 (0.333) | 49.0 | 10.64 |
| java | deep | java_java | 146,014 | 0.287 (0.360) | 48.2 | 10.34 |
| cpp | deep | cpp_cpp14 | 168,271 | 0.380 (0.469) | 48.8 | 10.66 |
| rust | deep | rust | 186,362 | 0.429 (0.477) | 56.3 | 11.04 |
| ruby | deep | ruby | 111,179 | 0.260 (0.395) | 54.0 | 11.55 |
| go | deep | golang | 77,201 | 0.231 (0.254) | 50.1 | 11.49 |
| html | deep | html | 13,487 | 0.108 (0.133) | 54.6 | 10.59 |
| xml | deep | xml | 12,023 | 0.097 (0.120) | 51.2 | 10.03 |
| r | deep | r | 36,937 | 0.140 (0.191) | 56.5 | 10.35 |
| abnf | deep | abnf | 11,983 | 0.075 (0.121) | 55.0 | 9.84 |
| sql | deep | sql_informix-sql | 73,924 | 0.258 (0.416) | 55.5 | 12.50 |
| bibtex | deep | bibcode | 5,749 | 0.072 (0.092) | 53.1 | 10.99 |
| yaml | lite | yaml | 45,013 | 0.116 (0.120) | 54.9 | 10.37 |

(artifact bytes are the packed `.pargc` file sizes; the machine-readable
numbers are in `2026-12-31-language-pack.measure.json`.)

## Known data notes (registry limitations, not pack defects)

- **Python and SQL primaries are evidence-ranked, not dialect-latest.**
  `open("python")` selects `python_python2_7_18` — the closure's only
  python unit with accepted upstream examples (11 of 25); the Python 3
  units are not usable parsers yet (`python_python3`: 0 upstream
  examples accepted, rejects ordinary multi-statement code;
  `python_python3_14`: 0 of 20). `open("sql")` selects
  `sql_informix-sql` (20 accepted, 0 rejected) because no standard
  dialect unit is usable (`sql_postgresql` 0/20; `sql_sqlite` 13/17;
  `sql_tsql` 13/20; `sql_trino` 15/20). Both languages' other units are
  reachable with `unit=`; the lite tokenizer (`tier="lite"`) is the
  reliable highlighting artifact. This is documented in
  `tools/pack/README.md` and parsanol-py `docs/LANGPACK.md`.
- **94 of 733 `lite/manifests/*.json` declare a stale
  `artifacts.grammar.source_hash`** (pre-existing; the semantics hashes
  match for all 733). The pack records the actual source file digest
  it compiled and verifies it against the compiled envelope.
- **4 ledger units have no sealed artifact**: `bcpl_ignore_bcpl`,
  `bcpl_ignore_bcpl_2` (upstream-invalid), `_scripts_templates`
  (compile failed), `csharp_v6_csharp` (compile unknown). The other 552
  ANTLR-unit artifacts + 12 flavors are packed.

## Follow-up (not in this change)

- Publishing the generated pack as a downloadable archive (a
  GitHub-release-asset workflow, or a `parsanol-langpack` distribution
  package) is deliberately not included: the pack stays generated build
  output, built from a registry commit with a pinned compiler and packer
  and gated by CI.

## Reproduce

```sh
# full pack into the gitignored pack/ (needs the parsanol CLI and a
# packed-ABI Python parsanol runtime)
python3 tools/pack/build_pack.py --jobs 32
python3 tools/pack/verify_pack.py --pack pack
python3 tools/pack/smoke.py --pack pack
python3 tools/pack/measure.py --pack pack --json   # needs parsanol.langs
```
