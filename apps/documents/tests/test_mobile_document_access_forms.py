"""Form unit tests for Sub-module 13.13: Mobile Document Access.

Covers the four ModelForms in apps/documents/forms/MobileDocumentAccess/:
1. MobileDeviceForm saves tenant-scoped devices.
2. MobileCaptureJobForm validates a full capture payload.
3. MobileApprovalActionForm validates a mobile signing action.
4. MobileNotificationForm validates a push alert.
5. FK choice querysets reject records from another tenant.
"""
import pytest

from apps.documents.forms import (
    MobileApprovalActionForm,
    MobileCaptureJobForm,
    MobileDeviceForm,
    MobileNotificationForm,
)
from apps.documents.models import MobileDevice


pytestmark = pytest.mark.django_db


def test_mobile_document_access_device_form_valid(tenant_a, admin_user):
    form = MobileDeviceForm(
        data={
            "device_name": "Form iPhone",
            "platform": "ios",
            "os_version": "iOS 18.1",
            "app_version": "3.0.0",
            "managed_mode": "byod",
            "status": "active",
            "owner": admin_user.pk,
            "push_enabled": "on",
            "biometric_enabled": "on",
            "offline_access_enabled": "on",
            "container_encrypted": "on",
            "corporate_data_separation": "on",
            "notes": "",
        },
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    device = form.save(commit=False)
    device.tenant = tenant_a
    device.save()
    assert device.number.startswith("MDEV-")
    assert device.owner_id == admin_user.pk


def test_mobile_document_access_capture_form_valid(
    tenant_a, admin_user, mobile_device, document
):
    form = MobileCaptureJobForm(
        data={
            "title": "Form capture",
            "source": "photo_library",
            "pages_captured": 2,
            "auto_crop": "on",
            "perspective_correction": "on",
            "ocr_enabled": "on",
            "ocr_status": "pending",
            "ocr_text": "",
            "status": "queued",
            "device": mobile_device.pk,
            "document": document.pk,
            "captured_at": "2026-12-12T10:00",
            "notes": "",
        },
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    job = form.save(commit=False)
    job.tenant = tenant_a
    job.captured_by = admin_user
    job.save()
    assert job.number.startswith("MCAP-")


def test_mobile_document_access_approval_form_valid(
    tenant_a, admin_user, mobile_device, approval_request
):
    form = MobileApprovalActionForm(
        data={
            "approval_request": approval_request.pk,
            "device": mobile_device.pk,
            "action": "sign",
            "status": "completed",
            "biometric_verified": "on",
            "signature_captured": "on",
            "decision_note": "Signed on mobile.",
            "acted_at": "2026-12-12T10:30",
        },
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    action = form.save(commit=False)
    action.tenant = tenant_a
    action.acted_by = admin_user
    action.save()
    assert action.number.startswith("MAPR-")


def test_mobile_document_access_notification_form_valid(
    tenant_a, admin_user, mobile_device, document
):
    form = MobileNotificationForm(
        data={
            "title": "Form alert",
            "message": "Please review the document.",
            "category": "approval_requested",
            "priority": "high",
            "status": "queued",
            "device": mobile_device.pk,
            "recipient": admin_user.pk,
            "document": document.pk,
            "due_at": "",
            "sent_at": "",
            "read_at": "",
        },
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    notification = form.save(commit=False)
    notification.tenant = tenant_a
    notification.save()
    assert notification.number.startswith("MNTF-")


def test_mobile_document_access_form_rejects_foreign_tenant_fk(
    tenant_a, tenant_b, admin_b
):
    foreign_device = MobileDevice.objects.create(
        tenant=tenant_b,
        device_name="Globex Phone",
        platform="android",
        managed_mode="corporate",
        status="active",
        owner=admin_b,
    )
    form = MobileCaptureJobForm(
        data={
            "title": "Cross-tenant attempt",
            "source": "camera_scan",
            "pages_captured": 1,
            "ocr_status": "pending",
            "status": "queued",
            "device": foreign_device.pk,
            "captured_at": "2026-12-12T10:00",
        },
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "device" in form.errors
