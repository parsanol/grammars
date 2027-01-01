#!/usr/bin/env python3
"""Unit tests for the ANTLR -> PARG converter (tools/antlr/antlr_to_parg.py).

Run: python3 -m unittest tools/antlr/test_antlr_to_parg.py
"""
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import antlr_to_parg as A  # noqa: E402


def convert_g4(g4, captures="none", token_layer=None, entry=None):
    """Convert one .g4 source string through batch.convert_unit."""
    import batch
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, "T.g4"), "w") as fh:
            fh.write(g4)
        units = batch.discover_units(td)
        if len(units) != 1:
            raise AssertionError("expected 1 unit, got %r" % (units,))
        return batch.convert_unit(td, units[0], captures=captures,
                                  token_layer=token_layer, entry=entry)


def rule_line(text, name):
    for prefix in ("  %s = " % name, "  atomic %s = " % name):
        for line in text.splitlines():
            if line.startswith(prefix):
                return line
    raise AssertionError("rule %s not found in:\n%s" % (name, text))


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

    def test_negated_property_is_the_class_complement(self):
        ranges, props, unsupported = A.parse_charset(r"[\P{L}]")
        self.assertEqual(ranges, [])
        self.assertEqual(
            props, ["( !( %p{L} ) ( %x00-D7FF / %xE000-10FFFF ) )"])
        self.assertEqual(unsupported, [])

    def test_negated_grapheme_property_is_the_complement(self):
        ranges, props, unsupported = A.parse_charset(
            r"[\P{Grapheme_Cluster_Break=Control}]")
        self.assertEqual(ranges, [])
        self.assertEqual(unsupported, [])
        self.assertEqual(len(props), 1)
        # the complement of the baked Control ranges
        self.assertTrue(props[0].startswith("( !( ( %x00-09 / %x0B-0C"))

    def test_grapheme_property_ranges_come_from_the_table(self):
        ranges, props, unsupported = A.parse_charset(
            r"[\p{Grapheme_Cluster_Break=Extend}\p{Emoji}]")
        self.assertEqual(ranges, [])
        self.assertEqual(unsupported, [])
        self.assertEqual(len(props), 2)
        self.assertIn("%x300-36F", props[0])
        self.assertIn("%x1F1E6-1F1FF", props[1])

    def test_derived_id_properties_become_expressions(self):
        ranges, props, unsupported = A.parse_charset(
            r"[\p{ID_Start}\p{ID_Continue}]")
        self.assertEqual(ranges, [])
        self.assertEqual(unsupported, [])
        self.assertEqual(len(props), 2)
        self.assertIn("%p{L}", props[0])
        self.assertIn("%p{Nl}", props[0])
        self.assertIn("!( %x2E2F )", props[0])
        self.assertIn("%p{Mn}", props[1])
        self.assertIn("%p{Pc}", props[1])
        self.assertIn("%x200C-200D", props[1])

    def test_composite_property_is_reported_not_corrupted(self):
        # a property value outside the baked tables stays reported
        ranges, props, unsupported = A.parse_charset(
            r"[\p{Grapheme_Cluster_Break=NotAGcbValue}]")
        self.assertEqual(ranges, [])
        self.assertEqual(props, [])
        self.assertEqual(unsupported, [r"\p{Grapheme_Cluster_Break=NotAGcbValue}"])

    def test_plain_ranges_unchanged(self):
        self.assertEqual(A.parse_charset("[a-z]"), ([(0x61, 0x7A)], [], []))


class ConversionTest(unittest.TestCase):
    def _convert(self, g4):
        return convert_g4(g4)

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

    def test_negated_unsupported_property_reported(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "X : [\\P{EmojiPresentation=NotAValue}] ;\n")
        msgs = [w.get("message", "") for w in report.get("warnings", [])]
        self.assertTrue(
            any("\\P{EmojiPresentation=NotAValue}" in m for m in msgs), msgs)
        self.assertNotIn("%x7B", text)  # not the old literal-p corruption

    def test_derived_id_start_continues_into_parg(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "ID : [\\p{ID_Start}] [\\p{ID_Continue}]* ;\n")
        self.assertIn("!( %x2E2F )", text)
        self.assertIn("%p{L}", text)
        self.assertIn("%p{Pc}", text)
        self.assertIn("%x200C-200D", text)
        self.assertNotIn("\\p{ID_Start}", text)
        msgs = [w.get("message", "") for w in report.get("warnings", [])]
        self.assertEqual(msgs, [])

    def test_negated_charset_with_property(self):
        text, report = self._convert(
            "lexer grammar T;\n"
            "X : ~[\\p{White_Space}\\p{L}~] ;\n")
        # ~[set] is a negated predicate over the set, then any char
        self.assertIn("%c{space}", text)
        self.assertIn("%p{L}", text)
        self.assertIn("!( ", text)
        self.assertNotIn("\\p{", text)


class GuardLoopsTest(unittest.TestCase):
    """guard_loops must not insert `!( Y )` when Y reaches the enclosing
    rule: the lookahead closes a ref cycle the compiler rejects as left
    recursion (parsanol/grammars#43)."""

    WS = "WS : [ \\t\\r\\n]+ -> skip ;\n"

    def test_guard_skipped_for_direct_self_reference(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "expr : atom | ('+' | '-')+ expr ;\n"
            "atom : INT ;\n"
            "INT : [0-9]+ ;\n" + self.WS)
        expr = rule_line(text, "expr")
        self.assertNotIn("!( expr )", expr)
        self.assertIn("1* (", expr)

    def test_guard_skipped_for_transitive_self_reference(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "expr : atom | ('+' | '-')+ wrapper ;\n"
            "wrapper : expr ;\n"
            "atom : INT ;\n"
            "INT : [0-9]+ ;\n" + self.WS)
        expr = rule_line(text, "expr")
        self.assertNotIn("!( wrapper )", expr)
        self.assertIn("1* (", expr)

    def test_guard_kept_for_overlapping_follow_item(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "block : '>' NAME+ 'x' ;\n"
            "NAME : [a-z]+ ;\n" + self.WS)
        block = rule_line(text, "block")
        self.assertIn('!( ( "x"', block)

    def test_guard_pruned_for_disjoint_follow_item(self):
        # NAME starts [a-z] and '<' cannot start NAME: the possessive
        # repetition already stops at '<', and the needless lookahead is
        # omitted (also keeping state-mutating token dispatchers out of
        # lookahead, grammars#6).
        text, _ = convert_g4(
            "grammar T;\n"
            "block : '>' NAME+ '<' ;\n"
            "NAME : [a-z]+ ;\n" + self.WS)
        block = rule_line(text, "block")
        self.assertNotIn("!( ", block)


