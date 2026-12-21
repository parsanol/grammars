#!/usr/bin/env python3
"""Compute the deep-grammar closure over the Semalume lite language tier.

Every registered Semalume language (the 732 manifests under
`lite/manifests/`) must have at least one deep PARG grammar in
`grammars/` (matched through the per-unit `semalume_language` field in
`coverage/ledger.json`) or be recorded as an explicit tracked gap.

Writes:

  coverage/closure.json   per-language closure record + totals
  coverage/closure.md     human-readable summary

Usage:
  python3 tools/antlr/closure.py [--ledger coverage/ledger.json] \
      [--lite-dir lite] [--out-dir coverage]
"""

import argparse
import glob
import hashlib
import json
import os
from datetime import datetime, timezone


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

GAP_REASON = (
    "no ANTLR grammars-v4 unit in coverage/ledger.json matches this "
    "Semalume language id — tracked gap (hand-written deep grammar or "
    "grammars-v4 port needed)"
)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_lite_languages(lite_dir):
    """Return {language id: manifest} for every lite/manifests/*.json."""
    manifests = {}
    for path in sorted(glob.glob(os.path.join(lite_dir, "manifests",
                                              "*.json"))):
        lang_id = os.path.basename(path)[:-len(".json")]
        with open(path, "r", encoding="utf-8") as fh:
            manifests[lang_id] = json.load(fh)
    return manifests


def build_closure(ledger, lite_languages, ledger_path):
    by_language = {}
    for unit in ledger.get("units", []):
        lang = unit.get("semalume_language")
        if not lang:
            continue
        by_language.setdefault(lang, []).append(unit["id"])

    languages = []
    duplicates = []
    for lang_id in sorted(lite_languages):
        units = sorted(by_language.get(lang_id, []))
        entry = {
            "id": lang_id,
            "status": "deep" if units else "gap",
            "deep_grammar": units,
            "duplicate": len(units) > 1,
        }
        if not units:
            entry["reason"] = GAP_REASON
        if len(units) > 1:
            duplicates.append({
                "language": lang_id,
                "units": units,
                "count": len(units),
            })
        languages.append(entry)

    unknown = sorted(set(by_language) - set(lite_languages))
    if unknown:
        raise ValueError(
            "ledger semalume_language values absent from lite/manifests: %s"
            % ", ".join(unknown))

    totals = {
        "languages": len(languages),
        "deep": sum(1 for e in languages if e["status"] == "deep"),
        "gap": sum(1 for e in languages if e["status"] == "gap"),
        "multi_unit_languages": len(duplicates),
        "deep_units": sum(len(e["deep_grammar"]) for e in languages),
    }

    upstream = ledger.get("upstream", {})
    return {
        "generated_at": datetime.now(timezone.utc).replace(
            microsecond=0).isoformat(),
        "inputs": {
            "ledger": "coverage/ledger.json",
            "ledger_generated_at": ledger.get("generated_at"),
            "ledger_sha256": sha256_file(ledger_path),
            "upstream": {
                "repo": upstream.get("repo"),
                "commit": upstream.get("commit"),
                "commit_date": upstream.get("commit_date"),
            },
            "lite_manifests": len(lite_languages),
        },
        "totals": totals,
        "languages": languages,
        "duplicates": duplicates,
    }


def render_markdown(closure):
    totals = closure["totals"]
    inputs = closure["inputs"]
    up = inputs["upstream"]
    lines = []
    lines.append("# Semalume lite tier deep-grammar closure")
    lines.append("")
    lines.append("- Generated: %s" % closure["generated_at"])
    lines.append("- Ledger: `%s` (generated %s, sha256 `%s`)" % (
        inputs["ledger"], inputs["ledger_generated_at"],
        inputs["ledger_sha256"]))
    lines.append("- Upstream: %s @ `%s` (%s)" % (
        up["repo"], up["commit"], up["commit_date"]))
    lines.append("- Lite tier languages: %d (`lite/manifests/*.json`)" % (
        inputs["lite_manifests"]))
    lines.append("")

    lines.append("## Totals")
    lines.append("")
    lines.append("| metric | count |")
    lines.append("|---|---:|")
    lines.append("| languages | %d |" % totals["languages"])
    lines.append("| deep (>= 1 deep PARG grammar) | %d |" % totals["deep"])
    lines.append("| gap (tracked, no deep grammar) | %d |" % totals["gap"])
    lines.append("| languages with >1 unit (duplicate) | %d |" % totals[
        "multi_unit_languages"])
    lines.append("| units matched to deep grammars | %d |" % totals[
        "deep_units"])
    lines.append("")

    lines.append("## Deep grammars per language")
    lines.append("")
    lines.append("| semalume language | deep units |")
    lines.append("|---|---:|")
    for entry in closure["languages"]:
        if entry["status"] != "deep":
            continue
        lines.append("| %s | %d |" % (entry["id"],
                                      len(entry["deep_grammar"])))
    lines.append("")

    lines.append("## Duplicates (more than one unit per language — tracked, "
                 "not errors)")
    lines.append("")
    lines.append("| semalume language | units |")
    lines.append("|---|---:|")
    for dup in closure["duplicates"]:
        lines.append("| %s | %d |" % (dup["language"], dup["count"]))
    lines.append("")

    lines.append("## Tracked gaps")
    lines.append("")
    lines.append("Each gap language has no unit in `coverage/ledger.json` "
                 "whose `semalume_language` matches it. The explicit tracked "
                 "gap reason recorded in `closure.json` is:")
    lines.append("")
    lines.append("> %s" % GAP_REASON)
    lines.append("")
    gaps = [e["id"] for e in closure["languages"]
            if e["status"] == "gap"]
    lines.append("Gap languages (%d):" % len(gaps))
    lines.append("")
    line = ""
    for lang_id in gaps:
        item = lang_id if not line else ", " + lang_id
        if len(line) + len(item) > 78:
            lines.append(line)
            line = "  " + lang_id
        else:
            line = (line + item) if line else "  " + lang_id
    if line:
        lines.append(line)
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", default=os.path.join(ROOT, "coverage",
                                                     "ledger.json"))
    ap.add_argument("--lite-dir", default=os.path.join(ROOT, "lite"))
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "coverage"))
    args = ap.parse_args()

    with open(args.ledger, "r", encoding="utf-8") as fh:
        ledger = json.load(fh)
    lite_languages = load_lite_languages(args.lite_dir)
    if not lite_languages:
        raise SystemExit("no lite manifests found under %s/manifests"
                         % args.lite_dir)

    closure = build_closure(ledger, lite_languages, args.ledger)

    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "closure.json"), "w",
              encoding="utf-8") as fh:
        json.dump(closure, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(args.out_dir, "closure.md"), "w",
              encoding="utf-8") as fh:
        fh.write(render_markdown(closure) + "\n")

    totals = closure["totals"]
    print("languages:", totals["languages"])
    print("deep:", totals["deep"])
    print("gap:", totals["gap"])
    print("multi-unit languages:", totals["multi_unit_languages"])
    print("deep units:", totals["deep_units"])
    print("wrote:", args.out_dir)


if __name__ == "__main__":
    main()
