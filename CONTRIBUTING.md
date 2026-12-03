# Contributing

Thanks for your interest in StreamWatch! This is a small project, so the process is simple.

## Set up

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## Before you open a pull request

1. Create a branch from `main`.
2. Add or update tests for any change in behavior.
3. Make sure everything passes:

   ```bash
   ruff check .
   black --check .
   bash run_tests.sh
   ```

4. Add a line to the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md).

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
