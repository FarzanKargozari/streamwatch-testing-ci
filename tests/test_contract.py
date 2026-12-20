"""API contract tests with Schemathesis.

Schemathesis reads the OpenAPI spec that FastAPI publishes and generates
requests for every endpoint. Each response is checked against the spec:
no server errors, documented status codes, and response bodies that match
the response models.
"""

import schemathesis
from hypothesis import HealthCheck, settings

from streamwatch import create_app
from tests.helpers import AUTH

APP = create_app(":memory:")
schema = schemathesis.openapi.from_asgi("/openapi.json", APP)


@schema.parametrize()
@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
def test_api_matches_its_openapi_contract(case):
    case.call_and_validate(headers=AUTH)
