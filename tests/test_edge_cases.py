"""Edge case tests: invalid input, wrong states, and failures in the external service."""
from unittest.mock import MagicMock, patch

import pytest

from extraction.exceptions import ExternalServiceError, InvalidTokenError
from extraction.models import ExtractionJob
from extraction.services.external_api import HubSpotClient
from extraction.services.orchestration import hash_token

pytestmark = pytest.mark.django_db

MISSING_ID = "11111111-1111-1111-1111-111111111111"


def start(api, **body):
    return api.post("/api/v1/scan/start", body, format="json")


# --- start: token and body validation ---

@pytest.mark.parametrize("body", [{}, {"api_token": ""}, {"api_token": "short"}, {"api_token": "has spaces in it!"}])
def test_start_rejects_missing_or_malformed_token(api, fake_client, body):
    response = start(api, **body)
    assert response.status_code == 400
    assert "api_token" in response.json()
    fake_client.verify_token.assert_not_called()


def test_start_rejects_unauthorized_token(api, fake_client, token):
    fake_client.verify_token.side_effect = InvalidTokenError()
    response = start(api, api_token=token)
    assert response.status_code == 401
    assert "invalid" in response.json()["detail"].lower()
    assert ExtractionJob.objects.count() == 0


def test_start_rejects_malformed_json(api):
    response = api.generic("POST", "/api/v1/scan/start", "{not json", content_type="application/json")
    assert response.status_code == 400


def test_start_rejects_non_object_body(api):
    response = api.post("/api/v1/scan/start", [1, 2], format="json")
    assert response.status_code == 400


def test_start_succeeds_and_extracts_records(api, fake_client, token):
    response = start(api, api_token=token)
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    status = api.get(f"/api/v1/scan/status/{job_id}").json()
    assert status["status"] == "completed" and status["record_count"] == 3
    assert api.get(f"/api/v1/scan/result/{job_id}").json()["count"] == 3


def test_token_is_never_stored(api, fake_client, token):
    start(api, api_token=token)
    job = ExtractionJob.objects.get()
    assert job.token_hash == hash_token(token) and token not in job.token_hash


# --- unknown, malformed and injected ids ---

@pytest.mark.parametrize("action", ["status", "result", "cancel", "remove"])
def test_unknown_job_id_returns_404(api, action):
    url = f"/api/v1/scan/{action}/{MISSING_ID}"
    method = {"cancel": api.post, "remove": api.delete}.get(action, api.get)
    response = method(url)
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "1;DROP TABLE jobs", "' OR '1'='1", "a" * 300, "%00", "../../etc/passwd"])
def test_malformed_or_injected_ids_never_cause_server_errors(api, bad_id):
    response = api.get(f"/api/v1/scan/status/{bad_id}")
    assert response.status_code in (400, 404)
    assert ExtractionJob.objects.count() == 0


# --- wrong job state ---

@pytest.mark.parametrize("status", ["pending", "in_progress"])
def test_results_for_incomplete_job_return_409(api, job_factory, status):
    job = job_factory(status)
    response = api.get(f"/api/v1/scan/result/{job.id}")
    assert response.status_code == 409
    assert status in response.json()["detail"]


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
def test_cancelling_finished_job_returns_409(api, job_factory, status):
    job = job_factory(status)
    response = api.post(f"/api/v1/scan/cancel/{job.id}")
    assert response.status_code == 409
    assert "cannot be cancelled" in response.json()["detail"]


def test_removing_active_job_returns_409(api, job_factory):
    job = job_factory("in_progress")
    assert api.delete(f"/api/v1/scan/remove/{job.id}").status_code == 409


# --- concurrency ---

def test_duplicate_start_returns_existing_job_id(api, fake_client, job_factory, token):
    running = job_factory("in_progress", token_hash=hash_token(token))
    response = start(api, api_token=token)
    assert response.status_code == 409
    assert response.json()["job_id"] == str(running.id)
    assert ExtractionJob.objects.count() == 1


def test_start_allowed_again_after_job_finishes(api, fake_client, token):
    assert start(api, api_token=token).status_code == 202
    assert start(api, api_token=token).status_code == 202


# --- failures in the external service ---

def test_external_outage_marks_job_failed(api, fake_client, token):
    fake_client.iter_contacts.side_effect = ExternalServiceError("The external API kept failing (HTTP 503).")
    job_id = start(api, api_token=token).json()["job_id"]
    status = api.get(f"/api/v1/scan/status/{job_id}").json()
    assert status["status"] == "failed"
    assert "503" in status["error"]


def test_unexpected_error_marks_job_failed(api, fake_client, token):
    fake_client.iter_contacts.side_effect = RuntimeError("boom")
    job_id = start(api, api_token=token).json()["job_id"]
    status = api.get(f"/api/v1/scan/status/{job_id}").json()
    assert status["status"] == "failed" and status["error"] == "Unexpected error during extraction."


def test_start_returns_502_when_external_api_is_down(api, fake_client, token):
    fake_client.verify_token.side_effect = ExternalServiceError()
    assert start(api, api_token=token).status_code == 502


# --- rate limiting by the external service ---

def _response(status_code, payload=None, headers=None):
    resp = MagicMock(status_code=status_code, headers=headers or {}, ok=status_code < 400)
    resp.json.return_value = payload or {}
    return resp


def test_client_retries_after_rate_limit_then_succeeds():
    page = {"results": [{"id": "9", "properties": {"email": "a@b.co", "firstname": "A", "lastname": "B"}}]}
    with patch("extraction.services.external_api.requests.get") as get, patch(
        "extraction.services.external_api.time.sleep"
    ) as sleep:
        get.side_effect = [_response(429, headers={"Retry-After": "2"}), _response(200, page)]
        batches = list(HubSpotClient().iter_contacts("pat-na1-test-token-0001"))
    assert get.call_count == 2
    sleep.assert_called_once_with(2.0)
    assert batches == [[{"id_from_service": "9", "email": "a@b.co", "first_name": "A", "last_name": "B"}]]


def test_client_gives_up_after_max_retries(settings):
    settings.MAX_RETRIES = 2
    with patch("extraction.services.external_api.requests.get", return_value=_response(429)) as get, patch(
        "extraction.services.external_api.time.sleep"
    ):
        with pytest.raises(ExternalServiceError):
            HubSpotClient().verify_token("pat-na1-test-token-0001")
    assert get.call_count == 3


def test_client_follows_pagination_cursor():
    first = {"results": [{"id": "1", "properties": {}}], "paging": {"next": {"after": "abc"}}}
    second = {"results": [{"id": "2", "properties": {}}]}
    with patch("extraction.services.external_api.requests.get") as get:
        get.side_effect = [_response(200, first), _response(200, second)]
        batches = list(HubSpotClient().iter_contacts("pat-na1-test-token-0001"))
    assert [b[0]["id_from_service"] for b in batches] == ["1", "2"]
    assert get.call_args.kwargs["params"]["after"] == "abc"


def test_client_maps_401_to_invalid_token():
    with patch("extraction.services.external_api.requests.get", return_value=_response(401)):
        with pytest.raises(InvalidTokenError):
            HubSpotClient().verify_token("pat-na1-test-token-0001")
