"""Unit tests for Sub-module 13.15 Electronic Forms & Data Capture models & services."""

import json
import re
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.models import (
    ConsentPurpose,
    ConsentRecord,
    NotificationChannel,
    NotificationRule,
    NotificationTemplate,
    OrgUnit,
    Party,
)
from apps.documents.models import (
    Document,
    DocumentApprovalWorkflow,
    DocumentAuditTrail,
    DocumentDraft,
    DocumentFolder,
    DocumentMetadataValue,
    DocumentProcessDefinition,
    DocumentProcessInstance,
    DocumentTemplate,
    DocumentVersion,
    DocumentWebhookTrigger,
    ElectronicForm,
    ElectronicFormSubmission,
    FormDocumentRule,
    FormWorkflowStep,
    MetadataSchema,
    MobileDevice,
    RecordDeclaration,
    RetentionSchedule,
    TemplateSection,
)
from apps.documents.services.electronic_forms import (
    HEX_COLOR_RE,
    _is_safe_regex_pattern,
    _sanitize_html_fragment,
    _to_number,
    apply_transform,
    assemble_document_content,
    build_merge_values,
    canonical_submission_hash,
    compute_form_analytics,
    evaluate_condition,
    evaluate_conditions,
    evaluate_form_logic,
    extract_fields_list,
    is_safe_public_redirect,
    is_submission_step_overdue,
    preload_template_sections,
    render_template_tokens,
    run_document_rule,
    run_matching_document_rules,
    safe_eval_arithmetic,
    validate_logic_rules_json,
    validate_redirect_url,
    validate_schema_json,
    validate_submission_payload,
)
from apps.documents.tests.conftest import (
    ELECTRONIC_FORMS_MODEL_FIELDS,
    ELECTRONIC_FORMS_PASSCODE,
)

pytestmark = pytest.mark.django_db

_ELECTRONIC_FORMS_VALID_BADGES = frozenset(
    {
        "badge-green",
        "badge-red",
        "badge-amber",
        "badge-info",
        "badge-muted",
        "badge-slate",
    }
)


def _electronic_forms_make_form(tenant, owner=None, **kwargs):
    """Create a valid ElectronicForm in the given tenant."""
    defaults = {
        "tenant": tenant,
        "title": "Sample Electronic Form",
        "category": "intake",
        "status": "draft",
        "schema_json": [
            {"key": "full_name", "label": "Full Name", "type": "short_text", "page": 1, "order": 10, "required": True},
        ],
        "owner": owner,
    }
    defaults.update(kwargs)
    obj = ElectronicForm(**defaults)
    obj.full_clean(exclude=["slug"] if not obj.slug else None)
    obj.save()
    return obj


def _electronic_forms_make_doc(tenant, owner, title="EF Test Doc", **kwargs):
    """Create a Document in the given tenant."""
    defaults = {
        "tenant": tenant,
        "title": title,
        "document_type": "general",
        "classification": "internal",
        "status": "draft",
        "owner": owner,
    }
    defaults.update(kwargs)
    return Document.objects.create(**defaults)


def _electronic_forms_make_version(tenant, doc, author, major=1, minor=0, **kwargs):
    """Create a DocumentVersion bound to doc."""
    defaults = {
        "tenant": tenant,
        "document": doc,
        "version_label": f"{major}.{minor}",
        "major_number": major,
        "minor_number": minor,
        "patch_number": 0,
        "version_type": "major" if minor == 0 else "minor",
        "status": "draft",
        "author": author,
    }
    defaults.update(kwargs)
    return DocumentVersion.objects.create(**defaults)


def _electronic_forms_make_folder(tenant, owner, name="EF Folder"):
    return DocumentFolder.objects.create(
        tenant=tenant,
        name=name,
        owner=owner,
    )


def _electronic_forms_make_metadata_schema(tenant, user, code="EF-META-01"):
    return MetadataSchema.objects.create(
        tenant=tenant,
        name="EF Metadata Schema",
        code=code,
        target_type="all",
        fields_definition_json=[],
        created_by=user,
    )


def _electronic_forms_make_retention_schedule(tenant, code="EF-RET-01"):
    return RetentionSchedule.objects.create(
        tenant=tenant,
        name="EF Retention Schedule",
        code=code,
        retention_period_years=7,
        compliance_framework="iso_15489",
        retention_mode="modifiable",
    )


def _electronic_forms_make_process_definition(tenant, owner, code="EF-PROC-01"):
    return DocumentProcessDefinition.objects.create(
        tenant=tenant,
        name="EF Process Definition",
        code=code,
        process_category="intake_triage",
        trigger_event="document_created",
        owner=owner,
        status="published",
    )


def _electronic_forms_make_mobile_device(tenant, owner, name="EF Kiosk Tablet"):
    return MobileDevice.objects.create(
        tenant=tenant,
        device_name=name,
        platform="android",
        app_version="1.0.0",
        managed_mode="shared",
        status="active",
        owner=owner,
    )


def _electronic_forms_make_webhook_trigger(tenant, owner, name="EF Webhook"):
    return DocumentWebhookTrigger.objects.create(
        tenant=tenant,
        name=name,
        direction="outbound_webhook",
        trigger_event="document.uploaded",
        http_method="post",
        payload_format="json",
        owner=owner,
    )


def _electronic_forms_make_template(tenant, owner, name="EF Template", content="Hello {{vendor_name}}!"):
    return DocumentTemplate.objects.create(
        tenant=tenant,
        name=name,
        template_type="contract",
        category="vendor",
        content=content,
        owner=owner,
    )


def _electronic_forms_make_consent_purpose(tenant, code="EF-CONSENT"):
    return ConsentPurpose.objects.create(
        tenant=tenant,
        name="Form Processing",
        code=code,
        lawful_basis="consent",
    )


def _electronic_forms_make_notification_rule(tenant, name="EF Notify"):
    channel, _ = NotificationChannel.objects.get_or_create(
        tenant=tenant,
        kind="in_app",
        defaults={"is_enabled": True},
    )
    return NotificationRule.objects.create(
        tenant=tenant,
        name=name,
        event="documents.form_submitted",
        channel=channel,
        audience_kind="user",
    )


def _electronic_forms_make_notification_template(tenant, code="EF-NTPL"):
    return NotificationTemplate.objects.create(
        tenant=tenant,
        code=code,
        name="EF Notification Template",
        channel_kind="email",
        body="Submission received.",
    )


def _electronic_forms_make_org_unit(tenant, name="EF Department"):
    return OrgUnit.objects.create(
        tenant=tenant,
        kind="department",
        name=name,
    )


def _electronic_forms_make_role(tenant, name="EF Approver Role"):
    return Role.objects.create(
        tenant=tenant,
        name=name,
        is_system=False,
    )


def _electronic_forms_make_party(tenant, name="EF Party"):
    return Party.objects.create(
        tenant=tenant,
        kind="organization",
        name=name,
    )


def _electronic_forms_make_draft(tenant, author, title="EF Draft"):
    return DocumentDraft.objects.create(
        tenant=tenant,
        title=title,
        document_type="other",
        status="draft",
        content="draft",
        content_format="html",
        author=author,
    )


def _electronic_forms_make_approval_workflow(tenant, doc, version, initiator):
    return DocumentApprovalWorkflow.objects.create(
        tenant=tenant,
        document=doc,
        version=version,
        title="EF Approval Workflow",
        workflow_type="sequential",
        status="pending",
        initiator=initiator,
    )


def _electronic_forms_make_process_instance(tenant, proc_def, doc, version, initiator):
    return DocumentProcessInstance.objects.create(
        tenant=tenant,
        process_definition=proc_def,
        document=doc,
        version=version,
        initiated_by=initiator,
        status="queued",
    )


def _electronic_forms_make_record_declaration(tenant, doc, version, schedule, user):
    return RecordDeclaration.objects.create(
        tenant=tenant,
        document=doc,
        version=version,
        retention_schedule=schedule,
        declared_by=user,
    )


def _electronic_forms_make_consent_record(tenant, party, purpose):
    return ConsentRecord.objects.create(
        tenant=tenant,
        party=party,
        purpose=purpose,
        action="granted",
        source="web_form",
        occurred_at=timezone.now(),
    )


