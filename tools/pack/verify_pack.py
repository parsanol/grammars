#!/usr/bin/env python3
"""Verify a built language pack against its index.

Checks:

  * every artifact record in the index (language primaries, lite and
    flavor records, closure deep entries, unit artifacts, flavors)
    names a file that exists and whose SHA-256 equals the record's
    ``sha256``;
  * no ``.pargc`` file in the pack is unreferenced;
  * the index counts match the files on disk and the record lists;
  * the index's own required provenance fields are present.

Usage:
  python3 tools/pack/verify_pack.py [--pack pack]

Exit status 0 when the pack is consistent; prints every problem and
exits 1 otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def verify(pack: Path) -> list:
    problems = []
    index_path = pack if pack.is_file() else pack / "index.json"
    root = index_path.parent
    index = json.loads(index_path.read_text(encoding="utf-8"))

    if index.get("kind") != "parsanol.language-pack":
        problems.append(f"index kind is {index.get('kind')!r}")
    provenance = index.get("provenance") or {}
    for field in ("repo", "repo_commit", "inputs_sha256", "compiler", "packer"):
        if field not in provenance:
            problems.append(f"provenance.{field} is missing")

    records = []

    def add(label, record):
        if isinstance(record, dict) and record.get("path"):
            records.append((label, record))

    for lang in index.get("languages") or []:
        add(f"{lang['id']}:primary", lang.get("primary"))
        add(f"{lang['id']}:lite", lang.get("lite"))
        add(f"{lang['id']}:flavor", lang.get("flavor"))
        for entry in lang.get("deep") or []:
            add(f"{lang['id']}:{entry.get('unit')}", entry)
    for unit in index.get("units") or []:
        if unit.get("path"):
            add(f"unit:{unit['id']}", unit)
    for flavor in index.get("flavors") or []:
        add(f"flavor:{flavor.get('artifact')}", flavor)

    referenced = set()
    for label, record in records:
        rel = record["path"]
        if rel in referenced:
            continue
        referenced.add(rel)
        path = root / rel
        if not path.is_file():
            problems.append(f"{label}: {rel} is missing")
            continue
        wanted = record.get("sha256")
        if not wanted:
            problems.append(f"{label}: {rel} has no sha256 in the index")
        elif wanted != sha256_file(path):
            problems.append(f"{label}: {rel} sha256 differs from the index")

    on_disk = {p.relative_to(root).as_posix() for p in root.rglob("*.pargc")}
    for stray in sorted(on_disk - referenced):
        problems.append(f"stray artifact not referenced by the index: {stray}")
    for missing in sorted(referenced - on_disk):
        problems.append(f"index references an absent artifact: {missing}")

    counts = index.get("counts") or {}
    lite_files = len(list((root / "lite").glob("*.pargc"))) if (root / "lite").is_dir() else 0
    deep_files = len(list((root / "deep").glob("*.pargc"))) if (root / "deep").is_dir() else 0
    expected = {
        "languages": len(index.get("languages") or []),
        "lite_artifacts": lite_files,
        "deep_artifacts": deep_files,
        "antlr_units": len(index.get("units") or []),
        "flavor_artifacts": len(index.get("flavors") or []),
    }
    for key, actual in expected.items():
        if counts.get(key) != actual:
            problems.append(f"counts.{key} is {counts.get(key)} but the pack has {actual}")

    return problems


def main(argv=None) -> int:
    here = Path(__file__).resolve()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pack", default=str(here.parents[2] / "pack"),
                        help="pack directory (or its index.json)")
    args = parser.parse_args(argv)
    pack = Path(args.pack).resolve()
    problems = verify(pack)
    root = pack if pack.is_dir() else pack.parent
    index = json.loads((pack if pack.is_file() else pack / "index.json").read_text(encoding="utf-8"))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(f"ok {index['counts']} in {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
