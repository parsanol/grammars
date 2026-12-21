#!/usr/bin/env python3
"""The registry's Python replay gate: every artifact's embedded suite runs
green on the Python runtime, and every corpus accept case parses (reject
cases refuse). Generic by construction."""
import json
import sys
from pathlib import Path

from parsanol import PargArtifact, ParseFailed

root = Path(__file__).resolve().parent.parent
artifacts_dir = root / "artifacts"
corpora_dir = root / "corpora"

artifacts = sorted(p for p in artifacts_dir.iterdir() if p.suffix == ".json")
if not artifacts:
    sys.exit("no artifacts found")

embedded = 0
cases = 0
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
            artifact.parse(case["input"], entry)
            outcome = True
        except ParseFailed:
            outcome = False
        wants = case["kind"] == "accept"
        if outcome != wants:
            sys.exit(
                f"{corpus_path}: {case['input']!r} parsed={outcome} "
                f"but the case is {case['kind']}"
            )
        cases += 1
    print(f"[replay] {flavor}: corpus replayed through python")

print(
    f"[replay] {len(artifacts)} artifacts, {embedded} embedded tests, "
    f"{cases} corpus cases — green"
)
