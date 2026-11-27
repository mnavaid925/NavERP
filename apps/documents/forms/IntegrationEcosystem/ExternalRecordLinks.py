from django import forms

from apps.core.models.Party import Party
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion


class ExternalRecordLinkForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for linking DMS documents to external ERP/CRM/Email/Cloud records."""

    class Meta:
        model = ExternalRecordLink
        fields = [
            "connector",
            "document",
            "document_version",
            "party",
            "external_system",
            "external_object_type",
            "external_record_id",
            "external_record_label",
            "external_url",
            "sync_direction",
            "sync_status",
            "remote_etag",
            "metadata_snapshot_json",
        ]
        widgets = {
            "connector": forms.Select(attrs={"class": "form-select w-full"}),
            "document": forms.Select(attrs={"class": "form-select w-full"}),
            "document_version": forms.Select(attrs={"class": "form-select w-full"}),
            "party": forms.Select(attrs={"class": "form-select w-full"}),
            "external_system": forms.Select(attrs={"class": "form-select w-full"}),
            "external_object_type": forms.Select(attrs={"class": "form-select w-full"}),
            "external_record_id": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "e.g. PO-4500019283 or SFDC-OPP-881"}),
            "external_record_label": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "Human-readable external label"}),
            "external_url": forms.URLInput(attrs={"class": "form-input w-full", "placeholder": "https://erp.example.com/record/..."}),
            "sync_direction": forms.Select(attrs={"class": "form-select w-full"}),
            "sync_status": forms.Select(attrs={"class": "form-select w-full"}),
            "remote_etag": forms.TextInput(attrs={"class": "form-input w-full"}),
            "metadata_snapshot_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant is not None:
            self.fields["connector"].queryset = DocumentExternalConnector.objects.filter(
                tenant=self.tenant
            ).order_by("name")
            self.fields["document"].queryset = Document.objects.filter(
                tenant=self.tenant
            ).order_by("title")
            self.fields["document_version"].queryset = DocumentVersion.objects.filter(
                tenant=self.tenant
            ).select_related("document").order_by("-created_at")
            self.fields["party"].queryset = Party.objects.filter(
                tenant=self.tenant
            ).order_by("name")
        else:
            self.fields["connector"].queryset = DocumentExternalConnector.objects.none()
            self.fields["document"].queryset = Document.objects.none()
            self.fields["document_version"].queryset = DocumentVersion.objects.none()
            self.fields["party"].queryset = Party.objects.none()

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            ["connector", "document", "document_version", "party"],
        )
        return cleaned
