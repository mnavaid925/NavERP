from django import forms

from apps.core.models.Integration import ApiCredential, RateLimitPolicy
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import (
    DocumentWebhookTrigger,
)


class DocumentApiAppForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for DMS REST/GraphQL/SDK/Sandbox API applications."""

    class Meta:
        model = DocumentApiApp
        fields = [
            "name",
            "description",
            "app_type",
            "environment",
            "api_protocol",
            "allowed_scopes",
            "cors_origins_json",
            "graphql_introspection_enabled",
            "sandbox_test_mode",
            "sandbox_watermark_enabled",
            "sdk_language",
            "status",
            "core_credential",
            "rate_limit_policy",
            "webhook_trigger",
            "sample_payload_json",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "description": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
            "app_type": forms.Select(attrs={"class": "form-select w-full"}),
            "environment": forms.Select(attrs={"class": "form-select w-full"}),
            "api_protocol": forms.Select(attrs={"class": "form-select w-full"}),
            "allowed_scopes": forms.TextInput(attrs={"class": "form-input w-full font-mono text-xs"}),
            "cors_origins_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 3}),
            "sdk_language": forms.Select(attrs={"class": "form-select w-full"}),
            "status": forms.Select(attrs={"class": "form-select w-full"}),
            "core_credential": forms.Select(attrs={"class": "form-select w-full"}),
            "rate_limit_policy": forms.Select(attrs={"class": "form-select w-full"}),
            "webhook_trigger": forms.Select(attrs={"class": "form-select w-full"}),
            "sample_payload_json": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant is not None:
            self.fields["core_credential"].queryset = ApiCredential.objects.filter(
                tenant=self.tenant
            ).order_by("label")
            self.fields["rate_limit_policy"].queryset = RateLimitPolicy.objects.filter(
                tenant=self.tenant
            ).order_by("name")
            self.fields["webhook_trigger"].queryset = DocumentWebhookTrigger.objects.filter(
                tenant=self.tenant
            ).order_by("name")
        else:
            self.fields["core_credential"].queryset = ApiCredential.objects.none()
            self.fields["rate_limit_policy"].queryset = RateLimitPolicy.objects.none()
            self.fields["webhook_trigger"].queryset = DocumentWebhookTrigger.objects.none()

    def clean(self):
        cleaned = super().clean()
        reject_foreign(
            self,
            cleaned,
            ["core_credential", "rate_limit_policy", "webhook_trigger"],
        )
        return cleaned
