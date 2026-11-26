import random
import uuid
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from extraction.models import ExtractedRecord, ExtractionJob
from extraction.services.orchestration import hash_token

FIRST = ["Ava", "Liam", "Maya", "Noah", "Sofia", "Ethan", "Zara", "Lucas", "Nina", "Omar", "Ines", "Kai"]
LAST = ["Santos", "Nguyen", "Okafor", "Silva", "Kim", "Haddad", "Rossi", "Tanaka", "Weber", "Putri"]
DOMAINS = ["gmail.com", "outlook.com", "acme.io", "northwind.co", "initech.com", "example.org"]

# (status, number of records, days ago, error)
DEMO_JOBS = [
    ("completed", 120, 6, None),
    ("completed", 45, 4, None),
    ("completed", 12, 3, None),
    ("completed", 80, 1, None),
    ("cancelled", 18, 2, None),
    ("failed", 0, 1, "The external API kept failing (HTTP 503) after retries."),
    ("pending", 0, 0, None),
]


class Command(BaseCommand):
    help = "Create demo jobs and records so the API and /dashboard/ have data without a real API token."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete all existing jobs first.")

    def handle(self, *args, **options):
        if options["reset"]:
            ExtractionJob.objects.all().delete()
        rng = random.Random(42)
        now = timezone.now()
        for status, count, days_ago, error in DEMO_JOBS:
            created = now - timedelta(days=days_ago, hours=rng.randint(0, 5))
            finished = status in ("completed", "cancelled", "failed")
            job = ExtractionJob.objects.create(
                token_hash=hash_token(uuid.uuid4().hex),
                status=status,
                record_count=count,
                error_message=error,
            )
            ExtractionJob.objects.filter(pk=job.pk).update(
                created_at=created,
                started_at=created if status != "pending" else None,
                completed_at=created + timedelta(seconds=rng.randint(8, 90)) if finished else None,
            )
            ExtractedRecord.objects.bulk_create(
                ExtractedRecord(
                    job=job,
                    id_from_service=str(1000 + i),
                    first_name=(first := rng.choice(FIRST)),
                    last_name=(last := rng.choice(LAST)),
                    email=f"{first}.{last}{i}@{rng.choice(DOMAINS)}".lower(),
                )
                for i in range(count)
            )
        self.stdout.write(self.style.SUCCESS(f"Created {len(DEMO_JOBS)} demo jobs."))
