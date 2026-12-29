"""Read the three public EIS tables using their own filter and paging controls."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import re
import time

from bs4 import BeautifulSoup
import requests

from estleg.estleg_common import assert_allowed_http_url

EIS_HOME = "https://eelnoud.valitsus.ee/main"
MAX_BYTES = 64_000_000
PHASES = ("publicConsult", "review", "submission")
_LIST = "m.f0.menu.f1.list"
_FORM = _LIST + ".form."


def _page(session, root=None, action="", path="", parameter=""):
    # EIS uses a stateful form even for public, read-only navigation. Never
    # execute scripts, follow form targets, or persist session data.
    assert_allowed_http_url(EIS_HOME)
    if root is None:
        response = session.get(EIS_HOME, timeout=60, allow_redirects=False)
    else:
        data = {x["name"]: x.get("value", "") for x in root.select("input[type=hidden][name]")}
        data.update(
            araWidgetEventHandler=action, araWidgetEventPath=path, araWidgetEventParameter=parameter
        )
        if path.startswith(_LIST):
            data.update({_FORM + "status": "", _FORM + "type": "", _FORM + "itemsPerPage": "100"})
        time.sleep(0.45)
        response = session.post(EIS_HOME, data=data, timeout=90, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected EIS status {response.status_code}")
    return BeautifulSoup(response.content, "html.parser")


def parse_page(root, phase: str, offset: int) -> tuple[int, list[dict]]:
    text = " ".join(root.stripped_strings)
    count = re.search(r"Näitan:\s*([\d\s]+)-([\d\s]+)\s*\|\s*Kokku:\s*([\d\s]+)", text)
    if not count:
        raise ValueError("Missing EIS pagination")
    first, last, total = [int("".join(x.split())) for x in count.groups()]
    if first != offset + 1 or last != min(total, offset + 100) or not offset < total <= 100000:
        raise ValueError(f"Unexpected EIS window {first}-{last}/{total} at {offset}")
    table = root.select_one("table.data")
    if table is None:
        raise ValueError("Missing EIS table")
    columns = [x.get_text(strip=True) for x in table.select("th")]
    required = {"Pealkiri", "EIS number", "Algatatud", "Staatus", "Liik"}
    if not required.issubset(columns):
        raise ValueError("Unexpected EIS columns")
    items = []
    for tr in table.select("tr"):
        cells = tr.select("td")
        if not cells or tr.select_one("input,select"):
            continue
        row = dict(
            zip(
                columns,
                (" ".join(td.get_text(" ", strip=True).split()) for td in cells),
                strict=True,
            )
        )
        if not row["EIS number"] or not row["Pealkiri"]:
            raise ValueError(f"Incomplete EIS entry in {phase} at {offset + len(items)}")
        items.append(
            {
                "code": row["EIS number"],
                "title": row["Pealkiri"],
                "phase": phase,
                "stage": row["Staatus"],
                "kind": row["Liik"],
                "date": datetime.strptime(row["Algatatud"], "%d.%m.%Y").date().isoformat(),
                "deadline": row.get("Tähtaeg") or None,
            }
        )
    if len(items) != last - offset:
        raise ValueError(f"Missing EIS rows at {offset}")
    return total, items


def fetch_phase(phase: str, *, progress=None) -> list[dict]:
    if phase not in PHASES:
        raise ValueError("Unknown EIS phase")
    with requests.Session() as session:
        home = _page(session)
        if not home.select_one(f'a[onclick*="{phase}More"]'):
            raise ValueError(f"Missing EIS list link for {phase}")
        listing = _page(session, home, phase + "More", "m.f0.menu.f0")
        if not listing.select_one('input[name$=".filter"]'):
            raise ValueError("Missing EIS filter")
        # Clear the default active-only status before requesting 100 rows.
        listing = _page(session, listing, "onClicked", _FORM + "filter")
        listing = _page(session, listing, "onChanged", _FORM + "itemsPerPage")
        result = []
        total = None
        while True:
            size, rows = parse_page(listing, phase, len(result))
            if total is not None and size != total:
                raise ValueError("EIS total changed during download")
            total = size
            result.extend(rows)
            if progress:
                progress(phase, len(result), total)
            if len(result) == total:
                return result
            page = str(len(result) // 100)
            if not any(
                f"ev('jumpToPage','{_LIST}','{page}')" in a["onclick"]
                for a in listing.select("a[onclick]")
            ):
                raise ValueError("Missing EIS next page")
            listing = _page(session, listing, "jumpToPage", _LIST, page)


def fetch_all() -> dict:
    phases = {phase: fetch_phase(phase) for phase in PHASES}
    return {
        "totals": {k: len(v) for k, v in phases.items()},
        "rows": [r for rows in phases.values() for r in rows],
    }


def verified_rows(payload: dict) -> list[dict]:
    rows = payload["rows"]
    totals = payload["totals"]
    if (
        set(totals) != set(PHASES)
        or Counter(r["phase"] for r in rows) != totals
        or not all(totals.values())
    ):
        raise ValueError("Incomplete EIS lists")
    return rows


def import_snapshot(path, day: str) -> dict:
    """Load a trusted operator's complete EIS export for one observation day.

    This is an EstLeg interchange format. Never infer freshness from the
    filename, an email, the portal front page or a partial RSS window.
    """
    import json

    if (
        path.parent.is_symlink()
        or path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > MAX_BYTES
    ):
        raise ValueError("Missing or invalid EIS snapshot")
    payload = json.loads(path.read_bytes())
    if payload.get("as_of") != day or payload.get("source") != EIS_HOME:
        raise ValueError("Unexpected EIS observation date or provenance")
    rows = verified_rows(payload)
    if any(type(n) is not int or not 1 <= n <= 100000 for n in payload["totals"].values()):
        raise ValueError("Invalid EIS totals")
    fields = {"code", "title", "phase", "stage", "kind", "date", "deadline"}
    for row in rows:
        if set(row) != fields or not all(isinstance(row[k], str) for k in fields - {"deadline"}):
            raise ValueError("Invalid EIS fields")
        if not all(row[k].strip() for k in ("code", "title", "stage")) or not (
            row["deadline"] is None or isinstance(row["deadline"], str)
        ):
            raise ValueError("Incomplete EIS row")
        if (
            datetime.strptime(row["date"], "%Y-%m-%d").date().isoformat() != row["date"]
            or row["date"] > day
        ):
            raise ValueError("Invalid EIS date")
    return {"rows": rows, "totals": payload["totals"], "as_of": day, "source": EIS_HOME}
