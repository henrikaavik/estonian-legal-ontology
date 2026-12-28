import pytest

from estleg import cellar_inventory as ci


def test_supplement_needs_fresh_evidence_and_keeps_correction_ids(monkeypatch):
    def lookup(query):
        if "31968R0259(02)R(01)" not in query:
            assert "62026CJ0001" in query
            return []
        assert "language/EST" in query
        return [
            {"celex": {"value": "31968R0259(02)R(01)"}, "title": {"value": label}}
            for label in ("Z", "A")
        ]

    monkeypatch.setattr(ci.time, "sleep", lambda _s: None)
    monkeypatch.setattr(ci, "sparql_query_with_retry", lookup)
    assert ci.confirm_titles({"31968R0259(02)R(01)", "62026CJ0001"}) == {"31968R0259(02)R(01)": "A"}


def test_missing_title_response_cannot_inject_another_identifier(monkeypatch):
    monkeypatch.setattr(
        ci,
        "sparql_query_with_retry",
        lambda _q: [{"celex": {"value": "62026CJ0002"}, "title": {"value": "Otsus"}}],
    )
    with pytest.raises(ValueError, match="Unexpected CELLAR"):
        ci.confirm_titles({"62026CJ0001"})


def test_refuse_invalid_or_massive_gap_before_contacting_cellar():
    assert ci.confirm_titles(set()) == {}
    with pytest.raises(ValueError, match="identifier"):
        ci.confirm_titles({'invalid"CELEX'})
    with pytest.raises(ValueError, match="large CELLAR gap"):
        ci.confirm_titles({str(i) for i in range(2001)})


def test_http_success_with_a_missing_record_retries_only_the_gap(monkeypatch):
    queries = []
    ids = ["62025CJ0717", "62025CJ0644"]

    def lookup(query):
        if queries:
            assert ids[0] not in query
        queries.append(query)
        key = ids[len(queries) - 1]
        return [{"celex": {"value": key}, "title": {"value": "Otsus"}}]

    monkeypatch.setattr(ci.time, "sleep", lambda _s: None)
    monkeypatch.setattr(ci, "sparql_query_with_retry", lookup)
    assert set(ci.confirm_titles(set(ids))) == set(ids)
    assert len(queries) == 2


def test_blank_confirmation_cannot_erase_the_valid_subset(monkeypatch):
    rows = [
        {"celex": {"value": "32026L0001"}, "title": {"value": "  "}},
        {"celex": {"value": "32026L0002"}, "title": {"value": " New "}},
    ]
    monkeypatch.setattr(ci.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        ci, "sparql_query_with_retry", lambda q: [row for row in rows if row["celex"]["value"] in q]
    )
    assert ci.confirm_titles({"32026L0001", "32026L0002"}) == {"32026L0002": "New"}
