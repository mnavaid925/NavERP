import hashlib
import hmac
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction

from apps.documents.models._base import TenantNumbered
from apps.documents.services.electronic_forms import canonical_submission_hash


class ElectronicFormSubmission(TenantNumbered):
    """Sub-module 13.15: Immutable-snapshot submission for ElectronicForm across web, mobile, and kiosk channels.

    Named ElectronicFormSubmission (DFSB-) to avoid colliding with crm.FormSubmission (marketing web-to-lead).
    """

    NUMBER_PREFIX = "DFSB"

    CHANNEL_CHOICES = (
        ("web", "Web Browser"),
        ("mobile", "Mobile Responsive"),
        ("kiosk", "Kiosk Station"),
        ("internal_staff", "Internal Staff Entry"),
        ("api_import", "API / Import"),
        ("offline_synced", "Offline Synced"),
    )

    STATUS_CHOICES = (
        ("draft", "Draft (In Progress)"),
        ("submitted", "Submitted"),
        ("validating", "Validating"),
        ("pending_approval", "Pending Approval"),
        ("changes_requested", "Changes Requested"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("completed", "Completed"),
        ("spam", "Flagged as Spam"),
        ("withdrawn", "Withdrawn"),
    )

    VALIDATION_STATUS_CHOICES = (
        ("valid", "Valid"),
        ("invalid", "Invalid"),
        ("warning", "Warning"),
    )

    STATUS_CSS = {
        "draft": "badge-slate",
        "submitted": "badge-info",
        "validating": "badge-info",
        "pending_approval": "badge-amber",
        "changes_requested": "badge-amber",
        "approved": "badge-green",
        "rejected": "badge-red",
        "completed": "badge-green",
        "spam": "badge-red",
        "withdrawn": "badge-muted",
    }

    CHANNEL_CSS = {
        "web": "badge-info",
        "mobile": "badge-info",
        "kiosk": "badge-amber",
        "internal_staff": "badge-slate",
        "api_import": "badge-slate",
        "offline_synced": "badge-muted",
    }

    VALIDATION_STATUS_CSS = {
        "valid": "badge-green",
        "invalid": "badge-red",
        "warning": "badge-amber",
    }

    form = models.ForeignKey(
        "documents.ElectronicForm",
        on_delete=models.CASCADE,
        related_name="submissions",
    )
    submission_channel = models.CharField(
        max_length=20,
        choices=CHANNEL_CHOICES,
        default="web",
        db_index=True,
    )
    form_version_snapshot = models.PositiveIntegerField(default=1)
    schema_snapshot_json = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=24,
        choices=STATUS_CHOICES,
        default="draft",
        db_index=True,
    )

    response_data_json = models.JSONField(default=dict, blank=True)
    computed_values_json = models.JSONField(default=dict, blank=True)
    validation_status = models.CharField(
        max_length=16,
        choices=VALIDATION_STATUS_CHOICES,
        default="valid",
        db_index=True,
    )
    validation_errors_json = models.JSONField(default=list, blank=True)
    step_history_json = models.JSONField(default=list, blank=True)
    current_step_order = models.PositiveIntegerField(default=0)

    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completion_seconds = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Derived from submitted_at - started_at. NULL means timing was unavailable (NULL != 0).",
    )
    total_visible_fields = models.PositiveIntegerField(default=0)
    answered_fields_count = models.PositiveIntegerField(default=0)
    field_completion_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Derived excluding skipped/branched fields. NULL when no answerable fields.",
    )
    last_field_interacted = models.CharField(max_length=80, blank=True)

    offline_client_id = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        help_text="Idempotency key for offline-cached client submissions.",
    )
    resume_token_hash = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        editable=False,
        help_text="SHA-256 hash of save-and-resume token; plaintext token is never persisted.",
    )

    submitter_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_form_submissions",
    )
    submitter_party = models.ForeignKey(
        "core.Party",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_form_submissions",
    )
    submitter_name = models.CharField(max_length=150, blank=True)
    submitter_email = models.EmailField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)

    consent_captured = models.BooleanField(default=False)
    consent_timestamp = models.DateTimeField(null=True, blank=True)
    consent_record = models.ForeignKey(
        "core.ConsentRecord",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_form_submissions",
    )
    signature_data_ref = models.CharField(max_length=128, blank=True)
    submission_hash = models.CharField(max_length=64, blank=True, editable=False)
    uploaded_attachment = models.FileField(
        upload_to="documents/electronic_forms/%Y/%m/",
        null=True,
        blank=True,
    )
    kiosk_device = models.ForeignKey(
        "documents.MobileDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_form_submissions",
    )

    generated_draft = models.ForeignKey(
        "documents.DocumentDraft",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    generated_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    generated_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    approval_workflow = models.ForeignKey(
        "documents.DocumentApprovalWorkflow",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    process_instance = models.ForeignKey(
        "documents.DocumentProcessInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    record_declaration = models.ForeignKey(
        "documents.RecordDeclaration",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_form_submissions",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Electronic Form Submission"
        verbose_name_plural = "Electronic Form Submissions"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dfsb_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "form"], name="doc_dfsb_tnt_frm_idx"),
            models.Index(fields=["tenant", "status"], name="doc_dfsb_tnt_sts_idx"),
            models.Index(fields=["tenant", "submission_channel"], name="doc_dfsb_tnt_chn_idx"),
            models.Index(fields=["tenant", "submitted_at"], name="doc_dfsb_tnt_sub_idx"),
            models.Index(fields=["tenant", "offline_client_id"], name="doc_dfsb_tnt_off_idx"),
            models.Index(fields=["tenant", "validation_status"], name="doc_dfsb_tnt_val_idx"),
            models.Index(fields=["tenant", "form", "ip_address", "created_at"], name="doc_dfsb_tnt_frm_ip_crt_idx"),
            models.Index(fields=["tenant", "created_at"], name="doc_dfsb_tnt_crt_idx"),
            models.Index(fields=["tenant", "form", "created_at"], name="doc_dfsb_tnt_frm_crt_idx"),
            models.Index(fields=["tenant", "form", "status"], name="doc_dfsb_tnt_frm_sts_idx"),
            models.Index(fields=["tenant", "status", "submitted_at"], name="doc_dfsb_tnt_sts_sub_idx"),
        ]

    def __str__(self):
        return f"{self.number} - {self.form.number} ({self.get_status_display()})"

    @classmethod
    def hash_resume_token(cls, raw_token):
        return hashlib.sha256(str(raw_token).encode("utf-8")).hexdigest()

    def issue_resume_token(self):
        """Generate a save-and-resume token, store only its SHA-256 hash, return raw token."""
        for _ in range(5):
            raw = secrets.token_urlsafe(32)
            digest = self.hash_resume_token(raw)
            if not ElectronicFormSubmission.objects.filter(resume_token_hash=digest).exclude(pk=self.pk).exists():
                self.resume_token_hash = digest
                return raw
        raise IntegrityError("Could not allocate a unique resume_token_hash after 5 attempts.")

    def clear_resume_token(self):
        self.resume_token_hash = None

    def compute_submission_hash(self):
        return canonical_submission_hash(self.response_data_json)

    def verify_integrity(self):
        if not self.submission_hash:
            return None
        expected = self.compute_submission_hash()
        return hmac.compare_digest(str(self.submission_hash), expected)

    def compute_completion_seconds(self):
        if self.started_at and self.submitted_at and self.submitted_at >= self.started_at:
            return int((self.submitted_at - self.started_at).total_seconds())
        return None

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def channel_badge(self):
        return self.CHANNEL_CSS.get(self.submission_channel, "badge-slate")

    @property
    def validation_status_badge(self):
        return self.VALIDATION_STATUS_CSS.get(self.validation_status, "badge-slate")

    @property
    def submitter_display(self):
        if self.submitter_name:
            return self.submitter_name
        if self.submitter_user_id:
            return self.submitter_user.get_full_name() or self.submitter_user.username
        if self.submitter_email:
            return self.submitter_email
        return "Anonymous"

    def clean(self):
        super().clean()
        errors = {}
        if not isinstance(self.response_data_json, dict):
            errors["response_data_json"] = "Response data must be a JSON object."
        if self.tenant_id:
            fk_checks = (
                ("form", self.form_id, self.form if self.form_id else None),
                ("submitter_user", self.submitter_user_id, self.submitter_user if self.submitter_user_id else None),
                ("submitter_party", self.submitter_party_id, self.submitter_party if self.submitter_party_id else None),
                ("consent_record", self.consent_record_id, self.consent_record if self.consent_record_id else None),
                ("kiosk_device", self.kiosk_device_id, self.kiosk_device if self.kiosk_device_id else None),
                ("generated_draft", self.generated_draft_id, self.generated_draft if self.generated_draft_id else None),
                ("generated_document", self.generated_document_id, self.generated_document if self.generated_document_id else None),
                ("generated_version", self.generated_version_id, self.generated_version if self.generated_version_id else None),
                ("approval_workflow", self.approval_workflow_id, self.approval_workflow if self.approval_workflow_id else None),
                ("process_instance", self.process_instance_id, self.process_instance if self.process_instance_id else None),
                ("record_declaration", self.record_declaration_id, self.record_declaration if self.record_declaration_id else None),
            )
            for fname, fid, rel in fk_checks:
                if fid and rel is not None and getattr(rel, "tenant_id", None) != self.tenant_id:
                    errors[fname] = "Selected record must belong to the same workspace."
        if errors:
            raise ValidationError(errors)
