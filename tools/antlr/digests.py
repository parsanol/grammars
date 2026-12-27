#!/usr/bin/env python3
"""Record and verify the byte-identical replay digests of a frozen corpus.

A corpus case used to carry only `input` + `kind`, so the four replay gates
(tools/rust-replay, tools/py-replay.py, tools/ts-replay.mjs and the Ruby
`parg test` lane) could compare accept/reject outcomes only.  This module
gives every accept case the two digests the native engine computes:

  tree_hash    canonical (RFC 8785) sha256 of the entry's parse tree
               (the engine's `parse_shape` wire)
  bound_hash   canonical sha256 of the entry's bound output (the map
               `apply_bindings` produces -- the layer every consumer of the
               artifact reads; `{}` for an artifact without bindings)

`bound_hash` is the name the five hand-baked canonical-flavor corpora
(csv, ini, json, lua, toml) already use; the tree digest is `tree_hash`,
the same digest of the same tree their full `parsanol_tree` record holds.

The reference producer is the NATIVE ENGINE (rust), and the three engine
runtimes reproduce it byte for byte: rust (`tools/rust-replay`), python
(`tools/py-replay.py`) and wasm/TS (`tools/ts-replay.mjs`) all parse
through the same engine and canonicalize with the same engine-side
canonicalizer, so a digest recorded once is a cross-runtime identity.

The Ruby runtime is NOT a digest producer: `Parsanol::PARG::Artifact#parse`
returns a different tree serialization on some grammars (measured: 562 of
the 1799 accept-case digests differ, both its native and reference lanes,
gems 1.8.18.3 and 1.8.25.0) -- e.g. abnf `AnBn = "a" [AnBn] "b"` yields a
two-element tree where the engine's shape wire has eight captures.  The
Ruby lane therefore stays on the acceptance-level replay (`parg test`), and
the digest gate is the three engine runtimes.

Two producers are supported:

  --engine-digests FILE   merge the sidecar written by
                          `cargo run --release -- --digests FILE` in
                          tools/rust-replay (the pinned Rust engine)
  (default)               compute in this process through the Python
                          runtime's PargArtifact (`parsanol` must expose
                          `canonical_sha256`, i.e. >= 1.8.1)

Usage:
  python3 tools/antlr/digests.py --corpora corpora --artifacts artifacts \\
      [--only id1,id2] [--verify] [--engine-digests /tmp/digests.json]
"""

import argparse
import concurrent.futures
import json
import os
import sys

# Bump when the digest definition changes (a different value tree, a
# different canonicalization).  corpora/*/corpus.json record it so a gate
# can tell "no digests" from "digests of an older definition".
DIGEST_VERSION = 1

# The corpora are frozen in more than one JSON style (build_corpora's
# indent=1, the hand-baked canonical flavors' indent=2 and their compact
# one-line form).  A digest bake must not reformat a frozen file: the style
# is detected from the committed bytes and reused.
_STYLES = tuple(
    (indent, ascii_only, newline)
    for indent in (1, 2, 4, None)
    for ascii_only in (True, False)
    for newline in ("", "\n")
)


def _dumps(doc, indent, ascii_only, newline):
    return json.dumps(doc, indent=indent, ensure_ascii=ascii_only) + newline


def detect_style(path, doc):
    """Return (indent, ascii_only, newline) reproducing `path`'s bytes."""
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return (1, True, "")
    for style in _STYLES:
        if _dumps(doc, *style) == text:
            return style
    return (1, True, "")


def _digest(value):
    from parsanol import canonical_sha256
    return "sha256:" + canonical_sha256(value)


def engine_digests(artifact_path, entry, inputs):
    """Digests of `inputs` through the Python runtime (same engine)."""
    from parsanol import PargArtifact, ParseFailed, apply_bindings
    artifact = PargArtifact.from_path(artifact_path)
    out = []
    for text in inputs:
        try:
            tree = artifact.parse(text, entry)
        except ParseFailed:
            out.append({"status": "reject"})
            continue
        out.append({
            "tree": _digest(tree),
            "bound": _digest(apply_bindings(artifact, entry, tree)),
        })
    return out


