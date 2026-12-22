# Releasing Py Builder

Py Builder builds itself (it has its own `packager.toml`).

1. Update the version in `pyproject.toml` and `packager.toml`.
2. Run `pytest` and `python scripts/notices.py > THIRD_PARTY_NOTICES.md`.
3. Run Py Builder on its own folder, targeting all four systems. Collect the `.deb` and `.exe`.
4. Install each on a clean machine (Linux Mint 21.x, Windows 10/11) and check it starts and uninstalls cleanly.
5. Publish a GitHub release with the installers and their SHA-256 sums. Consider GitHub artifact attestations for provenance.

## Signing Py Builder's own releases

Py Builder's own installers are unsigned until the maintainer has credentials. Free signing for open-source projects is available from the **SignPath Foundation**; apply at signpath.org with the repository URL and licence. Do not use anyone else's identity.
