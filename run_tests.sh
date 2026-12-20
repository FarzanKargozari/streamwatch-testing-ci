#!/bin/bash
# Run the unit, API, property and contract tests with coverage.
# Writes test-results.xml (JUnit) and coverage.xml (Cobertura) for CI.
# Fails if any test fails or coverage drops below the limit in pyproject.toml.
set -euo pipefail

cd "$(dirname "$0")"
PYTHON="${PYTHON:-.venv/bin/python}"

echo "Starting StreamWatch automated tests..."

"$PYTHON" -m pytest -v \
    --junitxml=test-results.xml \
    --cov \
    --cov-report=term-missing \
    --cov-report=xml:coverage.xml

echo "SUCCESS: All tests passed!"
