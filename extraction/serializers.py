from rest_framework import serializers

from .models import ExtractedRecord, ExtractionJob


class JobStartSerializer(serializers.Serializer):
    api_token = serializers.CharField(
        write_only=True,
        min_length=10,
        max_length=512,
        help_text="Private App access token for the third-party service.",
    )

    def validate_api_token(self, value):
        if any(ch.isspace() for ch in value):
            raise serializers.ValidationError("The API token must not contain whitespace.")
        return value


class StartResponseSerializer(serializers.Serializer):
    job_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=ExtractionJob.Status.choices)


class JobSerializer(serializers.ModelSerializer):
    job_id = serializers.UUIDField(source="id", read_only=True)
    start_time = serializers.DateTimeField(source="started_at", read_only=True)
    end_time = serializers.DateTimeField(source="completed_at", read_only=True)
    error = serializers.CharField(source="error_message", read_only=True, allow_null=True)

    class Meta:
        model = ExtractionJob
        fields = ["job_id", "status", "source", "record_count", "created_at", "start_time", "end_time", "error"]


class CancelResponseSerializer(JobSerializer):
    message = serializers.CharField(read_only=True)

    class Meta(JobSerializer.Meta):
        fields = JobSerializer.Meta.fields + ["message"]


class ExtractedRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExtractedRecord
        fields = ["id_from_service", "email", "first_name", "last_name"]


class StatisticsSerializer(serializers.Serializer):
    total_jobs = serializers.IntegerField()
    jobs_by_status = serializers.DictField(child=serializers.IntegerField())
    total_records = serializers.IntegerField()
    average_extraction_seconds = serializers.FloatField(allow_null=True)


class HealthSerializer(serializers.Serializer):
    status = serializers.CharField()
    database = serializers.CharField()
