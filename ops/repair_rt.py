"""Rebuild two reviewed RT inputs offline from an immutable candidate.

Read /work/krr_outputs and /evidence. Only /job is writable. Emit replacement
files plus a private audit record. Never edit a release or create a ready ticket.
"""

from __future__ import annotations

from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from xml.etree import ElementTree as ET

from estleg import build_source_index as index
from estleg import generate_amendment_history as history
from estleg.estleg_common import BUILD_EVALUATION_DATE, parse_xml, save_json
from estleg.fix_all_issues import generate_combined_jsonld
from estleg.riigiteataja_common import parse_act_metadata


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def rt_date(value):
    day = history.parse_date(value)
    require(day, "Invalid RT date")
    return day


def advance_version(before, after):
    """Match the RT history exactly except for one advancing final version."""

    def entries(root):
        result = []
        for block in root.findall("./{*}metaandmed"):
            numbers = block.findall("{*}metaandmedVersioon")
            dates = block.findall("{*}metaandmedVersioonKuupaev")
            require(numbers and len(numbers) == len(dates), "Incomplete metadata history")
            for number, day in zip(numbers, dates, strict=True):
                require((number.text or "").isdecimal(), "Invalid metadata version")
                result.append((block, number, day))
        require(result, "Missing metadata history")
        return result

    old, new = entries(before), entries(after)
    prev, a, start = old[-1]
    block, b, end = new[-1]
    require(
        len(new) in (len(old), len(old) + 1)
        and int(b.text) > int(a.text)
        and rt_date(end.text) > rt_date(start.text),
        "Unexpected metadata version",
    )
    if len(new) == len(old):
        a.text, start.text = b.text, end.text
    elif block is new[-2][0]:
        # A new pair in the same block must contain plain scalar fields only.
        for field in (b, end):
            require(
                not field.attrib and not len(field) and not (field.tail or "").strip(),
                "Unexpected metadata field",
            )
            block.remove(field)
    else:
        # RT usually appends an entire metaandmed block. Validate all its
        # other fields against the previous version before excluding it.
        b.text, end.text = a.text, start.text
        require(not (block.tail or "").strip(), "Unexpected metadata text")
        block.tail = prev.tail
        require(ET.tostring(block) == ET.tostring(prev), "Unreviewed metadata change")
        after.remove(block)


def verify_revision(old, new):
    """Allow only an advancing metadata version and one repaired duplicate ID."""
    before, after = parse_xml(old), parse_xml(new)
    meta = parse_act_metadata(before)
    require(
        meta == parse_act_metadata(after) and meta["documentType"] == "seadus",
        "Law revision changed",
    )
    advance_version(before, after)
    fixes = []
    for left, right in zip(before.iter(), after.iter(), strict=True):
        if left.attrib == right.attrib:
            continue
        require(left.tag.endswith("}loige") and left.tag == right.tag, "Unexpected XML attribute")
        (parent,) = [p for p in before.iter() if left in p]
        children = parent.findall("./{*}loige")
        old_id = left.attrib["id"]
        new_id = right.attrib["id"]
        require(
            parent.tag.endswith("}paragrahv")
            and old_id == parent.attrib["id"] + "lg1"
            and children[0].get("id") == old_id
            and children.index(left) == 1
            and new_id == parent.attrib["id"] + "lg2"
            and sum(el.get("id") == old_id for el in before.iter()) == 2
            and all(
                sum(el.get("id") == key for el in after.iter()) == 1 for key in (old_id, new_id)
            ),
            "Unverified duplicate subsection correction",
        )
        left.set("id", new_id)
        fixes.append((old_id, new_id))
    require(
        len(fixes) == 1 and ET.tostring(before) == ET.tostring(after), "Unreviewed XML difference"
    )
    return meta, fixes[0], list(index._paragraphs(after))


