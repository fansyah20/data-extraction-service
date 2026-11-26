from django.contrib import admin

from .models import ExtractedRecord, ExtractionJob


@admin.register(ExtractionJob)
class ExtractionJobAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "record_count", "created_at", "completed_at")
    list_filter = ("status",)
    readonly_fields = ("token_hash",)


@admin.register(ExtractedRecord)
class ExtractedRecordAdmin(admin.ModelAdmin):
    list_display = ("id_from_service", "email", "first_name", "last_name", "job")
    search_fields = ("email", "id_from_service")
