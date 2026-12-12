"""Model unit tests for Sub-module 13.13: Mobile Document Access.

Covers apps/documents/models/MobileDocumentAccess/:
1. Auto-numbering (MDEV-, MCAP-, MAPR-, MNTF-) and __str__ representations.
2. Secure-container defaults on MobileDevice and badge helpers.
3. Capture job OCR/status badges.
4. Approval action and notification badge helpers.
5. Per-tenant uniqueness of the auto number.
"""
import pytest
from django.db import IntegrityError

from apps.documents.models import (
    MobileApprovalAction,
    MobileCaptureJob,
    MobileDevice,
    MobileNotification,
)


pytestmark = pytest.mark.django_db


def test_mobile_document_access_auto_numbering_and_str(
    mobile_device,
    mobile_capture_job,
    mobile_approval_action,
    mobile_notification,
):
    assert mobile_device.number.startswith("MDEV-")
    assert str(mobile_device) == (
        f"{mobile_device.number} — {mobile_device.device_name} "
        f"({mobile_device.get_platform_display()})"
    )

    assert mobile_capture_job.number.startswith("MCAP-")
    assert str(mobile_capture_job) == f"{mobile_capture_job.number} — {mobile_capture_job.title}"

    assert mobile_approval_action.number.startswith("MAPR-")
    assert str(mobile_approval_action) == (
        f"{mobile_approval_action.number} — "
        f"{mobile_approval_action.get_action_display()} "
        f"({mobile_approval_action.get_status_display()})"
    )

    assert mobile_notification.number.startswith("MNTF-")
    assert str(mobile_notification) == f"{mobile_notification.number} — {mobile_notification.title}"


def test_mobile_document_access_device_container_defaults_and_badges(mobile_device):
    assert mobile_device.container_encrypted is True
    assert mobile_device.corporate_data_separation is True
    assert mobile_device.biometric_enabled is True
    assert mobile_device.offline_access_enabled is True

    assert mobile_device.status_badge == "badge-green"
    assert mobile_device.platform_badge == "badge-slate"

    mobile_device.status = "wipe_requested"
    assert mobile_device.status_badge == "badge-amber"


def test_mobile_document_access_capture_badges(mobile_capture_job):
    assert mobile_capture_job.auto_crop is True
    assert mobile_capture_job.perspective_correction is True
    assert mobile_capture_job.ocr_badge == "badge-green"
    assert mobile_capture_job.status_badge == "badge-green"

    mobile_capture_job.ocr_status = "failed"
    assert mobile_capture_job.ocr_badge == "badge-red"


def test_mobile_document_access_approval_and_notification_badges(
    mobile_approval_action,
    mobile_notification,
):
    assert mobile_approval_action.biometric_verified is True
    assert mobile_approval_action.action_badge == "badge-green"
    assert mobile_approval_action.status_badge == "badge-green"

    assert mobile_notification.priority_badge == "badge-amber"
    assert mobile_notification.status_badge == "badge-info"
    mobile_notification.priority = "critical"
    assert mobile_notification.priority_badge == "badge-red"


def test_mobile_document_access_device_number_unique_per_tenant(
    mobile_device, tenant_a, admin_user
):
    with pytest.raises(IntegrityError):
        MobileDevice.objects.create(
            tenant=tenant_a,
            number=mobile_device.number,
            device_name="Duplicate Device",
            owner=admin_user,
        )
