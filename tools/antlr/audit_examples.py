#!/usr/bin/env python3
"""Run the upstream example set through the compiled PARG artifacts.

Takes the ANTLR oracle results (tools/antlr/oracle/run_oracle.py) and
parses every example the oracle tried (plus the units the oracle could not
run: their eligible example files, collected with the oracle's own
collect_examples rule) through the compiled artifact of the corresponding
ANTLR-ported grammar, via tools/antlr/run_examples.rb.

For each unit records accept/reject/timeout/skip counts, oracle agreement,
oracle-only accepts (ANTLR accepts, PARG does not) and PARG-only accepts,
and whether the unit accepts at least one upstream example.

Usage:
  python3 tools/antlr/audit_examples.py \
      --gv4 /path/to/grammars-v4 \
      --oracle oracle-results.json \
      --grammars grammars --artifacts artifacts \
      --out audit-results.json [--workers 6] [--parsanol-version 1.8.18.3]
"""

import argparse
import concurrent.futures
import datetime
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run_examples.rb")
ORACLE_PY = os.path.join(HERE, "oracle", "run_oracle.py")

# The four grammars-v4 directory ids that collide with this repo's own
# hand-written flavors; the ported grammar/artifact carries the _antlr
# suffix (see README.md).
COLLIDING = {"json", "csv", "toml", "lua"}

# Deep but legitimate parses recurse on the Ruby stack: the default 1 MiB
# VM stack overflows (SystemStackError) on e.g. logo/ucb-logo tree.txt.
# Raise the runner process's Ruby thread stack (16 MiB).
RUBY_STACK_ENV = {
    "RUBY_THREAD_VM_STACK_SIZE": str(16 * 1024 * 1024),
    "RUBY_THREAD_MACHINE_STACK_SIZE": str(16 * 1024 * 1024),
}


def artifact_id(uid):
    return uid + "_antlr" if uid in COLLIDING else uid


