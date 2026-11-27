from django import forms

from apps.core.models.Integration import ConnectorDefinition, MappingTemplate
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)


class DocumentExternalConnectorForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for DMS external connectors with optional secret input."""

    raw_auth_secret = forms.CharField(
        required=False,
        label="API Secret / Token",
        help_text="Leave blank to keep the existing encrypted credential.",
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"class": "form-input w-full", "placeholder": "Enter OAuth client secret or API token"},
        ),
    )

    class Meta:
        model = DocumentExternalConnector
        fields = [
            "name",
            "connector_family",
            "provider",
            "auth_mode",
            "sync_direction",
            "status",
            "base_url",
            "inbound_email_alias",
            "remote_root_path",
            "conflict_policy",
            "include_shared_drives",
            "auto_ocr_on_capture",
            "deduplicate_by_hash",
            "is_sandbox",
            "core_connector",
            "mapping_template",
            "default_folder",
            "default_schema",
            "on_ingest_process",
            "config_json",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "connector_family": forms.Select(attrs={"class": "form-select w-full"}),
            "provider": forms.Select(attrs={"class": "form-select w-full"}),
            "auth_mode": forms.Select(attrs={"class": "form-select w-full"}),
            "sync_direction": forms.Select(attrs={"class": "form-select w-full"}),
            "status": forms.Select(attrs={"class": "form-select w-full"}),
            "base_url": forms.URLInput(attrs={"class": "form-input w-full", "placeholder": "https://api.example.com/v1"}),
            "inbound_email_alias": forms.EmailInput(attrs={"class": "form-input w-full", "placeholder": "intake@dms.example.com"}),
            "remote_root_path": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "/Shared Drives/Finance"}),
            "conflict_policy": forms.Select(attrs={"class": "form-select w-full"}),
            "core_connector": forms.Select(attrs={"class": "form-select w-full"}),
            "mapping_template": forms.Select(attrs={"class": "form-select w-full"}),
            "default_folder": forms.Select(attrs={"class": "form-select w-full"}),
            "default_schema": forms.Select(attrs={"class": "form-select w-full"}),
            "on_ingest_process": forms.Select(attrs={"class": "form-select w-full"}),
            "config_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant is not None:
            self.fields["core_connector"].queryset = ConnectorDefinition.objects.filter(
                tenant=self.tenant
            ).order_by("name")
            self.fields["mapping_template"].queryset = MappingTemplate.objects.filter(
                tenant=self.tenant
            ).order_by("name")
            self.fields["default_folder"].queryset = DocumentFolder.objects.filter(
                tenant=self.tenant, is_active=True
            ).order_by("path", "name")
            self.fields["default_schema"].queryset = MetadataSchema.objects.filter(
                tenant=self.tenant, is_active=True
            ).order_by("name")
            self.fields["on_ingest_process"].queryset = DocumentProcessDefinition.objects.filter(
                tenant=self.tenant
            ).order_by("name")
        else:
            self.fields["core_connector"].queryset = ConnectorDefinition.objects.none()
            self.fields["mapping_template"].queryset = MappingTemplate.objects.none()
            self.fields["default_folder"].queryset = DocumentFolder.objects.none()
            self.fields["default_schema"].queryset = MetadataSchema.objects.none()
            self.fields["on_ingest_process"].queryset = DocumentProcessDefinition.objects.none()

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            [
                "core_connector",
                "mapping_template",
                "default_folder",
                "default_schema",
                "on_ingest_process",
            ],
        )
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        raw_secret = (self.cleaned_data.get("raw_auth_secret") or "").strip()
        if raw_secret:
            obj.set_auth_secret(raw_secret)
        if commit:
            obj.save()
        return obj
