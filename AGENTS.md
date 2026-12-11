# Repository guidance

## Layout

- `narwal_client/` is the canonical protocol client used by the tests and development tools.
- `custom_components/narwal/` contains the Home Assistant integration and its bundled client at `custom_components/narwal/narwal_client/`.
- `tests/` covers the client and integration. `tools/` contains protocol capture, decoding, and hardware validation utilities. `docs/` contains the project site and supporting documentation.

## Development checks

- Edit `narwal_client/` first, then copy each changed file into the Home Assistant bundle. Run `python -m pytest tests/test_integration_structure.py` to verify byte-for-byte parity.
- Use Python 3.13. Run `python -W error -m pytest tests/` and `ruff check .` before submitting changes.
- Add regression coverage for behavior changes. Sanitize protocol fixtures and keep real robot addresses, raw captures, and floor plans out of Git.
- Keep dependency declarations consistent across `pyproject.toml`, `requirements*.txt`, and `custom_components/narwal/manifest.json` wherever the same dependency is declared.

## Contribution workflow

- Branch from `master`, keep pull requests focused, and use conventional commit messages. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, hardware validation, and releases.
- Reuse existing logic and keep shared behavior in one place. Remove unused imports, helpers, and branches when replacing code. Keep comments brief and reserve them for protocol quirks, compatibility constraints, and decisions the code cannot explain.
- Keep blocking work off Home Assistant’s event loop. Cancel tasks and close connections on unload.