# ---------------------------------------------------------------------------
# 1. Schema contract, prefixes, sequence formatting, __str__, badge dicts
# ---------------------------------------------------------------------------


def test_electronic_forms_model_field_contract():
    model_map = {
        "ElectronicForm": ElectronicForm,
        "FormWorkflowStep": FormWorkflowStep,
        "FormDocumentRule": FormDocumentRule,
        "ElectronicFormSubmission": ElectronicFormSubmission,
    }
    for name, expected in ELECTRONIC_FORMS_MODEL_FIELDS.items():
        actual = tuple(f.name for f in model_map[name]._meta.fields)
        assert actual == expected, f"{name} field mismatch: {actual} != {expected}"


def test_electronic_forms_number_prefixes_and_sequence_formatting(
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_doc_rule,
    electronic_forms_submission,
):
    assert ElectronicForm.NUMBER_PREFIX == "DFRM"
    assert ElectronicFormSubmission.NUMBER_PREFIX == "DFSB"
    assert FormDocumentRule.NUMBER_PREFIX == "DFGN"
    assert FormWorkflowStep.NUMBER_PREFIX == "DFWF"

    assert re.match(r"^DFRM-\d+$", electronic_forms_vendor_form.number)
    assert re.match(r"^DFSB-\d+$", electronic_forms_submission.number)
    assert re.match(r"^DFGN-\d+$", electronic_forms_doc_rule.number)
    assert re.match(r"^DFWF-\d+$", electronic_forms_workflow_step.number)


def test_electronic_forms_str_representations(
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_doc_rule,
    electronic_forms_submission,
):
    assert str(electronic_forms_vendor_form) == (
        f"{electronic_forms_vendor_form.number} - {electronic_forms_vendor_form.title} "
        f"(v{electronic_forms_vendor_form.version_number})"
    )
    assert str(electronic_forms_submission) == (
        f"{electronic_forms_submission.number} - {electronic_forms_vendor_form.number} "
        f"({electronic_forms_submission.get_status_display()})"
    )
    assert str(electronic_forms_doc_rule) == (
        f"{electronic_forms_doc_rule.number} - {electronic_forms_doc_rule.name}"
    )
    assert str(electronic_forms_workflow_step) == (
        f"{electronic_forms_workflow_step.number} - #{electronic_forms_workflow_step.step_order} "
        f"{electronic_forms_workflow_step.name}"
    )


def test_electronic_forms_badge_dicts_use_only_valid_theme_classes(
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_doc_rule,
    electronic_forms_submission,
):
    dicts_to_check = [
        (ElectronicForm.STATUS_CSS, ElectronicForm.STATUS_CHOICES),
        (ElectronicForm.CATEGORY_CSS, ElectronicForm.CATEGORY_CHOICES),
        (ElectronicFormSubmission.STATUS_CSS, ElectronicFormSubmission.STATUS_CHOICES),
        (ElectronicFormSubmission.CHANNEL_CSS, ElectronicFormSubmission.CHANNEL_CHOICES),
        (ElectronicFormSubmission.VALIDATION_STATUS_CSS, ElectronicFormSubmission.VALIDATION_STATUS_CHOICES),
        (FormDocumentRule.TRIGGER_EVENT_CSS, FormDocumentRule.TRIGGER_EVENT_CHOICES),
        (FormDocumentRule.OUTPUT_MODE_CSS, FormDocumentRule.OUTPUT_MODE_CHOICES),
        (FormDocumentRule.OUTPUT_FORMAT_CSS, FormDocumentRule.OUTPUT_FORMAT_CHOICES),
        (FormWorkflowStep.STEP_TYPE_CSS, FormWorkflowStep.STEP_TYPE_CHOICES),
        (FormWorkflowStep.ASSIGNMENT_MODE_CSS, FormWorkflowStep.ASSIGNMENT_MODE_CHOICES),
    ]
    for css_map, choices in dicts_to_check:
        choice_keys = {k for k, _ in choices}
        assert set(css_map.keys()) == choice_keys
        for css in css_map.values():
            assert css in _ELECTRONIC_FORMS_VALID_BADGES, f"Invalid badge class: {css}"

    assert electronic_forms_vendor_form.status_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_vendor_form.category_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_submission.status_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_submission.channel_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_submission.validation_status_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_doc_rule.trigger_event_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_doc_rule.output_mode_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_doc_rule.output_format_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_workflow_step.step_type_badge in _ELECTRONIC_FORMS_VALID_BADGES
    assert electronic_forms_workflow_step.assignment_mode_badge in _ELECTRONIC_FORMS_VALID_BADGES


# ---------------------------------------------------------------------------
# 2. ElectronicForm model invariants
# ---------------------------------------------------------------------------


def test_electronic_forms_slug_auto_generation_and_fallback(tenant_a, admin_user):
    form_normal = _electronic_forms_make_form(tenant_a, admin_user, title="Supplier Intake 2027!")
    assert form_normal.slug == "supplier-intake-2027"

    form_long = _electronic_forms_make_form(tenant_a, admin_user, title="A" * 130)
    assert len(form_long.slug) == 95

    form_symbols = _electronic_forms_make_form(tenant_a, admin_user, title="!!!???")
    assert form_symbols.slug == "form"


def test_electronic_forms_unique_constraints_and_cross_tenant_slug(tenant_a, tenant_b, admin_user, admin_b):
    form_a = _electronic_forms_make_form(tenant_a, admin_user, title="Shared Slug Form", slug="shared-slug")
    form_b = _electronic_forms_make_form(tenant_b, admin_b, title="Shared Slug Form", slug="shared-slug")
    assert form_a.slug == form_b.slug == "shared-slug"

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ElectronicForm.objects.create(
                tenant=tenant_a,
                title="Duplicate Slug",
                slug="shared-slug",
                owner=admin_user,
            )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            dup = ElectronicForm(
                tenant=tenant_a,
                title="Duplicate Number",
                slug="different-slug-num",
                owner=admin_user,
            )
            dup.number = form_a.number
            dup.save()


def test_electronic_forms_public_token_generation_and_rotation(tenant_a, admin_user):
    form_obj = _electronic_forms_make_form(tenant_a, admin_user, title="Token Form")
    first_token = form_obj.public_token
    assert len(first_token) >= 32

    unsaved_token = form_obj.rotate_public_token(save=False)
    assert unsaved_token != first_token
    form_obj.refresh_from_db()
    assert form_obj.public_token == first_token

    rotated = form_obj.rotate_public_token(save=True)
    assert rotated != first_token
    form_obj.refresh_from_db()
    assert form_obj.public_token == rotated


def test_electronic_forms_public_token_exhaustion_raises_integrity_error(tenant_a, admin_user):
    existing = _electronic_forms_make_form(tenant_a, admin_user, title="Existing Token Owner")
    target = _electronic_forms_make_form(tenant_a, admin_user, title="Rotate Target")

    with patch(
        "apps.documents.models.ElectronicForms.ElectronicForms.secrets.token_urlsafe",
        return_value=existing.public_token,
    ):
        with pytest.raises(IntegrityError, match="5 attempts"):
            target.rotate_public_token(save=True)

        fresh = ElectronicForm(tenant=tenant_a, title="Colliding New Form", slug="colliding-new-form", owner=admin_user)
        with pytest.raises(IntegrityError, match="5 attempts"):
            fresh.save()


def test_electronic_forms_public_token_save_retries_on_integrity_error(tenant_a, admin_user):
    real_save = ElectronicForm.__mro__[1].save  # TenantNumbered.save

    calls = {"save": 0, "exists": 0}

    def _mock_exists(self):
        calls["exists"] += 1
        # Simulate TOCTOU race: pre-check returns False, post-IntegrityError check returns True
        return calls["exists"] == 2

    def _mock_super_save(self, *args, **kwargs):
        calls["save"] += 1
        if calls["save"] == 1:
            raise IntegrityError("UNIQUE constraint failed: documents_electronicform.public_token")
        return real_save(self, *args, **kwargs)

    tokens = ["tok-race-collision-1234567890", "tok-race-winner-123456789012"]
    with patch(
        "apps.documents.models.ElectronicForms.ElectronicForms.secrets.token_urlsafe",
        side_effect=tokens,
    ), patch(
        "django.db.models.query.QuerySet.exists",
        _mock_exists,
    ), patch.object(ElectronicForm.__mro__[1], "save", _mock_super_save):
        new_form = ElectronicForm(tenant=tenant_a, title="Retry Winner", slug="retry-winner", owner=admin_user)
        new_form.save()
        assert new_form.public_token == "tok-race-winner-123456789012"
        assert calls["save"] == 2


