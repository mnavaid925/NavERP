from django.conf import settings
from django.db import models

from apps.documents.models._base import TenantNumbered


class MobileApprovalAction(TenantNumbered):
    """One-tap approval / signing action captured from a mobile device."""

    NUMBER_PREFIX = "MAPR"

    ACTION_CHOICES = (
        ("approve", "Approve"),
        ("reject", "Reject"),
        ("sign", "Sign & Approve"),
        ("request_changes", "Request Changes"),
    )

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("completed", "Completed"),
        ("declined", "Declined"),
        ("expired", "Expired"),
    )

    STATUS_CSS = {
        "pending": "badge-amber",
        "completed": "badge-green",
        "declined": "badge-red",
        "expired": "badge-slate",
    }

    ACTION_CSS = {
        "approve": "badge-green",
        "reject": "badge-red",
        "sign": "badge-info",
        "request_changes": "badge-amber",
    }

    approval_request = models.ForeignKey(
        "documents.DocumentApprovalRequest",
        on_delete=models.CASCADE,
        related_name="mobile_approval_actions",
    )
    device = models.ForeignKey(
        "documents.MobileDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approval_actions",
    )
    action = models.CharField(
        max_length=20, choices=ACTION_CHOICES, default="approve", db_index=True
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True
    )
    biometric_verified = models.BooleanField(default=False)
    signature_captured = models.BooleanField(default=False)
    decision_note = models.TextField(blank=True)
    acted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dms_mobile_approval_actions",
    )
    acted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Mobile Approval Action"
        verbose_name_plural = "Mobile Approval Actions"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_mapr_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "action"], name="doc_mapr_tnt_sts_act_idx"),
            models.Index(fields=["tenant", "device"], name="doc_mapr_tnt_dev_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.get_action_display()} ({self.get_status_display()})"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def action_badge(self):
        return self.ACTION_CSS.get(self.action, "badge-slate")
