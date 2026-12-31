#!/usr/bin/env python3
"""Measure a built language pack: sizes and per-language load times.

Reports the pack size (bytes and files), the index size and decode
time, and — for a set of languages — the cost of opening the language's
primary artifact through the Python runtime door:

  * warm: ``parsanol.langs.open(name)`` in-process with the index
    already decoded (CPU and wall, min of --reps);
  * cold: a fresh Python interpreter (import parsanol + langs + open),
    measured as the child's CPU (rusage) and wall time, min of
    --cold-reps, plus the open call's own CPU inside the child.

The host load average is recorded with the numbers: timings taken on a
loaded host are wall-time contaminated, so the CPU columns are the
comparable ones.  Run with ``--json`` for a machine-readable report.

Usage:
  python3 tools/pack/measure.py [--pack pack] [--reps 5] [--cold-reps 3]
      [--languages json,toml,...] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _languages() -> list:
    import smoke
    return [row[0] for row in smoke.TOP] + ["yaml"]


def _pack_sizes(root: Path) -> dict:
    lite = sorted((root / "lite").glob("*.pargc")) if (root / "lite").is_dir() else []
    deep = sorted((root / "deep").glob("*.pargc")) if (root / "deep").is_dir() else []
    index = root / "index.json"
    total = index.stat().st_size + sum(p.stat().st_size for p in lite + deep)
    return {
        "pack_bytes": total,
        "index_bytes": index.stat().st_size,
        "lite_files": len(lite),
        "lite_bytes": sum(p.stat().st_size for p in lite),
        "deep_files": len(deep),
        "deep_bytes": sum(p.stat().st_size for p in deep),
    }


def _cold_open(name: str, pack: str) -> dict:
    code = (
        "import sys, time\n"
        "t0 = time.process_time()\n"
        "from parsanol import langs\n"
        "t1 = time.process_time()\n"
        "a = langs.open(sys.argv[1], pack=sys.argv[2])\n"
        "t2 = time.process_time()\n"
        "a.close()\n"
        "print(t2 - t1)\n"
    )
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-c", code, name, pack],
        capture_output=True, text=True,
    )
    wall = time.perf_counter() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if proc.returncode != 0:
        return {"language": name, "error": proc.stderr.strip()[-300:]}
    cpu = ((after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime))
    try:
        open_cpu = float(proc.stdout.strip().splitlines()[-1])
    except ValueError:
        open_cpu = None
    return {
        "language": name,
        "child_cpu_ms": round(cpu * 1e3, 3),
        "child_wall_ms": round(wall * 1e3, 3),
        "open_cpu_ms": None if open_cpu is None else round(open_cpu * 1e3, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pack", default=str(HERE.parents[1] / "pack"))
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--cold-reps", type=int, default=3)
    parser.add_argument("--languages", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    from parsanol import PargArtifact, _ffi
    from parsanol import langs

    pack = Path(args.pack).resolve()
    index_path = pack if pack.is_file() else pack / "index.json"
    root = index_path.parent
    names = ([item.strip() for item in args.languages.split(",") if item.strip()]
             if args.languages else _languages())

    index_text = index_path.read_text(encoding="utf-8")
    decode = []
    for _ in range(args.reps):
        start = time.process_time()
        index = json.loads(index_text)
        decode.append((time.process_time() - start) * 1e3)
    by_id = {lang["id"]: lang for lang in index["languages"]}

    warm_rows = []
    for name in names:
        entry = by_id.get(name)
        if entry is None:
            warm_rows.append({"language": name, "error": "not in pack"})
            continue
        cpus, walls = [], []
        for _ in range(args.reps):
            c0, w0 = time.process_time(), time.perf_counter()
            artifact = langs.open(name, pack=root)
            c1, w1 = time.process_time(), time.perf_counter()
            artifact.close()
            cpus.append((c1 - c0) * 1e3)
            walls.append((w1 - w0) * 1e3)
        artifact = langs.open(name, pack=root)
        info = artifact.small_envelope
        artifact.close()
        warm_rows.append({
            "language": name,
            "artifact": entry["primary"]["artifact"],
            "tier": entry["primary"]["tier"],
            "entry": info.get("default_entry"),
            "bytes": (root / entry["primary"]["path"]).stat().st_size,
            "path": entry["primary"]["path"],
            "warm_cpu_ms_min": round(min(cpus), 3),
            "warm_cpu_ms_median": round(statistics.median(cpus), 3),
            "warm_wall_ms_min": round(min(walls), 3),
        })

    cold_rows = []
    for name in names:
        if name not in by_id:
            continue
        runs = [_cold_open(name, str(root)) for _ in range(args.cold_reps)]
        ok = [run for run in runs if "error" not in run]
        if not ok:
            cold_rows.append(runs[0])
            continue
        cold_rows.append({
            "language": name,
            "child_cpu_ms_min": min(run["child_cpu_ms"] for run in ok),
            "child_wall_ms_min": min(run["child_wall_ms"] for run in ok),
            "open_cpu_ms_min": (None if any(run["open_cpu_ms"] is None for run in ok)
                                else min(run["open_cpu_ms"] for run in ok)),
        })

    report = {
        "pack": str(root),
        "sizes": _pack_sizes(root),
        "index_decode_ms_min": round(min(decode), 3),
        "index_decode_ms_median": round(statistics.median(decode), 3),
        "host": {
            "load_average": [round(x, 2) for x in os.getloadavg()],
            "cpu_count": os.cpu_count(),
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "engine_version": _ffi.engine_version(),
        "provenance": index.get("provenance"),
        "warm": warm_rows,
        "cold": cold_rows,
    }
    if args.json:
        print(json.dumps(report, indent=1, sort_keys=True))
        return 0
    sizes = report["sizes"]
    print(f"pack {sizes['pack_bytes']:,} bytes ({sizes['lite_files']} lite "
          f"{sizes['lite_bytes']:,} B + {sizes['deep_files']} deep {sizes['deep_bytes']:,} B); "
          f"index {sizes['index_bytes']:,} bytes")
    print(f"index decode: {report['index_decode_ms_min']:.2f} ms min "
          f"({report['index_decode_ms_median']:.2f} ms median)")
    print(f"host load {report['host']['load_average']} on {report['host']['cpu_count']} cpus, "
          f"engine {report['engine_version']}")
    print(f"{'language':12s} {'tier':6s} {'artifact':24s} {'warm cpu ms':>12s} {'cold cpu ms':>12s} {'open cpu ms':>12s}")
    cold_by = {row["language"]: row for row in cold_rows}
    for row in warm_rows:
        if "error" in row:
            print(f"{row['language']:12s} ERROR {row['error']}")
            continue
        cold = cold_by.get(row["language"], {})
        print(f"{row['language']:12s} {row['tier']:6s} {row['artifact']:24s} "
              f"{row['warm_cpu_ms_min']:12.3f} {cold.get('child_cpu_ms_min', float('nan')):12.1f} "
              f"{cold.get('open_cpu_ms_min', float('nan')):12.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
