import json

from django import forms

MAX_VALIDATION_REPORT_BYTES = 65536
MAX_VALIDATION_REPORT_DEPTH = 10


def _json_depth(obj, current=0):
    if current > MAX_VALIDATION_REPORT_DEPTH:
        return current
    if isinstance(obj, dict):
        return max((_json_depth(v, current + 1) for v in obj.values()), default=current + 1)
    if isinstance(obj, list):
        return max((_json_depth(v, current + 1) for v in obj), default=current + 1)
    return current

from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJob
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion


class FormatMigrationJobForm(TenantUniqueMixin, TenantModelForm):
    """Create or edit a format migration / PDF/A normalization job."""

    class Meta:
        model = FormatMigrationJob
        fields = [
            "document",
            "source_version",
            "target_version",
            "archival_package",
            "policy",
            "migration_type",
            "source_format",
            "source_pronom_puid",
            "target_format",
            "target_pronom_puid",
            "keep_original_bitstream",
            "conversion_engine",
            "engine_version",
            "validation_status",
            "validation_profile",
            "validation_report_json",
            "notes",
        ]
        widgets = {
            "source_format": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "e.g. DOCX (OOXML)"}),
            "source_pronom_puid": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "fmt/412"}),
            "target_pronom_puid": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "fmt/477"}),
            "engine_version": forms.TextInput(attrs={"class": "form-input w-full"}),
            "validation_profile": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "PDF/A-2b (ISO 19005-2)"}),
            "validation_report_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 3}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        if tenant is not None:
            self.fields["document"].queryset = Document.objects.filter(tenant=tenant).order_by("number", "title")
            versions_qs = (
                DocumentVersion.objects.filter(tenant=tenant)
                .select_related("document")
                .defer("extracted_text")
                .order_by("document__number", "-major_number", "-minor_number")
            )
            self.fields["source_version"].queryset = versions_qs
            self.fields["target_version"].queryset = versions_qs
            if not self.is_bound:
                version_choices = [("", self.fields["source_version"].empty_label)] + [
                    (v.pk, str(v)) for v in versions_qs
                ]
                self.fields["source_version"].widget.choices = version_choices
                self.fields["target_version"].widget.choices = version_choices
            self.fields["archival_package"].queryset = (
                ArchivalPackage.objects.filter(tenant=tenant)
                .defer("anchor_proof_json", "premis_events_json", "premis_agents_json", "premis_rights_json", "bag_manifest_json")
                .order_by("-created_at")
            )
            self.fields["policy"].queryset = ArchivePolicy.objects.filter(tenant=tenant).order_by("code")

    def clean_validation_report_json(self):
        val = self.cleaned_data.get("validation_report_json")
        if not val:
            return val
        encoded = json.dumps(val)
        if len(encoded.encode("utf-8")) > MAX_VALIDATION_REPORT_BYTES:
            raise forms.ValidationError("Validation report JSON must not exceed 64 KB.")
        if _json_depth(val) > MAX_VALIDATION_REPORT_DEPTH:
            raise forms.ValidationError("Validation report JSON nesting depth must not exceed 10 levels.")
        return val

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            ("document", "source_version", "target_version", "archival_package", "policy"),
        )
        doc = cleaned.get("document")
        src = cleaned.get("source_version")
        tgt = cleaned.get("target_version")
        pkg = cleaned.get("archival_package")
        if doc and src and src.document_id != doc.pk:
            self.add_error("source_version", "Source version does not belong to the chosen document.")
        if doc and tgt and tgt.document_id != doc.pk:
            self.add_error("target_version", "Target derivative version does not belong to the chosen document.")
        if src and tgt and src.pk == tgt.pk:
            self.add_error("target_version", "Target derivative version must differ from source version.")
        if doc and pkg and pkg.document_id != doc.pk:
            self.add_error("archival_package", "Archival package does not belong to the chosen document.")
        return cleaned
