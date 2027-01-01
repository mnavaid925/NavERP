from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.services.contract_lifecycle import compute_alert_trigger_date


class ClmObligation(TenantNumbered):
    """Post-signature contract obligation, milestone, SLA target, or renewal notice item."""

    NUMBER_PREFIX = "DOBL"

    OBLIGATION_TYPE_CHOICES = [
        ("deliverable", "Deliverable"),
        ("payment_milestone", "Payment Milestone"),
        ("renewal_notice", "Renewal Notice"),
        ("auto_renewal_opt_out", "Auto-Renewal Opt-Out"),
        ("sla_target", "SLA Target"),
        ("regulatory_compliance", "Regulatory Compliance"),
        ("insurance_cert", "Insurance Certificate"),
        ("audit_report", "Audit Report"),
        ("confidentiality_return", "Confidentiality / Data Return"),
        ("price_uplift_cap", "Price Uplift Cap"),
        ("penalty_liquidated_damages", "Penalty / Liquidated Damages"),
        ("other", "Other"),
    ]

    RESPONSIBLE_PARTY_CHOICES = [
        ("internal", "Internal"),
        ("counterparty", "Counterparty"),
        ("mutual", "Mutual"),
    ]

    FREQUENCY_CHOICES = [
        ("one_time", "One-Time"),
        ("monthly", "Monthly"),
        ("quarterly", "Quarterly"),
        ("semi_annual", "Semi-Annual"),
        ("annual", "Annual"),
        ("event_triggered", "Event-Triggered"),
    ]

    RISK_LEVEL_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("in_progress", "In Progress"),
        ("at_risk", "At Risk"),
        ("completed", "Completed"),
        ("breached", "Breached"),
        ("waived", "Waived"),
        ("superseded", "Superseded"),
    ]

    STATUS_CSS = {
        "pending": "badge-slate",
        "in_progress": "badge-info",
        "at_risk": "badge-amber",
        "completed": "badge-green",
        "breached": "badge-red",
        "waived": "badge-muted",
        "superseded": "badge-muted",
    }

    RISK_CSS = {
        "low": "badge-green",
        "medium": "badge-amber",
        "high": "badge-red",
        "critical": "badge-red",
    }

    TYPE_CSS = {
        "deliverable": "badge-info",
        "payment_milestone": "badge-green",
        "renewal_notice": "badge-amber",
        "auto_renewal_opt_out": "badge-amber",
        "sla_target": "badge-info",
        "regulatory_compliance": "badge-amber",
        "insurance_cert": "badge-slate",
        "audit_report": "badge-slate",
        "confidentiality_return": "badge-amber",
        "price_uplift_cap": "badge-info",
        "penalty_liquidated_damages": "badge-red",
        "other": "badge-muted",
    }

    OPEN_STATUSES = ("pending", "in_progress", "at_risk")

    contract = models.ForeignKey(
        "documents.ClmContract",
        on_delete=models.CASCADE,
        related_name="obligations",
    )
    clause = models.ForeignKey(
        "documents.ClmClause",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="obligations",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    obligation_type = models.CharField(
        max_length=32, choices=OBLIGATION_TYPE_CHOICES, default="deliverable", db_index=True
    )
    responsible_party = models.CharField(
        max_length=16, choices=RESPONSIBLE_PARTY_CHOICES, default="internal", db_index=True
    )
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default="one_time")

    due_date = models.DateField(null=True, blank=True, db_index=True)
    next_review_date = models.DateField(null=True, blank=True)
    notice_lead_days = models.PositiveIntegerField(
        default=15, validators=[MaxValueValidator(36500)]
    )
    alert_trigger_date = models.DateField(null=True, blank=True, editable=False, db_index=True)

    sla_metric_target = models.CharField(max_length=120, blank=True, default="")
    sla_actual_value = models.CharField(max_length=120, blank=True, default="")
    financial_exposure = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    risk_level = models.CharField(max_length=12, choices=RISK_LEVEL_CHOICES, default="low", db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending", db_index=True)

    completed_at = models.DateTimeField(null=True, blank=True, editable=False)
    recurrence_count = models.PositiveIntegerField(default=0, editable=False)
    evidence_notes = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_clm_obligations",
    )
    owner_role = models.ForeignKey(
        "accounts.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_role_obligations",
    )
    org_unit = models.ForeignKey(
        "core.OrgUnit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_obligations",
    )
    # GLOBAL table (no tenant field) — intentionally excluded from tenant FK checks.
    currency = models.ForeignKey(
        "accounting.Currency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_obligations",
    )
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="completed_clm_obligations",
    )
    evidence_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_evidence_obligations",
    )
    task = models.ForeignKey(
        "documents.DocumentTask",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_obligations",
    )

    class Meta:
        ordering = ["due_date", "-risk_level", "-id"]
        verbose_name = "CLM Obligation"
        verbose_name_plural = "CLM Obligations"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dobl_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "contract"], name="doc_dobl_tnt_ctr_idx"),
            models.Index(fields=["tenant", "status"], name="doc_dobl_tnt_sts_idx"),
            models.Index(fields=["tenant", "due_date"], name="doc_dobl_tnt_due_idx"),
            models.Index(fields=["tenant", "alert_trigger_date"], name="doc_dobl_tnt_alt_idx"),
            models.Index(fields=["tenant", "obligation_type"], name="doc_dobl_tnt_typ_idx"),
            models.Index(fields=["tenant", "owner"], name="doc_dobl_tnt_own_idx"),
            models.Index(fields=["tenant", "risk_level"], name="doc_dobl_tnt_rsk_idx"),
            models.Index(fields=["tenant", "status", "due_date"], name="doc_dobl_tnt_sts_due_idx"),
            models.Index(fields=["tenant", "frequency"], name="doc_dobl_tnt_frq_idx"),
            models.Index(fields=["tenant", "responsible_party"], name="doc_dobl_tnt_rsp_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def status_badge(self) -> str:
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def risk_badge(self) -> str:
        return self.RISK_CSS.get(self.risk_level, "badge-slate")

    @property
    def type_badge(self) -> str:
        return self.TYPE_CSS.get(self.obligation_type, "badge-slate")

    @property
    def is_overdue(self) -> bool:
        return bool(self.due_date and self.status in self.OPEN_STATUSES and self.due_date < timezone.localdate())

    @property
    def is_due_soon(self) -> bool:
        if not self.due_date or self.status not in self.OPEN_STATUSES:
            return False
        today = timezone.localdate()
        return today <= self.due_date <= today + timedelta(days=30)

    @property
    def in_alert_window(self) -> bool:
        if not self.alert_trigger_date or not self.due_date or self.status not in self.OPEN_STATUSES:
            return False
        today = timezone.localdate()
        return self.alert_trigger_date <= today <= self.due_date

    def clean(self):
        super().clean()
        errors = {}
        # Check tenant ownership on tenant-owned FKs (explicitly excluding global `currency`).
        if self.tenant_id:
            tenant_fks = (
                "contract",
                "clause",
                "owner",
                "owner_role",
                "org_unit",
                "completed_by",
                "evidence_document",
                "task",
            )
            for fk_name in tenant_fks:
                fk_obj = getattr(self, fk_name, None) if getattr(self, f"{fk_name}_id", None) else None
                if fk_obj is not None and getattr(fk_obj, "tenant_id", None) != self.tenant_id:
                    errors[fk_name] = "Selected record belongs to another workspace."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.alert_trigger_date = compute_alert_trigger_date(self.due_date, self.notice_lead_days)
        return super().save(*args, **kwargs)
