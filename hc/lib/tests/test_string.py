from __future__ import annotations

from unittest import TestCase

from hc.lib.string import match_keywords, replace

class StringTestCase(TestCase):
    def test_it_works(self) -> None:
        result = replace("$A is $B", {"$A": "aaa", "$B": "bbb"})
        self.assertEqual(result, "aaa is bbb")

    def test_it_ignores_placeholders_in_values(self) -> None:
        result = replace("$A is $B", {"$A": "$B", "$B": "$A"})
        self.assertEqual(result, "$B is $A")

    def test_it_ignores_overlapping_placeholders(self) -> None:
        result = replace("$$AB", {"$A": "", "$B": "text"})
        self.assertEqual(result, "$B")

    def test_it_preserves_non_placeholder_dollar_signs(self) -> None:
        result = replace("$3.50", {"$A": "text"})
        self.assertEqual(result, "$3.50")

class MatchKeywordsTestCase(TestCase):
    def test_normal_text_matches_keyword(self) -> None:
        self.assertTrue(match_keywords("ERROR: connection timeout", "ERROR"))

    def test_angle_bracket_body_matches_keyword(self) -> None:
        self.assertTrue(
            match_keywords("<log>ERROR: failed</log>", "ERROR")
        )

    def test_markup_body_matches_keyword(self) -> None:
        self.assertTrue(
            match_keywords('<log level="ERROR">failed</log>', "ERROR")
        )

    def test_multiple_keywords_with_markup_body(self) -> None:
        self.assertTrue(
            match_keywords("<log>WARN: something</log>", "ERROR,WARN")
        )

    def test_keyword_not_in_body(self) -> None:
        self.assertFalse(
            match_keywords("<log>INFO: all good</log>", "ERROR")
        )

    def test_exact_keyword_with_angle_brackets(self) -> None:
        self.assertTrue(
            match_keywords("<log>ERROR</log>", "<log>")
        )

    def test_empty_keyword_does_not_match(self) -> None:
        self.assertFalse(
            match_keywords("<log>ERROR</log>", "")
        )

    def test_comma_only_keyword_does_not_match(self) -> None:
        self.assertFalse(
            match_keywords("<log>ERROR</log>", ",")
        )
