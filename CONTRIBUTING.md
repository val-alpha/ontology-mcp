# Contributing to ontology-mcp

Thank you for considering a contribution. This project is held to a high
bar on purpose: every result in it was verified by real execution, and
contributions are expected to keep that guarantee.

## Ground rules

- **Evidence over claims.** Never state that something works without having
  run it. In your pull request description, list the exact commands you ran
  (tests, lint, and any manual check) and their results, including
  failures. If part of your change could not be verified, say so
  explicitly as "not verified" instead of hiding it.
- **Tests required.** New behavior needs a test that fails without it. The
  full suite must pass:

  ```bash
  python -m pytest tests/
  ruff check src tests
  ```

- **Focused pull requests.** One logical change per PR. Fix the
  demonstrated cause, not a guessed symptom.
- **No secrets, ever.** Credentials live in environment variables
  (`METADATA_DATABASE_URL`, `SOURCE_DATABASE_URL`). Never commit, paste, or
  log connection strings with passwords, tokens, or API keys.
- **Read-only source access.** The server never writes to the database
  under analysis; keep it that way.
- **Writing style.** Documentation and commit messages use plain,
  paraphrased prose. Em-dashes (U+2014) are not used in this repository;
  use commas, colons, parentheses, or new sentences instead. CI enforces
  this.
- **Attribution.** This project is inspired by
  [NVIDIA/auto-ontology](https://github.com/NVIDIA/auto-ontology)
  (Apache-2.0). All code here is original; do not copy source files from
  other repositories without keeping their license notices and saying so in
  the PR.

## Development setup

```bash
git clone https://github.com/val-alpha/ontology-mcp.git
cd ontology-mcp
pip install -e ".[dev]"
export METADATA_DATABASE_URL="sqlite:////tmp/ontology.db"
export SOURCE_DATABASE_URL="postgresql://user:pass@localhost:5432/appdb"
python -m pytest tests/ -v
```

The full test suite runs without any external service: metadata lives in a
temporary SQLite file and the end-to-end test builds its own dummy source
database. To try the server against a real database, set the two variables
above and run `python -m ontology_mcp`.

## Pull request process

1. Branch from `main` with a descriptive name.
2. Make your change with tests.
3. Run `ruff check src tests` and `python -m pytest tests/`; both must pass.
4. Describe in the PR: what changed, why, the exact verification you ran,
   and anything left unverified.
5. A maintainer reviews for correctness, evidence, and style before merge.

## Reporting bugs

Open an issue with: what you did, what you expected, what happened, and the
exact command or tool call plus its output. Include versions (Python, OS)
and, with passwords removed, the relevant configuration. Logs that show the
tool's guidance text are especially useful.

## License

By contributing, you agree that your contributions are licensed under the
Apache License 2.0.
