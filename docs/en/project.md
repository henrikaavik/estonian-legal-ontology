# Contributing, versioning and security

[Eesti keeles](../et/project.md) · [Home](../../README.en.md) · [Handbook](../README.en.md)

## Proposing a correction

1. Search [GitHub Issues](https://github.com/henrikaavik/estonian-legal-ontology/issues) first. For public defects, include the identifier, date, official source, expected result and actual result.
2. Use a topic branch. Fix the generator or the reviewed rule. Manual edits to the combined file are overwritten on rebuild. Include a regression test for bug fixes.
3. In the pull request describe query impact and checks performed. The maintainer reviews changes. Public model changes need prior discussion and a release note.

## Editing this handbook

The Estonian home is `README.md` and the English home is `README.en.md`. The indexes under `docs/` follow the same convention. Add each topic with identical filenames under `docs/et/` and `docs/en/`. Data statements keep the paths `docs/ANDMED.et.md` and `docs/ANDMED.en.md`.

Link each page from both indexes and start it with links to its counterpart, home and handbook. Update both languages in the same pull request. Check commands, URLs and figures against their source. Date measurements and distinguish the running service, repository and future plans.

```bash
python3 -m pip install -e ".[dev]" -c constraints.txt
python3 -m pytest -q tests/test_handbook.py tests/test_public_surface_docs.py
```

For code changes also run `make lint` and `python3 -m pytest -q`. Data releases additionally require freshness, parity and SHACL checks. Exclude data exports, keys and local configuration from documentation changes.

## Versions and support

Removing a stable term requires a published replacement and a transition covering at least one minor release and six months. Removal occurs in a major release. Derived values can change on each build. Fixes target the latest minor release of the current major. The previous major receives security fixes for six months.

## Security and personal data

Use **Security → Report a vulnerability** on GitHub where available. Otherwise open an issue titled **Security contact request** without details. Continue privately following the [security policy](../../SECURITY.md). Never post a key, personal data or sensitive query.

### Technical references and policies

[Contributing](../../CONTRIBUTING.md) · [Governance](../../GOVERNANCE.md) · [Release notes](../RELEASE_NOTES.md) · [Build guide](../RELEASE.md) · [Tests](../../tests/README.md) · [SHACL](../../shacl/README.md)

---

Next → [Past reviews and plans](archive.md)
