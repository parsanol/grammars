#!/usr/bin/env python3
"""Build the converter diagnostics report: what the ANTLR -> PARG port
drops, simulates or approximates, per unit.

The converter (`tools/antlr/antlr_to_parg.py`) records every unsupported
construct it meets in the per-unit report (`counts` + `warnings`), but that
report is a scratch file: the diagnosis existed only for the units the
ledger flags as fidelity gaps.  This module persists it under `coverage/`
so acceptance item (b) of parsanol/grammars#6 — "the converter handles the
in-scope ANTLR4 constructs and *diagnoses* unsupported predicates/actions"
— is auditable for every unit, including the ones that parse fine.

Writes:

  coverage/ANTLR-DIAGNOSTICS.json  per-unit counts + warning kinds + the
                                   converter's own warning messages
  coverage/ANTLR-DIAGNOSTICS.md    the human-readable summary

`tools/antlr/ledger.py` calls `write_diagnostics` after it writes the
ledger, so one pipeline run regenerates every coverage file.  Standalone:

  python3 tools/antlr/diagnostics.py --report /tmp/report.json \
      [--out-dir coverage]
"""

import argparse
import json
import os
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# The report's `counts` keys, with the diagnosis vocabulary: what the
# converter did with the construct and where the fidelity cost shows up.
COUNTERS = (
    ("predicates_dropped", "semantic predicates dropped",
     "ANTLR `{ ... }?` / `{ ... }` action predicates are not translated: "
     "the grammar accepts everything the predicate would have accepted "
     "(and, for a `{...}?` gated alternative, everything it would have "
     "rejected).  PARG has no semantic predicate; a port that needs one is "
     "an engine requirement, not a converter bug."),
    ("actions_dropped", "embedded actions dropped",
     "`{ ... }` blocks are removed from the rule body.  They never affect "
     "the accepted language, only the ANTLR-side tree/listener output."),
    ("modes", "lexer modes not simulated",
     "a `mode ...;` block the converter cannot lower into the PARG state "
     "slot (a `popMode` with several push parents, or `-> more`): its "
     "rules stay unused outside the default mode, so input that needs the "
     "mode rejects.  An engine mode stack + `more` buffer is required."),
    ("modes_simulated", "lexer modes lowered into the state slot",
     "the mode machine WAS lowered (`state <slot>: string` + "
     "`switch <slot> { ... }` dispatchers), so the mode declarations are "
     "not a dropped feature — recorded because the lowering is a "
     "simulation whose soundness preconditions the converter checked."),
    ("unsupported_commands", "lexer commands not simulated",
     "`pushMode`/`popMode`/`mode`/`type`/`channel` commands the converter "
     "could not lower (a command on a rule the state-slot plan does not "
     "reach, or a mode machine that needs a stack)."),
    ("token_sets", "token-level `~` sets approximated",
     "`~( A | B )` on a token reference is lowered to a negative "
     "lookahead on every excluded element before any character.  The "
     "approximation is exact for the character-level complement but not "
     "for token boundaries (a longer token starting with an excluded "
     "prefix)."),
    ("rule_args", "rule arguments / return values dropped",
     "`rule[args]` / `returns [ ... ]`: the arguments and the actions that "
     "read them are removed."),
    ("labels_dropped", "element and alternative labels dropped",
     "`x=rule` element labels and `#Alt` alternative labels are not tree "
     "nodes in the PARG port (the capture profile names tokens instead)."),
    ("charset_properties", "charset properties PARG cannot name",
     "`\\p{...}` properties with no PARG equivalent; baked as exact "
     "code-point range tables where the Unicode data is available, "
     "otherwise reported."),
    ("element_options", "element options dropped",
     "ANTLR `{ ... }` element options on a token reference."),
)

# The report's warning `kind`s.
WARNING_KINDS = (
    ("predicate", "semantic predicate dropped"),
    ("action", "embedded action dropped"),
    ("mode", "lexer mode not simulated"),
    ("command", "lexer command not simulated"),
    ("token-set", "token-level `~` set approximated"),
    ("rule-arg", "rule argument dropped"),
    ("trivia", "trivia/skip precedence note"),
    ("rename", "rule renamed for PARG"),
)

# Kinds that mean "the port does not do what upstream ANTLR does here".
UNSUPPORTED_KINDS = ("predicate", "action", "mode", "command", "token-set",
                     "rule-arg")


