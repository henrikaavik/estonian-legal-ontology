"""Source repair tests use synthetic documents and a throwaway inventory."""

from contextlib import closing
import json
import sqlite3

import pytest

from estleg import build_source_index as index
from estleg import generate_amendment_history as history
from ops import repair_rt as repair


def law(version=1, second=1):
    return f"""<oigusakt xmlns="test">
      <metaandmed>
        <globaalID>123</globaalID><terviktekstiGrupiID>456</terviktekstiGrupiID>
        <dokumentLiik>seadus</dokumentLiik>
        <metaandmedVersioon>{version}</metaandmedVersioon>
        <metaandmedVersioonKuupaev>2024-01-0{version}</metaandmedVersioonKuupaev>
      </metaandmed>
      <sisu><paragrahv id="para8"><paragrahvNr>8</paragrahvNr>
        <loige id="para8lg1"><sisuTekst><tavatekst>Alpha.</tavatekst></sisuTekst></loige>
        <loige id="para8lg{second}"><sisuTekst><tavatekst>Beta.</tavatekst></sisuTekst></loige>
      </paragrahv></sisu>
    </oigusakt>""".encode()


@pytest.mark.parametrize(
    "new",
    [
        law(2, 2).replace(b"Beta.", b"Other."),
        law(2, 2).replace(b"123", b"321"),
        law(2, 2).replace(b"<sisu>", b'<sisu key="x">'),
        law(2, 3),
        law(1, 2),
        law(2, 1),
    ],
)
def test_unrelated_xml_changes_are_not_accepted(new):
    with pytest.raises(ValueError):
        repair.verify_revision(law(), new)


def test_refresh_is_bound_to_index_and_keeps_section_text_and_observation_date(tmp_path):
    old, new = law(), law(2, 2)
    meta, fix, sections = repair.verify_revision(old, new)
    assert fix == ("para8lg1", "para8lg2")
    assert len(sections) == 1 and "Beta." in sections[0][3]
    previous, current = repair.fingerprint(old), repair.fingerprint(new)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(index.SCHEMA)
        index._record(
            db, "laws", "456", "Example", "EX", global_id="123", sections=1, xml_sha256=previous
        )
        db.execute("INSERT INTO sections VALUES (?,?,?,?,?,?)", ("123", *sections[0]))
        index._mark(db, "laws", "2024-01-04", "redactions")
        db.commit()
        original = db.execute("SELECT * FROM inventory").fetchone()
        with pytest.raises(ValueError, match="Indexed law text"):
            repair.refresh_inventory(db, meta, [], previous, current)
        with pytest.raises(ValueError, match="Wrong indexed"):
            repair.refresh_inventory(db, meta, sections, current, previous)
        with db:
            digest = repair.refresh_inventory(db, meta, sections, previous, current)
        saved = db.execute("SELECT * FROM inventory").fetchone()
        assert saved[:-1] == original[:-1] and digest == saved[-1] != original[-1]
        assert db.execute("SELECT * FROM sections").fetchall() == [("123", *sections[0])]
        assert (
            json.loads(db.execute("SELECT details FROM records").fetchone()[0])["xml_sha256"]
            == current
        )


@pytest.fixture
def regulation(tmp_path):
    mark = """<avaldamismarge><RTosa>RT IV</RTosa><avaldamineKuupaev>2024-01-02</avaldamineKuupaev>
      <RTartikkel>99</RTartikkel><aktViide>789</aktViide></avaldamismarge>"""
    marker = f"<muutmismarge>{mark}<joustumine>2024-01-08</joustumine></muutmismarge>"
    info = "<valjaandja>Test</valjaandja><dokumentLiik>määrus</dokumentLiik>"
    proof = f"""<oigusakt xmlns="test"><metaandmed>{info}<globaalID>789</globaalID>
      {mark}<kehtivus><kehtivuseAlgus>2024-01-08</kehtivuseAlgus></kehtivus>
      </metaandmed></oigusakt>""".encode()
    xml = tmp_path / "test.xml"
    xml.write_text(f"""<oigusakt xmlns="test"><metaandmed>{info}
      <globaalID>345</globaalID><terviktekstiGrupiID>678</terviktekstiGrupiID>
      </metaandmed>{marker}<sisu><paragrahv id="para6"><paragrahvNr>6</paragrahvNr>
      {marker}</paragrahv></sisu></oigusakt>""")
    act = {
        "@graph": [
            {
                "@id": "estleg:Reg_678_Map",
                "estleg:globalId": "345",
                "estleg:terviktekstId": "678",
                "dc:source": "Example",
            },
            {"@id": "estleg:Reg_678_Par_6", "@type": ["estleg:LegalProvision"]},
        ]
    }
    events = [
        {
            "@id": f"estleg:Amendment_Reg_678_abc{i}",
            "@type": ["owl:NamedIndividual", "estleg:AmendmentEvent"],
            "estleg:amends": {"@id": "estleg:Reg_678_Map"},
            "estleg:entryIntoForce": history.make_xsd_date("2024-01-08"),
            "estleg:rtReference": "RT IV, , , 99",
            "rdfs:label": "Muudatus: RT IV, , , 99",
        }
        for i in (1, 2)
    ]
    return history.chain_document("Reg_678", "Example", events), act, xml, proof


def test_identical_markers_become_one_event_with_all_targets(regulation):
    result, audit = repair.repair_chain(*regulation)
    header, event = result["@graph"]
    assert header["estleg:totalAmendments"]["@value"] == "1"
    assert event["estleg:rtReference"] == "RT IV, 02.01.2024, 99"
    assert event["estleg:amends"] == [
        {"@id": "estleg:Reg_678_Map"},
        {"@id": "estleg:Reg_678_Par_6"},
    ]
    assert event["estleg:isCurrentAmendment"]["@value"] == "true"
    assert len(audit["replaced"]) == 2 and set(audit["replaced"].values()) == {event["@id"]}


@pytest.mark.parametrize("fault", ["marker", "date", "evidence", "target", "reference"])
def test_distinct_or_unverified_events_fail_closed(regulation, fault):
    doc, act, path, proof = regulation
    if fault == "marker":
        path.write_text(path.read_text().replace("789", "987", 1))
    elif fault == "date":
        path.write_text(path.read_text().replace("2024-01-08", "2024-01-09", 1))
    elif fault == "evidence":
        proof = proof.replace(b"789", b"1234")
    elif fault == "target":
        act["@graph"].pop()
    else:
        doc["@graph"][1]["estleg:resultedInVersion"] = {"@id": "estleg:Test"}
    with pytest.raises(ValueError):
        repair.repair_chain(doc, act, path, proof)


def test_no_coverage_date_drift_or_overwriting_scratch(tmp_path):
    src = tmp_path / "krr_outputs"
    (src / "analytical").mkdir(parents=True)
    (src / "analytical/analytical_overlay.jsonld").write_text(
        json.dumps({"@graph": [{"owl:versionInfo": "different"}]})
    )
    work = tmp_path / "job"
    work.mkdir()
    with pytest.raises(ValueError, match="ESTLEG_BUILD_EVALUATION_DATE"):
        repair.build(src, tmp_path, work)
    (work / "existing").touch()
    with pytest.raises(ValueError, match="empty"):
        repair.build(src, tmp_path, work)
