import secrets

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.documents.models._base import TenantNumbered
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.services.electronic_forms import (
    HEX_COLOR_RE,
    LAYOUT_MODE_CHOICES,
    extract_fields_list,
    validate_logic_rules_json,
    validate_redirect_url,
    validate_schema_json,
)

HEX_COLOR_VALIDATOR = RegexValidator(
    regex=HEX_COLOR_RE.pattern,
    message="Accent color must be a valid hex code (#RGB or #RRGGBB).",
)


class ElectronicForm(TenantNumbered):
    """Sub-module 13.15: Designer-driven electronic intake form with web, mobile, and kiosk modes."""

    NUMBER_PREFIX = "DFRM"

    CATEGORY_CHOICES = (
        ("intake", "General Intake"),
        ("onboarding", "Onboarding"),
        ("compliance", "Compliance & Attestation"),
        ("request", "Internal / Service Request"),
        ("survey", "Survey & Feedback"),
        ("inspection", "Inspection Checklist"),
        ("incident", "Incident Report"),
        ("vendor", "Vendor / Supplier Intake"),
        ("hr", "HR / People Operations"),
        ("other", "Other"),
    )

    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("published", "Published"),
        ("paused", "Paused"),
        ("archived", "Archived"),
    )

    LAYOUT_MODE_CHOICES = LAYOUT_MODE_CHOICES
    DEFAULT_DOCUMENT_TYPE_CHOICES = Document.DOCUMENT_TYPE_CHOICES
    DEFAULT_CLASSIFICATION_CHOICES = Document.CLASSIFICATION_CHOICES

    STATUS_CSS = {
        "draft": "badge-slate",
        "published": "badge-green",
        "paused": "badge-amber",
        "archived": "badge-muted",
    }

    CATEGORY_CSS = {
        "intake": "badge-info",
        "onboarding": "badge-green",
        "compliance": "badge-amber",
        "request": "badge-info",
        "survey": "badge-slate",
        "inspection": "badge-amber",
        "incident": "badge-red",
        "vendor": "badge-slate",
        "hr": "badge-info",
        "other": "badge-muted",
    }

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=100)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=24, choices=CATEGORY_CHOICES, default="intake", db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="draft", db_index=True)
    version_number = models.PositiveIntegerField(default=1)
    published_at = models.DateTimeField(null=True, blank=True)

    schema_json = models.JSONField(
        default=list,
        blank=True,
        help_text="JSON schema of pages/fields (short_text, long_text, repeating_group, calculated, etc.).",
    )
    logic_rules_json = models.JSONField(
        default=list,
        blank=True,
        help_text="Conditional logic rules reusing DocumentRoutingRule.SUPPORTED_OPERATORS.",
    )
    theme_config_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Layout mode, progress bar, confirmation message, and safe redirect_url.",
    )
    accent_color = models.CharField(
        max_length=7,
        default="#2563EB",
        validators=[HEX_COLOR_VALIDATOR],
        help_text="Hex brand accent color (#RGB or #RRGGBB).",
    )

    allow_web_intake = models.BooleanField(default=True)
    allow_mobile_intake = models.BooleanField(default=True)
    allow_kiosk_mode = models.BooleanField(default=False)
    allow_anonymous_public = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Off by default. Enable only for token-gated anonymous web/kiosk intake.",
    )
    public_token = models.CharField(max_length=64, unique=True, editable=False)
    require_passcode = models.BooleanField(default=False)
    passcode_hash = models.CharField(max_length=128, blank=True, editable=False)

    kiosk_auto_reset_seconds = models.PositiveIntegerField(default=15, validators=[MinValueValidator(1)])
    kiosk_idle_timeout_seconds = models.PositiveIntegerField(default=120, validators=[MinValueValidator(1)])
    allow_save_and_resume = models.BooleanField(default=False)
    allow_offline_cache = models.BooleanField(
        default=False,
        help_text="Metadata flag only. Native Service Worker / IndexedDB offline sync is not installed.",
    )
    consent_required = models.BooleanField(default=False)
    rate_limit_per_hour = models.PositiveIntegerField(default=60, validators=[MinValueValidator(1)])
    max_submissions = models.PositiveIntegerField(null=True, blank=True)
    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)

    default_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    metadata_schema = models.ForeignKey(
        "documents.MetadataSchema",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    retention_schedule = models.ForeignKey(
        "documents.RetentionSchedule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    process_definition = models.ForeignKey(
        "documents.DocumentProcessDefinition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    default_kiosk_device = models.ForeignKey(
        "documents.MobileDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kiosk_electronic_forms",
    )
    consent_purpose = models.ForeignKey(
        "core.ConsentPurpose",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    notification_rule = models.ForeignKey(
        "core.NotificationRule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    department = models.ForeignKey(
        "core.OrgUnit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="electronic_forms",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_electronic_forms",
    )

    default_document_type = models.CharField(
        max_length=40,
        choices=Document.DOCUMENT_TYPE_CHOICES,
        default="general",
    )
    default_classification = models.CharField(
        max_length=20,
        choices=Document.CLASSIFICATION_CHOICES,
        default="internal",
    )

    view_count = models.PositiveIntegerField(default=0)
    start_count = models.PositiveIntegerField(default=0)
    submission_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-updated_at", "-id"]
        verbose_name = "Electronic Form"
        verbose_name_plural = "Electronic Forms"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dfrm_ten_num_uniq"),
            models.UniqueConstraint(fields=["tenant", "slug"], name="doc_dfrm_ten_slug_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status"], name="doc_dfrm_tnt_sts_idx"),
            models.Index(fields=["tenant", "category"], name="doc_dfrm_tnt_cat_idx"),
            models.Index(fields=["tenant", "allow_anonymous_public"], name="doc_dfrm_tnt_pub_idx"),
            models.Index(fields=["tenant", "owner"], name="doc_dfrm_tnt_own_idx"),
            models.Index(fields=["tenant", "-updated_at"], name="doc_dfrm_tnt_upd_idx"),
        ]

    def __str__(self):
        return f"{self.number} - {self.title} (v{self.version_number})"

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def category_badge(self):
        return self.CATEGORY_CSS.get(self.category, "badge-muted")

    @property
    def has_passcode(self):
        return bool(self.passcode_hash)

    @property
    def field_list(self):
        return extract_fields_list(self.schema_json)

    @property
    def layout_mode(self):
        if isinstance(self.theme_config_json, dict):
            mode = self.theme_config_json.get("layout_mode")
            if mode in dict(self.LAYOUT_MODE_CHOICES):
                return mode
        return "single_page"

    def set_passcode(self, raw_passcode):
        if not raw_passcode:
            raise ValueError("Passcode cannot be empty.")
        self.passcode_hash = make_password(raw_passcode)
        self.require_passcode = True

    def clear_passcode(self):
        self.passcode_hash = ""
        self.require_passcode = False

    def check_passcode(self, raw_passcode):
        if not raw_passcode or not self.passcode_hash:
            return False
        return check_password(raw_passcode, self.passcode_hash)

    def is_within_window(self, now=None):
        current = now or timezone.now()
        if self.opens_at and current < self.opens_at:
            return False
        if self.closes_at and current > self.closes_at:
            return False
        return True

    def rotate_public_token(self, save=True):
        """Generate and assign a fresh unique public token with 5-attempt collision retry."""
        for _ in range(5):
            candidate = secrets.token_urlsafe(32)
            if not ElectronicForm.objects.filter(public_token=candidate).exclude(pk=self.pk).exists():
                self.public_token = candidate
                if save and self.pk:
                    try:
                        with transaction.atomic():
                            self.save(update_fields=["public_token", "updated_at"])
                    except IntegrityError:
                        continue
                return candidate
        raise IntegrityError("Could not generate a unique public_token for ElectronicForm after 5 attempts.")

    def clean(self):
        super().clean()
        errors = {}
        if self.opens_at and self.closes_at and self.closes_at < self.opens_at:
            errors["closes_at"] = "Close date/time must be on or after the open date/time."
        if self.accent_color and not HEX_COLOR_RE.match(self.accent_color):
            errors["accent_color"] = "Accent color must be a valid hex code (#RGB or #RRGGBB)."

        ok_schema, schema_errors, norm_fields = validate_schema_json(self.schema_json)
        if not ok_schema:
            errors["schema_json"] = " ".join(schema_errors)
        field_keys = {f["key"] for f in norm_fields}

        ok_logic, logic_errors = validate_logic_rules_json(self.logic_rules_json, field_keys=field_keys or None)
        if not ok_logic:
            errors["logic_rules_json"] = " ".join(logic_errors)

        if self.theme_config_json:
            if not isinstance(self.theme_config_json, dict):
                errors["theme_config_json"] = "Theme configuration must be a JSON object."
            else:
                mode = self.theme_config_json.get("layout_mode")
                if mode and mode not in dict(self.LAYOUT_MODE_CHOICES):
                    errors["theme_config_json"] = f"Unsupported layout_mode '{mode}'."
                redirect_url = self.theme_config_json.get("redirect_url", "")
                if not validate_redirect_url(redirect_url):
                    errors["theme_config_json"] = "redirect_url must be empty, a relative '/' path, or http(s) URL."

        if self.tenant_id:
            fk_checks = (
                ("default_folder", self.default_folder_id, self.default_folder if self.default_folder_id else None),
                ("metadata_schema", self.metadata_schema_id, self.metadata_schema if self.metadata_schema_id else None),
                ("retention_schedule", self.retention_schedule_id, self.retention_schedule if self.retention_schedule_id else None),
                ("process_definition", self.process_definition_id, self.process_definition if self.process_definition_id else None),
                ("default_kiosk_device", self.default_kiosk_device_id, self.default_kiosk_device if self.default_kiosk_device_id else None),
                ("consent_purpose", self.consent_purpose_id, self.consent_purpose if self.consent_purpose_id else None),
                ("notification_rule", self.notification_rule_id, self.notification_rule if self.notification_rule_id else None),
                ("department", self.department_id, self.department if self.department_id else None),
                ("owner", self.owner_id, self.owner if self.owner_id else None),
            )
            for fname, fid, rel in fk_checks:
                if fid and rel is not None and getattr(rel, "tenant_id", None) != self.tenant_id:
                    errors[fname] = "Selected record must belong to the same workspace."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.slug and self.title:
            self.slug = slugify(self.title)[:95] or "form"
        if not self.public_token:
            for _ in range(5):
                candidate = secrets.token_urlsafe(32)
                if ElectronicForm.objects.filter(public_token=candidate).exists():
                    continue
                self.public_token = candidate
                try:
                    with transaction.atomic():
                        return super().save(*args, **kwargs)
                except IntegrityError as exc:
                    if "public_token" in str(exc).lower() and ElectronicForm.objects.filter(public_token=candidate).exists():
                        self.public_token = ""
                        continue
                    raise
            raise IntegrityError(
                "Could not allocate a unique public_token for ElectronicForm after 5 attempts."
            )
        return super().save(*args, **kwargs)