def test_electronic_forms_passcode_lifecycle(electronic_forms_vendor_form, electronic_forms_protected_form):
    assert not electronic_forms_vendor_form.has_passcode
    assert not electronic_forms_vendor_form.check_passcode("anything")

    with pytest.raises(ValueError):
        electronic_forms_vendor_form.set_passcode("")

    assert electronic_forms_protected_form.has_passcode
    assert electronic_forms_protected_form.require_passcode
    assert electronic_forms_protected_form.passcode_hash != ELECTRONIC_FORMS_PASSCODE
    assert ELECTRONIC_FORMS_PASSCODE not in electronic_forms_protected_form.passcode_hash
    assert electronic_forms_protected_form.check_passcode(ELECTRONIC_FORMS_PASSCODE)
    assert not electronic_forms_protected_form.check_passcode("WrongPass!")
    assert not electronic_forms_protected_form.check_passcode("")

    electronic_forms_protected_form.clear_passcode()
    assert not electronic_forms_protected_form.has_passcode
    assert not electronic_forms_protected_form.require_passcode
    assert not electronic_forms_protected_form.check_passcode(ELECTRONIC_FORMS_PASSCODE)


@pytest.mark.parametrize(
    "bad_color",
    ["#fff\n", "#2563EB\n", "#12345", "#12", "2563EB", "#GGGGGG", "red", "#1234567", ""],
)
def test_electronic_forms_hex_color_regex_rejects_invalid_and_newline(bad_color):
    assert HEX_COLOR_RE.match(bad_color) is None


@pytest.mark.parametrize("good_color", ["#fff", "#FFF", "#2563EB", "#00aaff", "#000"])
def test_electronic_forms_hex_color_regex_accepts_valid(good_color):
    assert HEX_COLOR_RE.match(good_color) is not None


def test_electronic_forms_hex_color_clean_rejects_trailing_newline(tenant_a, admin_user):
    form_obj = ElectronicForm(
        tenant=tenant_a,
        title="Bad Color Form",
        slug="bad-color-form",
        accent_color="#fff\n",
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        form_obj.full_clean()
    assert "accent_color" in exc.value.message_dict


def test_electronic_forms_window_validation_and_is_within_window(tenant_a, admin_user):
    now = timezone.now()
    later = now + timedelta(days=2)
    earlier = now - timedelta(days=2)

    bad = ElectronicForm(
        tenant=tenant_a,
        title="Inverted Window",
        slug="inverted-window",
        opens_at=later,
        closes_at=earlier,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad.full_clean()
    assert "closes_at" in exc.value.message_dict

    same_edge = _electronic_forms_make_form(tenant_a, admin_user, title="Exact Edge", opens_at=now, closes_at=now)
    assert same_edge.is_within_window(now=now) is True
    assert same_edge.is_within_window(now=now - timedelta(seconds=1)) is False
    assert same_edge.is_within_window(now=now + timedelta(seconds=1)) is False

    windowed = _electronic_forms_make_form(tenant_a, admin_user, title="Window Form", opens_at=earlier, closes_at=later)
    assert windowed.is_within_window(now=now) is True
    assert windowed.is_within_window(now=earlier - timedelta(seconds=1)) is False
    assert windowed.is_within_window(now=later + timedelta(seconds=1)) is False

    unbounded = _electronic_forms_make_form(tenant_a, admin_user, title="Open Form")
    assert unbounded.is_within_window(now=now) is True


@pytest.mark.parametrize(
    "good_url",
    [None, "", "   ", "/thanks", "/forms/done?ok=1", "https://example.com/done", "http://example.org/"],
)
def test_electronic_forms_validate_redirect_url_allows_safe(good_url):
    assert validate_redirect_url(good_url) is True
    assert is_safe_public_redirect(good_url) is True


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "//evil.com/phish",
        "/\\evil.com",
        "https://example.com/\r\nSet-Cookie: a=b",
        "https://example.com/a\nb",
        "https://example.com/a\rb",
        "/ok\x00evil",
        "/ok\x7fevil",
        "ftp://example.com/file",
        "relative-no-slash",
    ],
)
def test_electronic_forms_validate_redirect_url_rejects_unsafe(bad_url):
    assert validate_redirect_url(bad_url) is False