class CaptureProfileTest(unittest.TestCase):
    G4 = (
        "grammar T;\n"
        "main : STRING NUMBER ;\n"
        "STRING : '\"' CHARS* '\"' ;\n"
        "NUMBER : DIGIT+ ;\n"
        "WS : [ \\t\\r\\n]+ -> skip ;\n"
        "fragment DIGIT : [0-9] ;\n"
        "fragment CHARS : ~[\"] ;\n"
    )

    def test_semalume_captures_token_rules_but_not_fragments(self):
        text, report = convert_g4(self.G4, captures="semalume")
        for tok in ("STRING", "NUMBER", "WS"):
            line = rule_line(text, tok)
            self.assertIn(") as %s" % tok, line)
        # fragments/helpers stay uncaptured
        for frag in ("DIGIT", "CHARS"):
            line = rule_line(text, frag)
            self.assertNotIn("as %s" % frag, line)
        self.assertEqual(report["captures"], "semalume")
        self.assertEqual(report["synthetic_tokens"], 0)
        self.assertEqual(report["literal_token_refs"], 0)

    def test_default_profile_unchanged(self):
        text, report = convert_g4(self.G4)
        self.assertNotIn(" as ", text)
        self.assertNotIn("allow duplicate-captures", text)
        self.assertEqual(report["captures"], "none")

    def test_duplicate_capture_lint_opt_out(self):
        text, _ = convert_g4(self.G4, captures="semalume")
        self.assertIn("# parg-lint: allow duplicate-captures", text)
        self.assertIn("# Capture profile: semalume", text)

    def test_error_channel_is_not_trivia(self):
        g4 = (
            "grammar T;\n"
            "channels { ERROR }\n"
            "main : NAME ;\n"
            "NAME : [a-z]+ ;\n"
            "WS : [ \\t]+ -> channel(HIDDEN) ;\n"
            "UnexpectedCharacter : . -> channel(ERROR) ;\n"
        )
        text, _ = convert_g4(g4, captures="semalume")
        trivia = [line for line in text.splitlines()
                  if line.strip().startswith("trivia = ")][0]
        self.assertIn("WS", trivia)
        self.assertNotIn("UnexpectedCharacter", trivia)

    def test_parser_literal_maps_to_matching_lexer_token(self):
        g4 = (
            "grammar T;\n"
            "main : 'def' NAME 'if' ;\n"
            "DEF : 'def' ;\n"
            "IF : 'if' ;\n"
            "NAME : [a-z]+ ;\n"
        )
        text, report = convert_g4(g4, captures="semalume")
        main = rule_line(text, "main")
        self.assertNotIn('"def"', main)
        self.assertNotIn('"if"', main)
        self.assertIn("DEF", main)
        self.assertIn("IF", main)
        self.assertIn("NAME", main)
        self.assertIn(") as DEF", rule_line(text, "DEF"))
        self.assertIn(") as IF", rule_line(text, "IF"))
        self.assertIn(") as NAME", rule_line(text, "NAME"))
        self.assertEqual(report["literal_token_refs"], 2)
        self.assertEqual(report["synthetic_tokens"], 0)

    def test_unmatched_parser_literal_creates_synthetic_token_rule(self):
        g4 = (
            "grammar T;\n"
            "main : '{' NAME '}' 'true' ;\n"
            "NAME : [a-z]+ ;\n"
        )
        text, report = convert_g4(g4, captures="semalume")
        main = rule_line(text, "main")
        self.assertNotIn('"{"', main)
        self.assertNotIn('"true"', main)
        self.assertIn("lbrace", main)
        self.assertIn("rbrace", main)
        self.assertIn("keyword_true", main)
        self.assertIn('atomic lbrace = ( "{" ) as lbrace', text)
        self.assertIn('atomic rbrace = ( "}" ) as rbrace', text)
        self.assertIn('atomic keyword_true = ( "true" ) as keyword_true', text)
        self.assertEqual(report["synthetic_tokens"], 3)
        # synthetic rules are emitted after the source lexer rules
        self.assertLess(text.index("atomic NAME ="),
                        text.index("## Synthetic literal tokens"))

    def test_synthetic_token_name_avoids_rule_collisions(self):
        g4 = (
            "grammar T;\n"
            "main : lbrace '{' ;\n"
            "lbrace : NAME ;\n"
            "NAME : [a-z]+ ;\n"
        )
        text, _ = convert_g4(g4, captures="semalume")
        main = rule_line(text, "main")
        self.assertIn("lbrace lbrace_2", main)
        self.assertIn('atomic lbrace_2 = ( "{" ) as lbrace_2', text)

    def test_literal_prefix_order_survives_rewrite(self):
        g4 = "grammar T;\nmain : 'a' | 'ab' ;\n"
        base, _ = convert_g4(g4)
        self.assertIn('main = "ab" ~ / "a" ~ / "ab" / "a"', base)
        text, _ = convert_g4(g4, captures="semalume")
        main = rule_line(text, "main")
        self.assertIn("keyword_ab / keyword_a", main)

    def test_case_insensitive_grammar_matches_literal_case_insensitively(self):
        g4 = (
            "grammar T;\n"
            "options { caseInsensitive = true; }\n"
            "main : 'def' ;\n"
            "DEF : 'DEF' ;\n"
        )
        text, report = convert_g4(g4, captures="semalume")
        self.assertIn("main = DEF", rule_line(text, "main"))
        self.assertIn('( %i"DEF" ) as DEF', rule_line(text, "DEF"))
        self.assertEqual(report["synthetic_tokens"], 0)

    def test_case_sensitive_grammar_does_not_fold_literal_case(self):
        g4 = (
            "grammar T;\n"
            "main : 'DEF' ;\n"
            "DEF : 'def' ;\n"
        )
        text, report = convert_g4(g4, captures="semalume")
        # 'DEF' != 'def' case-sensitively: a synthetic token keeps the
        # parser literal's exact spelling (DEF stays a separate rule)
        self.assertIn("main = keyword_DEF", rule_line(text, "main"))
        self.assertIn('atomic keyword_DEF = ( "DEF" ) as keyword_DEF', text)
        self.assertEqual(report["synthetic_tokens"], 1)

    def test_semalume_cst_captures_parser_rules(self):
        g4 = (
            "grammar T;\n"
            "pair : STRING ':' NAME ;\n"
            "STRING : '\"' [a-z]* '\"' ;\n"
            "NAME : [a-z]+ ;\n"
        )
        text, report = convert_g4(g4, captures="semalume-cst")
        self.assertIn(") as pair", rule_line(text, "pair"))
        self.assertEqual(report["captures"], "semalume-cst")

    def test_semalume_cst_left_recursive_rule_captures_anchor_branch(self):
        g4 = (
            "grammar T;\n"
            "expr : expr '+' term | term ;\n"
            "term : INT ;\n"
            "INT : [0-9]+ ;\n"
        )
        text, _ = convert_g4(g4, captures="semalume-cst")
        expr = rule_line(text, "expr")
        # the recursive alternative keeps a bare leading self-reference
        self.assertTrue(expr.startswith("  expr = expr "))
        # the non-recursive anchor branch carries the capture instead
        self.assertIn("( term ) as expr", expr)
        self.assertIn(") as term", rule_line(text, "term"))
        self.assertIn(") as INT", rule_line(text, "INT"))

    def test_synth_token_names(self):
        self.assertEqual(A.synth_token_name("true"), "keyword_true")
        self.assertEqual(A.synth_token_name("False"), "keyword_False")
        self.assertEqual(A.synth_token_name("{"), "lbrace")
        self.assertEqual(A.synth_token_name("->"), "minus_gt")
        self.assertEqual(A.synth_token_name("\n"), "lit_a")

    def test_unknown_capture_profile_rejected(self):
        with self.assertRaises(ValueError):
            A.Emitter("x", "T", captures="bogus")

    def test_identifier_keyword_exclusion_balanced_across_alternatives(self):
        # NAME's body has an alternative with `*` followed by one with `1*`
        # inside a parenthesised group. The keyword-exclusion boundary must
        # come from the operand of the last repetition (as in the classic
        # profile), not a naive " * " split, which picked the tail across
        # alternatives and emitted unbalanced parens (dylan / kotlin_kotlin
        # / less failed to compile under --captures semalume).
        g4 = (
            "grammar T;\n"
            "main : IF NAME ;\n"
            "IF : 'if' ;\n"
            "NAME : ( [a-z] [a-z0-9]* | '`' ~'`'+ '`' ) ;\n"
        )
        text, _ = convert_g4(g4, captures="semalume")
        line = rule_line(text, "NAME")
        self.assertIn(") as NAME", line)
        stripped = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
        self.assertEqual(stripped.count("("), stripped.count(")"))
        self.assertIn("!( ( \"if\" ) !( %x00-5F / %x61-D7FF / %xE000-10FFFF ) )",
                      line)

    def test_identifier_keyword_exclusion_covers_ident_token_names(self):
        # The classic profile excludes keyword literals from every
        # identifier-shaped token rule (is_identifier_token_name); the
        # capture profile must exclude the same set (lean and modelica's
        # IDENT lost the exclusion and rejected accepted examples).
        g4 = (
            "grammar T;\n"
            "main : IF IDENT ;\n"
            "IF : 'if' ;\n"
            "IDENT : [a-z]+ ;\n"
        )
        classic, _ = convert_g4(g4, captures="none")
        sema, _ = convert_g4(g4, captures="semalume")
        for text in (classic, sema):
            self.assertIn('!( ( "if" ) !( ', rule_line(text, "IDENT"))
        self.assertIn(") as IDENT", rule_line(sema, "IDENT"))


class KeywordPrecedenceTest(unittest.TestCase):
    def test_identifier_rule_excludes_keyword_literals(self):
        g4 = (
            "grammar T;\n"
            "main : 'if' IDENT 'end' ;\n"
            "IF : 'if' ;\n"
            "END : 'end' ;\n"
            "IDENT : [A-Za-z] [A-Za-z0-9_]* ;\n"
        )
        text, _ = convert_g4(g4)
        line = rule_line(text, "IDENT")
        self.assertIn('!( ( "end" / "if" )', line)
        self.assertIn("!( %x30-39 / %x41-5A / %x5F / %x61-7A )", line)

    def test_keyword_literals_longest_first(self):
        g4 = (
            "grammar T;\n"
            "main : 'if' NAME ;\n"
            "IF : 'if' ;\n"
            "IFFY : 'iffy' ;\n"
            "NAME : [a-z]+ ;\n"
        )
        text, _ = convert_g4(g4)
        line = rule_line(text, "NAME")
        self.assertIn('!( ( "iffy" / "if" )', line)

    def test_non_identifier_lexer_rules_untouched(self):
        g4 = (
            "grammar T;\n"
            "main : 'x' STRING ;\n"
            "STRING : '\"' .* '\"' ;\n"
        )
        text, _ = convert_g4(g4)
        line = rule_line(text, "STRING")
        # greedy `.*` before the closing quote matches the LAST quote
        # (ANTLR regex longest match), not a keyword guard
        self.assertIn('*? ( ( %x00-D7FF / %xE000-10FFFF ) )', line)
        self.assertNotIn('!( ( "', line)


class TokenSetComplementTest(unittest.TestCase):
    """ANTLR's ~(A | B) is the complement of the UNION: every exclusion
    must fail the lookahead, so the converter emits a sequence of
    `!( X )` guards before the any-char.  An alternation of toksets
    accepted chars excluded by the other elements -- `~(LBRACE | RBRACE)`
    matched RBRACE through the `!( LBRACE )` branch (grammars#9)."""

    def test_multi_element_token_set_is_an_intersection(self):
        text, report = convert_g4(
            "grammar T;\n"
            "start : ~(A | B) ;\n"
            "A : 'a' ;\n"
            "B : 'b' ;\n")
        line = rule_line(text, "start")
        self.assertIn("!( A ) !( B ) ( %x00-D7FF / %xE000-10FFFF )", line)
        self.assertNotIn(" ) / ( !(", line)
        self.assertEqual(report["counts"]["token_sets"], 1)

    def test_single_element_token_set_output_unchanged(self):
        text, report = convert_g4(
            "grammar T;\n"
            "start : ~A ;\n"
            "A : 'a' ;\n")
        self.assertEqual(
            rule_line(text, "start"),
            "  start = ( !( A ) ( %x00-D7FF / %xE000-10FFFF ) )")
        self.assertEqual(report["counts"]["token_sets"], 1)

    def test_mixed_range_and_token_exclusion(self):
        text, report = convert_g4(
            "grammar T;\n"
            "start : ~(A | 'x') ;\n"
            "A : 'a' ;\n")
        line = rule_line(text, "start")
        self.assertIn("!( A ) !( %x78 ) ( %x00-D7FF / %xE000-10FFFF )", line)

    def test_multi_element_set_in_lexer_rule(self):
        text, report = convert_g4(
            "lexer grammar T;\n"
            "SAFE : ~(NL | QUOTE) ;\n"
            "NL : '\\n' ;\n"
            "QUOTE : '\"' ;\n")
        line = rule_line(text, "SAFE")
        self.assertIn("!( NL ) !( QUOTE ) ( %x00-D7FF / %xE000-10FFFF )", line)


