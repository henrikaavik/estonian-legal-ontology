"""Small, offline checks of the independent source projection."""

from contextlib import closing
import json
import sqlite3

import pytest
from requests import Timeout

from estleg import build_source_index as builder
from estleg import generate_eu_court_decisions as eu
from estleg import generate_regulations as regs
from estleg import riigiteataja_common as rt

DAY = "2026-12-27"


@pytest.fixture(autouse=True)
def synthetic_evidence(monkeypatch):
    # These synthetic rows have no external XML proof registry.
    monkeypatch.setattr(builder.proof, "load_evidence", lambda: {})


def _row(tid=1, gid=5, start="2026-12-01"):
    return {
        "terviktekstID": tid,
        "globaalID": gid,
        "pealkiri": "Üks seadus",
        "kehtivus": {"algus": start},
        "lyhend": "ÜS",
    }


def test_identity_and_date():
    old, new, other = _row(gid=9, start="2020-03-01"), _row(), _row(2, 6)
    for rows in ([old, new, other], [other, new, old]):
        assert builder.inventory(rows, DAY) == {"1": new, "2": other}
    for rows in ([], [new, new], [{}], [_row(start="2027-01-01")]):
        with pytest.raises(ValueError):
            builder.inventory(rows, DAY)


def test_repeated_redaction_restarts_whole_search(monkeypatch):
    sizes = []

    def fetch(*args, **kwargs):
        assert kwargs["require_total"]
        sizes.append(kwargs["limiit"])
        return [_row(), _row() if len(sizes) == 1 else _row(2, 6)]

    monkeypatch.setattr(rt, "fetch_acts", fetch)
    assert len(builder.fetch_rt("riik", DAY)) == 2
    assert len(set(sizes)) == 2


@pytest.mark.parametrize("second_total", [2, 3, None])
def test_strict_page_totals(monkeypatch, second_total):
    class Response:
        def __init__(self, page):
            self.page = page

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "metaandmed": {"leht": self.page, "kokku": 2 if self.page == 1 else second_total},
                "aktid": [_row(self.page, self.page)],
            }

    monkeypatch.setattr(rt, "allowed_get", lambda *a, **kw: Response(kw["params"]["leht"]))
    args = dict(limiit=500, require_total=True, max_retries=0)
    if second_total == 2:
        assert len(list(rt.fetch_acts("seadus", **args))) == 2
    else:
        with pytest.raises(rt.SourceListFetchError):
            list(rt.fetch_acts("seadus", **args))
    with pytest.raises(rt.SourceListFetchError):
        list(rt.fetch_acts("seadus", max_pages=1, **args))


def test_regulation_rank_and_cap(monkeypatch):
    def fetch(**kw):
        kw["stats"]["pageLimitHit"] = True
        return [_row(gid=9, start="2021-01-01"), _row()]

    monkeypatch.setattr(regs, "fetch_acts", fetch)
    with pytest.raises(rt.SourceListFetchError):
        regs.gather_regulations(False, DAY, None)
    records, report = regs.gather_regulations(False, DAY, None, allow_partial=True)
    assert records["1"]["gid"] == "5"
    assert not report["complete"]


def test_xml_identity_duplicates_and_missing_files(tmp_path):
    xml = """<oigusakt><metaandmed><globaalID>5</globaalID>
      <terviktekstiGrupiID>1</terviktekstiGrupiID></metaandmed>
      <paragrahv><paragrahvNr>22</paragrahvNr><tavatekst>Esimene</tavatekst></paragrahv>
      <paragrahv><paragrahvNr>22</paragrahvNr><tavatekst>Teine</tavatekst></paragrahv>
      <paragrahv><paragrahvNr ylaIndeks="12">22</paragrahvNr>
      <kuvatavNr>§ 22¹².</kuvatavNr><tavatekst>Kolmas</tavatekst></paragrahv></oigusakt>"""
    for gid in [5, 6]:
        (tmp_path / f"{gid}.xml").write_text(xml)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(builder.SCHEMA)
        rows = [_row(), _row(2, 6), _row(3, 7)]
        counts = builder.index_rt(db, "laws", rows, DAY, tmp_path, {}, allow_gaps=True)
        assert counts == {
            "ambiguous": 2,
            "sections": 1,
            "indexed": 1,
            "identity_mismatch": 1,
            "xml_missing": 1,
        }
        assert db.execute("SELECT number,body FROM sections").fetchall() == [("22_12", "Kolmas")]
        assert db.execute("SELECT records FROM inventory").fetchone() == (3,)


