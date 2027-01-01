import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.crypto import decrypt, encrypt
from apps.documents.models._base import TenantNumbered
from apps.documents.services.workflow_automation import validate_dms_webhook_url


class DocumentExternalConnector(TenantNumbered):
    """Tenant-scoped external ERP, CRM, Email/Calendar, and Cloud Storage connector configuration."""

    NUMBER_PREFIX = "DCON"

    CONNECTOR_FAMILY_CHOICES = (
        ("erp", "ERP System"),
        ("crm", "CRM Platform"),
        ("email_calendar", "Email & Calendar"),
        ("cloud_storage", "Cloud Storage"),
        ("esignature", "eSignature"),
        ("custom", "Custom / Middleware"),
    )

    PROVIDER_CHOICES = (
        ("sap", "SAP S/4HANA / ECC"),
        ("oracle_netsuite", "Oracle NetSuite"),
        ("ms_dynamics", "Microsoft Dynamics 365"),
        ("salesforce", "Salesforce"),
        ("hubspot", "HubSpot"),
        ("outlook_365", "Microsoft Outlook / 365"),
        ("gmail_workspace", "Google Workspace / Gmail"),
        ("onedrive_sharepoint", "OneDrive / SharePoint"),
        ("google_drive", "Google Drive"),
        ("dropbox", "Dropbox Business"),
        ("box", "Box Content Cloud"),
        ("docusign", "DocuSign eSignature"),
        ("adobe_sign", "Adobe Acrobat Sign"),
        ("custom_rest", "Custom REST / GraphQL"),
    )

    AUTH_MODE_CHOICES = (
        ("oauth2", "OAuth 2.0"),
        ("api_key", "API Key / Bearer Token"),
        ("jwt_bearer", "JWT Bearer"),
        ("service_account", "Service Account"),
        ("basic_auth", "Basic Auth"),
        ("webhook_only", "Webhook Only"),
    )

    SYNC_DIRECTION_CHOICES = (
        ("inbound", "Inbound"),
        ("outbound", "Outbound"),
        ("bidirectional", "Bidirectional"),
    )

    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("connected", "Connected"),
        ("paused", "Paused"),
        ("error", "Error"),
        ("disconnected", "Disconnected"),
    )

    CONFLICT_POLICY_CHOICES = (
        ("keep_newest", "Keep Newest"),
        ("dms_wins", "DMS Wins"),
        ("remote_wins", "Remote Wins"),
        ("create_branch", "Create Branch"),
    )

    STATUS_CSS = {
        "draft": "badge-slate",
        "connected": "badge-green",
        "paused": "badge-amber",
        "error": "badge-red",
        "disconnected": "badge-muted",
    }

    FAMILY_CSS = {
        "erp": "badge-info",
        "crm": "badge-green",
        "email_calendar": "badge-amber",
        "cloud_storage": "badge-info",
        "esignature": "badge-slate",
        "custom": "badge-muted",
    }

    name = models.CharField(max_length=160)
    connector_family = models.CharField(
        max_length=30,
        choices=CONNECTOR_FAMILY_CHOICES,
        default="erp",
        db_index=True,
    )
    provider = models.CharField(
        max_length=40,
        choices=PROVIDER_CHOICES,
        default="sap",
        db_index=True,
    )
    auth_mode = models.CharField(
        max_length=30,
        choices=AUTH_MODE_CHOICES,
        default="oauth2",
    )
    sync_direction = models.CharField(
        max_length=20,
        choices=SYNC_DIRECTION_CHOICES,
        default="bidirectional",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
        db_index=True,
    )
    base_url = models.URLField(max_length=500, blank=True)
    auth_secret = models.CharField(max_length=512, blank=True, editable=False)
    auth_secret_prefix = models.CharField(max_length=16, blank=True, editable=False)
    inbound_email_alias = models.EmailField(max_length=180, blank=True)
    remote_root_path = models.CharField(max_length=255, blank=True)
    conflict_policy = models.CharField(
        max_length=25,
        choices=CONFLICT_POLICY_CHOICES,
        default="keep_newest",
    )
    include_shared_drives = models.BooleanField(default=True)
    auto_ocr_on_capture = models.BooleanField(default=True)
    deduplicate_by_hash = models.BooleanField(default=True)
    sync_cursor_token = models.CharField(max_length=255, blank=True, editable=False)
    is_sandbox = models.BooleanField(default=True, db_index=True)
    config_json = models.JSONField(default=dict, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_sync_status = models.CharField(max_length=30, blank=True, editable=False)

    core_connector = models.ForeignKey(
        "core.ConnectorDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_external_connectors",
    )
    mapping_template = models.ForeignKey(
        "core.MappingTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_external_connectors",
    )
    default_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_connectors",
    )
    default_schema = models.ForeignKey(
        "documents.MetadataSchema",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_connectors",
    )
    on_ingest_process = models.ForeignKey(
        "documents.DocumentProcessDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_connectors",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_dms_external_connectors",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "External Connector"
        verbose_name_plural = "External Connectors"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dcon_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "connector_family"], name="doc_dcon_tnt_fam_idx"),
            models.Index(fields=["tenant", "provider"], name="doc_dcon_tnt_prv_idx"),
            models.Index(fields=["tenant", "status"], name="doc_dcon_tnt_sts_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.name}"

    def clean(self):
        super().clean()
        if self.base_url:
            validate_dms_webhook_url(self.base_url)
        if self.config_json is not None and not isinstance(self.config_json, dict):
            raise ValidationError({"config_json": "Connector configuration must be a JSON object."})

    def set_auth_secret(self, raw_secret):
        if raw_secret:
            self.auth_secret = encrypt(raw_secret)
            self.auth_secret_prefix = raw_secret[:8]
        else:
            self.auth_secret = ""
            self.auth_secret_prefix = ""

    def get_auth_secret(self):
        if not self.auth_secret:
            return ""
        return decrypt(self.auth_secret)

    def generate_auth_secret(self):
        raw = secrets.token_hex(24)
        self.set_auth_secret(raw)
        return raw

    def mark_sync_tested(self, status_label="simulated_ok"):
        self.last_sync_at = timezone.now()
        self.last_sync_status = status_label
        if self.status == "draft":
            self.status = "connected"

    @property
    def masked_secret(self):
        if self.auth_secret_prefix:
            return f"{self.auth_secret_prefix}••••••••••••"
        return "Not configured"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def family_badge(self):
        return self.FAMILY_CSS.get(self.connector_family, "badge-slate")