class LexerModeTriviaTest(unittest.TestCase):
    """Lexer modes are lowered into the `__antlr_mode` state slot when the
    mode machine is sound (flat `mode()` or push/pop with one deterministic
    parent, no `more`): skip trivia dispatches on the active mode so a
    mode-scoped hidden rule (Verilog's SOURCE_TEXT in SOURCE_TEXT_MODE,
    mermaid's ER_COMMENT/ER_WS) is only active in its own mode, never in
    the always-on default trivia (grammars#6)."""

    def test_mode_scoped_trivia_is_dispatched_by_mode(self):
        g4 = (
            "lexer grammar T;\n"
            "channels { DIRECTIVES }\n"
            "PUSH : '`' -> pushMode(M) ;\n"
            "WS : [ \\t\\r\\n]+ -> channel(HIDDEN) ;\n"
            "mode M;\n"
            "M_HIDDEN : [a-z]+ -> channel(HIDDEN) ;\n"
            "M_DIRECT : .+ -> channel(DIRECTIVES) ;\n"
        )
        text, report = convert_g4(g4)
        trivia = [line for line in text.splitlines()
                  if line.strip().startswith("trivia = ")][0]
        self.assertIn("trivia = 1*( switch __antlr_mode {", trivia)
        self.assertIn('"DEFAULT_MODE" -> __antlr_trivia_m0', trivia)
        self.assertIn('"M" -> __antlr_trivia_m1', trivia)
        self.assertNotIn("M_HIDDEN", trivia)
        self.assertNotIn("M_DIRECT", trivia)
        default_arm = rule_line(text, "__antlr_trivia_m0")
        mode_arm = rule_line(text, "__antlr_trivia_m1")
        self.assertIn("WS__raw", default_arm)
        self.assertNotIn("M_HIDDEN", default_arm)
        self.assertIn("M_HIDDEN__raw", mode_arm)
        self.assertIn("M_DIRECT__raw", mode_arm)
        self.assertEqual(report["counts"]["modes"], 1)
        self.assertEqual(report["counts"]["modes_simulated"], 1)

    def test_more_command_keeps_modes_unsimulated(self):
        # `more` concatenates token text across lexer rules; the state
        # ops cannot express that, so the mode machine stays dropped.
        g4 = (
            "grammar T;\n"
            "main : A ;\n"
            "ML : 'x' -> more ;\n"
            "A : 'a' ;\n"
            "mode M;\n"
            "B : 'b' ;\n"
        )
        text, report = convert_g4(g4)
        self.assertNotIn("modes_simulated", report["counts"])
        self.assertGreater(report["counts"]["unsupported_commands"], 0)
        self.assertNotIn("state __antlr_mode", text)



class WrapperPrefixReorderTest(unittest.TestCase):
    """ANTLR adaptive prediction prefers a longer alternative when a
    shorter one is its prefix.  Grammars route the longer form through a
    wrapper rule (`extendedAttribute : NoArgs | ArgList ;` where the
    wrapper body starts with the shorter branch's tokens); unfold head
    references to parser rules when comparing branches (grammars#9)."""

    def test_single_branch_wrapper_prefix_moves_longer_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "item : Singleton | range_ ;\n"
            "range_ : Singleton '.' Singleton ;\n"
            "Singleton : \"'\" . \"'\" ;\n")
        self.assertEqual(rule_line(text, "item"),
                         "  item = range_ ~ / Singleton ~ / range_ / Singleton")

    def test_identifier_branch_prefix_moves_assignment_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "expr : sum_ | id_ '=' expr ;\n"
            "sum_ : id_ '+' id_ | id_ ;\n"
            "id_ : ID ;\n"
            "ID : [a-z]+ ;\n")
        self.assertEqual(rule_line(text, "expr"),
                         '  expr = ( id_ "=" expr ) ~ / sum_ ~ / id_ "=" expr / sum_')

    def test_left_recursive_rule_not_reordered(self):
        # PARG's LR rewrite relies on the non-recursive alternatives
        # coming first.
        text, _ = convert_g4(
            "grammar T;\n"
            "type : basetype | '(' type ')' | type '->' type ;\n"
            "basetype : 'int' | 'bool' ;\n")
        line = rule_line(text, "type")
        self.assertTrue(line.startswith("  type = basetype / "), line)

    def test_token_literal_prefix_moves_longer_first(self):
        # a choice of literal-bodied token rule references: ANTLR's lexer
        # longest match tokenizes `<=` as LE, while PEG ordered choice would
        # match the `<` prefix of LT and commit (gql compOp `>=`/`>`).
        text, _ = convert_g4(
            "grammar T;\n"
            "cmp : LT | LE ;\n"
            "LT : '<' ;\n"
            "LE : '<=' ;\n")
        self.assertEqual(rule_line(text, "cmp"),
                         "  cmp = LE ~ / LT ~ / LE / LT")

    def test_nullable_tail_prefix_not_reordered(self):
        # function_designator = ID [args] can match exactly what variable
        # (ID) matches, so moving it first would commit to it without the
        # arguments (algol60 `a[i]` misparsed as a call) — same-consume
        # branches keep their source order.
        text, _ = convert_g4(
            "grammar T;\n"
            "primary : variable | function_designator ;\n"
            "variable : ID ;\n"
            "function_designator : ID actuals? ;\n"
            "actuals : '(' ID ')' ;\n"
            "ID : [a-z]+ ;\n")
        self.assertEqual(
            rule_line(text, "primary"),
            "  primary = variable ~ / function_designator ~ /"
            " variable / function_designator")


class FlattenedSequenceTest(unittest.TestCase):
    """PARG's skip injection loses the trivia between tokens of a seq
    nested inside an optional/repetition body.  Flatten nested seqs so
    `inheritance : ':' ID | /* empty */ ;` still skips the space after
    the colon (grammars#9)."""

    def test_empty_alternative_branch_is_flattened(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "inheritance : ':' ID\n"
            "    | /* empty */\n"
            "    ;\n"
            "ID : [a-z]+ ;\n"
            "WS : [ \\t]+ -> skip ;\n")
        self.assertEqual(rule_line(text, "inheritance"),
                         '  inheritance = [ [ trivia ] ":" ID ]')

    def test_repetition_body_nested_sequence_is_flattened(self):
        # a nested sequence inside a repetition body is flattened so
        # PARG's per-iteration skip injection reaches its rule references
        # (janus `('PROCEDURE' IDENT statements)*` lost the space before
        # IDENT behind a nested seq + lookahead).  An EOL terminal exposed
        # to the injected skip is protected by the skip trivia precedence
        # guard (SkipTriviaPrecedenceTest).
        text, _ = convert_g4(
            "grammar T;\n"
            "log : (line? EOL)+ ;\n"
            "line : 'x' ;\n"
            "EOL : '\\n' ;\n"
            "WS : [ \\t]+ -> skip ;\n")
        line = rule_line(text, "log")
        self.assertEqual(
            line,
            "  log = [ trivia ] 1* ( ( [ trivia ] "
            "[ ( [ trivia ] line ) ] [ trivia ] EOL ) )")


class KeywordLiteralBoundaryTest(unittest.TestCase):
    """ANTLR implicit literal tokens compete with the identifier token
    rule by longest match: `namespace` does not tokenize from
    `namespaceURI`.  A PARG parser literal matches raw characters and
    would shadow the identifier alternative (grammars#9)."""

    def test_word_literal_guarded_against_identifier_continuation(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "argumentName : 'namespace' | IDENTIFIER ;\n"
            "IDENTIFIER : [A-Za-z] [A-Za-z0-9_]* ;\n")
        self.assertEqual(
            rule_line(text, "argumentName"),
            '  argumentName = ( "namespace" !( ( %x30-39 / %x41-5A / %x5F '
            '/ %x61-7A ) ) ) ~ / IDENTIFIER ~ / "namespace" !( ( %x30-39 '
            '/ %x41-5A / %x5F / %x61-7A ) ) / IDENTIFIER')

    def test_no_guard_without_identifier_token_rule(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : 'namespace' 'x' ;\n")
        self.assertEqual(rule_line(text, "main"),
                         '  main = "namespace" "x"')

    def test_no_guard_when_identifier_cannot_match_the_literal(self):
        # gerber `NAME : [._a-z$] ...` cannot start with the uppercase
        # token literal `FS` in `%FSLAX46Y46*%`, so FS is not a keyword
        # prefix of a NAME match and carries no boundary guard
        text, _ = convert_g4(
            "grammar T;\n"
            "main : FS LA ;\n"
            "FS : 'FS' ;\n"
            "LA : 'LA' ;\n"
            "NAME : [._a-z$] [._a-zA-Z0-9]* ;\n")
        self.assertEqual(rule_line(text, "main"), "  main = FS LA")


class ParserKeywordPrecedenceTest(unittest.TestCase):
    """A parser-rule word literal is an implicit ANTLR token too: it beats
    the identifier token rule even when no lexer rule spells it (janus
    `'PROCEDURE'` vs IDENT, squeak `'proc'` vs ID, grammars#9)."""

    def test_parser_word_literal_guards_identifier_token(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : 'PROCEDURE' IDENT ;\n"
            "IDENT : [A-Za-z] [A-Za-z0-9]* ;\n")
        line = rule_line(text, "IDENT")
        self.assertIn('!( ( "PROCEDURE" )', line)
        self.assertIn("!( %x30-39 / %x41-5A / %x61-7A )", line)

    def test_parser_and_lexer_keywords_combined_longest_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : 'if' 'iffy' NAME ;\n"
            "NAME : [a-z]+ ;\n")
        line = rule_line(text, "NAME")
        self.assertIn('!( ( "iffy" / "if" )', line)

    def test_parser_punctuation_literal_not_a_keyword(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : '[' IDENT ;\n"
            "IDENT : [a-z]+ ;\n")
        self.assertEqual(rule_line(text, "IDENT"),
                         "  atomic IDENT = 1* ( %x61-7A )")


