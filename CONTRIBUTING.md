# Contributing

[Architecture](docs/architecture.md) shows how the parts fit together and which module does what. Read it before changing the code.

## Running the tests

The tests use Home Assistant's own test package, pinned to the Home Assistant version the integration targets. Home Assistant only runs on Linux and macOS, so on Windows run them in Docker:

```
docker build -f Dockerfile.test -t voice-assistant-manager-test .
docker run --rm -v "$PWD:/src" voice-assistant-manager-test
```

On Linux or macOS with Python 3.14.2 or newer you can run them directly. Install ffmpeg too; without it the test that decodes the avatar stream with the real program is skipped:

```
python -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest
```

## Checks

The tests, a linter, a type check and a dependency audit run on your own machine, on the newest Home Assistant only, before a change is pushed. GitHub does not repeat them; the same checks can be started there by hand (Actions > CI > Run workflow).

```
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/mypy
.venv/bin/pip-audit -r requirements-test.txt
.venv/bin/python -m pytest --cov
```

The settings of the linter and the type check are in `pyproject.toml`.

Some tests compare output with a file in `tests/snapshots/`: the replies the two pages get, the prompt the main agent gets (with the reminder rules), the tracking automation the setup guide writes, and the names of the actions and of the commands the pages use. They fail on any change. When a change is intended, update the files and review the difference before committing:

```
VAM_UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_contract_snapshots.py
```

## Licence of contributions

The project is licensed under the GNU Affero General Public License, version 3 or (at your option) any later version (`AGPL-3.0-or-later`, see [LICENSE](LICENSE)). By sending a contribution you agree that it is licensed under the same terms. New source files start with the two lines every existing file has:

```
SPDX-FileCopyrightText: 2026 rodavrow
SPDX-License-Identifier: AGPL-3.0-or-later
```

in that file type's comment syntax.