def _counter_total(reports, key):
    return sum((r.get("counts") or {}).get(key, 0) for r in reports.values())


def build_diagnostics(reports, unit_ids=None, upstream=None):
    """Return the diagnostics document for the given per-unit reports."""
    ids = sorted(reports) if unit_ids is None else [
        i for i in sorted(unit_ids) if i in reports]
    selected = {i: reports[i] for i in ids}
    counters = {}
    for key, _label, _doc in COUNTERS:
        counters[key] = _counter_total(selected, key)
    kinds = {}
    unsupported = {}
    units = {}
    for uid in ids:
        rep = reports[uid] or {}
        counts = rep.get("counts") or {}
        wk = rep.get("warning_kinds")
        if wk is None:
            # older converter report: derive the per-kind counts from the
            # (possibly truncated) message list
            wk = {}
            for w in rep.get("warnings") or []:
                wk[w.get("kind", "?")] = wk.get(w.get("kind", "?"), 0) + 1
        for kind, n in wk.items():
            kinds[kind] = kinds.get(kind, 0) + n
            if kind in UNSUPPORTED_KINDS:
                unsupported[kind] = unsupported.get(kind, 0) + n
        units[uid] = {
            "dir": rep.get("dir"),
            "kind": rep.get("kind"),
            "entry": rep.get("entry"),
            "parser_rules": rep.get("parser_rules"),
            "lexer_rules": rep.get("lexer_rules"),
            "capture_profile": rep.get("captures"),
            "counts": counts,
            "warning_kinds": wk,
            "warning_count": rep.get("warning_count",
                                     sum(wk.values())),
            "warnings": rep.get("warnings") or [],
        }
    dropped_units = sorted(
        u for u in units
        if any(units[u]["counts"].get(k) for k, _l, _d in COUNTERS
               if k != "modes_simulated")
        or any(k in UNSUPPORTED_KINDS for k in units[u]["warning_kinds"]))
    return {
        "generated_at": datetime.now(timezone.utc).replace(
            microsecond=0).isoformat(),
        "converter": "tools/antlr/antlr_to_parg.py",
        "upstream": upstream,
        "totals": {
            "units": len(units),
            "units_with_a_dropped_or_simulated_feature": len(dropped_units),
            "counters": counters,
            "warning_kinds": dict(sorted(kinds.items(),
                                         key=lambda kv: (-kv[1], kv[0]))),
            "unsupported_constructs": dict(
                sorted(unsupported.items(), key=lambda kv: (-kv[1], kv[0]))),
        },
        "vocabulary": {
            "counters": {key: {"label": label, "meaning": doc}
                         for key, label, doc in COUNTERS},
            "warning_kinds": {kind: label for kind, label in WARNING_KINDS},
        },
        "units": units,
    }