class SkipTriviaPrecedenceTest(unittest.TestCase):
    """ANTLR's lexer picks the longest match and breaks ties by rule
    order: a skip/hidden rule only fires when it wins.  A PARG
    single-character trivia member must not swallow a character an
    earlier token rule wins (sickbay NL, ply EOL, catch-all WS; grammars#9)."""

    def test_single_char_ws_guarded_against_earlier_eol(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : EOL ;\n"
            "EOL : [\\r\\n]+ ;\n"
            "WS : [ \\t\\r\\n] -> skip ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( ( !( EOL ) WS ) )")

    def test_catch_all_ws_guarded_against_earlier_tokens(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : '(' ')' ;\n"
            "LPAREN : '(' ;\n"
            "RPAREN : ')' ;\n"
            "WS : . -> skip ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( ( !( ( LPAREN / RPAREN ) ) WS ) )")

    def test_later_token_does_not_guard(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : IDENT WS ;\n"
            "WS : [ \\t] -> skip ;\n"
            "IDENT : [a-z]+ ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( WS )")

    def test_multi_char_comment_skip_not_guarded(self):
        # a comment matches longer than the earlier `/` token, so in
        # ANTLR it wins the longest match and skipping is correct
        text, _ = convert_g4(
            "grammar T;\n"
            "main : '/' ;\n"
            "SLASH : '/' ;\n"
            "COMMENT : '//' ~[\\r\\n]* -> skip ;\n"
            "WS : [ \\t] -> skip ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( COMMENT / WS )")

    def test_hidden_channel_catch_all_guarded(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : '(' ;\n"
            "LPAREN : '(' ;\n"
            "ERRCHAR : . -> channel(HIDDEN) ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( ( !( LPAREN ) ERRCHAR ) )")

    def test_nullable_earlier_token_not_guarded(self):
        # a negative lookahead over a nullable rule never succeeds, so a
        # nullable earlier token must not produce a guard
        text, _ = convert_g4(
            "grammar T;\n"
            "main : 'x' ;\n"
            "MAYBE : 'a'? ;\n"
            "WS : [ a\\t] -> skip ;\n")
        self.assertEqual(rule_line(text, "trivia"),
                         "  trivia = 1*( WS )")


class LazyRepetitionTriviaTest(unittest.TestCase):
    """A rule whose whole body is a lazy repetition must stay a bare
    repetition: PARG's continuation-aware lazy repetition resolves the
    rule reference on the spine, and a leading `[ trivia ]` sequence
    wrapper hides it (xyz `desc : .*?` followed by EOL at the caller;
    grammars#9)."""

    def test_lazy_repetition_rule_body_keeps_bare_spine(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : count desc EOL ;\n"
            "desc : .*? ;\n"
            "count : NUM ;\n"
            "EOL : '\\n' ;\n"
            "WS : [ ] -> skip ;\n"
            "NUM : [0-9]+ ;\n")
        self.assertEqual(
            rule_line(text, "desc"),
            "  desc = *? ( ( [ trivia ] ( %x00-D7FF / %xE000-10FFFF ) ) )")

    def test_greedy_repetition_keeps_trivia_prefix(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : desc EOL ;\n"
            "desc : .* ;\n"
            "EOL : '\\n' ;\n"
            "WS : [ ] -> skip ;\n")
        self.assertEqual(
            rule_line(text, "desc"),
            "  desc = [ trivia ] * ( ( ( [ trivia ] "
            "( %x00-D7FF / %xE000-10FFFF ) ) ~ ) )")


class StarAlternativeLoweringTest(unittest.TestCase):
    """A greedy star branch in an ordered choice is lowered to the
    optional of a plus alternative: ANTLR can take the star's empty case
    when another branch is needed (stellaris `group : '{' (expr* | id_)
    '}'`), while a PEG star always succeeds and commits the choice."""

    def test_star_branch_becomes_optional_plus_alternative(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "group : '{' (expr* | id_) '}' ;\n"
            "expr : ID ;\n"
            "id_ : ID ;\n"
            "ID : [a-z]+ ;\n"
            "WS : [ \\t]+ -> skip ;\n")
        self.assertEqual(
            rule_line(text, "group"),
            "  group = [ trivia ] \"{\" [ ( [ trivia ] "
            "( ( 1* ( ( [ trivia ] expr ) ) ~ ) / ( id_ ~ ) / "
            "1* ( ( [ trivia ] expr ) ) / id_ ) ) ] \"}\"")

    def test_alt_without_other_branch_unchanged(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "group : '{' expr* '}' ;\n"
            "expr : ID ;\n"
            "ID : [a-z]+ ;\n"
            "WS : [ \\t]+ -> skip ;\n")
        self.assertEqual(
            rule_line(text, "group"),
            "  group = [ trivia ] \"{\" * ( ( [ trivia ] expr ) ) \"}\"")


class OptionalBacktrackTest(unittest.TestCase):
    """`[ X ] rest` expands to `( X rest / rest )` when a later element is
    the same non-nullable rule reference X: PEG's optional is possessive,
    ANTLR backtracks across the alternative (tinyos compilationUnit
    `componentDeclaration? ... componentDeclaration`, mckeeman HexCode
    `Hex? Hex Hex Hex Hex`; grammars#9)."""

    def test_optional_followed_by_same_ref_expands(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "compilationUnit : A* Component? B* Component EOF ;\n"
            "Component : 'c' ;\n"
            "A : 'a' ;\n"
            "B : 'b' ;\n")
        self.assertEqual(
            rule_line(text, "compilationUnit"),
            "  compilationUnit = * ( A ) ( ( ( Component * ( B ) Component "
            "!( %x00-D7FF / %xE000-10FFFF ) ) ~ ) / ( ( * ( B ) Component "
            "!( %x00-D7FF / %xE000-10FFFF ) ) ~ ) / ( Component * ( B ) "
            "Component !( %x00-D7FF / %xE000-10FFFF ) ) / ( * ( B ) "
            "Component !( %x00-D7FF / %xE000-10FFFF ) ) )")

    def test_lexer_optional_same_ref_expands_to_longest_first(self):
        text, _ = convert_g4(
            "lexer grammar T;\n"
            "Hex : [0-9a-f] ;\n"
            "HexCode : '1' '0' Hex Hex Hex Hex "
            "| Hex? Hex Hex Hex Hex ;\n")
        self.assertEqual(
            rule_line(text, "HexCode"),
            "  atomic HexCode = ( ( \"1\" \"0\" Hex Hex Hex Hex ) / "
            "( ( Hex Hex Hex Hex Hex ) / ( Hex Hex Hex Hex ) ) )")

    def test_optional_not_followed_by_same_ref_unchanged(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : A? B ;\n"
            "A : 'a' ;\n"
            "B : 'b' ;\n")
        self.assertEqual(rule_line(text, "main"), "  main = [ A ] B")


if __name__ == "__main__":
    unittest.main()


class StartRulePrefixTest(unittest.TestCase):
    def _convert(self, g4):
        return convert_g4(g4)

    """ANTLR's start-rule call does not require EOF: trailing input after the
    first parser rule is ignored (algol60's nullable `empty_`, the
    unicode_graphemes `emoji_sequence` prefix).  PARG's entry parse consumes
    the whole input, so the entry rule is wrapped with a trailing any-star
    (grammars#9)."""

    def test_entry_is_wrapped_with_trailing_any(self):
        text, report = self._convert(
            "grammar T;\n"
            "prog : A EOF ;\n"
            "A : 'a' ;\n")
        self.assertIn(
            "  __antlr_start = prog * ( %x00-D7FF / %xE000-10FFFF )", text)
        self.assertIn("  entry main: __antlr_start", text)
        self.assertEqual(report["entry"], "prog")


class EntryOverrideTest(unittest.TestCase):
    """A grammar whose first parser rule is a sub-rule names the
    whole-document entry (semalume/grammars#209: python3 `single_input`,
    typescript `initializer`, ...).  `entry` overrides the default choice."""

    def test_entry_override_selects_the_document_rule(self):
        text, report = convert_g4(
            "grammar T;\n"
            "single_input : A EOF ;\n"
            "file_input : A ;\n"
            "A : 'a' ;\n",
            entry="file_input")
        self.assertEqual(report["entry"], "file_input")
        self.assertIn(
            "  __antlr_start = file_input * ( %x00-D7FF / %xE000-10FFFF )",
            text)
        self.assertIn("  entry main: __antlr_start", text)

    def test_entry_default_keeps_the_first_parser_rule(self):
        _, report = convert_g4(
            "grammar T;\n"
            "single_input : A EOF ;\n"
            "file_input : A ;\n"
            "A : 'a' ;\n")
        self.assertEqual(report["entry"], "single_input")


