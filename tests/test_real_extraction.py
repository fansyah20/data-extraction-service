"""Real extraction tests: end-to-end against the live HubSpot API.

Skipped unless HUBSPOT_TEST_TOKEN is set (use a test account, not production data).
    set HUBSPOT_TEST_TOKEN=pat-...   (PowerShell: $env:HUBSPOT_TEST_TOKEN="pat-...")
    python -m pytest tests/test_real_extraction.py
"""
import os
import time

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture
def real_token():
    token = os.getenv("HUBSPOT_TEST_TOKEN")
    if not token:
        pytest.skip("HUBSPOT_TEST_TOKEN is not set")
    return token


def test_full_extraction_flow(api, real_token):
    # 1. start
    response = api.post("/api/v1/scan/start", {"api_token": real_token}, format="json")
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    # 2. poll status (the job runs inline in tests, but this also works for background runs)
    deadline = time.time() + 120
    status = api.get(f"/api/v1/scan/status/{job_id}").json()
    while status["status"] in ("pending", "in_progress") and time.time() < deadline:
        time.sleep(5)
        status = api.get(f"/api/v1/scan/status/{job_id}").json()
    assert status["status"] == "completed", status.get("error")

    # 3. results
    result = api.get(f"/api/v1/scan/result/{job_id}?limit=10")
    assert result.status_code == 200
    body = result.json()
    assert body["count"] == status["record_count"]
    for record in body["results"]:
        assert set(record) == {"id_from_service", "email", "first_name", "last_name"}
        assert record["id_from_service"]

    # 4. cleanup
    assert api.delete(f"/api/v1/scan/remove/{job_id}").status_code == 204
    assert api.get(f"/api/v1/scan/status/{job_id}").status_code == 404


def test_invalid_token_is_rejected_by_hubspot(api, real_token):  # real_token: skips without network access to a test account
    response = api.post("/api/v1/scan/start", {"api_token": "pat-na1-definitely-not-valid"}, format="json")
    assert response.status_code in (401, 502)  # 502 if there is no network
