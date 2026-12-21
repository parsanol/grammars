#!/usr/bin/env python3
"""ANTLR4 reference oracle for grammars-v4 units.

For a grammar unit (combined grammar, or parser+lexer pair, or lexer-only
grammar) this tool:

  1. copies the unit's .g4 files into a temp dir and runs the real ANTLR 4
     tool (Python3 target) there, so relative imports / tokenVocab resolve;
  2. imports the generated Lexer/Parser in-process;
  3. feeds every example under <unit>/examples/ (recursively, <= 20 files,
     <= 100 KB each, UTF-8 only) through Lexer -> CommonTokenStream ->
     Parser, calling the first parser rule (ANTLR's start rule), counting
     syntax errors from both lexer and parser;
  4. records {file, accepted, errors, tokens} per example and
     {id, dir, available, reason, generated, examples} per unit.

Files whose name ends with `.errors` are grammars-v4's expected-failure
cases; the oracle records the ACTUAL outcome (it does not force the
expectation).  Grammars whose actions do not survive the Python3 target
(Java actions copied verbatim, missing Java classes, ...) are reported as
oracle_unavailable with a concise reason instead of crashing.

Single-unit usage:
    python3 tools/antlr/oracle/run_oracle.py /tmp/gv4-plain/json

Batch usage:
    python3 tools/antlr/oracle/run_oracle.py \
        --gv4 /tmp/gv4-plain --out /tmp/antlr-oracle/results.json \
        [--workers 6] [--limit N]

Batch output is a JSON list of per-unit results saved to --out, plus a
human-readable SUMMARY.md next to it (also printed to stdout).
"""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_ANTLR = os.path.dirname(HERE)  # .../tools/antlr (holds batch.py)

DEFAULT_JAR = "/tmp/antlr-tool/antlr-4.13.2-complete.jar"
JAR_URL = ("https://repo1.maven.org/maven2/org/antlr/antlr4/4.13.2/"
           "antlr4-4.13.2-complete.jar")

MAX_EXAMPLES = 20
MAX_EXAMPLE_BYTES = 100 * 1024
GEN_TIMEOUT = 120          # seconds for one `java -jar antlr ...` run
WORKER_TIMEOUT = 240       # seconds for one unit (worker subprocess)

HEADER_RE = re.compile(
    r"^\s*(lexer\s+grammar|parser\s+grammar|grammar)\s+(\w+)\s*;", re.M)
VOCAB_RE = re.compile(r"tokenVocab\s*=\s*(\w+)")
CLASS_RE = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:", re.M)

try:
    from antlr4 import InputStream, CommonTokenStream
    from antlr4.error.ErrorListener import ErrorListener
except ImportError:  # pragma: no cover - worker reports this cleanly
    InputStream = CommonTokenStream = None
    class ErrorListener(object):  # type: ignore
        pass


class _CountErrorListener(ErrorListener):
    """Counts syntax errors without printing them."""

    def __init__(self):
        super().__init__()
        self.errors = 0

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        self.errors += 1


# --------------------------------------------------------------------------
# helpers

def _read_text(path, limit=None):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read() if limit is None else fh.read(limit)


def grammar_header(path):
    """Return {kind, name, tokenVocab} from a .g4 header, or None."""
    try:
        text = _read_text(path, 8000)
    except OSError:
        return None
    m = HEADER_RE.search(text)
    if not m:
        return None
    gkind = m.group(1).strip()
    if gkind.startswith("lexer"):
        kind = "lexer"
    elif gkind.startswith("parser"):
        kind = "parser"
    else:
        kind = "combined"
    tv = VOCAB_RE.search(text)
    return {"kind": kind, "name": m.group(2),
            "tokenVocab": tv.group(1) if tv else None}


def collect_examples(unit_dir):
    """Recursively list eligible example files (relative to unit_dir).

    Skips files > 100 KB, non-UTF-8 files, and takes at most 20.
    """
    exdir = os.path.join(unit_dir, "examples")
    if not os.path.isdir(exdir):
        return []
    out = []
    for dirpath, dirnames, filenames in os.walk(exdir):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            try:
                if not os.path.isfile(full):
                    continue
                if os.path.getsize(full) > MAX_EXAMPLE_BYTES:
                    continue
                with open(full, "rb") as fh:
                    data = fh.read()
                data.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            rel = os.path.relpath(full, unit_dir).replace(os.sep, "/")
            out.append(rel)
            if len(out) >= MAX_EXAMPLES:
                return out
    return out


