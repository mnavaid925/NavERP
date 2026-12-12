from django.conf import settings
from django.db import models

from apps.documents.models._base import TenantNumbered


class MobileDevice(TenantNumbered):
    """Registered iOS/Android device with secure-container and offline-access settings."""

    NUMBER_PREFIX = "MDEV"

    PLATFORM_CHOICES = (
        ("ios", "iOS"),
        ("android", "Android"),
    )

    MANAGED_MODE_CHOICES = (
        ("corporate", "Corporate-Owned (Fully Managed)"),
        ("byod", "Bring Your Own Device"),
        ("shared", "Shared Kiosk Device"),
    )

    STATUS_CHOICES = (
        ("pending", "Pending Enrollment"),
        ("active", "Active"),
        ("suspended", "Suspended"),
        ("wipe_requested", "Remote Wipe Requested"),
        ("wiped", "Wiped / Retired"),
    )

    STATUS_CSS = {
        "pending": "badge-amber",
        "active": "badge-green",
        "suspended": "badge-red",
        "wipe_requested": "badge-amber",
        "wiped": "badge-slate",
    }

    PLATFORM_CSS = {
        "ios": "badge-slate",
        "android": "badge-green",
    }

    device_name = models.CharField(max_length=120)
    platform = models.CharField(
        max_length=10, choices=PLATFORM_CHOICES, default="ios", db_index=True
    )
    os_version = models.CharField(max_length=40, blank=True)
    app_version = models.CharField(max_length=20, default="3.0.0")
    managed_mode = models.CharField(
        max_length=20, choices=MANAGED_MODE_CHOICES, default="corporate", db_index=True
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dms_mobile_devices",
    )
    push_enabled = models.BooleanField(default=True)
    biometric_enabled = models.BooleanField(default=True)
    offline_access_enabled = models.BooleanField(default=True)
    container_encrypted = models.BooleanField(default=True)
    corporate_data_separation = models.BooleanField(default=True)
    remote_wipe_requested_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-last_seen_at", "device_name"]
        verbose_name = "Mobile Device"
        verbose_name_plural = "Mobile Devices"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_mdev_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "platform"], name="doc_mdev_tnt_sts_plat_idx"),
            models.Index(fields=["tenant", "managed_mode"], name="doc_mdev_tnt_mode_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.device_name} ({self.get_platform_display()})"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def platform_badge(self):
        return self.PLATFORM_CSS.get(self.platform, "badge-slate")
