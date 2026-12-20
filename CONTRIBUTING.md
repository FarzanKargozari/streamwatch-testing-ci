# Contributing

Thanks for your interest in StreamWatch! This is a small project, so the process is simple.

## Set up

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m playwright install chromium   # once, for the browser tests
```

## Before you open a pull request

1. Create a branch from `main`.
2. Add or update tests for any change in behavior. Tests live in `tests/`, grouped by area; shared fixtures are in `tests/conftest.py`. A bug fix starts with a test that fails without the fix.
3. Make sure everything passes:

   ```bash
   ruff check .
   black --check .
   bash run_tests.sh   # fails below 95% coverage
   pytest -m e2e       # browser tests, if you changed the dashboard
   ```

4. Add a line to the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md), and update [TEST_PLAN.md](TEST_PLAN.md) if a requirement, risk or defect changed.
5. Open a pull request. The template asks how the change was tested.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/):

| Prefix | Use it for |
|---|---|
| `feat:` | a new feature |
| `fix:` | a bug fix |
| `test:` | tests only |
| `docs:` | documentation only |
| `refactor:` | code changes that do not change behavior |
| `ci:` | GitHub Actions or Jenkins changes |
| `chore:` | tooling, dependencies, repo housekeeping |

Example: `fix: return 404 when a stream has no readings`

## Dependencies

All versions are pinned. Runtime packages go in `requirements.txt` (these are installed in the Docker image). Test and tooling packages go in `requirements-dev.txt`.