def _brief(s, limit=200):
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s[:limit]


def _antlr_error_detail(output, tmpdir, limit=220):
    """Extract a concise error description from ANTLR tool output."""
    lines = []
    for raw in (output or "").splitlines():
        ln = raw.strip()
        if "error(" in ln or "error:" in ln:
            lines.append(ln)
    if not lines:
        lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    joined = " | ".join(lines[:2])
    if tmpdir:
        joined = joined.replace(tmpdir + os.sep, "").replace(tmpdir, "")
    return _brief(joined, limit)


def ensure_jar(jar_path):
    if os.path.isfile(jar_path):
        return jar_path
    parent = os.path.dirname(os.path.abspath(jar_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    urllib.request.urlretrieve(JAR_URL, jar_path)
    return jar_path


def _token_count(stream):
    """Number of tokens consumed/existing, excluding EOF."""
    toks = getattr(stream, "tokens", None)
    if not toks:
        return 0
    n = len(toks)
    if n and getattr(toks[-1], "type", None) == -1:  # Token.EOF
        n -= 1
    return n


def _run_example(text, lexer_cls, parser_cls, start_rule):
    """Parse one example.

    Return {accepted, errors, tokens, exception}; `exception` is
    {type, msg} when generated code / actions raised an uncaught exception
    (RecursionError excepted, which is treated as a rejection).
    """
    stream = None
    lerr = None
    perr = None
    thrown = False
    exception = None
    try:
        lexer = lexer_cls(InputStream(text))
        lerr = _CountErrorListener()
        lexer.removeErrorListeners()
        lexer.addErrorListener(lerr)
        stream = CommonTokenStream(lexer)
        if parser_cls is not None:
            perr = _CountErrorListener()
            parser = parser_cls(stream)
            parser.removeErrorListeners()
            parser.addErrorListener(perr)
            try:
                getattr(parser, start_rule)()
            except RecursionError:
                thrown = True
            except Exception as e:  # noqa: BLE001 - semantic action / predicate bug
                thrown = True
                exception = {"type": type(e).__name__,
                             "msg": _brief(e, 160)}
    except RecursionError:
        thrown = True
    except Exception as e:  # noqa: BLE001 - lexer/parser construction failure
        thrown = True
        exception = {"type": type(e).__name__, "msg": _brief(e, 160)}
    tokens = 0
    if stream is not None:
        try:
            stream.fill()
        except RecursionError:
            pass
        except Exception as e:  # noqa: BLE001
            if exception is None:
                exception = {"type": type(e).__name__, "msg": _brief(e, 160)}
        try:
            tokens = _token_count(stream)
        except Exception:  # noqa: BLE001
            tokens = 0
    errors = ((lerr.errors if lerr is not None else 0)
              + (perr.errors if perr is not None else 0)
              + (1 if thrown else 0))
    return {"accepted": errors == 0, "errors": errors, "tokens": tokens,
            "exception": exception}


def _load_generated_module(path, uid, tag):
    """Import a generated Python module under a unique module name."""
    d = os.path.dirname(path)
    if d not in sys.path:
        sys.path.insert(0, d)
    digest = hashlib.md5((uid + "|" + tag + "|" + path).encode()).hexdigest()[:10]
    base = os.path.splitext(os.path.basename(path))[0]
    uname = "_oracle_%s_%s_%s" % (digest, tag, base)
    spec = importlib.util.spec_from_file_location(uname, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[uname] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(uname, None)
        raise
    return mod


def _locate_support_py(unit_dir, modname):
    """Find a support module (e.g. a superClass base) under the unit dir.

    The Python3 target emits `from <Base> import <Base>` for grammars with
    `superClass = <Base>`; grammars-v4 ships those bases in target-specific
    subdirectories (often `Python/` or `Python3/`) next to the .g4 files.
    """
    target = modname.replace(".", "/") + ".py"
    if "/" in modname or os.sep in modname:
        return None
    hits = []
    for dirpath, dirnames, filenames in os.walk(unit_dir):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in (".git", "examples"))
        if target in filenames:
            hits.append(os.path.join(dirpath, target))
    if not hits:
        return None
    pyhits = [h for h in hits
              if "python" in os.path.relpath(h, unit_dir).lower()]
    return sorted(pyhits or hits)[0]


def _import_generated_class(path, cls_name, uid, tag, unit_dir):
    """Import generated module, resolving missing superClass support files."""
    last_err = None
    for attempt in range(3):
        try:
            mod = _load_generated_module(path, uid, tag + str(attempt))
            return getattr(mod, cls_name)
        except ModuleNotFoundError as e:
            last_err = e
            missing = getattr(e, "name", None)
            loc = _locate_support_py(unit_dir, missing) if missing else None
            if loc is None:
                raise
            dest = os.path.join(os.path.dirname(path), os.path.basename(loc))
            src_dir = os.path.dirname(loc)
            # Copy the support module and its sibling .py helpers (target
            # base classes often lazily import SymbolTable-like modules).
            try:
                for fn in sorted(os.listdir(src_dir)):
                    if not fn.endswith(".py"):
                        continue
                    src = os.path.join(src_dir, fn)
                    dst = os.path.join(os.path.dirname(path), fn)
                    if os.path.isfile(src) and not os.path.exists(dst):
                        shutil.copyfile(src, dst)
            except OSError:
                pass
            # loop: retry the import with the support file in place
    raise last_err


# --------------------------------------------------------------------------
# one unit

def evaluate_unit(unit, unit_dir, jar_path, gen_timeout=GEN_TIMEOUT):
    """Run the ANTLR4 oracle on one grammar unit.

    Returns {id, dir, available, reason, generated, examples}.
    """
    uid = unit.get("id") or os.path.basename(os.path.abspath(unit_dir))
    udir_attr = unit.get("dir", ".")

    def fail(reason, generated=False):
        return {"id": uid, "dir": udir_attr, "available": False,
                "reason": _brief(reason, 240), "generated": bool(generated),
                "examples": []}

    files = [f for f in (unit.get("files") or [])
             if os.path.isfile(os.path.join(unit_dir, f))]
    if not files:
        try:
            files = sorted(f for f in os.listdir(unit_dir)
                           if f.endswith(".g4")
                           and os.path.isfile(os.path.join(unit_dir, f)))
        except OSError:
            files = []
    if not files:
        return fail("no_grammar: no .g4 files found")

    headers = {}
    for f in files:
        h = grammar_header(os.path.join(unit_dir, f))
        if h:
            headers[f] = h

    main = unit.get("main")
    if main not in files:
        cand = sorted(
            files,
            key=lambda f: (0 if headers.get(f, {}).get("kind") == "combined"
                           else 1 if headers.get(f, {}).get("kind") == "parser"
                           else 2, f))
        main = cand[0]
    mh = headers.get(main, {})
    kind = mh.get("kind") or unit.get("kind") or "combined"
    if kind not in ("combined", "parser", "lexer"):
        kind = "combined"
    gname = (mh.get("name") or unit.get("name")
             or os.path.splitext(os.path.basename(main))[0])

    # Order so tokenVocab dependencies are processed first:
    # lexer grammars, then combined grammars, then parser grammars.
    def file_order(f):
        k = headers.get(f, {}).get("kind")
        return (0 if k == "lexer" else
                1 if k == "combined" else
                2 if k == "parser" else 3, f)

    ordered = sorted(files, key=file_order)

    tmpdir = tempfile.mkdtemp(prefix="antlr_oracle_")
    try:
        for f in ordered:
            shutil.copyfile(os.path.join(unit_dir, f),
                            os.path.join(tmpdir, os.path.basename(f)))

        cmd = ["java", "-jar", jar_path, "-Dlanguage=Python3", "-o", "gen"]
        cmd += [os.path.basename(f) for f in ordered]
        try:
            proc = subprocess.run(
                cmd, cwd=tmpdir, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, errors="replace",
                timeout=gen_timeout)
        except subprocess.TimeoutExpired:
            return fail("generate: ANTLR tool timed out after %ss" % gen_timeout)
        except OSError as e:
            return fail("generate: %s: %s" % (type(e).__name__, e))

        gen_dir = os.path.join(tmpdir, "gen")
        py_files = []
        if os.path.isdir(gen_dir):
            for dirpath, dirnames, filenames in os.walk(gen_dir):
                dirnames.sort()
                for fn in sorted(filenames):
                    if fn.endswith(".py"):
                        py_files.append(os.path.join(dirpath, fn))

        if proc.returncode != 0:
            detail = _antlr_error_detail(proc.stdout + "\n" + proc.stderr,
                                         tmpdir)
            return fail("generate: %s" % (
                detail or "ANTLR tool exited %d" % proc.returncode))
        if not py_files:
            detail = _antlr_error_detail(proc.stdout + "\n" + proc.stderr,
                                         tmpdir)
            return fail("generate: no Python files generated%s" % (
                (": " + detail) if detail else ""))

        generated = True

        # Locate generated Parser / Lexer classes by scanning the files.
        # Top-level classes only (context classes are nested/indented).
        classes = []  # (class_name, base_text, path)
        for p in py_files:
            try:
                txt = _read_text(p)
            except OSError:
                continue
            for m in CLASS_RE.finditer(txt):
                classes.append((m.group(1), m.group(2).strip(), p))

        def class_base_kind(base):
            if "Listener" in base or "Visitor" in base:
                return None
            if "Lexer" in base:
                return "lexer"
            if "Parser" in base:
                return "parser"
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
                lexnames = sorted({h["name"] for h in headers.values()
                                   if h["kind"] == "lexer"})
                if len(lexnames) == 1:
                    vocab = lexnames[0]
            exp_lexer = vocab
        else:  # lexer-only
            exp_lexer = gname

        def pick(wanted_kind, expected):
            # 1. exact expected class name (works for superClass=/Base names)
            if expected:
                for c in classes:
                    if c[0] == expected:
                        return c
            # 2. classify by base class name
            cands = [c for c in classes
                     if class_base_kind(c[1]) == wanted_kind]
            if cands:
                if expected:
                    for c in cands:
                        if expected.lower() in c[0].lower() or \
                                c[0].lower() in expected.lower():
                            return c
                if len(cands) > 1:
                    for c in cands:
                        if gname.lower() in c[0].lower():
                            return c
                return cands[0]
            return None

        parser_sel = pick("parser", exp_parser) if kind != "lexer" else None
        lexer_sel = pick("lexer", exp_lexer)

        if kind != "lexer" and parser_sel is None:
            return fail("generate: no generated Parser class", generated=True)
        if lexer_sel is None:
            return fail("generate: no generated Lexer class", generated=True)

        # Import the generated modules.
        parser_cls = None
        if parser_sel is not None:
            try:
                parser_cls = _import_generated_class(
                    parser_sel[2], parser_sel[0], uid, "p", unit_dir)
            except Exception as e:  # noqa: BLE001 - Java actions, bad code
                return fail("import: %s: %s" % (type(e).__name__, _brief(e)),
                            generated=True)
        try:
            lexer_cls = _import_generated_class(
                lexer_sel[2], lexer_sel[0], uid, "l", unit_dir)
        except Exception as e:  # noqa: BLE001
            return fail("import: %s: %s" % (type(e).__name__, _brief(e)),
                        generated=True)

        # Start rule = first parser rule (ANTLR convention).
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
                if rnames:
                    return fail(
                        "import: start rule %r has no generated method"
                        % rnames[0], generated=True)
                return fail("import: parser has no ruleNames", generated=True)
            # Rule methods that require positional arguments cannot be
            # invoked as a start rule.
            try:
                sig = inspect.signature(getattr(parser_cls, start_rule))
                params = list(sig.parameters.values())[1:]
                req = [p for p in params
                       if p.default is inspect.Parameter.empty
                       and p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                      inspect.Parameter.POSITIONAL_OR_KEYWORD)]
                if req:
                    return fail(
                        "runtime: start rule %r requires arguments (%s)"
                        % (start_rule, ", ".join(p.name for p in req)),
                        generated=True)
            except (TypeError, ValueError):
                pass

        if InputStream is None or CommonTokenStream is None:
            return fail("import: python antlr4 runtime not importable",
                        generated=True)

        examples_out = []
        for rel in collect_examples(unit_dir):
            full = os.path.join(unit_dir, rel)
            try:
                # newline="" keeps CRLF byte-for-byte: Python's default
                # universal-newline translation would turn \r\n into \n
                # and make ANTLR reject CRLF-only grammars (e.g. gopher's
                # `'\r\n'` terminals) that the Java oracle reads verbatim.
                with open(full, "r", encoding="utf-8", newline="") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            res = _run_example(text, lexer_cls, parser_cls, start_rule)
            if res.get("exception") is not None:
                # An uncaught Python exception from generated code (e.g. a
                # Java semantic action copied verbatim) means the Python3
                # target cannot serve as the reference oracle for this
                # unit; report it as unavailable rather than as a rejection.
                exc = res["exception"]
                return fail("runtime: %s: %s" % (exc["type"], exc["msg"]),
                            generated=True)
            examples_out.append({
                "file": rel,
                "accepted": bool(res["accepted"]),
                "errors": int(res["errors"]),
                "tokens": int(res["tokens"]),
            })

        return {"id": uid, "dir": udir_attr, "available": True,
                "reason": "", "generated": True, "examples": examples_out}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------
# worker (one fresh process per unit: isolates generated module names,
# crashes and semantic-action side effects from the batch driver)

def _worker_result(payload):
    unit = payload["unit"]
    unit_dir = payload["unit_dir"]
    jar = payload["jar"]
    gen_timeout = payload.get("gen_timeout", GEN_TIMEOUT)
    try:
        return evaluate_unit(unit, unit_dir, jar, gen_timeout)
    except Exception as e:  # noqa: BLE001
        return {"id": unit.get("id"), "dir": unit.get("dir"),
                "available": False,
                "reason": _brief("runtime: %s: %s" % (type(e).__name__, e), 240),
                "generated": False, "examples": []}


def _run_worker_subprocess(payload, worker_timeout):
    unit = payload["unit"]
    fd, out_path = tempfile.mkstemp(prefix="antlr_oracle_unit_", suffix=".json")
    os.close(fd)
    try:
        try:
            proc = subprocess.run(
                [sys.executable, os.path.abspath(__file__),
                 "--worker-out", out_path],
                input=json.dumps(payload), text=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=worker_timeout)
        except subprocess.TimeoutExpired:
            return {"id": unit.get("id"), "dir": unit.get("dir"),
                    "available": False,
                    "reason": "timeout: unit exceeded %ss" % worker_timeout,
                    "generated": False, "examples": []}
        txt = ""
        try:
            with open(out_path, "r", encoding="utf-8") as fh:
                txt = fh.read().strip()
        except OSError:
            pass
        if txt:
            try:
                return json.loads(txt)
            except json.JSONDecodeError:
                pass
        tail = ""
        if proc.stderr:
            lines = [ln.strip() for ln in proc.stderr.splitlines() if ln.strip()]
            if lines:
                tail = lines[-1][:180]
        return {"id": unit.get("id"), "dir": unit.get("dir"),
                "available": False,
                "reason": _brief("worker: exited %s%s" % (
                    proc.returncode, (": " + tail) if tail else ""), 240),
                "generated": False, "examples": []}
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass


# --------------------------------------------------------------------------
# summary

def reason_bucket(reason):
    reason = (reason or "").strip()
    if not reason:
        return "(no reason)"
    m = re.match(r"([A-Za-z_]+):\s*(.*)", reason)
    if not m:
        return reason.split()[0]
    cat, rest = m.group(1), m.group(2)
    if cat == "generate":
        em = re.search(r"error\((\d+)\)", rest)
        if em:
            return "generate: ANTLR error(%s)" % em.group(1)
        if "timed out" in rest:
            return "generate: timeout"
        if "no Python files" in rest:
            return "generate: no Python files"
        if "no generated" in rest:
            return "generate: missing generated class"
        return "generate: other"
    if cat == "import":
        em = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", rest)
        return "import: %s" % (em.group(1) if em else "other")
    if cat == "runtime":
        if rest.startswith("start rule"):
            return "runtime: start rule requires arguments"
        em = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", rest)
        return "runtime: %s" % (em.group(1) if em else "other")
    if cat == "timeout":
        return "timeout"
    if cat == "worker":
        return "worker crash"
    return cat


def build_summary(results, total_discovered, elapsed, gv4):
    avail = [r for r in results if r.get("available")]
    unavail = [r for r in results if not r.get("available")]
    generated = sum(1 for r in results if r.get("generated"))
    exs = [e for r in results for e in r.get("examples", [])]
    accepted = sum(1 for e in exs if e.get("accepted"))
    rejected = len(exs) - accepted
    exp_fail = [e for e in exs if e["file"].endswith(".errors")]
    exp_accept = [e for e in exs if not e["file"].endswith(".errors")]
    errors_accepted = sum(1 for e in exp_fail if e["accepted"])
    errors_rejected = len(exp_fail) - errors_accepted
    accept_rejected = sum(1 for e in exp_accept if not e["accepted"])

    buckets = Counter()
    samples = {}
    for r in unavail:
        b = reason_bucket(r.get("reason", ""))
        buckets[b] += 1
        samples.setdefault(b, r.get("reason", ""))

    lines = []
    lines.append("# ANTLR4 reference oracle summary")
    lines.append("")
    lines.append("- gv4 root: `%s`" % gv4)
    lines.append("- units discovered: %d" % total_discovered)
    lines.append("- units attempted: %d" % len(results))
    lines.append("- oracle available (generated + ran): %d" % len(avail))
    lines.append("- oracle unavailable: %d" % len(unavail))
    lines.append("- generated ok: %d" % generated)
    lines.append("- elapsed: %.1fs" % elapsed)
    lines.append("")
    lines.append("## Examples")
    lines.append("")
    lines.append("- total examples: %d" % len(exs))
    lines.append("- accepted: %d" % accepted)
    lines.append("- rejected: %d" % rejected)
    lines.append("- expected-accept files (no .errors): %d" % len(exp_accept))
    lines.append("- expected-fail files (.errors): %d" % len(exp_fail))
    lines.append("  - `.errors` rejected as expected: %d" % errors_rejected)
    lines.append("  - `.errors` unexpectedly accepted: %d" % errors_accepted)
    lines.append("  - regular examples unexpectedly rejected: %d"
                 % accept_rejected)
    lines.append("")
    lines.append("## Top oracle-unavailable reasons")
    lines.append("")
    if not buckets:
        lines.append("(none)")
    else:
        lines.append("| count | reason | example reason text |")
        lines.append("|---:|---|---|")
        for b, n in buckets.most_common(15):
            sample = _brief(samples.get(b, "").replace("|", "\\|"), 140)
            lines.append("| %d | %s | %s |" % (n, b, sample))
    lines.append("")
    text = "\n".join(lines)
    return text, {
        "units_discovered": total_discovered,
        "units_attempted": len(results),
        "oracle_available": len(avail),
        "oracle_unavailable": len(unavail),
        "generated": generated,
        "examples_total": len(exs),
        "examples_accepted": accepted,
        "examples_rejected": rejected,
        "expected_fail_files": len(exp_fail),
        "errors_rejected_as_expected": errors_rejected,
        "errors_unexpectedly_accepted": errors_accepted,
        "regular_unexpectedly_rejected": accept_rejected,
        "top_failure_reasons": [{"reason": b, "count": n,
                                 "sample": samples.get(b, "")}
                                for b, n in buckets.most_common(15)],
        "elapsed_s": round(elapsed, 2),
    }


# --------------------------------------------------------------------------
# single unit mode

def _fallback_unit_from_dir(absdir):
    base = os.path.basename(absdir)
    files = sorted(f for f in os.listdir(absdir)
                   if f.endswith(".g4")
                   and os.path.isfile(os.path.join(absdir, f)))
    headers = {}
    for f in files:
        h = grammar_header(os.path.join(absdir, f))
        if h:
            headers[f] = h
    cand = sorted(
        files,
        key=lambda f: (0 if headers.get(f, {}).get("kind") == "combined"
                       else 1 if headers.get(f, {}).get("kind") == "parser"
                       else 2, f))
    if not cand:
        return None
    main = cand[0]
    mh = headers.get(main, {})
    return {"id": base, "dir": base, "name": mh.get("name") or base,
            "kind": mh.get("kind") or "combined", "main": main,
            "files": files}


def resolve_single_unit(grammar_dir):
    absdir = os.path.abspath(grammar_dir)
    parent = os.path.dirname(absdir)
    base = os.path.basename(absdir)
    unit = None
    try:
        if TOOLS_ANTLR not in sys.path:
            sys.path.insert(0, TOOLS_ANTLR)
        import batch as batch_mod
        units = batch_mod.discover_units(parent)
        matches = [u for u in units if os.path.normpath(u["dir"]) == base]
        if matches:
            unit = matches[0]
            if len(matches) > 1:
                print("note: %d grammar units live in %s; evaluating %r"
                      % (len(matches), absdir, unit["id"]), file=sys.stderr)
    except Exception:  # noqa: BLE001 - fall back to a flat dir scan
        unit = None
    if unit is None:
        unit = _fallback_unit_from_dir(absdir)
    return unit


# --------------------------------------------------------------------------
# CLI

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="ANTLR4 reference oracle for grammars-v4 units")
    ap.add_argument("grammar_dir", nargs="?",
                    help="a single grammar unit directory "
                         "(e.g. /tmp/gv4-plain/json)")
    ap.add_argument("--gv4", help="grammars-v4 checkout root (batch mode)")
    ap.add_argument("--out", help="results JSON path (required in batch mode)")
    ap.add_argument("--workers", type=int, default=6,
                    help="parallel units in batch mode (default: 6)")
    ap.add_argument("--limit", type=int, default=0,
                    help="only process the first N units (0 = all)")
    ap.add_argument("--jar", default=os.environ.get("ANTLR_JAR", DEFAULT_JAR),
                    help="path to antlr-4.13.2-complete.jar")
    ap.add_argument("--timeout", type=int, default=WORKER_TIMEOUT,
                    help="per-unit timeout in seconds (default: %d)"
                         % WORKER_TIMEOUT)
    ap.add_argument("--worker-out", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    # Internal worker mode: stdin JSON payload -> result file.
    if args.worker_out:
        try:
            payload = json.loads(sys.stdin.read())
            res = _worker_result(payload)
        except Exception as e:  # noqa: BLE001
            res = {"id": None, "dir": None, "available": False,
                   "reason": _brief("worker: %s: %s"
                                    % (type(e).__name__, e), 240),
                   "generated": False, "examples": []}
        with open(args.worker_out, "w", encoding="utf-8") as fh:
            json.dump(res, fh)
        return 0

    if args.gv4:
        if not args.out:
            ap.error("--out is required with --gv4")
        if TOOLS_ANTLR not in sys.path:
            sys.path.insert(0, TOOLS_ANTLR)
        from batch import discover_units
        units_all = discover_units(args.gv4)
        total_discovered = len(units_all)
        units = units_all[:args.limit] if args.limit and args.limit > 0 else units_all
        jar = ensure_jar(args.jar)
        out_abs = os.path.abspath(args.out)
        os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)

        gv4_abs = os.path.abspath(args.gv4)
        results = [None] * len(units)
        t0 = time.time()
        done = 0

        def task(i, u):
            payload = {"unit": u,
                       "unit_dir": os.path.join(gv4_abs, u["dir"]),
                       "jar": jar, "gen_timeout": GEN_TIMEOUT}
            try:
                r = _run_worker_subprocess(payload, args.timeout)
            except Exception as e:  # noqa: BLE001
                r = {"id": u.get("id"), "dir": u.get("dir"),
                     "available": False,
                     "reason": _brief("worker: %s: %s"
                                      % (type(e).__name__, e), 240),
                     "generated": False, "examples": []}
            if not isinstance(r, dict):
                r = {"id": u.get("id"), "dir": u.get("dir"),
                     "available": False, "reason": "worker: bad result",
                     "generated": False, "examples": []}
            r.setdefault("id", u.get("id"))
            r.setdefault("dir", u.get("dir"))
            r.setdefault("available", False)
            r.setdefault("reason", "")
            r.setdefault("generated", False)
            r.setdefault("examples", [])
            return i, r

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=max(1, args.workers)) as ex:
            futs = [ex.submit(task, i, u) for i, u in enumerate(units)]
            for fut in concurrent.futures.as_completed(futs):
                i, r = fut.result()
                results[i] = r
                done += 1
                if done % 20 == 0 or done == len(units):
                    print("[%d/%d] %.1fs" % (done, len(units),
                                             time.time() - t0),
                          file=sys.stderr, flush=True)

        with open(out_abs, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=1)
        elapsed = time.time() - t0
        summary_md, summary = build_summary(
            results, total_discovered, elapsed, args.gv4)
        summary_path = os.path.join(os.path.dirname(out_abs), "SUMMARY.md")
        with open(summary_path, "w", encoding="utf-8") as fh:
            fh.write(summary_md)
        with open(os.path.join(os.path.dirname(out_abs), "summary.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=1)
        print(summary_md)
        return 0

    if args.grammar_dir:
        absdir = os.path.abspath(args.grammar_dir)
        if not os.path.isdir(absdir):
            ap.error("not a directory: %s" % args.grammar_dir)
        unit = resolve_single_unit(args.grammar_dir)
        if unit is None:
            ap.error("no .g4 grammar found in %s" % args.grammar_dir)
        jar = ensure_jar(args.jar)
        res = evaluate_unit(unit, absdir, jar, GEN_TIMEOUT)
        text = json.dumps(res, indent=1)
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".",
                        exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        print(text)
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
