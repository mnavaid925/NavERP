from django import forms

from apps.core.models.Integration import SyncSchedule
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder


class DocumentSyncJobForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for DMS sync and migration jobs."""

    class Meta:
        model = DocumentSyncJob
        fields = [
            "connector",
            "core_schedule",
            "target_folder",
            "job_type",
            "direction",
            "summary_json",
        ]
        widgets = {
            "connector": forms.Select(attrs={"class": "form-select w-full"}),
            "core_schedule": forms.Select(attrs={"class": "form-select w-full"}),
            "target_folder": forms.Select(attrs={"class": "form-select w-full"}),
            "job_type": forms.Select(attrs={"class": "form-select w-full"}),
            "direction": forms.Select(attrs={"class": "form-select w-full"}),
            "summary_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant is not None:
            self.fields["connector"].queryset = DocumentExternalConnector.objects.filter(
                tenant=self.tenant
            ).order_by("name")
            self.fields["core_schedule"].queryset = SyncSchedule.objects.filter(
                tenant=self.tenant
            ).order_by("entity_label")
            self.fields["target_folder"].queryset = DocumentFolder.objects.filter(
                tenant=self.tenant, is_active=True
            ).order_by("path", "name")
        else:
            self.fields["connector"].queryset = DocumentExternalConnector.objects.none()
            self.fields["core_schedule"].queryset = SyncSchedule.objects.none()
            self.fields["target_folder"].queryset = DocumentFolder.objects.none()

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, ["connector", "core_schedule", "target_folder"])
        return cleaned
