#!/usr/bin/env python3
"""Unit tests for the ANTLR -> PARG converter (tools/antlr/antlr_to_parg.py).

Run: python3 -m unittest tools/antlr/test_antlr_to_parg.py
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import antlr_to_parg as A  # noqa: E402


class CharsetPropertyTest(unittest.TestCase):
    def test_general_categories_become_parg_classes(self):
        ranges, props, unsupported = A.parse_charset(r"[\p{L}\p{Nd}_]")
        self.assertEqual(ranges, [(0x5F, 0x5F)])
        self.assertEqual(props, ["%p{L}", "%p{Nd}"])
        self.assertEqual(unsupported, [])

    def test_long_category_and_named_class(self):
        ranges, props, unsupported = A.parse_charset(
            r"[\p{Letter}\p{White_Space}\p{Nonspacing_Mark}]")
        self.assertEqual(ranges, [])
        self.assertEqual(props, ["%p{L}", "%c{space}", "%p{Mn}"])
        self.assertEqual(unsupported, [])

    def test_general_category_equals_form(self):
        _, props, unsupported = A.parse_charset(r"[\p{General_Category=Enclosing_Mark}]")
        self.assertEqual(props, ["%p{Me}"])
        self.assertEqual(unsupported, [])

    def test_negated_property_is_reported_not_corrupted(self):
        ranges, props, unsupported = A.parse_charset(r"[\P{L}]")
        self.assertEqual(ranges, [])
        self.assertEqual(props, [])
        self.assertEqual(unsupported, [r"\P{L}"])

    def test_composite_property_is_reported_not_corrupted(self):
        ranges, props, unsupported = A.parse_charset(r"[\p{Grapheme_Cluster_Break=T}]")
        self.assertEqual(ranges, [])
        self.assertEqual(props, [])
        self.assertEqual(unsupported, [r"\p{Grapheme_Cluster_Break=T}"])

    def test_plain_ranges_unchanged(self):
        self.assertEqual(A.parse_charset("[a-z]"), ([(0x61, 0x7A)], [], []))


class ConversionTest(unittest.TestCase):
    def _convert(self, g4):
        import batch
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "T.g4"), "w") as fh:
                fh.write(g4)
            units = batch.discover_units(td)
            self.assertEqual(len(units), 1)
            text, report = batch.convert_unit(td, units[0])
        return text, report

    def test_lexer_charset_with_unicode_properties(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "ID : [\\p{L}\\p{Nd}_]+ ;\n"
            "WS : [\\p{White_Space}]+ -> skip ;\n")
        self.assertIn("%p{L}", text)
        self.assertIn("%p{Nd}", text)
        self.assertIn("%c{space}", text)
        self.assertIn("%x5F", text)
        # the old corruption: \p treated as the literal letter p and the
        # braces left in the set
        self.assertNotIn("%x70 / %x7B", text)

    def test_negated_property_reported(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "X : [\\P{L}] ;\n")
        msgs = [w.get("message", "") for w in report.get("warnings", [])]
        self.assertTrue(any("\\P{L}" in m for m in msgs), msgs)
        self.assertNotIn("%x7B", text)  # not the old literal-p corruption

    def test_negated_charset_with_property(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "X : ~[\\p{White_Space}\\p{L}~] ;\n")
        # ~[set] is a negated predicate over the set, then any char
        self.assertIn("%c{space}", text)
        self.assertIn("%p{L}", text)
        self.assertIn("!( ", text)
        self.assertNotIn("\\p{", text)


if __name__ == "__main__":
    unittest.main()