class ModeTokenPrecedenceTest(unittest.TestCase):
    """A mode-scoped single-character token rule competes with the other
    rules of its mode under ANTLR longest-match + declaration-order
    resolution: swift-fin `V_VALUE : Any;` must not consume the `}` that the
    earlier `V_END : '}' -> popMode;` wins (grammars#9)."""

    def test_mode_catch_all_is_guarded_against_earlier_rule(self):
        text, _ = convert_g4(
            "lexer grammar T;\n"
            "OPEN : '{' ;\n"
            "CLOSE : '}' ;\n"
            "mode Value;\n"
            "V_END : '}' ;\n"
            "V_VALUE : . ;\n")
        self.assertEqual(
            rule_line(text, "V_VALUE__raw"),
            "  atomic V_VALUE__raw = ( !( V_END__raw ) "
            "( %x00-D7FF / %xE000-10FFFF ) )")

    def test_mode_catch_all_is_guarded_against_later_longer_rule(self):
        # arden `TEXT : .+?;` against the later two-character `ADSC : ';;'`
        text, _ = convert_g4(
            "lexer grammar T;\n"
            "mode Text;\n"
            "COLON_T : ':' ;\n"
            "TEXT : .+? ;\n"
            "UTEXT : ~[;:^]+ ;\n"
            "ADSC : ';;' ;\n")
        line = rule_line(text, "TEXT__raw")
        self.assertTrue(
            line.startswith(
                "  atomic TEXT__raw = ( !( ( COLON_T__raw / ADSC__raw ) )"),
            line)

    def test_flat_mode_lowering_and_type_alias_dispatcher(self):
        text, report = convert_g4(
            "grammar T;\n"
            "main : A rest ;\n"
            "rest : ALIAS ;\n"
            "A : 'a' -> mode(M) ;\n"
            "ALIAS : 'c' -> mode(DEFAULT_MODE) ;\n"
            "mode M;\n"
            "A_M : 'b' -> type(A) ;\n")
        self.assertEqual(report["counts"]["modes_simulated"], 1)
        self.assertIn("state __antlr_mode: string", text)
        self.assertIn(
            '  A = switch __antlr_mode { "DEFAULT_MODE" -> A__m0 "M" -> A__m1 }',
            text)
        self.assertIn(
            '  ALIAS = switch __antlr_mode { "DEFAULT_MODE" -> ALIAS__m0 }',
            text)
        # each producer writes its target mode after matching
        self.assertIn('set __antlr_mode = "M"', rule_line(text, "A__m0"))
        self.assertIn('set __antlr_mode = "DEFAULT_MODE"',
                      rule_line(text, "ALIAS__m0"))
        # a token type absent from the active mode fails (no default arm)
        self.assertNotIn("_ ->", rule_line(text, "A"))
        # the entry wrapper initialises the slot before any token
        self.assertIn(
            'atomic __antlr_start = ( set __antlr_mode = "DEFAULT_MODE" ) '
            "main * ( %x00-D7FF / %xE000-10FFFF )", text)

    def test_push_pop_lowering_restores_the_pushed_parent(self):
        text, report = convert_g4(
            "grammar T;\n"
            "main : OPEN body CLOSE ;\n"
            "body : INNER CLOSE_B ;\n"
            "OPEN : '{' -> pushMode(BODY) ;\n"
            "CLOSE : '}' ;\n"
            "mode BODY;\n"
            "INNER : [a-z]+ ;\n"
            "CLOSE_B : '}' -> popMode ;\n")
        self.assertEqual(report["counts"]["modes_simulated"], 1)
        self.assertIn('set __antlr_mode = "BODY"', rule_line(text, "OPEN__m0"))
        self.assertIn('set __antlr_mode = "DEFAULT_MODE"',
                      rule_line(text, "CLOSE_B__m1"))

    def test_default_mode_catch_all_is_guarded_against_earlier_token(self):
        # ANTLR's lexer only lets the catch-all match a character no
        # earlier token rule wins; tinyos_nesc `symbol : OTHER` must not
        # swallow `{`/`}` that OBRACE/CBRACE win
        text, _ = convert_g4(
            "lexer grammar T;\n"
            "A : 'a' ;\n"
            "OTHER : . ;\n")
        self.assertEqual(
            rule_line(text, "OTHER"),
            "  atomic OTHER = ( !( A ) ( %x00-D7FF / %xE000-10FFFF ) )")

    def test_default_mode_wildcard_ignores_later_single_char_rule(self):
        # a later single-character token rule loses the tie to the
        # earlier catch-all rule, so it does not guard it
        text, _ = convert_g4(
            "lexer grammar T;\n"
            "OTHER : . ;\n"
            "A : 'a' ;\n")
        self.assertEqual(rule_line(text, "OTHER"),
                         "  atomic OTHER = ( %x00-D7FF / %xE000-10FFFF )")


class NullableTailPrefixReorderTest(unittest.TestCase):
    """A branch whose trailing elements are nullable can stop after its
    non-nullable core, so it shadows a longer branch the same way a bare
    ref would: dot `stmt : node_stmt | ... | id_ '=' id_` where
    `node_stmt = node_id attr_list?`, `node_id = id_ port?` (grammars#9)."""

    def test_nullable_tail_core_moves_longer_branch_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "expr : wrapped | ID '=' ID ;\n"
            "wrapped : ID trail? ;\n"
            "trail : '[' ID ']' ;\n"
            "ID : [a-z]+ ;\n")
        self.assertEqual(rule_line(text, "expr"),
                         '  expr = ( ID "=" ID ) ~ / wrapped ~ / ID "=" ID / wrapped')


class NestedAltReorderTest(unittest.TestCase):
    """Prefix reordering applies to nested alternations too, not only the
    top-level rule alternatives: focal `('all' | grpnum | linenum)` with
    `linenum = grpnum '.' INTEGER` (grammars#9)."""

    def test_nested_alt_moves_longer_prefix_branch_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "do_ : 'DO' ('all' | grpnum | linenum) ;\n"
            "grpnum : INTEGER ;\n"
            "linenum : grpnum '.' INTEGER ;\n"
            "INTEGER : [0-9]+ ;\n")
        self.assertEqual(
            rule_line(text, "do_"),
            '  do_ = "DO" ( ( "all" ~ ) / ( linenum ~ ) / ( grpnum ~ ) '
            '/ "all" / linenum / grpnum )')


class TokenLongestMatchReorderTest(unittest.TestCase):
    """ANTLR's lexer resolves tokens by longest match, so a parser choice
    of token refs must try the token that can consume more first:
    muparser INT/FLOAT, supercollider DECIMAL/HEX/FLOAT, yara
    HEX_LITERAL/DECIMAL_LITERAL, and literal-vs-token (`'$'` vs
    STRING_ID) (grammars#9)."""

    def test_longer_token_first(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "atom : ( INT | FLOAT ) ;\n"
            "INT : [0-9]+ ;\n"
            "FLOAT : [0-9]+ '.' [0-9]* | '.' [0-9]+ ;\n")
        self.assertEqual(rule_line(text, "atom"),
                         "  atom = ( FLOAT ~ / INT ~ / FLOAT / INT )")

    def test_optional_tail_superset_token_first(self):
        # FLOAT matches everything DECIMAL matches plus optional
        # fraction/exponent
        text, _ = convert_g4(
            "grammar T;\n"
            "number : ( DECIMAL | HEX | FLOAT ) ;\n"
            "FLOAT : DECDIGIT+ ('.' DECDIGIT+)? ('e' DECDIGIT+)? ;\n"
            "DECIMAL : DECDIGIT+ ;\n"
            "HEX : '0x' HEXDIGIT+ ;\n"
            "fragment DECDIGIT : [0-9] ;\n"
            "fragment HEXDIGIT : [0-9a-f] ;\n")
        self.assertEqual(
            rule_line(text, "number"),
            "  number = ( HEX ~ / FLOAT ~ / DECIMAL ~ / HEX / FLOAT / DECIMAL )")

    def test_literal_prefixed_token_first(self):
        # DECIMAL_LITERAL digits+ vs HEX_LITERAL '0x' hex+ (yara 0x00)
        text, _ = convert_g4(
            "grammar T;\n"
            "meta : number | HEX_LITERAL ;\n"
            "number : DECIMAL_LITERAL ;\n"
            "DECIMAL_LITERAL : DEC_DIGIT+ ;\n"
            "HEX_LITERAL : '0x' HEX_DIGIT+ ;\n"
            "fragment DEC_DIGIT : [0-9] ;\n"
            "fragment HEX_DIGIT : [0-9a-f] ;\n")
        self.assertEqual(
            rule_line(text, "meta"),
            "  meta = HEX_LITERAL ~ / number ~ / HEX_LITERAL / number")

    def test_literal_shadowed_by_longer_token_moves_token_first(self):
        # yara `('$' | STRING_ID) AT expr`: STRING_ID = '$' name*
        text, _ = convert_g4(
            "grammar T;\n"
            "e : ('$' | STRING_ID) ID ;\n"
            "STRING_ID : '$' [a-zA-Z0-9_]* ;\n"
            "ID : [a-z]+ ;\n")
        self.assertEqual(rule_line(text, "e"),
                         '  e = ( ( STRING_ID ~ ) / ( "$" ~ ) / STRING_ID / "$" ) ID')

    def test_keyword_set_does_not_jump_an_unbounded_identifier(self):
        # asm8080 `label : name | register_ | assemblerdirective`:
        # REGISTER 'PC' / ASSEMBLER_DIRECTIVE 'ORG' are two+ characters, but
        # NAME `[A-Z?@] [A-Z0-9.$?@"]*` reaches them too, so neither token
        # is a proper extension of the other and ANTLR's declaration order
        # stands.  Reordering them first committed `BPC:` to REGISTER `B`
        # and rejected the line (grammars#6 round 11).
        text, _ = convert_g4(
            "grammar T;\n"
            "label : name | register_ | assemblerdirective ;\n"
            "assemblerdirective : ASSEMBLER_DIRECTIVE ;\n"
            "register_ : REGISTER ;\n"
            "name : NAME ;\n"
            "ASSEMBLER_DIRECTIVE : 'ORG' | 'END' | 'EQU' ;\n"
            "REGISTER : 'A' | 'B' | 'PC' | 'SP' ;\n"
            "NAME : [A-Z?@] [A-Z0-9.$?@]* ;\n")
        self.assertEqual(
            rule_line(text, "label"),
            "  label = name ~ / register_ ~ / assemblerdirective ~ /"
            " name / register_ / assemblerdirective")

    def test_bounded_token_still_moves_before_the_prefix_token(self):
        # the fix must not disable the genuine prefix case: INT digits+ is a
        # proper prefix of FLOAT digits+ '.' digits*
        text, _ = convert_g4(
            "grammar T;\n"
            "atom : ( INT | FLOAT ) ;\n"
            "INT : [0-9]+ ;\n"
            "FLOAT : [0-9]+ '.' [0-9]* ;\n")
        self.assertEqual(rule_line(text, "atom"),
                         "  atom = ( FLOAT ~ / INT ~ / FLOAT / INT )")