def test_electronic_forms_theme_config_validation_and_properties(tenant_a, admin_user):
    bad_redirect = ElectronicForm(
        tenant=tenant_a,
        title="Bad Redirect",
        slug="bad-redirect",
        theme_config_json={"redirect_url": "javascript:alert(1)"},
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_redirect.full_clean()
    assert "theme_config_json" in exc.value.message_dict

    bad_mode = ElectronicForm(
        tenant=tenant_a,
        title="Bad Mode",
        slug="bad-mode",
        theme_config_json={"layout_mode": "carousel_3d"},
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_mode.full_clean()
    assert "theme_config_json" in exc.value.message_dict

    non_dict = ElectronicForm(
        tenant=tenant_a,
        title="Non Dict Theme",
        slug="non-dict-theme",
        theme_config_json=["not", "a", "dict"],
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        non_dict.full_clean()
    assert "theme_config_json" in exc.value.message_dict

    wizard = _electronic_forms_make_form(
        tenant_a,
        admin_user,
        title="Wizard Form",
        schema_json={"fields": [{"key": "a", "label": "A", "type": "short_text"}]},
        theme_config_json={"layout_mode": "multi_step_wizard"},
    )
    assert wizard.layout_mode == "multi_step_wizard"
    assert len(wizard.field_list) == 1

    fallback = _electronic_forms_make_form(tenant_a, admin_user, title="Fallback Form", theme_config_json={})
    assert fallback.layout_mode == "single_page"


def test_electronic_forms_electronic_form_rejects_cross_tenant_fks(tenant_a, tenant_b, admin_user, admin_b):
    b_fks = {
        "default_folder": _electronic_forms_make_folder(tenant_b, admin_b, "B Folder"),
        "metadata_schema": _electronic_forms_make_metadata_schema(tenant_b, admin_b, "EF-B-META"),
        "retention_schedule": _electronic_forms_make_retention_schedule(tenant_b, "EF-B-RET"),
        "process_definition": _electronic_forms_make_process_definition(tenant_b, admin_b, "EF-B-PROC"),
        "default_kiosk_device": _electronic_forms_make_mobile_device(tenant_b, admin_b, "B Tablet"),
        "consent_purpose": _electronic_forms_make_consent_purpose(tenant_b, "EF-B-CONSENT"),
        "notification_rule": _electronic_forms_make_notification_rule(tenant_b, "B Notify"),
        "department": _electronic_forms_make_org_unit(tenant_b, "B Dept"),
        "owner": admin_b,
    }
    for fname, bad_rel in b_fks.items():
        kwargs = {
            "tenant": tenant_a,
            "title": f"Cross {fname}",
            "slug": f"cross-{fname}",
            "owner": admin_user,
        }
        kwargs[fname] = bad_rel
        obj = ElectronicForm(**kwargs)
        with pytest.raises(ValidationError) as exc:
            obj.full_clean()
        assert fname in exc.value.message_dict, f"Expected cross-tenant rejection for {fname}"


# ---------------------------------------------------------------------------
# 3. ElectronicFormSubmission model invariants
# ---------------------------------------------------------------------------


def test_electronic_forms_submission_resume_token_hashes_only_and_clears(electronic_forms_draft_submission):
    sub, raw_token = electronic_forms_draft_submission
    assert raw_token
    assert sub.resume_token_hash != raw_token
    assert len(sub.resume_token_hash) == 64
    assert sub.resume_token_hash == ElectronicFormSubmission.hash_resume_token(raw_token)

    with patch(
        "apps.documents.models.ElectronicForms.ElectronicFormSubmissions.secrets.token_urlsafe",
        return_value=raw_token,
    ):
        other = ElectronicFormSubmission(tenant=sub.tenant, form=sub.form, response_data_json={})
        with pytest.raises(IntegrityError, match="5 attempts"):
            other.issue_resume_token()

    sub.clear_resume_token()
    assert sub.resume_token_hash is None


def test_electronic_forms_submission_hash_determinism_and_integrity(tenant_a, electronic_forms_vendor_form):
    h1 = canonical_submission_hash({"b": 2, "a": 1})
    h2 = canonical_submission_hash({"a": 1, "b": 2})
    assert h1 == h2

    sub = ElectronicFormSubmission(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        response_data_json={"vendor_name": "Acme", "tax_exempt": False},
    )
    assert sub.verify_integrity() is None

    sub.submission_hash = sub.compute_submission_hash()
    assert sub.verify_integrity() is True

    sub.response_data_json = {"vendor_name": "Tampered", "tax_exempt": False}
    assert sub.verify_integrity() is False


def test_electronic_forms_submission_completion_seconds_null_semantics(tenant_a, electronic_forms_vendor_form):
    now = timezone.now()
    sub = ElectronicFormSubmission(tenant=tenant_a, form=electronic_forms_vendor_form, response_data_json={})
    assert sub.compute_completion_seconds() is None

    sub.started_at = now
    sub.submitted_at = None
    assert sub.compute_completion_seconds() is None

    sub.started_at = None
    sub.submitted_at = now
    assert sub.compute_completion_seconds() is None

    # Inverted timestamps -> NULL (not 0 or negative)
    sub.started_at = now
    sub.submitted_at = now - timedelta(seconds=5)
    assert sub.compute_completion_seconds() is None

    # Equal timestamps -> 0
    sub.started_at = now
    sub.submitted_at = now
    assert sub.compute_completion_seconds() == 0

    sub.started_at = now - timedelta(seconds=42)
    sub.submitted_at = now
    assert sub.compute_completion_seconds() == 42


def test_electronic_forms_submission_submitter_display_fallbacks(tenant_a, admin_user, electronic_forms_vendor_form):
    sub = ElectronicFormSubmission(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        submitter_name="Jane Doe",
        submitter_user=admin_user,
        submitter_email="jane@example.com",
    )
    assert sub.submitter_display == "Jane Doe"

    sub.submitter_name = ""
    admin_user.first_name = "Alice"
    admin_user.last_name = "Smith"
    admin_user.save(update_fields=["first_name", "last_name"])
    assert sub.submitter_display == "Alice Smith"

    admin_user.first_name = ""
    admin_user.last_name = ""
    admin_user.save(update_fields=["first_name", "last_name"])
    assert sub.submitter_display == admin_user.username

    sub.submitter_user = None
    assert sub.submitter_display == "jane@example.com"

    sub.submitter_email = ""
    assert sub.submitter_display == "Anonymous"


def test_electronic_forms_submission_clean_rejects_non_dict_and_cross_tenant_fks(
    tenant_a,
    tenant_b,
    admin_b,
    electronic_forms_vendor_form,
    electronic_forms_other_tenant_form,
):
    bad_payload = ElectronicFormSubmission(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        response_data_json=["not", "a", "dict"],
    )
    with pytest.raises(ValidationError) as exc:
        bad_payload.full_clean()
    assert "response_data_json" in exc.value.message_dict

    b_doc = _electronic_forms_make_doc(tenant_b, admin_b, "B Sub Doc")
    b_ver = _electronic_forms_make_version(tenant_b, b_doc, admin_b)
    b_sched = _electronic_forms_make_retention_schedule(tenant_b, "EF-SUB-B-RET")
    b_proc = _electronic_forms_make_process_definition(tenant_b, admin_b, "EF-SUB-B-PROC")
    b_party = _electronic_forms_make_party(tenant_b, "B Party")
    b_purpose = _electronic_forms_make_consent_purpose(tenant_b, "EF-SUB-B-CON")

    b_fks = {
        "form": electronic_forms_other_tenant_form,
        "submitter_user": admin_b,
        "submitter_party": b_party,
        "consent_record": _electronic_forms_make_consent_record(tenant_b, b_party, b_purpose),
        "kiosk_device": _electronic_forms_make_mobile_device(tenant_b, admin_b, "B Sub Kiosk"),
        "generated_draft": _electronic_forms_make_draft(tenant_b, admin_b, "B Draft"),
        "generated_document": b_doc,
        "generated_version": b_ver,
        "approval_workflow": _electronic_forms_make_approval_workflow(tenant_b, b_doc, b_ver, admin_b),
        "process_instance": _electronic_forms_make_process_instance(tenant_b, b_proc, b_doc, b_ver, admin_b),
        "record_declaration": _electronic_forms_make_record_declaration(tenant_b, b_doc, b_ver, b_sched, admin_b),
    }
    for fname, bad_rel in b_fks.items():
        kwargs = {
            "tenant": tenant_a,
            "form": electronic_forms_vendor_form,
            "response_data_json": {},
        }
        kwargs[fname] = bad_rel
        sub = ElectronicFormSubmission(**kwargs)
        with pytest.raises(ValidationError) as exc:
            sub.full_clean()
        assert fname in exc.value.message_dict, f"Expected cross-tenant rejection for {fname}"


# ---------------------------------------------------------------------------
# 4. FormDocumentRule model invariants
# ---------------------------------------------------------------------------


def test_electronic_forms_document_rule_requirements_and_honest_formats(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    allowed_formats = {k for k, _ in FormDocumentRule.OUTPUT_FORMAT_CHOICES}
    assert allowed_formats == {"html", "markdown", "plain_text", "json_snapshot"}
    assert "pdf" not in allowed_formats
    assert "docx" not in allowed_formats

    bad_record = FormDocumentRule(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="Missing Retention",
        auto_declare_record=True,
    )
    with pytest.raises(ValidationError) as exc:
        bad_record.full_clean()
    assert "retention_schedule" in exc.value.message_dict

    bad_proc = FormDocumentRule(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="Missing Process",
        auto_start_process=True,
    )
    with pytest.raises(ValidationError) as exc:
        bad_proc.full_clean()
    assert "process_definition" in exc.value.message_dict

    good = FormDocumentRule(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="Complete Rule",
        auto_declare_record=True,
        retention_schedule=_electronic_forms_make_retention_schedule(tenant_a, "EF-RULE-A-RET"),
        auto_start_process=True,
        process_definition=_electronic_forms_make_process_definition(tenant_a, admin_user, "EF-RULE-A-PROC"),
    )
    good.full_clean()


def test_electronic_forms_document_rule_rejects_cross_tenant_fks(
    tenant_a,
    tenant_b,
    admin_b,
    electronic_forms_vendor_form,
    electronic_forms_other_tenant_form,
):
    b_fks = {
        "form": electronic_forms_other_tenant_form,
        "template": _electronic_forms_make_template(tenant_b, admin_b, "B Template"),
        "target_folder": _electronic_forms_make_folder(tenant_b, admin_b, "B Rule Folder"),
        "target_document": _electronic_forms_make_doc(tenant_b, admin_b, "B Rule Doc"),
        "metadata_schema": _electronic_forms_make_metadata_schema(tenant_b, admin_b, "EF-R-B-META"),
        "retention_schedule": _electronic_forms_make_retention_schedule(tenant_b, "EF-R-B-RET"),
        "process_definition": _electronic_forms_make_process_definition(tenant_b, admin_b, "EF-R-B-PROC"),
        "webhook_trigger": _electronic_forms_make_webhook_trigger(tenant_b, admin_b, "B Webhook"),
    }
    for fname, bad_rel in b_fks.items():
        kwargs = {
            "tenant": tenant_a,
            "form": electronic_forms_vendor_form,
            "name": f"Cross Rule {fname}",
        }
        kwargs[fname] = bad_rel
        rule = FormDocumentRule(**kwargs)
        with pytest.raises(ValidationError) as exc:
            rule.full_clean()
        assert fname in exc.value.message_dict, f"Expected cross-tenant rejection for {fname}"


# ---------------------------------------------------------------------------
# 5. FormWorkflowStep model invariants
# ---------------------------------------------------------------------------


def test_electronic_forms_workflow_step_assignment_and_target_requirements(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    cases = [
        ("specific_user", {}, "assignee_user"),
        ("role_pool", {}, "assignee_role"),
        ("org_unit", {}, "assignee_org_unit"),
        ("field_email_value", {"assignee_field_key": "   "}, "assignee_field_key"),
    ]
    for mode, extra, expected_err in cases:
        step = FormWorkflowStep(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            step_order=10,
            name=f"Mode {mode}",
            assignment_mode=mode,
            **extra,
        )
        with pytest.raises(ValidationError) as exc:
            step.full_clean()
        assert expected_err in exc.value.message_dict

    manager_step = FormWorkflowStep(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        step_order=15,
        name="Manager Step",
        assignment_mode="form_submitter_manager",
    )
    manager_step.full_clean()
    assert manager_step.assignee_display == "Submitter Manager"

    jump_missing = FormWorkflowStep(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        step_order=20,
        name="Jump Missing",
        assignment_mode="specific_user",
        assignee_user=admin_user,
        on_approve_action="jump_to_step",
    )
    with pytest.raises(ValidationError) as exc:
        jump_missing.full_clean()
    assert "on_approve_target_step" in exc.value.message_dict

    ret_missing = FormWorkflowStep(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        step_order=30,
        name="Return Missing",
        assignment_mode="specific_user",
        assignee_user=admin_user,
        on_reject_action="return_to_step",
    )
    with pytest.raises(ValidationError) as exc:
        ret_missing.full_clean()
    assert "on_reject_target_step" in exc.value.message_dict


def test_electronic_forms_workflow_step_assignee_display_all_modes(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    admin_user.first_name = "Bob"
    admin_user.last_name = "Reviewer"
    admin_user.save(update_fields=["first_name", "last_name"])
    role = _electronic_forms_make_role(tenant_a, "Finance Pool")
    dept = _electronic_forms_make_org_unit(tenant_a, "Operations")

    s_user = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="U", assignment_mode="specific_user", assignee_user=admin_user)
    s_role = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="R", assignment_mode="role_pool", assignee_role=role)
    s_org = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="O", assignment_mode="org_unit", assignee_org_unit=dept)
    s_field = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="F", assignment_mode="field_email_value", assignee_field_key="manager_email")
    s_empty_field = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="EF", assignment_mode="field_email_value", assignee_field_key="")
    s_mgr = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="M", assignment_mode="form_submitter_manager")
    s_unknown = FormWorkflowStep(tenant=tenant_a, form=electronic_forms_vendor_form, name="X", assignment_mode="specific_user")

    assert s_user.assignee_display == "Bob Reviewer"
    assert s_role.assignee_display == "Finance Pool"
    assert s_org.assignee_display == "Operations"
    assert s_field.assignee_display == "Field: manager_email"
    assert s_empty_field.assignee_display == "—"
    assert s_mgr.assignee_display == "Submitter Manager"
    assert s_unknown.assignee_display == "—"


