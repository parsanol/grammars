#!/usr/bin/env python3
"""Smoke-test a built language pack over the top languages.

For every language below, load its PRIMARY artifact from the pack (the
same record ``open(name)`` resolves: the tool reads ``index.json``,
verifies the packed file's SHA-256 against the index, and loads the
bytes with the Python runtime), then check that a valid sample parses
and an invalid sample is rejected.

Usage:
  python3 tools/pack/smoke.py [--pack pack] [--json]

Exit status 0 when every language passes.  Requires the Python
``parsanol`` runtime (with the packed artifact ABI).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

# (language, valid sample, invalid sample).  Samples were verified
# against the primary artifact of the 2026-12-31 pack: json/toml/lua/
# ini are the hand-written deep flavors; the rest are the closure's
# highest-evidence deep units (python -> python_python2_7_18, sql ->
# sql_informix-sql, ...).
TOP = [
    ("json", '{"a": [1, 2]}\n', '{'),
    ("toml", 'a = 1\n[b]\nc = "x"\n', 'a = '),
    ("lua", 'local x = 1\nprint(x)\n', '$$$'),
    ("ini", "[section]\nkey=value\n", "[section"),
    ("python", 'x = 1\nprint(x)\n', '$$$'),
    ("javascript", 'function f(x) { return x; }\n', 'function {'),
    ("java", 'class A { int f() { return 1; } }\n', '$$$'),
    ("cpp", 'int main() { return 0; }\n', '$$$'),
    ("rust", 'fn main() { println!("hi"); }\n', '$$$'),
    ("ruby", "def f(x)\n  x + 1\nend\n", '$$$'),
    ("go", "package main\nfunc main() {}\n", '$$$'),
    ("html", "<html><body>hi</body></html>\n", "<html"),
    ("xml", '<?xml version="1.0"?>\n<a/>\n', '<<<'),
    ("r", "x <- 1\nprint(x)\n", '$$$'),
    ("abnf", "rule = ALPHA\n", '$$$'),
    ("sql", "COMMIT;\n", '$$$'),
    ("bibtex", "1974AJ.....79..819H\n", '$$$'),
]


def main(argv=None) -> int:
    here = Path(__file__).resolve()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pack", default=str(here.parents[2] / "pack"),
                        help="pack directory (or its index.json)")
    parser.add_argument("--json", action="store_true",
                        help="print the results as a JSON report")
    args = parser.parse_args(argv)

    try:
        from parsanol import PargArtifact
        from parsanol.artifact import ParseFailed
    except ImportError as exc:
        print(f"the Python parsanol runtime is required: {exc}", file=sys.stderr)
        return 2

    pack = Path(args.pack).resolve()
    index_path = pack if pack.is_file() else pack / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    root = index_path.parent
    by_id = {lang["id"]: lang for lang in index["languages"]}

    rows = []
    failed = 0
    for language, valid, invalid in TOP:
        entry = by_id.get(language)
        if entry is None:
            rows.append({"language": language, "ok": False, "error": "not in pack"})
            failed += 1
            continue
        primary = entry["primary"]
        path = root / primary["path"]
        data = path.read_bytes()
        actual = "sha256:" + hashlib.sha256(data).hexdigest()
        if actual != primary["sha256"]:
            rows.append({"language": language, "ok": False,
                         "error": f"checksum mismatch on {primary['path']}"})
            failed += 1
            continue
        artifact = PargArtifact.from_bytes(data)
        valid_ok = False
        invalid_rejected = False
        detail = None
        try:
            artifact.parse(valid)
            valid_ok = True
        except Exception as exc:
            detail = f"valid sample rejected: {type(exc).__name__}: {exc}"
        if valid_ok:
            try:
                artifact.parse(invalid)
                detail = "invalid sample accepted"
            except ParseFailed:
                invalid_rejected = True
            except Exception as exc:
                detail = f"invalid sample raised {type(exc).__name__}: {exc}"
        ok = valid_ok and invalid_rejected
        if not ok:
            failed += 1
        rows.append({
            "language": language,
            "ok": ok,
            "artifact": primary["artifact"],
            "tier": primary["tier"],
            "path": primary["path"],
            "valid_parsed": valid_ok,
            "invalid_rejected": invalid_rejected,
            **({"error": detail} if detail else {}),
        })

    if args.json:
        print(json.dumps({"pack": str(root), "rows": rows, "failed": failed},
                         indent=1, sort_keys=True))
    else:
        for row in rows:
            status = "ok  " if row["ok"] else "FAIL"
            print(f"{status} {row['language']:12s} {row.get('artifact', '-'):24s} "
                  f"{row.get('tier', '-'):6s} {row.get('error', '')}")
        print(f"{len(rows) - failed}/{len(rows)} top languages: valid parses, invalid rejects")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
