from django import forms

from apps.documents.forms._common import TenantModelForm
from apps.documents.models.MobileDocumentAccess.MobileNotifications import MobileNotification


class MobileNotificationForm(TenantModelForm):
    """Push notification / alert targeted at a mobile device."""

    class Meta:
        model = MobileNotification
        fields = [
            "title",
            "message",
            "category",
            "priority",
            "status",
            "device",
            "recipient",
            "document",
            "due_at",
            "sent_at",
            "read_at",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "message": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
        }
