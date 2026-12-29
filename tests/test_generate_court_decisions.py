"""Tests for ``scripts/generate_court_decisions.py``.

Covers the regression fixes called out in issue #176:

1. ``riigikohus_link`` URL must be encoded so case numbers
   containing ``#``, ``/``, or whitespace cannot break the URL.
2. ``classify_case`` must accept leading whitespace / BOM and use
   a digit-anchored regex rather than ``case_nr[0]``.
3. ``parse_html_table`` must validate the column count and skip
   misaligned rows (preventing summaries from absorbing trailing
   columns).
4. ``detect_referenced_laws`` must canonicalise variants
   (``Kars`` → ``KarS``) and anchor on word boundaries so
   ``\\w+seaduse?`` cannot cross a word boundary greedily.
5. ``decision_to_node`` must produce stable IRIs across runs and
   skip rows missing ``object_id`` rather than collide.

And the full-decision-text ingestion added for issue #135:

6. ``extract_decision_text`` strips both the modern ``WordSection1``
   and the legacy bare-``<P>`` detail-page layouts to plain text, and
   rejects the search-form fallback page.
7. ``fetch_decision_text`` serves a fresh cache entry without any HTTP
   call, and writes the cache on a miss.
8. ``--fetch-full-text --full-text-limit N`` adds a plain-string
   ``estleg:legalText`` to exactly the first N decision nodes; without
   the flag no node is touched.
"""

from __future__ import annotations

import json
import logging
import urllib.parse
from pathlib import Path

import pytest

from estleg import estleg_common as ec
from estleg import generate_court_decisions as gcd

# Issue #683 fixture: a *generated* checksum-valid personal ID code (century
# digit 3, birth date 1990-01-01, serial 000). Never hardcode a real one — a
# test fixture is a published file too.
_SYNTHETIC_BODY = "3900101000"
SYNTHETIC_ISIKUKOOD = _SYNTHETIC_BODY + str(ec.isikukood_check_digit(_SYNTHETIC_BODY))

# ---------------------------------------------------------------------------
# classify_case
# ---------------------------------------------------------------------------

class TestClassifyCase:
    def test_criminal_case(self) -> None:
        type_id, _, _ = gcd.classify_case("1-21-1234")
        assert type_id == "Criminal"

    def test_civil_case(self) -> None:
        type_id, _, _ = gcd.classify_case("2-22-5678")
        assert type_id == "Civil"

    def test_administrative_case(self) -> None:
        type_id, _, _ = gcd.classify_case("3-21-2176/52")
        assert type_id == "Administrative"

    def test_misdemeanor_case(self) -> None:
        type_id, _, _ = gcd.classify_case("4-21-001")
        assert type_id == "Misdemeanor"

    def test_constitutional_review_case(self) -> None:
        type_id, _, _ = gcd.classify_case("5-21-1")
        assert type_id == "ConstitutionalReview"

    def test_leading_whitespace_does_not_corrupt_classification(self) -> None:
        """Pre-fix bug: ``case_nr[0]`` reads ``" "`` for whitespace-led
        inputs and falls through to ``Other``."""
        type_id, _, _ = gcd.classify_case("   3-21-001")
        assert type_id == "Administrative"

    def test_bom_prefix_does_not_corrupt_classification(self) -> None:
        type_id, _, _ = gcd.classify_case("﻿3-21-001")
        assert type_id == "Administrative"

    def test_empty_input_returns_other_and_logs_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=gcd.logger.name):
            type_id, _, _ = gcd.classify_case("")
        assert type_id == "Other"
        assert any("empty case_nr" in r.message for r in caplog.records)

    def test_no_leading_digit_returns_other_and_logs_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=gcd.logger.name):
            type_id, _, _ = gcd.classify_case("XYZ-not-a-case")
        assert type_id == "Other"
        assert any("no leading digit" in r.message for r in caplog.records)

    # --- #342: old-format ``3-<chamber>-…`` numbers (1996–2017) -------------
    # The leading ``3`` is the Supreme Court, NOT the case type; the type
    # lives in the chamber (2nd) segment. Reading the first digit mis-stamped
    # every legacy decision as ``Administrative``.

    @pytest.mark.parametrize(
        "case_nr,expected",
        [
            ("3-1-1-100-15", "Criminal"),          # chamber 1 → criminal
            ("3-1-3-20-96", "Criminal"),
            ("3-2-1-136-96", "Civil"),             # chamber 2 → civil
            ("3-3-1-5-02", "Administrative"),      # chamber 3 → administrative
            ("3-4-1-27-15", "ConstitutionalReview"),  # chamber 4 → const. review
        ],
    )
    def test_old_format_classified_by_chamber_digit(
        self, case_nr: str, expected: str
    ) -> None:
        """Old format derives the type from the 2nd segment, not the first."""
        type_id, _, _ = gcd.classify_case(case_nr)
        assert type_id == expected, case_nr

    def test_old_format_chamber_overrides_first_digit_administrative(self) -> None:
        """Regression: ``3-1-1-100-15`` (criminal) and ``3-4-1-27-15``
        (constitutional) must NOT collapse to ``Administrative`` just
        because the court digit is ``3`` (issue #342)."""
        assert gcd.classify_case("3-1-1-100-15")[0] == "Criminal"
        assert gcd.classify_case("3-4-1-27-15")[0] == "ConstitutionalReview"
        # Only a genuine ``3-3-*`` is administrative.
        assert gcd.classify_case("3-3-1-5-02")[0] == "Administrative"

    @pytest.mark.parametrize(
        "case_nr,expected",
        [
            ("1-17-1234", "Criminal"),       # 2018+ first-digit path
            ("3-21-2176/52", "Administrative"),  # first digit 3 → administrative
            ("2-22-5678", "Civil"),
            ("5-21-1", "ConstitutionalReview"),
            ("4-21-001", "Misdemeanor"),
        ],
    )
    def test_new_format_keeps_first_digit_path(
        self, case_nr: str, expected: str
    ) -> None:
        """Modern (2018+) numbers carry the type in the first digit; the
        two-digit second segment is the filing year, not a chamber, so the
        old-format branch must NOT intercept them."""
        type_id, _, _ = gcd.classify_case(case_nr)
        assert type_id == expected, case_nr

    def test_old_format_unknown_chamber_falls_through_to_first_digit(
        self,
    ) -> None:
        """An out-of-range chamber digit (no chamber 9) is a data anomaly;
        it falls through to the first-digit path rather than being dropped."""
        # First digit is ``3`` → Administrative via the fallback path.
        assert gcd.classify_case("3-9-1-1-99")[0] == "Administrative"


# ---------------------------------------------------------------------------
# _decision_year_key (issue #341 — per_year_type_counts year derivation)
# ---------------------------------------------------------------------------

class TestDecisionYearKey:
    @pytest.mark.parametrize(
        "case_nr,expected",
        [
            ("3-21-2176/52", "2021"),  # modern: 2nd segment yy=21 → 2021
            ("1-17-9999", "2017"),     # modern: yy=17 → 2017
            ("5-25-80/23", "2025"),
        ],
    )
    def test_modern_case_number_uses_second_segment_year(
        self, case_nr: str, expected: str
    ) -> None:
        assert gcd._decision_year_key({"case_nr": case_nr, "date": ""}) == expected

    def test_old_format_does_not_misread_third_segment_as_year(self) -> None:
        """Pre-fix bug: unanchored ``\\d-(\\d{2})-`` matched the THIRD segment
        of ``3-2-2-15-96`` (``15`` → bogus 2015). The anchored regex must not
        match old-format numbers at all — it falls back to the ``date`` field.
        """
        dec = {"case_nr": "3-2-2-15-96", "date": "05.05.1996"}
        assert gcd._decision_year_key(dec) == "1996"

    @pytest.mark.parametrize(
        "case_nr,date,expected",
        [
            ("3-2-1-136-96", "10.10.1996", "1996"),  # old format → date year
            ("3-1-1-100-15", "03.03.2015", "2015"),
            ("not-a-case-number", "07.07.2009", "2009"),  # unparseable cn
        ],
    )
    def test_falls_back_to_validated_date_year(
        self, case_nr: str, date: str, expected: str
    ) -> None:
        """When the case number is not modern-format, the year comes from the
        validated ``DD.MM.YYYY`` ``date`` field's 4-digit calendar year — never
        a blind ``2000+yy`` guess."""
        assert gcd._decision_year_key({"case_nr": case_nr, "date": date}) == expected

    def test_no_blind_2000_plus_yy_for_pre_2001_decisions(self) -> None:
        """A 1996 decision must land in the 1996 bucket, not 2015/2096."""
        dec = {"case_nr": "3-2-2-15-96", "date": "05.05.1996"}
        year = gcd._decision_year_key(dec)
        assert year == "1996"
        assert year != "2015"  # the specific pre-fix corruption

    @pytest.mark.parametrize(
        "dec",
        [
            {"case_nr": "garbage", "date": "bad-date"},
            {"case_nr": "", "date": ""},
            {},
        ],
    )
    def test_unknown_when_neither_source_yields_a_year(self, dec: dict) -> None:
        assert gcd._decision_year_key(dec) == "unknown"


