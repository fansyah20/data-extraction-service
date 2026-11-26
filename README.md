# Data Extraction Service

A Django REST backend that extracts contacts from a third-party service (HubSpot CRM) through
asynchronous **extraction jobs**. You start a job with an API token, poll its status, page through
the extracted records, and clean up when finished. A small dashboard visualizes jobs and records.

- **Stack:** Django 6, Django REST Framework, drf-spectacular (Swagger UI), SQLite by default, pytest
- **Layers:** API (`views.py`, `serializers.py`) → services (`services/`) → models (`models.py`)
- **All configuration comes from environment variables** (see `.env.example`)

> **Assumption:** the task describes a generic "service provided". HubSpot contacts
> (`email`, `first_name`, `last_name`, `id_from_service`) is used as the concrete source.
> Everything HubSpot-specific lives in `extraction/services/external_api.py`.

## Quick start

```bash
git clone <your-repo-url>
cd data-extraction-service

python -m venv venv
venv\Scripts\activate            # macOS/Linux: source venv/bin/activate
python -m pip install -r requirements.txt

copy .env.example .env           # macOS/Linux: cp .env.example .env
python manage.py migrate
python manage.py seed_demo       # optional: sample data, no API token needed
python manage.py runserver
```

| URL | What |
|---|---|
| http://127.0.0.1:8000/api/docs/ | Swagger UI (interactive API documentation) |
| http://127.0.0.1:8000/api/schema/ | OpenAPI schema |
| http://127.0.0.1:8000/dashboard/ | Data visualization dashboard |
| http://127.0.0.1:8000/admin/ | Django admin (`python manage.py createsuperuser`) |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | none (required) | Django secret key |
| `DEBUG` | `False` | Debug mode |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated hosts |
| `DATABASE_URL` | `sqlite:///db.sqlite3` | Database connection |
| `EXTERNAL_API_BASE_URL` | `https://api.hubapi.com` | Third-party API base URL |
| `API_TIMEOUT` | `30` | Seconds per external request |
| `API_PAGE_SIZE` | `100` | Records per external request (HubSpot max 100) |
| `MAX_RETRIES` | `3` | Retries on rate limits, 5xx and network errors |
| `EXTRACTION_RUN_SYNC` | `False` | `True` runs jobs inline instead of in a background thread |
| `LOG_LEVEL` | `INFO` | Log level for the `extraction` logger |
| `HUBSPOT_TEST_TOKEN` | empty | Only for `tests/test_real_extraction.py` |

## API

Base path `/api/v1`. Full request/response schemas are in Swagger UI.

| Method | Endpoint | Description | Success |
|---|---|---|---|
| POST | `/scan/start` | Start a job. Body: `{"api_token": "..."}` | 202 `{job_id, status}` |
| GET | `/scan/status/<job_id>` | Status, record count, start/end time, error | 200 |
| GET | `/scan/result/<job_id>?limit=&offset=` | Extracted records (paginated) | 200 |
| POST | `/scan/cancel/<job_id>` | Cancel a pending or in-progress job | 200 |
| DELETE | `/scan/remove/<job_id>` | Delete a finished job and its records | 204 |
| GET | `/jobs/jobs?status=` | List jobs (paginated, optional status filter) | 200 |
| GET | `/jobs/statistics` | Totals, jobs by status, average duration | 200 |
| GET | `/jobs/charts` | Data behind the dashboard | 200 |
| GET | `/health` | Service and database health | 200 / 503 |

Job lifecycle: `pending → in_progress → completed | failed | cancelled`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/scan/start \
  -H "Content-Type: application/json" -d '{"api_token": "pat-na1-xxxxxxxx"}'
curl http://127.0.0.1:8000/api/v1/scan/status/<job_id>
curl "http://127.0.0.1:8000/api/v1/scan/result/<job_id>?limit=20&offset=0"
```

### Error responses

| Situation | Status |
|---|---|
| Missing, empty, short or malformed token; invalid JSON; unknown `status` filter | 400 |
| Malformed job id (not a UUID) | 400 |
| Token rejected by the third-party API | 401 |
| Unknown job id | 404 |
| Results requested for an unfinished job; cancelling a finished job; removing an active job | 409 |
| Starting a job for a token that already has an active job | 409 (body includes the existing `job_id`) |
| Third-party API unreachable at start | 502 |

If the third-party API fails *during* a job, the job ends as `failed` and `error` on the status
endpoint explains why. Rate limits (HTTP 429) and 5xx responses are retried with backoff
(honouring `Retry-After`).

## Tests

```bash
python -m pytest
```

| File | Type | Notes |
|---|---|---|
| `tests/test_seeded.py` | Seeded data | Rows are created directly in the test database, no network |
| `tests/test_edge_cases.py` | Edge cases | Bad tokens and bodies, unknown/injected ids, wrong job states, duplicate starts, outages, rate limits, pagination cursors (third-party client is mocked) |
| `tests/test_real_extraction.py` | Real extraction | Calls live HubSpot. Skipped unless `HUBSPOT_TEST_TOKEN` is set; use a test account |

Tests use `config/settings_test.py`, so they run without a `.env` file and execute jobs inline.

## Dashboard

`/dashboard/` shows jobs by status, records per completed job, and the most common email domains of
extracted contacts. It reads `/api/v1/jobs/statistics` and `/api/v1/jobs/charts`, and loads Chart.js
from a CDN. Run `python manage.py seed_demo` to see it populated (`--reset` clears existing jobs first).

## Project structure

```
config/                  settings, settings_test, root urls
extraction/
├── models.py            ExtractionJob, ExtractedRecord
├── serializers.py       request/response schemas
├── views.py             API layer
├── urls.py
├── exceptions.py        domain errors mapped to HTTP statuses
├── pagination.py
├── services/
│   ├── orchestration.py start / run / cancel logic
│   └── external_api.py  HubSpot client (retries, pagination, field mapping)
├── management/commands/seed_demo.py
└── templates/extraction/dashboard.html
tests/                   seeded, edge-case and real-extraction tests
```

## Design notes

- **Tokens are never stored.** Only a SHA-256 hash is kept, to prevent two active jobs for one token.
  A partial unique database constraint enforces this even for simultaneous requests.
- **Jobs run in a background thread** so `POST /scan/start` returns immediately with `202`.
  The worker checks for cancellation between pages and only finalizes a job that is still `in_progress`.
  For production scale, replace the thread with a task queue (Celery/RQ); `ExtractionService._dispatch` is the only place to change.
- **The token is verified before a job is created**, so an invalid token returns `401` right away instead of a failed job.

## Limitations

- The API itself has no authentication (out of scope). Add DRF authentication/permissions before exposing it publicly.
- Extraction targets HubSpot contacts only.