class LongestTailRepetitionTest(unittest.TestCase):
    """A greedy star followed by a non-nullable item whose first chars
    overlap the star body must match up to the LAST item: `A* Y` becomes
    `A*? !( A+? Y ) Y` (turtle PN_PREFIX, prov-n PREFX, bibtex
    STRING_LITERAL, rfc1035-style greedy lexer tails) (grammars#9).

    Round 11 (grammars#6) moved the guard before the trailing item and
    gave it a mandatory first step: the older `A*? Y !( A*? Y )` vetoed a
    legitimate match whenever the rest of the file held one more reachable
    `Y`, which rejected every asm8080 `STRING` in a file that quotes twice
    (the body cannot step over a closing quote, so ANTLR's longest match
    stops at the first one too)."""

    def test_greedy_star_overlapping_tail_becomes_lazy_last_match(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "s : STRING_LITERAL ;\n"
            "STRING_LITERAL : '{' (ESC | B)* '}' ;\n"
            "fragment ESC : '\\\\' . ;\n"
            "fragment B : ~[\\\\\\u0000-\\u001F] ;\n"
            "WS : [ \\t\\r\\n]+ -> skip ;\n")
        line = rule_line(text, "STRING_LITERAL")
        self.assertIn('*? ( ( ESC / B ) ) !( ( 1*? ( ( ESC / B ) ) "}" ) ) "}"',
                      line)

    def test_greedy_tail_guard_sits_before_the_closing_item(self):
        # asm8080 STRING: `'` (`''` | ~`'`)* `'`.  The star body starts with
        # `'` (the `''` escape), so the longest-match lowering applies; the
        # guard must demand one more body step instead of looking past the
        # token for a later `A* Y`.
        text, _ = convert_g4(
            "grammar T;\n"
            "s : STRING ;\n"
            "STRING : '\\u0027' ('\\u0027\\u0027' | ~'\\u0027')* '\\u0027' ;\n"
            "WS : [ \\t\\r\\n]+ -> skip ;\n")
        line = rule_line(text, "STRING")
        self.assertIn("""*? ( ( "''" /""", line)
        self.assertIn("""!( ( 1*? ( ( "''" /""", line)
        self.assertTrue(line.index("1*?") < line.rindex('"\'"'),
                        "the guard must precede the trailing quote")


class ParserLiteralTokenPrecedenceTest(unittest.TestCase):
    """ANTLR implicit literal tokens win equal-length ties against token
    rules; a token rule must not match the literal text unless it can
    match longer (rfc822 CHAR, asmRISCV NAME, metamath
    PRINTABLECHARACTER; grammars#9)."""

    def test_single_char_token_excludes_literal(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "email : atom '@' atom ;\n"
            "atom : CHAR+ ;\n"
            "CHAR : [\\u0000-\\u0127] ;\n")
        self.assertEqual(
            rule_line(text, "CHAR"),
            '  atomic CHAR = ( !( ( "@" ) ) ( %x00-127 ) )')

    def test_repetition_token_excludes_literal_unless_longer(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : PRINTABLECHARACTER '$.' ;\n"
            "PRINTABLECHARACTER : [\\x21-\\x7E]+ ;\n")
        self.assertEqual(
            rule_line(text, "PRINTABLECHARACTER"),
            '  atomic PRINTABLECHARACTER = ( !( ( "$." ) !( %x21-7E ) ) '
            '( 1* ( %x21-7E ) ) )')

    def test_identifier_token_excludes_nonword_literal(self):
        # asmRISCV NAME : [.A-Z_] ... vs parser literal '.align'
        text, _ = convert_g4(
            "grammar T;\n"
            "main : '.align' NAME ;\n"
            "NAME : [.A-Za-z_][A-Za-z0-9_]* ;\n")
        line = rule_line(text, "NAME")
        self.assertIn('!( ( ".align" ) !( ', line)


class NestedContextTriviaTest(unittest.TestCase):
    """ANTLR skips hidden tokens before every token, including parser
    literals inside optional/repetition bodies and alternatives in
    repetition bodies (prov-n optionalAttributeValuePairs, yara
    string_id_list; grammars#9)."""

    def test_literal_in_optional_sequence_gets_trivia(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : ID (',' '[' ID ']')? ;\n"
            "ID : [a-z]+ ;\n"
            "WS : ' '+ -> skip ;\n")
        self.assertEqual(
            rule_line(text, "main"),
            '  main = [ trivia ] ID [ ( [ trivia ] "," [ trivia ] "[" '
            '[ trivia ] ID [ trivia ] "]" ) ]')

    def test_alt_in_repetition_body_gets_trivia(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "main : ID (',' (ID | WILD))* EOF ;\n"
            "ID : [a-z]+ ;\n"
            "WILD : [a-z]+ '*' ;\n"
            "WS : ' '+ -> skip ;\n")
        line = rule_line(text, "main")
        self.assertIn('[ trivia ] ( ( WILD ~ ) / ( ID ~ ) / WILD / ID )',
                      line)


class OptionalPrefixTokenLongestMatchTest(unittest.TestCase):
    """A token with an optional prefix can match a prefix of a longer
    literal-prefixed token, so the longer token must be tried first:
    DECIMAL `['-'] DIGIT+` matches the `0` of HEX `0x...` / BINARY `0b...`
    (chip8octo), INTEGER_LITERAL with its optional brace/quote prefix a
    prefix of bibtex STRING_LITERAL (grammars#9 round 10)."""

    def test_optional_prefixed_token_moves_after_literal_prefixed(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "num_ : DECIMAL | HEX | BINARY ;\n"
            "DECIMAL : '-'? DIGIT+ ;\n"
            "HEX : '0x' HEXDIGIT+ ;\n"
            "BINARY : '0b' [01]+ ;\n"
            "fragment DIGIT : [0-9] ;\n"
            "fragment HEXDIGIT : [0-9a-f] ;\n")
        self.assertEqual(rule_line(text, "num_"),
                         "  num_ = HEX ~ / BINARY ~ / DECIMAL ~ / HEX / BINARY / DECIMAL")


class OverlappingOptionalBacktrackTest(unittest.TestCase):
    """PEG's optional is possessive, so `[ X ] rest` must expand to
    `( X rest / rest )` not only when `rest` repeats the same rule
    reference, but whenever FIRST(X) overlaps FIRST(rest): snobol `line :
    label? subject ...` where label = STRING and subject = AMP? STRING —
    PEG commits to the optional label and then fails on subject, while
    ANTLR predicts the alternative without it (grammars#9 round 10)."""

    def test_distinct_rules_with_overlapping_first_sets_expand(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "line : label? subject EQ expr ;\n"
            "label : STRING ;\n"
            "subject : AMP? STRING ;\n"
            "expr : STRING ;\n"
            "STRING : [a-z]+ ;\n"
            "AMP : '&' ;\n"
            "EQ : '=' ;\n")
        self.assertEqual(
            rule_line(text, "line"),
            "  line = ( ( label subject EQ expr ) ~ / ( subject EQ expr ) ~ /"
            " label subject EQ expr / subject EQ expr )")

    def test_disjoint_first_sets_keep_the_optional(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "line : AMP? subject EQ ;\n"
            "subject : STRING ;\n"
            "AMP : '&' ;\n"
            "STRING : [a-z]+ ;\n"
            "EQ : '=' ;\n")
        self.assertEqual(rule_line(text, "line"),
                         "  line = [ AMP ] subject EQ")


class ViableLoopGuardTest(unittest.TestCase):
    """ANTLR's adaptive loop prediction refuses an iteration that no viable
    continuation can follow: abnf `concatenation : repetition+` stops
    before the next rule's identifier, because a concatenation is followed
    by '/' or by the next rule_, never by '='.  PEG's repetition is
    possessive and swallows the identifier, so a trailing ambiguous loop
    gets the and-predicate "another iteration or a follow can start"
    (grammars#9 round 10)."""

    def test_trailing_ambiguous_loop_gets_the_and_predicate(self):
        text, _ = convert_g4(
            "grammar T;\n"
            "rulelist : rule_* EOF ;\n"
            "rule_ : ID '=' elements ;\n"
            "elements : alternation ;\n"
            "alternation : concatenation ('/' concatenation)* ;\n"
            "concatenation : repetition+ ;\n"
            "repetition : element ;\n"
            "element : ID | NUM ;\n"
            "ID : [a-z]+ ;\n"
            "NUM : [0-9]+ ;\n"
            "WS : [ \\t\\r\\n]+ -> skip ;\n")
        line = rule_line(text, "concatenation")
        self.assertIn('1* ( ( ( [ trivia ] repetition !( !( ( [ trivia ] (',
                      line)
        self.assertIn('%x2F-39 / %x61-7A', line)

    def test_full_range_loop_gets_the_continuation_viability_guard(self):
        # `desc : .*` before EOL: the static and-predicate is vacuous
        # (FIRST covers every code point) but the continuation-viability
        # predicate still matters — greedy `.*` would swallow the EOL,
        # and `~` refuses the iteration that leaves no EOL to follow
        text, _ = convert_g4(
            "grammar T;\n"
            "main : desc EOL ;\n"
            "desc : .* ;\n"
            "EOL : '\\n' ;\n"
            "WS : [ ] -> skip ;\n")
        self.assertEqual(
            rule_line(text, "desc"),
            "  desc = [ trivia ] * ( ( ( [ trivia ] "
            "( %x00-D7FF / %xE000-10FFFF ) ) ~ ) )")


