"""Security tests for Sub-module 13.13: Mobile Document Access.

Covers:
1. Unauthenticated access is redirected to login.
2. Non-admin members get 403 on admin-gated writes.
3. Cross-tenant IDOR on detail/edit returns 404.
4. Delete routes are POST-only (405 on GET).
"""
import pytest
from django.urls import reverse

from apps.documents.models import MobileCaptureJob, MobileDevice, MobileNotification


pytestmark = pytest.mark.django_db


def test_mobile_document_access_unauthenticated_access_blocked(
    client,
    mobile_device,
    mobile_capture_job,
    mobile_approval_action,
    mobile_notification,
):
    protected_urls = [
        reverse("documents:mobile_device_list"),
        reverse("documents:mobile_device_detail", args=[mobile_device.pk]),
        reverse("documents:mobile_capture_job_list"),
        reverse("documents:mobile_capture_job_detail", args=[mobile_capture_job.pk]),
        reverse("documents:mobile_approval_action_list"),
        reverse("documents:mobile_approval_action_detail", args=[mobile_approval_action.pk]),
        reverse("documents:mobile_notification_list"),
        reverse("documents:mobile_notification_detail", args=[mobile_notification.pk]),
    ]
    for url in protected_urls:
        assert client.get(url).status_code == 302


def test_mobile_document_access_rbac_tenant_admin_required(
    client,
    member_user,
    mobile_device,
    mobile_capture_job,
    mobile_approval_action,
    mobile_notification,
):
    client.force_login(member_user)

    admin_get_urls = [
        reverse("documents:mobile_device_create"),
        reverse("documents:mobile_device_edit", args=[mobile_device.pk]),
        reverse("documents:mobile_capture_job_create"),
        reverse("documents:mobile_capture_job_edit", args=[mobile_capture_job.pk]),
        reverse("documents:mobile_approval_action_create"),
        reverse("documents:mobile_approval_action_edit", args=[mobile_approval_action.pk]),
        reverse("documents:mobile_notification_create"),
        reverse("documents:mobile_notification_edit", args=[mobile_notification.pk]),
    ]
    for url in admin_get_urls:
        assert client.get(url).status_code == 403

    admin_post_urls = [
        reverse("documents:mobile_device_delete", args=[mobile_device.pk]),
        reverse("documents:mobile_capture_job_delete", args=[mobile_capture_job.pk]),
        reverse("documents:mobile_approval_action_delete", args=[mobile_approval_action.pk]),
        reverse("documents:mobile_notification_delete", args=[mobile_notification.pk]),
    ]
    for url in admin_post_urls:
        assert client.post(url).status_code == 403


def test_mobile_document_access_cross_tenant_idor_returns_404(
    client, admin_user, tenant_b, admin_b
):
    device_b = MobileDevice.objects.create(
        tenant=tenant_b,
        device_name="Globex Phone",
        platform="android",
        managed_mode="corporate",
        status="active",
        owner=admin_b,
    )
    job_b = MobileCaptureJob.objects.create(
        tenant=tenant_b,
        title="Globex scan",
        captured_by=admin_b,
    )
    notification_b = MobileNotification.objects.create(
        tenant=tenant_b,
        title="Globex alert",
        recipient=admin_b,
    )

    client.force_login(admin_user)

    for url in [
        reverse("documents:mobile_device_detail", args=[device_b.pk]),
        reverse("documents:mobile_device_edit", args=[device_b.pk]),
        reverse("documents:mobile_capture_job_detail", args=[job_b.pk]),
        reverse("documents:mobile_notification_detail", args=[notification_b.pk]),
    ]:
        assert client.get(url).status_code == 404


def test_mobile_document_access_delete_is_post_only(client, admin_user, mobile_device):
    client.force_login(admin_user)
    resp = client.get(reverse("documents:mobile_device_delete", args=[mobile_device.pk]))
    assert resp.status_code == 405
    assert MobileDevice.objects.filter(pk=mobile_device.pk).exists()
