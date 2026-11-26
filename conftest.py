import os
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from extraction.models import ExtractedRecord, ExtractionJob
from extraction.services.orchestration import hash_token

TOKEN = "pat-na1-test-token-0001"
SAMPLE_BATCHES = [
    [
        {"id_from_service": "1", "email": "ada@acme.io", "first_name": "Ada", "last_name": "Lovelace"},
        {"id_from_service": "2", "email": "alan@acme.io", "first_name": "Alan", "last_name": "Turing"},
    ],
    [{"id_from_service": "3", "email": "grace@navy.mil", "first_name": "Grace", "last_name": "Hopper"}],
]


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def token():
    return TOKEN


@pytest.fixture
def job_factory(db):
    """Create a job directly in the database (seeded data)."""

    def make(status="pending", records=0, **overrides):
        fields = {"status": status, "token_hash": hash_token(os.urandom(8).hex()), "record_count": records}
        fields.update(overrides)
        job = ExtractionJob.objects.create(**fields)
        ExtractedRecord.objects.bulk_create(
            ExtractedRecord(
                job=job,
                id_from_service=str(i),
                email=f"user{i}@example.com",
                first_name=f"First{i}",
                last_name=f"Last{i}",
            )
            for i in range(records)
        )
        return job

    return make


@pytest.fixture
def fake_client():
    """Replace the third-party client so no network calls are made."""
    with patch("extraction.services.orchestration.HubSpotClient") as client_class:
        client = client_class.return_value
        client.verify_token.return_value = None
        client.iter_contacts.side_effect = lambda token: iter(SAMPLE_BATCHES)
        yield client
