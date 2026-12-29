"""Contract tests for the dated source database, independent of the RDF corpus."""

from contextlib import closing
import json
import sqlite3

import pytest

from estleg_mcp import data, server, sources


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "krr_dir", lambda: tmp_path)
    path = sources.index_path()
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        PRAGMA user_version=1;
        CREATE TABLE inventory(source,as_of,coverage,records,digest);
        CREATE TABLE records(source,identifier,label,alias,lookup,details);
        CREATE TABLE sections(gid,number,display,heading,body,status);
        INSERT INTO inventory VALUES('laws','2026-10-10','redactions',2,'digest');
        """)
        for tid, gid in [("42", "123"), ("43", "124")]:
            details = json.dumps(
                {
                    "global_id": gid,
                    "rt_url": "https://www.riigiteataja.ee/akt/" + gid,
                    "text_status": "indexed" if tid == "42" else "xml_missing",
                }
            )
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?)",
                ("laws", tid, "Üks seadus", "üs", "üks seadus", details),
            )
        db.execute(
            "INSERT INTO sections VALUES (?,?,?,?,?,?)",
            ("123", "22_12", "§ 22¹².", "Pealkiri", "a" * 2500, "text"),
        )
        db.commit()
    return path


def test_source_search(database):
    status = server.source_status()
    assert status["source_index"][0]["records"] == 2
    assert status["rt_coverage"]["laws"]["acts"] == {"indexed": 1, "xml_missing": 1}
    r = server.search_source_records("laws", "U\u0308S", 1)
    assert r["truncated"] and r["results"][0]["identifier"] == "42"
    assert len(server.search_source_records("laws", "Üks")["results"]) == 2
    assert server.search_source_records("laws", "43")["results"][0]["identifier"] == "43"
    assert not server.search_source_records("laws", "%")["results"]
    assert "note" in server.search_source_records("laws", "ÜS", 500)
    assert "note" in server.search_source_records("laws", "  ")


def test_source_paragraph(database):
    result = server.get_rt_provision("42", "§ 22¹².")
    assert result["found"] and result["truncated"] and result["full_length"] == 2500
    assert result["inventory"]["as_of"] == "2026-10-10"
    assert result["rt_url"].startswith("https://www.riigiteataja.ee/akt/123#para22")
    assert server.get_rt_provision("42", "22^12", True)["legal_text"] == "a" * 2500
    assert not server.get_rt_provision("42", "2212")["found"]
    assert "note" in server.get_rt_provision("42", "§ 2 lg 2")
    assert "note" in server.get_rt_provision("123", "22")
    missing = server.get_rt_provision("43", "22¹²")
    assert not missing["found"] and "legal_text" not in missing
    assert missing["act"]["text_status"] == "xml_missing"


def test_graph_and_source_can_differ(database):
    assert sources.compare_law({"estleg:globalId": "123"}) is None
    act = {"estleg:terviktekstId": "42", "estleg:globalId": "999"}
    comparison = sources.compare_law(act)
    assert not comparison["same_redaction"] and comparison["source_global_id"] == "123"
    act["estleg:globalId"] = "123"
    assert sources.compare_law(act)["same_redaction"]


def test_range_repeal_reports_the_whole_marker(database):
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            INSERT INTO sections VALUES('123','20_to_24','§ 20–24.','','','repealed');
            INSERT INTO sections VALUES('123','25_to_30','§ 25–30.','','Tekst','text');
        """)
    result = server.get_rt_provision("42", "22")
    assert result["paragraph"] == "§ 20–24." and result["text_status"] == "repealed"
    assert result["legal_text"] == "" and result["rt_url"] == result["act"]["rt_url"]
    assert not server.get_rt_provision("42", "26")["found"]
    assert server.get_rt_provision("42", "22¹²")["text_status"] == "text"


def test_missing_or_unrecognized_index_does_not_create_new_db(database):
    database.write_bytes(b"bad")
    assert server.source_status()["available"] is False
    database.unlink()
    assert server.get_rt_provision("42", "22")["available"] is False
    assert server.search_source_records("laws", "ÜS")["available"] is False
    assert not database.exists()


