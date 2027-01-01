#!/usr/bin/env python3
"""Build the parsanol language pack from the grammar registry.

The pack is the indexed distribution of the registry:

  * the 733-language Semalume lite tier (lite/manifests, lite/grammars,
    lite/semantics),
  * the 556-unit ANTLR grammars-v4 port and the hand-written deep
    flavors (grammars/, artifacts/), and
  * the deep-grammar closure over the lite tier (coverage/closure.json,
    coverage/ledger.json),

packed into one self-describing directory:

  <out>/index.json               the index (languages, units, artifact
                                 table, extension/file lookup indexes,
                                 provenance)
  <out>/lite/<language>.pargc    one packed artifact per lite language
  <out>/deep/<artifact>.pargc    one packed artifact per sealed artifact
                                 (ANTLR unit artifacts + deep flavors)

The build is deterministic: the same registry state, parsanol compiler
and engine pack to byte-identical output.  The index contains no
timestamps; provenance is the registry commit, a digest over every input
file, and the per-artifact checksums.  The builder writes ONLY into the
output directory (compiler temporaries live in <out>/.work and are
removed); it never touches the source tree.

Usage:
  python3 tools/pack/build_pack.py [--out pack] [--jobs N]
      [--compiler parsanol] [--languages id1,id2,...] [--force]

Requires:
  * the Ruby `parsanol` CLI (>= 1.8.41) on PATH (or --compiler) to
    compile the lite grammars (`parsanol parg compile --strip-metadata`,
    the runtime artifact without tests/source/lint), and
  * the Python `parsanol` runtime (with a packed-artifact-capable
    engine) to pack every artifact (format v2, PARGBIN1).

See tools/pack/README.md for the index schema and the runtime doors.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PACK_KIND = "parsanol.language-pack"
PACK_SCHEMA_VERSION = "1.0.0"
PACKED_MAGIC = b"PARGBIN1"

# `*.ext` with no glob metacharacters in the extension: the patterns the
# extension index is derived from.  Compound globs (`*.d.ts`,
# `*.php[345]`, `*Spec.hs`) stay in the language's `filenames` for
# glob-aware clients.
_SIMPLE_EXTENSION = re.compile(r"\*\.([^./\\*?\[\]\s]+)")

# The generated top-level entries the builder owns inside --out.
_GENERATED = ("index.json", "lite", "deep", ".work")


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def bare_sha(value: str) -> str:
    """Strip a `sha256:` prefix; envelopes carry the digest bare."""
    return value[len("sha256:"):] if value.startswith("sha256:") else value


def prefixed_sha(value: str) -> str:
    return value if value.startswith("sha256:") else "sha256:" + value


# --------------------------------------------------------------------------
# Registry inputs


def load_registry(repo: Path) -> dict:
    manifests = {}
    for path in sorted((repo / "lite" / "manifests").glob("*.json")):
        manifests[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    closure = json.loads((repo / "coverage" / "closure.json").read_text(encoding="utf-8"))
    ledger = json.loads((repo / "coverage" / "ledger.json").read_text(encoding="utf-8"))
    artifacts = sorted(path.stem for path in (repo / "artifacts").glob("*.json"))
    return {
        "manifests": manifests,
        "closure": closure,
        "ledger": ledger,
        "artifacts": artifacts,
    }


def validate_registry(repo: Path, registry: dict) -> None:
    """Every cross-reference the pack relies on must hold."""
    manifests = registry["manifests"]
    closure = registry["closure"]
    ledger = registry["ledger"]
    artifacts = registry["artifacts"]

    manifest_ids = sorted(manifests)
    closure_ids = sorted(entry["id"] for entry in closure["languages"])
    if manifest_ids != closure_ids:
        missing = sorted(set(manifest_ids) - set(closure_ids))
        extra = sorted(set(closure_ids) - set(manifest_ids))
        raise SystemExit(
            "coverage/closure.json is stale against lite/manifests: "
            f"missing from closure {missing[:5]} (+{max(0, len(missing) - 5)}), "
            f"absent from manifests {extra[:5]}. "
            "Regenerate with: python3 tools/antlr/closure.py"
        )

    units = {unit["id"]: unit for unit in ledger["units"]}
    for entry in closure["languages"]:
        for unit_id in entry["deep_grammar"]:
            if unit_id not in units:
                raise SystemExit(
                    f"closure language {entry['id']!r} names unit {unit_id!r} "
                    "absent from coverage/ledger.json"
                )

    for lang_id in manifest_ids:
        parg = repo / "lite" / "grammars" / f"{lang_id}.parg"
        smls = repo / "lite" / "semantics" / f"{lang_id}.smls"
        if not parg.is_file():
            raise SystemExit(f"missing lite grammar for {lang_id}: {parg}")
        if not smls.is_file():
            raise SystemExit(f"missing lite semantics for {lang_id}: {smls}")

    artifact_set = set(artifacts)
    for unit in ledger["units"]:
        artifact_id = unit.get("artifact_id")
        if artifact_id and artifact_id not in artifact_set:
            if unit.get("compile_ok"):
                raise SystemExit(
                    f"ledger unit {unit['id']!r} is compile_ok but its artifact "
                    f"artifacts/{artifact_id}.json does not exist"
                )

    for artifact_id in artifacts:
        parg = repo / "grammars" / f"{artifact_id}.parg"
        if not parg.is_file():
            raise SystemExit(f"missing grammar source for artifact {artifact_id}: {parg}")


def input_digest(repo: Path) -> str:
    """One digest over every input file the pack is derived from."""
    patterns = (
        "lite/manifests/*.json",
        "lite/grammars/*.parg",
        "lite/semantics/*.smls",
        "coverage/closure.json",
        "coverage/ledger.json",
        "artifacts/*.json",
        "grammars/*.parg",
    )
    entries = []
    for pattern in patterns:
        for path in sorted(repo.glob(pattern)):
            if path.is_file():
                entries.append(f"{path.relative_to(repo).as_posix()}\0{sha256_file(path)}")
    digest = hashlib.sha256()
    for entry in entries:
        digest.update(entry.encode("utf-8"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


def registry_facts(registry: dict) -> dict:
    """The derived sets: flavors, unit artifacts, per-language deep units."""
    ledger = registry["ledger"]
    artifacts = registry["artifacts"]
    units = {unit["id"]: unit for unit in ledger["units"]}
    unit_artifact_ids = {unit.get("artifact_id") for unit in ledger["units"]}
    flavors = sorted(set(artifacts) - unit_artifact_ids)
    return {"units": units, "flavors": flavors}


# --------------------------------------------------------------------------
# Derivation rules (documented in tools/pack/README.md)


def extensions_from_filenames(filenames) -> list:
    """The simple `*.ext` extensions a manifest claims, lowercased."""
    extensions = set()
    for pattern in filenames or ():
        match = _SIMPLE_EXTENSION.fullmatch(pattern)
        if match:
            extensions.add(match.group(1).lower())
    return sorted(extensions)


def literal_filenames(filenames) -> list:
    """Exact filename literals (no glob metacharacters)."""
    return sorted(
        pattern for pattern in (filenames or ())
        if not any(ch in pattern for ch in "*?[")
    )


def unit_rank(unit: dict) -> tuple:
    """The primary-unit preference: a parser/combined grammar over a
    lexer, one that accepted upstream examples over one that did not,
    then the most accepted upstream examples, then the most examples,
    then the unit id."""
    kind_rank = 0 if unit.get("kind") in ("parser", "combined") else 1
    upstream_rank = 0 if unit.get("accepts_upstream") else 1
    return (
        kind_rank,
        upstream_rank,
        -(unit.get("parg_accepted") or 0),
        -(unit.get("examples") or 0),
        unit["id"],
    )


def lookup_preference(language: dict, name: str) -> tuple:
    """Preference order among languages claiming one extension/filename:
    a deep language (closure status `deep`) over a gap language, the
    canonical language over a `_pygments` duplicate port, the id equal
    to the claimed name over any other, then the id."""
    return (
        0 if language["tier"] == "deep" else 1,
        1 if language["id"].endswith("_pygments") else 0,
        0 if language["id"] == name else 1,
        language["id"],
    )


# --------------------------------------------------------------------------
# Artifact packing


def _pack_and_record(parsanol, source_text: str, artifact_id: str, tier: str,
                     rel_path: str, out_path: Path,
                     source: str, source_sha256: str) -> dict:
    """Pack one JSON artifact to PARGBIN1 and return its index record."""
    envelope = json.loads(source_text)
    packed = parsanol.PargArtifact.pack(source_text)
    if not packed.startswith(PACKED_MAGIC):
        raise SystemExit(f"{artifact_id}: packed bytes lack the PARGBIN1 magic")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(packed)
    return {
        "id": artifact_id,
        "tier": tier,
        "path": rel_path,
        "sha256": sha256_bytes(packed),
        "artifact_checksum": envelope.get("checksum"),
        "source": source,
        "source_sha256": source_sha256,
        "compiler_version": envelope.get("compiler_version"),
    }


def _compile_lite(repo: Path, compiler: str, lang_id: str, workdir: Path) -> tuple:
    """Compile one lite grammar to the runtime artifact (no metadata)."""
    out_json = workdir / f"{lang_id}.json"
    command = [
        compiler, "parg", "compile",
        str(repo / "lite" / "grammars" / f"{lang_id}.parg"),
        "-o", str(out_json),
        "--strip-metadata",
    ]
    proc = subprocess.run(command, cwd=str(repo), capture_output=True, text=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-8:]
        return lang_id, None, "\n".join(tail)
    if not out_json.is_file():
        return lang_id, None, "compile reported success but wrote no output"
    return lang_id, out_json, None


def prepare_out(out: Path, force: bool) -> None:
    """Ensure --out is either absent or a previous pack output."""
    if out.exists() and any(out.iterdir()):
        unexpected = [p.name for p in out.iterdir() if p.name not in _GENERATED]
        if unexpected or not force:
            raise SystemExit(
                f"output directory {out} is not empty (found {unexpected or 'existing pack'}); "
                "pass --force to replace a previous pack build"
            )
        for name in _GENERATED:
            target = out / name
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    out.mkdir(parents=True, exist_ok=True)


def build(repo: Path, out: Path, *, jobs: int, compiler: str,
          selected: list | None, force: bool) -> dict:
    parsanol = _import_parsanol()
    started = time.monotonic()
    registry = load_registry(repo)
    validate_registry(repo, registry)
    facts = registry_facts(registry)
    manifests = registry["manifests"]
    closure_by_id = {entry["id"]: entry for entry in registry["closure"]["languages"]}
    units = facts["units"]
    flavors = facts["flavors"]
    artifact_set = set(registry["artifacts"])

    all_ids = sorted(manifests)
    if selected:
        unknown = sorted(set(selected) - set(all_ids))
        if unknown:
            raise SystemExit(f"unknown language ids: {unknown}")
        selected_ids = sorted(set(selected))
    else:
        selected_ids = all_ids

    # Which artifacts this pack carries.  The full build packs every
    # sealed artifact (all 573: the 552 ANTLR-unit artifacts, the 12
    # hand-written deep flavors and the 9 lite-derived deep grammars); a
    # partial (--languages) build packs only what the selected languages
    # reference, to stay fast.
    needed_deep = set()
    if selected is None:
        needed_deep = set(artifact_set)
    else:
        for lang_id in selected_ids:
            entry = closure_by_id[lang_id]
            for unit_id in entry["deep_grammar"]:
                artifact_id = units[unit_id].get("artifact_id")
                if artifact_id and artifact_id in artifact_set:
                    needed_deep.add(artifact_id)
            if lang_id in flavors:
                needed_deep.add(lang_id)
    needed_lite = selected_ids

    prepare_out(out, force)
    workdir = out / ".work"
    workdir.mkdir(parents=True, exist_ok=True)

    commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    ).stdout.strip() or "unknown"
    dirty = bool(subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain", "--",
         "lite", "grammars", "artifacts", "coverage"],
        capture_output=True, text=True, check=False,
    ).stdout.strip())

    records = {}          # artifact id -> record
    compiler_versions = set()
    failures = []

    # 1. Deep artifacts: pack the committed sealed JSON (no recompile).
    deep_tier = {}
    for artifact_id in sorted(needed_deep):
        source_path = repo / "artifacts" / f"{artifact_id}.json"
        text = source_path.read_text(encoding="utf-8")
        envelope = json.loads(text)
        grammar_path = repo / "grammars" / f"{artifact_id}.parg"
        actual_grammar_sha = sha256_file(grammar_path)
        claimed_grammar_sha = prefixed_sha(envelope.get("source_hash") or "")
        if claimed_grammar_sha != actual_grammar_sha:
            raise SystemExit(
                f"{artifact_id}: sealed artifact source_hash {claimed_grammar_sha} "
                f"!= grammars/{artifact_id}.parg {actual_grammar_sha}"
            )
        tier = "flavor" if artifact_id in flavors else "deep"
        deep_tier[artifact_id] = tier
        records[artifact_id] = _pack_and_record(
            parsanol, text, artifact_id, tier,
            f"deep/{artifact_id}.pargc", out / "deep" / f"{artifact_id}.pargc",
            f"artifacts/{artifact_id}.json",
            sha256_file(source_path),
        )
        records[artifact_id]["grammar"] = f"grammars/{artifact_id}.parg"
        records[artifact_id]["grammar_sha256"] = actual_grammar_sha

    # 2. Lite artifacts: compile every selected grammar, then pack.
    compile_failures = []
    if needed_lite:
        workers = max(1, min(jobs, len(needed_lite)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_compile_lite, repo, compiler, lang_id, workdir): lang_id
                for lang_id in needed_lite
            }
            for future in concurrent.futures.as_completed(futures):
                lang_id, out_json, error = future.result()
                if error is not None:
                    compile_failures.append((lang_id, error))
                    continue
                try:
                    text = out_json.read_text(encoding="utf-8")
                    envelope = json.loads(text)
                    compiler_version = envelope.get("compiler_version")
                    compiler_versions.add(compiler_version)
                    parg_path = repo / "lite" / "grammars" / f"{lang_id}.parg"
                    actual_sha = sha256_file(parg_path)
                    if prefixed_sha(envelope.get("source_hash") or "") != actual_sha:
                        raise SystemExit(
                            f"{lang_id}: compiled artifact source_hash "
                            f"{envelope.get('source_hash')} != lite/grammars/{lang_id}.parg "
                            f"{actual_sha}"
                        )
                    record = _pack_and_record(
                        parsanol, text, lang_id, "lite",
                        f"lite/{lang_id}.pargc", out / "lite" / f"{lang_id}.pargc",
                        f"lite/grammars/{lang_id}.parg", actual_sha,
                    )
                    records["lite:" + lang_id] = record
                except SystemExit:
                    raise
                except Exception as exc:  # pragma: no cover - defensive
                    compile_failures.append((lang_id, f"{type(exc).__name__}: {exc}"))
                finally:
                    for leftover in (out_json, out_json.with_suffix(".meta.json")):
                        try:
                            leftover.unlink()
                        except OSError:
                            pass
    if compile_failures:
        compile_failures.sort()
        for lang_id, error in compile_failures[:20]:
            print(f"COMPILE FAILED {lang_id}:\n{error}", file=sys.stderr)
        raise SystemExit(
            f"{len(compile_failures)} lite grammar(s) failed to compile; "
            "no index written"
        )
    if len(compiler_versions) > 1:
        raise SystemExit(f"mixed lite compiler versions: {sorted(compiler_versions)}")

    # 3. Assemble the index.
    index = assemble_index(
        repo, registry, facts, records, selected_ids,
        commit=commit, dirty=dirty,
        compiler={"command": compiler, "flags": ["--strip-metadata"],
                  "version": sorted(compiler_versions)[0] if compiler_versions else None},
        packer={"runtime": "parsanol (python)", "engine_version": parsanol.engine_version(),
                "format": "PARGBIN1"},
        partial=bool(selected),
        inputs_sha256=input_digest(repo),
    )
    shutil.rmtree(workdir, ignore_errors=True)
    (out / "index.json").write_text(
        json.dumps(index, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    elapsed = time.monotonic() - started
    return {"index": index, "out": out, "elapsed": elapsed}


def _import_parsanol():
    try:
        import parsanol  # noqa: F401
        from parsanol import PargArtifact  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "the Python parsanol runtime is required to pack artifacts "
            f"(pip install parsanol): {exc}"
        )
    if not getattr(parsanol, "_ffi").packed_available():
        raise SystemExit("the loaded parsanol engine predates the packed artifact ABI")
    return parsanol


# --------------------------------------------------------------------------
# Index assembly


def assemble_index(repo: Path, registry: dict, facts: dict, records: dict,
                   selected_ids: list, *, commit: str, dirty: bool,
                   compiler: dict, packer: dict, partial: bool,
                   inputs_sha256: str) -> dict:
    manifests = registry["manifests"]
    closure_by_id = {entry["id"]: entry for entry in registry["closure"]["languages"]}
    units = facts["units"]
    flavors = facts["flavors"]
    flavor_set = set(flavors)

    languages = []
    for lang_id in selected_ids:
        manifest = manifests[lang_id]
        closure_entry = closure_by_id[lang_id]
        lite_record = records["lite:" + lang_id]

        deep_entries = []
        deep_units = []
        for unit_id in closure_entry["deep_grammar"]:
            unit = units[unit_id]
            artifact_id = unit.get("artifact_id")
            if not artifact_id or artifact_id not in records:
                continue
            record = records[artifact_id]
            if record["tier"] != "deep":
                # A flavor artifact is recorded as the flavor below, not
                # as an ANTLR unit artifact.
                continue
            deep_entries.append({
                "unit": unit_id,
                "artifact": artifact_id,
                "path": record["path"],
                "sha256": record["sha256"],
            })
            deep_units.append(unit)

        flavor_record = records.get(lang_id) if lang_id in flavor_set else None
        if flavor_record is not None and flavor_record["tier"] != "flavor":
            flavor_record = None

        if flavor_record is not None:
            primary = flavor_record
        elif deep_units:
            best = sorted(deep_units, key=unit_rank)[0]
            primary = records[best["artifact_id"]]
        else:
            primary = lite_record

        languages.append({
            "id": lang_id,
            "title": manifest.get("title", lang_id),
            "aliases": list(manifest.get("aliases") or []),
            "extensions": extensions_from_filenames(manifest.get("filenames")),
            "filenames": list(manifest.get("filenames") or []),
            "mimetypes": list(manifest.get("mimetypes") or []),
            "capabilities": {
                name: capability.get("status")
                for name, capability in sorted(
                    ((manifest.get("service_model") or {}).get("capabilities") or {}).items()
                )
            },
            "tier": closure_entry["status"],
            "closure": {
                "status": closure_entry["status"],
                "units": list(closure_entry["deep_grammar"]),
                "duplicate": closure_entry.get("duplicate", False),
                **({"reason": closure_entry["reason"]} if "reason" in closure_entry else {}),
            },
            "primary": _provenance_view(primary, commit),
            "lite": {
                "artifact": lite_record["id"],
                "path": lite_record["path"],
                "sha256": lite_record["sha256"],
                "artifact_checksum": lite_record["artifact_checksum"],
                "source": lite_record["source"],
                "source_sha256": lite_record["source_sha256"],
                "compiler_version": lite_record["compiler_version"],
            },
            "flavor": (
                dict(_provenance_view(flavor_record, commit), artifact=flavor_record["id"])
                if flavor_record is not None else None
            ),
            "deep": deep_entries,
        })

    # Every ANTLR-port unit in the ledger (556), with the packed artifact
    # when this pack built it.  The honest registry count stays 556 even
    # for a partial build; a unit whose artifact is not in this pack (or
    # does not exist: compile failed/unknown) carries no path.
    units_table = []
    for unit in sorted(registry["ledger"]["units"], key=lambda item: item["id"]):
        artifact_id = unit.get("artifact_id")
        record = records.get(artifact_id) if artifact_id else None
        if record is not None and record["tier"] != "deep":
            record = None
        entry = {
            "id": unit["id"],
            "dir": unit.get("dir"),
            "name": unit.get("name"),
            "semalume_language": unit.get("semalume_language"),
            "tier": unit.get("tier"),
            "kind": unit.get("kind"),
            "grammar_profile": unit.get("grammar_profile"),
            "compile_ok": unit.get("compile_ok"),
            "accepts_upstream": unit.get("accepts_upstream"),
            "examples": unit.get("examples"),
            "parg_accepted": unit.get("parg_accepted"),
            "parg_rejected": unit.get("parg_rejected"),
            "fidelity_gap_cause": unit.get("fidelity_gap_cause"),
            "artifact": artifact_id if record is not None else None,
            "path": record["path"] if record is not None else None,
            "sha256": record["sha256"] if record is not None else None,
        }
        if record is not None:
            entry["artifact_checksum"] = record["artifact_checksum"]
        units_table.append(entry)
    built_unit_artifacts = sum(1 for unit in units_table if unit["path"])

    # Lookup indexes: extension/filename -> languages in preference order.
    extension_index = {}
    filename_index = {}
    for language in languages:
        for ext in language["extensions"]:
            extension_index.setdefault(ext, []).append(language)
        for literal in literal_filenames(language["filenames"]):
            filename_index.setdefault(literal, []).append(language)
    extension_index = {
        ext: [lang["id"] for lang in sorted(langs, key=lambda l: lookup_preference(l, ext))]
        for ext, langs in sorted(extension_index.items())
    }
    filename_index = {
        name: [lang["id"] for lang in sorted(langs, key=lambda l: lookup_preference(l, name))]
        for name, langs in sorted(filename_index.items())
    }

    flavor_records = []
    for flavor_id in flavors:
        record = records.get(flavor_id)
        if record is None or record["tier"] != "flavor":
            continue
        flavor_records.append(
            dict(_provenance_view(record, commit), artifact=flavor_id)
        )

    lite_count = sum(1 for key in records if key.startswith("lite:"))
    deep_count = len(records) - lite_count
    closure_status = {entry["id"]: entry["status"] for entry in registry["closure"]["languages"]}
    selected_deep = sum(1 for lang_id in selected_ids if closure_status[lang_id] == "deep")
    selected_gap = len(selected_ids) - selected_deep

    index = {
        "kind": PACK_KIND,
        "schema_version": PACK_SCHEMA_VERSION,
        "provenance": {
            "repo": "parsanol/grammars",
            "repo_commit": commit,
            "dirty_worktree": dirty,
            "inputs_sha256": inputs_sha256,
            "inputs": {
                "lite_manifests": "lite/manifests/*.json",
                "lite_grammars": "lite/grammars/*.parg",
                "lite_semantics": "lite/semantics/*.smls",
                "closure": "coverage/closure.json",
                "ledger": "coverage/ledger.json",
                "artifacts": "artifacts/*.json",
                "grammars": "grammars/*.parg",
            },
            "compiler": compiler,
            "packer": packer,
            "partial": list(selected_ids) if partial else None,
        },
        "counts": {
            "languages": len(languages),
            "lite_artifacts": lite_count,
            "deep_languages": selected_deep,
            "gap_languages": selected_gap,
            "antlr_units": len(registry["ledger"]["units"]),
            "antlr_unit_artifacts": built_unit_artifacts,
            "flavor_artifacts": len(flavor_records),
            "deep_artifacts": deep_count,
            "artifacts_total": len(records),
            "registry_languages": len(manifests),
            "registry_antlr_units": len(registry["ledger"]["units"]),
            "registry_sealed_artifacts": len(registry["artifacts"]),
        },
        "extension_index": extension_index,
        "filename_index": filename_index,
        "languages": languages,
        "units": units_table,
        "flavors": flavor_records,
    }
    return index


def _provenance_view(record: dict, commit: str) -> dict:
    """The primary-artifact view a language/lookup carries directly."""
    return {
        "artifact": record["id"],
        "tier": record["tier"],
        "path": record["path"],
        "sha256": record["sha256"],
        "artifact_checksum": record["artifact_checksum"],
        "source": record["source"],
        "source_sha256": record["source_sha256"],
        "repo_commit": commit,
    }


# --------------------------------------------------------------------------
# CLI


def main(argv=None) -> int:
    here = Path(__file__).resolve()
    default_repo = here.parents[2]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=str(default_repo),
                        help="grammar registry root (default: this repository)")
    parser.add_argument("--out", default=None,
                        help="output directory (default: <repo>/pack)")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1),
                        help="parallel lite compiles")
    parser.add_argument("--compiler", default="parsanol",
                        help="the parsanol CLI used to compile lite grammars")
    parser.add_argument("--languages", default=None,
                        help="comma-separated subset of language ids (partial pack)")
    parser.add_argument("--force", action="store_true",
                        help="replace a previous pack build in --out")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    out = Path(args.out).resolve() if args.out else repo / "pack"
    selected = None
    if args.languages:
        selected = [item.strip() for item in args.languages.split(",") if item.strip()]

    result = build(repo, out, jobs=args.jobs, compiler=args.compiler,
                   selected=selected, force=args.force)
    index = result["index"]
    print(
        f"pack written to {out} in {result['elapsed']:.1f}s: "
        f"{index['counts']['languages']} languages, "
        f"{index['counts']['lite_artifacts']} lite artifacts, "
        f"{index['counts']['deep_artifacts']} deep artifacts, "
        f"{index['counts']['antlr_unit_artifacts']} unit artifacts, "
        f"{index['counts']['flavor_artifacts']} flavors"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