def attach(cases, records):
    """Write the digests of `records` into the accept cases, in order."""
    it = iter(records)
    attached = 0
    for case in cases:
        if case.get("kind") != "accept":
            continue
        rec = next(it, None)
        if not rec or "tree" not in rec:
            continue
        if "sha256:" not in rec["tree"]:
            rec = {"tree": "sha256:" + rec["tree"],
                   "bound": "sha256:" + rec["bound"]}
        case["tree_hash"] = rec["tree"]
        case["bound_hash"] = rec["bound"]
        attached += 1
    return attached


def _records_for(corpus_path, artifact_path, corpus, engine_sidecar):
    accepts = [c for c in (corpus.get("cases") or [])
               if c.get("kind") == "accept"]
    if not accepts:
        return []
    if engine_sidecar is not None:
        flavor = corpus.get("grammar")
        recs = engine_sidecar.get(flavor)
        if recs is None:
            raise KeyError("engine digest sidecar has no entry for %s" % flavor)
        if len(recs) != len(accepts):
            raise ValueError(
                "%s: sidecar has %d records for %d accept cases"
                % (flavor, len(recs), len(accepts)))
        return recs
    return engine_digests(artifact_path, corpus.get("entry") or "main",
                          [c["input"] for c in accepts])


def bake_corpus(corpus_path, artifact_path, engine_sidecar=None):
    """Add the digests to one corpus file.  Returns (cases, digested)."""
    with open(corpus_path, encoding="utf-8") as fh:
        corpus = json.load(fh)
    style = detect_style(corpus_path, corpus)
    cases = corpus.get("cases") or []
    records = _records_for(corpus_path, artifact_path, corpus, engine_sidecar)
    attached = attach(cases, records)
    corpus["digest_version"] = DIGEST_VERSION
    with open(corpus_path, "w", encoding="utf-8") as fh:
        fh.write(_dumps(corpus, *style))
    return len(cases), attached


def verify_corpus(corpus_path, artifact_path, engine_sidecar=None):
    """Check the recorded digests against a fresh engine parse."""
    with open(corpus_path, encoding="utf-8") as fh:
        corpus = json.load(fh)
    cases = corpus.get("cases") or []
    if not any("tree_hash" in c or "bound_hash" in c for c in cases):
        return "no digests recorded"
    records = _records_for(corpus_path, artifact_path, corpus, engine_sidecar)
    checked = 0
    bad = []
    it = iter(records)
    for case in cases:
        if case.get("kind") != "accept":
            continue
        rec = next(it, None) or {}
        for field, key in (("tree_hash", "tree"), ("bound_hash", "bound")):
            want = case.get(field)
            if want is None or rec.get(key) is None:
                continue
            checked += 1
            got = rec[key]
            if "sha256:" not in got:
                got = "sha256:" + got
            if got != want:
                bad.append("%s: %s %s != recorded %s" % (
                    corpus_path, field, got, want))
    if bad:
        raise RuntimeError("; ".join(bad[:4]))
    return "%d digests green" % checked


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpora", default="corpora")
    ap.add_argument("--artifacts", default="artifacts")
    ap.add_argument("--only", default=None, help="comma-separated ids")
    ap.add_argument("--engine-digests", default=None,
                    help="sidecar JSON from tools/rust-replay --digests")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--verify", action="store_true",
                    help="verify the recorded digests instead of baking "
                         "them (exit non-zero on any divergence)")
    args = ap.parse_args()

    sidecar = None
    if args.engine_digests:
        with open(args.engine_digests, encoding="utf-8") as fh:
            sidecar = json.load(fh)

    corpora = []
    for name in sorted(os.listdir(args.corpora)):
        path = os.path.join(args.corpora, name, "corpus.json")
        if os.path.isfile(path):
            corpora.append((name, path))
    if args.only:
        want = set(args.only.split(","))
        corpora = [c for c in corpora if c[0] in want]

    def work(item):
        name, path = item
        artifact = os.path.join(args.artifacts, name + ".json")
        if not os.path.isfile(artifact):
            return name, "no artifact"
        try:
            if args.verify:
                return name, verify_corpus(path, artifact, sidecar)
            total, digested = bake_corpus(path, artifact, sidecar)
            return name, "%d cases, %d digested" % (total, digested)
        except Exception as exc:  # noqa: BLE001
            return name, "error: %s" % exc

    failed = 0
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.workers) as pool:
        for name, note in pool.map(work, corpora):
            print("%-44s %s" % (name, note), flush=True)
            if note.startswith("error"):
                failed += 1
    if failed:
        raise SystemExit("%d corpus digest failure(s)" % failed)


if __name__ == "__main__":
    sys.exit(main())
