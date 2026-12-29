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


def test_version_history_uses_latest_and_keeps_earlier_metadata():
    import re

    def revision(n, fixed=False):
        xml = law(n, 2 if fixed else 1)
        return re.search(rb"<metaandmed>.*?</metaandmed>", xml, re.S)[0].replace(
            b"</metaandmedVersioonKuupaev>", b"+03:00</metaandmedVersioonKuupaev>"
        )

    def versions(*nums, fixed=False):
        return re.sub(
            rb"<metaandmed>.*?</metaandmed>",
            b"\n      ".join(map(revision, nums)),
            law(nums[-1], 2 if fixed else 1),
            flags=re.S,
        )

    for before, after in [((1,), (2,)), ((1, 2), (1, 3)), ((1, 2), (1, 2, 3))]:
        assert repair.verify_revision(versions(*before), versions(*after, fixed=True))[1] == (
            "para8lg1",
            "para8lg2",
        )
    for new in (
        versions(1, 2, fixed=True),
        versions(1, 3, 4, fixed=True),
        versions(1, 2, 3, fixed=True).replace(b"2024-01-03", b"2024-01-02"),
        versions(1, 2, 3, fixed=True).replace(b"2024-01-01", b"2023-12-30"),
        versions(1, 2, 3, fixed=True).replace(b"Beta.", b"edited"),
        versions(1, 2, 3, fixed=True).replace(b"2024-01-03", b"bad"),
        versions(1, 2, 3, fixed=True).replace(
            b"<metaandmedVersioon>3", b"<extra/><metaandmedVersioon>3"
        ),
    ):
        with pytest.raises(ValueError):
            repair.verify_revision(versions(1, 2), new)


@pytest.mark.parametrize("side", ["amending", "marker", "both"])
def test_accept_offsets_but_require_same_calendar_dates(regulation, side):
    doc, act, xml, proof = regulation
    if side != "amending":
        xml.write_bytes(
            xml.read_bytes()
            .replace(b"2024-01-02", b"2024-01-02+02:00")
            .replace(b"2024-01-08", b"2024-01-08+02:00")
        )
    if side != "marker":
        proof = proof.replace(b"2024-01-02", b"2024-01-02+02:00")
    with pytest.raises(ValueError):
        repair.repair_chain(doc, act, xml, proof.replace(b"2024-01-02", b"2024-01-03"))
    assert repair.repair_chain(doc, act, xml, proof)[1]["citation"] == "RT IV, 02.01.2024, 99"


@pytest.mark.parametrize("sections", [(6, 6), (6, 7), (None, None), (6, None), (None, 6, 6)])
def test_resolve_markers_independently_of_layout(regulation, sections):
    import copy
    import re

    doc, act, xml, proof = regulation
    original = xml.read_text()
    marker = re.search(r"<muutmismarge>.*?</muutmismarge>", original, re.S)[0]
    body = marker * sections.count(None) + "<sisu>"
    for n in sorted(set(sections) - {None}):
        body += f'<paragrahv id="para{n}"><paragrahvNr>{n}</paragrahvNr>{marker * sections.count(n)}</paragrahv>'
        if n != 6:
            act["@graph"].append(
                {"@id": f"estleg:Reg_678_Par_{n}", "@type": ["estleg:LegalProvision"]}
            )
    xml.write_text(original.split("<muutmismarge>")[0] + body + "</sisu></oigusakt>")
    events = doc["@graph"][1:]
    if len(sections) == 3:
        events.append({**copy.deepcopy(events[0]), "@id": "estleg:Amendment_Reg_678_abc3"})
        doc = history.chain_document("Reg_678", "Example", events)
    result, audit = repair.repair_chain(doc, act, xml, proof)
    targets = audit["targets"]
    ids = {v["@id"] for v in (targets if isinstance(targets, list) else [targets])}
    assert ids == {"estleg:Reg_678_Map"} | {f"estleg:Reg_678_Par_{n}" for n in sections if n}
    assert len(result["@graph"]) == 2 and audit["markers"] == len(sections)


def test_refuse_unidentifiable_section(regulation):
    doc, act, xml, proof = regulation
    xml.write_text(
        xml.read_text().replace(' id="para6"', "").replace("<paragrahvNr>6</paragrahvNr>", "")
    )
    with pytest.raises(ValueError):
        repair.repair_chain(doc, act, xml, proof)