def test_electronic_forms_workflow_step_rejects_cross_tenant_fks(
    tenant_a,
    tenant_b,
    admin_user,
    admin_b,
    electronic_forms_vendor_form,
    electronic_forms_other_tenant_form,
):
    b_role = _electronic_forms_make_role(tenant_b, "B Role")
    b_dept = _electronic_forms_make_org_unit(tenant_b, "B Step Dept")
    b_ntpl = _electronic_forms_make_notification_template(tenant_b, "EF-B-NTPL")
    b_nrule = _electronic_forms_make_notification_rule(tenant_b, "B Step Notify")

    b_fks = {
        "form": electronic_forms_other_tenant_form,
        "assignee_user": admin_b,
        "assignee_role": b_role,
        "assignee_org_unit": b_dept,
        "escalation_user": admin_b,
        "escalation_role": b_role,
        "notification_template": b_ntpl,
        "notification_rule": b_nrule,
    }
    for fname, bad_rel in b_fks.items():
        kwargs = {
            "tenant": tenant_a,
            "form": electronic_forms_vendor_form,
            "step_order": 10,
            "name": f"Cross Step {fname}",
            "assignment_mode": "specific_user",
            "assignee_user": admin_user,
        }
        kwargs[fname] = bad_rel
        step = FormWorkflowStep(**kwargs)
        with pytest.raises(ValidationError) as exc:
            step.full_clean()
        assert fname in exc.value.message_dict, f"Expected cross-tenant rejection for {fname}"


# ---------------------------------------------------------------------------
# 6. services/electronic_forms.py pure helpers & runners
# ---------------------------------------------------------------------------


def test_electronic_forms_extract_and_validate_schema_json():
    assert extract_fields_list([{"key": "a"}, "ignore"]) == [{"key": "a"}]
    assert extract_fields_list({"fields": [{"key": "b"}]}) == [{"key": "b"}]
    assert extract_fields_list("bad") == []

    ok, errs, norm = validate_schema_json(None)
    assert ok is True and errs == [] and norm == []

    ok, errs, norm = validate_schema_json(
        [
            {"key": "z_field", "label": "Z", "type": "short_text", "page": 2, "order": 1},
            {"key": "a_field", "label": "A", "type": "email", "page": 1, "order": 20},
            {"key": "b_field", "label": "B", "type": "number", "page": 1, "order": 10},
        ]
    )
    assert ok is True and errs == []
    assert [f["key"] for f in norm] == ["b_field", "a_field", "z_field"]

    ok, errs, _ = validate_schema_json({"not_fields": []})
    assert ok is False and "fields" in errs[0]

    ok, errs, _ = validate_schema_json(
        [
            "not-a-dict",
            {"key": "1bad", "label": "Bad Key"},
            {"key": "dup", "label": "First"},
            {"key": "dup", "label": "Second"},
            {"key": "nolabel", "label": ""},
            {"key": "badtype", "label": "Bad Type", "type": "hologram"},
            {"key": "bigcalc", "label": "Big", "type": "calculated", "formula": "1+" * 140},
        ]
    )
    assert ok is False
    joined = " ".join(errs)
    assert "JSON object" in joined
    assert "invalid key" in joined
    assert "Duplicate field key" in joined
    assert "must have a label" in joined
    assert "unsupported type" in joined
    assert "exceeds 256" in joined


def test_electronic_forms_validate_logic_rules_json_checks_target_field_and_operators():
    ok, errs = validate_logic_rules_json(
        [
            {
                "logic": "all_and",
                "conditions": [{"field": "flag", "operator": "eq", "value": True}],
                "action": "show",
                "target_field": "details",
            },
            {
                "logic": "any_or",
                "conditions": [{"field": "code", "operator": "regex_match", "value": r"^[A-Z]+-\d+$"}],
                "action": "skip_to_page",
                "target_page": 2,
            },
            {
                "logic": "all_and",
                "conditions": [],
                "action": "calculate",
                "target_field": "total",
                "formula": "price * qty",
            },
        ],
        field_keys={"flag", "details", "code", "total", "price", "qty"},
    )
    assert ok is True and errs == []

    # I10: unknown target_field must be rejected when field_keys known
    ok, errs = validate_logic_rules_json(
        [
            {
                "logic": "all_and",
                "conditions": [{"field": "flag", "operator": "eq", "value": True}],
                "action": "show",
                "target_field": "ghost_target",
            },
            {
                "logic": "invalid_mode",
                "conditions": [
                    {"field": "missing_field", "operator": "bogus_op", "value": 1},
                    {"field": "flag", "operator": "regex_match", "value": "(a+)+"},
                ],
                "action": "bogus_action",
            },
            {"action": "calculate", "target_field": "total", "formula": ""},
            {"action": "skip_to_page", "target_page": 0},
        ],
        field_keys={"flag", "total"},
    )
    assert ok is False
    joined = " ".join(errs)
    assert "targets unknown field 'ghost_target'" in joined
    assert "references unknown field 'missing_field'" in joined
    assert "unsupported operator 'bogus_op'" in joined
    assert "unsupported action 'bogus_action'" in joined
    assert "all_and" in joined
    assert "unsafe construct" in joined
    assert "requires formula" in joined
    assert "positive target_page" in joined

    ok, errs = validate_logic_rules_json("not-a-list")
    assert ok is False


@pytest.mark.parametrize(
    "unsafe_pat",
    [
        "",
        "a" * 201,
        r"a{1,1000}",
        r"(?=abc)abc",
        r"(?:abc)",
        r"(a)\1",
        r"(a+)+",
        r"(a*)*",
        r"(foo|bar)+",
        r"(foo|bar)*",
        r"(foo|bar)?",
    ],
)
def test_electronic_forms_is_safe_regex_pattern_rejects_redos(unsafe_pat):
    assert _is_safe_regex_pattern(unsafe_pat) is False