# ---------------------------------------------------------------------------
# detect_referenced_laws
# ---------------------------------------------------------------------------

class TestDetectReferencedLaws:
    def test_known_abbrev_canonicalises_case(self) -> None:
        """``KARS``/``Kars``/``KarS`` MUST collapse to canonical ``KarS``."""
        refs = gcd.detect_referenced_laws("Kars § 113 lg 1 ja KARS § 114 ja KarS § 115")
        assert refs.count("KarS") == 1, refs
        assert "KarS" in refs

    def test_multiple_abbreviations_preserve_first_occurrence_order(self) -> None:
        refs = gcd.detect_referenced_laws("VÕS § 100 ja KarS § 113 lg 1")
        assert refs == ["VÕS", "KarS"]

    def test_genitive_law_form_resolves_to_canonical_abbreviation(self) -> None:
        """#596: a genitive law name resolves to its canonical abbreviation
        instead of being emitted as a raw genitive dead-token. Both the
        capitalised and lowercase genitive collapse to the same canonical."""
        refs = gcd.detect_referenced_laws(
            "Liiklusseaduse § 227 lg 2 ja liiklusseaduse § 228"
        )
        # Both genitive forms resolve to the single canonical abbreviation LS —
        # no raw "...seaduse" genitive dead-token survives (#596).
        assert "LS" in refs
        assert not any(r.endswith("seaduse") for r in refs)

    def test_word_boundary_anchor_does_not_match_inside_other_words(
        self,
    ) -> None:
        """Anchored regex must not match ``KarS`` inside ``WIKARS_FOO``."""
        refs = gcd.detect_referenced_laws("WIKARSFOO 123")
        assert "KarS" not in refs

    def test_empty_summary_returns_empty(self) -> None:
        assert gcd.detect_referenced_laws("") == []
        assert gcd.detect_referenced_laws(None or "") == []

    # --- #606: abbreviations sourced from the shared KNOWN_ABBREVIATIONS -----
    # The local 15-entry table had drifted from the resolver's authoritative
    # ``KNOWN_ABBREVIATIONS``; sourcing the abbreviations from the shared dict
    # restores the references the court extractor used to under-detect
    # (notably the EhS/EhSE split).

    def test_abbrev_only_in_shared_table_is_now_detected(self) -> None:
        """``EhSE`` lives in the shared ``KNOWN_ABBREVIATIONS`` but was absent
        from the old hand-maintained 15-entry local copy, so the court
        extractor used to miss it entirely (#606)."""
        assert "EhSE" in gcd.KNOWN_ABBREVIATIONS  # sourced from the shared table
        refs = gcd.detect_referenced_laws("Vaidlus puudutab EhSE § 5 lg 2 kohaldamist")
        assert refs == ["EhSE"]

    def test_ehs_ehse_longest_first_disambiguation(self) -> None:
        """The alternation is ordered longest-first so ``EhSE`` wins over its
        prefix ``EhS`` — ``EhSE § 3`` must resolve to ``EhSE``, not ``EhS``."""
        assert gcd.detect_referenced_laws("EhSE § 3") == ["EhSE"]
        # …and the shorter prefix still resolves to itself when it stands alone.
        assert gcd.detect_referenced_laws("EhS § 7") == ["EhS"]

    def test_classic_abbrev_still_resolves_after_table_swap(self) -> None:
        """Regression guard: a long-known abbreviation present in BOTH the old
        local copy and the shared table keeps resolving after the swap."""
        assert gcd.detect_referenced_laws("KarS § 199") == ["KarS"]


# ---------------------------------------------------------------------------
# parse_html_table
# ---------------------------------------------------------------------------