class CallerLookaheadTest(unittest.TestCase):
    """grammars#61: the caller follow as a one-character lookahead predicate
    on every alternative of an ambiguous parser rule, with the plain ordered
    choice kept as the fallback."""

    def _expr_grammar(self):
        return ("grammar T;\n"
                "main : expr ';' ;\n"
                "expr : ID | ID '+' ID ;\n"
                "ID : [a-z]+ ;\n"
                "SEMI : ';' ;\n"
                "WS : [ \\t\\r\\n]+ -> skip ;\n")

    def test_ambiguous_alternatives_carry_the_follow_guard(self):
        text, report = convert_g4(self._expr_grammar())
        guard = ("!( !( ( [ trivia ] ( %x3B / [ trivia ] "
                 "!( %x00-D7FF / %xE000-10FFFF ) ) ) ) )")
        line = rule_line(text, "expr")
        # the longer alternative stays first and every alternative is
        # guarded; the follow class is `;` plus end of input
        self.assertEqual(
            line,
            "  expr = ( ( [ trivia ] ID \"+\" ID ) %s ) ~ /"
            " ( ( [ trivia ] ID ) %s ) ~ / ( [ trivia ] ID \"+\" ID ) ~ /"
            " ( [ trivia ] ID ) ~ / ( [ trivia ] ID \"+\" ID ) %s /"
            " ( [ trivia ] ID ) %s / [ trivia ] ID \"+\" ID / [ trivia ] ID"
            % (guard, guard, guard, guard))
        self.assertEqual(report["choice_lookahead"]["guarded"], ["expr"])
        self.assertEqual(report["caller_lookahead"]["alternatives"], 2)

    def test_guard_keeps_the_plain_ordered_choice_as_fallback(self):
        text, _ = convert_g4(self._expr_grammar())
        # the unguarded alternatives follow the guarded ones
        self.assertTrue(rule_line(text, "expr").endswith(
            "/ [ trivia ] ID \"+\" ID / [ trivia ] ID"))

    def test_disjoint_first_sets_are_not_guarded(self):
        text, report = convert_g4(
            "grammar T;\n"
            "main : item ';' ;\n"
            "item : 'x' | 'y' ;\n"
            "WS : [ ]+ -> skip ;\n")
        self.assertEqual(rule_line(text, "item"),
                         "  item = [ trivia ] \"x\" / [ trivia ] \"y\"")
        self.assertEqual(report["choice_lookahead"]["ambiguous"], [])
        self.assertEqual(report["caller_lookahead"]["rules"], 0)

    def test_left_recursive_rule_is_never_guarded(self):
        text, report = convert_g4(
            "grammar T;\n"
            "main : expr ';' ;\n"
            "expr : expr '+' ID | ID ;\n"
            "ID : [a-z]+ ;\n"
            "WS : [ ]+ -> skip ;\n")
        self.assertNotIn("!( !(", rule_line(text, "expr"))
        self.assertEqual(report["choice_lookahead"]["guarded"], [])

    def test_left_recursive_anchor_overlap_is_reported(self):
        # a precedence decision the follow cannot make: two anchor
        # alternatives of a left-recursive rule share a first character
        _text, report = convert_g4(
            "grammar T;\n"
            "main : expr ';' ;\n"
            "expr : expr '+' ID | ID | ID '!' ;\n"
            "ID : [a-z]+ ;\n"
            "WS : [ ]+ -> skip ;\n")
        self.assertEqual(report["choice_lookahead"]["lr_ambiguous"], ["expr"])

    def test_token_reference_alternatives_are_reported(self):
        # the ANTLR lexer decides `foo`/`foobar` by longest match: a
        # token-layer decision, not a parser prediction
        _text, report = convert_g4(
            "grammar T;\n"
            "main : x ';' ;\n"
            "x : A | B ;\n"
            "A : 'foo' ;\n"
            "B : 'foobar' ;\n"
            "WS : [ ]+ -> skip ;\n")
        self.assertEqual(report["choice_lookahead"]["token_ambiguous"], ["x"])

    def test_dense_grammar_is_left_unguarded(self):
        # the fallback doubles every guarded alternative; a grammar over
        # the cap keeps its plain ordered choice (whole unit, deterministic)
        saved = A.MAX_LK_ALTERNATIVES
        A.MAX_LK_ALTERNATIVES = 1
        try:
            text, report = convert_g4(self._expr_grammar())
        finally:
            A.MAX_LK_ALTERNATIVES = saved
        self.assertEqual(report["caller_lookahead"]["rules"], 0)
        self.assertEqual(report["caller_lookahead"]["skipped_alternatives"], 2)
        self.assertEqual(rule_line(text, "expr"),
                         "  expr = [ trivia ] ID \"+\" ID / [ trivia ] ID")


class TokenLayerEmissionTest(unittest.TestCase):
    """rs#1105 / grammars#6: the optional `tokens { ... }` emission.  The
    engine's lex pass decides every token (longest match across the active
    mode's rules, commands), so the parser rules consume token types and
    the guard emulation (skip trivia, token longest-match reorder, the
    lexer-mode state slot) is not emitted."""

    def _grammar(self):
        return ("grammar T;\n"
                "prog : expr ';' EOF ;\n"
                "expr : expr '+' term | term ;\n"
                "term : ID | NUMBER ;\n"
                "ID : [a-z]+ ;\n"
                "NUMBER : [0-9]+ ;\n"
                "HEX : '0x' [0-9a-f]+ ;\n"
                "WS : [ \\t\\r\\n]+ -> skip ;\n"
                "COMMENT : '//' ~[\\r\\n]* -> channel(HIDDEN) ;\n")

    def test_tokens_block_and_parser_token_refs(self):
        text, report = convert_g4(self._grammar(), token_layer=True)
        self.assertIn("  tokens {", text)
        self.assertIn("    semicolon = \";\"", text)   # synthetic literal
        self.assertIn("    plus = \"+\"", text)
        self.assertIn("    ID = 1* ( %x61-7A )", text)
        self.assertIn("    WS =", text)
        self.assertIn("-> skip", text)
        self.assertIn("-> channel(HIDDEN)", text)
        # no guard emulation: no skip trivia, no atomic lexer rules
        self.assertNotIn("skip = trivia", text)
        self.assertNotIn("[ trivia ]", text)
        self.assertNotIn("atomic ", text)
        self.assertIn("  prog = expr semicolon EOF", text)
        self.assertIn("  term = ID / NUMBER", text)
        self.assertIn("__antlr_start = prog * (", text)
        self.assertEqual(report["token_layer"]["rules"], 7)
        self.assertEqual(report["token_layer"]["commands"],
                         {"skip": 1, "channel": 1})

    def test_semalume_captures_wrap_token_rule_bodies(self):
        # rs#1171: the semalume token captures ride inside the tokens
        # block rule bodies (`( body ) as NAME`); the parser-side
        # literals are token references as on a guard-lowered grammar.
        text, report = convert_g4(self._grammar(), captures="semalume",
                                  token_layer=True)
        self.assertEqual(report["captures"], "semalume")
        self.assertIn("# Capture profile: semalume", text)
        self.assertIn("# Token layer:", text)
        self.assertIn("    plus = ( \"+\" ) as plus", text)
        self.assertIn("    semicolon = ( \";\" ) as semicolon", text)
        self.assertIn("    ID = ( 1* ( %x61-7A ) ) as ID", text)
        self.assertIn(
            "    WS = ( 1* ( ( %x09-0A / %x0D / %x20 ) ) ) as WS -> skip",
            text)
        self.assertIn(") as COMMENT -> channel(HIDDEN)", text)
        # the capture rides the tokens block only: no character-level
        # captured atomic rules
        self.assertNotIn("atomic ", text)
        self.assertIn("  term = ID / NUMBER", text)

    def test_semalume_token_layer_captures_expanded_fragments_not_emitted(self):
        g4 = ("grammar F;\n"
              "main : NUMBER EOF ;\n"
              "NUMBER : DIGIT+ ;\n"
              "fragment DIGIT : [0-9] ;\n"
              "WS : [ ]+ -> skip ;\n")
        text, _report = convert_g4(g4, captures="semalume", token_layer=True)
        self.assertIn("    NUMBER = ( 1* ( %x30-39 ) ) as NUMBER", text)
        self.assertNotIn("    DIGIT = ", text)
        self.assertNotIn("DIGIT", text.split("tokens {", 1)[1])

    def test_classic_captures_leave_the_token_layer_uncaptured(self):
        text, report = convert_g4(self._grammar(), token_layer=True)
        self.assertEqual(report["captures"], "none")
        self.assertNotIn(" as ID", text)
        self.assertNotIn(" as plus", text)

    def test_default_conversion_is_unchanged(self):
        text, report = convert_g4(self._grammar())
        self.assertNotIn("  tokens {", text)
        self.assertIn("  skip = trivia", text)
        self.assertIn("  atomic ID =", text)
        self.assertNotIn("token_layer", report)

    def test_lexer_commands_modes_and_mode_stack(self):
        g4 = ("lexer grammar L;\n"
              "channels { COMMENTS }\n"
              "OPEN : '\\'' -> pushMode(BODY) ;\n"
              "WS : [ ]+ -> skip ;\n"
              "mode BODY;\n"
              "TEXT : [a-z]+ -> more ;\n"
              "CLOSE : '\\'' -> type(STRING), popMode ;\n"
              "NL : '\\n' -> channel(COMMENTS) ;\n"
              "ESC : '\\n' -> mode(START) ;\n"
              "mode START;\n"
              "ID : [A-Z] -> mode(DEFAULT_MODE) ;\n")
        text, report = convert_g4(g4, token_layer=True)
        self.assertIn("OPEN = \"'\" -> pushMode(BODY)", text)
        self.assertIn("TEXT = 1* ( %x61-7A ) -> more", text)
        self.assertIn("CLOSE = \"'\" -> type(STRING), popMode", text)
        self.assertIn("NL = \"\\n\" -> channel(COMMENTS)", text)
        self.assertIn("ESC = \"\\n\" -> mode(START)", text)
        self.assertIn("ID = %x41-5A -> mode(DEFAULT_MODE)", text)
        self.assertIn("    mode BODY {", text)
        self.assertIn("    mode START {", text)
        self.assertEqual(report["token_layer"]["modes"], ["BODY", "START"])
        self.assertIn("pushMode", report["token_layer"]["commands"])
        self.assertIn("popMode", report["token_layer"]["commands"])
        self.assertIn("more", report["token_layer"]["commands"])
        self.assertIn("type", report["token_layer"]["commands"])

    def test_fragment_is_inlined_and_not_a_token(self):
        g4 = ("grammar T;\n"
              "prog : ID EOF ;\n"
              "ID : LETTER ( LETTER | DIGIT )* ;\n"
              "WS : [ ]+ -> skip ;\n"
              "fragment LETTER : [a-z] ;\n"
              "fragment DIGIT : [0-9] ;\n")
        text, report = convert_g4(g4, token_layer=True)
        self.assertNotIn("LETTER =", text)
        self.assertNotIn("DIGIT =", text)
        self.assertIn("    ID = ( %x61-7A * ( ( %x61-7A / %x30-39 ) ) )", text)
        # token body references a non-fragment token rule stay references
        self.assertEqual(report["token_layer"]["recursive_fragments_approximated"], [])

    def test_recursive_fragment_is_approximated_and_reported(self):
        g4 = ("grammar T;\n"
              "prog : ID EOF ;\n"
              "ID : LETTER ( NEST | DIGIT )* ;\n"
              "WS : [ ]+ -> skip ;\n"
              "fragment LETTER : [a-z] ;\n"
              "fragment DIGIT : [0-9] ;\n"
              "fragment NEST : '(' ( NEST | DIGIT )* ')' ;\n")
        text, report = convert_g4(g4, token_layer=True)
        self.assertNotIn("NEST =", text)
        self.assertEqual(
            report["token_layer"]["recursive_fragments_approximated"],
            ["NEST"])
        self.assertEqual(
            report["token_layer"]["recursive_fragment_depth"], 2)
        self.assertTrue(any("NEST" in w["message"]
                            for w in report["warnings"]))
        # the self reference is unfolded two levels before it is dropped
        # (nested parentheses tokenize to that depth); the leaf
        # alternative stays
        self.assertEqual(text.count('"("'), 3)
        self.assertIn('( "(" * ( %x30-39 ) ")" )', text)

    def test_token_rule_commands_and_tie_order(self):
        # synthetic literal rules precede the grammar's token rules: ANTLR's
        # implicit literal tokens win equal-length ties
        g4 = ("grammar T;\n"
              "prog : 'if' ID EOF ;\n"
              "IF : 'if' ;\n"
              "ID : [a-z]+ ;\n"
              "WS : [ ]+ -> skip ;\n")
        text, report = convert_g4(g4, token_layer=True)
        # the literal is spelled by an existing rule: reused, not duplicated
        self.assertIn("  prog = IF ID EOF", text)
        self.assertEqual(report["token_layer"]["synthetic_tokens"], [])


