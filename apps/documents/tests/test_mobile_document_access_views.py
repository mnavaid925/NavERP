"""View tests for Sub-module 13.13: Mobile Document Access.

Covers the CRUD pages for all four mobile models:
1. List pages render 200 with seeded rows and stat cards.
2. Junk query params and out-of-range pages stay 200.
3. Detail pages render the object number.
4. Device create / edit / delete round trip (POST-only delete).
"""
import pytest
from django.urls import reverse

from apps.documents.models import MobileDevice


pytestmark = pytest.mark.django_db


def test_mobile_document_access_list_views_render_200(
    client,
    admin_user,
    mobile_device,
    mobile_capture_job,
    mobile_approval_action,
    mobile_notification,
):
    client.force_login(admin_user)

    cases = [
        ("documents:mobile_device_list", mobile_device.number, "Registered Devices"),
        ("documents:mobile_capture_job_list", mobile_capture_job.number, "Capture Jobs"),
        ("documents:mobile_approval_action_list", mobile_approval_action.number, "Approval Actions"),
        ("documents:mobile_notification_list", mobile_notification.number, "Notifications"),
    ]
    for url_name, number, stat_label in cases:
        resp = client.get(reverse(url_name))
        body = resp.content.decode()
        assert resp.status_code == 200
        assert number in body
        assert stat_label in body


def test_mobile_document_access_list_filters_junk_params_and_pagination(
    client, admin_user, mobile_device, mobile_notification
):
    client.force_login(admin_user)

    junk_urls = [
        reverse("documents:mobile_device_list") + "?q=zzz&platform=bogus&managed_mode=bogus&status=bogus&page=abc",
        reverse("documents:mobile_capture_job_list") + "?q=zzz&source=bogus&ocr_status=bogus&status=bogus&page=abc",
        reverse("documents:mobile_approval_action_list") + "?q=zzz&action=bogus&status=bogus&page=abc",
        reverse("documents:mobile_notification_list") + "?q=zzz&category=bogus&priority=bogus&status=bogus&page=abc",
    ]
    for url in junk_urls:
        assert client.get(url).status_code == 200

    filtered = client.get(
        reverse("documents:mobile_device_list") + "?platform=ios&status=active&managed_mode=corporate"
    )
    assert filtered.status_code == 200
    assert mobile_device.number in filtered.content.decode()

    page_two = client.get(reverse("documents:mobile_notification_list") + "?page=2")
    assert page_two.status_code == 200


def test_mobile_document_access_detail_views_render(
    client,
    admin_user,
    mobile_device,
    mobile_capture_job,
    mobile_approval_action,
    mobile_notification,
):
    client.force_login(admin_user)

    cases = [
        ("documents:mobile_device_detail", mobile_device),
        ("documents:mobile_capture_job_detail", mobile_capture_job),
        ("documents:mobile_approval_action_detail", mobile_approval_action),
        ("documents:mobile_notification_detail", mobile_notification),
    ]
    for url_name, obj in cases:
        resp = client.get(reverse(url_name, args=[obj.pk]))
        assert resp.status_code == 200
        assert obj.number in resp.content.decode()


def test_mobile_document_access_device_create_edit_delete_round_trip(
    client, admin_user, tenant_a, mobile_device
):
    client.force_login(admin_user)

    create_resp = client.post(
        reverse("documents:mobile_device_create"),
        {
            "device_name": "Round Trip Phone",
            "platform": "android",
            "os_version": "Android 15",
            "app_version": "3.0.0",
            "managed_mode": "corporate",
            "status": "active",
            "owner": admin_user.pk,
            "push_enabled": "on",
            "biometric_enabled": "on",
            "offline_access_enabled": "on",
            "container_encrypted": "on",
            "corporate_data_separation": "on",
            "notes": "",
        },
    )
    assert create_resp.status_code == 302
    device = MobileDevice.objects.get(device_name="Round Trip Phone")
    assert device.tenant_id == tenant_a.pk
    assert device.number.startswith("MDEV-")

    edit_resp = client.post(
        reverse("documents:mobile_device_edit", args=[device.pk]),
        {
            "device_name": "Round Trip Phone (edited)",
            "platform": "android",
            "os_version": "Android 15",
            "app_version": "3.0.1",
            "managed_mode": "byod",
            "status": "suspended",
            "owner": admin_user.pk,
            "container_encrypted": "on",
            "corporate_data_separation": "on",
        },
    )
    assert edit_resp.status_code == 302
    device.refresh_from_db()
    assert device.device_name == "Round Trip Phone (edited)"
    assert device.status == "suspended"

    delete_resp = client.post(reverse("documents:mobile_device_delete", args=[device.pk]))
    assert delete_resp.status_code == 302
    assert not MobileDevice.objects.filter(pk=device.pk).exists()