def load_collect_examples():
    import importlib.util

    spec = importlib.util.spec_from_file_location("antlr_oracle_lib",
                                                  ORACLE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.collect_examples


def run_unit(uid, rec_dir, examples, artifact_path, gv4, parsanol_version,
             timeout):
    """Run one unit's examples through run_examples.rb.

    `examples` is a list of {"file": rel, "oracle": bool|None}.
    """
    manifest = [{"file": ex["file"],
                 "path": os.path.join(gv4, rec_dir, ex["file"])}
                for ex in examples]
    with tempfile.TemporaryDirectory() as td:
        mf = os.path.join(td, "manifest.json")
        of = os.path.join(td, "out.json")
        with open(mf, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh)
        if parsanol_version:
            cmd = ["ruby", "-e",
                   'gem "parsanol", "= %s"; load ARGV.shift'
                   % parsanol_version,
                   RUNNER, artifact_path, "main", mf, of]
        else:
            cmd = ["ruby", RUNNER, artifact_path, "main", mf, of]
        env = dict(os.environ)
        env.update(RUBY_STACK_ENV)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return {"runner_error": "timeout", "results": []}
        if r.returncode != 0:
            return {"runner_error": (r.stderr or r.stdout).strip()[-300:],
                    "results": []}
        try:
            with open(of, encoding="utf-8") as fh:
                return {"results": json.load(fh)}
        except (OSError, ValueError) as exc:
            return {"runner_error": "%s: %s" % (type(exc).__name__, exc),
                    "results": []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gv4", required=True)
    ap.add_argument("--oracle", required=True)
    ap.add_argument("--grammars", required=True)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--parsanol-version", default="1.8.18.3",
                    help="pin the parsanol gem version (empty = default)")
    ap.add_argument("--timeout", type=int, default=900,
                    help="per-unit runner timeout (seconds)")
    args = ap.parse_args()

    with open(args.oracle, encoding="utf-8") as fh:
        oracle_list = json.load(fh)
    by_id = {r["id"]: r for r in oracle_list}
    collect_examples = load_collect_examples()

    jobs = []
    for uid in sorted(by_id):
        rec = by_id[uid]
        dirname = rec.get("dir")
        available = bool(rec.get("available"))
        examples = []
        if available:
            for ex in rec.get("examples") or []:
                examples.append({"file": ex["file"],
                                 "oracle": bool(ex.get("accepted"))})
        elif dirname:
            unit_dir = os.path.join(args.gv4, dirname)
            for rel in collect_examples(unit_dir):
                examples.append({"file": rel, "oracle": None})
        aid = artifact_id(uid)
        apath = os.path.join(args.artifacts, aid + ".json")
        gpath = os.path.join(args.grammars, aid + ".parg")
        jobs.append({
            "id": uid,
            "dir": dirname,
            "artifact_id": aid,
            "oracle_available": available,
            "oracle_reason": rec.get("reason", "") if not available else "",
            "has_artifact": os.path.exists(apath),
            "has_grammar": os.path.exists(gpath),
            "examples": examples,
            "artifact_path": apath,
        })

    def work(job):
        res = {
            "id": job["id"],
            "dir": job["dir"],
            "artifact_id": job["artifact_id"],
            "oracle_available": job["oracle_available"],
            "oracle_reason": job["oracle_reason"],
            "has_artifact": job["has_artifact"],
            "has_grammar": job["has_grammar"],
            "examples": len(job["examples"]),
            "oracle_accepted": sum(1 for e in job["examples"]
                                   if e["oracle"] is True),
            "oracle_rejected": sum(1 for e in job["examples"]
                                   if e["oracle"] is False),
            "parg_accepted": 0,
            "parg_rejected": 0,
            "parg_timeout": 0,
            "parg_skip": 0,
            "agree": 0,
            "oracle_only": 0,
            "parg_only": 0,
            "mismatches": 0,
            "accepts_upstream": False,
            "accepts_oracle_accepted": False,
            "per_example": [],
        }
        if not job["examples"] or not job["has_artifact"]:
            if job["examples"] and not job["has_artifact"]:
                res["runner_error"] = "missing artifact"
            return res
        out = run_unit(job["id"], job["dir"], job["examples"],
                       job["artifact_path"], args.gv4,
                       args.parsanol_version, args.timeout)
        if out.get("runner_error"):
            res["runner_error"] = out["runner_error"]
            return res
        status = {x["file"]: x["status"] for x in out["results"]}
        for ex in job["examples"]:
            st = status.get(ex["file"], "skip")
            if st == "accept":
                res["parg_accepted"] += 1
            elif st == "reject":
                res["parg_rejected"] += 1
            elif st == "timeout":
                res["parg_timeout"] += 1
            else:
                res["parg_skip"] += 1
            if ex["oracle"] is not None:
                want = bool(ex["oracle"])
                got = st == "accept"
                if st in ("accept", "reject"):
                    if got == want:
                        res["agree"] += 1
                    else:
                        res["mismatches"] += 1
                else:
                    res["mismatches"] += 1
                if want and not got:
                    res["oracle_only"] += 1
                if (not want) and got:
                    res["parg_only"] += 1
            res["per_example"].append({
                "file": ex["file"],
                "oracle": ex["oracle"],
                "parg": st,
            })
        res["accepts_upstream"] = res["parg_accepted"] > 0
        res["accepts_oracle_accepted"] = any(
            e["oracle"] is True and e["parg"] == "accept"
            for e in res["per_example"])
        return res

    results = []
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.workers) as pool:
        for n, res in enumerate(pool.map(work, jobs)):
            results.append(res)
            if (n + 1) % 25 == 0 or n + 1 == len(jobs):
                print("[%d/%d]" % (n + 1, len(jobs)), flush=True)

    totals = {
        "units": len(results),
        "units_with_examples": sum(1 for r in results if r["examples"] > 0),
        "units_artifact": sum(1 for r in results
                              if r["has_artifact"] and r["examples"] > 0),
        "oracle_available": sum(1 for r in results
                                if r["oracle_available"]),
        "oracle_available_with_examples": sum(
            1 for r in results
            if r["oracle_available"] and r["examples"] > 0),
        "examples": sum(r["examples"] for r in results),
        "oracle_accepted": sum(r["oracle_accepted"] for r in results),
        "oracle_rejected": sum(r["oracle_rejected"] for r in results),
        "parg_accepted": sum(r["parg_accepted"] for r in results),
        "parg_rejected": sum(r["parg_rejected"] for r in results),
        "parg_timeout": sum(r["parg_timeout"] for r in results),
        "parg_skip": sum(r["parg_skip"] for r in results),
        "agree": sum(r["agree"] for r in results),
        "mismatches": sum(r["mismatches"] for r in results),
        "oracle_only": sum(r["oracle_only"] for r in results),
        "parg_only": sum(r["parg_only"] for r in results),
        "units_accepting_upstream_example": sum(
            1 for r in results if r["accepts_upstream"]),
        "units_accepting_oracle_accepted": sum(
            1 for r in results if r["accepts_oracle_accepted"]),
        "units_zero_accept": sum(
            1 for r in results
            if r["has_artifact"] and r["examples"] > 0
            and not r["accepts_upstream"]),
        "units_runner_error": sum(
            1 for r in results if r.get("runner_error")),
    }
    out = {
        "generated_at": datetime.datetime.now(
            datetime.timezone.utc).replace(microsecond=0).isoformat(),
        "parsanol_version": args.parsanol_version or "default",
        "totals": totals,
        "units": results,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps(totals, indent=1))


if __name__ == "__main__":
    main()