@pytest.mark.parametrize("safe_pat", [r"^[A-Z]+-\d+$", r"^INV-\d\d\d\d$", r"acme|globex"])
def test_electronic_forms_is_safe_regex_pattern_accepts_safe(safe_pat):
    assert _is_safe_regex_pattern(safe_pat) is True


def test_electronic_forms_safe_eval_arithmetic():
    ctx = {"qty": 4, "price": "25.50", "discount": 2}
    assert safe_eval_arithmetic("qty * price - discount", ctx) == 100
    assert safe_eval_arithmetic("round((qty * price) / 3, 2)", ctx) == 34.0
    assert safe_eval_arithmetic("min(10, 4, 8)", ctx) == 4
    assert safe_eval_arithmetic("max(10, 4, 8)", ctx) == 10
    assert safe_eval_arithmetic("sum(1, 2, 3)", ctx) == 6
    assert safe_eval_arithmetic("-discount + +qty", ctx) == 2
    assert safe_eval_arithmetic("missing_var + 5", ctx) == 5

    # Blocked expressions & error cases
    assert safe_eval_arithmetic("2 ** 10", ctx) is None
    assert safe_eval_arithmetic("__import__('os').system('ls')", ctx) is None
    assert safe_eval_arithmetic("qty.__class__", ctx) is None
    assert safe_eval_arithmetic("round(1.234, ndigits=2)", ctx) is None
    assert safe_eval_arithmetic("'hello'", ctx) is None
    assert safe_eval_arithmetic("True + 1", ctx) is None
    assert safe_eval_arithmetic("10 / 0", ctx) is None
    assert safe_eval_arithmetic("1 +", ctx) is None
    assert safe_eval_arithmetic("1 + " * 70 + "1", ctx) is None  # > MAX_FORMULA_LEN / nodes
    assert safe_eval_arithmetic("+".join(["1"] * 40), ctx) is None  # > MAX_FORMULA_NODES


def test_electronic_forms_to_number_length_cap_and_edge_cases():
    assert _to_number("1,234.50") == 1234.5
    assert _to_number(Decimal("9.99")) == 9.99
    assert _to_number(True) is None
    assert _to_number(False) is None
    assert _to_number(None) is None
    assert _to_number("") is None
    assert _to_number("NaN") is None
    assert _to_number("inf") is None
    assert _to_number("-inf") is None
    # M18: > 64 chars rejected without parsing giant numeric string
    assert _to_number("9" * 64) is not None
    assert _to_number("9" * 65) is None


def test_electronic_forms_evaluate_condition_boolean_and_operators():
    # I1: string booleans coerced properly — 'false'/'0' MUST NOT match True
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "false"}) is False
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "0"}) is False
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "no"}) is False
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "off"}) is False
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "maybe"}) is False
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "true"}) is True
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "1"}) is True
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "yes"}) is True
    assert evaluate_condition({"field": "flag", "operator": "eq", "value": True}, {"flag": "on"}) is True
    assert evaluate_condition({"field": "flag", "operator": "ne", "value": True}, {"flag": "false"}) is True

    assert evaluate_condition({"field": "amount", "operator": "gt", "value": 100}, {"amount": 150}) is True
    assert evaluate_condition({"field": "amount", "operator": "gte", "value": 100}, {"amount": 100}) is True
    assert evaluate_condition({"field": "amount", "operator": "lt", "value": 100}, {"amount": 99}) is True
    assert evaluate_condition({"field": "amount", "operator": "lte", "value": 100}, {"amount": 100}) is True
    assert evaluate_condition({"field": "tier", "operator": "in", "value": ["gold", "silver"]}, {"tier": "GOLD"}) is True
    assert evaluate_condition({"field": "tier", "operator": "in", "value": "gold, silver"}, {"tier": "silver"}) is True
    assert evaluate_condition({"field": "tier", "operator": "not_in", "value": ["gold"]}, {"tier": "bronze"}) is True
    assert evaluate_condition({"field": "tags", "operator": "contains", "value": "vip"}, {"tags": ["new", "VIP-2"]}) is True
    assert evaluate_condition({"field": "note", "operator": "contains", "value": "urgent"}, {"note": "Very URGENT"}) is True
    assert evaluate_condition({"field": "code", "operator": "regex_match", "value": r"^PR-\d+$"}, {"code": "PR-42"}) is True
    assert evaluate_condition({"field": "code", "operator": "regex_match", "value": r"(a+)+"}, {"code": "aaaa"}) is False
    assert evaluate_condition({"field": "x", "operator": "is_set"}, {"x": "ok"}) is True
    assert evaluate_condition({"field": "x", "operator": "is_set"}, {"x": False}) is False
    assert evaluate_condition({"field": "x", "operator": "is_empty"}, {"x": []}) is True
    assert evaluate_condition({"field": "x", "operator": "is_empty"}, {"x": "ok"}) is False

    assert evaluate_conditions([], {}) is True
    assert evaluate_conditions(
        {"logic": "any_or", "conditions": [{"field": "a", "operator": "eq", "value": 1}, {"field": "b", "operator": "eq", "value": 2}]},
        {"a": 0, "b": 2},
    ) is True
    assert evaluate_conditions(
        {"logic": "all_and", "conditions": [{"field": "a", "operator": "eq", "value": 1}, {"field": "b", "operator": "eq", "value": 2}]},
        {"a": 0, "b": 2},
    ) is False