def refresh_inventory(db, meta, sections, previous, current):
    gid, tid = meta["globalId"], meta["terviktekstId"]
    rows = db.execute("SELECT number,display,heading,body,status FROM sections WHERE gid=?", (gid,))
    require(sections and Counter(rows) == Counter(sections), "Indexed law text differs")
    sql = "WHERE source='laws' AND identifier=?"
    (raw,) = db.execute("SELECT details FROM records " + sql, (tid,)).fetchone()
    info = json.loads(raw)
    require(
        info["global_id"] == gid
        and info["xml_sha256"] == previous
        and info["sections"] == len(sections),
        "Wrong indexed revision",
    )
    day, coverage, count, checksum = db.execute(
        "SELECT as_of,coverage,records,digest FROM inventory WHERE source='laws'"
    ).fetchone()
    db.execute("DELETE FROM inventory WHERE source='laws'")
    index._mark(db, "laws", day, coverage)
    require(
        db.execute("SELECT records,digest FROM inventory WHERE source='laws'").fetchone()
        == (count, checksum),
        "Damaged law inventory",
    )
    info["xml_sha256"] = current
    db.execute(
        "UPDATE records SET details=? " + sql,
        (json.dumps(info, ensure_ascii=False, sort_keys=True), tid),
    )
    db.execute("DELETE FROM inventory WHERE source='laws'")
    index._mark(db, "laws", day, coverage)
    return db.execute("SELECT digest FROM inventory WHERE source='laws'").fetchone()[0]


def refresh_law(src, dest, old, new):
    meta, fix, sections = verify_revision(old, new)
    gid, tid = meta["globalId"], meta["terviktekstId"]
    previous, current = fingerprint(old), fingerprint(new)
    manifest = read(src / "generation_manifest_laws.json")
    (record,) = [r for r in manifest["outputsAll"] if r.get("terviktekstId") == tid]
    slug = record["slug"]
    path = slug + "_peep.json"
    require(Path(path).name == path, "Unsafe slug")
    hashes = read(src / "fetch_content_hashes.json")
    entry = hashes[slug]
    peep = read(src / path)
    (act,) = [n for n in peep["@graph"] if n.get("estleg:terviktekstId") == tid]
    require(
        gid
        and tid
        and gid == record["globaalId"] == act["estleg:globalId"] == entry["globalId"]
        and tid == entry["terviktekstId"]
        and entry["bytes"] == len(old)
        and previous == act["estleg:contentHash"] == entry["sha256"] == record["contentHash"],
        "Archived XML does not match all release inputs",
    )
    cache = Path(entry.get("cacheFile") or "")
    require(
        cache.parent == Path("data/riigiteataja")
        and cache.suffix == ".xml"
        and cache.as_posix() == entry["cacheFile"]
        and "\\" not in cache.name,
        "Unsafe XML cache path",
    )
    db_path = dest / ".cache/sources.sqlite3"
    db_path.parent.mkdir()
    shutil.copyfile(src / ".cache/sources.sqlite3", db_path)
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        with db:
            inventory = refresh_inventory(db, meta, sections, previous, current)
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Integrity failure")
    # The patch is rooted at krr_outputs. Keep repo-relative XML separately
    # so it cannot accidentally enter a publicly served release snapshot.
    cached = dest.parent / "cache" / cache
    cached.parent.mkdir(parents=True, exist_ok=True)
    with cached.open("xb") as stream:
        stream.write(new)
    entry.update(sha256=current, bytes=len(new))
    act["estleg:contentHash"] = record["contentHash"] = current
    save_json(dest / path, peep)
    save_json(dest / "fetch_content_hashes.json", hashes)
    save_json(dest / "generation_manifest_laws.json", manifest)
    return dict(
        global_id=gid,
        previous=previous,
        current=current,
        correction=fix,
        cache_file=cache.as_posix(),
        sections=len(sections),
        inventory=inventory,
        file=path,
    )


