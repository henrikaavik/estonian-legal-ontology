"""Reviewed CURIA references that cannot be inferred safely from a number alone.

Each key is a public document identifier. For the evidence and verification
procedure see docs/DRAFT_LIFECYCLE.md. No body text or party names are stored.
"""

from __future__ import annotations

# Body references checked against the directive's title, subject, date or OJ
# citation. In particular 2002/12 is correct in the life assurance cases.
BODY_REFERENCES = {
    "31966L0403": ("62011CC0059", "62011CJ0059", "62016CC0528"),
    "31969L0208": ("62011CC0059", "62011CJ0059", "62016CC0528"),
    "31971L0160": ("61990CC0042", "61990CJ0042"),
    "31973L0403": ("61990CC0048",),
    "31974L0062": ("61990CC0042", "61990CJ0042"),
    "31974L0378": ("61987CO0065",),
    "31975L0084": ("62007CJ0447",),
    "31975L0273": ("62019CC0063", "62019CJ0063"),
    "31979L0174": ("61990CC0048",),
    "31980L1101": ("61993CC0315",),
    "31981L0006": ("61990CC0048",),
    "31981L0853": ("61989CC0011",),
    "31981L1060": ("61990CC0048",),
    "31983L0371": ("62001CJ0290",),
    "31983L0648": ("61985CC0235",),
    "31984L0529": ("61993CC0303", "61993CJ0303"),
    "31985L0007": ("61992CC0285", "61993CC0144", "61998CJ0101"),
    "31985L0580": ("61991CC0186",),
    "31986L0197": ("61992CC0285", "61993CC0144", "61996CC0385", "61998CC0366"),
    "31986L0364": ("62000CC0115", "62017CC0127"),
    "31987L0405": ("62001CJ0030",),
    "31987L0486": ("62000CC0293",),
    "31988L0315": ("61999CJ0003",),
    "31988L0593": ("61998CJ0465", "62008CJ0366"),
    "31989L0647": ("61993CC0484", "61999TJ0228"),
    "31990L0656": ("61995CC0262", "61995CJ0262"),
    "31991L0072": (
        "61992CC0285", "61993CC0017", "61993CC0144", "61996CC0385", "61997CC0383", "61997CJ0383",
    ),
    "31992L0087": ("62000CC0166", "62000CJ0166"),
    "31992L0121": ("61999TJ0228",),
    "31993L0004": ("61992CC0331",),
    "31993L0080": ("61995CJ0262",),
    "31993L0102": ("61993CC0017", "61993CC0144", "61996CC0385", "61998CJ0366"),
    "31994L0018": ("62005CJ0430",),
    "31994L0021": ("61998CJ0376",),
    "31994L0073": ("61994TJ0266", "61997TO0238"),
    "31996L0094": ("61999CC0512",),
    "32002L0012": ("62019CC0235", "62019CJ0235"),
}

# (document, evidence channel, erroneous CELEX, resolved CELEX).
# Each correction is confirmed by the document's CELLAR work_cites_work
# relation except footnote 26 of C-314/12, verified in German and in the
# cited opinion 62011CC0173, point 58. These are never global replacements.
CORRECTIONS = (
    ("61986CJ0307", "full-text", "31976L0013", "31976L0135"),  # navigation licences
    ("61985CJ0054", "full-text", "31976L0117", "31979L0117"),  # plant protection
    ("62007CC0466", "full-text", "31977L0178", "31977L0187"),  # transfer of undertakings
    ("61985CC0158", "full-text", "31982L0177", "31981L0177"),  # export procedures
    ("61998CC0314", "full-text", "31983L0089", "31983L0189"),  # technical standards
    ("62002CJ0157", "full-text", "31983L0089", "31993L0089"),  # road charges
    ("61988CJ0369", "full-text", "31985L0342", "31985L0432"),  # pharmacy
    ("61990CJ0062", "full-text", "31985L0342", "31985L0432"),
    ("62007CJ0187", "title-regex", "31991L0620", "31991L0629"),  # calves
    ("61998CJ0296", "full-text", "31992L0094", "31992L0049"),  # non-life insurance
    ("62001CC0059", "full-text", "31992L0094", "31992L0049"),
    ("62012CC0314", "full-text", "31996L0006", "31996L0009"),  # database re-utilisation
    ("61999CJ0232", "full-text", "31996L0013", "31993L0016"),  # doctors
    ("62002CJ0010", "full-text", "31996L0013", "31993L0016"),
    ("62018CC0620", "full-text", "31996L0017", "31996L0071"),  # posted workers
    ("62018CC0626", "full-text", "31996L0017", "31996L0071"),
    ("62012CC0556", "full-text", "32002L0012", "32002L0019"),  # network access
    ("62012CC0475", "title-regex", "32002L0012", "32002L0021"),  # telecom framework
    ("62012CJ0475", "title-regex", "32002L0012", "32002L0021"),
)


def _by_document() -> dict[str, set[str]]:
    targets: dict[str, set[str]] = {}
    for directive, decisions in BODY_REFERENCES.items():
        for decision in decisions:
            targets.setdefault(decision, set()).add(directive)
    for decision, _, _, directive in CORRECTIONS:
        targets.setdefault(decision, set()).add(directive)
    return targets


BY_DOCUMENT = _by_document()
TITLE_ERRORS = {
    (doc, old) for doc, method, old, _ in CORRECTIONS if method == "title-regex"
}