def test_historical_result_does_not_mix_editions(monkeypatch):
    past = {
        "text": "Vana tekst",
        "redaction_id": "123",
        "valid_from": "1995-01-01",
        "valid_to": "2000-05-01",
        "rt_url": "https://www.riigiteataja.ee/akt/123",
    }
    monkeypatch.setattr(data, "provision_version_timeline", lambda *_: [past])
    rec = data.LawRecord("law", [], "Üks seadus", "ÜS")
    current = {"summary": "Uus tekst", "label": "Uus nimi", "paragrahv": "§ 1"}
    result = server._provision_as_of(rec, {}, current, "2000-01-01")
    assert result["summary"] == result["legal_text"] == "Vana tekst"
    assert result["label"] == "§ 1"
    assert not result["currently_in_force"]


def test_exact_celex_prioritizes_act_over_mentions(database):
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
        INSERT INTO inventory VALUES('eurlex','2026-10-10','titles',2,'digest');
        INSERT INTO records VALUES('eurlex','32016R0679','Määrus','32016r0679','määrus','{}');
        INSERT INTO records VALUES('eurlex','32017R0001','Viide 32016R0679','32017r0001','viide 32016r0679','{}');
        """)
    result = server.search_source_records("eurlex", "32016r0679")
    assert [r["identifier"] for r in result["results"]] == ["32016R0679"]


def test_open_ended_history_stops_at_snapshot():
    rec = data.LawRecord("law", [], "Üks seadus", "ÜS")
    assert "note" in server._law_as_of(rec, {"consolidated_as_of": "2026-11-15"}, "2026-12-01")
    result = server._provision_as_of(rec, {}, {"corpus_as_of": "2026-11-15"}, "2026-12-01")
    assert "note" in result and "legal_text" not in result


@pytest.fixture
def dated_law(database, monkeypatch):
    with closing(sqlite3.connect(database)) as db:
        db.execute("""UPDATE records SET details=json_set(details,
                '$.valid_from','2026-10-01', '$.valid_to','2026-10-31')""")
        db.commit()
    act = {
        "estleg:terviktekstId": "42",
        "estleg:globalId": "123",
        "estleg:contentHash": "abc",
        "estleg:kehtiv": "2026-10-02",
    }
    node = {
        "@id": "estleg:ÜS_Par_22_12",
        "estleg:paragrahv": "§ 22¹².",
        "estleg:legalText": "Graafi tekst",
    }
    rec = data.LawRecord("law", [], "Üks seadus", "ÜS")
    monkeypatch.setattr(data, "resolve_law", lambda _: rec)
    monkeypatch.setattr(data, "load_law_graph", lambda _: [act, node])
    monkeypatch.setattr(data, "act_node", lambda _: act)
    monkeypatch.setattr(data, "find_provision", lambda *_: node)
    monkeypatch.setattr(
        data,
        "provision_version_timeline",
        lambda *_: [
            {
                "valid_from": "2020-01-01",
                "valid_to": None,
                "redaction_id": "111",
                "text": "Vana tekst",
            }
        ],
    )
    return act


def test_confirmed_edition_overrides_stale_history(dated_law):
    read = server.get_provision
    assert read("ÜS", "22¹²", "2026-09-30")["legal_text"] == "Vana tekst"
    start = read("ÜS", "22¹²", "2026-10-01")
    assert start["truncated"] and start["full_length"] == 2500
    assert start["currently_in_force"] and start["valid_to"] == "2026-10-31"
    end = read("ÜS", "22¹²", "2026-10-10", full_text=True)
    assert end["legal_text"] == "a" * 2500 and end["redaction_id"] == "123"
    assert end["source_as_of"] == "2026-10-10" and end["corpus_as_of"] == "2026-10-02"
    assert "note" in read("ÜS", "22¹²", "2026-10-11")
    dated_law["estleg:globalId"] = "999"
    assert "note" in read("ÜS", "22¹²", "2026-10-10")


@pytest.mark.parametrize("status", ["missing", "omitted", "repealed", "no_text"])
def test_textless_section_does_not_resurrect_history(database, dated_law, status):
    with closing(sqlite3.connect(database)) as db:
        if status == "missing":
            db.execute("DELETE FROM sections")
        else:
            db.execute("UPDATE sections SET status=?,body=''", (status,))
        db.commit()
    result = server.get_provision("ÜS", "22¹²", "2026-10-01")
    assert result["text_status"] == status and "note" in result
    assert not {"summary", "legal_text"} & result.keys()


def test_no_database_requires_exact_manifest_identity(database, dated_law):
    database.unlink()
    path = data.krr_dir() / "fetch_content_hashes.json"
    path.write_text(
        json.dumps(
            {
                "law": {
                    "globalId": "123",
                    "terviktekstId": "42",
                    "sha256": "abc",
                    "kehtivuseAlgus": "2026-10-01",
                    "kehtiv": "2026-10-10",
                }
            }
        )
    )
    result = server.get_provision("ÜS", "22¹²", "2026-10-10")
    assert result["legal_text"] == "Graafi tekst" and result["redaction_id"] == "123"
    dated_law["estleg:contentHash"] = "other"
    assert "note" in server.get_provision("ÜS", "22¹²", "2026-10-10")


@pytest.mark.parametrize(
    "source,identifier,metadata",
    [
        ("riigikohus", "99", {"canonical_object_id": "7", "has_full_text": True}),
        ("curia", "62026CJ0001", {"interprets_eu_law": ["estleg:EU_32026L0001"]}),
        ("eurlex", "32026L0001", {"in_force": None, "transposition_deadline": "2028-04-12"}),
    ],
)
def test_graph_metadata_reaches_mcp_without_copying_full_text(database, source, identifier, metadata):
    fields = {"graph_id": "estleg:Example", **metadata}
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "INSERT INTO inventory VALUES(?, '2026-12-28', 'graph_metadata', 1, 'digest')",
            (source,),
        )
        db.execute(
            "INSERT INTO records VALUES(?, ?, 'Sample', ?, 'sample', ?)",
            (
                source,
                identifier,
                identifier.lower(),
                json.dumps({**fields, "legal_text": "private text"}),
            ),
        )
    reply = server.search_source_records(source, identifier)
    assert reply["inventory"]["as_of"] == "2026-12-28"
    label = identifier if source == "curia" else "Sample"
    assert reply["results"] == [{"identifier": identifier, "label": label, **fields}]


@pytest.mark.parametrize("celex", ["62026TJ0001(01)_EXT", "82026EE0001(01)"])
def test_curia_exact_celex_works_even_with_ecli_alias(database, celex):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("INSERT INTO inventory VALUES('curia','2026-12-28','graph_metadata',1,'digest')")
        db.execute(
            "INSERT INTO records VALUES('curia', ?, 'Sample', 'ecli:eu:t:2026:1', 'sample', '{}')",
            (celex,),
        )
    assert not server.search_source_records("curia", "Sample")["results"]
    for key in (celex, celex.lower(), celex[:8].lower(), "ECLI:EU:T:2026:1"):
        rows = server.search_source_records("curia", key)["results"]
        assert [row["identifier"] for row in rows] == [celex]
        assert rows[0]["label"] == celex


def test_court_and_eu_status_reports_observation_before_build_pin(database):
    root = database.parent.parent
    for name in ("riigikohus", "eurlex", "curia"):
        path = root / name / f"{name.upper()}_INDEX.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"generated": "2026-12-27", "fetched": "2027-01-15"}))
    status = server.source_status()
    for name in ("riigikohus", "eurlex", "curia"):
        assert status["graph_indexes"][name] == {"field": "fetched", "date": "2027-01-15"}


def test_legacy_directive_lookup_and_technical_notes(database, tmp_path, monkeypatch):
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
        INSERT INTO inventory VALUES('eurlex','2026-10-10','titles',1,'digest');
        INSERT INTO records VALUES('eurlex','31992L0106','Example','31992l0106','example','{}');
        """)
    reg = tmp_path / "regulations/riik"
    reg.mkdir(parents=True)
    act = {
        "@type": ["estleg:Act"],
        "dcterms:title": "Näide",
        "dcterms:source": {"@id": "https://www.riigiteataja.ee/akt/42.xml"},
        "estleg:transposesDirectiveAsserted": [{"@id": "estleg:EU_31992L0106"}],
    }
    (reg / "kord_t123_peep.json").write_text(json.dumps({"@graph": [act]}))
    (tmp_path / "law_peep.json").write_text(json.dumps({"@graph": [act]}))
    monkeypatch.setattr(
        data,
        "_records_by_slug",
        lambda: {
            "law": data.LawRecord("law", ["law_peep.json"], "Näide", "N"),
        },
    )
    monkeypatch.setattr(data, "_transposition_mappings", data._transposition_mappings.__wrapped__)
    for query in ("92/106/EMÜ", "Directive 92/106/EEC", "CELEX:31992l0106"):
        (record,) = server.search_source_records("eurlex", query)["results"]
        assert record["identifier"] == "31992L0106"
        rows = server.transposition(query)
        assert {row["matched_law_name"] for row in rows} == {"law", "kord_t123"}
        assert all(row["evidence"] == ["rt_ntm"] for row in rows)
    assert data.normalize_celex("12/34/EL") == "12/34/EL"


