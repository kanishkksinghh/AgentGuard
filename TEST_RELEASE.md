# Verification map

See [bounded parser property tests](docs/parser-property-tests.md) for deterministic
seeds, resource limits and failure reproduction when running the development suite.

The unchanged mandatory acceptance specification is [planning TEST_RELEASE](docs/planning/TEST_RELEASE.md). Executed results are in [release evidence](docs/release-evidence.md) and [final report](FINAL_REPORT.md).

Run from the main root using the local virtual environment:

```powershell
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m pytest -o addopts= -q
.\.venv\Scripts\agentguard version
.\.venv\Scripts\agentguard run examples/passing.yaml --out reports/pass.json
.\.venv\Scripts\agentguard run examples/failing.yaml --out reports/fail.json
.\.venv\Scripts\agentguard run examples/error.yaml --out reports/error.json
.\.venv\Scripts\python -m pip check
.\.venv\Scripts\python -m build
```

Run each example separately; expected native exit statuses are 0, 1, 2. PowerShell exposes each via `$LASTEXITCODE`; do not confuse shell-wrapper status with native status. The clean wheel check must use a separate virtual environment and run outside the checkout without PYTHONPATH.
