#!/usr/bin/env python3
"""Build per-unit corpora + in-file tests for the ANTLR-ported grammars.

For each compiled unit (grammars/<id>.parg + artifacts/<id>.json):
  1. pick candidate example files from the unit's grammars-v4 `examples/`
     (via the ANTLR oracle results where available);
  2. run them through the compiled artifact with tools/antlr/run_examples.rb;
  3. pick accept/reject corpus cases (status-matched, bounded sizes); any
     hand-curated cases already in the frozen corpus that still behave as
     recorded on the new artifact are kept, the example-derived selection
     fills the remaining slots;
  4. embed a small `test { ... }` block for tiny printable cases, recompile
     the grammar (tests enforced), and freeze corpora/<id>/corpus.json with
     the final artifact checksum.

Usage:
  python3 tools/antlr/build_corpora.py --gv4 /tmp/gv4-plain \
      --grammars <dir> --artifacts <dir> --corpora <dir> \
      --oracle /tmp/antlr-oracle/results.json [--limit N] [--report FILE] \
      [--parsanol-version 1.8.33.1]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run_examples.rb")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import digests as digests_mod  # noqa: E402

# Deep but legitimate parses recurse on the Ruby stack (see
# audit_examples.py): give the runner process a 16 MiB Ruby thread stack.
# The released compiler that parses the continuation-viability predicate
# (`~`, parsanol-rs#1210; parsanol-ruby#816): the 1.8.42 train.
VIABLE_VERSION = "1.8.42.0"

# A PARG tilde atom outside string literals: the converter's viability guard.
VIABLE_ATOM = re.compile(r'~')


def has_viable_atom(src):
    """True when `src` carries an unquoted `~` (the Viable atom)."""
    return VIABLE_ATOM.search(re.sub(r'"(?:[^"\\]|\\.)*"', "", src)) is not None


RUBY_STACK_ENV = {
    "RUBY_THREAD_VM_STACK_SIZE": str(16 * 1024 * 1024),
    "RUBY_THREAD_MACHINE_STACK_SIZE": str(16 * 1024 * 1024),
}


def parg_test_literal(s):
    """Return a PARG string literal for s, or None when not embeddable."""
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            o = ord(ch)
            if o < 0x20 or o == 0x7F or 0xD800 <= o <= 0xDFFF:
                return None
            out.append(ch)
    return '"' + "".join(out) + '"'


def read_text(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        return data.decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gv4", required=True)
    ap.add_argument("--grammars", required=True)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--corpora", required=True)
    ap.add_argument("--oracle", default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--report", default=None)
    ap.add_argument("--only", default=None, help="comma-separated ids")
    ap.add_argument("--parsanol-version", default=None,
                    help="pin the parsanol gem version (default: per grammar, "
                         "1.8.33.1 for token-layer grammars and 1.8.18.3 "
                         "for guard-lowered ones)")
    args = ap.parse_args()

    oracle = {}
    if args.oracle and os.path.exists(args.oracle):
        for r in json.load(open(args.oracle)):
            oracle[r["id"]] = r

    ids = sorted(f[:-5] for f in os.listdir(args.grammars) if f.endswith(".parg"))
    if args.only:
        want = set(args.only.split(","))
        ids = [i for i in ids if i in want]
    if args.limit:
        ids = ids[: args.limit]

    report = []
    for n, uid in enumerate(ids):
        gpath = os.path.join(args.grammars, uid + ".parg")
        apath = os.path.join(args.artifacts, uid + ".json")
        rec = {"id": uid, "compiled": os.path.exists(apath)}
        if not os.path.exists(apath):
            report.append(rec)
            continue

        src = open(gpath, encoding="utf-8").read()
        token_layer_src = "\n  tokens {" in src
        viable_src = has_viable_atom(src)
        # The guard-lowered registry rides the 1.8.18 train; a token-layer
        # grammar needs the Ruby compiler that parses the tokens block
        # (1.8.33.1), and a grammar carrying the continuation-viability
        # predicate `~` needs the 1.8.42 train (rs#1210). `--parsanol-version`
        # overrides all three.
        gem_version = args.parsanol_version or (
            VIABLE_VERSION if viable_src else
            "1.8.33.1" if token_layer_src else "1.8.18.3")

        # candidate example files: oracle list first (file paths relative to unit dir)
        odir = None
        cand = []
        if uid in oracle and oracle[uid].get("examples"):
            odir = os.path.join(args.gv4, oracle[uid]["dir"])
            for ex in oracle[uid]["examples"]:
                p = os.path.join(odir, ex["file"])
                if os.path.isfile(p):
                    cand.append((ex["file"], p, bool(ex.get("accepted")),
                                 os.path.getsize(p)))
        if not cand:
            # fallback: scan the unit's examples dir
            d = oracle.get(uid, {}).get("dir")
            if d:
                exdir = os.path.join(args.gv4, d, "examples")
                if os.path.isdir(exdir):
                    for root, _dirs, files in os.walk(exdir):
                        for f in files:
                            p = os.path.join(root, f)
                            cand.append((os.path.relpath(p, os.path.join(args.gv4, d)),
                                         p, not f.endswith(".errors"),
                                         os.path.getsize(p)))
        if not cand:
            rec["examples"] = 0
            report.append(rec)
            continue

        # bounded candidate list: smallest accepts first, then some rejects
        acc_c = [c for c in cand if c[2]]
        rej_c = [c for c in cand if not c[2]]
        acc_c.sort(key=lambda c: c[3])
        rej_c.sort(key=lambda c: c[3])
        sel = acc_c[:16] + rej_c[:8]
        sel = [c for c in sel if 0 < c[3] <= 200000]
        rec["examples"] = len(sel)
        if not sel:
            report.append(rec)
            continue

        manifest = [{"file": c[0], "path": c[1]} for c in sel]
        with tempfile.TemporaryDirectory() as td:
            mf = os.path.join(td, "manifest.json")
            of = os.path.join(td, "out.json")
            json.dump(manifest, open(mf, "w"))
            env = dict(os.environ)
            env.update(RUBY_STACK_ENV)
            try:
                if gem_version:
                    cmd = ["ruby", "-e",
                           'gem "parsanol", "= %s"; load ARGV.shift'
                           % gem_version,
                           RUNNER, apath, "main", mf, of]
                else:
                    cmd = ["ruby", RUNNER, apath, "main", mf, of]
                r = subprocess.run(cmd,
                                   capture_output=True, text=True, timeout=900,
                                   env=env)
                if r.returncode != 0:
                    rec["runner_error"] = (r.stderr or r.stdout).strip()[-300:]
                    report.append(rec)
                    continue
                res = json.load(open(of))
            except subprocess.TimeoutExpired:
                rec["runner_error"] = "timeout"
                report.append(rec)
                continue

        status = {x["file"]: x["status"] for x in res}
        rec["accept"] = sum(1 for v in status.values() if v == "accept")
        rec["reject"] = sum(1 for v in status.values() if v == "reject")
        rec["timeout"] = sum(1 for v in status.values() if v == "timeout")
        rec["skip"] = sum(1 for v in status.values() if v == "skip")
        # oracle agreement
        mism = 0
        for c in sel:
            want = c[2]
            got = status.get(c[0]) == "accept"
            if status.get(c[0]) in ("accept", "reject") and got != want:
                mism += 1
        rec["oracle_mismatch"] = mism

        # choose corpus cases: hand-curated cases already in the frozen
        # corpus that still behave as recorded on the re-baked artifact
        # are kept; the example-derived selection fills the remaining
        # slots (a rebuild otherwise replaces them wholesale — a unit
        # whose only upstream example exceeds the accept-case size cap
        # would lose its frozen accept case).
        acc_files = [c for c in sel if status.get(c[0]) == "accept"]
        rej_files = [c for c in sel if status.get(c[0]) == "reject"]
        acc_cases, rej_cases = [], []
        seen = set()
        total = 0
        old_path = os.path.join(args.corpora, uid, "corpus.json")
        old_cases = []
        if os.path.isfile(old_path):
            try:
                with open(old_path, encoding="utf-8") as fh:
                    old_cases = json.load(fh).get("cases") or []
            except (OSError, ValueError):
                old_cases = []
        old_cases = [c for c in old_cases
                     if isinstance(c, dict) and isinstance(c.get("input"), str)
                     and c.get("kind") in ("accept", "reject")]
        if old_cases:
            try:
                old_recs = digests_mod.engine_digests(
                    apath, "main", [oc["input"] for oc in old_cases])
            except Exception:  # noqa: BLE001
                old_recs = []
            for oc, orec in zip(old_cases, old_recs):
                if oc["input"] in seen:
                    continue
                rejected = orec.get("status") == "reject"
                if rejected != (oc["kind"] == "reject"):
                    continue
                nbytes = len(oc["input"])
                if oc["kind"] == "accept":
                    if (len(acc_cases) >= 5 or nbytes > 4000
                            or total + nbytes > 12000):
                        continue
                    acc_cases.append({"input": oc["input"],
                                      "kind": "accept"})
                    total += nbytes
                else:
                    if len(rej_cases) >= 3 or nbytes > 1000:
                        continue
                    rej_cases.append({"input": oc["input"],
                                      "kind": "reject"})
                seen.add(oc["input"])
        for c in sorted(acc_files, key=lambda c: c[3]):
            if len(acc_cases) >= 5:
                break
            text = read_text(c[1])
            if text is None or text in seen:
                continue
            if len(text) > 4000 or total + len(text) > 12000:
                continue
            acc_cases.append({"input": text, "kind": "accept"})
            total += len(text)
            seen.add(text)
            if len(acc_cases) >= 5:
                break
        for c in sorted(rej_files, key=lambda c: c[3]):
            if len(rej_cases) >= 3:
                break
            text = read_text(c[1])
            if text is None or text in seen or len(text) > 1000:
                continue
            rej_cases.append({"input": text, "kind": "reject"})
            seen.add(text)
            if len(rej_cases) >= 3:
                break
        cases = acc_cases + rej_cases

        # in-file tests: tiny printable cases
        accepts_t, rejects_t = [], []
        for c in acc_files:
            if len(accepts_t) >= 3:
                break
            text = read_text(c[1])
            if text is None or len(text) > 160:
                continue
            lit = parg_test_literal(text)
            if lit is not None and lit not in accepts_t:
                accepts_t.append(lit)
        for c in rej_files:
            if len(rejects_t) >= 2:
                break
            text = read_text(c[1])
            if text is None or len(text) > 160:
                continue
            lit = parg_test_literal(text)
            if lit is not None and lit not in rejects_t:
                rejects_t.append(lit)
        rec["test_accepts"] = len(accepts_t)
        rec["test_rejects"] = len(rejects_t)

        # embed test block + recompile (a token-layer or viability-guarded
        # grammar cannot carry one: the Ruby compiler's test runner
        # interprets with the pure Ruby engine, which does not implement
        # the token layer or the continuation-viability predicate —
        # `Parsanol::Atoms::Tokens#try` and `Parsanol::Atoms::Viable#try`
        # raise NotImplementedError)
        if accepts_t or rejects_t:
            if token_layer_src:
                rec["tests_skipped_token_layer"] = True
            elif viable_src:
                rec["tests_skipped_viable"] = True
            elif "\n  test {" not in src and "\n  test main {" not in src:
                block_lines = ["  test {"]
                for lit in accepts_t:
                    block_lines.append("    accept %s" % lit)
                for lit in rejects_t:
                    block_lines.append("    reject %s" % lit)
                block_lines.append("  }")
                idx = src.rstrip().rfind("}")
                new_src = src[:idx] + "\n".join(block_lines) + "\n}\n"
                with tempfile.TemporaryDirectory() as td:
                    tf = os.path.join(td, "t.parg")
                    to = os.path.join(td, "t.json")
                    open(tf, "w", encoding="utf-8").write(new_src)
                    r = subprocess.run(["parsanol", "_%s_" % gem_version,
                                        "parg", "compile", tf, "-o", to],
                                       capture_output=True, text=True, timeout=900)
                    if r.returncode == 0:
                        open(gpath, "w", encoding="utf-8").write(new_src)
                        os.replace(to, apath)
                        rec["tests_embedded"] = True
                    else:
                        rec["test_compile_error"] = (r.stderr or r.stdout).strip()[-200:]
        rec["cases"] = len(cases)

        # freeze corpus
        cdir = os.path.join(args.corpora, uid)
        os.makedirs(cdir, exist_ok=True)
        try:
            art = json.load(open(apath))
            checksum = art.get("checksum")
        except Exception:  # noqa: BLE001
            checksum = None
        # the byte-identical replay digests (grammars#6 item e): the native
        # engine's tree + bound-output digest of every accept case.  The
        # engine is reached through the Python runtime (`parsanol` >= 1.8.1);
        # when it is not installed the corpus is frozen without digests and
        # `tools/antlr/digests.py --engine-digests` seals it afterwards.
        try:
            digested = digests_mod.attach(
                cases,
                digests_mod.engine_digests(
                    apath, "main", [c["input"] for c in cases
                                    if c["kind"] == "accept"]))
        except Exception as exc:  # noqa: BLE001
            digested = 0
            rec["digest_error"] = str(exc)[-200:]
        rec["digests"] = digested
        corpus = {"grammar": uid, "artifact_checksum": checksum,
                  "digest_version": digests_mod.DIGEST_VERSION,
                  "cases": cases}
        json.dump(corpus, open(os.path.join(cdir, "corpus.json"), "w"),
                  indent=1)
        report.append(rec)
        print("%d/%d %s acc=%d rej=%d cases=%d tests=%s" % (
            n + 1, len(ids), uid, rec.get("accept", 0), rec.get("reject", 0),
            len(cases), rec.get("tests_embedded", False)), flush=True)

    if args.report:
        json.dump(report, open(args.report, "w"), indent=1)


if __name__ == "__main__":
    main()
