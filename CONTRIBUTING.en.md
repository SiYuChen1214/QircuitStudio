# Contributing

[繁體中文](CONTRIBUTING.md)

Issues and pull requests are welcome. Before you start, please read these documents.

1. [ARCHITECTURE.md](ARCHITECTURE.md) covers the architecture, data model, and architectural rules.
2. [TESTING.md](TESTING.md) explains how to run tests and what tolerances to use.
3. [CONVENTIONS.md](CONVENTIONS.md) covers naming, i18n, and commit message format.

## Development environment (Windows)

Use Python 3.12.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
```

Activate `.venv` before running these test commands.

| Purpose | Command |
| --- | --- |
| Quick tests (about 2900 tests, about 2 minutes, no GUI) | `python -m pytest -m "not slow and not gui" -q` |
| GUI tests (about 1705 tests, requires Qt, offscreen in PowerShell) | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| All tests (4642 tests) | `python -m pytest` |

On Linux and macOS, run offscreen GUI tests with `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q`. The `-m "not slow"` selection still includes all GUI tests and takes about 73 minutes on CI.

## Before submitting

- Make sure `ruff format .` and `ruff check .` both pass.
- Add tests for new features. For changes involving calculations, compare the results with native Qiskit.
- Add UI strings to both `qcs/app/i18n/zh_TW.json` and `en.json` using the same keys.
- Keep Qt imports out of `qcs/core` and `qcs/app`.
- Use `<type>(<scope>): <summary>` for commit messages (feat, fix, docs, test, refactor, chore).

## License

By submitting a contribution, you agree to release it under the [MIT license](LICENSE).