def test_electronic_forms_evaluate_logic_and_validate_submission_payload():
    schema = [
        {"key": "hdr", "label": "Header", "type": "heading"},
        {"key": "name", "label": "Name", "type": "short_text", "required": True, "validation": {"min_length": 2, "max_length": 10, "pattern": r"^[A-Za-z ]+$"}},
        {"key": "email", "label": "Email", "type": "email", "required": True},
        {"key": "score", "label": "Score", "type": "number", "validation": {"min": 1, "max": 5}},
        {"key": "plan", "label": "Plan", "type": "select", "options": ["free", "pro"]},
        {"key": "addons", "label": "Addons", "type": "multi_select", "options": ["sso", "audit"]},
        {"key": "attachment", "label": "Attachment", "type": "file_upload", "required": True},
        {"key": "tax_exempt", "label": "Tax Exempt", "type": "checkbox"},
        {"key": "exemption_note", "label": "Exemption Note", "type": "long_text"},
        {"key": "secret_box", "label": "Secret", "type": "short_text", "required": True},
        {"key": "calc_double", "label": "Double", "type": "calculated", "formula": "score * 2"},
    ]
    rules = [
        {"logic": "all_and", "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}], "action": "show", "target_field": "exemption_note"},
        {"logic": "all_and", "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}], "action": "require", "target_field": "exemption_note"},
        {"logic": "all_and", "conditions": [{"field": "plan", "operator": "eq", "value": "free"}], "action": "hide", "target_field": "secret_box"},
        {"logic": "all_and", "conditions": [{"field": "plan", "operator": "eq", "value": "free"}], "action": "skip_to_page", "target_page": 3},
        {"logic": "all_and", "conditions": [], "action": "calculate", "target_field": "bonus", "formula": "calc_double + 1"},
    ]

    # When tax_exempt=False and plan='free', exemption_note & secret_box are skipped and excluded from denominator
    res = validate_submission_payload(
        schema,
        rules,
        {
            "name": "Alice",
            "email": "alice@example.com",
            "score": 4,
            "plan": "free",
            "addons": ["sso"],
            "tax_exempt": False,
        },
        uploaded_file=SimpleUploadedFile("proof.txt", b"ok"),
    )
    assert res["validation_status"] == "valid"
    assert res["skipped_fields"] == ["exemption_note", "secret_box"]
    assert res["skip_to_page"] == 3
    assert res["computed_values"] == {"calc_double": 8, "bonus": 9}
    # Answerable visible: name, email, score, plan, addons, attachment, tax_exempt = 7 (heading/calculated/skipped excluded)
    assert res["total_visible_fields"] == 7
    assert res["answered_fields_count"] == 6  # tax_exempt=False is unanswered
    assert res["field_completion_pct"] == Decimal("85.71")

    # Invalid payload catches validation errors
    bad = validate_submission_payload(
        schema,
        rules,
        {
            "name": "1",
            "email": "not-email",
            "score": 9,
            "plan": "enterprise",
            "addons": ["bogus"],
            "tax_exempt": True,
        },
    )
    assert bad["validation_status"] == "invalid"
    error_codes = {(e["field"], e["code"]) for e in bad["errors"]}
    assert ("name", "min_length") in error_codes
    assert ("name", "pattern") in error_codes
    assert ("email", "email") in error_codes
    assert ("score", "max") in error_codes
    assert ("plan", "invalid_choice") in error_codes
    assert ("addons", "invalid_choice") in error_codes
    assert ("attachment", "required") in error_codes
    assert ("exemption_note", "required") in error_codes

    # Zero answerable fields -> field_completion_pct is None (NULL != 0)
    empty_res = validate_submission_payload(
        [{"key": "h", "label": "Title", "type": "heading"}, {"key": "c", "label": "Calc", "type": "calculated", "formula": "1+1"}],
        [],
        {},
    )
    assert empty_res["total_visible_fields"] == 0
    assert empty_res["field_completion_pct"] is None


def test_electronic_forms_apply_transform_and_render_template_tokens_no_ssti():
    assert apply_transform("acme", "uppercase") == "ACME"
    assert apply_transform("ACME", "lowercase") == "acme"
    assert apply_transform("hello world", "title") == "Hello World"
    assert apply_transform(date(2027, 1, 5), "date_iso") == "2027-01-05"
    assert apply_transform("1234.5", "currency_2dp") == "1,234.50"
    assert apply_transform("", "default_fallback", "N/A") == "N/A"
    assert apply_transform(True) == "Yes"
    assert apply_transform(False) == "No"
    assert apply_transform(["a", "b"]) == "a, b"

    rendered_html = render_template_tokens(
        "<p>{{name}} | {{ 7*7 }} | {% if 1 %}X{% endif %} | {{missing}}</p>",
        {"name": "<script>alert(1)</script>"},
        output_format="html",
        default_fallback="NONE",
    )
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered_html
    assert "<script>" not in rendered_html
    assert "{{ 7*7 }}" in rendered_html
    assert "{% if 1 %}X{% endif %}" in rendered_html
    assert "NONE" in rendered_html

    rendered_plain = render_template_tokens("{{name}}", {"name": "A & B"}, output_format="plain_text")
    assert rendered_plain == "A & B"


def test_electronic_forms_sanitize_html_fragment_strips_active_content():
    dirty = (
        '<div onclick="alert(1)" onmouseover=evil()>'
        '<script>alert("xss")</script>'
        '<iframe src="https://evil.com"></iframe>'
        '<style>body{display:none}</style>'
        '<link rel="stylesheet" href="https://evil.com/x.css">'
        '<a href="javascript:alert(2)">Bad JS</a>'
        '<img src="data:text/html,boom" onerror="bad()">'
        "<p>Safe Content</p>"
        "</div>"
    )
    cleaned = _sanitize_html_fragment(dirty)
    lowered = cleaned.lower()
    assert "<script" not in lowered
    assert "<iframe" not in lowered
    assert "<style" not in lowered
    assert "<link" not in lowered
    assert "onclick=" not in lowered
    assert "onmouseover=" not in lowered
    assert "onerror=" not in lowered
    assert "javascript:" not in lowered
    assert "data:text/html" not in lowered
    assert "<p>Safe Content</p>" in cleaned


def test_electronic_forms_assemble_document_content_and_conditional_sections(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_submission,
):
    tpl = _electronic_forms_make_template(
        tenant_a,
        admin_user,
        name="Vendor Contract Tpl",
        content='<script>bad()</script><p>Vendor: {{vendor_name}} ({{amount_fmt}})</p>',
    )
    sec_mandatory = TemplateSection.objects.create(
        tenant=tenant_a,
        template=tpl,
        title="General Terms",
        section_type="boilerplate",
        content="<p>Standard terms for {{vendor_name}}</p>",
        order=1,
        is_mandatory=True,
    )
    sec_optional = TemplateSection.objects.create(
        tenant=tenant_a,
        template=tpl,
        title="Tax Exemption Clause",
        section_type="disclaimer",
        content="<p>Exempt</p>",
        order=2,
        is_mandatory=False,
    )
    rule = FormDocumentRule.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="Template Merge Rule",
        output_mode="create_draft",
        output_format="html",
        template=tpl,
        title_pattern="Summary - {{vendor_name}}",
        field_mapping_json={
            "amount_fmt": {"field_key": "estimated_spend", "transform": "currency_2dp"},
        },
        conditional_sections_json=[
            {"section_id": sec_optional.pk, "logic": "all_and", "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}]},
        ],
    )
    preloaded = preload_template_sections(tenant_a, [rule])
    assembled = assemble_document_content(rule, electronic_forms_submission, preloaded_sections=preloaded)
    assert assembled["title"] == "Summary - Northwind Supplies"
    assert "<script>" not in assembled["content"]
    assert "1,000.00" in assembled["content"]
    assert sec_mandatory.title in assembled["included_sections"]
    assert sec_optional.title in assembled["skipped_sections"]

    # JSON snapshot fallback without template
    json_rule = FormDocumentRule.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="JSON Rule",
        output_mode="create_draft",
        output_format="json_snapshot",
    )
    json_assembled = assemble_document_content(json_rule, electronic_forms_submission)
    parsed = json.loads(json_assembled["content"])
    assert parsed["submission_number"] == electronic_forms_submission.number


def test_electronic_forms_run_document_rule_ownerless_c1_guard(
    tenant_a,
    electronic_forms_ownerless_form,
):
    sub = ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_ownerless_form,
        status="submitted",
        response_data_json={"subject": "Anon request"},
        submitter_email="anon@example.com",
    )
    rule = FormDocumentRule.objects.create(
        tenant=tenant_a,
        form=electronic_forms_ownerless_form,
        name="Ownerless Rule",
        output_mode="create_document",
        output_format="html",
    )
    res = run_document_rule(rule, sub, actor=None)
    assert res["ok"] is False
    assert res["skipped"] is True
    assert "owner" in res["reason"].lower()
    assert Document.objects.filter(tenant=tenant_a, title__contains="Ownerless").count() == 0


