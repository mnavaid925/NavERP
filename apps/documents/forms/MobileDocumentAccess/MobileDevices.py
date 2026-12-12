from django import forms

from apps.documents.forms._common import TenantModelForm
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice


class MobileDeviceForm(TenantModelForm):
    """Enroll / edit a mobile device and its secure-container settings."""

    class Meta:
        model = MobileDevice
        fields = [
            "device_name",
            "platform",
            "os_version",
            "app_version",
            "managed_mode",
            "status",
            "owner",
            "push_enabled",
            "biometric_enabled",
            "offline_access_enabled",
            "container_encrypted",
            "corporate_data_separation",
            "notes",
        ]
        widgets = {
            "device_name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "os_version": forms.TextInput(attrs={"class": "form-input w-full"}),
            "app_version": forms.TextInput(attrs={"class": "form-input w-full"}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }
