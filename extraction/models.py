import uuid

from django.db import models
from django.db.models import Q


class ExtractionJob(models.Model):
    """One run of extracting data from the third-party service."""

    class Status(models.TextChoices):
        PENDING = "pending"
        IN_PROGRESS = "in_progress"
        COMPLETED = "completed"
        FAILED = "failed"
        CANCELLED = "cancelled"

    ACTIVE_STATUSES = (Status.PENDING, Status.IN_PROGRESS)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.CharField(max_length=50, default="hubspot")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    # SHA-256 of the API token. The token itself is never stored.
    token_hash = models.CharField(max_length=64)
    record_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]
        constraints = [
            # Only one active job per API token (guards against duplicate/concurrent starts).
            models.UniqueConstraint(
                fields=["token_hash"],
                condition=Q(status__in=["pending", "in_progress"]),
                name="unique_active_job_per_token",
            )
        ]

    def __str__(self):
        return f"{self.id} ({self.status})"


class ExtractedRecord(models.Model):
    """A single contact pulled from the third-party service by a job."""

    job = models.ForeignKey(ExtractionJob, on_delete=models.CASCADE, related_name="records")
    id_from_service = models.CharField(max_length=64)
    email = models.CharField(max_length=254, blank=True)
    first_name = models.CharField(max_length=255, blank=True)
    last_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["job", "id_from_service"], name="unique_record_per_job")
        ]

    def __str__(self):
        return f"{self.id_from_service} <{self.email}>"
