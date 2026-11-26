"""Seeded data tests: internal API logic against pre-populated database rows."""
import pytest

pytestmark = pytest.mark.django_db


def test_status_matches_seeded_job(api, job_factory):
    job = job_factory("completed", records=3)
    body = api.get(f"/api/v1/scan/status/{job.id}").json()
    assert body["job_id"] == str(job.id)
    assert body["status"] == "completed"
    assert body["record_count"] == 3
    assert set(body) >= {"start_time", "end_time", "created_at", "error"}


def test_result_returns_seeded_records(api, job_factory):
    job = job_factory("completed", records=3)
    response = api.get(f"/api/v1/scan/result/{job.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert body["results"][0] == {
        "id_from_service": "0",
        "email": "user0@example.com",
        "first_name": "First0",
        "last_name": "Last0",
    }


def test_result_pagination_respects_limit_and_offset(api, job_factory):
    job = job_factory("completed", records=12)
    first = api.get(f"/api/v1/scan/result/{job.id}?limit=5").json()
    assert first["count"] == 12 and len(first["results"]) == 5 and first["next"]
    last = api.get(f"/api/v1/scan/result/{job.id}?limit=5&offset=10").json()
    assert len(last["results"]) == 2 and last["next"] is None


def test_result_for_job_with_zero_records(api, job_factory):
    job = job_factory("completed", records=0)
    body = api.get(f"/api/v1/scan/result/{job.id}").json()
    assert body["count"] == 0 and body["results"] == []


def test_list_jobs_includes_all_seeded_jobs(api, job_factory):
    ids = {str(job_factory(s).id) for s in ("pending", "completed", "cancelled")}
    body = api.get("/api/v1/jobs/jobs").json()
    assert body["count"] == 3
    assert {item["job_id"] for item in body["results"]} == ids


def test_list_jobs_filters_by_status(api, job_factory):
    job_factory("pending")
    done = job_factory("completed")
    body = api.get("/api/v1/jobs/jobs?status=completed").json()
    assert [item["job_id"] for item in body["results"]] == [str(done.id)]


def test_list_jobs_rejects_unknown_status_filter(api):
    assert api.get("/api/v1/jobs/jobs?status=banana").status_code == 400


def test_statistics_reflect_seeded_data(api, job_factory):
    job_factory("completed", records=4)
    job_factory("completed", records=1)
    job_factory("pending")
    job_factory("failed")
    body = api.get("/api/v1/jobs/statistics").json()
    assert body["total_jobs"] == 4
    assert body["jobs_by_status"] == {
        "pending": 1, "in_progress": 0, "completed": 2, "failed": 1, "cancelled": 0,
    }
    assert body["total_records"] == 5


def test_statistics_with_no_jobs(api):
    body = api.get("/api/v1/jobs/statistics").json()
    assert body["total_jobs"] == 0 and body["average_extraction_seconds"] is None


def test_chart_data_endpoint(api, job_factory):
    job_factory("completed", records=3)
    body = api.get("/api/v1/jobs/charts").json()
    assert body["jobs_by_status"]["values"][2] == 1  # completed
    assert body["records_per_job"]["values"] == [3]
    assert body["top_email_domains"] == {"labels": ["example.com"], "values": [3]}


def test_health_check(api):
    response = api.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_cancel_pending_job(api, job_factory):
    job = job_factory("pending")
    response = api.post(f"/api/v1/scan/cancel/{job.id}")
    assert response.status_code == 200
    assert response.json()["message"] == "Job cancelled successfully."
    assert api.get(f"/api/v1/scan/status/{job.id}").json()["status"] == "cancelled"


@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_remove_job_deletes_its_data(api, job_factory, status):
    job = job_factory(status, records=2)
    assert api.delete(f"/api/v1/scan/remove/{job.id}").status_code == 204
    assert api.get(f"/api/v1/scan/status/{job.id}").status_code == 404
    assert api.get(f"/api/v1/scan/result/{job.id}").status_code == 404


def test_dashboard_page_renders(api):
    response = api.get("/dashboard/")
    assert response.status_code == 200
    assert b"Extraction jobs" in response.content
