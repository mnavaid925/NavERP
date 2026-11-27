from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.documents.models._base import TenantNumbered


class DocumentSyncJob(TenantNumbered):
    """Execution log and dry-run/delta-sync job for external cloud, email, ERP, and CRM connectors."""

    NUMBER_PREFIX = "DSYJ"

    JOB_TYPE_CHOICES = (
        ("full_migration", "Full Migration"),
        ("delta_sync", "Delta Sync"),
        ("email_ingest", "Email-to-Doc Ingest"),
        ("calendar_archive", "Calendar Attachment Archive"),
        ("erp_push", "ERP Metadata Push"),
        ("crm_workspace_sync", "CRM Workspace Sync"),
        ("dry_run", "Dry-Run Simulation"),
    )

    DIRECTION_CHOICES = (
        ("inbound", "Inbound"),
        ("outbound", "Outbound"),
        ("bidirectional", "Bidirectional"),
    )

    STATUS_CHOICES = (
        ("queued", "Queued"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("partial_success", "Partial Success"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    )

    STATUS_CSS = {
        "queued": "badge-slate",
        "running": "badge-info",
        "completed": "badge-green",
        "partial_success": "badge-amber",
        "failed": "badge-red",
        "cancelled": "badge-muted",
    }

    connector = models.ForeignKey(
        "documents.DocumentExternalConnector",
        on_delete=models.CASCADE,
        related_name="sync_jobs",
    )
    core_schedule = models.ForeignKey(
        "core.SyncSchedule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_sync_jobs",
    )
    target_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sync_jobs",
    )
    job_type = models.CharField(
        max_length=30,
        choices=JOB_TYPE_CHOICES,
        default="delta_sync",
        db_index=True,
    )
    direction = models.CharField(
        max_length=20,
        choices=DIRECTION_CHOICES,
        default="bidirectional",
    )
    status = models.CharField(
        max_length=25,
        choices=STATUS_CHOICES,
        default="queued",
        db_index=True,
    )
    started_at = models.DateTimeField(null=True, blank=True, editable=False)
    completed_at = models.DateTimeField(null=True, blank=True, editable=False)
    items_scanned = models.PositiveIntegerField(default=0)
    items_created = models.PositiveIntegerField(default=0)
    items_updated = models.PositiveIntegerField(default=0)
    items_skipped = models.PositiveIntegerField(default=0)
    conflicts_detected = models.PositiveIntegerField(default=0)
    errors_count = models.PositiveIntegerField(default=0)
    cursor_before = models.CharField(max_length=255, blank=True)
    cursor_after = models.CharField(max_length=255, blank=True)
    summary_json = models.JSONField(default=dict, blank=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triggered_dms_sync_jobs",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Document Sync Job"
        verbose_name_plural = "Document Sync Jobs"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dsyj_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "connector", "status"], name="doc_dsyj_tnt_con_sts_idx"),
            models.Index(fields=["tenant", "job_type"], name="doc_dsyj_tnt_typ_idx"),
            models.Index(fields=["tenant", "status"], name="doc_dsyj_tnt_sts_idx"),
            models.Index(fields=["tenant", "-created_at"], name="doc_dsyj_tnt_crt_idx"),
            models.Index(fields=["tenant", "connector", "-created_at"], name="doc_dsyj_tnt_con_crt_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.connector.name} ({self.get_job_type_display()})"

    def clean(self):
        super().clean()
        if self.summary_json is not None and not isinstance(self.summary_json, dict):
            raise ValidationError({"summary_json": "Job summary must be a JSON object."})

    def execute_simulated_run(self):
        now = timezone.now()
        new_cursor = f"cur_{now.strftime('%Y%m%d%H%M%S')}"
        with transaction.atomic():
            self.started_at = self.started_at or now
            self.completed_at = now
            self.cursor_before = self.connector.sync_cursor_token or "initial"
            self.cursor_after = new_cursor
            if self.items_scanned == 0:
                self.items_scanned = 12
                self.items_created = 4 if self.job_type != "dry_run" else 0
                self.items_updated = 3 if self.job_type != "dry_run" else 0
                self.items_skipped = 5 if self.job_type != "dry_run" else 12
            self.status = "completed" if self.errors_count == 0 else "partial_success"
            self.summary_json = {
                **(self.summary_json or {}),
                "mode": "dry_run" if self.job_type == "dry_run" else "simulated_local",
                "conflict_policy": self.connector.conflict_policy,
                "executed_at": now.isoformat(),
            }
            self.save()
            self.connector.sync_cursor_token = new_cursor
            self.connector.last_sync_at = now
            self.connector.last_sync_status = self.status
            if self.connector.status == "draft":
                self.connector.status = "connected"
            self.connector.save(
                update_fields=[
                    "sync_cursor_token",
                    "last_sync_at",
                    "last_sync_status",
                    "status",
                    "updated_at",
                ]
            )

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")
