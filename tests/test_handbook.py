"""Navigation, executable examples and dated figures in the bilingual handbook."""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
HOMES = (ROOT / "README.md", ROOT / "README.en.md")
INDEXES = (DOCS / "README.md", DOCS / "README.en.md")
DATA = (DOCS / "ANDMED.et.md", DOCS / "ANDMED.en.md")
TOPICS = sorted({p.name for lang in ("et", "en") for p in (DOCS / lang).glob("*.md")})
PAIRS = [HOMES, INDEXES, DATA, *((DOCS / "et" / name, DOCS / "en" / name) for name in TOPICS)]
PEER = {a: b for x, y in PAIRS for a, b in ((x, y), (y, x))}


def _links(page: Path, text: str) -> list[Path | str]:
    targets: list[Path | str] = []
    for url in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
        parts = urlsplit(url)
        if parts.scheme:
            assert parts.scheme == "https", page
            targets.append(url)
        else:
            local = (page.parent / parts.path).resolve()
            assert local.is_relative_to(ROOT) and local.exists(), f"{page}: {url}"
            targets.append(local)
    return targets


@pytest.mark.parametrize("et,en", PAIRS, ids=[et.relative_to(ROOT).as_posix() for et, _ in PAIRS])
def test_language_pair(et: Path, en: Path) -> None:
    pages = (et, en)
    texts = []
    links = []
    for i, page in enumerate(pages):
        text = page.read_text(encoding="utf-8")
        texts.append(text)
        assert text.startswith("# ")
        nav = _links(page, text.splitlines()[2])
        assert nav[0] == pages[1 - i]
        for target in (HOMES[i], INDEXES[i]):
            assert page == target or target in nav
        index = INDEXES[i]
        if page != index:
            assert page in _links(index, index.read_text(encoding="utf-8"))
        links.append(_links(page, text))

    # Topic links must stay in the selected language. Both editions must
    # reach the same references, even if a translation changes their order.
    assert Counter(PEER.get(t, t) for t in links[0]) == Counter(links[1])
    for i, targets in enumerate(links):
        other = {pair[1 - i] for pair in PAIRS}
        assert other.intersection(targets) == {pages[1 - i]}
    blocks = [re.findall(r"^```(?!mermaid)(\w+\n.*?)^```", s, re.M | re.S) for s in texts]
    assert blocks[0] == blocks[1]
    assert texts[0].count("```mermaid") == texts[1].count("```mermaid")
    assert texts[0].count("\n## ") == texts[1].count("\n## ")


def test_service_and_local_tool_catalogues() -> None:
    tree = ast.parse((ROOT / "mcp_server/estleg_mcp/server.py").read_text(encoding="utf-8"))
    local = {
        fn.name
        for fn in tree.body
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        if any(isinstance(d, ast.Name) and d.id == "tool" for d in fn.decorator_list)
    }
    hosted = local | {"source_status", "search_source_records", "get_rt_provision"}
    signatures = []
    for i, lang in enumerate(("et", "en")):
        tools = (DOCS / lang / "tools.md").read_text(encoding="utf-8")
        signatures.append(re.findall(r"^\| `(\w+\(.*?\))` \|", tools, re.M))
        assert len(signatures[i]) == len(hosted) == 27
        assert {s.split("(")[0] for s in signatures[i]} == hosted
        for path in (HOMES[i], DOCS / lang / "access.md"):
            text = path.read_text(encoding="utf-8")
            for value in (
                "https://estleg.ee/",
                "https://mcp.estleg.ee/mcp",
                "source_status()",
                "Streamable HTTP",
                "Bearer",
                "Ava võti",
            ):
                assert value in text
    assert signatures[0] == signatures[1]


def test_index_dates_and_regulation_counts() -> None:
    for lang, page in zip(("et", "en"), DATA, strict=True):
        text = page.read_text(encoding="utf-8")
        table, details = text.split("<details>", 1)
        entries = json.loads(details.split("```json\n", 1)[1].split("```", 1)[0])["corpora"]
        for item in entries:
            if item["key"] in {"riigikohus-full-text", "eurlex-in-force"}:
                continue
            count = f"{item['count']:,}"
            if lang == "et":
                count = count.replace(",", " ")
            row = next(
                line for line in table.splitlines() if f"| {count} | {item['stamp']} |" in line
            )
            if item["key"].startswith("regulations-"):
                index = json.loads((ROOT / item["index"]).read_text(encoding="utf-8"))
                active = f"{index['activeRegulations']:,}"
                assert (active.replace(",", " ") if lang == "et" else active) in row


def test_documented_build_order_and_dependencies() -> None:
    from estleg.run_all_integration import COMMITTED_INPUTS, STEPS, validate_dag

    order = validate_dag(STEPS, COMMITTED_INPUTS)
    steps = {step["name"]: step for step in STEPS}
    release = (DOCS / "RELEASE.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| (\d+) \| (\w+) \| `([^`]+)`[^|]*\| ([^|]+) \| (.*) \|$",
        release,
        re.MULTILINE,
    )
    assert [row[2] for row in rows] == order
    for i, (number, tier, name, deps, outputs) in enumerate(rows, start=1):
        step = steps[name]
        assert int(number) == i
        assert tier == step.get("tier", "enrichment")
        indices = sorted(order.index(d) + 1 for d in step["depends_on"])
        assert deps == (", ".join(map(str, indices)) or "—")
        assert re.findall(r"`([^`]+)`", outputs) == step["writes"]

    for filename, phrase in (
        ("et/updates.md", f"{len(order)} sammu"),
        ("en/updates.md", f"{len(order)} steps"),
        ("ARCHITECTURE.md", f"{len(order)} steps"),
        ("OPERATOR_RUNBOOK.md", f"{len(order)}-step"),
        ("eesti-oigusontoloogia-ulevaade.html", f"{len(order)}-sammuline"),
    ):
        assert phrase in (DOCS / filename).read_text(encoding="utf-8")
