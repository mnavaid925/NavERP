from django import forms

from apps.core.models import OrgUnit
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import DocumentProcessDefinition


class ArchivePolicyForm(TenantUniqueMixin, TenantModelForm):
    """Create or edit an automated/manual archival policy (owner/number/tenant excluded)."""

    class Meta:
        model = ArchivePolicy
        fields = [
            "name",
            "code",
            "description",
            "trigger_type",
            "age_threshold_days",
            "target_folder",
            "target_document_type",
            "min_classification",
            "retention_schedule",
            "target_volume",
            "workflow_definition",
            "department",
            "default_target_format",
            "default_package_format",
            "default_worm_mode",
            "default_worm_retention_years",
            "auto_normalize_on_archive",
            "auto_anchor_on_archive",
            "requires_approval",
            "default_rehydration_tier",
            "cooldown_days",
            "fixity_check_interval_days",
            "is_active",
            "priority",
            "notes",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "code": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "e.g. ARCH-FIN-7Y"}),
            "description": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
            "age_threshold_days": forms.NumberInput(attrs={"class": "form-input w-full", "min": 1}),
            "default_worm_retention_years": forms.NumberInput(attrs={"class": "form-input w-full", "min": 0}),
            "cooldown_days": forms.NumberInput(attrs={"class": "form-input w-full", "min": 0}),
            "fixity_check_interval_days": forms.NumberInput(attrs={"class": "form-input w-full", "min": 1}),
            "priority": forms.NumberInput(attrs={"class": "form-input w-full", "min": 1}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        if tenant is not None:
            self.fields["target_folder"].queryset = DocumentFolder.objects.filter(tenant=tenant).order_by("path", "name")
            self.fields["retention_schedule"].queryset = RetentionSchedule.objects.filter(tenant=tenant).order_by("code")
            self.fields["target_volume"].queryset = StorageVolume.objects.filter(tenant=tenant).order_by("name")
            self.fields["workflow_definition"].queryset = DocumentProcessDefinition.objects.filter(tenant=tenant).order_by("name")
            self.fields["department"].queryset = OrgUnit.objects.filter(tenant=tenant).order_by("name")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            ("target_folder", "retention_schedule", "target_volume", "workflow_definition", "department"),
        )
        return cleaned
