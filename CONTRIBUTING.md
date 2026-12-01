# Contributing to Quique

Thanks for helping. Bug reports, ideas and pull requests are all welcome.

## Before you start

- For anything larger than a small fix, open an issue first so we can agree on
  the approach.
- Never commit real recordings, transcripts, client names or credentials. Tests
  use synthetic data (`--fake` mode) and fixture files only.

## Development setup

Python engine (CI uses Python 3.11):

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; use `source .venv/bin/activate` elsewhere
pip install -r requirements-dev.txt
```

Desktop app (Node 22 and pnpm):

```bash
pnpm --dir desktop install
pnpm --dir desktop dev
```

## Checks

Run these before opening a pull request; CI runs the same ones.

```bash
python -m ruff check .
python -m mypy
python -m unittest discover -s tests

pnpm --dir desktop typecheck
pnpm --dir desktop test
pnpm --dir desktop e2e
```

The end-to-end tests run the engine in `--fake` mode and never reach the network
or any cloud service.

## Pull requests

- Keep each pull request focused on one change and add tests for new behavior.
- Update the README when you change a command, a setting or a workflow.
- By contributing you agree that your work is released under the
  [MIT License](LICENSE).
