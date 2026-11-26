import logging
import uuid
from collections import Counter

from django.db import connection
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .exceptions import JobConflictError
from .models import ExtractedRecord, ExtractionJob
from .serializers import (
    CancelResponseSerializer,
    ExtractedRecordSerializer,
    HealthSerializer,
    JobSerializer,
    JobStartSerializer,
    StartResponseSerializer,
    StatisticsSerializer,
)
from .services.orchestration import ExtractionService

logger = logging.getLogger(__name__)
Status = ExtractionJob.Status

JOB_ID = OpenApiParameter("job_id", OpenApiTypes.UUID, OpenApiParameter.PATH)


def get_job_or_404(job_id):
    """Look up a job. Malformed ids give 400, unknown ids give 404."""
    try:
        parsed = uuid.UUID(str(job_id))
    except ValueError:
        raise ValidationError({"job_id": "Invalid job_id. Expected a UUID."})
    try:
        return ExtractionJob.objects.get(pk=parsed)
    except ExtractionJob.DoesNotExist:
        raise NotFound(f"Job {parsed} not found.")


class ScanStartView(APIView):
    @extend_schema(
        summary="Start an extraction job",
        request=JobStartSerializer,
        responses={202: StartResponseSerializer},
    )
    def post(self, request):
        serializer = JobStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = ExtractionService().start(serializer.validated_data["api_token"])
        return Response({"job_id": job.id, "status": job.status}, status=202)


class ScanStatusView(APIView):
    @extend_schema(summary="Get job status", parameters=[JOB_ID], responses={200: JobSerializer})
    def get(self, request, job_id):
        return Response(JobSerializer(get_job_or_404(job_id)).data)


class ScanResultView(generics.ListAPIView):
    serializer_class = ExtractedRecordSerializer

    @extend_schema(
        summary="Get extracted records (paginated with limit/offset)",
        parameters=[JOB_ID],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ExtractedRecord.objects.none()
        job = get_job_or_404(self.kwargs["job_id"])
        if job.status != Status.COMPLETED:
            raise JobConflictError(f"Job is {job.status}; results are only available once it is completed.")
        return job.records.all()


class ScanCancelView(APIView):
    @extend_schema(
        summary="Cancel a pending or in-progress job",
        parameters=[JOB_ID],
        request=None,
        responses={200: CancelResponseSerializer},
    )
    def post(self, request, job_id):
        job = ExtractionService().cancel(get_job_or_404(job_id))
        data = dict(JobSerializer(job).data)
        data["message"] = "Job cancelled successfully."
        return Response(data)


class ScanRemoveView(APIView):
    @extend_schema(
        summary="Delete a job and its extracted data",
        parameters=[JOB_ID],
        responses={204: None},
    )
    def delete(self, request, job_id):
        job = get_job_or_404(job_id)
        if job.status in ExtractionJob.ACTIVE_STATUSES:
            raise JobConflictError(f"Job is {job.status}. Cancel it before removing it.")
        job.delete()
        return Response(status=204)


class JobListView(generics.ListAPIView):
    serializer_class = JobSerializer

    @extend_schema(
        summary="List all jobs (paginated)",
        parameters=[OpenApiParameter("status", OpenApiTypes.STR, enum=Status.values, required=False)],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        queryset = ExtractionJob.objects.all()
        status = self.request.query_params.get("status")
        if status:
            if status not in Status.values:
                raise ValidationError({"status": f"Invalid status. Choose one of: {', '.join(Status.values)}."})
            queryset = queryset.filter(status=status)
        return queryset


def _jobs_by_status():
    counts = dict(ExtractionJob.objects.order_by().values_list("status").annotate(n=Count("id")))
    return {value: counts.get(value, 0) for value in Status.values}


class StatisticsView(APIView):
    @extend_schema(summary="Aggregate job statistics", responses={200: StatisticsSerializer})
    def get(self, request):
        by_status = _jobs_by_status()
        duration = ExpressionWrapper(F("completed_at") - F("started_at"), output_field=DurationField())
        average = ExtractionJob.objects.filter(
            status=Status.COMPLETED, started_at__isnull=False, completed_at__isnull=False
        ).aggregate(avg=Avg(duration))["avg"]
        return Response(
            {
                "total_jobs": sum(by_status.values()),
                "jobs_by_status": by_status,
                "total_records": ExtractedRecord.objects.count(),
                "average_extraction_seconds": round(average.total_seconds(), 2) if average else None,
            }
        )


class ChartDataView(APIView):
    """Data behind the /dashboard/ page."""

    @extend_schema(summary="Chart data for the dashboard", responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        by_status = _jobs_by_status()
        recent = list(ExtractionJob.objects.filter(status=Status.COMPLETED)[:10])[::-1]
        emails = ExtractedRecord.objects.filter(job__status=Status.COMPLETED).values_list("email", flat=True)
        domains = Counter(e.rsplit("@", 1)[1].lower() for e in emails.iterator() if "@" in e)
        top_domains = domains.most_common(8)
        return Response(
            {
                "jobs_by_status": {"labels": list(by_status), "values": list(by_status.values())},
                "records_per_job": {
                    "labels": [f"{job.created_at:%d %b %H:%M}" for job in recent],
                    "values": [job.record_count for job in recent],
                },
                "top_email_domains": {
                    "labels": [d for d, _ in top_domains],
                    "values": [n for _, n in top_domains],
                },
            }
        )


class HealthView(APIView):
    @extend_schema(summary="Service health", responses={200: HealthSerializer, 503: HealthSerializer})
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            logger.exception("Health check: database unavailable")
            return Response({"status": "unavailable", "database": "error"}, status=503)
        return Response({"status": "ok", "database": "ok"})
