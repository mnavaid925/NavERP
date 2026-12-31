from django import forms

from apps.core.models import Party, RestoreRecord
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests import (
    ArchiveRetrievalRequest,
)
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.Documents import Document


class ArchiveRetrievalRequestForm(TenantUniqueMixin, TenantModelForm):
    """Create or edit a cold-tier archive retrieval/rehydration request."""

    class Meta:
        model = ArchiveRetrievalRequest
        fields = [
            "title",
            "archival_package",
            "document",
            "request_type",
            "retrieval_tier",
            "estimated_sla_hours",
            "target_volume",
            "business_justification",
            "access_duration_hours",
            "recipient_party",
            "recipient_name",
            "recipient_email",
            "allow_download",
            "max_downloads",
            "core_restore_record",
            "notes",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "estimated_sla_hours": forms.NumberInput(attrs={"class": "form-input w-full", "step": "0.25", "min": "0"}),
            "business_justification": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "access_duration_hours": forms.NumberInput(attrs={"class": "form-input w-full", "min": "1", "max": "720"}),
            "recipient_name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "recipient_email": forms.EmailInput(attrs={"class": "form-input w-full"}),
            "max_downloads": forms.NumberInput(attrs={"class": "form-input w-full", "min": "1", "max": "100"}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        if tenant is not None:
            self.fields["archival_package"].queryset = ArchivalPackage.objects.filter(tenant=tenant).select_related("document").order_by("-created_at")
            self.fields["document"].queryset = Document.objects.filter(tenant=tenant).order_by("number", "title")
            self.fields["target_volume"].queryset = StorageVolume.objects.filter(tenant=tenant).order_by("name")
            self.fields["recipient_party"].queryset = Party.objects.filter(tenant=tenant).order_by("name")
            self.fields["core_restore_record"].queryset = RestoreRecord.objects.filter(tenant=tenant).order_by("-created_at")

    def clean_access_duration_hours(self):
        hours = self.cleaned_data.get("access_duration_hours")
        if hours is not None and not (1 <= hours <= 720):
            raise forms.ValidationError("Access duration must be between 1 and 720 hours.")
        return hours

    def clean_max_downloads(self):
        max_dl = self.cleaned_data.get("max_downloads")
        if max_dl is not None and not (1 <= max_dl <= 100):
            raise forms.ValidationError("Maximum downloads must be between 1 and 100.")
        return max_dl

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            ("archival_package", "document", "target_volume", "recipient_party", "core_restore_record"),
        )
        pkg = cleaned.get("archival_package")
        doc = cleaned.get("document")
        if pkg and doc and pkg.document_id != doc.pk:
            self.add_error("document", "Document must match the selected archival package's document.")
        return cleaned


class ArchiveGrantIssueForm(forms.Form):
    """Write-only form to issue or rotate a scoped temporary access grant (never bound to stored hash)."""

    grant_passcode = forms.CharField(
        min_length=12,
        max_length=64,
        required=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-input w-full", "autocomplete": "new-password", "placeholder": "Leave blank to auto-generate"}
        ),
        help_text="Minimum 12 characters. Leave blank to auto-generate a random passcode shown once.",
    )
    duration_hours = forms.IntegerField(
        min_value=1,
        max_value=720,
        required=False,
        widget=forms.NumberInput(attrs={"class": "form-input w-full", "min": "1", "max": "720"}),
    )
    max_downloads = forms.IntegerField(
        min_value=1,
        max_value=100,
        required=False,
        widget=forms.NumberInput(attrs={"class": "form-input w-full", "min": "1", "max": "100"}),
    )
    allow_download = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check"}),
    )
