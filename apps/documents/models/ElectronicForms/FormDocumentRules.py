from django.core.exceptions import ValidationError
from django.db import models

from apps.documents.models._base import TenantNumbered
from apps.documents.models.VersionControl.Documents import Document


class FormDocumentRule(TenantNumbered):
    """Sub-module 13.15: Safe token-merge rule assembling drafts, documents, versions, and metadata from submissions."""

    NUMBER_PREFIX = "DFGN"

    TRIGGER_EVENT_CHOICES = (
        ("on_submit", "On Form Submit"),
        ("on_validation_pass", "On Validation Pass"),
        ("on_approval_complete", "On Approval Complete"),
        ("on_step_approved", "On Step Approved"),
        ("manual", "Manual Execution Only"),
    )

    OUTPUT_MODE_CHOICES = (
        ("create_draft", "Create Document Draft"),
        ("create_document", "Create Repository Document + v1.0"),
        ("create_version", "Append New Document Version"),
        ("populate_metadata_only", "Populate Metadata Only"),
    )

    OUTPUT_FORMAT_CHOICES = (
        ("html", "HTML"),
        ("markdown", "Markdown"),
        ("plain_text", "Plain Text"),
        ("json_snapshot", "JSON Snapshot"),
    )

    TRIGGER_EVENT_CSS = {
        "on_submit": "badge-info",
        "on_validation_pass": "badge-green",
        "on_approval_complete": "badge-green",
        "on_step_approved": "badge-amber",
        "manual": "badge-slate",
    }

    OUTPUT_MODE_CSS = {
        "create_draft": "badge-slate",
        "create_document": "badge-green",
        "create_version": "badge-info",
        "populate_metadata_only": "badge-amber",
    }

    OUTPUT_FORMAT_CSS = {
        "html": "badge-info",
        "markdown": "badge-slate",
        "plain_text": "badge-muted",
        "json_snapshot": "badge-amber",
    }

    form = models.ForeignKey(
        "documents.ElectronicForm",
        on_delete=models.CASCADE,
        related_name="document_rules",
    )
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True, db_index=True)
    priority = models.PositiveIntegerField(default=100)
    trigger_event = models.CharField(
        max_length=28,
        choices=TRIGGER_EVENT_CHOICES,
        default="on_submit",
        db_index=True,
    )
    output_mode = models.CharField(
        max_length=28,
        choices=OUTPUT_MODE_CHOICES,
        default="create_draft",
    )
    output_format = models.CharField(
        max_length=20,
        choices=OUTPUT_FORMAT_CHOICES,
        default="html",
        help_text="No binary PDF/DOCX renderer is installed; output formats are text-based.",
    )

    template = models.ForeignKey(
        "documents.DocumentTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )
    target_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )
    target_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
        help_text="Optional target document for create_version or populate_metadata_only.",
    )
    metadata_schema = models.ForeignKey(
        "documents.MetadataSchema",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )

    title_pattern = models.CharField(
        max_length=255,
        default="{{form_title}} - {{submission_number}}",
    )
    condition_json = models.JSONField(default=dict, blank=True)
    field_mapping_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Token-to-field mapping with optional safe transforms (uppercase, currency_2dp, date_iso, etc.).",
    )
    conditional_sections_json = models.JSONField(
        default=list,
        blank=True,
        help_text="Conditional inclusion rules keyed by TemplateSection id.",
    )
    metadata_mapping_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Mapping of DocumentMetadataValue field_name -> form field key.",
    )
    naming_tags_pattern = models.CharField(max_length=255, blank=True)
    target_document_type = models.CharField(
        max_length=40,
        choices=Document.DOCUMENT_TYPE_CHOICES,
        default="general",
    )
    target_classification = models.CharField(
        max_length=20,
        choices=Document.CLASSIFICATION_CHOICES,
        default="internal",
    )

    auto_declare_record = models.BooleanField(default=False)
    retention_schedule = models.ForeignKey(
        "documents.RetentionSchedule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )
    auto_start_approval = models.BooleanField(default=False)
    auto_start_process = models.BooleanField(default=False)
    process_definition = models.ForeignKey(
        "documents.DocumentProcessDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )
    webhook_trigger = models.ForeignKey(
        "documents.DocumentWebhookTrigger",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_document_rules",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["priority", "id"]
        verbose_name = "Form Document Rule"
        verbose_name_plural = "Form Document Rules"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dfgn_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "form"], name="doc_dfgn_tnt_frm_idx"),
            models.Index(fields=["tenant", "trigger_event"], name="doc_dfgn_tnt_trg_idx"),
            models.Index(fields=["tenant", "is_active"], name="doc_dfgn_tnt_act_idx"),
            models.Index(fields=["tenant", "form", "trigger_event"], name="doc_dfgn_tnt_frm_trg_idx"),
        ]

    def __str__(self):
        return f"{self.number} - {self.name}"

    @property
    def trigger_event_badge(self):
        return self.TRIGGER_EVENT_CSS.get(self.trigger_event, "badge-slate")

    @property
    def output_mode_badge(self):
        return self.OUTPUT_MODE_CSS.get(self.output_mode, "badge-slate")

    @property
    def output_format_badge(self):
        return self.OUTPUT_FORMAT_CSS.get(self.output_format, "badge-slate")

    def clean(self):
        super().clean()
        errors = {}
        if self.auto_declare_record and not self.retention_schedule_id:
            errors["retention_schedule"] = "Select a retention schedule when Auto Declare Record is enabled."
        if self.auto_start_process and not self.process_definition_id:
            errors["process_definition"] = "Select a BPM process definition when Auto Start Process is enabled."
        if self.tenant_id:
            fk_checks = (
                ("form", self.form_id, self.form if self.form_id else None),
                ("template", self.template_id, self.template if self.template_id else None),
                ("target_folder", self.target_folder_id, self.target_folder if self.target_folder_id else None),
                ("target_document", self.target_document_id, self.target_document if self.target_document_id else None),
                ("metadata_schema", self.metadata_schema_id, self.metadata_schema if self.metadata_schema_id else None),
                ("retention_schedule", self.retention_schedule_id, self.retention_schedule if self.retention_schedule_id else None),
                ("process_definition", self.process_definition_id, self.process_definition if self.process_definition_id else None),
                ("webhook_trigger", self.webhook_trigger_id, self.webhook_trigger if self.webhook_trigger_id else None),
            )
            for fname, fid, rel in fk_checks:
                if fid and rel is not None and getattr(rel, "tenant_id", None) != self.tenant_id:
                    errors[fname] = "Selected record must belong to the same workspace."
        if errors:
            raise ValidationError(errors)
