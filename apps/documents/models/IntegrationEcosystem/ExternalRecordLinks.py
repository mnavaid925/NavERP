from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.services.workflow_automation import validate_dms_webhook_url


class ExternalRecordLink(TenantNumbered):
    """Links a DMS document/version to an external ERP, CRM, Email/Calendar, or Cloud Storage record."""

    NUMBER_PREFIX = "DERL"

    EXTERNAL_SYSTEM_CHOICES = (
        ("sap", "SAP"),
        ("netsuite", "Oracle NetSuite"),
        ("dynamics", "MS Dynamics"),
        ("salesforce", "Salesforce"),
        ("hubspot", "HubSpot"),
        ("outlook", "Outlook / 365"),
        ("gmail", "Gmail / Workspace"),
        ("google_drive", "Google Drive"),
        ("onedrive", "OneDrive / SharePoint"),
        ("dropbox", "Dropbox"),
        ("box", "Box"),
        ("naverp_crm", "NavERP CRM"),
        ("naverp_accounting", "NavERP Accounting"),
        ("naverp_scm", "NavERP SCM"),
        ("custom", "Custom System"),
    )

    OBJECT_TYPE_CHOICES = (
        ("sales_order", "Sales Order"),
        ("purchase_order", "Purchase Order"),
        ("invoice", "Invoice"),
        ("vendor_bill", "Vendor Bill"),
        ("crm_account", "CRM Account"),
        ("crm_opportunity", "CRM Opportunity"),
        ("crm_case", "CRM Case"),
        ("email_thread", "Email Thread"),
        ("calendar_event", "Calendar Event"),
        ("cloud_file", "Cloud File"),
        ("workspace", "Business Workspace"),
        ("other", "Other"),
    )

    SYNC_DIRECTION_CHOICES = (
        ("inbound", "Inbound"),
        ("outbound", "Outbound"),
        ("bidirectional", "Bidirectional"),
    )

    SYNC_STATUS_CHOICES = (
        ("linked", "Linked"),
        ("pending_sync", "Pending Sync"),
        ("synced", "Synced"),
        ("conflict", "Conflict"),
        ("orphaned", "Orphaned"),
        ("error", "Error"),
    )

    SYNC_STATUS_CSS = {
        "linked": "badge-info",
        "pending_sync": "badge-amber",
        "synced": "badge-green",
        "conflict": "badge-red",
        "orphaned": "badge-muted",
        "error": "badge-red",
    }

    connector = models.ForeignKey(
        "documents.DocumentExternalConnector",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="record_links",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="external_record_links",
    )
    document_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_record_links",
    )
    party = models.ForeignKey(
        "core.Party",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_external_record_links",
    )
    external_system = models.CharField(
        max_length=30,
        choices=EXTERNAL_SYSTEM_CHOICES,
        default="sap",
        db_index=True,
    )
    external_object_type = models.CharField(
        max_length=30,
        choices=OBJECT_TYPE_CHOICES,
        default="purchase_order",
        db_index=True,
    )
    external_record_id = models.CharField(max_length=160, db_index=True)
    external_record_label = models.CharField(max_length=200, blank=True)
    external_url = models.URLField(max_length=500, blank=True)
    sync_direction = models.CharField(
        max_length=20,
        choices=SYNC_DIRECTION_CHOICES,
        default="bidirectional",
    )
    sync_status = models.CharField(
        max_length=20,
        choices=SYNC_STATUS_CHOICES,
        default="linked",
        db_index=True,
    )
    remote_etag = models.CharField(max_length=128, blank=True)
    remote_modified_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True, editable=False)
    metadata_snapshot_json = models.JSONField(default=dict, blank=True)
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dms_external_record_links",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "External Record Link"
        verbose_name_plural = "External Record Links"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_derl_ten_num_uniq"),
            models.UniqueConstraint(
                fields=[
                    "tenant",
                    "document",
                    "external_system",
                    "external_object_type",
                    "external_record_id",
                ],
                name="doc_derl_tnt_doc_ext_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "external_system", "external_object_type"],
                name="doc_derl_tnt_sys_obj_idx",
            ),
            models.Index(fields=["tenant", "external_object_type"], name="doc_derl_tnt_obj_idx"),
            models.Index(fields=["tenant", "sync_status"], name="doc_derl_tnt_sts_idx"),
            models.Index(fields=["tenant", "-created_at"], name="doc_derl_tnt_crt_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.external_system}:{self.external_record_id}"

    def clean(self):
        super().clean()
        if self.external_url:
            validate_dms_webhook_url(self.external_url)
        if self.metadata_snapshot_json is not None and not isinstance(
            self.metadata_snapshot_json, dict
        ):
            raise ValidationError(
                {"metadata_snapshot_json": "Metadata snapshot must be a JSON object."}
            )
        if (
            self.document_version_id
            and self.document_id
            and self.document_version.document_id != self.document_id
        ):
            raise ValidationError(
                {"document_version": "Selected version does not belong to the chosen document."}
            )

    def mark_synced(self):
        self.sync_status = "synced"
        self.last_synced_at = timezone.now()

    @property
    def sync_status_badge(self):
        return self.SYNC_STATUS_CSS.get(self.sync_status, "badge-slate")
