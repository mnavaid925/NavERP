from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import BooleanField, Exists, OuterRef, Value
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.VersionControl.Documents import Document


class ArchivePolicy(TenantNumbered):
    """Automated or manual archival trigger and default preservation policy."""

    NUMBER_PREFIX = "DARC"

    TRIGGER_TYPE_CHOICES = (
        ("age_created", "Age Since Created"),
        ("age_modified", "Age Since Last Modified"),
        ("age_published", "Age Since Published"),
        ("event_superseded", "Event: Superseded"),
        ("event_cutoff", "Event: Retention Cutoff"),
        ("event_workflow_completed", "Event: Workflow Approved"),
        ("event_contract_closed", "Event: Contract Closed"),
        ("manual", "Manual Selection Only"),
    )

    TARGET_DOCUMENT_TYPE_CHOICES = (
        ("all", "All Document Types"),
    ) + Document.DOCUMENT_TYPE_CHOICES

    MIN_CLASSIFICATION_CHOICES = (
        ("public", "Public"),
        ("internal", "Internal Use Only"),
        ("confidential", "Confidential"),
        ("restricted", "Strictly Restricted"),
    )

    TARGET_FORMAT_CHOICES = (
        ("original", "Keep Original Format"),
        ("pdf_a_1b", "PDF/A-1b (ISO 19005-1)"),
        ("pdf_a_2b", "PDF/A-2b (ISO 19005-2)"),
        ("pdf_a_3b", "PDF/A-3b (ISO 19005-3)"),
        ("tiff_uncompressed", "TIFF Uncompressed"),
        ("xml_utf8", "XML (UTF-8)"),
    )

    PACKAGE_FORMAT_CHOICES = (
        ("bagit", "BagIt (RFC 8493)"),
        ("mets_premis", "METS + PREMIS"),
        ("zip_manifest", "ZIP + JSON Manifest"),
        ("native_flat", "Native Flat Package"),
    )

    WORM_MODE_CHOICES = (
        ("none", "None (Standard Storage)"),
        ("governance", "Governance Mode (Admin Override)"),
        ("compliance", "Compliance Mode (Immutable)"),
    )

    REHYDRATION_TIER_CHOICES = (
        ("instant", "Instant"),
        ("expedited", "Expedited"),
        ("standard", "Standard"),
        ("high_priority", "High Priority"),
        ("bulk", "Bulk"),
    )

    TRIGGER_TYPE_CSS = {
        "age_created": "badge-info",
        "age_modified": "badge-info",
        "age_published": "badge-info",
        "event_superseded": "badge-amber",
        "event_cutoff": "badge-amber",
        "event_workflow_completed": "badge-green",
        "event_contract_closed": "badge-slate",
        "manual": "badge-muted",
    }

    WORM_MODE_CSS = {
        "none": "badge-muted",
        "governance": "badge-amber",
        "compliance": "badge-red",
    }

    CLASSIFICATION_RANK = {
        "public": 0,
        "internal": 1,
        "confidential": 2,
        "restricted": 3,
    }

    name = models.CharField(max_length=200)
    code = models.CharField(max_length=50)
    description = models.TextField(blank=True)
    trigger_type = models.CharField(
        max_length=32,
        choices=TRIGGER_TYPE_CHOICES,
        default="age_modified",
    )
    age_threshold_days = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Required for age-based triggers. No background sweep runs automatically in NavERP; used by preview.",
    )
    target_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archive_policies",
        help_text="Optional destination/scoping folder reference (Document has no direct folder FK; preview filters by type, classification, department, and trigger).",
    )
    target_document_type = models.CharField(
        max_length=40,
        choices=TARGET_DOCUMENT_TYPE_CHOICES,
        default="all",
    )
    min_classification = models.CharField(
        max_length=20,
        choices=MIN_CLASSIFICATION_CHOICES,
        default="internal",
    )
    retention_schedule = models.ForeignKey(
        "documents.RetentionSchedule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archive_policies",
    )
    target_volume = models.ForeignKey(
        "documents.StorageVolume",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archive_policies",
        help_text="Preferred destination StorageVolume (e.g., cold or glacier_archive tier).",
    )
    workflow_definition = models.ForeignKey(
        "documents.DocumentProcessDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archive_policies",
    )
    department = models.ForeignKey(
        "core.OrgUnit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_archive_policies",
    )
    default_target_format = models.CharField(
        max_length=25,
        choices=TARGET_FORMAT_CHOICES,
        default="pdf_a_2b",
    )
    default_package_format = models.CharField(
        max_length=20,
        choices=PACKAGE_FORMAT_CHOICES,
        default="bagit",
    )
    default_worm_mode = models.CharField(
        max_length=16,
        choices=WORM_MODE_CHOICES,
        default="governance",
    )
    default_worm_retention_years = models.PositiveIntegerField(default=7)
    auto_normalize_on_archive = models.BooleanField(default=True)
    auto_anchor_on_archive = models.BooleanField(default=False)
    requires_approval = models.BooleanField(default=False)
    default_rehydration_tier = models.CharField(
        max_length=20,
        choices=REHYDRATION_TIER_CHOICES,
        default="standard",
    )
    cooldown_days = models.PositiveIntegerField(
        default=120,
        help_text="Minimum days after rehydration before a document should be re-archived (anti-thrash).",
    )
    fixity_check_interval_days = models.PositiveIntegerField(
        default=90,
        help_text="Recorded fixity audit cadence in days (checks run manually on demand in NavERP).",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    priority = models.PositiveIntegerField(default=100)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_archive_policies",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["priority", "code"]
        verbose_name = "Archive Policy"
        verbose_name_plural = "Archive Policies"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="doc_darc_ten_num_uniq",
            ),
            models.UniqueConstraint(
                fields=["tenant", "code"],
                name="doc_darc_tnt_code_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "trigger_type"], name="doc_darc_tnt_trg_idx"),
            models.Index(fields=["tenant", "is_active"], name="doc_darc_tnt_act_idx"),
            models.Index(fields=["tenant", "target_volume"], name="doc_darc_tnt_vol_idx"),
            models.Index(fields=["tenant", "priority", "code"], name="doc_darc_tnt_pri_cd_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.name} ({self.code})"

    @property
    def status_badge(self):
        return "badge-green" if self.is_active else "badge-muted"

    @property
    def trigger_type_badge(self):
        return self.TRIGGER_TYPE_CSS.get(self.trigger_type, "badge-slate")

    @property
    def worm_mode_badge(self):
        return self.WORM_MODE_CSS.get(self.default_worm_mode, "badge-slate")

    def clean(self):
        super().clean()
        errors = {}
        if self.code:
            self.code = self.code.strip().upper()
        if self.trigger_type.startswith("age_"):
            if not self.age_threshold_days or self.age_threshold_days < 1:
                errors["age_threshold_days"] = "Age threshold days must be at least 1 for age-based triggers."
        if self.age_threshold_days is not None and self.age_threshold_days > 36500:
            errors["age_threshold_days"] = "Age threshold days cannot exceed 36500."
        if self.default_worm_mode != "none" and self.default_worm_retention_years < 1:
            errors["default_worm_retention_years"] = "WORM retention years must be at least 1 when WORM mode is enabled."
        if self.default_worm_retention_years is not None and self.default_worm_retention_years > 100:
            errors["default_worm_retention_years"] = "WORM retention years cannot exceed 100."
        if self.cooldown_days is not None and self.cooldown_days > 3650:
            errors["cooldown_days"] = "Cooldown days cannot exceed 3650."
        if self.fixity_check_interval_days < 1 or self.fixity_check_interval_days > 3650:
            errors["fixity_check_interval_days"] = "Fixity check interval must be between 1 and 3650 days."
        if self.tenant_id:
            for field_name in (
                "target_folder",
                "retention_schedule",
                "target_volume",
                "workflow_definition",
                "department",
            ):
                related = getattr(self, field_name, None)
                if related is not None and getattr(related, "tenant_id", None) != self.tenant_id:
                    errors[field_name] = "Selected record belongs to another workspace."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def get_eligible_documents(self, include_preview_data=True):
        """Return non-archived tenant Documents matching this policy's dry-run eligibility criteria.

        Note: Document has no direct folder foreign key in apps/documents, so target_folder
        acts as an archival destination/reference metadata link and does not restrict preview rows.
        """
        qs = Document.objects.filter(tenant_id=self.tenant_id).exclude(status="archived")
        if include_preview_data:
            qs = qs.select_related("owner", "department")
        if self.target_document_type and self.target_document_type != "all":
            qs = qs.filter(document_type=self.target_document_type)
        if self.department_id:
            qs = qs.filter(department_id=self.department_id)

        min_rank = self.CLASSIFICATION_RANK.get(self.min_classification, 0)
        allowed_classes = [k for k, v in self.CLASSIFICATION_RANK.items() if v >= min_rank]
        if allowed_classes:
            qs = qs.filter(classification__in=allowed_classes)

        now = timezone.now()
        empty = False
        if self.trigger_type == "manual":
            empty = True
        elif self.trigger_type.startswith("age_"):
            if not self.age_threshold_days or self.age_threshold_days < 1:
                empty = True
            else:
                days = self.age_threshold_days
                if self.trigger_type == "age_created":
                    qs = qs.filter(created_at__lte=now - timedelta(days=days))
                elif self.trigger_type == "age_modified":
                    qs = qs.filter(updated_at__lte=now - timedelta(days=days))
                elif self.trigger_type == "age_published":
                    qs = qs.filter(status="published", updated_at__lte=now - timedelta(days=days))
        elif self.trigger_type == "event_superseded":
            qs = qs.filter(status="superseded")
        elif self.trigger_type == "event_cutoff":
            cutoff_exists = RecordDeclaration.objects.filter(
                tenant_id=self.tenant_id,
                document_id=OuterRef("pk"),
                record_status__in=["cutoff", "pending_disposition"],
            )
            qs = qs.filter(Exists(cutoff_exists))
        elif self.trigger_type == "event_workflow_completed":
            approved_exists = DocumentApprovalWorkflow.objects.filter(
                tenant_id=self.tenant_id,
                document_id=OuterRef("pk"),
                status="approved",
            )
            qs = qs.filter(Exists(approved_exists))
        elif self.trigger_type == "event_contract_closed":
            qs = qs.filter(document_type="contract", status__in=["superseded", "deprecated"])
        else:
            empty = True

        if empty:
            qs = qs.none()
            if include_preview_data:
                return qs.annotate(has_active_hold=Value(False, output_field=BooleanField()))
            return qs

        if include_preview_data:
            hold_exists = DocumentLegalHold.objects.filter(
                tenant_id=self.tenant_id,
                document_id=OuterRef("pk"),
                is_active=True,
            )
            qs = qs.annotate(has_active_hold=Exists(hold_exists)).order_by("updated_at", "pk")
        return qs