def test_undated_history_has_no_current_validity_claim(monkeypatch):
    rec = data.LawRecord("law", [], "Näidisseadus", "NS")
    past = {"text": "Ajalooline", "redaction_id": "123", "valid_from": "1995-01-01", "valid_to": ""}
    monkeypatch.setattr(server.provenance, "evaluation_date", lambda: "2026-01-01")
    monkeypatch.setattr(data, "provision_version_timeline", lambda *_: [past])
    result = server._provision_as_of(rec, {}, {"paragrahv": "§ 1"}, "2026-01-01")
    assert result["currently_in_force"] is None
    assert result["validity_warning"] and result["legal_text"] == "Ajalooline"
    assert "note" in server._provision_as_of(rec, {}, {}, "2026-01-02")
    assert "note" in server._law_as_of(rec, {}, "2026-01-02")


def test_official_abbreviations_use_stable_id_and_exact_accents(database, monkeypatch):
    # The fixture has two different RT group IDs and a deliberately colliding title.
    with closing(sqlite3.connect(database)) as db:
        for tid, abbreviation in (("42", "ROS"), ("43", "RÕS")):
            db.execute(
                "UPDATE records SET details=json_set(details,'$.abbreviation',?) WHERE identifier=?",
                (abbreviation, tid),
            )
        db.commit()
    folder = database.parent.parent
    monkeypatch.setattr(data, "corpus_root", lambda: folder)
    (folder / "krr_outputs").mkdir(exist_ok=True)
    laws = []
    for name, tid, title in (
        ("teine", "43", "Teine\u00a0seadus"),
        ("esimene", "42", "Esimene seadus"),
    ):
        filename = name + "_peep.json"
        laws.append({"name": name, "files": [filename]})
        (folder / filename).write_text(
            json.dumps(
                {
                    "@graph": [
                        {"@type": "estleg:Act", "estleg:terviktekstId": tid, "dcterms:title": title}
                    ]
                }
            )
        )
    (folder / "krr_outputs" / "INDEX.json").write_text(json.dumps({"laws": laws}))
    monkeypatch.setattr(data, "_eurovoc_expansion_groups", lambda: ())
    cached = (data._records_by_slug, data._resolver_index, data._slug_to_human_abbrev)
    for f in cached:
        f.cache_clear()
    try:
        assert data.resolve_law("ros").name == "esimene"
        law = data.resolve_law("RO\u0303S")
        assert law.name == "teine"
        assert data.display_abbrev(law) == "RÕS"
        assert data.resolve_law("Teine seadus") == law
        assert data.search_law_records("rõs", 1) == [law]
        assert data.resolve_law("teine") == law
        assert law.abbrev is None  # The internal IRI prefix has not changed.
    finally:
        for f in cached:
            f.cache_clear()


def test_ambiguous_official_aliases_require_explicit_selection(monkeypatch):
    records = {}
    for name, abbrev in (("one", "SöS"), ("two", "SõS")):
        rec = data.LawRecord(name, [], name, "SOS")
        rec.official = abbrev
        rec.display_title = "Sama pealkiri"
        records[name] = rec
    monkeypatch.setattr(data, "_records_by_slug", lambda: records)
    data._resolver_index.cache_clear()
    try:
        assert data.resolve_law("SOS") is None
        assert data.resolve_law("Sama pealkiri") is None
        assert data.resolve_law("SöS") == records["one"]
        assert data.resolve_law("two") == records["two"]
    finally:
        data._resolver_index.cache_clear()