def stage_law(tmp_path, cache="data/riigiteataja/document__tid456.xml"):
    src = tmp_path / "src/krr_outputs"
    (src / ".cache").mkdir(parents=True)
    (src / "analytical").mkdir()

    def save(path, obj):
        (src / path).write_text(json.dumps(obj))

    save(
        "analytical/analytical_overlay.jsonld",
        {"@graph": [{"owl:versionInfo": repair.BUILD_EVALUATION_DATE}]},
    )
    before = repair.fingerprint(law())
    save(
        "generation_manifest_laws.json",
        {
            "outputsAll": [
                {
                    "slug": "example",
                    "globaalId": "123",
                    "terviktekstId": "456",
                    "contentHash": before,
                }
            ]
        },
    )
    save(
        "fetch_content_hashes.json",
        {
            "example": {
                "globalId": "123",
                "terviktekstId": "456",
                "bytes": len(law()),
                "sha256": before,
                "cacheFile": cache,
            }
        },
    )
    save(
        "example_peep.json",
        {
            "@graph": [
                {
                    "estleg:terviktekstId": "456",
                    "estleg:globalId": "123",
                    "estleg:contentHash": before,
                }
            ]
        },
    )
    with closing(sqlite3.connect(src / ".cache/sources.sqlite3")) as db, db:
        db.executescript(index.SCHEMA)
        index._record(
            db, "laws", "456", "Example", "EX", global_id="123", sections=1, xml_sha256=before
        )
        sections = repair.verify_revision(law(), law(2, 2))[2]
        db.execute("INSERT INTO sections VALUES (?,?,?,?,?,?)", ("123", *sections[0]))
        index._mark(db, "laws", "2024-01-04", "redactions")
    return src


@pytest.mark.parametrize("links", [False, True])
def test_patch_includes_xml_and_repaired_regulation(regulation, tmp_path, monkeypatch, links):
    from pathlib import Path
    from estleg.build_release_assets import check_rt_xml_attestation

    doc, act, xml, proof = regulation
    if links:
        act["@graph"][0]["estleg:amendedBy"] = [{"@id": e["@id"]} for e in doc["@graph"][1:]] + [
            {"@id": "estleg:Other"}
        ]
    src = stage_law(tmp_path)
    work = tmp_path / "job"
    work.mkdir()
    peep = Path("regulations/kov/county/example_t678_peep.json")
    chain = Path("amendments/amendments_example_t678.json")
    for f, obj in ((peep, act), (chain, doc)):
        (src / f).parent.mkdir(parents=True)
        (src / f).write_text(json.dumps(obj))
    for f, data in [
        ("old.xml", law()),
        ("law.xml", law(2, 2)),
        ("regulation.xml", xml.read_bytes()),
        ("amending.xml", proof),
    ]:
        (tmp_path / f).write_bytes(data)

    def combined(tree):
        assert repair.read(tree / peep) == repair.read(work / "patch" / peep)
        (tree / "combined_ontology.jsonld").write_text("{}")

    monkeypatch.setattr(repair, "generate_combined_jsonld", combined)
    repair.build(src, tmp_path, work)
    patch = work / "patch"
    event = repair.read(patch / chain)["@graph"][1]
    out = repair.read(patch / peep)["@graph"][0]["estleg:amendedBy"]
    assert out == [{"@id": event["@id"]}] + ([{"@id": "estleg:Other"}] if links else [])
    assert repair.read(src / peep) == act
    assert check_rt_xml_attestation(patch, work / "cache") == (1, [])
    assert (work / "cache/data/riigiteataja/document__tid456.xml").read_bytes() == law(2, 2)


@pytest.mark.parametrize(
    "cache",
    [
        "/tmp/file.xml",
        "data/riigiteataja/../file.xml",
        "data/other/a.xml",
        "data/riigiteataja/a.py",
    ],
)
def test_unsafe_cache_path_refused(tmp_path, cache):
    src = stage_law(tmp_path, cache)
    dest = tmp_path / "patch"
    dest.mkdir()
    with pytest.raises(ValueError, match="cache"):
        repair.refresh_law(src, dest, law(), law(2, 2))


def test_inverse_does_not_discard_unreviewed_evidence(regulation):
    doc, act, xml, proof = regulation
    act["@graph"][0]["estleg:amendedBy"] = [{"@id": doc["@graph"][1]["@id"], "annotation": "keep"}]
    with pytest.raises(ValueError, match="amendedBy"):
        repair.repair_chain(doc, act, xml, proof)


def test_version_pairs_appended_in_one_block():
    new = law(1, 2).replace(
        b"</metaandmed>",
        b"<metaandmedVersioon>2</metaandmedVersioon>"
        b"<metaandmedVersioonKuupaev>2024-01-02+02:00</metaandmedVersioonKuupaev></metaandmed>",
    )
    repair.verify_revision(law(), new)
    with pytest.raises(ValueError):
        repair.verify_revision(
            law(), new.replace(b">2</metaandmedVersioon>", b">2<other/></metaandmedVersioon>")
        )
