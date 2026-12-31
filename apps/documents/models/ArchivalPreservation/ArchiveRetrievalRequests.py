import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from apps.documents.models._base import TenantNumbered


class ArchiveRetrievalRequest(TenantNumbered):
    """Cold-tier rehydration request with SLA tracking, cooldowns, and scoped temporary access grants."""

    NUMBER_PREFIX = "DRHY"

    USABLE_GRANT_STATUSES = ("approved", "rehydrating", "ready")

    REQUEST_TYPE_CHOICES = (
        ("search_preview", "Search Preview"),
        ("temporary_rehydration", "Temporary Rehydration"),
        ("permanent_unarchive", "Permanent Unarchive"),
        ("dip_export", "DIP Export Package"),
        ("external_access_grant", "External Temporary Access Grant"),
    )

    RETRIEVAL_TIER_CHOICES = (
        ("instant", "Instant"),
        ("expedited", "Expedited"),
        ("standard", "Standard"),
        ("high_priority", "High Priority"),
        ("bulk", "Bulk"),
    )

    STATUS_CHOICES = (
        ("requested", "Requested"),
        ("pending_approval", "Pending Approval"),
        ("approved", "Approved"),
        ("rehydrating", "Rehydrating"),
        ("ready", "Ready"),
        ("expired", "Expired"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
        ("revoked", "Revoked"),
    )

    STATUS_CSS = {
        "requested": "badge-slate",
        "pending_approval": "badge-amber",
        "approved": "badge-info",
        "rehydrating": "badge-amber",
        "ready": "badge-green",
        "expired": "badge-muted",
        "rejected": "badge-red",
        "cancelled": "badge-muted",
        "revoked": "badge-red",
    }

    RETRIEVAL_TIER_CSS = {
        "instant": "badge-green",
        "expedited": "badge-amber",
        "standard": "badge-info",
        "high_priority": "badge-red",
        "bulk": "badge-slate",
    }

    REQUEST_TYPE_CSS = {
        "search_preview": "badge-slate",
        "temporary_rehydration": "badge-info",
        "permanent_unarchive": "badge-amber",
        "dip_export": "badge-info",
        "external_access_grant": "badge-red",
    }

    title = models.CharField(max_length=255)
    archival_package = models.ForeignKey(
        "documents.ArchivalPackage",
        on_delete=models.PROTECT,
        related_name="retrieval_requests",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.PROTECT,
        related_name="archive_retrieval_requests",
    )
    request_type = models.CharField(
        max_length=32,
        choices=REQUEST_TYPE_CHOICES,
        default="temporary_rehydration",
    )
    retrieval_tier = models.CharField(
        max_length=20,
        choices=RETRIEVAL_TIER_CHOICES,
        default="standard",
    )
    estimated_sla_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Estimated rehydration SLA in hours. Leave blank when unknown (NULL != 0).",
    )
    status = models.CharField(
        max_length=24,
        choices=STATUS_CHOICES,
        default="requested",
    )
    target_volume = models.ForeignKey(
        "documents.StorageVolume",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="retrieval_requests",
    )
    business_justification = models.TextField()
    access_duration_hours = models.PositiveIntegerField(default=72)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_archive_retrievals",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_archive_retrievals",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rehydrated_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    re_archive_due_at = models.DateTimeField(null=True, blank=True)
    cooldown_until = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    legal_hold_checked = models.BooleanField(default=False)
    recipient_party = models.ForeignKey(
        "core.Party",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_archive_retrieval_requests",
    )
    recipient_name = models.CharField(max_length=150, blank=True)
    recipient_email = models.EmailField(blank=True)
    access_token = models.CharField(max_length=64, blank=True)
    passcode_hash = models.CharField(max_length=128, blank=True)
    grant_expires_at = models.DateTimeField(null=True, blank=True)
    allow_download = models.BooleanField(default=False)
    max_downloads = models.PositiveIntegerField(default=5)
    download_count = models.PositiveIntegerField(default=0)
    last_accessed_at = models.DateTimeField(null=True, blank=True)
    is_grant_active = models.BooleanField(default=False)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revoked_archive_retrievals",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    core_restore_record = models.ForeignKey(
        "core.RestoreRecord",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_archive_retrieval_requests",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at"]
        verbose_name = "Archive Retrieval Request"
        verbose_name_plural = "Archive Retrieval Requests"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="doc_drhy_ten_num_uniq",
            ),
            models.UniqueConstraint(
                fields=["access_token"],
                name="doc_drhy_tok_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status"], name="doc_drhy_tnt_sts_idx"),
            models.Index(fields=["tenant", "archival_package"], name="doc_drhy_tnt_pkg_idx"),
            models.Index(fields=["tenant", "retrieval_tier"], name="doc_drhy_tnt_tier_idx"),
            models.Index(fields=["tenant", "re_archive_due_at"], name="doc_drhy_tnt_due_idx"),
            models.Index(fields=["tenant", "-requested_at"], name="doc_drhy_tnt_req_idx"),
            models.Index(fields=["tenant", "archival_package", "-requested_at"], name="doc_drhy_tnt_pkg_at_idx"),
            models.Index(fields=["tenant", "status", "re_archive_due_at"], name="doc_drhy_tnt_st_due_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def retrieval_tier_badge(self):
        return self.RETRIEVAL_TIER_CSS.get(self.retrieval_tier, "badge-slate")

    @property
    def request_type_badge(self):
        return self.REQUEST_TYPE_CSS.get(self.request_type, "badge-slate")

    @property
    def display_sla_hours(self):
        if self.estimated_sla_hours is None:
            return "—"
        return f"{self.estimated_sla_hours} h"

    @property
    def is_grant_expired(self):
        return bool(self.grant_expires_at and self.grant_expires_at <= timezone.now())

    @property
    def is_grant_exhausted(self):
        return (self.download_count or 0) >= (self.max_downloads or 0)

    @property
    def is_grant_usable(self):
        return (
            self.status in self.USABLE_GRANT_STATUSES
            and self.is_grant_active
            and self.revoked_at is None
            and bool(self.passcode_hash)
            and bool(self.grant_expires_at)
            and not self.is_grant_expired
            and not self.is_grant_exhausted
            and self.archival_package.oais_status not in ("quarantined", "destroyed")
        )

    def _allocate_access_token(self):
        for _ in range(5):
            candidate = secrets.token_urlsafe(32)
            if not ArchiveRetrievalRequest.objects.filter(access_token=candidate).exists():
                return candidate
        raise IntegrityError("Could not allocate a unique access token after 5 attempts.")

    def set_passcode(self, raw_passcode):
        self.passcode_hash = make_password(raw_passcode)

    def check_passcode(self, raw_passcode):
        if not self.passcode_hash:
            return False
        return check_password(raw_passcode or "", self.passcode_hash)

    def clean(self):
        super().clean()
        errors = {}
        if self.access_duration_hours is not None and not (1 <= self.access_duration_hours <= 720):
            errors["access_duration_hours"] = "Access duration must be between 1 and 720 hours."
        if self.max_downloads is not None and not (1 <= self.max_downloads <= 100):
            errors["max_downloads"] = "Maximum downloads must be between 1 and 100."
        if self.estimated_sla_hours is not None:
            if not self.estimated_sla_hours.is_finite():
                errors["estimated_sla_hours"] = "SLA hours must be a finite number."
            elif self.estimated_sla_hours < 0:
                errors["estimated_sla_hours"] = "SLA hours cannot be negative."
            elif self.estimated_sla_hours >= Decimal("10000"):
                errors["estimated_sla_hours"] = "SLA hours must be less than 10000."
        if self.tenant_id:
            for field_name in (
                "archival_package",
                "document",
                "target_volume",
                "recipient_party",
                "core_restore_record",
            ):
                related = getattr(self, field_name, None)
                if related is not None and getattr(related, "tenant_id", None) != self.tenant_id:
                    errors[field_name] = "Selected record belongs to another workspace."
        if (
            self.archival_package_id
            and self.document_id
            and self.archival_package.document_id != self.document_id
        ):
            errors["document"] = "Document must match the selected archival package's document."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        auto_token = not self.access_token
        if auto_token:
            self.access_token = self._allocate_access_token()
        for attempt in range(5):
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError as exc:
                if auto_token and "doc_drhy_tok_uniq" in str(exc) and attempt < 4:
                    self.access_token = self._allocate_access_token()
                    continue
                raise

    def mark_ready(self, now=None):
        ts = now or timezone.now()
        cooldown_days = 120
        if self.archival_package_id and self.archival_package.policy_id:
            cooldown_days = self.archival_package.policy.cooldown_days
        if not self.rehydrated_at:
            self.rehydrated_at = ts
        self.ready_at = ts
        self.re_archive_due_at = ts + timedelta(hours=self.access_duration_hours or 72)
        self.cooldown_until = ts + timedelta(days=cooldown_days)
        self.status = "ready"
        self.save()

    def issue_grant(self, raw_passcode, duration_hours=None, max_downloads=None, allow_download=None):
        now = timezone.now()
        hours = duration_hours if duration_hours is not None else (self.access_duration_hours or 72)
        if max_downloads is not None:
            self.max_downloads = max_downloads
        if allow_download is not None:
            self.allow_download = allow_download
        self.access_token = self._allocate_access_token()
        self.set_passcode(raw_passcode)
        self.grant_expires_at = now + timedelta(hours=hours)
        self.download_count = 0
        self.is_grant_active = True
        self.revoked_at = None
        self.revoked_by = None
        self.save()

    def revoke_grant(self, user):
        self.is_grant_active = False
        self.revoked_by = user
        self.revoked_at = timezone.now()
        self.status = "revoked"
        self.save()