def render_markdown(diag):
    totals = diag["totals"]
    vocab = diag["vocabulary"]
    lines = []
    lines.append("# ANTLR -> PARG converter diagnostics")
    lines.append("")
    lines.append("- Generated: %s" % diag["generated_at"])
    up = diag.get("upstream") or {}
    if up:
        lines.append("- Upstream: %s @ `%s` (%s)"
                     % (up.get("repo"), up.get("commit"),
                        up.get("commit_date")))
    lines.append("- Converter: `%s`" % diag["converter"])
    lines.append("- Per-unit detail: `coverage/ANTLR-DIAGNOSTICS.json` "
                 "(same `units` map as this file's tables)")
    lines.append("")
    lines.append("What the port does with every ANTLR4 construct it cannot "
                 "translate.  Nothing here is silent: the converter counts "
                 "each occurrence and records a warning per site.")
    lines.append("")
    lines.append("## Counters (all units)")
    lines.append("")
    lines.append("| counter | label | occurrences |")
    lines.append("|---|---|---:|")
    for key, label, _doc in COUNTERS:
        n = totals["counters"].get(key, 0)
        if n:
            lines.append("| `%s` | %s | %d |" % (key, label, n))
    lines.append("")
    lines.append("## Warning kinds")
    lines.append("")
    lines.append("| kind | meaning | warnings |")
    lines.append("|---|---|---:|")
    for kind, label in WARNING_KINDS:
        n = totals["warning_kinds"].get(kind, 0)
        if n:
            lines.append("| `%s` | %s | %d |" % (kind, label, n))
    for kind, n in sorted(totals["warning_kinds"].items()):
        if kind not in dict(WARNING_KINDS):
            lines.append("| `%s` | (undocumented kind) | %d |" % (kind, n))
    lines.append("")
    lines.append("## Unsupported constructs by kind")
    lines.append("")
    lines.append("| kind | warnings |")
    lines.append("|---|---:|")
    for kind, n in totals["unsupported_constructs"].items():
        lines.append("| `%s` | %d |" % (kind, n))
    lines.append("")
    lines.append("%d of %d units carry at least one dropped, simulated or "
                 "approximated construct."
                 % (totals["units_with_a_dropped_or_simulated_feature"],
                    totals["units"]))
    lines.append("")

    lines.append("## Vocabulary")
    lines.append("")
    for key, label, doc in COUNTERS:
        lines.append("- `%s` — **%s**. %s" % (key, label, doc))
    lines.append("")

    lines.append("## Units with dropped predicates or actions")
    lines.append("")
    lines.append("`pred` = semantic predicates dropped, `act` = embedded "
                 "actions dropped, `mode` = modes not simulated, `sim` = "
                 "modes lowered into the state slot, `cmd` = lexer "
                 "commands not simulated, `~set` = token-level `~` sets "
                 "approximated, `args` = rule arguments dropped.")
    lines.append("")
    lines.append("| unit | kind | pred | act | mode | sim | cmd | ~set | "
                 "args |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    rows = []
    for uid, rec in diag["units"].items():
        c = rec["counts"]
        wk = rec["warning_kinds"]
        if not (c.get("predicates_dropped") or c.get("actions_dropped")
                or c.get("modes") or c.get("modes_simulated")
                or c.get("unsupported_commands") or c.get("token_sets")
                or c.get("rule_args")):
            continue
        rows.append((uid, rec))
    for uid, rec in rows:
        c = rec["counts"]
        lines.append(
            "| `%s` | %s | %d | %d | %d | %d | %d | %d | %d |" % (
                uid, rec.get("kind") or "—",
                c.get("predicates_dropped", 0), c.get("actions_dropped", 0),
                c.get("modes", 0), c.get("modes_simulated", 0),
                c.get("unsupported_commands", 0), c.get("token_sets", 0),
                c.get("rule_args", 0)))
    lines.append("")
    lines.append("`vocab` in the JSON file carries the same vocabulary this "
                 "table uses.")
    lines.append("")
    return "\n".join(lines)


def write_diagnostics(reports, out_dir, unit_ids=None, upstream=None,
                      log=print):
    """Write coverage/ANTLR-DIAGNOSTICS.json + .md (no-op without a report)."""
    if not reports:
        log("diagnostics: no conversion report given, "
            "coverage/ANTLR-DIAGNOSTICS.* left as committed")
        return None
    diag = build_diagnostics(reports, unit_ids=unit_ids, upstream=upstream)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "ANTLR-DIAGNOSTICS.json"), "w",
              encoding="utf-8") as fh:
        json.dump(diag, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(out_dir, "ANTLR-DIAGNOSTICS.md"), "w",
              encoding="utf-8") as fh:
        fh.write(render_markdown(diag).rstrip("\n") + "\n")
    counts = diag["totals"]["counters"]
    log("diagnostics: predicates %d, actions %d, modes %d (%d simulated), "
        "commands %d, token-sets %d over %d units -> %s"
        % (counts.get("predicates_dropped", 0), counts.get("actions_dropped", 0),
           counts.get("modes", 0), counts.get("modes_simulated", 0),
           counts.get("unsupported_commands", 0), counts.get("token_sets", 0),
           diag["totals"]["units"], out_dir))
    return diag


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", default="/tmp/antlr-out/report.json")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "coverage"))
    args = ap.parse_args()
    if not os.path.isfile(args.report):
        raise SystemExit("no conversion report at %s" % args.report)
    with open(args.report, encoding="utf-8") as fh:
        report_list = json.load(fh)
    if isinstance(report_list, dict):
        reports = report_list
    else:
        reports = {r.get("id"): r for r in report_list if r.get("id")}
    upstream = None
    upstream_json = os.path.join(args.out_dir, "ANTLR-UPSTREAM.json")
    if os.path.isfile(upstream_json):
        with open(upstream_json, encoding="utf-8") as fh:
            doc = json.load(fh)
        upstream = {k: doc.get(k) for k in ("repo", "url", "commit",
                                            "commit_date")}
    write_diagnostics(reports, args.out_dir, upstream=upstream)


if __name__ == "__main__":
    main()
