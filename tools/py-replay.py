#!/usr/bin/env python3
"""The registry's Python replay gate: every artifact's embedded suite runs
green on the Python runtime, every corpus accept case parses (reject cases
refuse), and every digest a corpus case carries is reproduced byte for byte
— the canonical sha256 of the parse tree and of the entry's bound output
(grammars#6 acceptance item (e): the 4-runtime replay is byte-identical, not
acceptance-identical). Generic by construction."""
import json
import sys
from pathlib import Path

from parsanol import PargArtifact, ParseFailed, apply_bindings, canonical_sha256

root = Path(__file__).resolve().parent.parent
artifacts_dir = root / "artifacts"
corpora_dir = root / "corpora"

artifacts = sorted(p for p in artifacts_dir.iterdir() if p.suffix == ".json")
if not artifacts:
    sys.exit("no artifacts found")

embedded = 0
cases = 0
tree_digests = 0
bound_digests = 0


def digest(value):
    return "sha256:" + canonical_sha256(value)


for artifact_path in artifacts:
    flavor = artifact_path.stem
    artifact = PargArtifact.from_path(artifact_path)
    entry = artifact.default_entry
    if entry is None:
        sys.exit(f"{artifact_path.name}: no entry")

    run = artifact.run_tests(entry)
    if not run.ok:
        print(f"[replay] {flavor}: embedded suite failures:", file=sys.stderr)
        for failure in run.failures:
            print(f"  {failure}", file=sys.stderr)
        sys.exit(1)
    embedded += run.total

    corpus_path = corpora_dir / flavor / "corpus.json"
    if not corpus_path.is_file():
        print(f"[replay] {flavor}: no corpus, skipped")
        continue
    cases_doc = json.loads(corpus_path.read_text(encoding="utf-8"))
    for case in cases_doc.get("cases", []):
        try:
            tree = artifact.parse(case["input"], entry)
            outcome = True
        except ParseFailed:
            tree = None
            outcome = False
        wants = case["kind"] == "accept"
        if outcome != wants:
            sys.exit(
                f"{corpus_path}: {case['input']!r} parsed={outcome} "
                f"but the case is {case['kind']}"
            )
        cases += 1
        want_tree = case.get("tree_hash")
        if want_tree is None:
            continue
        if tree is None:
            sys.exit(f"{corpus_path}: {case['input']!r} carries a digest "
                     f"but did not parse")
        got = digest(tree)
        if got != want_tree:
            sys.exit(f"{corpus_path}: {case['input']!r} parse tree digest "
                     f"{got} != the recorded {want_tree}")
        tree_digests += 1
        want_bound = case.get("bound_hash")
        if want_bound is not None:
            got_bound = digest(apply_bindings(artifact, entry, tree))
            if got_bound != want_bound:
                sys.exit(f"{corpus_path}: {case['input']!r} bound output "
                         f"digest {got_bound} != the recorded {want_bound}")
            bound_digests += 1
    print(f"[replay] {flavor}: corpus replayed through python")

print(
    f"[replay] {len(artifacts)} artifacts, {embedded} embedded tests, "
    f"{cases} corpus cases, {tree_digests} tree digests, "
    f"{bound_digests} bound digests — green"
)
