#!/usr/bin/env python3
"""Build per-unit corpora + in-file tests for the ANTLR-ported grammars.

For each compiled unit (grammars/<id>.parg + artifacts/<id>.json):
  1. pick candidate example files from the unit's grammars-v4 `examples/`
     (via the ANTLR oracle results where available);
  2. run them through the compiled artifact with tools/antlr/run_examples.rb;
  3. pick accept/reject corpus cases (status-matched, bounded sizes);
  4. embed a small `test { ... }` block for tiny printable cases, recompile
     the grammar (tests enforced), and freeze corpora/<id>/corpus.json with
     the final artifact checksum.

Usage:
  python3 tools/antlr/build_corpora.py --gv4 /tmp/gv4-plain \
      --grammars <dir> --artifacts <dir> --corpora <dir> \
      --oracle /tmp/antlr-oracle/results.json [--limit N] [--report FILE]
"""

import argparse
import json
import os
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
                r = subprocess.run(["ruby", RUNNER, apath, "main", mf, of],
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

        # choose corpus cases
        acc_files = [c for c in sel if status.get(c[0]) == "accept"]
        rej_files = [c for c in sel if status.get(c[0]) == "reject"]
        cases = []
        total = 0
        for c in sorted(acc_files, key=lambda c: c[3]):
            text = read_text(c[1])
            if text is None:
                continue
            if len(text) > 4000 or total + len(text) > 12000:
                continue
            cases.append({"input": text, "kind": "accept"})
            total += len(text)
            if len([x for x in cases if x["kind"] == "accept"]) >= 5:
                break
        for c in sorted(rej_files, key=lambda c: c[3]):
            text = read_text(c[1])
            if text is None or len(text) > 1000:
                continue
            cases.append({"input": text, "kind": "reject"})
            if len([x for x in cases if x["kind"] == "reject"]) >= 3:
                break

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

        # embed test block + recompile
        if accepts_t or rejects_t:
            src = open(gpath, encoding="utf-8").read()
            if "\n  test {" not in src and "\n  test main {" not in src:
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
                    r = subprocess.run(["parsanol", "_1.8.18.3_", "parg", "compile",
                                        tf, "-o", to],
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
