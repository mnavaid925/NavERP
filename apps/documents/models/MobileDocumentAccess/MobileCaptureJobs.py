from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.documents.models._base import TenantNumbered


class MobileCaptureJob(TenantNumbered):
    """Camera-based scan capture with auto-crop, perspective correction and OCR."""

    NUMBER_PREFIX = "MCAP"

    SOURCE_CHOICES = (
        ("camera_scan", "Camera Scan"),
        ("photo_library", "Photo Library"),
        ("file_import", "File Import"),
    )

    OCR_STATUS_CHOICES = (
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    )

    STATUS_CHOICES = (
        ("queued", "Queued"),
        ("processing", "Processing"),
        ("review", "Needs Review"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    )

    STATUS_CSS = {
        "queued": "badge-slate",
        "processing": "badge-info",
        "review": "badge-amber",
        "completed": "badge-green",
        "failed": "badge-red",
    }

    OCR_CSS = {
        "pending": "badge-slate",
        "processing": "badge-info",
        "completed": "badge-green",
        "failed": "badge-red",
        "skipped": "badge-muted",
    }

    title = models.CharField(max_length=180)
    source = models.CharField(
        max_length=20, choices=SOURCE_CHOICES, default="camera_scan", db_index=True
    )
    pages_captured = models.PositiveIntegerField(default=1)
    auto_crop = models.BooleanField(default=True)
    perspective_correction = models.BooleanField(default=True)
    ocr_enabled = models.BooleanField(default=True)
    ocr_status = models.CharField(
        max_length=20, choices=OCR_STATUS_CHOICES, default="pending", db_index=True
    )
    ocr_text = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="queued", db_index=True
    )
    device = models.ForeignKey(
        "documents.MobileDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="capture_jobs",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mobile_capture_jobs",
    )
    captured_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dms_mobile_capture_jobs",
    )
    captured_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-captured_at"]
        verbose_name = "Mobile Capture Job"
        verbose_name_plural = "Mobile Capture Jobs"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_mcap_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "ocr_status"], name="doc_mcap_tnt_sts_ocr_idx"),
            models.Index(fields=["tenant", "source"], name="doc_mcap_tnt_src_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def ocr_badge(self):
        return self.OCR_CSS.get(self.ocr_status, "badge-slate")
