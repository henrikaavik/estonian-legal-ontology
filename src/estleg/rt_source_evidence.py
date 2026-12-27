"""Reconcile legacy RT XML with the separately served act metadata.

The digest binds the reviewed XML (including attachments) to the API response.
Neither a known act number nor a matching title alone authorises an exception.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
from uuid import UUID
from xml.etree import ElementTree as ET

from estleg import riigiteataja_common as rt
from estleg.estleg_common import _XML_MAX_BYTES, parse_xml

EVIDENCE = rt.DATA_DIR / "rt_source_evidence.json"
MAX_WITH_ATTACHMENTS = 512_000_000


class _ActTree(ET.TreeBuilder):
    """Keep the text tree, omitting only the payload of RT's binary files."""

    def __init__(self):
        super().__init__()
        self.in_file = False
        self.remaining = _XML_MAX_BYTES

    def start(self, tag, attrs):
        if self.in_file:
            raise ValueError("Nested markup in RT attachment")
        self.in_file = rt.ln(tag) == "fail" and "failVorming" in attrs
        return super().start(tag, attrs)

    def data(self, data):
        if not self.in_file:
            self.remaining -= len(data.encode())
            if self.remaining < 0:
                raise ValueError("RT text exceeds XML cap")
            super().data(data)

    def end(self, tag):
        self.in_file = False
        return super().end(tag)

    def doctype(self, name, pubid, system):
        raise ValueError("XML DTD/entity declarations are not allowed")


def read_xml(path: Path, expected: str | None = None) -> tuple[ET.Element, str]:
    with path.open("rb") as stream:
        size = path.stat().st_size
        if size > MAX_WITH_ATTACHMENTS or (size > _XML_MAX_BYTES and not expected):
            raise ValueError("Oversized RT XML requires a verified digest")
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if expected and digest != expected:
            raise ValueError(f"XML checksum mismatch: {path.name}")
        stream.seek(0)
        if size <= _XML_MAX_BYTES:
            return parse_xml(stream.read()), digest
        # Only previously reviewed, byte-identical XML may take this path.
        parser = ET.XMLParser(target=_ActTree())
        while block := stream.read(131072):
            parser.feed(block)
        return parser.close(), digest


def evidence(row: dict, root: ET.Element, digest: str, api: dict) -> dict:
    gid, tid = str(row["globaalID"]), str(row["terviktekstID"])
    window = row["kehtivus"]
    fields = {
        "currentId": gid,
        "terviktekstId": tid,
        "title": row["pealkiri"],
        "documentType": row["liik"],
        "entryIntoForce": window.get("algus"),
        "repealDate": window.get("lopp"),
        "status": "KEHTIV",
    }
    for key, value in fields.items():
        if api.get(key) != value:
            raise ValueError(f"RT metadata mismatch: {gid} {key}")
    meta = rt.parse_act_metadata(root)
    actual = meta.get("globalId") or ""
    if actual != gid:
        # Legacy UUID XML has no group ID. Never waive a conflicting numeric GID.
        if meta.get("terviktekstId") or str(UUID(actual)) != actual:
            raise ValueError(f"RT XML redaction mismatch: {gid}")
    title = next(("".join(n.itertext()) for n in root.iter() if rt.ln(n.tag) == "pealkiri"), "")
    if (
        " ".join(title.split()) != " ".join(row["pealkiri"].split())
        or str(meta.get("issuer")).casefold() != row["valjaandja"].casefold()
        or meta.get("documentType") != row["liik"]
        or rt.ln(root.tag) != "oigusakt"
    ):
        raise ValueError(f"RT XML title, type or issuer mismatch: {gid}")
    return {
        "sha256": digest,
        "xmlId": actual,
        "xmlGroup": meta.get("terviktekstId"),
        "metadata": fields,
        "url": rt.build_metadata_url(gid),
    }


def download_pinned(path: Path, gid: str, expected: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / path.name
        with rt.allowed_get(rt.build_xml_url(gid), timeout=180, stream=True) as resp:
            resp.raise_for_status()
            with pending.open("wb") as stream:
                for block in resp.iter_content(131072):
                    if stream.tell() + len(block) > MAX_WITH_ATTACHMENTS:
                        raise ValueError("RT XML exceeds attachment limit")
                    stream.write(block)
        read_xml(pending, expected)
        pending.replace(path)


def load_evidence() -> dict:
    return json.loads(EVIDENCE.read_bytes())


def verified_regulation(path: Path, info: dict, attestation: dict) -> ET.Element:
    """Supply the public search identity to the regulation generator.

    Reconcile the legacy metadata in memory only. Keep the original XML
    bytes and their checksum unchanged for every subsequent verification.
    """
    row = {
        "globaalID": info["gid"],
        "terviktekstID": info["tid"],
        "liik": "määrus",
        "pealkiri": info["pealkiri"],
        "valjaandja": info["valjaandja"],
        "kehtivus": info["kehtivus"],
    }
    root, digest = read_xml(path, attestation["sha256"])
    if evidence(row, root, digest, attestation["metadata"]) != attestation:
        raise ValueError(f"RT evidence mismatch: {info['gid']}")
    for meta in root.iter():
        if rt.ln(meta.tag) != "metaandmed":
            continue
        for child in meta:
            if rt.ln(child.tag) == "globaalID":
                child.text = info["gid"]
            elif rt.ln(child.tag) == "terviktekstiGrupiID":
                child.text = info["tid"]
    return root
