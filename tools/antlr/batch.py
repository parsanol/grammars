#!/usr/bin/env python3
"""Batch driver: port every ANTLR grammars-v4 unit into PARG.

Discovers grammar units in a grammars-v4 checkout (one unit per combined
grammar, parser+lexer pair, or lexer-only grammar; `import` families are
merged), converts each through antlr_to_parg, and writes
`<out-dir>/<id>.parg` plus `<out-dir>/<id>.report.json`.

Usage:
  python3 tools/antlr/batch.py --gv4 /path/to/grammars-v4 --out-dir /path/out
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import antlr_to_parg as A  # noqa: E402

HEADER_RE = re.compile(
    r"^\s*(lexer\s+grammar|parser\s+grammar|grammar)\s+(\w+)\s*;", re.M)


def _flatten(relpath):
    return relpath.replace(os.sep, "_").replace("/", "_")


def _expand_imports(files, infos_by_name, dir_files):
    """Resolve `import` statements transitively within the same directory."""
    out = list(files)
    seen = set(out)
    i = 0
    while i < len(out):
        info = infos_by_name.get(out[i])
        if info:
            for imp in info["header"]["imports"]:
                target = None
                for name in dir_files:  # name -> file
                    if name == imp:
                        target = dir_files[name]
                        break
                if target is not None and target not in seen:
                    seen.add(target)
                    out.append(target)
        i += 1
    return out


def discover_units(gv4_root, exclude_examples=True):
    units = []
    for dirpath, dirnames, filenames in os.walk(gv4_root):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git",))
        if exclude_examples and ("examples" in dirpath.replace("\\", "/").split("/")):
            dirnames[:] = []
            continue
        g4s = sorted(f for f in filenames if f.endswith(".g4"))
        if not g4s:
            continue
        rel = os.path.relpath(dirpath, gv4_root)
        infos = {}
        infos_by_name = {}
        dir_files = {}
        parse_errors = {}
        for f in g4s:
            path = os.path.join(dirpath, f)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    head = fh.read(4000)
                m = HEADER_RE.search(head)
                if not m:
                    parse_errors[f] = "no grammar header"
                    continue
                gkind = m.group(1).strip()
                kind = "lexer" if gkind.startswith("lexer") else (
                    "parser" if gkind.startswith("parser") else "combined")
                nm = m.group(2)
                imports = []
                for im in re.finditer(r"^\s*import\s+([^;]+);", head, re.M):
                    for part in im.group(1).split(","):
                        part = part.strip()
                        if "=" in part:
                            part = part.split("=")[-1].strip()
                        if part:
                            imports.append(part)
                tv = re.search(r"tokenVocab\s*=\s*(\w+)", head)
                infos[f] = {"header": {"kind": kind, "name": nm,
                                       "imports": imports,
                                       "options": {"tokenVocab": tv.group(1)} if tv else {}}}
                if nm:
                    infos_by_name[f] = infos[f]
                    dir_files[nm] = f
                    dir_files[nm.lower()] = f
            except Exception as e:  # noqa: BLE001
                parse_errors[f] = "%s: %s" % (type(e).__name__, e)
        if not infos:
            continue

        # group by kind
        combined = [f for f, i in infos.items() if i["header"]["kind"] == "combined"]
        parsers = [f for f, i in infos.items() if i["header"]["kind"] == "parser"]
        lexers = [f for f, i in infos.items() if i["header"]["kind"] == "lexer"]

        unit_list = []
        for f in combined:
            unit_list.append((f, [f]))
        for f in parsers:
            info = infos[f]
            lexfile = None
            tv = info["header"]["options"].get("tokenVocab")
            if tv:
                lexfile = dir_files.get(tv) or dir_files.get(tv.lower())
            if lexfile is None:
                stem = re.sub(r"(Parser|ParserBase)$", "", f[:-3])
                for cand in (stem + "Lexer.g4", stem + "lexer.g4"):
                    if cand in infos:
                        lexfile = cand
                        break
            if lexfile is None and len(lexers) >= 1:
                # single-lexer dirs: attach the sole lexer
                lexfile = lexers[0] if len(lexers) == 1 else None
            files = [f]
            if lexfile:
                files.append(lexfile)
            unit_list.append((f, files))
        if not combined and not parsers:
            for f in lexers:
                unit_list.append((f, [f]))

        multi = len(unit_list) > 1
        for mainfile, files in unit_list:
            name = infos.get(mainfile, {}).get("header", {}).get("name") or mainfile[:-3]
            if rel == ".":
                base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            else:
                base = _flatten(rel)
            if multi:
                suffix = re.sub(r"[^a-z0-9]+", "", name.lower())
                suffix = re.sub(r"(parser|lexer|grammar)$", "", suffix) or "main"
                uid = "%s_%s" % (base, suffix)
            else:
                uid = base
            files = _expand_imports(files, infos_by_name, dir_files)
            units.append({
                "id": uid,
                "dir": os.path.join(os.path.relpath(dirpath, gv4_root)),
                "name": name,
                "kind": infos[mainfile]["header"]["kind"]
                if mainfile in infos else "?",
                "main": mainfile,
                "files": sorted(set(files)),
                "parse_errors": parse_errors,
            })
    # stable ids, disambiguate collisions
    seen = {}
    for u in units:
        base = u["id"]
        if base in seen:
            seen[base] += 1
            u["id"] = "%s_%d" % (base, seen[base])
        else:
            seen[base] = 1
    return units


def unit_grammar_name(unit, gv4_root):
    """PARG grammar name: the ANTLR grammar name in CamelCase-safe form."""
    name = unit.get("name") or "Grammar"
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        name = re.sub(r"[^A-Za-z0-9_]", "_", name) or "Grammar"
    return name


# Whole-document entry rules for units whose main grammar file's first
# parser rule is a sub-rule, not the document start (semalume/grammars#209
# blockers: python3's `single_input`, dart2's `additiveExpression`,
# scala3's `colonBraceBlockOpen`, typescript's `initializer`, vhdl's
# `abstract_literal`).  `--entry` overrides this table for one run.
DOCUMENT_ENTRIES = {
    "python_python3": "file_input",
    "dart2": "compilationUnit",
    "scala_scala3": "compilationUnit",
    "javascript_typescript": "program",
    "vhdl_vhdl": "design_file",
}


def convert_unit(gv4_root, unit, captures="none", token_layer=None,
                 entry=None):
    files = [A.extract_file(os.path.join(gv4_root, unit["dir"], f))
             for f in unit["files"]]
    # imports first, main file last so its rules win on name collisions
    main_base = unit.get("main")
    files.sort(key=lambda f: 1 if os.path.basename(f["path"]) == main_base else 0)
    # Preferred entry: the main grammar file's first parser rule.  The
    # files are concatenated imports-first, so the emitter's default
    # (first parser rule overall) can point at an imported fragment.
    # A unit whose first rule is not its document start names the
    # whole-document entry in DOCUMENT_ENTRIES (or through `entry`).
    main_file = [f for f in files
                 if os.path.basename(f["path"]) == main_base]
    preferred = entry
    if preferred is None:
        preferred = DOCUMENT_ENTRIES.get(unit["id"])
    if preferred is None and main_file and main_file[0]["parser_rules"]:
        preferred = main_file[0]["parser_rules"][0]["name"]
    e = A.Emitter(unit["id"], unit_grammar_name(unit, gv4_root),
                  preferred_entry=preferred, captures=captures,
                  token_layer=token_layer)
    text, report = e.emit(files)
    report["id"] = unit["id"]
    report["dir"] = unit["dir"]
    report["kind"] = unit["kind"]
    report["files"] = unit["files"]
    return text, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gv4", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--ids-file", default=None)
    ap.add_argument("--captures", choices=A.CAPTURE_PROFILES, default="none",
                    help="capture profile: none (classic), semalume (lexer token "
                         "captures + parser literals as token refs), semalume-cst "
                         "(also captures every parser rule)")
    ap.add_argument("--token-layer", action="store_true",
                    help="emit the engine's additive tokens { ... } lexer "
                         "layer instead of the guard-simulated lowering")
    ap.add_argument("--entry", default=None,
                    help="preferred entry rule name (default: the main grammar "
                         "file's first parser rule)")
    args = ap.parse_args()
    if args.jobs:
        os.environ["ANTLR_JOBS"] = str(args.jobs)

    units = discover_units(args.gv4)
    print("units:", len(units), flush=True)
    os.makedirs(args.out_dir, exist_ok=True)
    todo = units[: args.limit] if args.limit else units
    if args.ids_file:
        want = set(x.strip() for x in open(args.ids_file) if x.strip())
        todo = [u for u in todo if u["id"] in want]

    def work(unit):
        try:
            text, report = convert_unit(
                args.gv4, unit, captures=args.captures,
                token_layer=args.token_layer or None, entry=args.entry)
            with open(os.path.join(args.out_dir, unit["id"] + ".parg"), "w") as fh:
                fh.write(text)
            return report
        except Exception as e:  # noqa: BLE001
            return {"id": unit["id"], "dir": unit["dir"],
                    "error": "%s: %s" % (type(e).__name__, e)}

    jobs = int(os.environ.get("ANTLR_JOBS", "1"))
    if jobs > 1 and len(todo) > 4:
        import concurrent.futures
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as ex:
            reports = list(ex.map(work, todo, chunksize=4))
    else:
        reports = [work(u) for u in todo]
    if args.report:
        with open(args.report, "w") as fh:
            json.dump(reports, fh, indent=1)
    print("written:", len(reports))
    errs = [r for r in reports if "error" in r]
    if errs:
        print("unit errors:", len(errs))
        for r in errs[:20]:
            print(" ", r["id"], r["error"])


if __name__ == "__main__":
    main()
