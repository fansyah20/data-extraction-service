"""Business logic for extraction jobs: start, run, cancel."""
import hashlib
import logging
import threading

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from extraction.exceptions import ExternalServiceError, InvalidTokenError, JobConflictError
from extraction.models import ExtractedRecord, ExtractionJob

from .external_api import HubSpotClient

logger = logging.getLogger(__name__)
Status = ExtractionJob.Status


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ExtractionService:
    def __init__(self):
        self.client = HubSpotClient()

    def start(self, api_token):
        """Validate the token, create a job and run it. Returns the new job (status pending)."""
        token_hash = hash_token(api_token)
        self._raise_if_active(token_hash)
        self.client.verify_token(api_token)  # 401 / 502 before we create anything
        try:
            with transaction.atomic():
                job = ExtractionJob.objects.create(token_hash=token_hash)
        except IntegrityError:  # a concurrent request created the active job first
            self._raise_if_active(token_hash)
            raise
        self._dispatch(job.id, api_token)
        return job

    def run(self, job_id, api_token):
        """Execute a job. Safe to call from a worker thread."""
        claimed = ExtractionJob.objects.filter(pk=job_id, status=Status.PENDING).update(
            status=Status.IN_PROGRESS, started_at=timezone.now()
        )
        if not claimed:  # cancelled (or removed) before it began
            return

        total = 0
        try:
            for batch in self.client.iter_contacts(api_token):
                if ExtractionJob.objects.filter(pk=job_id, status=Status.CANCELLED).exists():
                    logger.info("Job %s was cancelled; stopping.", job_id)
                    return
                ExtractedRecord.objects.bulk_create(
                    [ExtractedRecord(job_id=job_id, **row) for row in batch], ignore_conflicts=True
                )
                total = ExtractedRecord.objects.filter(job_id=job_id).count()
                ExtractionJob.objects.filter(pk=job_id, status=Status.IN_PROGRESS).update(record_count=total)
        except (InvalidTokenError, ExternalServiceError) as exc:
            logger.warning("Job %s failed: %s", job_id, exc.detail)
            self._finish(job_id, Status.FAILED, total, error=str(exc.detail))
        except Exception:
            logger.exception("Job %s failed unexpectedly", job_id)
            self._finish(job_id, Status.FAILED, total, error="Unexpected error during extraction.")
        else:
            self._finish(job_id, Status.COMPLETED, total)

    def cancel(self, job):
        updated = ExtractionJob.objects.filter(pk=job.pk, status__in=ExtractionJob.ACTIVE_STATUSES).update(
            status=Status.CANCELLED, completed_at=timezone.now()
        )
        job.refresh_from_db()
        if not updated:
            raise JobConflictError(f"Job is already {job.status} and cannot be cancelled.")
        return job

    # --- internals ---

    @staticmethod
    def _raise_if_active(token_hash):
        existing = ExtractionJob.objects.filter(
            token_hash=token_hash, status__in=ExtractionJob.ACTIVE_STATUSES
        ).first()
        if existing:
            raise JobConflictError(
                detail={
                    "detail": "An extraction for this API token is already running.",
                    "job_id": str(existing.id),
                }
            )

    def _dispatch(self, job_id, api_token):
        if settings.EXTRACTION_RUN_SYNC:
            self.run(job_id, api_token)
        else:
            threading.Thread(target=self._run_in_thread, args=(job_id, api_token), daemon=True).start()

    def _run_in_thread(self, job_id, api_token):
        try:
            self.run(job_id, api_token)
        finally:
            connection.close()  # each thread owns its own DB connection

    @staticmethod
    def _finish(job_id, status, record_count, error=None):
        ExtractionJob.objects.filter(pk=job_id, status=Status.IN_PROGRESS).update(
            status=status, record_count=record_count, error_message=error, completed_at=timezone.now()
        )
