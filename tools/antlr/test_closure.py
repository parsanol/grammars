#!/usr/bin/env python3
"""Unit tests for the lite-tier closure report (tools/antlr/closure.py).

Run: python3 -m unittest tools/antlr/test_closure.py
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import closure  # noqa: E402


class ClosureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger_path = os.path.join(ROOT, "coverage", "ledger.json")
        with open(cls.ledger_path, "r", encoding="utf-8") as fh:
            cls.ledger = json.load(fh)
        cls.lite = closure.load_lite_languages(os.path.join(ROOT, "lite"))
        cls.built = closure.build_closure(cls.ledger, cls.lite,
                                          cls.ledger_path)
        with open(os.path.join(ROOT, "coverage", "closure.json"), "r",
                  encoding="utf-8") as fh:
            cls.committed = json.load(fh)

    def test_committed_report_is_current(self):
        built = {k: v for k, v in self.built.items() if k != "generated_at"}
        committed = {k: v for k, v in self.committed.items()
                     if k != "generated_at"}
        self.assertEqual(built, committed)

    def test_every_lite_language_is_accounted_for(self):
        ids = [e["id"] for e in self.built["languages"]]
        self.assertEqual(ids, sorted(self.lite))
        self.assertEqual(self.built["inputs"]["lite_manifests"],
                         len(self.lite))

    def test_totals(self):
        totals = self.built["totals"]
        self.assertEqual(totals["languages"], 732)
        self.assertEqual(totals["deep"], 125)
        self.assertEqual(totals["gap"], 607)
        self.assertEqual(totals["multi_unit_languages"], 29)
        self.assertEqual(totals["deep"] + totals["gap"],
                         totals["languages"])
        self.assertEqual(totals["deep_units"], 239)

    def test_status_follows_matched_units(self):
        by_language = {}
        for unit in self.ledger["units"]:
            lang = unit.get("semalume_language")
            if lang:
                by_language.setdefault(lang, []).append(unit["id"])
        for entry in self.built["languages"]:
            units = sorted(by_language.get(entry["id"], []))
            self.assertEqual(entry["deep_grammar"], units)
            self.assertEqual(entry["status"],
                             "deep" if units else "gap")

    def test_gaps_carry_explicit_reason(self):
        for entry in self.built["languages"]:
            if entry["status"] == "gap":
                self.assertTrue(entry.get("reason"))
                self.assertIn("tracked gap", entry["reason"])
                self.assertEqual(entry["deep_grammar"], [])
            else:
                self.assertNotIn("reason", entry)

    def test_multi_unit_languages_are_flagged_and_listed(self):
        multi = [e for e in self.built["languages"]
                 if len(e["deep_grammar"]) > 1]
        self.assertEqual({e["id"] for e in multi},
                         {d["language"]
                          for d in self.built["duplicates"]})
        for entry in self.built["languages"]:
            self.assertEqual(entry["duplicate"],
                             len(entry["deep_grammar"]) > 1)
        sql = next(e for e in self.built["languages"]
                   if e["id"] == "sql")
        self.assertEqual(sql["status"], "deep")
        self.assertEqual(len(sql["deep_grammar"]), 41)
        self.assertTrue(sql["duplicate"])


if __name__ == "__main__":
    unittest.main()