def test_network_timeout_is_explicit(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise Timeout("timed out")

    monkeypatch.setattr(rt, "fetch_xml", fail)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(builder.SCHEMA)
        args = (db, "laws", [_row()], DAY, tmp_path, {})
        with pytest.raises(Timeout):
            builder.index_rt(*args, fetch=True)
        with pytest.raises(ValueError, match="No verified XML"):
            builder.index_rt(*args, fetch=True, allow_gaps=True)
        assert "xml_rejected" in db.execute("SELECT details FROM records").fetchone()[0]


def test_bad_cache_does_not_replace_database(tmp_path, monkeypatch):
    target = tmp_path / "sources.sqlite3"
    target.write_bytes(b"previous")
    monkeypatch.setattr(builder, "KRR_DIR", tmp_path)
    (tmp_path / "date").write_text(DAY)
    (tmp_path / "laws.json").write_text(json.dumps([_row()]))
    (tmp_path / "fetch_content_hashes.json").write_text(
        json.dumps({"test": {"globalId": "5", "cacheFile": str(target), "sha256": "wrong"}})
    )
    with pytest.raises(ValueError, match="checksum"):
        builder.build(tmp_path, DAY, tmp_path, target)
    assert target.read_bytes() == b"previous"


def test_eu_court_includes_judgements(monkeypatch):
    queries = []
    monkeypatch.setattr(eu, "sparql_query_with_retry", lambda query: queries.append(query) or [])
    assert eu.fetch_all_case_law() == ([], False)
    assert "cdm:judgement" in queries[0]


def test_eu_docs_match_sector_and_document_type(monkeypatch):
    def fetch(query):
        assert "^3[0-9]{4}D" in query
        return [
            {"celex": {"value": key}, "title": {"value": "Otsus"}}
            for key in ("32026D0723", "32026D0723R(01)", "42026D0723", "32026R0723")
        ]

    monkeypatch.setattr(builder, "sparql_query_with_retry", fetch)
    assert builder._cellar(legislation="decision") == {"32026D0723": "Otsus"}


def test_shared_title_keeps_prior_act_and_replays_both(tmp_path, monkeypatch):
    from estleg import generate_all_laws as gen

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "outputsAll": [
                    {"title": "Üks seadus", "terviktekstId": "2", "slug": "yks", "globaalId": "9"}
                ]
            }
        )
    )
    rows = [_row(), _row(2, 6), _row(2, 9, "2024-01-01")]
    monkeypatch.setattr(gen, "fetch_acts", lambda *a, **kw: iter(rows))
    records, report = gen.get_all_laws(previous_manifest=manifest)
    assert report["uniqueActs"] == 2
    assert records["Üks seadus"]["gid"] == "6"
    assert records["RT_t1_Üks seadus"]["sourceTitle"] == "Üks seadus"
    keys = gen.build_law_slug_map(
        records, registry={}, existing_slug_by_title=gen.load_committed_slug_map(manifest)
    )
    assert keys["Üks seadus"] == "yks" and len(set(keys.values())) == 2
    entries = [gen._manifest_entry(k, v, slug_override=keys[k]) for k, v in records.items()]
    assert all(row["title"] == "Üks seadus" for row in entries)
    manifest.write_text(json.dumps({"outputsAll": entries}))
    assert gen.load_committed_slug_map(manifest) == keys
    assert set(gen.load_law_list_from_manifest(manifest)) == set(records)
    rows.reverse()
    assert gen.get_all_laws(previous_manifest=manifest)[0] == records


def test_abbreviations_use_the_manifest_slug(tmp_path, monkeypatch):
    from estleg import generate_all_laws as gen
    from estleg import migrate_uris

    monkeypatch.setattr(migrate_uris, "KRR_DIR", tmp_path)
    (tmp_path / gen.MANIFEST_NAME).write_text(
        json.dumps(
            {
                "outputsAll": [
                    {
                        "title": "Üks seadus",
                        "slug": "vana_nimi",
                        "terviktekstId": "1",
                        "globaalId": "5",
                    }
                ]
            }
        )
    )
    monkeypatch.setattr(gen, "fetch_acts", lambda *a, **kw: iter([_row()]))
    assert migrate_uris.fetch_rt_abbreviations() == {"vana_nimi": "ÜS"}


