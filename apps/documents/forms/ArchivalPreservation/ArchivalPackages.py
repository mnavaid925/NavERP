from django import forms

from apps.core.models import DataArchive
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.tenants.models import EncryptionKey


class ArchivalPackageForm(TenantUniqueMixin, TenantModelForm):
    """Create or edit an OAIS archival package (system/lock/fixity/anchor fields excluded)."""

    class Meta:
        model = ArchivalPackage
        fields = [
            "title",
            "document",
            "version",
            "policy",
            "storage_volume",
            "original_folder",
            "record_declaration",
            "core_data_archive",
            "encryption_key",
            "package_type",
            "package_format",
            "storage_location",
            "archive_size_bytes",
            "detected_mime_type",
            "pronom_puid",
            "preservation_format",
            "format_risk_level",
            "checksum_algorithm",
            "expected_checksum",
            "worm_mode",
            "worm_retain_until",
            "expires_at",
            "notes",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "storage_location": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "e.g. cold-bucket/2026/aip-001"}),
            "archive_size_bytes": forms.NumberInput(attrs={"class": "form-input w-full", "min": 0}),
            "detected_mime_type": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "application/pdf"}),
            "pronom_puid": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "fmt/477"}),
            "expected_checksum": forms.TextInput(attrs={"class": "form-input w-full font-mono text-xs"}),
            "worm_retain_until": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "expires_at": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        if tenant is not None:
            self.fields["document"].queryset = Document.objects.filter(tenant=tenant).order_by("number", "title")
            self.fields["version"].queryset = (
                DocumentVersion.objects.filter(tenant=tenant)
                .select_related("document")
                .defer("extracted_text")
                .order_by("document__number", "-major_number", "-minor_number")
            )
            self.fields["policy"].queryset = ArchivePolicy.objects.filter(tenant=tenant).order_by("code")
            self.fields["storage_volume"].queryset = StorageVolume.objects.filter(tenant=tenant).order_by("name")
            self.fields["original_folder"].queryset = DocumentFolder.objects.filter(tenant=tenant).order_by("path", "name")
            self.fields["record_declaration"].queryset = RecordDeclaration.objects.filter(tenant=tenant).select_related("document").order_by("-declaration_date")
            self.fields["core_data_archive"].queryset = DataArchive.objects.filter(tenant=tenant).order_by("-created_at")
            self.fields["encryption_key"].queryset = EncryptionKey.objects.filter(tenant=tenant).order_by("name")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            (
                "document",
                "version",
                "policy",
                "storage_volume",
                "original_folder",
                "record_declaration",
                "core_data_archive",
                "encryption_key",
            ),
        )
        doc = cleaned.get("document")
        ver = cleaned.get("version")
        rec = cleaned.get("record_declaration")
        if doc is not None and ver is not None and ver.document_id != doc.pk:
            self.add_error("version", "Selected version does not belong to the chosen document.")
        if doc is not None and rec is not None and rec.document_id != doc.pk:
            self.add_error("record_declaration", "Selected record declaration does not belong to the chosen document.")
        if (
            not self.instance.pk
            and cleaned.get("worm_mode") == "compliance"
            and cleaned.get("checksum_algorithm") == "md5_legacy"
        ):
            self.add_error(
                "checksum_algorithm",
                "MD5 (Legacy Only) cannot be used for new compliance WORM packages. Select SHA-256, SHA-512, or SHA3-256.",
            )
        return cleaned
