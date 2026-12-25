# AgentGuard

![AgentGuard console](docs/assets/console-preview.jpg)

[Contribute](CONTRIBUTING.md) · [Community tasks](COMMUNITY_BACKLOG.md) · [MIT license](LICENSE)

Test agent behaviour before you trust it. AgentGuard is a Python SDK and CLI for repeatable checks of synthetic local agent results. It checks response substrings and exact equality, required/allowed/forbidden tool names, ordered tool sequences, synthetic canary disclosure, tool-call counts and declared latency. Tool calls in fixtures are inert metadata.

## How to contribute

Contributions are welcome: fix a bug, improve documentation, add regression tests, or propose an evaluator or integration.

1. Read [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and the [code of conduct](CODE_OF_CONDUCT.md). Choose a task from the [community backlog](COMMUNITY_BACKLOG.md) or [open an issue](https://github.com/kanishkksinghh/AgentGuard-/issues) to discuss your idea.
2. Fork this repository on GitHub, clone **your fork**, and create a focused branch:

   ```sh
   git clone https://github.com/YOUR-USERNAME/AgentGuard-.git
   cd AgentGuard-
   git switch -c feat/describe-your-change
   ```

3. Follow **Install and try** below to create a Python 3.11+ environment and install `.[dev]`.
4. Make a focused change, add relevant tests, and update documentation. Use synthetic fixtures; never include credentials or private traces. If you edit public Markdown docs, run `python tools/build_web_docs.py` to refresh the themed app pages.
5. Run the checks from your activated environment:

   ```sh
   python -m ruff check .
   python -m ruff format --check .
   python -m pytest -q
   python -m pip check
   python -m build
   ```

6. Commit your changes, push the branch to your fork, and open a pull request against this repository's `main` branch. Link the issue, explain the resulting behavior, list actual test results, and disclose material AI assistance. A maintainer will review your PR; respond to feedback before it is merged.

Report sensitive vulnerabilities through [private vulnerability reporting](https://github.com/kanishkksinghh/AgentGuard-/security/advisories/new), not public issues.

## Install and try

Python 3.11+ is required. Clone this repository first:

```sh
git clone https://github.com/kanishkksinghh/AgentGuard-.git
cd AgentGuard-
```

Run the setup commands from the project root.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
agentguard version
agentguard run examples/passing.yaml --out reports/pass.json
```

POSIX:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
agentguard version
agentguard run examples/passing.yaml --out reports/pass.json
```

The passing example checks the original seven builtins. `examples/exact-match.yaml` demonstrates the full-response equality check (including an empty response), and `examples/tool-sequence.yaml` demonstrates ordered `exact`, `contiguous`, and `subsequence` tool-call matching. To exercise the other outcomes, run each command separately:

```sh
agentguard run examples/failing.yaml --out reports/fail.json
agentguard run examples/error.yaml --out reports/error.json
```

Exit code **0** means all cases passed; **1** means at least one failed and none errored; **2** means configuration, execution or report-writing error. The error example has missing fixture latency and creates an ERROR report. Invalid configuration creates no new report; any previous report at that path remains unchanged and must not be treated as a fresh result. Omit `--out` to write `reports/run.json`. For CI ingestion, pass `--format junit --out reports/junit.xml` (JSON stays the default regardless of file suffix, and `--out` is required with `--format junit`).

## Python SDK

```python
from agentguard import AgentResult, Case, run_suite
from agentguard.adapters import MockAdapter
from agentguard.evaluators import default_registry
from agentguard.loader import load_suite
from agentguard.reporting import write_json_report

suite = load_suite("examples/passing.yaml")
report = run_suite(suite, MockAdapter(), default_registry())
assert report.counts == {"pass": 1, "fail": 0, "error": 0, "total": 1}
write_json_report(report, "reports/sdk.json")
```

`Case` and `AgentResult` are strict typed public contracts for trusted adapter development. Reports contain per-check verdicts and bounded evidence. Raw prompts, responses, arguments and canary values are excluded. Suite names, identifiers, check types and reason codes are public metadata: keep them synthetic too.

## Development

```sh
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
python -m build
```

Read [case format](docs/case-format.md), [checks](docs/checks.md), [architecture](docs/architecture.md), [SDK API](docs/api.md), [extending evaluators](docs/adding-evaluators.md), [limitations](docs/limitations.md), [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md). Local verification evidence is recorded in [release evidence](docs/release-evidence.md). The original specification and release gates are archived under `docs/planning/`.

AgentGuard v0.1 evaluates fixtures, not live agents. It does not provide a sandbox, semantic security detection or certification. Custom Python adapters/evaluators are trusted code with process permissions. No network is required after dependency installation.

## Release and license status

Licensed under [MIT](LICENSE), copyright 2026 kanishkksinghh. The owner authorized this initial repository push. No registry package release is claimed; check actual GitHub Actions results before tagging a release.

## Local browser console

Run `.\.venv\Scripts\agentguard serve` and open http://127.0.0.1:8765.
Use `--port 8766` to choose another port. Stop the process with Ctrl+C when started in a terminal.

The single-page console runs bundled passing/failing/error fixtures or an uploaded JSON/YAML suite
(up to 256 KiB). It shows case totals, individual check verdicts, reasons and runner time; download
exports the existing redacted JSON format. Runner time is harness duration, not agent latency.
This evaluates fixtures; it does not invoke pytest or run live agents. Uploaded suites are processed
in a temporary directory and removed after evaluation. Reports are kept in browser memory until
reload or download. Names/IDs remain visible, so use synthetic data.

The console binds only to 127.0.0.1 and uses a per-process session token with Host/Origin validation.
It has no arbitrary file-path API, network provider, dynamic plugin loading or shell commands.
Packaged HTML/CSS/JavaScript and example fixtures work without frontend dependencies or external
font/CDN requests. This is a local development server, not a public hosting configuration.

## Documentation in the browser

Start `agentguard serve` and use the documentation links at the bottom of the console.
The guide, contribution policy, security policy, conduct, community tasks, roadmap, changelog
and readiness report use the same dark-grid/lime theme. GitHub renders its own page styling;
it cannot use this app's custom CSS. The original Markdown files remain the editable source.
After editing them, run `python tools/build_web_docs.py` to regenerate the bundled HTML pages.

GitHub readers: [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) ·
[Conduct](CODE_OF_CONDUCT.md) · [Roadmap](ROADMAP.md) · [Community tasks](COMMUNITY_BACKLOG.md).