def test_only_whole_section_editorial_notes_are_statuses():
    for note in ("[Kehtetu]", "Kehtetu", "(Kehtetu - 2011)", "[Kehtetu – jõust. 01.01.2015]"):
        assert builder._section_text(note, "text") == ("", "repealed")
    assert builder._section_text("[Välja jäetud.]", "html") == ("", "omitted")
    for body in ("Kehtetu loa uuendamiseks tuleb esitada avaldus.", "(1) [Kehtetu] (2) Nõuded"):
        assert builder._section_text(body, "text") == (body, "text")


def test_complete_offline_replay_is_stable_and_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "KRR_DIR", tmp_path)

    def put(name, value):
        (tmp_path / f"{name}.json").write_text(json.dumps(value))

    day = "1993-12-31"
    (tmp_path / "date").write_text(day)
    put("fetch_content_hashes", {})
    for gid, source in enumerate(builder.RT_KINDS, 1):
        put(source, [_row(gid, gid, start="1993-01-01")])
        (tmp_path / f"{gid}.xml").write_text(f"""<oigusakt><metaandmed>
        <globaalID>{gid}</globaalID><terviktekstiGrupiID>{gid}</terviktekstiGrupiID>
        </metaandmed><paragrahv><paragrahvNr>1</paragrahvNr><tavatekst>Test</tavatekst>
        </paragrahv></oigusakt>""")
    for gid, kind in enumerate(("otsus", "seadlus"), 10):
        put("res-" + kind, [{**_row(gid, gid), "liik": kind, "valjaandja": "Test"}])
    put(
        "opinions",
        [{"opinion_id": "id", "title": "Test", "url": "https://example.org", "date_iso": day}],
    )
    put(
        "eis",
        {
            "totals": {phase: 1 for phase in builder.eis_listings.PHASES},
            "rows": [
                {"code": "TEST/01", "phase": phase, "title": "Test", "date": day}
                for phase in builder.eis_listings.PHASES
            ],
        },
    )
    put(
        "rk1993",
        [{"object_id": "1", "case_nr": "1-1", "date": "01.01.1993", "decision_type": "otsus"}],
    )
    put(
        "parliament",
        [
            {
                "uuid": "00000000-0000-0000-0000-000000000001",
                "mark": 1,
                "draftTypeCode": "SE",
                "title": "Test",
                "membership": 7,
                "activeDraftStage": "Test",
                "activeDraftStatus": "Test",
                "activeDraftStatusDate": day,
            }
        ],
    )
    for kind, letter in builder._EU_TYPES.items():
        put(kind + "-titles", {"31993" + letter + "1234": "Test"})
    put("curia", ["61993CJ0001"])
    target = tmp_path / "sources.sqlite3"
    args = (tmp_path, day, tmp_path, target)
    builder.build(*args)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == 10
        assert db.execute("SELECT COUNT(*) FROM sections").fetchone()[0] == 3
    previous = target.read_bytes()
    builder.build(*args)
    assert previous == target.read_bytes()
    # Replacing a lost CELEX with a new one preserves the count but loses data.
    put("curia", ["61993CJ0002"])
    with pytest.raises(ValueError, match="identifier"):
        builder.build(*args, allow_gaps=True)
    assert previous == target.read_bytes()
    put("curia", [])
    with pytest.raises(ValueError, match="Empty CELLAR"):
        builder.build(*args, allow_gaps=True)
    assert previous == target.read_bytes()


def test_pinned_large_xml_skips_only_attachments(monkeypatch, tmp_path):
    import hashlib

    from estleg import rt_source_evidence as proof

    monkeypatch.setattr(proof, "_XML_MAX_BYTES", 128)
    path = tmp_path / "large.xml"

    def write(raw):
        path.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    xml = (
        b'<oigusakt><fail failVorming="pdf">'
        + b"A" * 250000
        + b"</fail><text>Law</text></oigusakt>"
    )
    digest = write(xml)
    with pytest.raises(ValueError, match="verified digest"):
        proof.read_xml(path)
    with pytest.raises(ValueError, match="checksum"):
        proof.read_xml(path, "x")
    root, actual = proof.read_xml(path, digest)
    assert actual == digest and root.find("fail").text is None and root.findtext("text") == "Law"
    with pytest.raises(ValueError, match="DTD"):
        proof.read_xml(path, write(b"<!DOCTYPE oigusakt>" + xml))
    with pytest.raises(ValueError, match="text exceeds"):
        proof.read_xml(path, write(b"<oigusakt>" + b"A" * 250000 + b"</oigusakt>"))


