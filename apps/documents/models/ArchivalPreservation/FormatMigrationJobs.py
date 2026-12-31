from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.documents.models._base import TenantNumbered


class FormatMigrationJob(TenantNumbered):
    """Tracks PDF/A and open-format normalization jobs with dual-copy bitstream retention."""

    NUMBER_PREFIX = "DMIG"

    MIGRATION_TYPE_CHOICES = (
        ("normalization_ingest", "Normalization on Ingest"),
        ("obsolescence_migration", "Obsolescence Migration"),
        ("pdf_a_conversion", "PDF/A Conversion"),
        ("pdf_a_validation", "PDF/A Conformance Validation"),
        ("access_derivative", "Access Derivative (DIP)"),
    )

    JOB_STATUS_CHOICES = (
        ("queued", "Queued"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("completed_with_warnings", "Completed with Warnings"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    )

    TARGET_FORMAT_CHOICES = (
        ("pdf_a_1b", "PDF/A-1b (ISO 19005-1)"),
        ("pdf_a_2b", "PDF/A-2b (ISO 19005-2)"),
        ("pdf_a_3b", "PDF/A-3b (ISO 19005-3)"),
        ("pdf_ua", "PDF/UA (Accessibility)"),
        ("tiff_uncompressed", "TIFF Uncompressed"),
        ("xml_utf8", "XML (UTF-8)"),
        ("csv_utf8", "CSV (UTF-8)"),
        ("png", "PNG Lossless"),
        ("flac", "FLAC Lossless Audio"),
        ("mkv_ffv1", "MKV / FFV1 Lossless Video"),
    )

    CONVERSION_ENGINE_CHOICES = (
        ("manual_upload", "Manual Derivative Upload"),
        ("verapdf_validator", "veraPDF Validator"),
        ("libreoffice_headless", "LibreOffice Headless"),
        ("ghostscript", "Ghostscript"),
        ("ffmpeg", "FFmpeg"),
        ("imagemagick", "ImageMagick"),
        ("external_service", "External Conversion Service"),
    )

    VALIDATION_STATUS_CHOICES = (
        ("not_validated", "Not Validated"),
        ("passed", "Passed"),
        ("passed_with_warnings", "Passed with Warnings"),
        ("failed", "Failed"),
    )

    JOB_STATUS_CSS = {
        "queued": "badge-slate",
        "running": "badge-info",
        "completed": "badge-green",
        "completed_with_warnings": "badge-amber",
        "failed": "badge-red",
        "cancelled": "badge-muted",
    }

    VALIDATION_STATUS_CSS = {
        "not_validated": "badge-slate",
        "passed": "badge-green",
        "passed_with_warnings": "badge-amber",
        "failed": "badge-red",
    }

    MIGRATION_TYPE_CSS = {
        "normalization_ingest": "badge-info",
        "obsolescence_migration": "badge-amber",
        "pdf_a_conversion": "badge-green",
        "pdf_a_validation": "badge-slate",
        "access_derivative": "badge-info",
    }

    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.PROTECT,
        related_name="format_migration_jobs",
    )
    source_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.PROTECT,
        related_name="migration_jobs_as_source",
    )
    target_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="migration_jobs_as_target",
    )
    archival_package = models.ForeignKey(
        "documents.ArchivalPackage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="migration_jobs",
    )
    policy = models.ForeignKey(
        "documents.ArchivePolicy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="migration_jobs",
    )
    migration_type = models.CharField(
        max_length=32,
        choices=MIGRATION_TYPE_CHOICES,
        default="pdf_a_conversion",
    )
    job_status = models.CharField(
        max_length=32,
        choices=JOB_STATUS_CHOICES,
        default="queued",
    )
    source_format = models.CharField(max_length=60, blank=True)
    source_pronom_puid = models.CharField(max_length=32, blank=True)
    source_checksum_snapshot = models.CharField(max_length=128, blank=True)
    target_format = models.CharField(
        max_length=25,
        choices=TARGET_FORMAT_CHOICES,
        default="pdf_a_2b",
    )
    target_pronom_puid = models.CharField(max_length=32, blank=True)
    target_checksum_snapshot = models.CharField(max_length=128, blank=True)
    keep_original_bitstream = models.BooleanField(
        default=True,
        help_text="Dual-copy preservation rule: retain source bitstream alongside normalized derivative.",
    )
    conversion_engine = models.CharField(
        max_length=28,
        choices=CONVERSION_ENGINE_CHOICES,
        default="manual_upload",
        help_text="Recorded engine metadata. NavERP does not execute external converter binaries automatically.",
    )
    engine_version = models.CharField(max_length=60, blank=True)
    validation_status = models.CharField(
        max_length=28,
        choices=VALIDATION_STATUS_CHOICES,
        default="not_validated",
    )
    validation_profile = models.CharField(
        max_length=120,
        blank=True,
        help_text="e.g. PDF/A-2b (ISO 19005-2)",
    )
    validation_report_json = models.JSONField(default=dict, blank=True)
    premis_event_recorded = models.BooleanField(default=False)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_format_migrations",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Format Migration Job"
        verbose_name_plural = "Format Migration Jobs"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="doc_dmig_ten_num_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "job_status"], name="doc_dmig_tnt_sts_idx"),
            models.Index(fields=["tenant", "archival_package"], name="doc_dmig_tnt_pkg_idx"),
            models.Index(fields=["tenant", "validation_status"], name="doc_dmig_tnt_val_idx"),
            models.Index(fields=["tenant", "document"], name="doc_dmig_tnt_doc_idx"),
            models.Index(fields=["tenant", "-created_at"], name="doc_dmig_tnt_at_idx"),
            models.Index(fields=["tenant", "archival_package", "-created_at"], name="doc_dmig_tnt_pkg_at_idx"),
            models.Index(fields=["tenant", "policy", "-created_at"], name="doc_dmig_tnt_pol_at_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.document.number} → {self.get_target_format_display()}"

    @property
    def job_status_badge(self):
        return self.JOB_STATUS_CSS.get(self.job_status, "badge-slate")

    @property
    def validation_status_badge(self):
        return self.VALIDATION_STATUS_CSS.get(self.validation_status, "badge-slate")

    @property
    def migration_type_badge(self):
        return self.MIGRATION_TYPE_CSS.get(self.migration_type, "badge-slate")

    def clean(self):
        super().clean()
        errors = {}
        if self.tenant_id:
            for field_name in ("document", "source_version", "target_version", "archival_package", "policy"):
                related = getattr(self, field_name, None)
                if related is not None and getattr(related, "tenant_id", None) != self.tenant_id:
                    errors[field_name] = "Selected record belongs to another workspace."
        if self.source_version_id and self.document_id and self.source_version.document_id != self.document_id:
            errors["source_version"] = "Source version does not belong to the chosen document."
        if self.target_version_id and self.document_id and self.target_version.document_id != self.document_id:
            errors["target_version"] = "Target version does not belong to the chosen document."
        if self.target_version_id and self.source_version_id and self.target_version_id == self.source_version_id:
            errors["target_version"] = "Target derivative version must differ from source version."
        if self.archival_package_id and self.document_id and self.archival_package.document_id != self.document_id:
            errors["archival_package"] = "Archival package does not belong to the chosen document."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.source_checksum_snapshot and self.source_version_id and self.source_version.file_hash:
            self.source_checksum_snapshot = self.source_version.file_hash.strip().lower()
        if not self.target_checksum_snapshot and self.target_version_id and self.target_version.file_hash:
            self.target_checksum_snapshot = self.target_version.file_hash.strip().lower()
        super().save(*args, **kwargs)
