from django.conf import settings
from django.db import models

from apps.documents.models._base import TenantNumbered


class MobileNotification(TenantNumbered):
    """Push notification / alert delivered to a registered mobile device."""

    NUMBER_PREFIX = "MNTF"

    CATEGORY_CHOICES = (
        ("document_assigned", "Document Assigned"),
        ("approval_requested", "Approval Requested"),
        ("deadline_reminder", "Deadline Reminder"),
        ("security_alert", "Security Alert"),
        ("capture_complete", "Capture Complete"),
    )

    PRIORITY_CHOICES = (
        ("low", "Low"),
        ("normal", "Normal"),
        ("high", "High"),
        ("critical", "Critical"),
    )

    STATUS_CHOICES = (
        ("queued", "Queued"),
        ("sent", "Sent"),
        ("delivered", "Delivered"),
        ("read", "Read"),
        ("dismissed", "Dismissed"),
        ("failed", "Failed"),
    )

    STATUS_CSS = {
        "queued": "badge-slate",
        "sent": "badge-info",
        "delivered": "badge-info",
        "read": "badge-green",
        "dismissed": "badge-muted",
        "failed": "badge-red",
    }

    PRIORITY_CSS = {
        "low": "badge-slate",
        "normal": "badge-info",
        "high": "badge-amber",
        "critical": "badge-red",
    }

    title = models.CharField(max_length=180)
    message = models.TextField(blank=True)
    category = models.CharField(
        max_length=30, choices=CATEGORY_CHOICES, default="document_assigned", db_index=True
    )
    priority = models.CharField(
        max_length=10, choices=PRIORITY_CHOICES, default="normal", db_index=True
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="queued", db_index=True
    )
    device = models.ForeignKey(
        "documents.MobileDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dms_mobile_notifications",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mobile_notifications",
    )
    due_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Mobile Notification"
        verbose_name_plural = "Mobile Notifications"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_mntf_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "priority"], name="doc_mntf_tnt_sts_pri_idx"),
            models.Index(fields=["tenant", "category"], name="doc_mntf_tnt_cat_idx"),
            models.Index(fields=["tenant", "recipient", "status"], name="doc_mntf_tnt_rcp_sts_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def priority_badge(self):
        return self.PRIORITY_CSS.get(self.priority, "badge-slate")
