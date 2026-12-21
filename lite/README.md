# Semalume lite grammar tier

The **lite** tier is the complete tokenizer grammar set contributed from
[`semalume/grammars`](https://github.com/semalume/grammars): one PARG
edition-2 grammar per supported language, its appearance bindings, its
provenance manifest and its external test suite.

These grammars are the reference tokenization layer and coverage map for
the **deep grammar program** tracked in
[issue #6](https://github.com/parsanol/grammars/issues/6). A deep PARG
grammar exposes a full-fidelity CST; appearance bindings select CST nodes to
roles; the lite tokenizer is the filtered projection of the same pair.

## Layout

- `lite/grammars/<id>.parg` — PARG edition-2 tokenizer grammar, including
  its embedded `test main { ... }` test section.
- `lite/semantics/<id>.smls` — Semalume appearance bindings (SMLS semantics DSL:
  capture/path selectors → semantic roles, plus `embed` for embedded
  languages and `delegate` / `literate` composition for Pygments
  DelegatingLexer / LiterateLexer wrappers).
- `lite/manifests/<id>.json` — provenance (Rouge 5.1.0, Pygments 2.20.0,
  and other upstream sources), aliases, filenames, service model.
- `lite/suites/<id>/corpus.pgtest` — external PARG test suite
  (accept/reject cases generated from the Semalume golden corpora).

## Gate

The tier is validated with **parsanol 1.8.17.0** — the release that carries
the state-machine syntax and `StateSchema` validation the sources are
written against (see `.github/workflows/lite-conformance.yml`):

```sh
parsanol parg test lite/grammars/<id>.parg --suite lite/suites/<id>
```

Both the grammar's embedded test section and its external suite must pass.

Known deviation: `cadl.parg` uses `1*( word )` where the Semalume source has
`1*100( word )`. Parsanol's native stored-grammar lane currently hangs in
`json_handle` when a bounded repetition is referenced inside an unbounded
repetition ([parsanol-ruby#668](https://github.com/parsanol/parsanol-ruby/issues/668));
the relaxation only affects identifiers longer than 100 characters.

## Provenance

Every language's upstream source, version, license and porting notes are in
`lite/manifests/<id>.json` (`provenance`). Pygments-derived ports use the
BSD-2-Clause notice; Rouge-derived ports carry the MIT notice. The full
conversion and conformance tooling lives in `semalume/grammars`.
