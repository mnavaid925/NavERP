from django import forms

from apps.documents.forms._common import TenantModelForm
from apps.documents.models.MobileDocumentAccess.MobileApprovalActions import MobileApprovalAction


class MobileApprovalActionForm(TenantModelForm):
    """One-tap approval / signing action recorded from a mobile device."""

    class Meta:
        model = MobileApprovalAction
        fields = [
            "approval_request",
            "device",
            "action",
            "status",
            "biometric_verified",
            "signature_captured",
            "decision_note",
            "acted_at",
        ]
        widgets = {
            "decision_note": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
        }
