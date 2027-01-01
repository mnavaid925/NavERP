import json

from django import forms

from apps.core.models.Party import Party
from apps.documents.forms._common import (
    TenantModelForm,
    TenantUniqueMixin,
    reject_foreign,
    validate_safe_doc_upload,
)
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice


class ElectronicFormSubmissionForm(TenantUniqueMixin, TenantModelForm):
    """Internal staff ModelForm for ElectronicFormSubmission.

    Excludes snapshots, status, resume_token_hash, submission_hash, computed metrics,
    system timestamps, submitter_user, consent_record, and generated DMS hand-off FKs.
    """

    class Meta:
        model = ElectronicFormSubmission
        fields = [
            "form",
            "submission_channel",
            "response_data_json",
            "offline_client_id",
            "submitter_party",
            "submitter_name",
            "submitter_email",
            "consent_captured",
            "signature_data_ref",
            "uploaded_attachment",
            "kiosk_device",
            "notes",
        ]
        widgets = {
            "response_data_json": forms.Textarea(attrs={"rows": 6, "class": "form-textarea w-full font-mono text-xs"}),
            "notes": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full"}),
        }

    FK_FIELDS = ("form", "submitter_party", "kiosk_device")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        self.fields["form"].queryset = ElectronicForm.objects.filter(tenant=tenant).only("id", "number", "title", "version_number").order_by("title")
        if self.instance and self.instance.pk:
            self.fields["form"].disabled = True
        self.fields["submitter_party"].queryset = Party.objects.filter(tenant=tenant).order_by("name")
        self.fields["kiosk_device"].queryset = MobileDevice.objects.filter(tenant=tenant).order_by("device_name")

        for fname, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.Textarea, forms.ClearableFileInput)):
                cls = field.widget.attrs.get("class", "")
                if isinstance(field.widget, forms.Select):
                    field.widget.attrs["class"] = (cls + " form-select w-full").strip()
                elif "form-input" not in cls:
                    field.widget.attrs["class"] = (cls + " form-input w-full").strip()

    def clean_uploaded_attachment(self):
        uploaded = self.cleaned_data.get("uploaded_attachment")
        if uploaded:
            validate_safe_doc_upload(uploaded)
        return uploaded

    def clean_response_data_json(self):
        raw = self.cleaned_data.get("response_data_json")
        if raw in (None, ""):
            return {}
        if isinstance(raw, dict):
            return raw
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise forms.ValidationError(f"Invalid JSON: {exc}")
        if not isinstance(parsed, dict):
            raise forms.ValidationError("Response data must be a JSON object.")
        return parsed

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)

        offline_id = (cleaned.get("offline_client_id") or "").strip()
        form_obj = cleaned.get("form")
        tenant = getattr(self, "tenant", None)
        if offline_id and form_obj and tenant is not None:
            dup = ElectronicFormSubmission.objects.filter(
                tenant=tenant,
                form=form_obj,
                offline_client_id=offline_id,
            )
            if self.instance and self.instance.pk:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                self.add_error("offline_client_id", "A submission with this offline client ID already exists for this form.")
        return cleaned
