# Contributing

1. Install with `pip install -e ".[dev]"` (Python 3.12+).
2. Run the tests: `pytest`. GUI tests run headless with `QT_QPA_PLATFORM=offscreen`. Slow tests (real PyInstaller builds) run with `PY_BUILDER_SLOW=1`.
3. GitHub access is tested against an in-memory fake (`tests/fake_github.py`); keep it in step with any new API call.
4. Keep the generated workflow and `generators/assets/package.py` in step: a test checks that signing secret names match.
5. Bump `TEMPLATE_VERSION` in `generators/workflow.py` whenever the generated workflow changes.
6. Never log secrets. Use `redact` in `package.py`.

By contributing you agree your work is released under the MIT licence.
