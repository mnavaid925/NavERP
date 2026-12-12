from django import forms

from apps.documents.forms._common import TenantModelForm
from apps.documents.models.MobileDocumentAccess.MobileCaptureJobs import MobileCaptureJob


class MobileCaptureJobForm(TenantModelForm):
    """Capture / scan job with auto-crop, perspective correction and OCR state."""

    class Meta:
        model = MobileCaptureJob
        fields = [
            "title",
            "source",
            "pages_captured",
            "auto_crop",
            "perspective_correction",
            "ocr_enabled",
            "ocr_status",
            "ocr_text",
            "status",
            "device",
            "document",
            "captured_at",
            "notes",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "pages_captured": forms.NumberInput(attrs={"class": "form-input w-full", "min": 1}),
            "ocr_text": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 4}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }
