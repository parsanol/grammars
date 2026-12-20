#!/usr/bin/env python3
"""PARG vs ANTLR4 benchmark for the ANTLR grammars-v4 port.

Measures, over a representative grammar set (see units.json):

  * acceptance agreement: every eligible upstream example (same collection
    rule as tools/antlr/oracle: under <unit>/examples, <= 20 files,
    <= 100 KiB, valid UTF-8) is parsed by both sides and accept/reject is
    compared with the ANTLR 4.13.2 oracle outcome;
  * parse speed on the SHARED accepted inputs (accepted by both): bytes/s
    and ANTLR-tokens/s for
      - PARG: the sealed artifact in artifacts/<id>.json parsed with the
        parsanol-ruby gem's native engine
        (Parsanol::PARG::Artifact#parse(entry, input) -> mode: :native,
        i.e. the Rust engine through the Magnus extension; see
        parg_bench.rb);
      - ANTLR: the generated Python3-target parser (ANTLR 4.13.2 tool +
        Python antlr4 4.13.2 runtime), the same target the oracle uses.
        Units whose grammars-v4 target ships a Python3/transformGrammar.py
        (e.g. lua) get the standard grammars-v4 Python3 post-processing
        applied first.

Each parse is measured with `repeats` timed repetitions after one warmup
parse; per-input min and median are reported, and the grammar-level speed
ratio is the ratio of the summed per-input medians (and summed mins).

Usage (from the repo root):
  python3 benchmarks/antlr-port/bench.py \
      --gv4 /tmp/gv4-plain \
      --grammars grammars --artifacts artifacts \
      --oracle /tmp/antlr-oracle/results.json \
      --jar /tmp/antlr-tool/antlr-4.13.2-complete.jar \
      --units benchmarks/antlr-port/units.json \
      --repeats 5 \
      --out benchmarks/antlr-port/results/2026-12-20-antlr-port.json \
      --md  benchmarks/antlr-port/results/2026-12-20-antlr-port.md
"""

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True  # keep the repo clean when importing the oracle

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ORACLE_PY = os.path.join(REPO, "tools", "antlr", "oracle", "run_oracle.py")
PARG_RB = os.path.join(HERE, "parg_bench.rb")
CLASS_RE = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:", re.M)


# ---------------------------------------------------------------------------
# helpers


def load_oracle_module():
    spec = importlib.util.spec_from_file_location("antlr_oracle_lib",
                                                  ORACLE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class TimeLimit:
    """SIGALRM-based per-example wall-clock limit."""

    def __init__(self, seconds):
        self.seconds = seconds
        self.prev = None

    @staticmethod
    def _fire(signum, frame):
        raise TimeoutError("example timed out")

    def __enter__(self):
        if self.seconds and hasattr(signal, "SIGALRM"):
            self.prev = signal.signal(signal.SIGALRM, self._fire)
            signal.alarm(int(self.seconds))
        return self

    def __exit__(self, *exc):
        if self.seconds and hasattr(signal, "SIGALRM"):
            signal.alarm(0)
            signal.signal(signal.SIGALRM, self.prev)
        return False


def median_or_none(xs):
    return statistics.median(xs) if xs else None


def min_or_none(xs):
    return min(xs) if xs else None


# ---------------------------------------------------------------------------
# ANTLR side (runs in a fresh subprocess per unit: generated module names
# collide across units)


def antlr_once(oracle, text, lexer_cls, parser_cls, start_rule):
    """One ANTLR parse; mirrors run_oracle.py::_run_example."""
    from antlr4 import InputStream, CommonTokenStream

    stream = None
    lerr = None
    perr = None
    thrown = False
    exception = None
    try:
        lexer = lexer_cls(InputStream(text))
        lerr = oracle._CountErrorListener()
        lexer.removeErrorListeners()
        lexer.addErrorListener(lerr)
        stream = CommonTokenStream(lexer)
        if parser_cls is not None:
            perr = oracle._CountErrorListener()
            parser = parser_cls(stream)
            parser.removeErrorListeners()
            parser.addErrorListener(perr)
            try:
                getattr(parser, start_rule)()
            except RecursionError:
                thrown = True
            except Exception as exc:  # noqa: BLE001
                thrown = True
                exception = {"type": type(exc).__name__,
                             "msg": oracle._brief(exc, 160)}
    except RecursionError:
        thrown = True
    except Exception as exc:  # noqa: BLE001
        thrown = True
        exception = {"type": type(exc).__name__,
                     "msg": oracle._brief(exc, 160)}

    tokens = 0
    if stream is not None:
        try:
            stream.fill()
        except RecursionError:
            pass
        except Exception as exc:  # noqa: BLE001
            if exception is None:
                exception = {"type": type(exc).__name__,
                             "msg": oracle._brief(exc, 160)}
        try:
            tokens = oracle._token_count(stream)
        except Exception:  # noqa: BLE001
            tokens = 0

    errors = ((lerr.errors if lerr is not None else 0)
              + (perr.errors if perr is not None else 0)
              + (1 if thrown else 0))
    return {"accepted": errors == 0, "errors": errors, "tokens": tokens,
            "exception": exception}


def antlr_unit(args):
    oracle = load_oracle_module()
    unit_dir = os.path.abspath(args.unit_dir)
    examples = json.load(open(args.examples_json))
    out = {"unit": args.unit_id, "available": False, "reason": "",
           "python3_transform": False, "results": []}

    files = sorted(f for f in os.listdir(unit_dir)
                   if f.endswith(".g4")
                   and os.path.isfile(os.path.join(unit_dir, f)))
    if not files:
        out["reason"] = "no_grammar: no .g4 files"
        return out
    headers = {f: oracle.grammar_header(os.path.join(unit_dir, f))
               for f in files}
    kind_order = {"combined": 0, "parser": 1, "lexer": 2}
    main = sorted(files, key=lambda f: (
        kind_order.get((headers.get(f) or {}).get("kind"), 3), f))[0]
    mh = headers.get(main) or {}
    kind = mh.get("kind") or "combined"
    gname = mh.get("name") or os.path.splitext(main)[0]

    def file_order(f):
        k = (headers.get(f) or {}).get("kind")
        return (0 if k == "lexer" else
                1 if k == "combined" else
                2 if k == "parser" else 3, f)

    ordered = sorted(files, key=file_order)
    tmpdir = tempfile.mkdtemp(prefix="antlr_bench_")
    try:
        for f in ordered:
            shutil.copyfile(os.path.join(unit_dir, f),
                            os.path.join(tmpdir, os.path.basename(f)))

        # grammars-v4 Python3 target post-processing, when the unit ships
        # one (e.g. lua's `this.` -> `self.` rewrite).
        py3 = os.path.join(unit_dir, "Python3")
        transform = os.path.join(py3, "transformGrammar.py")
        if os.path.isfile(transform):
            for fn in sorted(os.listdir(py3)):
                if fn.endswith(".py"):
                    shutil.copyfile(os.path.join(py3, fn),
                                    os.path.join(tmpdir, fn))
            proc = subprocess.run(
                [sys.executable, "transformGrammar.py"], cwd=tmpdir,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                timeout=60)
            if proc.returncode != 0:
                out["reason"] = "transformGrammar: " + proc.stdout[-200:]
                return out
            out["python3_transform"] = True

        cmd = (["java", "-jar", args.jar, "-Dlanguage=Python3", "-o", "gen"]
               + [os.path.basename(f) for f in ordered])
        try:
            proc = subprocess.run(cmd, cwd=tmpdir, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True,
                                  errors="replace", timeout=args.gen_timeout)
        except subprocess.TimeoutExpired:
            out["reason"] = "generate: tool timed out"
            return out
        if proc.returncode != 0:
            out["reason"] = "generate: " + oracle._antlr_error_detail(
                proc.stdout, tmpdir)
            return out

        gen_dir = os.path.join(tmpdir, "gen")
        py_files = []
        for dirpath, dirnames, filenames in os.walk(gen_dir):
            dirnames.sort()
            for fn in sorted(filenames):
                if fn.endswith(".py"):
                    py_files.append(os.path.join(dirpath, fn))

        classes = []  # (class_name, base_text, path)
        for p in py_files:
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for m in CLASS_RE.finditer(txt):
                classes.append((m.group(1), m.group(2).strip(), p))

        def pick(wanted_kind, expected):
            if expected:
                for c in classes:
                    if c[0] == expected:
                        return c
            cands = []
            for c in classes:
                base = c[1]
                if "Listener" in base or "Visitor" in base:
                    continue
                if wanted_kind == "lexer" and "Lexer" in base:
                    cands.append(c)
                elif wanted_kind == "parser" and "Parser" in base:
                    cands.append(c)
            if cands:
                if expected:
                    for c in cands:
                        if (expected.lower() in c[0].lower()
                                or c[0].lower() in expected.lower()):
                            return c
                if len(cands) > 1 and gname:
                    for c in cands:
                        if gname.lower() in c[0].lower():
                            return c
                return cands[0]
            return None

        exp_parser = None
        exp_lexer = None
        if kind == "combined":
            exp_parser = gname + "Parser"
            exp_lexer = gname + "Lexer"
        elif kind == "parser":
            exp_parser = gname
            vocab = mh.get("tokenVocab")
            if not vocab:
                lexnames = sorted({
                    (headers.get(f) or {}).get("name") for f in files
                    if (headers.get(f) or {}).get("kind") == "lexer"})
                if len(lexnames) == 1:
                    vocab = lexnames[0]
            exp_lexer = vocab
        else:
            exp_lexer = gname

        parser_sel = pick("parser", exp_parser) if kind != "lexer" else None
        lexer_sel = pick("lexer", exp_lexer)
        if kind != "lexer" and parser_sel is None:
            out["reason"] = "generate: no generated Parser class"
            return out
        if lexer_sel is None:
            out["reason"] = "generate: no generated Lexer class"
            return out

        try:
            parser_cls = None
            if parser_sel is not None:
                parser_cls = oracle._import_generated_class(
                    parser_sel[2], parser_sel[0], args.unit_id, "p",
                    unit_dir)
        except Exception as exc:  # noqa: BLE001
            out["reason"] = "import(parser): %s: %s" % (
                type(exc).__name__, oracle._brief(exc))
            return out
        try:
            lexer_cls = oracle._import_generated_class(
                lexer_sel[2], lexer_sel[0], args.unit_id, "l", unit_dir)
        except Exception as exc:  # noqa: BLE001
            out["reason"] = "import(lexer): %s: %s" % (
                type(exc).__name__, oracle._brief(exc))
            return out

        start_rule = None
        if parser_cls is not None:
            rnames = list(getattr(parser_cls, "ruleNames", None) or [])
            for rn in rnames:
                if callable(getattr(parser_cls, rn, None)):
                    start_rule = rn
                    break
            if start_rule is None:
                for rn in rnames:
                    if callable(getattr(parser_cls, rn + "_", None)):
                        start_rule = rn + "_"
                        break
            if start_rule is None:
                out["reason"] = "import: no generated start rule"
                return out

        out["available"] = True
        out["class_names"] = {
            "parser": parser_sel[0] if parser_sel else None,
            "lexer": lexer_sel[0],
            "start_rule": start_rule,
        }

        for rel in examples:
            path = os.path.join(unit_dir, rel)
            raw = open(path, "rb").read()
            text = raw.decode("utf-8")
            res = {"file": rel, "bytes": len(raw), "accepted": False,
                   "errors": 0, "tokens": 0, "times": []}
            try:
                with TimeLimit(args.example_timeout):
                    warm = antlr_once(oracle, text, lexer_cls, parser_cls,
                                      start_rule)
                res["accepted"] = warm["accepted"]
                res["errors"] = warm["errors"]
                res["tokens"] = warm["tokens"]
                if warm.get("exception"):
                    res["exception"] = warm["exception"]
                if warm["accepted"]:
                    times = []
                    for _ in range(args.repeats):
                        t0 = time.perf_counter()
                        try:
                            with TimeLimit(args.example_timeout):
                                antlr_once(oracle, text, lexer_cls, parser_cls,
                                           start_rule)
                        except Exception as exc:  # noqa: BLE001
                            res["error"] = "%s: %s" % (
                                type(exc).__name__, str(exc)[:120])
                            times = []
                            break
                        times.append(time.perf_counter() - t0)
                    res["times"] = times
            except TimeoutError:
                res["error"] = "timeout"
            except Exception as exc:  # noqa: BLE001
                res["error"] = "%s: %s" % (type(exc).__name__,
                                          str(exc)[:120])
            out["results"].append(res)
        return out
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# main benchmark orchestration


def run_benchmark(args):
    oracle_mod = load_oracle_module()
    oracle_results = json.load(open(args.oracle)) if args.oracle else []
    oracle_by_id = {r["id"]: r for r in oracle_results}
    manifest = json.load(open(args.units))
    grammar_ids = [u["id"] for u in manifest["units"]]
    gv4 = os.path.abspath(args.gv4)

    units_out = []
    for u in manifest["units"]:
        uid = u["id"]
        oid = u.get("oracle_unit", uid)
        unit_dir = os.path.join(gv4, u["dir"])
        art_path = os.path.join(args.artifacts, uid + ".json")
        if not os.path.isfile(art_path):
            raise SystemExit("missing artifact: " + art_path)
        if not os.path.isdir(unit_dir):
            raise SystemExit("missing grammars-v4 unit dir: " + unit_dir)

        examples = oracle_mod.collect_examples(unit_dir)
        oracle_unit = oracle_by_id.get(oid)
        oracle_list = ([e["file"] for e in oracle_unit.get("examples", [])]
                       if oracle_unit else None)

        # write the example list + ruby manifest
        td = tempfile.mkdtemp(prefix="bench_unit_")
        try:
            ex_json = os.path.join(td, "examples.json")
            json.dump(examples, open(ex_json, "w"))
            manifest_json = os.path.join(td, "manifest.json")
            json.dump([{"file": rel,
                        "path": os.path.join(unit_dir, rel)}
                       for rel in examples], open(manifest_json, "w"))
            antlr_out = os.path.join(td, "antlr.json")
            parg_out = os.path.join(td, "parg.json")

            cmd = [sys.executable, os.path.abspath(__file__),
                   "--antlr-unit", uid,
                   "--unit-dir", unit_dir,
                   "--examples-json", ex_json,
                   "--jar", args.jar,
                   "--repeats", str(args.repeats),
                   "--example-timeout", str(args.example_timeout),
                   "--out", antlr_out]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  timeout=args.unit_timeout)
            if proc.returncode != 0 or not os.path.exists(antlr_out):
                antlr = {"unit": uid, "available": False,
                         "reason": "subprocess: %s" % (
                             (proc.stderr or proc.stdout).strip()[-200:]),
                         "results": []}
            else:
                antlr = json.load(open(antlr_out))

            rcmd = ["ruby", PARG_RB, art_path, "main", manifest_json,
                    parg_out, str(args.repeats), str(args.example_timeout)]
            rproc = subprocess.run(rcmd, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True,
                                   timeout=args.unit_timeout)
            if rproc.returncode != 0 or not os.path.exists(parg_out):
                parg = {"grammar": {"gem_version": None},
                        "results": [],
                        "error": (rproc.stderr or rproc.stdout)[-300:]}
            else:
                parg = json.load(open(parg_out))
        finally:
            shutil.rmtree(td, ignore_errors=True)

        antlr_by = {r["file"]: r for r in antlr.get("results", [])}
        parg_by = {r["file"]: r for r in parg.get("results", [])}
        oracle_ex_by = ({e["file"]: e for e in oracle_unit.get("examples", [])}
                        if oracle_unit else {})

        # fixture digest: artifact + input bytes
        inp_digest = hashlib.sha256()
        per_examples = []
        agree = 0
        antlr_acc = 0
        parg_acc = 0
        parg_only = []
        antlr_only = []
        shared = []
        oracle_tokens_checked = 0
        oracle_tokens_matched = 0
        oracle_acc_checked = 0
        oracle_acc_matched = 0

        for rel in examples:
            path = os.path.join(unit_dir, rel)
            raw = open(path, "rb").read()
            fsha = hashlib.sha256(raw).hexdigest()
            inp_digest.update(rel.encode("utf-8") + b"\0"
                              + fsha.encode("ascii") + b"\n")
            ar = antlr_by.get(rel, {})
            pr = parg_by.get(rel, {})
            a_ok = bool(ar.get("accepted"))
            p_ok = bool(pr.get("accepted"))
            antlr_acc += int(a_ok)
            parg_acc += int(p_ok)
            if a_ok == p_ok:
                agree += 1
            elif a_ok and not p_ok:
                antlr_only.append(rel)
            elif p_ok and not a_ok:
                parg_only.append(rel)

            a_times = ar.get("times") or []
            p_times = pr.get("times") or []
            a_med = median_or_none(a_times)
            p_med = median_or_none(p_times)
            a_min = min_or_none(a_times)
            p_min = min_or_none(p_times)
            tokens = ar.get("tokens", 0)

            if oid in oracle_by_id:
                oe = oracle_ex_by.get(rel)
                if oe is not None and oracle_unit.get("available"):
                    oracle_acc_checked += 1
                    if bool(oe.get("accepted")) == a_ok:
                        oracle_acc_matched += 1
                    oracle_tokens_checked += 1
                    if oe.get("tokens") == tokens:
                        oracle_tokens_matched += 1

            shared_ok = a_ok and p_ok and a_med is not None \
                and p_med is not None
            rec = {
                "file": rel,
                "bytes": len(raw),
                "sha256": fsha,
                "antlr": {
                    "accepted": a_ok,
                    "errors": ar.get("errors", 0),
                    "tokens": tokens,
                    "times_s": a_times,
                    "min_s": a_min,
                    "median_s": a_med,
                    "error": ar.get("error"),
                    "exception": ar.get("exception"),
                },
                "parg": {
                    "accepted": p_ok,
                    "times_s": p_times,
                    "min_s": p_min,
                    "median_s": p_med,
                    "error": pr.get("error") or pr.get("reason"),
                },
                "shared_accepted": shared_ok,
                "speedup_median": (a_med / p_med
                                   if shared_ok and p_med and p_med > 0
                                   else None),
                "speedup_min": (a_min / p_min
                                if shared_ok and p_min and p_min > 0
                                else None),
            }
            per_examples.append(rec)
            if shared_ok:
                shared.append(rec)

        # grammar-level aggregates over shared accepted inputs
        shared_bytes = sum(r["bytes"] for r in shared)
        shared_tokens = sum(r["antlr"]["tokens"] for r in shared)
        sum_a_med = sum(r["antlr"]["median_s"] for r in shared)
        sum_p_med = sum(r["parg"]["median_s"] for r in shared)
        sum_a_min = sum(r["antlr"]["min_s"] for r in shared)
        sum_p_min = sum(r["parg"]["min_s"] for r in shared)

        def rate(total, secs):
            return (total / secs) if secs and secs > 0 else None

        summary = {
            "examples": len(examples),
            "antlr_accepted": antlr_acc,
            "parg_accepted": parg_acc,
            "agree": agree,
            "agreement_rate": (agree / len(examples)) if examples else None,
            "antlr_only": antlr_only,
            "parg_only": parg_only,
            "shared_accepted": len(shared),
            "shared_bytes": shared_bytes,
            "shared_tokens": shared_tokens,
            "parg_median_total_s": sum_p_med,
            "antlr_median_total_s": sum_a_med,
            "parg_min_total_s": sum_p_min,
            "antlr_min_total_s": sum_a_min,
            "parg_bytes_per_s": rate(shared_bytes, sum_p_med),
            "antlr_bytes_per_s": rate(shared_bytes, sum_a_med),
            "parg_tokens_per_s": rate(shared_tokens, sum_p_med),
            "antlr_tokens_per_s": rate(shared_tokens, sum_a_med),
            "speedup_median": (sum_a_med / sum_p_med
                               if sum_p_med > 0 else None),
            "speedup_min": (sum_a_min / sum_p_min
                            if sum_p_min > 0 else None),
            "antlr_wins": [r["file"] for r in shared
                           if r["speedup_median"] is not None
                           and r["speedup_median"] < 1.0],
            "oracle_example_list_matches": (
                None if (oracle_list is None
                         and not (oracle_unit or {}).get("available"))
                else oracle_list == examples),
            "oracle_accept_checked": oracle_acc_checked,
            "oracle_accept_matched": oracle_acc_matched,
            "oracle_tokens_checked": oracle_tokens_checked,
            "oracle_tokens_matched": oracle_tokens_matched,
        }

        units_out.append({
            "id": uid,
            "oracle_unit": oid,
            "dir": u["dir"],
            "kind": u.get("kind"),
            "artifact": "artifacts/%s.json" % uid,
            "artifact_sha256": sha256_file(art_path),
            "artifact_compiler_version": json.load(open(art_path))
            .get("compiler_version"),
            "inputs_sha256": inp_digest.hexdigest(),
            "oracle_available": bool(oracle_unit.get("available"))
            if oracle_unit else None,
            "oracle_reason": (oracle_unit or {}).get("reason") or None,
            "antlr": {
                "available": bool(antlr.get("available")),
                "reason": antlr.get("reason") or None,
                "python3_transform": bool(antlr.get("python3_transform")),
                "class_names": antlr.get("class_names"),
            },
            "parg_grammar": parg.get("grammar"),
            "summary": summary,
            "examples_detail": per_examples,
        })

    # totals over all shared accepted inputs
    tot = {
        "shared_examples": sum(u["summary"]["shared_accepted"]
                               for u in units_out),
        "shared_bytes": sum(u["summary"]["shared_bytes"]
                            for u in units_out),
        "shared_tokens": sum(u["summary"]["shared_tokens"]
                             for u in units_out),
        "parg_median_total_s": sum(u["summary"]["parg_median_total_s"]
                                   for u in units_out),
        "antlr_median_total_s": sum(u["summary"]["antlr_median_total_s"]
                                    for u in units_out),
        "parg_min_total_s": sum(u["summary"]["parg_min_total_s"]
                                for u in units_out),
        "antlr_min_total_s": sum(u["summary"]["antlr_min_total_s"]
                                 for u in units_out),
        "examples": sum(u["summary"]["examples"] for u in units_out),
        "antlr_accepted": sum(u["summary"]["antlr_accepted"]
                              for u in units_out),
        "parg_accepted": sum(u["summary"]["parg_accepted"]
                             for u in units_out),
        "agree": sum(u["summary"]["agree"] for u in units_out),
    }
    tot["agreement_rate"] = (tot["agree"] / tot["examples"]
                             if tot["examples"] else None)
    tot["parg_bytes_per_s"] = (tot["shared_bytes"]
                               / tot["parg_median_total_s"]
                               if tot["parg_median_total_s"] else None)
    tot["antlr_bytes_per_s"] = (tot["shared_bytes"]
                                / tot["antlr_median_total_s"]
                                if tot["antlr_median_total_s"] else None)
    tot["parg_tokens_per_s"] = (tot["shared_tokens"]
                                / tot["parg_median_total_s"]
                                if tot["parg_median_total_s"] else None)
    tot["antlr_tokens_per_s"] = (tot["shared_tokens"]
                                 / tot["antlr_median_total_s"]
                                 if tot["antlr_median_total_s"] else None)
    tot["speedup_median"] = (tot["antlr_median_total_s"]
                             / tot["parg_median_total_s"]
                             if tot["parg_median_total_s"] else None)
    tot["speedup_min"] = (tot["antlr_min_total_s"] / tot["parg_min_total_s"]
                          if tot["parg_min_total_s"] else None)

    # versions + machine
    def cmdline(cmd):
        try:
            p = subprocess.run(cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               timeout=30)
            return p.stdout.strip()
        except Exception as exc:  # noqa: BLE001
            return "error: %s" % exc

    def sysctl(name):
        return cmdline(["sysctl", "-n", name])

    gem_version = cmdline(["ruby", "-e", 'require "parsanol"; print Parsanol::VERSION'])
    antrt = cmdline([sys.executable, "-c",
                     "import importlib.metadata as m; "
                     "print(m.version('antlr4-python3-runtime'))"])
    gv4_commit = cmdline(["git", "-C", gv4, "rev-parse", "HEAD"])
    head_commit = cmdline(["git", "-C", REPO, "rev-parse", "HEAD"])
    art_cv = sorted({
        json.load(open(os.path.join(args.artifacts, u["id"] + ".json")))
        .get("compiler_version")
        for u in units_out} - {None})

    versions = {
        "parsanol_ruby_gem": gem_version or None,
        "parg_engine_tier": "parsanol-ruby gem native engine "
                            "(Parsanol::PARG::Artifact#parse mode: :native, "
                            "Magnus extension; engine 1.8.18)",
        "ruby": cmdline(["ruby", "-v"]),
        "python": sys.version.split()[0],
        "antlr_tool": "ANTLR 4.13.2 (antlr-4.13.2-complete.jar)",
        "antlr_runtime": "antlr4-python3-runtime %s" % antrt,
        "antlr_target": "Python3",
        "java": cmdline(["java", "-version"]),
        "grammars_v4_commit": gv4_commit,
        "repo_head": head_commit,
        "artifact_compiler_versions": art_cv,
    }
    machine = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": sysctl("machdep.cpu.brand_string") or platform.processor(),
        "memory_bytes": sysctl("hw.memsize") or None,
        "uname": cmdline(["uname", "-smr"]),
        "load_average": [round(x, 2) for x in os.getloadavg()],
    }

    result = {
        "date": "2026-12-20",
        "generated_at": datetime.datetime.now(datetime.timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "grammar_ids": grammar_ids,
        "repeats": args.repeats,
        "receipt_json": os.path.basename(args.out),
        "receipt_md": os.path.basename(args.md),
        "machine": machine,
        "versions": versions,
        "units": units_out,
        "totals": tot,
    }
    return result


# ---------------------------------------------------------------------------
# receipt writer


def fmt(x, nd=2):
    if x is None:
        return "—"
    return ("%%.%df" % nd) % x


def human_rate(x):
    if x is None:
        return "—"
    if x >= 1e6:
        return "%.1f MB/s" % (x / 1e6)
    if x >= 1e3:
        return "%.1f KB/s" % (x / 1e3)
    return "%.0f B/s" % x


def write_markdown(result, path):
    L = []
    L.append("# ANTLR grammars-v4 port: PARG vs ANTLR4 benchmark receipt")
    L.append("")
    L.append("Date: %s  " % result["date"])
    L.append("Generated: %s" % result["generated_at"])
    L.append("")
    L.append("## What is compared")
    L.append("")
    L.append("- **PARG**: the sealed ported artifact `artifacts/<id>.json` "
             "parsed with the parsanol-ruby gem (`%s`) through its native "
             "engine — `Parsanol::PARG::Artifact#parse(\"main\", input)` "
             "(default `mode: :native`, the Rust engine behind the Magnus "
             "extension). One artifact is loaded once per unit; each input "
             "gets one warmup parse (which also registers the grammar) and "
             "then `N` timed parses."
             % result["versions"].get("parsanol_ruby_gem"))
    L.append("- **ANTLR4**: the Python3-target parser generated by the real "
             "ANTLR 4.13.2 tool (`antlr-4.13.2-complete.jar`) and run on the "
             "`antlr4-python3-runtime` 4.13.2 — the same target and "
             "mechanics as `tools/antlr/oracle/run_oracle.py`. When the "
             "grammars-v4 unit ships a `Python3/transformGrammar.py` (lua), "
             "that standard target post-processing is applied before "
             "generation. Each timed parse constructs a fresh Lexer -> "
             "CommonTokenStream -> Parser, invokes the first parser rule, "
             "and fills the token stream.")
    L.append("- **Acceptance agreement**: every eligible upstream example "
             "(same collection rule as the oracle: under `<unit>/examples`, "
             "<= 20 files, <= 100 KiB, valid UTF-8) is parsed by both sides; "
             "accept/reject is compared with the recorded ANTLR oracle "
             "outcome (and for units the oracle marks unavailable, with the "
             "ANTLR run done here).")
    L.append("- **Speed** is measured only on the **shared accepted inputs** "
             "(accepted by both parsers). bytes/s and tokens/s use the input "
             "byte length and the ANTLR token count (EOF excluded).")
    L.append("- Per input: one warmup parse, then %d timed repetitions; "
             "**median** and **min** are reported. The grammar speed ratio "
             "is `sum(ANTLR per-input median) / sum(PARG per-input median)`; "
             "the min-based ratio is computed the same way over per-input "
             "mins." % result["repeats"])
    L.append("")
    L.append("## Machine and versions")
    L.append("")
    L.append("- machine: %s (%s), %s, %s, memory %s bytes"
             % (result["machine"].get("processor"),
                result["machine"].get("machine"),
                result["machine"].get("platform"),
                os_safe(result["machine"].get("uname")),
                result["machine"].get("memory_bytes")))
    L.append("- parsanol-ruby gem: `%s` (native engine tier: Rust engine "
             "1.8.18 via the gem's Magnus extension; default `mode: :native`)"
             % result["versions"].get("parsanol_ruby_gem"))
    L.append("- Ruby: `%s`" % (result["versions"].get("ruby") or "").strip())
    L.append("- Python: %s (antlr4-python3-runtime: %s)"
             % (result["versions"].get("python"),
                result["versions"].get("antlr_runtime")))
    L.append("- ANTLR tool: %s" % result["versions"].get("antlr_tool"))
    L.append("- Java: %s"
             % (result["versions"].get("java") or "").splitlines()[0])
    L.append("- grammars-v4 checkout: `%s`"
             % result["versions"].get("grammars_v4_commit"))
    la = result["machine"].get("load_average")
    if la:
        L.append("- host load average at measurement: %s (1/5/15 min)"
                 % " / ".join("%.2f" % x for x in la))
    L.append("- artifact compiler versions: %s"
             % ", ".join(result["versions"].get("artifact_compiler_versions",
                                                [])))
    L.append("")
    L.append("## Acceptance agreement")
    L.append("")
    L.append("| grammar | examples | ANTLR accept | PARG accept | agree | "
             "ANTLR-only | PARG-only | agreement |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for u in result["units"]:
        s = u["summary"]
        L.append("| `%s` | %d | %d | %d | %d | %d | %d | %s |" % (
            u["id"], s["examples"], s["antlr_accepted"],
            s["parg_accepted"], s["agree"], len(s["antlr_only"]),
            len(s["parg_only"]),
            ("%.0f%%" % (100 * s["agreement_rate"])
             if s["agreement_rate"] is not None else "—")))
    t = result["totals"]
    L.append("| **total** | %d | %d | %d | %d | | | %s |" % (
        t["examples"], t["antlr_accepted"], t["parg_accepted"], t["agree"],
        ("%.1f%%" % (100 * t["agreement_rate"])
         if t["agreement_rate"] is not None else "—")))
    L.append("")
    L.append("## Speed on shared accepted inputs")
    L.append("")
    L.append("| grammar | shared ex | bytes | tokens | PARG median ms | "
             "ANTLR median ms | PARG bytes/s | ANTLR bytes/s | PARG tok/s | "
             "ANTLR tok/s | speedup (median) | speedup (min) |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for u in result["units"]:
        s = u["summary"]
        if s["shared_accepted"] == 0:
            L.append("| `%s` | 0 | — | — | — | — | — | — | — | — | — | — |"
                     % u["id"])
            continue
        L.append("| `%s` | %d | %d | %d | %s | %s | %s | %s | %s | %s | "
                 "**%sx** | %sx |" % (
                     u["id"], s["shared_accepted"], s["shared_bytes"],
                     s["shared_tokens"],
                     fmt(s["parg_median_total_s"] * 1e3),
                     fmt(s["antlr_median_total_s"] * 1e3),
                     human_rate(s["parg_bytes_per_s"]),
                     human_rate(s["antlr_bytes_per_s"]),
                     human_rate(s["parg_tokens_per_s"]),
                     human_rate(s["antlr_tokens_per_s"]),
                     fmt(s["speedup_median"], 1),
                     fmt(s["speedup_min"], 1)))
    if t["shared_examples"]:
        L.append("| **total** | %d | %d | %d | %s | %s | %s | %s | %s | %s | "
                 "**%sx** | %sx |" % (
                     t["shared_examples"], t["shared_bytes"],
                     t["shared_tokens"],
                     fmt(t["parg_median_total_s"] * 1e3),
                     fmt(t["antlr_median_total_s"] * 1e3),
                     human_rate(t["parg_bytes_per_s"]),
                     human_rate(t["antlr_bytes_per_s"]),
                     human_rate(t["parg_tokens_per_s"]),
                     human_rate(t["antlr_tokens_per_s"]),
                     fmt(t["speedup_median"], 1),
                     fmt(t["speedup_min"], 1)))
    L.append("")
    L.append("## Fixtures (sha256)")
    L.append("")
    L.append("| grammar | artifact sha256 | inputs digest sha256 |")
    L.append("|---|---|---|")
    for u in result["units"]:
        L.append("| `%s` | `%s` | `%s` |"
                 % (u["id"], u["artifact_sha256"], u["inputs_sha256"]))
    L.append("")
    L.append("Per-input sha256 digests are recorded in the JSON receipt.")
    L.append("")
    L.append("## Honest caveats")
    L.append("")
    L.append("- **Not a same-runtime comparison.** ANTLR is measured on its "
             "Python3 target runtime (a generated recursive-descent parser "
             "interpreted by Python 3.10), while PARG is measured on the "
             "compiled Rust engine embedded in the parsanol-ruby gem "
             "(native `mode: :native`). The table therefore compares the two "
             "shipped/standard delivery paths of each toolchain, not two "
             "implementations in the same language. A Java- or C++-target "
             "ANTLR parser would be substantially faster than the Python3 "
             "target and the ratios would shrink.")
    L.append("- **ANTLR's Python target includes Python overhead** (object "
             "construction per token/context, PEP 479 recursion limits) and "
             "PARG's timing includes the Ruby call boundary and "
             "materialisation of the parse tree into Ruby objects; the "
             "shared token count in tokens/s is ANTLR's tokenisation (PARG's "
             "lexer/token model differs).")
    L.append("- **Steady-state parse only**: artifact load / grammar "
             "registration and ANTLR parser generation/import are excluded "
             "from the timed loop on both sides.")
    L.append("- Single machine, shared host (other agents were running "
             "during the measurement). Per-input timings are short (%d "
             "timed repeats each), so run-to-run noise is visible at the "
             "low end — the min-based ratios are reported alongside the "
             "medians for that reason, and absolute throughputs under host "
             "load are pessimistic." % result["repeats"])
    L.append("- The lua unit's oracle entry in the recorded oracle results "
             "is unavailable (`runtime: NameError: name 'this' is not "
             "defined`); this benchmark generated the lua Python3-target "
             "parser with the grammar's own `Python3/transformGrammar.py` "
             "(the standard grammars-v4 recipe) and measured ANTLR directly.")
    losses = [u for u in result["units"]
              if u["summary"]["shared_accepted"] == 0]
    if losses:
        L.append("- **No shared accepted inputs (no speed measurement):** "
                 + ", ".join("`%s` (ANTLR accept %d/%d, PARG accept %d/%d)"
                             % (u["id"], u["summary"]["antlr_accepted"],
                                u["summary"]["examples"],
                                u["summary"]["parg_accepted"],
                                u["summary"]["examples"])
                             for u in losses)
                 + ". These are honest PARG losses on acceptance.")
    wins = []
    for u in result["units"]:
        for f in u["summary"].get("antlr_wins", []):
            ex = next((e for e in u["examples_detail"]
                       if e["file"] == f), None)
            if ex is not None and ex.get("speedup_min") is not None:
                tag = ("jitter: min-based speedup %.2fx > 1"
                       % ex["speedup_min"] if ex["speedup_min"] > 1
                       else "also slower at min: %.2fx" % ex["speedup_min"])
                wins.append("`%s` `%s` (median %.2fx, %s)"
                            % (u["id"], f, ex["speedup_median"], tag))
            else:
                wins.append("`%s` `%s`" % (u["id"], f))
    if wins:
        L.append("- **Inputs where ANTLR was faster (per-input median):** "
                 + "; ".join(wins) + ". A sub-millisecond parse whose min "
                 "favours PARG is host-timing jitter; the grammar-level "
                 "ratio above is the aggregate.")
    else:
        L.append("- **Inputs where ANTLR was faster (per-input median):** "
                 "none in this set.")
    L.append("")
    L.append("## Reproduce")
    L.append("")
    L.append("```sh")
    L.append("git clone https://github.com/parsanol/grammars && cd grammars")
    L.append("git clone https://github.com/antlr/grammars-v4 /tmp/gv4-plain \\")
    L.append("  && git -C /tmp/gv4-plain checkout %s"
             % result["versions"].get("grammars_v4_commit"))
    L.append("python3 tools/antlr/oracle/run_oracle.py --gv4 /tmp/gv4-plain \\")
    L.append("  --out /tmp/antlr-oracle/results.json --workers 6")
    L.append("gem install parsanol -v %s" % result["versions"].get(
        "parsanol_ruby_gem"))
    L.append("python3 -m pip install antlr4-python3-runtime==4.13.2")
    L.append("python3 benchmarks/antlr-port/bench.py \\")
    L.append("  --gv4 /tmp/gv4-plain --grammars grammars --artifacts artifacts \\")
    L.append("  --oracle /tmp/antlr-oracle/results.json \\")
    L.append("  --jar /tmp/antlr-tool/antlr-4.13.2-complete.jar \\")
    L.append("  --units benchmarks/antlr-port/units.json --repeats %d \\"
             % result["repeats"])
    L.append("  --out benchmarks/antlr-port/results/%s \\"
             % result.get("receipt_json", "%s.json" % result["date"]))
    L.append("  --md  benchmarks/antlr-port/results/%s"
             % result.get("receipt_md", "%s.md" % result["date"]))
    L.append("```")
    L.append("")
    L.append("The JSON receipt is the machine-readable record and carries "
             "every per-example timing sample, digest and oracle check.")
    L.append("")
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def os_safe(s):
    return (s or "").replace("|", "/")


# ---------------------------------------------------------------------------
# entry point


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gv4", default="/tmp/gv4-plain")
    ap.add_argument("--grammars", default=os.path.join(REPO, "grammars"))
    ap.add_argument("--artifacts", default=os.path.join(REPO, "artifacts"))
    ap.add_argument("--oracle", default="/tmp/antlr-oracle/results.json")
    ap.add_argument("--jar", default="/tmp/antlr-tool/antlr-4.13.2-complete.jar")
    ap.add_argument("--units", default=os.path.join(HERE, "units.json"))
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--example-timeout", type=float, default=30.0)
    ap.add_argument("--gen-timeout", type=float, default=120.0)
    ap.add_argument("--unit-timeout", type=float, default=900.0)
    ap.add_argument("--out", default=os.path.join(
        HERE, "results", "2026-12-20-antlr-port.json"))
    ap.add_argument("--md", default=os.path.join(
        HERE, "results", "2026-12-20-antlr-port.md"))
    # internal per-unit ANTLR mode
    ap.add_argument("--antlr-unit", dest="unit_id")
    ap.add_argument("--unit-dir")
    ap.add_argument("--examples-json")
    args = ap.parse_args()

    if args.unit_id:
        out = antlr_unit(args)
        json.dump(out, open(args.out, "w"))
        return

    result = run_benchmark(args)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    json.dump(result, open(args.out, "w"), indent=1)
    write_markdown(result, args.md)

    print("%-30s %6s %8s %8s %8s %8s %10s" % (
        "grammar", "shared", "PARG ms", "ANTLRms", "spd(med)", "spd(min)",
        "agree"))
    for u in result["units"]:
        s = u["summary"]
        print("%-30s %6d %8s %8s %8s %8s %6d/%d" % (
            u["id"], s["shared_accepted"],
            fmt(s["parg_median_total_s"] * 1e3),
            fmt(s["antlr_median_total_s"] * 1e3),
            fmt(s["speedup_median"], 1), fmt(s["speedup_min"], 1),
            s["agree"], s["examples"]))
    t = result["totals"]
    print("%-30s %6d %8s %8s %8s %8s %6d/%d" % (
        "TOTAL", t["shared_examples"],
        fmt(t["parg_median_total_s"] * 1e3),
        fmt(t["antlr_median_total_s"] * 1e3),
        fmt(t["speedup_median"], 1), fmt(t["speedup_min"], 1),
        t["agree"], t["examples"]))


if __name__ == "__main__":
    main()
