import json

from django import forms

from apps.core.models.Consent import ConsentPurpose
from apps.core.models.Notification import NotificationRule
from apps.core.models.OrgUnit import OrgUnit
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)
from apps.documents.services.electronic_forms import (
    HEX_COLOR_RE,
    validate_logic_rules_json,
    validate_redirect_url,
    validate_schema_json,
)


class ElectronicFormForm(TenantUniqueMixin, TenantModelForm):
    """ModelForm for ElectronicForm. Excludes secrets, tokens, counters, status, and system timestamps."""

    class Meta:
        model = ElectronicForm
        fields = [
            "title",
            "slug",
            "description",
            "category",
            "schema_json",
            "logic_rules_json",
            "theme_config_json",
            "accent_color",
            "allow_web_intake",
            "allow_mobile_intake",
            "allow_kiosk_mode",
            "allow_anonymous_public",
            "kiosk_auto_reset_seconds",
            "kiosk_idle_timeout_seconds",
            "allow_save_and_resume",
            "allow_offline_cache",
            "consent_required",
            "rate_limit_per_hour",
            "max_submissions",
            "opens_at",
            "closes_at",
            "default_folder",
            "metadata_schema",
            "retention_schedule",
            "process_definition",
            "default_kiosk_device",
            "consent_purpose",
            "notification_rule",
            "department",
            "default_document_type",
            "default_classification",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full"}),
            "schema_json": forms.Textarea(attrs={"rows": 6, "class": "form-textarea w-full font-mono text-xs"}),
            "logic_rules_json": forms.Textarea(attrs={"rows": 4, "class": "form-textarea w-full font-mono text-xs"}),
            "theme_config_json": forms.Textarea(attrs={"rows": 4, "class": "form-textarea w-full font-mono text-xs"}),
            "accent_color": forms.TextInput(attrs={"class": "form-input w-full font-mono", "placeholder": "#2563EB"}),
            "opens_at": forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-input w-full"}, format="%Y-%m-%dT%H:%M"),
            "closes_at": forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-input w-full"}, format="%Y-%m-%dT%H:%M"),
        }

    FK_FIELDS = (
        "default_folder",
        "metadata_schema",
        "retention_schedule",
        "process_definition",
        "default_kiosk_device",
        "consent_purpose",
        "notification_rule",
        "department",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["opens_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]
        self.fields["closes_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]

        tenant = getattr(self, "tenant", None)
        self.fields["default_folder"].queryset = DocumentFolder.objects.filter(tenant=tenant).order_by("path", "name")
        self.fields["metadata_schema"].queryset = MetadataSchema.objects.filter(tenant=tenant).order_by("name")
        self.fields["retention_schedule"].queryset = RetentionSchedule.objects.filter(tenant=tenant).order_by("name")
        self.fields["process_definition"].queryset = DocumentProcessDefinition.objects.filter(tenant=tenant).order_by("name")
        self.fields["default_kiosk_device"].queryset = MobileDevice.objects.filter(tenant=tenant).order_by("device_name")
        self.fields["consent_purpose"].queryset = ConsentPurpose.objects.filter(tenant=tenant).order_by("name")
        self.fields["notification_rule"].queryset = (
            NotificationRule.objects.filter(tenant=tenant).select_related("channel").order_by("name")
        )
        self.fields["department"].queryset = OrgUnit.objects.filter(tenant=tenant).order_by("name")

        for fname, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.Textarea)):
                cls = field.widget.attrs.get("class", "")
                if isinstance(field.widget, forms.Select):
                    field.widget.attrs["class"] = (cls + " form-select w-full").strip()
                elif "form-input" not in cls:
                    field.widget.attrs["class"] = (cls + " form-input w-full").strip()

    def clean_slug(self):
        slug = (self.cleaned_data.get("slug") or "").strip().lower()
        return slug

    def clean_accent_color(self):
        color = (self.cleaned_data.get("accent_color") or "").strip()
        if not HEX_COLOR_RE.match(color):
            raise forms.ValidationError("Accent color must be a valid hex code (#RGB or #RRGGBB).")
        return color

    def _parse_json_field(self, field_name, default_value):
        raw = self.cleaned_data.get(field_name)
        if raw in (None, ""):
            return default_value
        if isinstance(raw, (list, dict)):
            return raw
        try:
            return json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise forms.ValidationError(f"Invalid JSON: {exc}")

    def clean_schema_json(self):
        data = self._parse_json_field("schema_json", [])
        ok, errors, normalized = validate_schema_json(data)
        if not ok:
            raise forms.ValidationError(" ".join(errors))
        if isinstance(data, dict):
            result = dict(data)
            result["fields"] = normalized
            return result
        return normalized

    def clean_logic_rules_json(self):
        data = self._parse_json_field("logic_rules_json", [])
        if not isinstance(data, list):
            raise forms.ValidationError("Logic rules must be a JSON array.")
        return data

    def clean_theme_config_json(self):
        data = self._parse_json_field("theme_config_json", {})
        if not isinstance(data, dict):
            raise forms.ValidationError("Theme config must be a JSON object.")
        mode = data.get("layout_mode")
        if mode and mode not in dict(ElectronicForm.LAYOUT_MODE_CHOICES):
            raise forms.ValidationError(f"Unsupported layout_mode '{mode}'.")
        if not validate_redirect_url(data.get("redirect_url", "")):
            raise forms.ValidationError("redirect_url must be empty, a relative '/' path, or http(s) URL.")
        return data

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)

        opens_at = cleaned.get("opens_at")
        closes_at = cleaned.get("closes_at")
        if opens_at and closes_at and closes_at < opens_at:
            self.add_error("closes_at", "Close date/time must be on or after the open date/time.")

        schema_data = cleaned.get("schema_json")
        logic_data = cleaned.get("logic_rules_json")
        if schema_data is not None and logic_data is not None:
            _, _, norm_fields = validate_schema_json(schema_data)
            field_keys = {f["key"] for f in norm_fields}
            ok, errors = validate_logic_rules_json(logic_data, field_keys=field_keys or None)
            if not ok:
                self.add_error("logic_rules_json", " ".join(errors))

        slug = cleaned.get("slug")
        tenant = getattr(self, "tenant", None)
        if slug and tenant is not None:
            dup = ElectronicForm.objects.filter(tenant=tenant, slug=slug)
            if self.instance and self.instance.pk:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                self.add_error("slug", "A form with this slug already exists in this workspace.")
        return cleaned