def test_rt_proof_is_bound_to_both_sources_and_xml():
    from estleg import rt_source_evidence as proof

    row = {**_row(), "liik": "seadus", "valjaandja": "Riigikogu"}
    api = {
        "currentId": "5",
        "terviktekstId": "1",
        "status": "KEHTIV",
        "entryIntoForce": "2026-12-01",
        "repealDate": None,
        "documentType": "seadus",
        "title": "Üks seadus",
    }

    def check(gid="5", tid="2", title="Üks seadus", meta=api):
        group = f"<terviktekstiGrupiID>{tid}</terviktekstiGrupiID>" if tid else ""
        xml = f"""<oigusakt><metaandmed><globaalID>{gid}</globaalID>{group}
          <valjaandja>Riigikogu</valjaandja><dokumentLiik>seadus</dokumentLiik>
          </metaandmed><pealkiri>{title}</pealkiri></oigusakt>"""
        return proof.evidence(row, proof.parse_xml(xml), "digest", meta)

    assert check()["xmlGroup"] == "2"
    assert check("00000000-0000-0000-0000-000000000001", "")["xmlGroup"] is None
    for args in (
        {"gid": "6"},
        {"title": "Other"},
        {"meta": {**api, "terviktekstId": "2"}},
        {"meta": {**api, "entryIntoForce": "2025-01-01"}},
    ):
        with pytest.raises(ValueError):
            check(**args)


def test_eis_rejects_repeated_pages_and_incomplete_batches():
    from bs4 import BeautifulSoup
    from estleg import eis_listings as eis

    page = BeautifulSoup(
        """
      <table class="data">
      <tr><th>Pealkiri</th><th>EIS number</th><th>Algatatud</th><th>Staatus</th><th>Liik</th></tr>
      <tr><td>Üks eelnõu</td><td>R/26-0001</td><td>12.01.2026</td><td>Esitatud</td><td>Eelnõu</td></tr>
      </table> Näitan: 1-1 | Kokku: 1 |""",
        "html.parser",
    )
    _, rows = eis.parse_page(page, "review", 0)
    assert rows[0]["date"] == "2026-01-12" and rows[0]["code"] == "R/26-0001"
    with pytest.raises(ValueError, match="window"):
        eis.parse_page(page, "review", 100)
    with pytest.raises(ValueError, match="Incomplete"):
        eis.verified_rows({"rows": rows, "totals": {phase: 1 for phase in eis.PHASES}})


def test_eis_list_preserves_published_uuid_and_distinct_steps(monkeypatch):
    from estleg import generate_draft_legislation as drafts

    monkeypatch.setattr(drafts, "load_institution_identity", lambda: {})
    docs = {key: {"@graph": []} for key in drafts.RSS_FEEDS}
    node = drafts.generate_draft_node(
        {"title": "Eelnõu - 12.1.1/2011/117/EL (18.05.2011)", "link": ""}, "Review", "", "", ""
    )
    node["@id"] = "estleg:Draft_fixed"
    node["estleg:eisLink"] = {"@value": "https://eelnoud.valitsus.ee/main", "@type": "xsd:anyURI"}
    docs["review"]["@graph"].append(node)
    row = {"code": "12.1.1/2011/117/EL", "date": "2011-05-18", "phase": "review", "title": "Test"}
    rows = [row, row, {**row, "date": "2011-05-19", "phase": "submission"}]
    drafts.merge_public_listings(docs, rows)
    first = json.dumps(docs)
    drafts.merge_public_listings(docs, rows[::-1])
    assert json.dumps(docs) == first
    ((draft, steps),) = drafts.drafts_with_steps(docs["review"])
    assert draft["@id"] == "estleg:Draft_fixed" and draft["estleg:eisNumber"] == row["code"]
    assert draft["estleg:eisLink"] and "estleg:publicationDate" not in draft
    assert len(steps) == 2 and drafts.derive_phase(steps) == "Submission"


