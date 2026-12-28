"""Public data guidance, links, runbook, permissions and audience navigation."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
KRR = REPO / "krr_outputs"
ANDMED = DOCS / "ANDMED.et.md"
OVERVIEW = DOCS / "eesti-oigusontoloogia-ulevaade.html"
RUNBOOK = DOCS / "OPERATOR_RUNBOOK.md"
README = REPO / "README.md"
PAGES_WORKFLOW = REPO / ".github" / "workflows" / "pages.yml"
PAGES_URL = (
    "https://henrikaavik.github.io/estonian-legal-ontology/"
    "eesti-oigusontoloogia-ulevaade.html"
)
COUNTS_MARKER = "<!-- estleg:andmed-counts -->"
VERSION_IRI = "https://w3id.org/estleg/1.0.0"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_andmed_has_required_sections_and_contact() -> None:
    text = _read(ANDMED)
    for heading in (
        "## 2. Katvus",
        "## 3. Allikad",
        "## 4. Värskus",
        "## 5. Ametlik tekst ja tuletatud kihid",
        "## 6. Isikuandmed",
        "## 7. Õigused ja litsents",
        "## 8. Viitamine",
        "## 9. Versioon",
        "## 10. Kontakt",
    ):
        assert heading in text, f"ANDMED.et.md is missing {heading!r}"
    for needle in (
        "artikkel 10",
        "iseseisvaks vastutavaks",
        "CURIA",
        "CC BY 4.0",
        VERSION_IRI,
        "../SECURITY.md",
        "/issues",
        "DATA_PROTECTION.md",
        "DATA_RIGHTS.md",
    ):
        assert needle in text, f"ANDMED.et.md is missing {needle!r}"
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), "no personal mailbox"


def test_andmed_freshness_budgets_match_code() -> None:
    # Read the budgets from source: importing the module pulls in the HTTP
    # client stack, which the unit tier's socket guard flags.
    source = _read(REPO / "src" / "estleg" / "check_rt_staleness.py")
    budgets = source.split("CORPUS_BUDGETS:", 1)[1].split("\n)\n", 1)[0]
    days = {int(v) for v in re.findall(r"max_lag_days=(\d+)", budgets)}
    sla = re.search(r"^SLA_MAX_LAG_DAYS = (\d+)$", source, re.MULTILINE)
    assert sla and days, "could not read the freshness budgets"
    days.add(int(sla.group(1)))
    text = _read(ANDMED)
    for value in days:
        assert f"{value} päeva" in text, f"budget {value} d missing from ANDMED.et.md"


# --------------------------------------------------------------------------
# HTML overview
# --------------------------------------------------------------------------


def test_overview_has_new_sections() -> None:
    text = _read(OVERVIEW)
    for anchor in ("litsents", "isikuandmed", "viitamine", "versioon"):
        assert f'id="{anchor}"' in text, f"overview lacks section #{anchor}"
    lower = text.lower()
    for needle in ("cc by 4.0", "gdpr", "riigikohus", "curia", "1.0.0", VERSION_IRI):
        assert needle.lower() in lower, f"overview lacks {needle!r}"
    for doc in ("ANDMED.et.md", "DATA_PROTECTION.md", "DATA_RIGHTS.md"):
        assert doc in text, f"overview does not link {doc}"


@pytest.mark.parametrize("language", ["et", "en"])
def test_readme_starts_with_audience_router(language: str) -> None:
    page = README if language == "et" else REPO / "README.en.md"
    lines = _read(page).splitlines()
    title = "Eesti õigusontoloogia" if language == "et" else "Estonian Legal Ontology"
    assert lines[0] == f"# EstLeg · {title}"
    router = "\n".join(lines[:15])
    assert f"docs/ANDMED.{language}.md" in router
    for topic in ("access", "tools", "updates", "local", "operations", "project", "privacy"):
        assert f"docs/{language}/{topic}.md" in router
    for guide, references in {
        "project": ("GOVERNANCE.md", "SECURITY.md", "RELEASE_NOTES.md"),
        "local": ("API_GUIDE.md", "mcp_server/README.md"),
        "operations": ("OPERATOR_RUNBOOK.md",),
    }.items():
        text = _read(DOCS / language / f"{guide}.md")
        for ref in references:
            assert ref in text
    assert PAGES_URL not in _read(page)
    assert "eesti-oigusontoloogia-ulevaade.html" in _read(page)


@pytest.mark.parametrize("page", [README, REPO / "README.en.md"])
def test_readme_no_longer_carries_operator_commands(page: Path) -> None:
    text = _read(page)
    assert "htmlpreview.github.io" not in text
    for command in (
        "generate_all_laws.py --refresh",
        "generate_all_laws.py --from-manifest",
        "generate_regulations.py --refresh",
        "python3 scripts/generate_eu_court_decisions.py",
        "python3 scripts/extract_cross_references.py",
        "python3 scripts/generate_similarity_index.py",
    ):
        assert command not in text, f"README still carries operator command {command!r}"
    anchor = '<a id="refreshing-data">' if page == README else "## Refreshing Data"
    assert anchor in text, "keep the anchor other docs link to"


def test_runbook_names_current_entry_points() -> None:
    text = _read(RUNBOOK)
    for entry in (
        "generate_all_laws.py",
        "generate_regulations.py",
        "generate_draft_legislation.py",
        "generate_court_decisions.py",
        "generate_lower_court_decisions",
        "generate_eu_legislation.py",
        "generate_eu_court_decisions.py",
        "generate_rt_act_kinds.py",
        "screen_court_personal_data.py",
        "run_all_integration.py",
        "build_release_assets.py",
        "validate_all.py",
        "shacl_validate_all.py --all",
        "validate_seadusloome_sync.py",
        "check_rt_staleness.py",
        "/public-api/api/v1/akt/",
        "riigiteataja_common.py",
    ):
        assert entry in text, f"runbook lacks {entry!r}"
    for script in re.findall(r"python3 scripts/([a-z0-9_]+\.py)", text):
        assert (REPO / "scripts" / script).is_file(), f"runbook names missing scripts/{script}"
    for module in re.findall(r"python3 -m estleg\.([a-z0-9_]+)", text):
        assert (REPO / "src" / "estleg" / f"{module}.py").is_file(), module


def test_runbook_flags_exist_in_parsers() -> None:
    """Every ``--flag`` the runbook passes to a generator is a real option."""
    text = _read(RUNBOOK)
    for script, args in re.findall(r"python3 scripts/([a-z0-9_]+)\.py([^\n#]*)", text):
        source = REPO / "src" / "estleg" / f"{script}.py"
        if not source.is_file():
            continue
        code = _read(source)
        for flag in re.findall(r"(--[a-z][a-z0-9-]*)", args):
            assert f'"{flag}"' in code, f"{script}.py has no {flag} option"


# --------------------------------------------------------------------------
# Pages workflow
# --------------------------------------------------------------------------


def test_pages_workflow_is_pinned_and_scoped() -> None:
    text = _read(PAGES_WORKFLOW)
    for action in (
        "actions/configure-pages",
        "actions/upload-pages-artifact",
        "actions/deploy-pages",
    ):
        assert re.search(rf"uses: {action}@[0-9a-f]{{40}} # v\d+\.\d+\.\d+", text), (
            f"{action} must be pinned by full SHA with a version comment"
        )
    for uses in re.findall(r"uses: (\S+)", text):
        assert re.search(r"@[0-9a-f]{40}$", uses), f"unpinned action {uses}"
    assert "pages: write" in text and "id-token: write" in text
    assert "workflow_dispatch" in text and '"docs/**"' in text
    assert "Settings -> Pages" in text, "header must name the maintainer-only setting"