class ElectronicFormPasscodeForm(forms.Form):
    """Write-only passcode management form (never exposes passcode_hash)."""

    passcode = forms.CharField(
        required=False,
        min_length=8,
        max_length=64,
        widget=forms.PasswordInput(render_value=False, attrs={"class": "form-input w-full", "autocomplete": "new-password"}),
        label="New Passcode",
        help_text="Minimum 8 characters. Rotating the passcode invalidates existing unlocked sessions.",
    )
    confirm_passcode = forms.CharField(
        required=False,
        min_length=8,
        max_length=64,
        widget=forms.PasswordInput(render_value=False, attrs={"class": "form-input w-full", "autocomplete": "new-password"}),
        label="Confirm Passcode",
    )
    clear_passcode = forms.BooleanField(
        required=False,
        label="Clear existing passcode and disable passcode gate",
    )

    def clean(self):
        cleaned = super().clean()
        clear = cleaned.get("clear_passcode")
        p1 = cleaned.get("passcode") or ""
        p2 = cleaned.get("confirm_passcode") or ""
        if clear:
            return cleaned
        if not p1:
            self.add_error("passcode", "Enter a passcode (min 8 characters) or select clear.")
        elif p1 != p2:
            self.add_error("confirm_passcode", "Passcodes do not match.")
        return cleaned