def test_eis_403_restarts_as_one_complete_public_batch(monkeypatch):
    from requests import HTTPError, Response
    from estleg import generate_draft_legislation as drafts, eis_listings

    response = Response()
    response.status_code = 403

    def denied(url):
        raise RuntimeError("RSS fetch failed") from HTTPError(response=response)

    calls = []
    monkeypatch.setattr(drafts, "fetch_rss", denied)
    monkeypatch.setattr(drafts, "load_phase_peeps", lambda: {})
    monkeypatch.setattr(eis_listings, "fetch_all", lambda: {"totals": "complete"})

    def refresh(payload, directory):
        calls.append(payload)
        return {"total_drafts": 1, "generated": DAY}

    monkeypatch.setattr(drafts, "refresh_public_listings", refresh)
    assert drafts.main([]) == 0
    assert calls == [{"totals": "complete"}]
    response.status_code = 500
    with pytest.raises(RuntimeError, match="RSS fetch failed"):
        drafts.main([])


def test_rt_retired_identifier_has_no_current_text_and_can_return():
    from estleg import ingest_overlay as overlays, generate_all_laws as gen

    act = {
        "@id": "estleg:Test_Map",
        "estleg:globalId": "1",
        "dcterms:source": {"@id": "https://www.riigiteataja.ee/akt/1"},
    }
    section = {
        "@id": "estleg:Test_Par_1",
        "@type": ["owl:NamedIndividual", "estleg:LegalProvision"],
        "estleg:legalText": "Old wording",
    }
    doc = {"@graph": [{**act, "estleg:globalId": "2"}]}
    old = {"@graph": [act, section]}
    assert overlays.retain_historical_iris(doc, old) == 1
    assert overlays.retain_historical_iris(doc, old) == 0
    anchor = doc["@graph"][1]
    assert "estleg:legalText" not in anchor and anchor["owl:deprecated"]
    assert anchor["dcterms:source"] == act["dcterms:source"]
    assert overlays.merge_node(section, anchor, gen.LAW_LAYER) == section


def test_regulation_reconciles_verified_metadata_in_memory_only(tmp_path):
    import hashlib

    from estleg import rt_source_evidence as proof

    path = tmp_path / "test.xml"
    raw = """<oigusakt><metaandmed><globaalID>5</globaalID>
      <terviktekstiGrupiID>2</terviktekstiGrupiID>
      <valjaandja>Valitsus</valjaandja><dokumentLiik>määrus</dokumentLiik>
      </metaandmed><pealkiri>Määrus</pealkiri></oigusakt>""".encode()
    path.write_bytes(raw)
    api = {
        "currentId": "5",
        "terviktekstId": "1",
        "status": "KEHTIV",
        "entryIntoForce": DAY,
        "repealDate": None,
        "documentType": "määrus",
        "title": "Määrus",
    }
    info = {
        "tid": "1",
        "gid": "5",
        "pealkiri": "Määrus",
        "valjaandja": "Valitsus",
        "kehtivus": {"algus": DAY},
    }
    proof_record = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "xmlId": "5",
        "xmlGroup": "2",
        "metadata": api,
        "url": rt.build_metadata_url("5"),
    }
    root = proof.verified_regulation(path, info, proof_record)
    assert rt.parse_act_metadata(root)["terviktekstId"] == "1"
    assert path.read_bytes() == raw
    with pytest.raises(ValueError):
        proof.verified_regulation(path, {**info, "tid": "3"}, proof_record)


def test_future_heading_requires_date_and_no_body(tmp_path):
    from estleg import check_text_fidelity as fidelity, law_structure as law
    from estleg.estleg_common import parse_xml

    xml = """<paragrahv><paragrahvNr>1</paragrahvNr>
      <paragrahvPealkiri>Pealkiri</paragrahvPealkiri>
      <muutmismarge><joustumine>2029-03-01</joustumine></muutmismarge>{}</paragrahv>"""
    assert law.future_heading_date(parse_xml(xml.format("")), DAY) == "2029-03-01"
    assert not law.future_heading_date(parse_xml(xml.format("")), "2029-03-01")
    assert not law.future_heading_date(parse_xml(xml.format("<loige/>")), DAY)
    act = {
        "@id": "estleg:X_Map",
        "@type": ["estleg:Act", "estleg:Law"],
        "estleg:contentStatus": "structuredBody",
        "estleg:kehtiv": DAY,
    }
    section = {
        "@id": "estleg:X_Par_1",
        "@type": ["estleg:LegalProvision"],
        "estleg:paragrahv": "§ 1",
        "dcterms:valid": {"@type": "xsd:date", "@value": "2029-03-01"},
    }

    def missing():
        (tmp_path / "test_peep.json").write_text(json.dumps({"@graph": [act, section]}))
        return fidelity.measure_coverage(tmp_path)["missing_legal_text"]

    assert missing() == []
    act["estleg:kehtiv"] = "2029-03-01"
    assert missing() == ["estleg:X_Par_1"]


