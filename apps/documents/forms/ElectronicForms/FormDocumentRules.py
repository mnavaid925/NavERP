import json

from django import forms

from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import (
    DocumentWebhookTrigger,
)


class FormDocumentRuleForm(TenantUniqueMixin, TenantModelForm):
    """ModelForm for FormDocumentRule with tenant-scoped querysets and cross-tenant guards."""

    class Meta:
        model = FormDocumentRule
        fields = [
            "form",
            "name",
            "is_active",
            "priority",
            "trigger_event",
            "output_mode",
            "output_format",
            "template",
            "target_folder",
            "target_document",
            "metadata_schema",
            "title_pattern",
            "condition_json",
            "field_mapping_json",
            "conditional_sections_json",
            "metadata_mapping_json",
            "naming_tags_pattern",
            "target_document_type",
            "target_classification",
            "auto_declare_record",
            "retention_schedule",
            "auto_start_approval",
            "auto_start_process",
            "process_definition",
            "webhook_trigger",
            "notes",
        ]
        widgets = {
            "condition_json": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full font-mono text-xs"}),
            "field_mapping_json": forms.Textarea(attrs={"rows": 4, "class": "form-textarea w-full font-mono text-xs"}),
            "conditional_sections_json": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full font-mono text-xs"}),
            "metadata_mapping_json": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full font-mono text-xs"}),
            "notes": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full"}),
        }

    FK_FIELDS = (
        "form",
        "template",
        "target_folder",
        "target_document",
        "metadata_schema",
        "retention_schedule",
        "process_definition",
        "webhook_trigger",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        self.fields["form"].queryset = ElectronicForm.objects.filter(tenant=tenant).only("id", "number", "title", "version_number").order_by("title")
        self.fields["template"].queryset = DocumentTemplate.objects.filter(tenant=tenant).only("id", "number", "name", "version").order_by("name")
        self.fields["target_folder"].queryset = DocumentFolder.objects.filter(tenant=tenant).order_by("path", "name")
        self.fields["target_document"].queryset = Document.objects.filter(tenant=tenant).only("id", "number", "title", "current_version_label").order_by("-updated_at", "title")
        self.fields["metadata_schema"].queryset = MetadataSchema.objects.filter(tenant=tenant).order_by("name")
        self.fields["retention_schedule"].queryset = RetentionSchedule.objects.filter(tenant=tenant).order_by("name")
        self.fields["process_definition"].queryset = DocumentProcessDefinition.objects.filter(tenant=tenant).order_by("name")
        self.fields["webhook_trigger"].queryset = DocumentWebhookTrigger.objects.filter(tenant=tenant).order_by("name")

        for fname, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.Textarea)):
                cls = field.widget.attrs.get("class", "")
                if isinstance(field.widget, forms.Select):
                    field.widget.attrs["class"] = (cls + " form-select w-full").strip()
                elif "form-input" not in cls:
                    field.widget.attrs["class"] = (cls + " form-input w-full").strip()

    def _parse_json(self, name, default_val, expected_type):
        raw = self.cleaned_data.get(name)
        if raw in (None, ""):
            return default_val
        if isinstance(raw, expected_type):
            return raw
        if not isinstance(raw, str):
            label = "object" if expected_type is dict else "array"
            raise forms.ValidationError(f"Must be a JSON {label}.")
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise forms.ValidationError(f"Invalid JSON: {exc}")
        if not isinstance(parsed, expected_type):
            label = "object" if expected_type is dict else "array"
            raise forms.ValidationError(f"Must be a JSON {label}.")
        return parsed

    def clean_condition_json(self):
        return self._parse_json("condition_json", {}, dict)

    def clean_field_mapping_json(self):
        return self._parse_json("field_mapping_json", {}, dict)

    def clean_conditional_sections_json(self):
        return self._parse_json("conditional_sections_json", [], list)

    def clean_metadata_mapping_json(self):
        return self._parse_json("metadata_mapping_json", {}, dict)

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)
        if cleaned.get("auto_declare_record") and not cleaned.get("retention_schedule"):
            self.add_error("retention_schedule", "Select a retention schedule when Auto Declare Record is enabled.")
        if cleaned.get("auto_start_process") and not cleaned.get("process_definition"):
            self.add_error("process_definition", "Select a BPM process definition when Auto Start Process is enabled.")
        return cleaned
