# Security policy

Quique handles meeting recordings, transcripts and OAuth tokens, so we take
security reports seriously.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Report them
privately through GitHub's
[private vulnerability reporting](https://github.com/Meiklabs/quique/security/advisories/new).

Include the affected version or commit, the steps to reproduce, and the impact you
expect. We will acknowledge the report as soon as we can and keep you informed
until a fix is released.

## Scope

In scope: the Python engine (`core/`, `meik_daemon.py`), the Electron app
(`desktop/`), and the way they store recordings, transcripts, API keys and OAuth
tokens.

Out of scope: vulnerabilities in third-party services (OpenRouter, Supabase,
Google) or in upstream models and libraries; report those to their maintainers.

## Handling your own data

- Keep `.env` out of version control (it is already in `.gitignore`). Use
  `.env.example` as the template.
- Recordings and transcripts are written to `outputs/` on your machine. Treat
  that folder as confidential.
- Summaries send transcript text to the configured provider. Use `--no-summary`
  for fully local processing.
