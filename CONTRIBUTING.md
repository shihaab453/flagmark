# Contributing

Thanks for helping. FlagMark aims to stay small, offline and
domain-agnostic, so a few ground rules keep it that way.

## Set up

Contributing uses a source checkout with editable installs. Published `flagmark`
and `flagmark-*` packages are for using FlagMark, not for running this test suite.

```bash
python -m venv .venv
# activate it (Windows: .venv\Scripts\Activate.ps1, macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"
pip install -e ./packages/runevidence-hydra
pip install -e ./packages/runevidence-mlflow
pip install -e ./packages/runevidence-tensorboard
pip install -e ./packages/runevidence-sacred
pip install -e ./packages/runevidence-keras
pip install -e ./packages/runevidence-lightning
pip install -e ./packages/runevidence-wandb
python -m pytest
```

Each adapter's tests skip when that adapter package is not installed, so install
all seven to run the same suite as CI. The editable install keeps the `flagmark`,
`runevidence` and `rungraph` commands pointed at this checkout.

## Continuous integration

A push to `main` and every pull request run
[.github/workflows/ci.yml](.github/workflows/ci.yml). The
`main-pr-ci-guardrails` branch ruleset requires exactly six `pytest` contexts
before a pull request can merge:

- `pytest (ubuntu-latest, Python 3.10, latest deps)`
- `pytest (ubuntu-latest, Python 3.14, latest deps)`
- `pytest (windows-latest, Python 3.10, latest deps)`
- `pytest (windows-latest, Python 3.14, latest deps)`
- `pytest (ubuntu-latest, Python 3.10, minimum deps)`
- `pytest (windows-latest, Python 3.10, minimum deps)`

The minimum-dependency contexts install the version floors in
[.github/constraints-minimum.txt](.github/constraints-minimum.txt)
(`pydantic` 2.6.0 and `PyYAML` 6.0). The matrix also includes an additional,
non-required `pytest (macos-latest, Python 3.12, latest deps)` entry. The other
workflow jobs are not required contexts: `scale memory (advisory)`,
`packaging (advisory)`, `wheel smoke (advisory)`, `durability mutations`,
`mutation proofs (advisory)` and `public text (advisory)`. The last two run only
on pull requests. A red advisory job is still visible and should be fixed or
explained, even though only the six required contexts block merge. Python 3.14
with the pinned minimum versions, Python 3.11 and Python 3.13 are not directly
tested; they are not declared unsupported. macOS is tested on Python 3.12 only,
in the non-required matrix entry. If you raise a version floor in a
`pyproject.toml`, update `.github/constraints-minimum.txt` too.

CI does a regular (non-editable) install from the checkout into a fresh
environment, then installs all seven adapter packages. It does not install the
published PyPI packages. To check a change the same way before pushing:

```bash
python -m venv /tmp/ci-venv          # any new, empty folder
/tmp/ci-venv/bin/python -m pip install ".[dev]"   # Windows: \tmp\ci-venv\Scripts\python.exe
/tmp/ci-venv/bin/python -m pip install ./packages/runevidence-hydra ./packages/runevidence-mlflow ./packages/runevidence-tensorboard ./packages/runevidence-sacred ./packages/runevidence-keras ./packages/runevidence-lightning ./packages/runevidence-wandb
/tmp/ci-venv/bin/python -m pytest
```

To reproduce a minimum-dependency context, add
`-c .github/constraints-minimum.txt` to both `pip install` commands on Python
3.10. The workflow also verifies that those exact `pydantic` and `PyYAML`
versions are installed.

On Linux and macOS one test is skipped: it checks a wrong-case path, which
only resolves on a case-insensitive filesystem such as Windows. With
Pydantic older than 2.11 (the minimum-dependency jobs), the byte-exact
schema test is skipped as well; a semantic schema comparison still runs.
After changing the models, regenerate the committed schema with Pydantic
2.11 or newer: `flagmark experiment schema -o schema/runevidence.schema.json`.

## Ground rules

- **No domain vocabulary in core.** `src/runevidence` must work for any ML
  field. Tool- or domain-specific logic belongs in an adapter package
  ([docs/adapters.md](docs/adapters.md)).
- **Never execute or deserialize experiment files.** Hash bytes, parse JSON.
- **Offline.** No network calls anywhere, including tests.
- **Finding codes are a public API.** Never rename or repurpose one; add a new
  code instead, and document it in the CLI reference table.
- **Schema changes** go through `src/runevidence/models.py`; then regenerate
  the committed schema with `flagmark experiment schema -o schema/runevidence.schema.json`
  (a test fails if you forget).
- **Fixtures are byte-exact.** Files under `examples/` and `tests/data/` are
  marked `-text` in `.gitattributes` so line endings never change their hashes.
  If you edit one, re-record it with `flagmark experiment rehash examples/<name> <artifact-id>`.
- **Tests must pass on Windows, macOS and Linux.** Use `pathlib`, and
  `tmp_path` for anything you write.

## Good first contributions

Check the open issues before starting, and describe the workflow you ran and
what you observed. Useful contributions include:

- Fix a documentation error, stale current-state claim or broken link, with the
  source or command that shows the correct behaviour.
- Add a focused regression test for a reproducible bug, confusing error message
  or false-clean risk, with a minimal fixture.
- Add an adapter for a tool you use as a separate package, following
  [docs/adapters.md](docs/adapters.md), or improve coverage for a local layout an
  existing adapter already claims to support.
- Help qualify a platform or Python version the CI matrix does not test
  directly (for example Python 3.11, Python 3.13 or a Windows workflow), and
  report the exact commands and results. Do not claim parity for a bound that
  still fails closed.

Features already delivered, including `author-batch`, `claim-review`,
`assurance`, directory artifacts and the Celeste-RL tutorial, are not first
contributions.
