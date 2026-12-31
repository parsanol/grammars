#!/usr/bin/env python3
"""Unit tests for the language-pack builder (tools/pack/build_pack.py).

Run: python3 -m unittest tools/pack/test_build_pack.py

The derivation-rule tests need nothing installed.  The build tests run
the real compile + pack over a two-language synthetic registry (tea:
lite gap; docker: one deep ANTLR unit copied from the real registry) and
are skipped unless both the `parsanol` CLI and the Python parsanol
runtime with the packed artifact ABI are available.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build_pack  # noqa: E402


def _engine_available() -> bool:
    try:
        import parsanol
        return bool(parsanol._ffi.packed_available())
    except Exception:
        return False


ENGINE = _engine_available()
CLI = shutil.which("parsanol") is not None

needs_engine = unittest.skipUnless(
    ENGINE and CLI,
    "needs the parsanol CLI and the Python parsanol runtime (packed ABI)",
)


def _tree_snapshot(root: Path) -> dict:
    snapshot = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            snapshot[path.relative_to(root).as_posix()] = (
                len(data), hashlib.sha256(data).hexdigest())
    return snapshot


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_registry(tmp: Path) -> Path:
    """A minimal registry: tea (lite only) + docker (deep -> abnf).

    Copies the real tea/docker lite grammar, semantics and manifest (so
    the compile is a real PARG compile) and the real abnf sealed artifact
    plus its grammar source (so the source_hash check is real).
    """
    repo = tmp / "registry"
    for lang in ("tea", "docker"):
        _write(repo / "lite" / "manifests" / f"{lang}.json",
               (ROOT / "lite" / "manifests" / f"{lang}.json").read_text(encoding="utf-8"))
        shutil.copyfile(ROOT / "lite" / "grammars" / f"{lang}.parg",
                        _ensure(repo / "lite" / "grammars" / f"{lang}.parg"))
        shutil.copyfile(ROOT / "lite" / "semantics" / f"{lang}.smls",
                        _ensure(repo / "lite" / "semantics" / f"{lang}.smls"))
    shutil.copyfile(ROOT / "artifacts" / "abnf.json",
                    _ensure(repo / "artifacts" / "abnf.json"))
    shutil.copyfile(ROOT / "grammars" / "abnf.parg",
                    _ensure(repo / "grammars" / "abnf.parg"))
    _write(repo / "coverage" / "ledger.json", json.dumps({
        "units": [{
            "id": "abnf",
            "dir": "abnf",
            "name": "ABNFParser",
            "files": ["ABNFLexer.g4", "ABNFParser.g4"],
            "artifact_id": "abnf",
            "tier": "A",
            "kind": "parser",
            "grammar_profile": "parser",
            "semalume_language": "docker",
            "compile_ok": True,
            "accepts_upstream": True,
            "examples": 2,
            "parg_accepted": 2,
            "parg_rejected": 0,
            "fidelity_gap_cause": None,
        }],
    }))
    _write(repo / "coverage" / "closure.json", json.dumps({
        "totals": {"languages": 2, "deep": 1, "gap": 1,
                   "multi_unit_languages": 0, "deep_units": 1},
        "languages": [
            {"id": "docker", "status": "deep", "deep_grammar": ["abnf"],
             "duplicate": False},
            {"id": "tea", "status": "gap", "deep_grammar": [],
             "duplicate": False, "reason": "tracked gap: no unit matches"},
        ],
    }))
    return repo


def _ensure(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class DerivationRulesTest(unittest.TestCase):
    def test_extensions_come_from_simple_star_patterns(self):
        filenames = [
            "*.py", "*.PY", "*.pyi", "SConstruct", "*.d.ts",
            "*.php[345]", "Dockerfile.*", "*.🔥", "Makefile",
        ]
        self.assertEqual(
            build_pack.extensions_from_filenames(filenames),
            ["py", "pyi", "🔥"],
        )

    def test_literal_filenames_exclude_globs(self):
        filenames = [
            "Makefile", "*.mk", "Dockerfile.*", "Pipfile.lock",
            ".editorconfig", "*.d.ts",
        ]
        self.assertEqual(
            build_pack.literal_filenames(filenames),
            [".editorconfig", "Makefile", "Pipfile.lock"],
        )

    def test_unit_rank_prefers_parser_then_evidence(self):
        def unit(uid, kind="parser", upstream=True, accepted=0, examples=0):
            return {"id": uid, "kind": kind, "accepts_upstream": upstream,
                    "parg_accepted": accepted, "examples": examples}

        units = [
            unit("lexer", kind="lexer", upstream=True, accepted=99),
            unit("unproven", upstream=False, accepted=50),
            unit("weak", accepted=1, examples=10),
            unit("strong", accepted=7, examples=10),
            unit("tie_b", accepted=7, examples=10),
            unit("tie_a", accepted=7, examples=10),
        ]
        ranked = sorted(units, key=build_pack.unit_rank)
        # strong, tie_a and tie_b all tie on evidence: the unit id breaks
        # the tie ("strong" < "tie_a" < "tie_b")
        self.assertEqual([u["id"] for u in ranked],
                         ["strong", "tie_a", "tie_b", "weak", "unproven", "lexer"])

    def test_lookup_preference(self):
        def lang(lid, tier="gap"):
            return {"id": lid, "tier": tier}

        languages = [
            lang("yaml_pygments", "gap"),
            lang("yaml", "gap"),
            lang("zzz", "gap"),
            lang("toml", "deep"),
        ]
        ranked = sorted(languages, key=lambda l: build_pack.lookup_preference(l, "yaml"))
        # deep first; then the canonical name; then non-pygments; then id
        self.assertEqual([l["id"] for l in ranked],
                         ["toml", "yaml", "zzz", "yaml_pygments"])
        # an id equal to the claimed name wins within the same class
        self.assertLess(
            build_pack.lookup_preference(lang("json", "deep"), "json"),
            build_pack.lookup_preference(lang("json_pygments", "deep"), "json"),
        )


@needs_engine
class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="langpack-test-"))
        self.repo = _make_registry(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, out_name: str, **kwargs) -> dict:
        return build_pack.build(
            self.repo, self.tmp / out_name,
            jobs=kwargs.pop("jobs", 2),
            compiler=kwargs.pop("compiler", "parsanol"),
            selected=kwargs.pop("selected", None),
            force=kwargs.pop("force", False),
            **kwargs)

    def test_two_builds_are_byte_identical(self):
        first = self._build("out1")
        second = self._build("out2")
        snap1 = _tree_snapshot(self.tmp / "out1")
        snap2 = _tree_snapshot(self.tmp / "out2")
        self.assertEqual(snap1, snap2)
        self.assertEqual(first["index"], second["index"])
        self.assertIn("index.json", snap1)
        self.assertIn("lite/tea.pargc", snap1)
        self.assertIn("lite/docker.pargc", snap1)
        self.assertIn("deep/abnf.pargc", snap1)

    def test_the_build_writes_only_its_output_directory(self):
        before = _tree_snapshot(self.repo)
        self._build("out")
        after = _tree_snapshot(self.repo)
        self.assertEqual(before, after)
        self.assertFalse((self.repo / "pack").exists())

    def test_index_records_counts_languages_and_provenance(self):
        result = self._build("out")
        index = result["index"]
        self.assertEqual(index["kind"], "parsanol.language-pack")
        self.assertEqual(index["schema_version"], "1.0.0")
        counts = index["counts"]
        self.assertEqual(counts["languages"], 2)
        self.assertEqual(counts["lite_artifacts"], 2)
        self.assertEqual(counts["deep_artifacts"], 1)
        self.assertEqual(counts["antlr_unit_artifacts"], 1)
        self.assertEqual(counts["flavor_artifacts"], 0)
        self.assertEqual(counts["deep_languages"], 1)
        self.assertEqual(counts["gap_languages"], 1)
        self.assertEqual(counts["antlr_units"], 1)
        self.assertIsNone(index["provenance"]["partial"])
        self.assertEqual(index["provenance"]["compiler"]["flags"], ["--strip-metadata"])
        self.assertEqual(index["provenance"]["packer"]["format"], "PARGBIN1")
        self.assertTrue(index["provenance"]["inputs_sha256"].startswith("sha256:"))
        units = index["units"]
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0]["id"], "abnf")
        self.assertEqual(units[0]["path"], "deep/abnf.pargc")

        by_id = {lang["id"]: lang for lang in index["languages"]}
        self.assertEqual([lang["id"] for lang in index["languages"]],
                         ["docker", "tea"])
        docker = by_id["docker"]
        self.assertEqual(docker["tier"], "deep")
        self.assertEqual(docker["primary"]["path"], "deep/abnf.pargc")
        self.assertEqual(docker["primary"]["tier"], "deep")
        self.assertEqual(docker["primary"]["artifact"], "abnf")
        self.assertTrue(docker["primary"]["sha256"].startswith("sha256:"))
        self.assertTrue(docker["primary"]["artifact_checksum"].startswith("sha256:"))
        self.assertEqual(docker["primary"]["repo_commit"],
                         index["provenance"]["repo_commit"])
        self.assertEqual(docker["lite"]["path"], "lite/docker.pargc")
        self.assertEqual([d["artifact"] for d in docker["deep"]], ["abnf"])
        tea = by_id["tea"]
        self.assertEqual(tea["tier"], "gap")
        self.assertEqual(tea["primary"]["path"], "lite/tea.pargc")
        self.assertEqual(tea["primary"]["tier"], "lite")
        self.assertEqual(tea["closure"]["units"], [])
        self.assertIn("tracked gap", tea["closure"]["reason"])
        self.assertEqual(index["extension_index"]["tea"], ["tea"])
        self.assertEqual(index["extension_index"]["docker"], ["docker"])
        self.assertEqual(index["extension_index"]["dockerfile"], ["docker"])
        self.assertEqual(index["filename_index"]["Dockerfile"], ["docker"])
        self.assertEqual(index["filename_index"]["Containerfile"], ["docker"])

    def test_a_partial_build_carries_only_the_selected_languages(self):
        result = self._build("partial", selected=["tea"])
        index = result["index"]
        self.assertEqual(index["provenance"]["partial"], ["tea"])
        self.assertEqual([lang["id"] for lang in index["languages"]], ["tea"])
        self.assertEqual(index["counts"]["languages"], 1)
        self.assertEqual(index["counts"]["deep_artifacts"], 0)
        self.assertEqual(len(index["units"]), 1)  # the ledger count stays honest
        self.assertIsNone(index["units"][0]["path"])
        self.assertFalse((self.tmp / "partial" / "deep").exists())

    def test_a_stale_closure_is_refused(self):
        closure = json.loads((self.repo / "coverage" / "closure.json").read_text())
        closure["languages"] = [l for l in closure["languages"] if l["id"] != "tea"]
        _write(self.repo / "coverage" / "closure.json", json.dumps(closure))
        with self.assertRaises(SystemExit) as caught:
            self._build("out")
        self.assertIn("closure.json is stale", str(caught.exception))

    def test_a_non_empty_output_directory_needs_force(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "other.txt").write_text("not mine", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self._build("out")
        self.assertTrue((out / "other.txt").exists())
        with self.assertRaises(SystemExit):
            self._build("out", force=True)
        self.assertTrue((out / "other.txt").exists())


if __name__ == "__main__":
    unittest.main()