def test_rt_retries_avoid_splitting_equal_titles(monkeypatch):
    sizes = []
    complete = [dict(_row(n, n), pealkiri=f"Title {n}") for n in range(1, 502)]
    duplicate = [*complete[:498], complete[498], complete[498], complete[498]]

    def fetch(*args, **kwargs):
        assert kwargs["require_total"]
        sizes.append(kwargs["limiit"])
        return duplicate if len(sizes) == 1 else complete

    monkeypatch.setattr(rt, "fetch_acts", fetch)
    assert builder.fetch_rt("kov", DAY) == complete
    assert sizes == [500, 498]


def test_rt_never_combines_incomplete_pages(monkeypatch):
    sizes = []

    def fetch(*args, **kwargs):
        sizes.append(kwargs["limiit"])
        return [_row(1, 1), _row(len(sizes), len(sizes)), _row(1, 1)]

    monkeypatch.setattr(rt, "fetch_acts", fetch)
    with pytest.raises(ValueError, match="Duplicate redactions"):
        builder.fetch_rt("kov", DAY)
    assert len(set(sizes)) == len(sizes) == 3


def test_supplement_cellar_only_adds_confirmed_gaps(tmp_path, monkeypatch):
    def lookup(keys):
        assert keys == {"31968R0259(02)R(01)", "missing"}
        return {"31968R0259(02)R(01)": "Parandus"}

    for kind, letter in builder._EU_TYPES.items():
        (tmp_path / f"{kind}-titles.json").write_text(json.dumps({f"32026{letter}0001": kind}))
    monkeypatch.setattr(builder.cellar_inventory, "confirm_titles", lookup)
    old = {"32026R0001", "31968R0259(02)R(01)", "missing"}
    assert builder.supplement_cellar(tmp_path, "eurlex", old) == 1
    assert builder._read(tmp_path / "supplement-titles.json") == {"31968R0259(02)R(01)": "Parandus"}


def test_curia_supplement_keeps_newly_discovered_ids(tmp_path, monkeypatch):
    (tmp_path / "curia.json").write_text('["62026CJ0002"]')
    monkeypatch.setattr(builder.cellar_inventory, "confirm_titles", lambda keys: {min(keys): "Otsus"})
    assert builder.supplement_cellar(tmp_path, "curia", {"62026CJ0001", "62026CJ0003"}) == 1
    assert builder._read(tmp_path / "curia.json") == ["62026CJ0001", "62026CJ0002"]


def test_full_fetch_isolates_failed_confirmation_and_reports_missing_ids(tmp_path, monkeypatch):
    target = tmp_path / "sources.sqlite3"
    monkeypatch.setattr(builder, "INDEX", target)
    with sqlite3.connect(target) as db:
        db.executescript(builder.SCHEMA)
        builder._record(db, "curia", "62026CJ0001", "Old", "Old")
        builder._record(db, "eurlex", "32024L0001R(01)", "Old", "Old")
    db.close()
    for name in (
        "fetch_rt",
        "fetch_listings",
        "fetch_parliament",
        "fetch_court",
        "fetch_curia",
        "fetch_eurlex",
    ):
        monkeypatch.setattr(builder, name, lambda *_: [])
    builder.save_json(tmp_path / "curia.json", ["62026CJ0002"])
    for kind, letter in builder._EU_TYPES.items():
        builder.save_json(tmp_path / f"{kind}-titles.json", {f"32026{letter}0001": kind})

    def query(text):
        if "62026CJ0001" in text:
            raise RuntimeError("title endpoint offline")
        return [{"celex": {"value": "32024L0001R(01)"}, "title": {"value": "Parandus"}}]

    monkeypatch.setattr(builder.cellar_inventory, "sparql_query_with_retry", query)
    builder.fetch_lists(tmp_path, DAY)
    assert builder._read(tmp_path / "curia-missing.json") == ["62026CJ0001"]
    assert builder._read(tmp_path / "supplement-titles.json") == {"32024L0001R(01)": "Parandus"}