def test_electronic_forms_run_document_rule_all_modes_and_audit(
    tmp_path,
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_submission,
):
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        # 1. create_draft
        draft_rule = FormDocumentRule.objects.create(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            name="Create Draft Rule",
            output_mode="create_draft",
            output_format="markdown",
            trigger_event="on_submit",
            priority=10,
        )
        r_draft = run_document_rule(draft_rule, electronic_forms_submission, actor=admin_user)
        assert r_draft["ok"] is True and r_draft["draft"] is not None
        assert electronic_forms_submission.generated_draft_id == r_draft["draft"].pk

        # 2. create_document + auto_declare_record + auto_start_approval + auto_start_process + metadata
        ret_sched = _electronic_forms_make_retention_schedule(tenant_a, "EF-RUN-RET")
        proc_def = _electronic_forms_make_process_definition(tenant_a, admin_user, "EF-RUN-PROC")
        meta_schema = _electronic_forms_make_metadata_schema(tenant_a, admin_user, "EF-RUN-META")
        doc_rule = FormDocumentRule.objects.create(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            name="Create Doc Rule",
            output_mode="create_document",
            output_format="html",
            metadata_schema=meta_schema,
            metadata_mapping_json={"vendor": "vendor_name", "email": "contact_email"},
            auto_declare_record=True,
            retention_schedule=ret_sched,
            auto_start_approval=True,
            auto_start_process=True,
            process_definition=proc_def,
            trigger_event="manual",
            priority=20,
        )
        r_doc = run_document_rule(doc_rule, electronic_forms_submission, actor=admin_user)
        assert r_doc["ok"] is True
        doc = r_doc["document"]
        ver = r_doc["version"]
        assert doc is not None and ver is not None
        assert re.match(r"^[0-9a-f]{32}-", ver.file_name), f"Expected UUID filename prefix, got {ver.file_name}"
        assert ver.version_label == "1.0"
        assert r_doc["metadata_created"] == 2
        assert r_doc["record_declaration"] is not None
        assert r_doc["approval_workflow"] is not None
        assert r_doc["process_instance"] is not None
        assert DocumentMetadataValue.objects.filter(tenant=tenant_a, document=doc, version=ver).count() == 2

        # 3. create_version (locked increment 1.0 -> 1.1)
        ver_rule = FormDocumentRule.objects.create(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            name="Append Version Rule",
            output_mode="create_version",
            output_format="plain_text",
            target_document=doc,
            trigger_event="manual",
        )
        r_ver = run_document_rule(ver_rule, electronic_forms_submission, actor=admin_user)
        assert r_ver["ok"] is True
        assert r_ver["version"].version_label == "1.1"
        assert re.match(r"^[0-9a-f]{32}-", r_ver["version"].file_name)

        # 4. populate_metadata_only (updates existing / adds metadata)
        meta_rule = FormDocumentRule.objects.create(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            name="Meta Only Rule",
            output_mode="populate_metadata_only",
            output_format="plain_text",
            target_document=doc,
            metadata_mapping_json={"vendor": "vendor_name", "spend": "estimated_spend"},
            trigger_event="manual",
        )
        r_meta = run_document_rule(meta_rule, electronic_forms_submission, actor=admin_user)
        assert r_meta["ok"] is True and r_meta["metadata_created"] == 2
        assert DocumentMetadataValue.objects.filter(
            tenant=tenant_a, document=doc, version__isnull=True, field_name="spend", value_text="1000.00"
        ).exists()

        # Audit trail rows recorded
        audit_rows = DocumentAuditTrail.objects.filter(tenant=tenant_a, action_type="form_doc_generated")
        assert audit_rows.count() == 4

        # Unmatched condition skipped
        cond_rule = FormDocumentRule.objects.create(
            tenant=tenant_a,
            form=electronic_forms_vendor_form,
            name="Unmatched Rule",
            output_mode="create_draft",
            trigger_event="manual",
            condition_json={"logic": "all_and", "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}]},
        )
        r_skip = run_document_rule(cond_rule, electronic_forms_submission, actor=admin_user)
        assert r_skip["ok"] is True and r_skip["skipped"] is True

        # run_matching_document_rules honors active + trigger_event
        matched_results = run_matching_document_rules(
            electronic_forms_submission,
            "on_submit",
            actor=admin_user,
        )
        assert len(matched_results) == 1
        assert matched_results[0]["ok"] is True


def test_electronic_forms_run_document_rule_mismatch_and_missing_target(
    tenant_a,
    tenant_b,
    admin_user,
    electronic_forms_other_tenant_form,
    electronic_forms_submission,
):
    cross_rule = FormDocumentRule(
        tenant=tenant_b,
        form=electronic_forms_other_tenant_form,
        name="Cross Tenant Rule",
        output_mode="create_draft",
    )
    res_cross = run_document_rule(cross_rule, electronic_forms_submission, actor=admin_user)
    assert res_cross["ok"] is False and res_cross["skipped"] is True

    no_target_ver = FormDocumentRule.objects.create(
        tenant=tenant_a,
        form=electronic_forms_submission.form,
        name="No Target Version",
        output_mode="create_version",
    )
    assert run_document_rule(no_target_ver, electronic_forms_submission, actor=admin_user)["skipped"] is True

    no_target_meta = FormDocumentRule.objects.create(
        tenant=tenant_a,
        form=electronic_forms_submission.form,
        name="No Target Meta",
        output_mode="populate_metadata_only",
    )
    assert run_document_rule(no_target_meta, electronic_forms_submission, actor=admin_user)["skipped"] is True


def test_electronic_forms_is_submission_step_overdue(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
):
    now = timezone.now()
    sub = ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        status="pending_approval",
        submitted_at=now - timedelta(hours=10),
        step_history_json=[{"entered_at": (now - timedelta(hours=25)).isoformat()}],
        response_data_json={},
    )
    # 25h elapsed > 24h SLA
    assert is_submission_step_overdue(sub, electronic_forms_workflow_step, now=now) is True
    # Within SLA at earlier check
    assert is_submission_step_overdue(sub, electronic_forms_workflow_step, now=now - timedelta(hours=5)) is False

    # Non-pending status is never overdue
    sub.status = "approved"
    assert is_submission_step_overdue(sub, electronic_forms_workflow_step, now=now) is False

    # Step without sla_hours is never overdue
    sub.status = "pending_approval"
    electronic_forms_workflow_step.sla_hours = None
    assert is_submission_step_overdue(sub, electronic_forms_workflow_step, now=now) is False


def test_electronic_forms_is_submission_step_overdue_naive_timestamp(
    tenant_a,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
):
    now = timezone.now()
    naive_ts = (datetime.now(dt_timezone.utc).replace(tzinfo=None) - timedelta(hours=30)).isoformat()
    sub = ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        status="pending_approval",
        submitted_at=now - timedelta(hours=10),
        step_history_json=[{"entered_at": naive_ts}],
        response_data_json={},
    )
    assert is_submission_step_overdue(sub, electronic_forms_workflow_step, now=now) is True


def test_electronic_forms_compute_form_analytics_null_semantics_and_date_filter(
    tenant_a,
    electronic_forms_vendor_form,
):
    # Empty state: NULL != 0
    empty = compute_form_analytics(tenant_a, form=electronic_forms_vendor_form)
    assert empty["total_submissions"] == 0
    assert empty["avg_completion_seconds"] is None
    assert empty["median_completion_seconds"] is None
    assert empty["min_completion_seconds"] is None
    assert empty["max_completion_seconds"] is None
    assert empty["avg_field_completion_pct"] is None
    assert empty["conversion_pct"] is None

    electronic_forms_vendor_form.view_count = 20
    electronic_forms_vendor_form.start_count = 10
    electronic_forms_vendor_form.save(update_fields=["view_count", "start_count"])

    ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        submission_channel="web",
        schema_snapshot_json=electronic_forms_vendor_form.field_list,
        status="approved",
        response_data_json={"vendor_name": "Alpha", "contact_email": "a@example.com"},
        computed_values_json={"skipped_fields": ["exemption_note"]},
        completion_seconds=100,
        field_completion_pct=Decimal("80.00"),
    )
    ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        submission_channel="mobile",
        schema_snapshot_json=electronic_forms_vendor_form.field_list,
        status="submitted",
        response_data_json={"vendor_name": "Beta", "contact_email": "b@example.com"},
        computed_values_json={},
        completion_seconds=200,
        field_completion_pct=Decimal("60.00"),
    )
    ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        submission_channel="web",
        schema_snapshot_json=electronic_forms_vendor_form.field_list,
        status="draft",
        response_data_json={"vendor_name": "Gamma"},
        last_field_interacted="contact_email",
        completion_seconds=None,
        field_completion_pct=None,
    )

    stats = compute_form_analytics(tenant_a, form=electronic_forms_vendor_form)
    assert stats["total_submissions"] == 3
    assert stats["submitted_count"] == 2
    assert stats["draft_count"] == 1
    assert stats["completed_count"] == 1
    assert stats["conversion_pct"] == 20.0
    assert stats["conversion_suppressed_by_date"] is False
    assert stats["avg_completion_seconds"] == 150.0
    assert stats["median_completion_seconds"] == 150.0
    assert stats["min_completion_seconds"] == 100
    assert stats["max_completion_seconds"] == 200
    assert stats["avg_field_completion_pct"] == 70.0
    assert stats["dropoff_rows"] == [{"field": "contact_email", "count": 1}]
    assert {r["code"]: r["count"] for r in stats["channel_rows"]} == {"web": 2, "mobile": 1}

    # Branched/skipped exemption_note eligible count excludes the 1 submission that skipped it
    by_key = {r["key"]: r for r in stats["field_completion_rows"]}
    assert by_key["exemption_note"]["eligible"] == 2
    assert "buffer_estimate" not in by_key  # calculated field excluded

    # I14: date-filtered query MUST suppress conversion_pct to None
    today = timezone.localdate()
    filtered = compute_form_analytics(
        tenant_a,
        form=electronic_forms_vendor_form,
        date_from=today,
        date_to=today,
    )
    assert filtered["total_submissions"] == 3
    assert filtered["conversion_pct"] is None
    assert filtered["conversion_suppressed_by_date"] is True