class TestParseHtmlTable:
    def test_valid_row_extracted(self) -> None:
        html = """
        <table class="search-result"><tr>
            <td>26.02.2026</td>
            <td><a href="/lahendid/?asjaNr=3-21-2176/52">3-21-2176/52</a></td>
            <td>Kohtuotsus | Keskkonnaameti kassatsioonkaebus</td>
            <td>4567890</td>
        </tr></table>
        """
        rows = gcd.parse_html_table(html)
        assert len(rows) == 1
        row = rows[0]
        assert row["case_nr"] == "3-21-2176/52"
        assert row["date"] == "26.02.2026"
        assert row["decision_type"] == "Kohtuotsus"
        assert row["summary"] == "Keskkonnaameti kassatsioonkaebus"
        assert row["object_id"] == "4567890"
        # CodeQL py/incomplete-url-substring-sanitization: a prefix match on
        # a URL is satisfied by e.g. https://rikos.rik.ee.evil.test, so assert
        # on the parsed host and scheme instead of the raw string.
        parsed = urllib.parse.urlsplit(row["link"])
        assert parsed.scheme == "https"
        assert parsed.netloc == "rikos.rik.ee"

    def test_row_with_wrong_column_count_is_skipped(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Pre-fix bug: a row with 5 columns silently produced a row whose
        summary absorbed extra cells."""
        html = """
        <table><tr>
            <td>26.02.2026</td>
            <td>3-21-2176/52</td>
            <td>Kohtuotsus | Summary</td>
            <td>4567890</td>
            <td>EXTRA</td>
        </tr></table>
        """
        with caplog.at_level(logging.WARNING, logger=gcd.logger.name):
            rows = gcd.parse_html_table(html)
        assert rows == []
        assert any("expected 4" in r.message for r in caplog.records)

    def test_row_missing_required_fields_is_skipped(self) -> None:
        html = """
        <table><tr>
            <td></td>
            <td>3-21-2176/52</td>
            <td>desc</td>
            <td>id</td>
        </tr></table>
        """
        rows = gcd.parse_html_table(html)
        assert rows == []

    def test_multiple_rows_parsed(self) -> None:
        html = """
        <table class="search-result">
        <tr>
            <td>01.01.2025</td><td>1-25-1</td><td>Kohtuotsus | A</td><td>10</td>
        </tr>
        <tr>
            <td>02.01.2025</td><td>2-25-2</td><td>Kohtuotsus | B</td><td>20</td>
        </tr>
        </table>
        """
        rows = gcd.parse_html_table(html)
        assert len(rows) == 2
        assert rows[0]["case_nr"] == "1-25-1"
        assert rows[1]["case_nr"] == "2-25-2"

    def test_link_normalised_to_absolute_url(self) -> None:
        html = """
        <table><tr>
            <td>01.01.2025</td>
            <td><a href="/lahendid/abc">1-25-1</a></td>
            <td>Kohtuotsus | A</td>
            <td>10</td>
        </tr></table>
        """
        rows = gcd.parse_html_table(html)
        assert rows[0]["link"] == "https://rikos.rik.ee/lahendid/abc"

    @pytest.mark.skipif(
        not gcd._BS4_AVAILABLE, reason="bs4 unavailable — cannot compare paths"
    )
    def test_bs4_and_regex_paths_agree_on_inline_tags_and_single_quoted_href(
        self,
    ) -> None:
        """#272: the bs4 and regex parsers must agree on ``case_nr`` and
        ``link``. Pre-fix, an inline tag inside the case-number cell made bs4
        emit ``3 -1-1`` (space-joined) while the regex emitted ``3-1-1``, and a
        single-quoted ``href='...'`` was extracted by bs4 but dropped by the
        regex (it matched only double quotes) — a silent IRI/link divergence
        whenever bs4 was absent.
        """
        html = """
        <table class="search-result"><tr>
            <td>01.01.2025</td>
            <td><a href='/lahendid/abc'>3<wbr>-1-1<sup>1</sup></a></td>
            <td>Kohtuotsus | A</td>
            <td>1 0</td>
        </tr></table>
        """
        bs4_rows = gcd._parse_with_bs4(html)
        regex_rows = gcd._parse_with_regex(html)

        assert len(bs4_rows) == 1
        assert len(regex_rows) == 1
        # The two paths must yield byte-identical case_nr, link, and object_id.
        assert bs4_rows[0]["case_nr"] == regex_rows[0]["case_nr"]
        assert bs4_rows[0]["link"] == regex_rows[0]["link"]
        assert bs4_rows[0]["object_id"] == regex_rows[0]["object_id"]
        # And both must have actually parsed the single-quoted href (not "").
        assert regex_rows[0]["link"] == "https://rikos.rik.ee/lahendid/abc"
        # Inline tags are joined with a single space (matching bs4's
        # get_text(" ")) and runs of whitespace are collapsed — never doubled.
        assert regex_rows[0]["case_nr"] == "3 -1-1 1"
        assert regex_rows[0]["object_id"] == "1 0"


def test_regex_fallback_does_not_backtrack_on_unclosed_tr() -> None:
    """#356: unclosed ``<tr>`` must not explode the fallback parser."""
    html = "<table><tr><td>a</td><td>b</td></tr>" + ("<tr" * 4000)
    inner = gcd._iter_tag_inner(html, "tr")
    assert inner == ["<td>a</td><td>b</td>"]


# ---------------------------------------------------------------------------
# decision_to_node
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_decision() -> dict:
    return {
        "case_nr": "3-21-2176/52",
        "object_id": "4567890",
        "date": "26.02.2026",
        "decision_type": "Kohtuotsus",
        "summary": "KarS § 113 ja Kars § 114 viidatakse otsuses",
        "link": "https://rikos.rik.ee/lahend/12345",
    }


class TestDecisionToNode:
    def test_basic_node_fields(self, sample_decision: dict) -> None:
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        assert node["@id"].startswith("estleg:RK_")
        assert node["estleg:caseNumber"] == "3-21-2176/52"
        assert node["estleg:caseType"]["@id"] == "estleg:CaseType_Administrative"
        assert node["estleg:decisionType"]["@id"] == (
            "estleg:DecisionType_Judgment"
        )
        assert node["estleg:decisionDate"]["@value"] == "2026-02-26"
        assert node["estleg:rikObjectId"] == "4567890"

    def test_iri_is_the_frozen_short_form(self, sample_decision: dict) -> None:
        """#697: the frozen scheme is ``estleg:RK_<sanitize(caseNumber)>``."""
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        assert node["@id"] == "estleg:RK_3_21_2176_52"
        assert node["@id"] == gcd.rk_short_iri(sample_decision["case_nr"])

    def test_url_is_properly_encoded_for_special_chars(self) -> None:
        """Pre-fix bug: f-string concatenation left ``#`` unencoded."""
        dec = {
            "case_nr": "3-21#2176/52",
            "object_id": "abc",
            "summary": "",
            "date": "",
            "decision_type": "",
            "link": "https://rikos.rik.ee/x",
        }
        node = gcd.decision_to_node(dec, 2026, set())
        assert node is not None
        url = node["estleg:decisionLink"]["@value"]
        # The '#' MUST be encoded as %23 (or otherwise escaped) so the
        # downstream URL parser sees one query string, not a fragment.
        assert "#" not in url.split("?", 1)[1], (
            f"unencoded # in URL query: {url}"
        )
        # And the case number must round-trip back via standard parsing.
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        assert params["asjaNr"] == ["3-21#2176/52"]

    def test_url_encodes_whitespace(self) -> None:
        dec = {
            "case_nr": "3 21 2176",
            "object_id": "abc",
            "summary": "",
            "date": "",
            "decision_type": "",
            "link": "https://rikos.rik.ee/x",
        }
        node = gcd.decision_to_node(dec, 2026, set())
        assert node is not None
        url = node["estleg:decisionLink"]["@value"]
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        assert params["asjaNr"] == ["3 21 2176"]

    def test_missing_object_id_returns_none(
        self, sample_decision: dict, caplog: pytest.LogCaptureFixture
    ) -> None:
        sample_decision["object_id"] = ""
        with caplog.at_level(logging.WARNING, logger=gcd.logger.name):
            node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is None
        assert any("object_id" in r.message for r in caplog.records)

    def test_empty_case_nr_returns_none(self) -> None:
        dec = {"case_nr": "", "object_id": "abc"}
        assert gcd.decision_to_node(dec, 2026, set()) is None

    def test_duplicate_id_returns_none(self, sample_decision: dict) -> None:
        seen: set[str] = set()
        first = gcd.decision_to_node(sample_decision, 2026, seen)
        assert first is not None
        # Same input twice — second call must skip without colliding.
        second = gcd.decision_to_node(sample_decision, 2026, seen)
        assert second is None

    def test_two_decisions_same_case_nr_different_object_id_get_distinct_ids(
        self,
    ) -> None:
        """Pre-fix bug: collision-resolution flipped IDs across runs.
        #697: with a planned :class:`RkIriScheme` two decisions sharing
        ``case_nr`` but with distinct ``object_id`` get distinct IRIs
        regardless of input order — the lowest oid holds the short form,
        the other gets ``<short>_<oid>``.
        """
        dec_a = {
            "case_nr": "3-21-2176/52",
            "object_id": "ALPHA",
            "summary": "",
            "date": "",
            "decision_type": "",
            "link": "",
        }
        dec_b = {
            "case_nr": "3-21-2176/52",
            "object_id": "BRAVO",
            "summary": "",
            "date": "",
            "decision_type": "",
            "link": "",
        }
        fwd = gcd.RkIriScheme()
        fwd.plan([dec_a, dec_b])
        seen_forward: set[str] = set()
        a_first = gcd.decision_to_node(dec_a, 2026, seen_forward, iri_scheme=fwd)["@id"]
        b_first = gcd.decision_to_node(dec_b, 2026, seen_forward, iri_scheme=fwd)["@id"]
        # And in reverse order — IDs must be identical to the forward run.
        rev = gcd.RkIriScheme()
        rev.plan([dec_b, dec_a])
        seen_reverse: set[str] = set()
        b_second = gcd.decision_to_node(dec_b, 2026, seen_reverse, iri_scheme=rev)["@id"]
        a_second = gcd.decision_to_node(dec_a, 2026, seen_reverse, iri_scheme=rev)["@id"]
        assert a_first == a_second, (
            "IRI for dec_a flipped between runs — not deterministic"
        )
        assert b_first == b_second, (
            "IRI for dec_b flipped between runs — not deterministic"
        )
        assert a_first != b_first
        assert a_first == "estleg:RK_3_21_2176_52"
        assert b_first == "estleg:RK_3_21_2176_52_BRAVO"
        assert fwd.new_collisions == [
            {
                "caseNumber": "3-21-2176/52",
                "rikObjectId": "BRAVO",
                "iri": "estleg:RK_3_21_2176_52_BRAVO",
                "shortFormHolder": "ALPHA",
            }
        ]

    def test_without_scheme_second_document_gets_collision_iri(self) -> None:
        """Stateless fallback: first row holds the short IRI, the next oid gets ``_<oid>``."""
        base = {"summary": "", "date": "", "decision_type": "", "link": ""}
        seen: set[str] = set()
        first = gcd.decision_to_node({**base, "case_nr": "3-1-1/1", "object_id": "1"}, 2026, seen)
        second = gcd.decision_to_node({**base, "case_nr": "3-1-1/1", "object_id": "2"}, 2026, seen)
        again = gcd.decision_to_node({**base, "case_nr": "3-1-1/1", "object_id": "1"}, 2026, seen)
        assert first is not None and first["@id"] == "estleg:RK_3_1_1_1"
        assert second is not None and second["@id"] == "estleg:RK_3_1_1_1_2"
        assert again is None

    # --- #683: personal ID code screening at the estleg:summary write site --

    def test_summary_isikukood_is_masked_and_stamped(
        self, sample_decision: dict
    ) -> None:
        sample_decision["summary"] = (
            f"Hageja U. V (isikukood {SYNTHETIC_ISIKUKOOD}) kaebus."
        )
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        summary = node["estleg:summary"]
        # #697: plain-string literal, as on every committed Riigikohus node.
        assert isinstance(summary, str)
        assert SYNTHETIC_ISIKUKOOD not in summary
        assert ec.PERSONAL_CODE_PLACEHOLDER in summary
        assert node["estleg:personalDataScreened"] is True
        assert node["estleg:personalDataMaskedCount"] == 1

    def test_screening_runs_before_the_800_char_truncation(
        self, sample_decision: dict
    ) -> None:
        """Truncating first could cut a code in half and leave stray digits."""
        sample_decision["summary"] = (
            "a" * 795 + f" isikukood {SYNTHETIC_ISIKUKOOD} lõpp."
        )
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        assert node["estleg:personalDataMaskedCount"] == 1
        assert SYNTHETIC_ISIKUKOOD[:6] not in node["estleg:summary"]

    def test_clean_summary_is_stamped_with_zero(
        self, sample_decision: dict
    ) -> None:
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        assert node["estleg:personalDataScreened"] is True
        assert node["estleg:personalDataMaskedCount"] == 0

    def test_node_without_summary_is_still_stamped(self) -> None:
        dec = {
            "case_nr": "3-21-1/2",
            "object_id": "abc",
            "summary": "",
            "date": "",
            "decision_type": "",
            "link": "",
        }
        node = gcd.decision_to_node(dec, 2026, set())
        assert node is not None
        assert "estleg:summary" not in node
        assert node["estleg:personalDataScreened"] is True
        assert node["estleg:personalDataMaskedCount"] == 0

    def test_referenced_laws_canonicalised(self, sample_decision: dict) -> None:
        node = gcd.decision_to_node(sample_decision, 2026, set())
        assert node is not None
        refs = node.get("estleg:referencedLaw")
        assert refs is not None
        # KarS appears once in canonical form, not twice as 'KarS' + 'Kars'.
        assert refs.count("KarS") == 1

    # --- #392: true-duplicate decision dedup (same case+date+type) ----------

    def test_duplicate_case_date_type_distinct_object_id_is_skipped(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The rikos API returns the same real document under several
        object_ids; with a ``seen_keys`` set, the second row (matching
        case_nr/date/decision_type) is dropped so one document is not
        emitted as two nodes (issue #392)."""
        dec_a = {
            "case_nr": "3-1-3-20-96",
            "date": "10.10.1996",
            "decision_type": "Kohtuotsus",
            "object_id": "206088025",
            "summary": "",
            "link": "",
        }
        dec_b = {**dec_a, "object_id": "999999999"}  # same doc, different id
        seen_ids: set[str] = set()
        seen_keys: set[tuple[str, str, str]] = set()
        first = gcd.decision_to_node(dec_a, 1996, seen_ids, seen_keys)
        assert first is not None
        with caplog.at_level(logging.WARNING, logger=gcd.logger.name):
            dup = gcd.decision_to_node(dec_b, 1996, seen_ids, seen_keys)
        assert dup is None
        assert any(
            "duplicate decision" in r.message for r in caplog.records
        )

    def test_distinct_decisions_same_case_nr_not_deduped(self) -> None:
        """Two genuinely different decisions on the same case (different
        dates) must BOTH be emitted — the dedup key includes the date."""
        dec_a = {
            "case_nr": "3-1-3-20-96",
            "date": "10.10.1996",
            "decision_type": "Kohtuotsus",
            "object_id": "111",
            "summary": "",
            "link": "",
        }
        dec_b = {**dec_a, "date": "11.11.1996", "object_id": "222"}
        seen_ids: set[str] = set()
        seen_keys: set[tuple[str, str, str]] = set()
        a = gcd.decision_to_node(dec_a, 1996, seen_ids, seen_keys)
        b = gcd.decision_to_node(dec_b, 1996, seen_ids, seen_keys)
        assert a is not None and b is not None
        assert a["@id"] != b["@id"]

    def test_distinct_decision_type_same_case_and_date_not_deduped(self) -> None:
        """Same case + date but a different decision_type (e.g. a judgment
        and a separate ruling) are distinct documents — keep both."""
        dec_a = {
            "case_nr": "3-1-3-20-96",
            "date": "10.10.1996",
            "decision_type": "Kohtuotsus",
            "object_id": "111",
            "summary": "",
            "link": "",
        }
        dec_b = {**dec_a, "decision_type": "Kohtumäärus", "object_id": "222"}
        seen_ids: set[str] = set()
        seen_keys: set[tuple[str, str, str]] = set()
        a = gcd.decision_to_node(dec_a, 1996, seen_ids, seen_keys)
        b = gcd.decision_to_node(dec_b, 1996, seen_ids, seen_keys)
        assert a is not None and b is not None
        assert a["@id"] != b["@id"]

    def test_content_dedup_disabled_without_seen_keys(self) -> None:
        """Backward compat: when ``seen_keys`` is omitted (None), the legacy
        per-``@id`` behaviour stands — distinct object_ids yield two nodes."""
        dec_a = {
            "case_nr": "3-1-3-20-96",
            "date": "10.10.1996",
            "decision_type": "Kohtuotsus",
            "object_id": "111",
            "summary": "",
            "link": "",
        }
        dec_b = {**dec_a, "object_id": "222"}
        seen_ids: set[str] = set()
        a = gcd.decision_to_node(dec_a, 1996, seen_ids)
        b = gcd.decision_to_node(dec_b, 1996, seen_ids)
        assert a is not None and b is not None
        assert a["@id"] != b["@id"]

    def test_dedup_key_strips_incidental_whitespace(self) -> None:
        """A genuine duplicate must collapse even if one row carries stray
        surrounding whitespace in case_nr/date/decision_type."""
        dec_a = {
            "case_nr": "3-1-3-20-96",
            "date": "10.10.1996",
            "decision_type": "Kohtuotsus",
            "object_id": "111",
            "summary": "",
            "link": "",
        }
        dec_b = {
            "case_nr": " 3-1-3-20-96 ",
            "date": " 10.10.1996 ",
            "decision_type": " Kohtuotsus ",
            "object_id": "222",
            "summary": "",
            "link": "",
        }
        seen_ids: set[str] = set()
        seen_keys: set[tuple[str, str, str]] = set()
        a = gcd.decision_to_node(dec_a, 1996, seen_ids, seen_keys)
        b = gcd.decision_to_node(dec_b, 1996, seen_ids, seen_keys)
        assert a is not None
        assert b is None  # whitespace-only difference → same document


# ---------------------------------------------------------------------------
# extract_decision_text (issue #135)
# ---------------------------------------------------------------------------

# Modern RIK detail page: text wrapped in <div class=WordSection1>, with
# the LahendiDokument meta marker and the data-faili-objekt-id attribute.
_MODERN_DETAIL_HTML = """<!DOCTYPE HTML>
<html><head>
<meta name="description" content="LahendiDokument">
<title>5-25-80/23</title></head>
<body><div id="print_nupp"><a href="#"><img src="x.gif" alt="print"></a></div>
<div id="custom-data-container" data-faili-objekt-id="445816132"
     data-toimingu-nr="abc" data-on-lahend-annoteeritud="True"></div><br/>
<div class=WordSection1>
<p align=center><b>RIIGIKOHUS<br>PÕHISEADUSLIKKUSE JÄRELEVALVE KOLLEEGIUM</b></p>
<p align=center><b>KOHTUOTSUS<br></b>Eesti Vabariigi nimel</p>
<p>RIIGIKOHUS OTSUSTAB&nbsp;1.&nbsp;J&#228;tta veeseadus p&#245;hiseadusevastaseks tunnistamata.</p>
</div></body></html>"""

# Legacy detail page: no WordSection1, bare <P> straight under <body>.
_LEGACY_DETAIL_HTML = """<!DOCTYPE HTML>
<html><head>
<meta name="description" content="LahendiDokument">
<title>3-2-1-136-96</title></head>
<body><div id="print_nupp"><a href="#"><img src="x.gif"></a></div>
<div id="custom-data-container" data-faili-objekt-id="206086349"></div><br/>
<P><a href="x">3-2-1-136-96</a></P>
<B><P ALIGN="CENTER">K O H T U O T S U S</P></B>
<P ALIGN="CENTER">Eesti Vabariigi nimel</P>
<P>Riigikohtu tsiviilkolleegium koosseisus: eesistuja J. Luik vaatas l&#228;bi.</P>
<B><P ALIGN="CENTER">o t s u s t a s:</P></B>
<P>T&#252;histada otsus.</P></BODY></html>"""

# The "no such decision" fallback: RIK serves the search form, not a 404.
_SEARCH_FORM_HTML = """<!DOCTYPE html>
<html><head><title>Lahendi Otsing</title></head>
<body><div id="lahenditeOtsing" class="container body-content">
<form action="/" method="get"><label>Aasta</label>
<input name="aasta" type="text" /></form></div></body></html>"""


class TestExtractDecisionText:
    def test_modern_wordsection_layout_extracted(self) -> None:
        text = gcd.extract_decision_text(_MODERN_DETAIL_HTML)
        assert text is not None
        assert "RIIGIKOHUS OTSUSTAB" in text
        # HTML entities decoded; markup gone; NBSP folded to a space.
        assert "Jätta veeseadus põhiseadusevastaseks tunnistamata" in text
        assert "<" not in text and "&#" not in text
        # The print-button / data-container wrappers contribute no text.
        assert "print" not in text.lower()

    def test_legacy_bare_p_layout_extracted(self) -> None:
        text = gcd.extract_decision_text(_LEGACY_DETAIL_HTML)
        assert text is not None
        assert "K O H T U O T S U S" in text
        assert "Riigikohtu tsiviilkolleegium koosseisus" in text
        assert "Tühistada otsus" in text

    def test_search_form_fallback_returns_none(self) -> None:
        """A bogus asjaNr makes RIK serve the search form — not a decision."""
        assert gcd.extract_decision_text(_SEARCH_FORM_HTML) is None

    def test_empty_input_returns_none(self) -> None:
        assert gcd.extract_decision_text("") is None
        assert gcd.extract_decision_text(None or "") is None

    def test_too_short_decision_text_returns_none(self) -> None:
        tiny = (
            '<html><head><meta name="description" content="LahendiDokument">'
            '</head><body><div data-faili-objekt-id="1"></div><p>X</p></body></html>'
        )
        assert gcd.extract_decision_text(tiny) is None

    def test_mojibake_like_text_returns_none(self) -> None:
        garbled = (
            '<html><head><meta name="description" content="LahendiDokument">'
            '</head><body><div data-faili-objekt-id="1"></div><p>'
            + ("Ã�Â¤�" * 30)
            + "</p></body></html>"
        )
        assert gcd.extract_decision_text(garbled) is None

    def test_realistic_mojibake_markers_return_none(self) -> None:
        garbled = (
            '<html><head><meta name="description" content="LahendiDokument">'
            '</head><body><div data-faili-objekt-id="1"></div><p>'
            + ("PÃµhiseaduse Â§ 12 alusel lahendatud kohtuasja tekst. " * 4)
            + "</p></body></html>"
        )
        assert gcd.extract_decision_text(garbled) is None

    def test_normal_decision_text_quality_ratio_passes(self) -> None:
        text = gcd.extract_decision_text(_MODERN_DETAIL_HTML)
        assert text is not None
        assert gcd.decision_text_quality_ratio(text) >= (
            gcd.MIN_DECISION_TEXT_VALID_CHAR_RATIO
        )


# ---------------------------------------------------------------------------
# fetch_decision_text — caching (issue #135)
# ---------------------------------------------------------------------------

@pytest.fixture
def _isolated_court_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the detail-page cache at a throwaway dir and silence sleeps."""
    cache_dir = tmp_path / "court_decisions"
    monkeypatch.setattr(gcd, "COURT_TEXT_CACHE_DIR", cache_dir)
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)
    return cache_dir


class TestFetchDecisionTextCache:
    def test_legacy_cache_files_are_purged(self, tmp_path: Path) -> None:
        cache_dir = tmp_path / "court_decisions"
        cache_dir.mkdir()
        legacy_plain = cache_dir / "321217652.txt"
        legacy_underscored = cache_dir / "3_21_2176_52.txt"
        current = cache_dir / "321217652_0123456789.txt"
        for path in (legacy_plain, legacy_underscored, current):
            path.write_text("cached", encoding="utf-8")

        assert gcd._migrate_legacy_cache(cache_dir) == 2
        assert not legacy_plain.exists()
        assert not legacy_underscored.exists()
        assert current.exists()

    def test_cache_hit_does_not_call_requests_get(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A fresh cache entry must short-circuit the HTTP request entirely."""
        case_nr = "5-25-80/23"
        _isolated_court_cache.mkdir(parents=True, exist_ok=True)
        cache_path = gcd._court_text_cache_path(case_nr)
        cache_path.write_text("CACHED FULL TEXT OF DECISION 5-25-80", encoding="utf-8")

        def _boom(*_a, **_k):  # pragma: no cover - must not be reached
            raise AssertionError("requests.get must not be called on a cache hit")

        monkeypatch.setattr(gcd.requests, "get", _boom)
        text = gcd.fetch_decision_text(case_nr)
        assert text == "CACHED FULL TEXT OF DECISION 5-25-80"

    def test_cache_hit_sets_session_fetched_false(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        case_nr = "1-25-3086/25"
        _isolated_court_cache.mkdir(parents=True, exist_ok=True)
        gcd._court_text_cache_path(case_nr).write_text("x" * 100, encoding="utf-8")
        monkeypatch.setattr(
            gcd.requests, "get",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no HTTP on cache hit")),
        )
        flag: list[bool] = [True]
        gcd.fetch_decision_text(case_nr, session_fetched=flag)
        assert flag == [False]

    def test_cache_miss_fetches_and_writes_cache(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        case_nr = "2-24-401/36"
        calls: list[str] = []

        class _Resp:
            text = _MODERN_DETAIL_HTML
            status_code = 200

            def raise_for_status(self) -> None:
                return None

        def _fake_get(url, **_kw):
            calls.append(url)
            return _Resp()

        monkeypatch.setattr(gcd.requests, "get", _fake_get)
        flag: list[bool] = [False]
        text = gcd.fetch_decision_text(case_nr, session_fetched=flag)
        assert text is not None and "RIIGIKOHUS OTSUSTAB" in text
        assert flag == [True], "a network fetch must mark session_fetched True"
        assert len(calls) == 1
        # asjaNr must be query-string encoded into the detail URL.
        assert "asjaNr=2-24-401%2F36" in calls[0]
        # And the result must now be cached for the next run.
        cache_path = gcd._court_text_cache_path(case_nr)
        assert cache_path.exists()
        assert "RIIGIKOHUS OTSUSTAB" in cache_path.read_text(encoding="utf-8")

        # Second call: cache hit, no further HTTP.
        monkeypatch.setattr(
            gcd.requests, "get",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must hit cache")),
        )
        assert gcd.fetch_decision_text(case_nr) == text

    def test_cache_filename_preserves_case_number_uniqueness(
        self, _isolated_court_cache: Path
    ) -> None:
        case_numbers = ["5-25-80/23", "52-580/23", "5-25-8/023", "525-8/023"]
        names = {gcd._court_text_cache_path(case_nr).name for case_nr in case_numbers}
        assert len(names) == len(case_numbers)

    def test_search_form_response_not_cached_and_returns_none(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        case_nr = "BOGUS-99-9999/99"

        class _Resp:
            text = _SEARCH_FORM_HTML

            def raise_for_status(self) -> None:
                return None

        monkeypatch.setattr(gcd.requests, "get", lambda *_a, **_k: _Resp())
        assert gcd.fetch_decision_text(case_nr) is None
        cache_path = gcd._court_text_cache_path(case_nr)
        assert not cache_path.exists()

    def test_transient_failure_returns_none(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gcd, "DETAIL_RETRIES", 2)

        def _always_500(*_a, **_k):
            raise RuntimeError("HTTP 500")

        monkeypatch.setattr(gcd.requests, "get", _always_500)
        assert gcd.fetch_decision_text("3-21-2176/52") is None

    def test_empty_case_nr_returns_none_without_http(
        self, _isolated_court_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            gcd.requests, "get",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no HTTP for empty case_nr")),
        )
        assert gcd.fetch_decision_text("") is None
        assert gcd.fetch_decision_text("   ") is None


# ---------------------------------------------------------------------------
# enrich_full_text / --fetch-full-text (issue #135)
# ---------------------------------------------------------------------------

def _write_peep(path: Path, year: int, decisions: list[tuple[str, str]]) -> None:
    """Write a minimal ``riigikohus_<year>_peep.json`` with given decisions.

    ``decisions`` is a list of ``(case_nr, object_id)`` pairs.
    """
    graph: list[dict] = [
        {
            "@id": f"estleg:Riigikohus_{year}_Map",
            "@type": ["owl:Ontology"],
            "rdfs:label": {"@value": f"Riigikohtu lahendid {year}", "@language": "et"},
        }
    ]
    for case_nr, object_id in decisions:
        graph.append(
            {
                "@id": f"estleg:RK_{gcd.sanitize_id(case_nr)}_{gcd.sanitize_id(object_id)}",
                "@type": ["owl:NamedIndividual", "estleg:CourtDecision"],
                "rdfs:label": {"@value": f"RK {case_nr}", "@language": "et"},
                "estleg:caseNumber": case_nr,
                "estleg:caseType": {"@id": "estleg:CaseType_Administrative"},
                "estleg:rikObjectId": object_id,
                "estleg:summary": {"@value": "lühike kokkuvõte", "@language": "et"},
            }
        )
    path.write_text(json.dumps({"@context": gcd.CONTEXT, "@graph": graph}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def _fake_rk_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch ``riigikohus/`` dir with two year files + isolated cache."""
    rk_dir = tmp_path / "riigikohus"
    rk_dir.mkdir()
    monkeypatch.setattr(gcd, "RK_DIR", rk_dir)
    monkeypatch.setattr(gcd, "COURT_TEXT_CACHE_DIR", tmp_path / ".cache" / "court_decisions")
    monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)
    # 2026 (newest, processed first): two decisions; 2025: one decision.
    _write_peep(rk_dir / "riigikohus_2026_peep.json", 2026, [("3-26-1/2", "111"), ("2-26-2/3", "222")])
    _write_peep(rk_dir / "riigikohus_2025_peep.json", 2025, [("1-25-9/9", "999")])
    # An index file so the stats-merge path is exercised too.
    (rk_dir / "RIIGIKOHUS_INDEX.json").write_text(
        json.dumps({"generated": "2026-01-01", "total_decisions": 3}, indent=2) + "\n", encoding="utf-8"
    )
    return rk_dir


def _stub_fetch_ok(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make ``fetch_decision_text`` return deterministic text; track calls."""
    seen: list[str] = []

    def _fake(case_nr, *, object_id="", use_cache=True, session_fetched=None):
        if session_fetched is not None:
            session_fetched[:] = [True]
        seen.append(case_nr)
        return f"FULL TEXT FOR {case_nr} " + "x" * 80

    monkeypatch.setattr(gcd, "fetch_decision_text", _fake)
    return seen


class TestEnrichFullText:
    def test_limit_one_enriches_exactly_first_decision(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = _stub_fetch_ok(monkeypatch)
        stats = gcd.enrich_full_text(limit=1)
        assert stats["fetch_attempted"] == 1
        assert stats["fetch_succeeded"] == 1
        # Only the first decision of the newest year file gets text.
        assert seen == ["3-26-1/2"]

        doc_2026 = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        decs_2026 = [n for n in doc_2026["@graph"] if "estleg:CourtDecision" in n.get("@type", [])]
        with_text = [n for n in decs_2026 if "estleg:legalText" in n]
        assert len(with_text) == 1
        node = with_text[0]
        # Plain string literal — NOT a {"@value": ..., "@language": ...} dict.
        assert isinstance(node["estleg:legalText"], str)
        assert node["estleg:legalText"].startswith("FULL TEXT FOR 3-26-1/2")
        assert node["estleg:caseNumber"] == "3-26-1/2"

        # The other decision in 2026 and the one in 2025 are untouched.
        assert all("estleg:legalText" not in n for n in decs_2026 if n is not node)
        doc_2025 = json.loads((_fake_rk_dir / "riigikohus_2025_peep.json").read_text())
        decs_2025 = [n for n in doc_2025["@graph"] if "estleg:CourtDecision" in n.get("@type", [])]
        assert all("estleg:legalText" not in n for n in decs_2025)

    def test_limit_all_enriches_every_decision(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stub_fetch_ok(monkeypatch)
        stats = gcd.enrich_full_text(limit=0)  # 0 == all
        assert stats["fetch_attempted"] == 3
        assert stats["fetch_succeeded"] == 3
        assert stats["with_full_text_total"] == 3
        assert stats["without_full_text_total"] == 0
        for fname in ("riigikohus_2026_peep.json", "riigikohus_2025_peep.json"):
            doc = json.loads((_fake_rk_dir / fname).read_text())
            decs = [n for n in doc["@graph"] if "estleg:CourtDecision" in n.get("@type", [])]
            assert decs and all(isinstance(n.get("estleg:legalText"), str) for n in decs)

    # --- #683: screening at the estleg:legalText write site ----------------

    def test_fetched_full_text_is_screened_before_it_is_written(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _fake(case_nr, *, object_id="", use_cache=True, session_fetched=None):
            if session_fetched is not None:
                session_fetched[:] = [True]
            return f"Kostja A. B isikukoodiga {SYNTHETIC_ISIKUKOOD} vaidleb."

        monkeypatch.setattr(gcd, "fetch_decision_text", _fake)
        gcd.enrich_full_text(limit=1)

        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        node = next(n for n in doc["@graph"] if "estleg:legalText" in n)
        text = node["estleg:legalText"]
        # Still a plain string literal — the SHACL shape demands xsd:string.
        assert isinstance(text, str)
        assert SYNTHETIC_ISIKUKOOD not in text
        assert ec.PERSONAL_CODE_PLACEHOLDER in text
        assert node["estleg:personalDataScreened"] is True

    def test_full_text_masks_add_to_the_summary_count(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The two write sites run in different passes, so the count adds up."""
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        for node in doc["@graph"]:
            if node.get("estleg:caseNumber") == "3-26-1/2":
                node["estleg:personalDataScreened"] = True
                node["estleg:personalDataMaskedCount"] = 1
        (_fake_rk_dir / "riigikohus_2026_peep.json").write_text(
            json.dumps(doc, indent=2) + "\n", encoding="utf-8"
        )

        def _fake(case_nr, *, object_id="", use_cache=True, session_fetched=None):
            if session_fetched is not None:
                session_fetched[:] = [True]
            return f"isikukood {SYNTHETIC_ISIKUKOOD}"

        monkeypatch.setattr(gcd, "fetch_decision_text", _fake)
        gcd.enrich_full_text(limit=1)

        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        node = next(
            n for n in doc["@graph"] if n.get("estleg:caseNumber") == "3-26-1/2"
        )
        assert node["estleg:personalDataMaskedCount"] == 2

    def test_clean_full_text_is_written_unchanged(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stub_fetch_ok(monkeypatch)
        gcd.enrich_full_text(limit=1)
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        node = next(n for n in doc["@graph"] if "estleg:legalText" in n)
        assert node["estleg:legalText"].startswith("FULL TEXT FOR 3-26-1/2")
        assert node["estleg:personalDataMaskedCount"] == 0

    def test_already_having_legaltext_is_skipped(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Pre-stamp the first 2026 decision with legalText.
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        for n in doc["@graph"]:
            if n.get("estleg:caseNumber") == "3-26-1/2":
                n["estleg:legalText"] = "PRE-EXISTING"
        (_fake_rk_dir / "riigikohus_2026_peep.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

        seen = _stub_fetch_ok(monkeypatch)
        stats = gcd.enrich_full_text(limit=1)
        # The pre-stamped one is skipped; the next decision is fetched instead.
        assert seen == ["2-26-2/3"]
        assert stats["fetch_succeeded"] == 1
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        by_case = {n.get("estleg:caseNumber"): n for n in doc["@graph"] if "estleg:caseNumber" in n}
        assert by_case["3-26-1/2"]["estleg:legalText"] == "PRE-EXISTING"
        assert by_case["2-26-2/3"]["estleg:legalText"].startswith("FULL TEXT FOR 2-26-2/3")

    def test_failed_fetch_does_not_add_property(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _fake(case_nr, *, object_id="", use_cache=True, session_fetched=None):
            if session_fetched is not None:
                session_fetched[:] = [True]

        monkeypatch.setattr(gcd, "fetch_decision_text", _fake)
        stats = gcd.enrich_full_text(limit=2)
        assert stats["fetch_attempted"] == 2
        assert stats["fetch_succeeded"] == 0
        assert stats["fetch_failed"] == 2
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        assert all("estleg:legalText" not in n for n in doc["@graph"])

    def test_cli_main_without_flag_does_not_touch_legaltext(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Default behaviour: no --fetch-full-text → enrich_full_text never runs."""
        called: list[bool] = []
        monkeypatch.setattr(
            gcd, "enrich_full_text",
            lambda *a, **k: called.append(True) or {},
        )
        # Stub out the heavy scrape path so plain main() returns fast.
        monkeypatch.setattr(gcd, "fetch_year", lambda *_a, **_k: [])
        monkeypatch.setattr(gcd, "save_json", lambda *_a, **_k: None)
        gcd.main(["--full-text-limit", "5"])  # flag absent
        assert called == []
        # And the peep files retain no estleg:legalText.
        for fname in ("riigikohus_2026_peep.json", "riigikohus_2025_peep.json"):
            doc = json.loads((_fake_rk_dir / fname).read_text())
            assert all("estleg:legalText" not in n for n in doc["@graph"])

    def test_cli_main_with_flag_dispatches_enrichment(
        self, _fake_rk_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = _stub_fetch_ok(monkeypatch)
        gcd.main(["--fetch-full-text", "--full-text-limit", "1"])
        assert seen == ["3-26-1/2"]
        doc = json.loads((_fake_rk_dir / "riigikohus_2026_peep.json").read_text())
        with_text = [n for n in doc["@graph"] if "estleg:legalText" in n]
        assert len(with_text) == 1 and isinstance(with_text[0]["estleg:legalText"], str)
        # The index file was updated with coverage stats.
        index = json.loads((_fake_rk_dir / "RIIGIKOHUS_INDEX.json").read_text())
        assert index["full_text"]["decisions_with_full_text"] == 1
        assert index["full_text"]["property"] == "estleg:legalText"


# ---------------------------------------------------------------------------
# RIIGIKOHUS_INDEX counts exclude skipped duplicates (issue #398)
# ---------------------------------------------------------------------------

class TestIndexCountsExcludeDuplicates:
    """The index advertises `total_decisions` and `case_type_counts` for the
    EMITTED graph, so a rikos feed that repeats a decision (dropped by the
    `seen_keys` content-dedup at build time) must NOT inflate those counts
    (#398). Pre-fix, `main()` tallied the raw fetched list, which counted the
    duplicate and over-reported vs. the nodes actually written to the peep.
    """

    def test_duplicate_row_not_counted_in_index(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rk_dir = tmp_path / "riigikohus"
        rk_dir.mkdir()
        monkeypatch.setattr(gcd, "RK_DIR", rk_dir)
        monkeypatch.setattr(gcd.time, "sleep", lambda *_a, **_k: None)

        # One Criminal, one Civil, one Administrative decision — plus a TRUE
        # duplicate of the Criminal one (same case_nr/date/decision_type, a
        # different object_id) that decision_to_node drops via seen_keys.
        criminal = {
            "case_nr": "1-26-100",
            "date": "10.10.2026",
            "decision_type": "Kohtuotsus",
            "object_id": "111",
            "summary": "",
            "link": "",
        }
        civil = {
            "case_nr": "2-26-200",
            "date": "11.11.2026",
            "decision_type": "Kohtuotsus",
            "object_id": "222",
            "summary": "",
            "link": "",
        }
        administrative = {
            "case_nr": "3-26-300",
            "date": "12.12.2026",
            "decision_type": "Kohtuotsus",
            "object_id": "333",
            "summary": "",
            "link": "",
        }
        duplicate_of_criminal = {**criminal, "object_id": "999"}  # same doc, new id
        feed = [criminal, civil, administrative, duplicate_of_criminal]
        assert len(feed) == 4  # raw rows fetched

        def _fake_fetch_year(year: int) -> list[dict]:
            return list(feed) if year == 2026 else []

        monkeypatch.setattr(gcd, "fetch_year", _fake_fetch_year)
        gcd.main([])  # no --fetch-full-text → no network beyond fetch_year stub

        # The 2026 peep holds exactly 3 decision nodes (the dup was skipped).
        peep = json.loads((rk_dir / "riigikohus_2026_peep.json").read_text())
        emitted_nodes = [
            n for n in peep["@graph"]
            if "estleg:CourtDecision" in n.get("@type", [])
        ]
        assert len(emitted_nodes) == 3, "duplicate should not produce a node"

        index = json.loads((rk_dir / "RIIGIKOHUS_INDEX.json").read_text())
        # total_decisions reflects the emitted (de-duplicated) set, not raw 4.
        assert index["total_decisions"] == 3
        # case_type_counts is tallied from emitted nodes: the duplicate must
        # NOT bump Criminal to 2.
        assert index["case_type_counts"] == {
            "Criminal": 1,
            "Civil": 1,
            "Administrative": 1,
        }
        # Per-year breakdown agrees, and the duplicate is excluded there too.
        assert index["case_type_counts_per_year"]["2026"] == {
            "Criminal": 1,
            "Civil": 1,
            "Administrative": 1,
        }
        # `years` (from year_stats) also counts emitted, not the raw 4.
        assert index["years"]["2026"] == 3
        # The advertised total must equal the emitted node count — the
        # invariant #398 guards against drifting.
        assert index["total_decisions"] == len(emitted_nodes)


def test_rik_rejects_another_document_in_the_same_case(monkeypatch, tmp_path):
    monkeypatch.setattr(gcd, "COURT_TEXT_CACHE_DIR", tmp_path)
    monkeypatch.setattr(gcd, "DETAIL_RATE_DELAY", 0)
    monkeypatch.setattr(gcd, "extract_decision_text", lambda _: "Wrong document")
    monkeypatch.setattr(gcd, "_http_get_decision_page", lambda _: 'data-faili-objekt-id="123"')
    gcd._court_text_cache_path("3-18-1432/93").write_text("Wrong cache")
    assert gcd.fetch_decision_text("3-18-1432/93", object_id="456") is None


def test_replacement_object_keeps_only_an_unambiguous_short_iri():
    old = dict(case_nr="1-26-123/1", date="01.02.2026", decision_type="Kohtuotsus", object_id="7")
    node = gcd.decision_to_node(old, 2026, set())
    replacement = {**old, "object_id": "8"}
    case = old["case_nr"]
    short = gcd.rk_short_iri(case)
    for records, expected in (
        ([replacement], short),
        ([{**replacement, "date": "02.02.2026"}], short + "_8"),
        ([{**replacement, "decision_type": "Kohtumäärus"}], short + "_8"),
        ([old, replacement], short + "_8"),
    ):
        scheme = gcd.RkIriScheme()
        scheme.seed_from_graph([node])
        scheme.plan(records)
        assert scheme.mint(case, "8") == expected

    reserved = gcd.RkIriScheme({(case, "9"): short + "_9"})
    reserved.seed_from_graph([node])
    reserved.plan([replacement])
    assert reserved.mint(case, "8") == short + "_8"


def test_replaced_file_cannot_inherit_text_or_citations_from_old_oid(tmp_path):
    old = dict(case_nr="1-26-123/1", date="01.02.2026", decision_type="Kohtuotsus", object_id="7")
    other = {**old, "case_nr": "1-26-456/1", "object_id": "9"}
    previous, _, _ = gcd.build_year_doc(2026, [old, other], gcd.RkIriScheme())
    for n in previous["@graph"][1:]:
        n.update({
            "estleg:legalText": "old text",
            "estleg:judge": "Previous bench",
            "estleg:interpretsLaw": {"@id": "estleg:Example_Par_1"},
        })
        previous["@graph"].append({
            "@id": "estleg:Citation_" + n["estleg:rikObjectId"],
            "@type": ["estleg:Citation"],
            "estleg:citationSource": {"@id": n["@id"]},
            "estleg:citationText": "old quote",
        })
    scheme = gcd.RkIriScheme()
    scheme.seed_from_graph(previous["@graph"])
    current, _, _ = gcd.build_year_doc(2026, [{**old, "object_id": "8"}, other], scheme)
    result = gcd.write_year_peep(tmp_path / "year.json", current, existing_doc=previous)
    by_id = {n["@id"]: n for n in result["@graph"]}
    changed = by_id[gcd.rk_short_iri(old["case_nr"])]
    assert changed["estleg:rikObjectId"] == "8"
    assert not {"estleg:legalText", "estleg:judge", "estleg:interpretsLaw"} & changed.keys()
    assert "estleg:Citation_7" not in by_id
    assert "estleg:Citation_9" in by_id
    assert by_id[gcd.rk_short_iri(other["case_nr"])]["estleg:legalText"] == "old text"


def test_blank_object_ids_do_not_retry_the_sweep_or_transfer_the_short_iri(monkeypatch):
    record = dict(case_nr="1-26-123/1", date="01.02.2026", decision_type="Kohtuotsus")
    empty = {**record, "object_id": ""}
    other = {**record, "object_id": "9", "date": "02.02.2026"}
    monkeypatch.setattr(gcd, "_fetch_year_pages", lambda _: [empty, empty, other])
    monkeypatch.setattr(gcd.time, "sleep", lambda _: None)
    decisions = gcd.fetch_year(2026)
    assert [row["object_id"] for row in decisions if row["object_id"]] == ["9"]

    scheme = gcd.RkIriScheme()
    scheme.seed_from_graph([gcd.decision_to_node({**record, "object_id": "7"}, 2026, set())])
    scheme.plan([empty, other])
    assert scheme.mint(record["case_nr"], "9") == gcd.rk_collision_iri(record["case_nr"], "9")


def test_full_text_identity_uses_the_document_container(monkeypatch):
    monkeypatch.setattr(gcd, "DETAIL_RATE_DELAY", 0)
    monkeypatch.setattr(gcd, "extract_decision_text", lambda _: "Decision text")
    owner = "<div id='custom-data-container' data-faili-objekt-id='222'></div>"
    sibling = '<a data-faili-objekt-id="111"></a>'
    for page, valid in (
        (owner, True),
        (owner + sibling, True),
        (owner + owner, True),
        (owner + owner.replace("222", "111"), False),
        (owner.replace("222", "111") + sibling.replace("111", "222"), False),
        (sibling.replace("111", "222") + sibling, False),
        ('<script>data-faili-objekt-id="222"</script>', False),
    ):
        monkeypatch.setattr(gcd, "_http_get_decision_page", lambda _: page)
        text = gcd.fetch_decision_text("1-26-1", object_id="222", use_cache=False)
        assert text == ("Decision text" if valid else None)


def test_shared_case_rechecks_old_text_per_file_and_invalidates_only_stale_links(
    _fake_rk_dir, monkeypatch
):
    path = _fake_rk_dir / "riigikohus_2026_peep.json"
    case = "3-26-1/2"
    _write_peep(path, 2026, [(case, "111"), (case, "222")])
    doc = json.loads(path.read_bytes())
    for node in doc["@graph"][1:3]:
        node["estleg:legalText"] = "Text of 111"
        node["estleg:judge"] = ["Old panel"]
        node["estleg:interpretsLaw"] = {"@id": "estleg:OldLaw"}
        doc["@graph"].append(
            {
                "@id": "estleg:Citation_" + node["estleg:rikObjectId"],
                "estleg:citationSource": {"@id": node["@id"]},
            }
        )
    path.write_text(json.dumps(doc))
    calls = []

    def official(case_nr, *, object_id, **kwargs):
        kwargs["session_fetched"][:] = [True]
        calls.append((case_nr, object_id))
        return f"Text of {object_id}"

    monkeypatch.setattr(gcd, "fetch_decision_text", official)
    stats = gcd.enrich_full_text(limit=2)
    assert calls == [(case, "111"), (case, "222")]
    assert stats["with_full_text_total"] == 2
    graph = json.loads(path.read_bytes())["@graph"]
    assert graph[1]["estleg:judge"] == ["Old panel"]
    assert graph[2]["estleg:legalText"] == "Text of 222"
    assert "estleg:judge" not in graph[2] and "estleg:interpretsLaw" not in graph[2]
    assert [n["@id"] for n in graph[3:]] == ["estleg:Citation_111"]


def test_all_failed_rik_requests_are_not_reported_as_cli_success(_fake_rk_dir, monkeypatch):
    monkeypatch.setattr(gcd, "fetch_decision_text", lambda *args, **kwargs: None)
    with pytest.raises(SystemExit, match="No requested RIK document"):
        gcd.main(["--fetch-full-text", "--full-text-limit", "1"])


def test_verified_shared_cache_does_not_block_a_limited_run(_fake_rk_dir, monkeypatch):
    path = _fake_rk_dir / "riigikohus_2026_peep.json"
    case = "3-26-1/2"
    _write_peep(path, 2026, [(case, "111"), (case, "222")])
    doc = json.loads(path.read_bytes())
    doc["@graph"][1]["estleg:legalText"] = "Already verified"
    path.write_text(json.dumps(doc))
    gcd.COURT_TEXT_CACHE_DIR.mkdir(parents=True)
    gcd._court_text_cache_path(f"{case}#111").write_text("Already verified")
    gcd._court_text_cache_path(f"{case}#222").write_text("Second document")
    monkeypatch.setattr(gcd, "_http_get_decision_page", lambda *_: pytest.fail("No network"))
    stats = gcd.enrich_full_text(limit=1)
    assert stats["new_texts"] == stats["fetch_attempted"] == 1
    assert json.loads(path.read_bytes())["@graph"][2]["estleg:legalText"] == "Second document"
