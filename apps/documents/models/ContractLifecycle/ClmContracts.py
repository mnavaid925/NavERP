from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.services.contract_lifecycle import (
    compute_notice_deadline,
    risk_tier_from_score,
    validate_no_cycle,
    validate_safe_http_url,
)


class ClmContract(TenantNumbered):
    """Central DMS contract lifecycle record wrapping documents.Document and eSignature metadata."""

    NUMBER_PREFIX = "DCLM"

    CONTRACT_TYPE_CHOICES = [
        ("msa", "Master Services Agreement"),
        ("sow", "Statement of Work"),
        ("nda", "Non-Disclosure Agreement"),
        ("dpa", "Data Processing Agreement"),
        ("sla", "Service Level Agreement"),
        ("saas_subscription", "SaaS Subscription"),
        ("procurement_supply", "Procurement & Supply"),
        ("service_agreement", "Service Agreement"),
        ("lease", "Lease Agreement"),
        ("employment", "Employment Contract"),
        ("partnership", "Partnership Agreement"),
        ("amendment", "Amendment"),
        ("renewal", "Renewal"),
        ("other", "Other"),
    ]

    DIRECTION_CHOICES = [
        ("buy_side", "Buy-Side"),
        ("sell_side", "Sell-Side"),
        ("mutual", "Mutual"),
        ("internal", "Internal"),
    ]

    LIFECYCLE_STAGE_CHOICES = [
        ("draft", "Draft"),
        ("internal_review", "Internal Review"),
        ("negotiation", "Negotiation"),
        ("pending_approval", "Pending Approval"),
        ("pending_signature", "Pending Signature"),
        ("executed", "Executed"),
        ("active", "Active"),
        ("expiring_soon", "Expiring Soon"),
        ("renewed", "Renewed"),
        ("terminated", "Terminated"),
        ("expired", "Expired"),
        ("archived", "Archived"),
    ]

    EXECUTION_METHOD_CHOICES = [
        ("native_dms", "Native DMS (Internal Signers Only)"),
        ("docusign", "DocuSign eSignature (Metadata)"),
        ("adobe_sign", "Adobe Acrobat Sign (Metadata)"),
        ("wet_ink", "Wet Ink / Offline"),
    ]

    ENVELOPE_STATUS_CHOICES = [
        ("not_sent", "Not Sent"),
        ("draft", "Draft"),
        ("sent", "Sent"),
        ("delivered", "Delivered"),
        ("signed", "Signed"),
        ("completed", "Completed"),
        ("declined", "Declined"),
        ("voided", "Voided"),
    ]

    TERM_TYPE_CHOICES = [
        ("fixed", "Fixed Term"),
        ("evergreen", "Evergreen"),
        ("auto_renewing", "Auto-Renewing"),
    ]

    RISK_TIER_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    SOURCE_MODULE_CHOICES = [
        ("none", "None (DMS Native)"),
        ("crm", "CRM"),
        ("scm", "SCM"),
        ("procurement", "Procurement"),
        ("sales", "Sales"),
        ("hrm", "HRM"),
        ("assets", "Assets"),
        ("projects", "Projects"),
        ("external", "External Legacy"),
    ]

    STAGE_CSS = {
        "draft": "badge-slate",
        "internal_review": "badge-info",
        "negotiation": "badge-amber",
        "pending_approval": "badge-amber",
        "pending_signature": "badge-amber",
        "executed": "badge-green",
        "active": "badge-green",
        "expiring_soon": "badge-amber",
        "renewed": "badge-green",
        "terminated": "badge-red",
        "expired": "badge-muted",
        "archived": "badge-muted",
    }

    ENVELOPE_CSS = {
        "not_sent": "badge-muted",
        "draft": "badge-slate",
        "sent": "badge-info",
        "delivered": "badge-info",
        "signed": "badge-amber",
        "completed": "badge-green",
        "declined": "badge-red",
        "voided": "badge-muted",
    }

    RISK_CSS = {
        "low": "badge-green",
        "medium": "badge-amber",
        "high": "badge-red",
        "critical": "badge-red",
    }

    DIRECTION_CSS = {
        "buy_side": "badge-info",
        "sell_side": "badge-green",
        "mutual": "badge-slate",
        "internal": "badge-muted",
    }

    ACTIVE_STAGES = ("executed", "active", "expiring_soon")

    title = models.CharField(max_length=255)
    contract_type = models.CharField(max_length=24, choices=CONTRACT_TYPE_CHOICES, default="msa", db_index=True)
    direction = models.CharField(max_length=16, choices=DIRECTION_CHOICES, default="buy_side", db_index=True)
    lifecycle_stage = models.CharField(max_length=24, choices=LIFECYCLE_STAGE_CHOICES, default="draft", db_index=True)

    execution_method = models.CharField(
        max_length=16, choices=EXECUTION_METHOD_CHOICES, default="native_dms", db_index=True
    )
    external_envelope_id = models.CharField(max_length=128, blank=True, default="")
    external_envelope_status = models.CharField(
        max_length=16, choices=ENVELOPE_STATUS_CHOICES, default="not_sent", db_index=True
    )
    external_signing_url = models.URLField(max_length=500, blank=True, default="")

    governing_law = models.CharField(max_length=100, blank=True, default="")
    jurisdiction = models.CharField(max_length=80, blank=True, default="")
    total_contract_value = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    annual_contract_value = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    effective_date = models.DateField(null=True, blank=True)
    expiration_date = models.DateField(null=True, blank=True)
    term_type = models.CharField(max_length=16, choices=TERM_TYPE_CHOICES, default="fixed")
    auto_renew = models.BooleanField(default=False)
    renewal_term_months = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    renewal_notice_days = models.PositiveIntegerField(
        default=30, validators=[MaxValueValidator(36500)]
    )
    notice_deadline = models.DateField(null=True, blank=True, editable=False)

    risk_score = models.PositiveSmallIntegerField(default=0, editable=False, validators=[MaxValueValidator(100)])
    risk_tier = models.CharField(
        max_length=12, choices=RISK_TIER_CHOICES, default="low", editable=False, db_index=True
    )
    selected_clauses_json = models.JSONField(blank=True, default=list)
    assembly_notes = models.TextField(blank=True, default="")
    termination_reason = models.TextField(blank=True, default="")

    # Soft lineage pointer to authoritative commercial sibling contract tables (zero hard coupling).
    source_module = models.CharField(max_length=16, choices=SOURCE_MODULE_CHOICES, default="none")
    source_ref_number = models.CharField(max_length=64, blank=True, default="")

    # Cycle-time milestone timestamps (workflow-owned; excluded from create/edit forms).
    submitted_for_review_at = models.DateTimeField(null=True, blank=True, editable=False)
    negotiation_started_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    sent_for_signature_at = models.DateTimeField(null=True, blank=True, editable=False)
    executed_at = models.DateTimeField(null=True, blank=True, editable=False)
    terminated_at = models.DateTimeField(null=True, blank=True, editable=False)

    parent_contract = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="child_contracts",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    active_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_active_contracts",
    )
    template = models.ForeignKey(
        "documents.DocumentTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    draft = models.ForeignKey(
        "documents.DocumentDraft",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    intake_submission = models.ForeignKey(
        "documents.ElectronicFormSubmission",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    approval_workflow = models.ForeignKey(
        "documents.DocumentApprovalWorkflow",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    esign_connector = models.ForeignKey(
        "documents.DocumentExternalConnector",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_esign_contracts",
    )
    certificate_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_certificate_contracts",
    )
    counterparty = models.ForeignKey(
        "core.Party",
        on_delete=models.PROTECT,
        related_name="clm_contracts",
    )
    org_unit = models.ForeignKey(
        "core.OrgUnit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_clm_contracts",
    )
    legal_counsel = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="legal_counsel_clm_contracts",
    )
    # GLOBAL table (no tenant field) — intentionally excluded from tenant FK checks.
    currency = models.ForeignKey(
        "accounting.Currency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )
    payment_term = models.ForeignKey(
        "accounting.PaymentTerm",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_contracts",
    )

    class Meta:
        ordering = ["-updated_at", "-id"]
        verbose_name = "CLM Contract"
        verbose_name_plural = "CLM Contracts"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dclm_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "lifecycle_stage"], name="doc_dclm_tnt_stg_idx"),
            models.Index(fields=["tenant", "contract_type"], name="doc_dclm_tnt_typ_idx"),
            models.Index(fields=["tenant", "direction"], name="doc_dclm_tnt_dir_idx"),
            models.Index(fields=["tenant", "expiration_date"], name="doc_dclm_tnt_exp_idx"),
            models.Index(fields=["tenant", "notice_deadline"], name="doc_dclm_tnt_ntc_idx"),
            models.Index(fields=["tenant", "counterparty"], name="doc_dclm_tnt_cpy_idx"),
            models.Index(fields=["tenant", "external_envelope_status"], name="doc_dclm_tnt_env_idx"),
            models.Index(fields=["tenant", "owner"], name="doc_dclm_tnt_own_idx"),
            models.Index(fields=["tenant", "risk_tier"], name="doc_dclm_tnt_rsk_idx"),
            models.Index(fields=["tenant", "-updated_at"], name="doc_dclm_tnt_upd_idx"),
            models.Index(fields=["tenant", "-sent_for_signature_at"], name="doc_dclm_tnt_snt_idx"),
            models.Index(fields=["tenant", "lifecycle_stage", "expiration_date"], name="doc_dclm_tnt_stg_exp_idx"),
            models.Index(fields=["tenant", "source_module"], name="doc_dclm_tnt_src_idx"),
            models.Index(fields=["tenant", "execution_method"], name="doc_dclm_tnt_mtd_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def stage_badge(self) -> str:
        return self.STAGE_CSS.get(self.lifecycle_stage, "badge-slate")

    @property
    def envelope_badge(self) -> str:
        return self.ENVELOPE_CSS.get(self.external_envelope_status, "badge-slate")

    @property
    def risk_badge(self) -> str:
        return self.RISK_CSS.get(self.risk_tier, "badge-slate")

    @property
    def direction_badge(self) -> str:
        return self.DIRECTION_CSS.get(self.direction, "badge-slate")

    @property
    def days_to_expiry(self) -> int | None:
        if self.expiration_date is None:
            return None
        return (self.expiration_date - timezone.localdate()).days

    @property
    def is_expiring_soon(self) -> bool:
        days = self.days_to_expiry
        return bool(days is not None and 0 <= days <= 60 and self.lifecycle_stage in self.ACTIVE_STAGES)

    @property
    def in_notice_window(self) -> bool:
        if self.notice_deadline is None or self.expiration_date is None:
            return False
        today = timezone.localdate()
        return self.lifecycle_stage in self.ACTIVE_STAGES and self.notice_deadline <= today <= self.expiration_date

    @property
    def cycle_time_days(self) -> Decimal | None:
        if self.executed_at is None or self.created_at is None or self.executed_at < self.created_at:
            return None
        days = Decimal(str((self.executed_at - self.created_at).total_seconds())) / Decimal("86400")
        return days.quantize(Decimal("0.1"))

    def clean(self):
        super().clean()
        errors = {}

        if self.effective_date and self.expiration_date and self.expiration_date < self.effective_date:
            errors["expiration_date"] = "Expiration date must be on or after effective date."

        if self.external_signing_url:
            try:
                self.external_signing_url = validate_safe_http_url(self.external_signing_url)
            except ValidationError as exc:
                errors["external_signing_url"] = exc.messages

        if self.active_version_id:
            if not self.document_id:
                errors["active_version"] = "Select a linked Document before setting an active version."
            elif self.active_version.document_id != self.document_id:
                errors["active_version"] = "Active version must belong to the linked Document."

        if self.approval_workflow_id:
            if not self.document_id:
                errors["approval_workflow"] = "Select a linked Document before setting an approval workflow."
            elif self.approval_workflow.document_id != self.document_id:
                errors["approval_workflow"] = "Approval workflow must belong to the linked Document."

        if self.esign_connector_id and self.esign_connector.connector_family != "esignature":
            errors["esign_connector"] = "Selected connector must belong to the eSignature family."

        if self.source_module == "none" and (self.source_ref_number or "").strip():
            errors["source_ref_number"] = "Select a source module before specifying a reference number."

        if self.selected_clauses_json is not None and not isinstance(self.selected_clauses_json, list):
            errors["selected_clauses_json"] = "Selected clauses snapshot must be a JSON list."

        # Check tenant ownership on ALL tenant-owned FKs (explicitly excluding global `currency`).
        if self.tenant_id:
            tenant_fks = (
                "parent_contract",
                "document",
                "active_version",
                "template",
                "draft",
                "intake_submission",
                "approval_workflow",
                "esign_connector",
                "certificate_document",
                "counterparty",
                "org_unit",
                "owner",
                "legal_counsel",
                "payment_term",
            )
            for fk_name in tenant_fks:
                fk_obj = getattr(self, fk_name, None) if getattr(self, f"{fk_name}_id", None) else None
                if fk_obj is not None and getattr(fk_obj, "tenant_id", None) != self.tenant_id:
                    errors[fk_name] = "Selected record belongs to another workspace."

        if errors:
            raise ValidationError(errors)

        validate_no_cycle(self, "parent_contract", label="contract")

    def save(self, *args, **kwargs):
        self.notice_deadline = compute_notice_deadline(
            self.expiration_date,
            self.renewal_notice_days,
            term_type=self.term_type,
        )
        self.risk_tier = risk_tier_from_score(self.risk_score)
        return super().save(*args, **kwargs)