def update_inverse(target, replaced, new_id):
    """Preserve unrelated links while merging the corrected event references."""
    links = target.get("estleg:amendedBy", [])
    if isinstance(links, dict):
        links = [links]
    require(
        isinstance(links, list)
        and all(
            isinstance(link, dict) and set(link) == {"@id"} and isinstance(link["@id"], str)
            for link in links
        ),
        "Unexpected amendedBy value",
    )
    ids = [replaced.get(link["@id"], link["@id"]) for link in links]
    target["estleg:amendedBy"] = [{"@id": key} for key in dict.fromkeys([*ids, new_id])]


def repair_chain(doc, act, xml_path, amendment):
    """Collapse only repeated, incomplete references proven to be one event."""
    raw = xml_path.read_bytes()
    root = parse_xml(raw)
    meta = parse_act_metadata(root)
    proof = parse_xml(amendment)
    change = parse_act_metadata(proof)
    (publication,) = proof.findall("./{*}metaandmed/{*}avaldamismarge")
    part, article, published, gid = [
        publication.findtext("{*}" + key)
        for key in ("RTosa", "RTartikkel", "avaldamineKuupaev", "aktViide")
    ]
    tid = meta["terviktekstId"]
    prefix = "Reg_" + tid
    header, *events = doc["@graph"]
    (target,) = [n for n in act["@graph"] if n.get("estleg:terviktekstId") == tid]
    require(
        meta["documentType"] == "määrus"
        and target["estleg:globalId"] == meta["globalId"]
        and target["@id"] == "estleg:" + prefix + "_Map"
        and target["dc:source"] == header["dc:source"]
        and meta["issuer"]
        and meta["issuer"] == change["issuer"]
        and change["documentType"] == "määrus"
        and meta["globalId"]
        and meta["globalId"] != gid
        and gid == change["globalId"]
        and part
        and article
        and published
        and gid,
        "Unrelated amending act",
    )
    failures = []
    rows = history.extract_amendments_from_xml(
        xml_path, modern_rt_citations=True, failures=failures
    )
    require(
        not failures
        and len(rows) == 1
        and len(events) > 1
        and rows[0]["marker_count"] == len(events) == len(root.findall(".//{*}muutmismarge")),
        "Ambiguous amendment history",
    )
    row = rows[0]
    published = rt_date(published)
    ref = history._modern_rt_reference(part, published, article)
    require(
        row["rt_reference"] == ref
        and row["akt_viide"] == gid
        and row["entry_into_force"]
        and row["entry_into_force"] == rt_date(change["entryIntoForce"])
        and row["publication_date"] == published,
        "Conflicting publication evidence",
    )
    expected_refs = set()
    suffixes = {}
    for marker, _, par, loige in history._iter_markers_with_context(root):
        if par is not None:
            provision = history._provision_ref(par, loige, suffixes)
            require(provision is not None, "Unidentifiable amendment section")
            expected_refs.add(provision)
        (entry,) = marker.findall("{*}avaldamismarge")
        require(
            all(
                entry.findtext("{*}" + k) == publication.findtext("{*}" + k)
                for k in ("RTosa", "RTartikkel", "aktViide")
            )
            and rt_date(entry.findtext("{*}avaldamineKuupaev")) == published
            and rt_date(marker.findtext("{*}joustumine")) == row["entry_into_force"],
            "Distinct amendment markers",
        )
    require(
        header == history.chain_document(prefix, header["dc:source"], events)["@graph"][0],
        "Unexpected chain header",
    )
    partial = f"{part}, , , {article}"
    for node in events:
        require(
            node["@id"].startswith("estleg:Amendment_" + prefix + "_")
            and node["@type"] == ["owl:NamedIndividual", "estleg:AmendmentEvent"]
            and node["estleg:amends"] == {"@id": target["@id"]}
            and node["estleg:entryIntoForce"] == history.make_xsd_date(row["entry_into_force"])
            and node["estleg:rtReference"] == partial
            and node["rdfs:label"] == "Muudatus: " + partial
            and node.keys()
            <= {
                "@id",
                "@type",
                "estleg:amends",
                "estleg:entryIntoForce",
                "estleg:rtReference",
                "rdfs:label",
                "estleg:isCurrentAmendment",
            },
            "Existing event has independent evidence",
        )
    stats = history.ProvisionLinkStats()
    (event,) = history.build_effected_event_nodes(
        prefix, rows, [target["@id"]], history.ProvisionIndex([act]), stats=stats
    )
    require(
        not stats.unresolved
        and set(row["provision_refs"]) == expected_refs
        and stats.refs_total == len(expected_refs)
        and len({n["@id"] for n in events}) == len(events),
        "Lost or ambiguous amendment target",
    )
    output = history.chain_document(prefix, header["dc:source"], [event])
    replaced = {n["@id"]: event["@id"] for n in events}
    update_inverse(target, replaced, event["@id"])
    return output, dict(
        xml=fingerprint(raw),
        proof=fingerprint(amendment),
        markers=len(events),
        targets=event["estleg:amends"],
        citation=ref,
        replaced=replaced,
    )