class LexerLongestMatchPlusTest(unittest.TestCase):
    """greedy `A+ Y` in a lexer rule: ANTLR's regex longest match backtracks
    the plus to the last `Y`, while PEG's `1*` is possessive and swallows
    it (tcpdump DESTINATION `~[ \\t\\r\\n<>]+ ':'`; tcpdump 1 -> 10/10)."""

    _g4 = ("grammar T;\n"
           "main : TOKEN ';' ;\n"
           "TOKEN : ~[ \\n]+ ':' ;\n"
           "WS : [ ]+ -> skip ;\n")

    _expected = (
        "  atomic TOKEN = ( ( %x00-09 / %x0B-1F / %x21-D7FF / %xE000-10FFFF )"
        " *? ( ( %x00-09 / %x0B-1F / %x21-D7FF / %xE000-10FFFF ) )"
        " !( ( 1*? ( ( %x00-09 / %x0B-1F / %x21-D7FF / %xE000-10FFFF ) )"
        " \":\" ) ) \":\" )")

    def test_greedy_plus_reanchors_the_following_literal(self):
        text, _report = convert_g4(self._g4)
        self.assertEqual(rule_line(text, "TOKEN"), self._expected)

    def test_greedy_plus_reanchors_in_the_token_layer_too(self):
        text, _report = convert_g4(self._g4, token_layer=True)
        self.assertIn("    TOKEN = " + self._expected[len("  atomic TOKEN = "):],
                      text)


class ParserLiteralPrefixTest(unittest.TestCase):
    """ANTLR's implicit literal token loses the lexer's longest match to a
    token rule that matches a longer string (`":"` vs `ASSIGN : ':='`):
    `x := 1` never produces the implicit `:` token.  In PARG a parser
    literal matches raw characters, so it carries a negative lookahead on
    the longer token's residual after the literal (pluscal label `:`)."""

    def test_parser_literal_guards_a_longer_token_prefix(self):
        g4 = ("grammar T;\n"
              "main : ':' ID? ';' ;\n"
              "ASSIGN : ':=' ;\n"
              "ID : [a-z]+ ;\n"
              "WS : [ ]+ -> skip ;\n")
        text, _report = convert_g4(g4)
        self.assertEqual(
            rule_line(text, "main"),
            '  main = [ trivia ] ":" !( "=" ) [ ( [ trivia ] ID ) ] ";"')

    def test_literal_without_longer_token_is_not_guarded(self):
        g4 = ("grammar T;\n"
              "main : ':' ID? ';' ;\n"
              "ID : [a-z]+ ;\n"
              "WS : [ ]+ -> skip ;\n")
        text, _report = convert_g4(g4)
        self.assertEqual(
            rule_line(text, "main"),
            '  main = [ trivia ] ":" [ ( [ trivia ] ID ) ] ";"')


class ModeAliasPlaceholderTest(unittest.TestCase):
    """a `tokens { X }` type alias produced by a mode rule's `-> type(X)`
    command is emitted as the mode-switch dispatcher, not as an undefined
    never-match placeholder (gerber `tokens { FIELD }` + type(FIELD))."""

    def test_mode_type_alias_is_not_a_placeholder(self):
        g4 = ("grammar T;\n"
              "tokens { FIELD }\n"
              "main : FIELD EOF ;\n"
              "FOO : 'x' -> mode(M) ;\n"
              "mode M;\n"
              "BAR : 'y' -> type(FIELD) ;\n")
        text, report = convert_g4(g4)
        self.assertEqual(report["placeholders"], 0)
        self.assertEqual(text.count("  FIELD = "), 1)
        self.assertNotIn("never-match placeholders", text)
        self.assertIn('  FIELD = switch __antlr_mode { "M" -> FIELD__m1 }',
                      text)


class GreedyLoopNormalFormTest(unittest.TestCase):
    """round 13: `(Y R)* Y` / `(Y R)+ Y` -> `Y (R Y)*` / `Y (R Y)+` when
    Y is non-nullable and the repetition body is a sequence starting with
    the very expression that follows the repetition (asm8080
    `prog : EOL* ((line EOL+)* line EOL*)? EOF`).  ANTLR's adaptive loop
    refuses an iteration that leaves no viable continuation, while PEG's
    repetition is possessive and consumes the last Y plus its R, then
    fails on the required Y at end of input."""

    def _grammar(self, rep="*", line_rule="line : ID ;"):
        return ("grammar T;\n"
                "prog : (line EOL+)" + rep + " line EOF ;\n"
                + line_rule + "\n"
                "ID : [a-z]+ ;\n"
                "EOL : '\\n' ;\n"
                "WS : [ ]+ -> skip ;\n")

    def test_greedy_star_reanchors_the_following_element(self):
        text, report = convert_g4(self._grammar("*"))
        self.assertEqual(report["greedy_loop_normal_form"], 1)
        line = rule_line(text, "prog")
        # `line` is matched first, then the loop consumes `EOL+ line`
        self.assertIn("[ trivia ] line * ( (", line)
        self.assertIn("1* ( ( [ trivia ] EOL ) ) [ trivia ] line ) )", line)
        # the pre-rewrite `(line EOL+)* line` shape is gone
        self.assertNotIn(
            "* ( ( [ trivia ] line [ trivia ] 1* ( ( [ trivia ] EOL ) ) ) )"
            " [ trivia ] line", line)

    def test_greedy_plus_reanchors_the_following_element(self):
        text, report = convert_g4(self._grammar("+"))
        self.assertEqual(report["greedy_loop_normal_form"], 1)
        self.assertIn("[ trivia ] line 1* ( (", rule_line(text, "prog"))

    def test_nullable_follower_is_not_rewritten(self):
        # `line` is nullable (`ID?`): `Y (R Y)*` is not equivalent when
        # Y can match empty, so the loop is left alone
        text, report = convert_g4(self._grammar("*", "line : ID? ;"))
        self.assertEqual(report["greedy_loop_normal_form"], 0)
        self.assertIn("[ trivia ] line [ trivia ] 1* ( ( ( [ trivia ] EOL ) ~ ) )",
                      rule_line(text, "prog"))


class GuardDistributionTest(unittest.TestCase):
    """round 13: the caller-context guard distributes over a nested
    alternation branch (an optional-backtracking expansion
    `( X rest / rest )`), so the first sub-branch's failed guard can fall
    through to the next sub-branch (asm8080 `line : lbl? (...)`,
    token-layer emission where no trivia wraps the branch)."""

    def _grammar(self):
        return ("grammar T;\n"
                "main : s ';' ;\n"
                "s : 'y' 'a' | ( 'y' 'b' | 'y' 'c' ) ;\n"
                "WS : [ ]+ -> skip ;\n")

    def test_guard_distributes_over_an_alternation_branch(self):
        text, report = convert_g4(self._grammar(), token_layer=True)
        self.assertEqual(
            report["caller_lookahead"]["distributed_branches"], 1)
        guard = "!( !( ( %x3B / EOF ) ) )"
        self.assertEqual(
            rule_line(text, "s"),
            "  s = ( keyword_y keyword_a ) %s / "
            "( ( keyword_y keyword_b ) %s / ( keyword_y keyword_c ) %s ) / "
            "keyword_y keyword_a / "
            "( keyword_y keyword_b / keyword_y keyword_c )"
            % (guard, guard, guard))

    def test_trivia_wrapped_branch_is_guarded_once(self):
        # with trivia injected the branch is `[ trivia ] ( X / Y )`, not a
        # bare alternation: the single outer guard stays
        _text, report = convert_g4(self._grammar())
        self.assertEqual(
            report["caller_lookahead"]["distributed_branches"], 0)