def build(src, evidence, work):
    """Materialize changed inputs in scratch and use only the canonical combined builder."""
    require(not any(work.iterdir()), "Expected empty output directory")
    overlay = read(src / "analytical/analytical_overlay.jsonld")
    require(
        overlay["@graph"][0]["owl:versionInfo"] == BUILD_EVALUATION_DATE,
        "Set ESTLEG_BUILD_EVALUATION_DATE to the archived analytical overlay version",
    )
    del overlay
    dest = work / "patch"
    dest.mkdir()
    law = refresh_law(
        src, dest, (evidence / "old.xml").read_bytes(), (evidence / "law.xml").read_bytes()
    )
    xml = evidence / "regulation.xml"
    tid = parse_act_metadata(parse_xml(xml.read_bytes()))["terviktekstId"]
    require(tid and tid.isdecimal(), "Missing regulation identity")
    (peep,) = src.glob(f"regulations/kov/*/*_t{tid}_peep.json")
    chain = Path("amendments") / ("amendments_" + peep.name.removesuffix("_peep.json") + ".json")
    regulation = read(peep)
    result, audit = repair_chain(
        read(src / chain), regulation, xml, (evidence / "amending.xml").read_bytes()
    )
    relative = peep.relative_to(src)
    (dest / relative).parent.mkdir(parents=True)
    save_json(dest / relative, regulation)
    audit["regulation_file"] = relative.as_posix()
    (dest / "amendments").mkdir()
    save_json(dest / chain, result)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        tree = Path(tmp) / "krr_outputs"
        tree.mkdir()
        (tree.parent / "data").symlink_to(src.parent / "data")

        # Path.rglob does not follow nested directory symlinks. Mirror the
        # regulation folders so the builder can still resolve every other act.
        def link_regulation(source, target):
            original = Path(source)
            Path(target).symlink_to(dest / relative if original == peep else original)

        shutil.copytree(src / "regulations", tree / "regulations", copy_function=link_regulation)
        for folder in (Path("."), Path("amendments")):
            (tree / folder).mkdir(exist_ok=True)
            for path in (src / folder).iterdir():
                if path.name in ("amendments", "regulations", "combined_ontology.jsonld"):
                    continue
                replacement = dest / folder / path.name
                (tree / folder / path.name).symlink_to(
                    replacement if replacement.exists() else path
                )
        generate_combined_jsonld(tree)
        (tree / "combined_ontology.jsonld").replace(dest / "combined_ontology.jsonld")
    save_json(work / "repair.json", dict(law=law, amendment=audit))


if __name__ == "__main__":
    build(Path("/work/krr_outputs"), Path("/evidence"), Path("/job"))
