"""Unit tests for Sub-module 13.15 Electronic Forms & Data Capture forms."""

import json
from datetime import timedelta

import pytest
from django import forms
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.forms._common import MAX_UPLOAD_BYTES
from apps.core.models import (
    ConsentPurpose,
    NotificationChannel,
    NotificationRule,
    NotificationTemplate,
    OrgUnit,
    Party,
)
from apps.documents.forms._common import reject_foreign
from apps.documents.forms.ElectronicForms import (
    ElectronicFormForm,
    ElectronicFormPasscodeForm,
    ElectronicFormSubmissionForm,
    FormDocumentRuleForm,
    FormWorkflowStepForm,
)
from apps.documents.models import (
    Document,
    DocumentFolder,
    DocumentProcessDefinition,
    DocumentTemplate,
    DocumentWebhookTrigger,
    ElectronicForm,
    ElectronicFormSubmission,
    MetadataSchema,
    MobileDevice,
    RetentionSchedule,
)
from apps.documents.services.electronic_forms import HEX_COLOR_RE
from apps.documents.tests.conftest import ELECTRONIC_FORMS_FORM_FIELDS

pytestmark = pytest.mark.django_db


def _electronic_forms_make_form(tenant, owner=None, **kwargs):
    """Create a valid ElectronicForm in the given tenant."""
    defaults = {
        "tenant": tenant,
        "title": "Sample Electronic Form",
        "category": "intake",
        "status": "draft",
        "schema_json": [
            {
                "key": "vendor_name",
                "label": "Vendor Name",
                "type": "short_text",
                "page": 1,
                "order": 10,
                "required": True,
            },
        ],
        "owner": owner,
    }
    defaults.update(kwargs)
    obj = ElectronicForm(**defaults)
    obj.full_clean(exclude=["slug"] if not obj.slug else None)
    obj.save()
    return obj


def _electronic_forms_make_folder(tenant, owner, name="EF Folder"):
    return DocumentFolder.objects.create(tenant=tenant, name=name, owner=owner)


def _electronic_forms_make_metadata_schema(tenant, user, code="EF-META-01", name="EF Metadata Schema"):
    return MetadataSchema.objects.create(
        tenant=tenant,
        name=name,
        code=code,
        target_type="all",
        fields_definition_json=[],
        created_by=user,
    )


def _electronic_forms_make_retention_schedule(tenant, code="EF-RET-01", name="EF Retention Schedule"):
    return RetentionSchedule.objects.create(
        tenant=tenant,
        name=name,
        code=code,
        retention_period_years=7,
        compliance_framework="iso_15489",
        retention_mode="modifiable",
    )


def _electronic_forms_make_process_definition(tenant, owner, code="EF-PROC-01", name="EF Process Definition"):
    return DocumentProcessDefinition.objects.create(
        tenant=tenant,
        name=name,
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


def _electronic_forms_make_consent_purpose(tenant, code="EF-CONSENT", name="Form Processing"):
    return ConsentPurpose.objects.create(
        tenant=tenant,
        name=name,
        code=code,
        lawful_basis="consent",
    )


def _electronic_forms_make_notification_rule(
    tenant, name="EF Notify", event="documents.form_submitted", channel_kind="in_app"
):
    channel, _ = NotificationChannel.objects.get_or_create(
        tenant=tenant,
        kind=channel_kind,
        defaults={"is_enabled": True},
    )
    return NotificationRule.objects.create(
        tenant=tenant,
        name=name,
        event=event,
        channel=channel,
        audience_kind="user",
    )


def _electronic_forms_make_notification_template(tenant, code="EF-NTPL", name="EF Notification Template"):
    return NotificationTemplate.objects.create(
        tenant=tenant,
        code=code,
        name=name,
        channel_kind="email",
        body="Submission received.",
    )


def _electronic_forms_make_org_unit(tenant, name="EF Department"):
    return OrgUnit.objects.create(tenant=tenant, kind="department", name=name)


def _electronic_forms_make_role(tenant, name="EF Approver Role"):
    return Role.objects.create(tenant=tenant, name=name, is_system=False)


def _electronic_forms_make_party(tenant, name="EF Party"):
    return Party.objects.create(tenant=tenant, kind="organization", name=name)


def _electronic_forms_make_template(tenant, owner, name="EF Template"):
    return DocumentTemplate.objects.create(
        tenant=tenant,
        name=name,
        template_type="contract",
        category="vendor",
        content="Hello {{vendor_name}}!",
        owner=owner,
    )


def _electronic_forms_make_doc(tenant, owner, title="EF Doc"):
    return Document.objects.create(
        tenant=tenant,
        title=title,
        document_type="general",
        classification="internal",
        status="draft",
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


def _electronic_forms_valid_form_data(**overrides):
    data = {
        "title": "Supplier Intake Form",
        "slug": "supplier-intake-form",
        "description": "Collect vendor onboarding records.",
        "category": "vendor",
        "schema_json": json.dumps(
            [
                {
                    "key": "vendor_name",
                    "label": "Vendor Name",
                    "type": "short_text",
                    "page": 1,
                    "order": 10,
                    "required": True,
                },
                {
                    "key": "tax_exempt",
                    "label": "Tax Exempt",
                    "type": "checkbox",
                    "page": 1,
                    "order": 20,
                    "required": False,
                },
                {
                    "key": "exemption_note",
                    "label": "Exemption Note",
                    "type": "long_text",
                    "page": 1,
                    "order": 30,
                    "required": False,
                },
            ]
        ),
        "logic_rules_json": json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        "theme_config_json": json.dumps(
            {
                "layout_mode": "single_page",
                "show_progress_bar": True,
                "confirmation_message": "Thank you.",
                "redirect_url": "/documents/",
            }
        ),
        "accent_color": "#2563EB",
        "allow_web_intake": True,
        "allow_mobile_intake": True,
        "kiosk_auto_reset_seconds": 15,
        "kiosk_idle_timeout_seconds": 120,
        "rate_limit_per_hour": 60,
        "default_document_type": "general",
        "default_classification": "internal",
    }
    data.update(overrides)
    return data


def _electronic_forms_valid_submission_data(form_obj, **overrides):
    data = {
        "form": form_obj.pk,
        "submission_channel": "internal_staff",
        "response_data_json": json.dumps({"vendor_name": "Acme Corp"}),
        "offline_client_id": "",
        "submitter_name": "Jane Staff",
        "submitter_email": "jane@acme.example",
        "consent_captured": True,
        "signature_data_ref": "sig-ref-001",
        "notes": "Captured via internal desk.",
    }
    data.update(overrides)
    return data


def _electronic_forms_valid_doc_rule_data(form_obj, **overrides):
    data = {
        "form": form_obj.pk,
        "name": "Generate Vendor Draft",
        "is_active": True,
        "priority": 100,
        "trigger_event": "on_submit",
        "output_mode": "create_draft",
        "output_format": "html",
        "title_pattern": "Vendor - {{vendor_name}}",
        "condition_json": "{}",
        "field_mapping_json": "{}",
        "conditional_sections_json": "[]",
        "metadata_mapping_json": "{}",
        "target_document_type": "general",
        "target_classification": "internal",
        "notes": "",
    }
    data.update(overrides)
    return data


def _electronic_forms_valid_workflow_step_data(form_obj, **overrides):
    data = {
        "form": form_obj.pk,
        "step_order": 10,
        "name": "Manager Review",
        "description": "Initial approval gate.",
        "step_type": "approval",
        "assignment_mode": "form_submitter_manager",
        "condition_json": "{}",
        "on_approve_action": "next_step",
        "on_reject_action": "reject_final",
        "sla_hours": 24,
        "is_required": True,
        "is_active": True,
    }
    data.update(overrides)
    return data


def _electronic_forms_make_form_fk_bundle(tenant, owner, suffix):
    return {
        "default_folder": _electronic_forms_make_folder(tenant, owner, name=f"Folder {suffix}"),
        "metadata_schema": _electronic_forms_make_metadata_schema(
            tenant, owner, code=f"EFM-{suffix}", name=f"Meta {suffix}"
        ),
        "retention_schedule": _electronic_forms_make_retention_schedule(
            tenant, code=f"EFR-{suffix}", name=f"Ret {suffix}"
        ),
        "process_definition": _electronic_forms_make_process_definition(
            tenant, owner, code=f"EFP-{suffix}", name=f"Proc {suffix}"
        ),
        "default_kiosk_device": _electronic_forms_make_mobile_device(tenant, owner, name=f"Device {suffix}"),
        "consent_purpose": _electronic_forms_make_consent_purpose(
            tenant, code=f"EFC-{suffix}", name=f"Consent {suffix}"
        ),
        "notification_rule": _electronic_forms_make_notification_rule(
            tenant, name=f"Notify {suffix}", event=f"documents.event_{suffix.lower()}"
        ),
        "department": _electronic_forms_make_org_unit(tenant, name=f"Dept {suffix}"),
    }


def _electronic_forms_make_rule_fk_bundle(tenant, owner, suffix):
    return {
        "form": _electronic_forms_make_form(tenant, owner=owner, title=f"Rule Form {suffix}", slug=f"rule-form-{suffix.lower()}"),
        "template": _electronic_forms_make_template(tenant, owner, name=f"Tpl {suffix}"),
        "target_folder": _electronic_forms_make_folder(tenant, owner, name=f"Rule Folder {suffix}"),
        "target_document": _electronic_forms_make_doc(tenant, owner, title=f"Rule Doc {suffix}"),
        "metadata_schema": _electronic_forms_make_metadata_schema(
            tenant, owner, code=f"EFRM-{suffix}", name=f"Rule Meta {suffix}"
        ),
        "retention_schedule": _electronic_forms_make_retention_schedule(
            tenant, code=f"EFRR-{suffix}", name=f"Rule Ret {suffix}"
        ),
        "process_definition": _electronic_forms_make_process_definition(
            tenant, owner, code=f"EFRP-{suffix}", name=f"Rule Proc {suffix}"
        ),
        "webhook_trigger": _electronic_forms_make_webhook_trigger(tenant, owner, name=f"Webhook {suffix}"),
    }


def _electronic_forms_make_step_fk_bundle(tenant, user, suffix):
    return {
        "form": _electronic_forms_make_form(tenant, owner=user, title=f"Step Form {suffix}", slug=f"step-form-{suffix.lower()}"),
        "assignee_user": user,
        "assignee_role": _electronic_forms_make_role(tenant, name=f"Assignee Role {suffix}"),
        "assignee_org_unit": _electronic_forms_make_org_unit(tenant, name=f"Step Dept {suffix}"),
        "escalation_user": user,
        "escalation_role": _electronic_forms_make_role(tenant, name=f"Esc Role {suffix}"),
        "notification_template": _electronic_forms_make_notification_template(
            tenant, code=f"EFST-{suffix}", name=f"Notif Tpl {suffix}"
        ),
        "notification_rule": _electronic_forms_make_notification_rule(
            tenant, name=f"Step Notify {suffix}", event=f"documents.step_{suffix.lower()}"
        ),
    }


# ---------------------------------------------------------------------------
# 1. Exact Field Contract & Excluded-Field Guards (L20 / L22 / L25 / L28)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "form_name,form_cls",
    [
        ("ElectronicFormForm", ElectronicFormForm),
        ("ElectronicFormPasscodeForm", ElectronicFormPasscodeForm),
        ("FormWorkflowStepForm", FormWorkflowStepForm),
        ("FormDocumentRuleForm", FormDocumentRuleForm),
        ("ElectronicFormSubmissionForm", ElectronicFormSubmissionForm),
    ],
)
def test_electronic_forms_form_fields_exact_contract(tenant_a, form_name, form_cls):
    form = form_cls(tenant=tenant_a) if issubclass(form_cls, forms.ModelForm) else form_cls()
    assert tuple(form.fields.keys()) == ELECTRONIC_FORMS_FORM_FIELDS[form_name]
    if issubclass(form_cls, forms.ModelForm):
        assert tuple(form_cls.Meta.fields) == ELECTRONIC_FORMS_FORM_FIELDS[form_name]


def test_electronic_forms_excluded_sensitive_and_system_fields(tenant_a):
    ef_form = ElectronicFormForm(tenant=tenant_a)
    for forbidden in (
        "tenant",
        "number",
        "owner",
        "status",
        "version_number",
        "published_at",
        "public_token",
        "passcode_hash",
        "require_passcode",
        "view_count",
        "start_count",
        "submission_count",
        "created_at",
        "updated_at",
    ):
        assert forbidden not in ef_form.fields

    pass_form = ElectronicFormPasscodeForm()
    for forbidden in ("passcode_hash", "require_passcode", "public_token", "tenant", "status"):
        assert forbidden not in pass_form.fields

    sub_form = ElectronicFormSubmissionForm(tenant=tenant_a)
    for forbidden in (
        "tenant",
        "number",
        "form_version_snapshot",
        "schema_snapshot_json",
        "status",
        "computed_values_json",
        "validation_status",
        "validation_errors_json",
        "step_history_json",
        "current_step_order",
        "started_at",
        "submitted_at",
        "completed_at",
        "completion_seconds",
        "total_visible_fields",
        "answered_fields_count",
        "field_completion_pct",
        "last_field_interacted",
        "resume_token_hash",
        "submitter_user",
        "ip_address",
        "user_agent",
        "consent_timestamp",
        "consent_record",
        "submission_hash",
        "generated_draft",
        "generated_document",
        "generated_version",
        "approval_workflow",
        "process_instance",
        "record_declaration",
        "created_at",
        "updated_at",
    ):
        assert forbidden not in sub_form.fields

    for cls in (FormDocumentRuleForm, FormWorkflowStepForm):
        inst = cls(tenant=tenant_a)
        for forbidden in ("tenant", "number", "owner", "created_at", "updated_at"):
            assert forbidden not in inst.fields


def test_electronic_forms_mass_assignment_ignored(tenant_a, tenant_b, admin_user, admin_b):
    data = _electronic_forms_valid_form_data(
        tenant=tenant_b.pk,
        number="DFRM-9999",
        owner=admin_b.pk,
        status="published",
        version_number=99,
        public_token="forced-token",
        passcode_hash="forced-hash",
        require_passcode=True,
        view_count=500,
        start_count=400,
        submission_count=300,
    )
    form = ElectronicFormForm(data=data, tenant=tenant_a)
    assert form.is_valid(), form.errors
    obj = form.save()
    assert obj.tenant_id == tenant_a.pk
    assert obj.number != "DFRM-9999"
    assert obj.owner_id is None
    assert obj.status == "draft"
    assert obj.version_number == 1
    assert obj.public_token != "forced-token"
    assert obj.passcode_hash == ""
    assert obj.require_passcode is False
    assert obj.view_count == 0
    assert obj.start_count == 0
    assert obj.submission_count == 0


# ---------------------------------------------------------------------------
# 2. ElectronicFormForm
# ---------------------------------------------------------------------------


def test_electronic_forms_form_valid_create_and_edit(tenant_a, admin_user):
    now = timezone.now().replace(second=0, microsecond=0)
    opens = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    closes = (now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M")
    bundle = _electronic_forms_make_form_fk_bundle(tenant_a, admin_user, "A1")
    data = _electronic_forms_valid_form_data(
        slug="  Vendor-Intake-Upper  ",
        opens_at=opens,
        closes_at=closes,
        schema_json=json.dumps(
            {
                "version": 1,
                "fields": [
                    {"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10},
                    {"key": "tax_exempt", "label": "Tax Exempt", "type": "checkbox", "page": 1, "order": 20},
                    {"key": "exemption_note", "label": "Note", "type": "long_text", "page": 1, "order": 30},
                ],
            }
        ),
        default_folder=bundle["default_folder"].pk,
        metadata_schema=bundle["metadata_schema"].pk,
        retention_schedule=bundle["retention_schedule"].pk,
        process_definition=bundle["process_definition"].pk,
        default_kiosk_device=bundle["default_kiosk_device"].pk,
        consent_purpose=bundle["consent_purpose"].pk,
        notification_rule=bundle["notification_rule"].pk,
        department=bundle["department"].pk,
    )
    form = ElectronicFormForm(data=data, tenant=tenant_a)
    assert form.is_valid(), form.errors
    created = form.save()
    assert created.slug == "vendor-intake-upper"
    assert isinstance(created.schema_json, dict)
    assert created.schema_json["version"] == 1
    assert [f["key"] for f in created.schema_json["fields"]] == ["vendor_name", "tax_exempt", "exemption_note"]
    assert created.default_folder_id == bundle["default_folder"].pk
    assert created.department_id == bundle["department"].pk

    edit_data = _electronic_forms_valid_form_data(
        title="Supplier Intake Form v2",
        slug="vendor-intake-upper",
        accent_color="#0f0",
    )
    edit_form = ElectronicFormForm(data=edit_data, instance=created, tenant=tenant_a)
    assert edit_form.is_valid(), edit_form.errors
    updated = edit_form.save()
    assert updated.pk == created.pk
    assert updated.title == "Supplier Intake Form v2"
    assert updated.accent_color == "#0f0"


def test_electronic_forms_form_duplicate_slug_per_tenant(tenant_a, tenant_b, admin_user, admin_b):
    existing = _electronic_forms_make_form(tenant_a, owner=admin_user, title="First", slug="shared-slug")

    dup_form = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(title="Second", slug="Shared-Slug"),
        tenant=tenant_a,
    )
    assert not dup_form.is_valid()
    assert "slug" in dup_form.errors

    # Editing the existing record with its own slug stays valid.
    self_edit = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(title="First Renamed", slug="shared-slug"),
        instance=existing,
        tenant=tenant_a,
    )
    assert self_edit.is_valid(), self_edit.errors

    # Same slug in another tenant is allowed.
    other_tenant_form = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(title="Globex Copy", slug="shared-slug"),
        tenant=tenant_b,
    )
    assert other_tenant_form.is_valid(), other_tenant_form.errors


@pytest.mark.parametrize("good_color", ["#fff", "#FFF", "#2563EB", "#a1b2c3", "#000"])
def test_electronic_forms_form_accent_color_valid(tenant_a, good_color):
    form = ElectronicFormForm(data=_electronic_forms_valid_form_data(accent_color=good_color), tenant=tenant_a)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["accent_color"] == good_color


@pytest.mark.parametrize(
    "bad_color",
    ["red", "#12", "#1234", "#12345", "#1234567", "#GGGGGG", "2563EB", "#fff\n!"],
)
def test_electronic_forms_form_accent_color_invalid(tenant_a, bad_color):
    form = ElectronicFormForm(data=_electronic_forms_valid_form_data(accent_color=bad_color), tenant=tenant_a)
    assert not form.is_valid()
    assert "accent_color" in form.errors


def test_electronic_forms_form_accent_color_trailing_newline_guard(tenant_a):
    # HEX_COLOR_RE uses \Z so raw trailing newline fails regex and model full_clean().
    assert HEX_COLOR_RE.match("#fff\n") is None
    assert HEX_COLOR_RE.match("#2563EB\n") is None
    # ElectronicFormForm uses CharField(strip=True) + .strip(), so newline never persists.
    form = ElectronicFormForm(data=_electronic_forms_valid_form_data(accent_color="#fff\n"), tenant=tenant_a)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["accent_color"] == "#fff"
    assert "\n" not in form.cleaned_data["accent_color"]


def test_electronic_forms_form_window_validation(tenant_a):
    now = timezone.now().replace(second=0, microsecond=0)
    opens = now + timedelta(days=3)
    closes_before = now + timedelta(days=1)
    bad = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(
            opens_at=opens.strftime("%Y-%m-%dT%H:%M"),
            closes_at=closes_before.strftime("%Y-%m-%dT%H:%M"),
        ),
        tenant=tenant_a,
    )
    assert not bad.is_valid()
    assert "closes_at" in bad.errors

    equal_ok = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(
            opens_at=opens.strftime("%Y-%m-%dT%H:%M"),
            closes_at=opens.strftime("%Y-%m-%dT%H:%M"),
        ),
        tenant=tenant_a,
    )
    assert equal_ok.is_valid(), equal_ok.errors


@pytest.mark.parametrize(
    "bad_schema",
    [
        "{not valid json",
        "42",
        '"just-a-string"',
        "true",
        json.dumps({"no_fields_key": []}),
        json.dumps({"fields": "not-a-list"}),
        json.dumps([{"key": "1bad", "label": "Bad Key", "type": "short_text"}]),
        json.dumps([{"key": "dup", "label": "One", "type": "short_text"}, {"key": "dup", "label": "Two", "type": "short_text"}]),
        json.dumps([{"key": "missing_lbl", "label": "", "type": "short_text"}]),
        json.dumps([{"key": "bad_type", "label": "Bad Type", "type": "nonexistent_widget"}]),
        json.dumps([{"key": "big_formula", "label": "Calc", "type": "calculated", "formula": "1+" * 140}]),
    ],
)
def test_electronic_forms_form_schema_json_validation(tenant_a, bad_schema):
    form = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(schema_json=bad_schema, logic_rules_json="[]"),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "schema_json" in form.errors


@pytest.mark.parametrize(
    "bad_logic",
    [
        "{bad json",
        "{}",
        "123",
        '"text"',
        json.dumps([{"logic": "all_and", "conditions": [], "action": "show", "target_field": "nonexistent_field"}]),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "unknown_source", "operator": "eq", "value": "x"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "tax_exempt", "operator": "eval_op", "value": "x"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "(a+)+"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "(a|aa)+"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "a{1,5}"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "(?=abc)"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": r"(a)\1"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "a" * 201}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps(
            [
                {
                    "logic": "all_and",
                    "conditions": [{"field": "vendor_name", "operator": "regex_match", "value": "[unclosed"}],
                    "action": "show",
                    "target_field": "exemption_note",
                }
            ]
        ),
        json.dumps([{"logic": "all_and", "conditions": [], "action": "skip_to_page", "target_page": 0}]),
        json.dumps([{"logic": "all_and", "conditions": [], "action": "calculate", "target_field": "exemption_note"}]),
    ],
)
def test_electronic_forms_form_logic_rules_json_validation(tenant_a, bad_logic):
    form = ElectronicFormForm(data=_electronic_forms_valid_form_data(logic_rules_json=bad_logic), tenant=tenant_a)
    assert not form.is_valid()
    assert "logic_rules_json" in form.errors


@pytest.mark.parametrize(
    "bad_theme",
    [
        "{bad json",
        "[]",
        "123",
        '"text"',
        json.dumps({"layout_mode": "infinite_canvas"}),
        json.dumps({"redirect_url": "javascript:alert(1)"}),
        json.dumps({"redirect_url": "data:text/html,<script>alert(1)</script>"}),
        json.dumps({"redirect_url": "vbscript:msgbox(1)"}),
        json.dumps({"redirect_url": "//evil.example/phish"}),
        json.dumps({"redirect_url": "/safe\\evil"}),
        json.dumps({"redirect_url": "ftp://example.com/file"}),
        json.dumps({"redirect_url": "https://example.com/ok\r\nHeader: x"}),
    ],
)
def test_electronic_forms_form_theme_config_json_validation(tenant_a, bad_theme):
    form = ElectronicFormForm(data=_electronic_forms_valid_form_data(theme_config_json=bad_theme), tenant=tenant_a)
    assert not form.is_valid()
    assert "theme_config_json" in form.errors


@pytest.mark.parametrize(
    "good_redirect",
    ["", "/documents/", "/thanks?ok=1", "https://example.com/done", "http://example.com/ok"],
)
def test_electronic_forms_form_theme_config_safe_redirect_allowed(tenant_a, good_redirect):
    form = ElectronicFormForm(
        data=_electronic_forms_valid_form_data(
            theme_config_json=json.dumps({"layout_mode": "multi_step_wizard", "redirect_url": good_redirect})
        ),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors


def test_electronic_forms_form_fk_querysets_and_foreign_rejection(tenant_a, tenant_b, admin_user, admin_b):
    bundle_a = _electronic_forms_make_form_fk_bundle(tenant_a, admin_user, "A2")
    bundle_b = _electronic_forms_make_form_fk_bundle(tenant_b, admin_b, "B2")

    unbound = ElectronicFormForm(tenant=tenant_a)
    for fname in ElectronicFormForm.FK_FIELDS:
        qs = unbound.fields[fname].queryset
        assert bundle_a[fname] in qs
        assert bundle_b[fname] not in qs

    none_tenant = ElectronicFormForm(tenant=None)
    for fname in ElectronicFormForm.FK_FIELDS:
        assert none_tenant.fields[fname].queryset.count() == 0

    for fname in ElectronicFormForm.FK_FIELDS:
        # Posted foreign PK fails validation.
        posted = ElectronicFormForm(
            data=_electronic_forms_valid_form_data(slug=f"foreign-{fname}", **{fname: bundle_b[fname].pk}),
            tenant=tenant_a,
        )
        assert not posted.is_valid(), fname
        assert fname in posted.errors

        # Direct reject_foreign check guards against cleaned_data injection (L49).
        injected = ElectronicFormForm(tenant=tenant_a)
        injected._errors = {}
        injected.cleaned_data = {fname: bundle_b[fname]}
        reject_foreign(injected, injected.cleaned_data, ElectronicFormForm.FK_FIELDS)
        assert fname in injected.errors
        assert "That record belongs to another workspace." in injected.errors[fname]


# ---------------------------------------------------------------------------
# 3. ElectronicFormPasscodeForm
# ---------------------------------------------------------------------------


def test_electronic_forms_passcode_form_widgets_and_validation():
    unbound = ElectronicFormPasscodeForm()
    for fname in ("passcode", "confirm_passcode"):
        widget = unbound.fields[fname].widget
        assert isinstance(widget, forms.PasswordInput)
        assert widget.render_value is False
        assert widget.attrs.get("autocomplete") == "new-password"

    # Empty without clear_passcode rejected.
    empty = ElectronicFormPasscodeForm(data={"passcode": "", "confirm_passcode": "", "clear_passcode": False})
    assert not empty.is_valid()
    assert "passcode" in empty.errors

    # min_length=8 enforced.
    too_short = ElectronicFormPasscodeForm(data={"passcode": "1234567", "confirm_passcode": "1234567"})
    assert not too_short.is_valid()
    assert "passcode" in too_short.errors

    # max_length=64 enforced.
    too_long = ElectronicFormPasscodeForm(data={"passcode": "x" * 65, "confirm_passcode": "x" * 65})
    assert not too_long.is_valid()
    assert "passcode" in too_long.errors

    # Mismatch rejected.
    mismatch = ElectronicFormPasscodeForm(data={"passcode": "ValidPass1", "confirm_passcode": "ValidPass2"})
    assert not mismatch.is_valid()
    assert "confirm_passcode" in mismatch.errors

    # Valid 8-char and 64-char passcodes accepted.
    ok_min = ElectronicFormPasscodeForm(data={"passcode": "Pass1234", "confirm_passcode": "Pass1234"})
    assert ok_min.is_valid(), ok_min.errors
    ok_max = ElectronicFormPasscodeForm(data={"passcode": "p" * 64, "confirm_passcode": "p" * 64})
    assert ok_max.is_valid(), ok_max.errors

    # clear_passcode=True allowed with empty fields.
    clear = ElectronicFormPasscodeForm(data={"passcode": "", "confirm_passcode": "", "clear_passcode": True})
    assert clear.is_valid(), clear.errors


# ---------------------------------------------------------------------------
# 4. ElectronicFormSubmissionForm
# ---------------------------------------------------------------------------


def test_electronic_forms_submission_form_create_and_edit_disables_form_fk(tenant_a, admin_user):
    form_a1 = _electronic_forms_make_form(tenant_a, owner=admin_user, title="Form One", slug="form-one")
    form_a2 = _electronic_forms_make_form(tenant_a, owner=admin_user, title="Form Two", slug="form-two")
    party_a = _electronic_forms_make_party(tenant_a, name="Northwind")
    device_a = _electronic_forms_make_mobile_device(tenant_a, admin_user, name="Lobby Pad")

    create_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(
            form_a1,
            submitter_party=party_a.pk,
            kiosk_device=device_a.pk,
            offline_client_id="client-001",
        ),
        tenant=tenant_a,
    )
    assert create_form.fields["form"].disabled is False
    assert create_form.is_valid(), create_form.errors
    sub = create_form.save()
    assert sub.tenant_id == tenant_a.pk
    assert sub.form_id == form_a1.pk
    assert sub.response_data_json == {"vendor_name": "Acme Corp"}

    # On edit (instance.pk set), form FK must be disabled (C4) and cannot be swapped via POST.
    edit_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(
            form_a2,
            notes="Updated notes",
            offline_client_id="client-001",
        ),
        instance=sub,
        tenant=tenant_a,
    )
    assert edit_form.fields["form"].disabled is True
    assert edit_form.is_valid(), edit_form.errors
    updated = edit_form.save()
    assert updated.form_id == form_a1.pk
    assert updated.notes == "Updated notes"


@pytest.mark.parametrize("bad_payload", ["[]", "123", '"text"', "true", "{bad json"])
def test_electronic_forms_submission_form_response_data_must_be_dict(tenant_a, admin_user, bad_payload):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="sub-json-form")
    sub_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a, response_data_json=bad_payload),
        tenant=tenant_a,
    )
    assert not sub_form.is_valid()
    assert "response_data_json" in sub_form.errors


def test_electronic_forms_submission_form_response_data_blank_defaults_to_dict(tenant_a, admin_user):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="sub-blank-json")
    sub_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a, response_data_json=""),
        tenant=tenant_a,
    )
    assert sub_form.is_valid(), sub_form.errors
    assert sub_form.cleaned_data["response_data_json"] == {}


def test_electronic_forms_submission_form_offline_client_id_uniqueness(tenant_a, tenant_b, admin_user, admin_b):
    form_a1 = _electronic_forms_make_form(tenant_a, owner=admin_user, title="A1", slug="idem-a1")
    form_a2 = _electronic_forms_make_form(tenant_a, owner=admin_user, title="A2", slug="idem-a2")
    form_b1 = _electronic_forms_make_form(tenant_b, owner=admin_b, title="B1", slug="idem-b1")

    existing = ElectronicFormSubmission.objects.create(
        tenant=tenant_a,
        form=form_a1,
        response_data_json={"vendor_name": "One"},
        offline_client_id="idem-key-1",
    )

    # Duplicate within same (tenant, form) rejected (including surrounding whitespace).
    dup = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a1, offline_client_id="  idem-key-1  "),
        tenant=tenant_a,
    )
    assert not dup.is_valid()
    assert "offline_client_id" in dup.errors

    # Editing self with same offline_client_id allowed.
    self_edit = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a1, offline_client_id="idem-key-1"),
        instance=existing,
        tenant=tenant_a,
    )
    assert self_edit.is_valid(), self_edit.errors

    # Same offline_client_id on a different form in the same tenant allowed.
    other_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a2, offline_client_id="idem-key-1"),
        tenant=tenant_a,
    )
    assert other_form.is_valid(), other_form.errors

    # Same offline_client_id in another tenant allowed.
    other_tenant = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_b1, offline_client_id="idem-key-1"),
        tenant=tenant_b,
    )
    assert other_tenant.is_valid(), other_tenant.errors

    # Multiple blank offline_client_id submissions allowed.
    ElectronicFormSubmission.objects.create(tenant=tenant_a, form=form_a1, response_data_json={}, offline_client_id="")
    blank_ok = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a1, offline_client_id=""),
        tenant=tenant_a,
    )
    assert blank_ok.is_valid(), blank_ok.errors


@pytest.mark.parametrize("bad_name", ["payload.exe", "vector.svg", "page.html", "shell.php", "run.js"])
def test_electronic_forms_submission_form_rejects_disallowed_attachment_ext(tenant_a, admin_user, bad_name):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug=f"ext-{bad_name.replace('.', '-')}")
    upload = SimpleUploadedFile(bad_name, b"binary-content", content_type="application/octet-stream")
    sub_form = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a),
        files={"uploaded_attachment": upload},
        tenant=tenant_a,
    )
    assert not sub_form.is_valid()
    assert "uploaded_attachment" in sub_form.errors


def test_electronic_forms_submission_form_rejects_oversized_and_accepts_safe_files(tenant_a, admin_user):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="upload-size-form")

    oversized = SimpleUploadedFile("big.pdf", b"%PDF-1.4", content_type="application/pdf")
    oversized.size = MAX_UPLOAD_BYTES + 1
    bad_size = ElectronicFormSubmissionForm(
        data=_electronic_forms_valid_submission_data(form_a),
        files={"uploaded_attachment": oversized},
        tenant=tenant_a,
    )
    assert not bad_size.is_valid()
    assert "uploaded_attachment" in bad_size.errors

    for fname, content, ctype in (
        ("receipt.pdf", b"%PDF-1.4 valid", "application/pdf"),
        ("notes.txt", b"plain text attachment", "text/plain"),
    ):
        good = SimpleUploadedFile(fname, content, content_type=ctype)
        ok_form = ElectronicFormSubmissionForm(
            data=_electronic_forms_valid_submission_data(form_a),
            files={"uploaded_attachment": good},
            tenant=tenant_a,
        )
        assert ok_form.is_valid(), ok_form.errors


def test_electronic_forms_submission_form_fk_querysets_and_foreign_rejection(tenant_a, tenant_b, admin_user, admin_b):
    bundle_a = {
        "form": _electronic_forms_make_form(tenant_a, owner=admin_user, title="Sub A", slug="sub-fk-a"),
        "submitter_party": _electronic_forms_make_party(tenant_a, name="Party A"),
        "kiosk_device": _electronic_forms_make_mobile_device(tenant_a, admin_user, name="Kiosk A"),
    }
    bundle_b = {
        "form": _electronic_forms_make_form(tenant_b, owner=admin_b, title="Sub B", slug="sub-fk-b"),
        "submitter_party": _electronic_forms_make_party(tenant_b, name="Party B"),
        "kiosk_device": _electronic_forms_make_mobile_device(tenant_b, admin_b, name="Kiosk B"),
    }

    unbound = ElectronicFormSubmissionForm(tenant=tenant_a)
    for fname in ElectronicFormSubmissionForm.FK_FIELDS:
        qs = unbound.fields[fname].queryset
        assert bundle_a[fname] in qs
        assert bundle_b[fname] not in qs

    for fname in ElectronicFormSubmissionForm.FK_FIELDS:
        data = _electronic_forms_valid_submission_data(bundle_a["form"], **{fname: bundle_b[fname].pk})
        posted = ElectronicFormSubmissionForm(data=data, tenant=tenant_a)
        assert not posted.is_valid(), fname
        assert fname in posted.errors

        injected = ElectronicFormSubmissionForm(tenant=tenant_a)
        injected._errors = {}
        injected.cleaned_data = {fname: bundle_b[fname]}
        reject_foreign(injected, injected.cleaned_data, ElectronicFormSubmissionForm.FK_FIELDS)
        assert fname in injected.errors
        assert "That record belongs to another workspace." in injected.errors[fname]


# ---------------------------------------------------------------------------
# 5. FormDocumentRuleForm
# ---------------------------------------------------------------------------


def test_electronic_forms_doc_rule_form_valid_create_and_edit(tenant_a, admin_user):
    bundle = _electronic_forms_make_rule_fk_bundle(tenant_a, admin_user, "RA1")
    data = _electronic_forms_valid_doc_rule_data(
        bundle["form"],
        template=bundle["template"].pk,
        target_folder=bundle["target_folder"].pk,
        target_document=bundle["target_document"].pk,
        metadata_schema=bundle["metadata_schema"].pk,
        condition_json=json.dumps({"logic": "all_and", "conditions": []}),
        field_mapping_json=json.dumps({"vendor": {"field": "vendor_name", "transform": "uppercase"}}),
        conditional_sections_json=json.dumps([{"section_id": 1, "conditions": []}]),
        metadata_mapping_json=json.dumps({"vendor_name": "vendor_name"}),
        auto_declare_record=True,
        retention_schedule=bundle["retention_schedule"].pk,
        auto_start_process=True,
        process_definition=bundle["process_definition"].pk,
        webhook_trigger=bundle["webhook_trigger"].pk,
    )
    form = FormDocumentRuleForm(data=data, tenant=tenant_a)
    assert form.is_valid(), form.errors
    created = form.save()
    assert created.tenant_id == tenant_a.pk
    assert created.conditional_sections_json == [{"section_id": 1, "conditions": []}]

    edit_form = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(bundle["form"], name="Updated Rule", priority=50),
        instance=created,
        tenant=tenant_a,
    )
    assert edit_form.is_valid(), edit_form.errors
    updated = edit_form.save()
    assert updated.pk == created.pk
    assert updated.name == "Updated Rule"
    assert updated.priority == 50


@pytest.mark.parametrize("field_name", ["condition_json", "field_mapping_json", "metadata_mapping_json"])
@pytest.mark.parametrize("bad_value", ["[]", "123", '"hello"', "true", "{bad json"])
def test_electronic_forms_doc_rule_form_dict_json_fields_strict(tenant_a, admin_user, field_name, bad_value):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="rule-dict-check")
    rule_form = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(form_a, **{field_name: bad_value}),
        tenant=tenant_a,
    )
    assert not rule_form.is_valid()
    assert field_name in rule_form.errors


@pytest.mark.parametrize("bad_value", ["{}", "123", '"hello"', "true", "[bad json"])
def test_electronic_forms_doc_rule_form_conditional_sections_list_strict(tenant_a, admin_user, bad_value):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="rule-list-check")
    rule_form = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(form_a, conditional_sections_json=bad_value),
        tenant=tenant_a,
    )
    assert not rule_form.is_valid()
    assert "conditional_sections_json" in rule_form.errors


def test_electronic_forms_doc_rule_form_direct_clean_json_non_string_types(tenant_a):
    rule_form = FormDocumentRuleForm(tenant=tenant_a)
    for fname in ("condition_json", "field_mapping_json", "metadata_mapping_json"):
        rule_form.cleaned_data = {fname: ["not-a-dict"]}
        with pytest.raises(forms.ValidationError, match="object"):
            getattr(rule_form, f"clean_{fname}")()
    rule_form.cleaned_data = {"conditional_sections_json": {"not": "a-list"}}
    with pytest.raises(forms.ValidationError, match="array"):
        rule_form.clean_conditional_sections_json()


def test_electronic_forms_doc_rule_form_conditional_required_fks(tenant_a, admin_user):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="rule-req-fk")
    retention = _electronic_forms_make_retention_schedule(tenant_a, code="RET-REQ")
    proc_def = _electronic_forms_make_process_definition(tenant_a, admin_user, code="PROC-REQ")

    missing_ret = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(form_a, auto_declare_record=True),
        tenant=tenant_a,
    )
    assert not missing_ret.is_valid()
    assert "retention_schedule" in missing_ret.errors

    missing_proc = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(form_a, auto_start_process=True),
        tenant=tenant_a,
    )
    assert not missing_proc.is_valid()
    assert "process_definition" in missing_proc.errors

    both_ok = FormDocumentRuleForm(
        data=_electronic_forms_valid_doc_rule_data(
            form_a,
            auto_declare_record=True,
            retention_schedule=retention.pk,
            auto_start_process=True,
            process_definition=proc_def.pk,
        ),
        tenant=tenant_a,
    )
    assert both_ok.is_valid(), both_ok.errors


def test_electronic_forms_doc_rule_form_fk_querysets_and_foreign_rejection(tenant_a, tenant_b, admin_user, admin_b):
    bundle_a = _electronic_forms_make_rule_fk_bundle(tenant_a, admin_user, "RA2")
    bundle_b = _electronic_forms_make_rule_fk_bundle(tenant_b, admin_b, "RB2")

    unbound = FormDocumentRuleForm(tenant=tenant_a)
    for fname in FormDocumentRuleForm.FK_FIELDS:
        qs = unbound.fields[fname].queryset
        assert bundle_a[fname] in qs
        assert bundle_b[fname] not in qs

    for fname in FormDocumentRuleForm.FK_FIELDS:
        data = _electronic_forms_valid_doc_rule_data(bundle_a["form"], **{fname: bundle_b[fname].pk})
        posted = FormDocumentRuleForm(data=data, tenant=tenant_a)
        assert not posted.is_valid(), fname
        assert fname in posted.errors

        injected = FormDocumentRuleForm(tenant=tenant_a)
        injected._errors = {}
        injected.cleaned_data = {fname: bundle_b[fname]}
        reject_foreign(injected, injected.cleaned_data, FormDocumentRuleForm.FK_FIELDS)
        assert fname in injected.errors
        assert "That record belongs to another workspace." in injected.errors[fname]


# ---------------------------------------------------------------------------
# 6. FormWorkflowStepForm
# ---------------------------------------------------------------------------


def test_electronic_forms_workflow_step_form_valid_create_and_edit(tenant_a, admin_user):
    bundle = _electronic_forms_make_step_fk_bundle(tenant_a, admin_user, "SA1")
    data = _electronic_forms_valid_workflow_step_data(
        bundle["form"],
        assignment_mode="specific_user",
        assignee_user=bundle["assignee_user"].pk,
        escalation_user=bundle["escalation_user"].pk,
        escalation_role=bundle["escalation_role"].pk,
        notification_template=bundle["notification_template"].pk,
        notification_rule=bundle["notification_rule"].pk,
        on_approve_action="jump_to_step",
        on_approve_target_step=30,
        on_reject_action="return_to_step",
        on_reject_target_step=10,
    )
    form = FormWorkflowStepForm(data=data, tenant=tenant_a)
    assert form.is_valid(), form.errors
    created = form.save()
    assert created.tenant_id == tenant_a.pk
    assert created.assignee_user_id == admin_user.pk

    edit_form = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(bundle["form"], name="Updated Gate", step_order=20),
        instance=created,
        tenant=tenant_a,
    )
    assert edit_form.is_valid(), edit_form.errors
    updated = edit_form.save()
    assert updated.pk == created.pk
    assert updated.name == "Updated Gate"
    assert updated.step_order == 20


@pytest.mark.parametrize("bad_value", ["[]", "123", '"hello"', "true", "{bad json"])
def test_electronic_forms_workflow_step_form_condition_json_strict(tenant_a, admin_user, bad_value):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="step-cond-json")
    step_form = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(form_a, condition_json=bad_value),
        tenant=tenant_a,
    )
    assert not step_form.is_valid()
    assert "condition_json" in step_form.errors


def test_electronic_forms_workflow_step_form_direct_clean_condition_non_string(tenant_a):
    step_form = FormWorkflowStepForm(tenant=tenant_a)
    step_form.cleaned_data = {"condition_json": ["not-a-dict"]}
    with pytest.raises(forms.ValidationError, match="object"):
        step_form.clean_condition_json()


@pytest.mark.parametrize(
    "mode,required_field",
    [
        ("specific_user", "assignee_user"),
        ("role_pool", "assignee_role"),
        ("org_unit", "assignee_org_unit"),
        ("field_email_value", "assignee_field_key"),
    ],
)
def test_electronic_forms_workflow_step_form_assignment_mode_guards(tenant_a, admin_user, mode, required_field):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug=f"step-mode-{mode}")
    missing = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(form_a, assignment_mode=mode, assignee_field_key="   "),
        tenant=tenant_a,
    )
    assert not missing.is_valid()
    assert required_field in missing.errors

    kwargs = {"assignment_mode": mode}
    if mode == "specific_user":
        kwargs["assignee_user"] = admin_user.pk
    elif mode == "role_pool":
        kwargs["assignee_role"] = _electronic_forms_make_role(tenant_a, name=f"Role {mode}").pk
    elif mode == "org_unit":
        kwargs["assignee_org_unit"] = _electronic_forms_make_org_unit(tenant_a, name=f"Org {mode}").pk
    elif mode == "field_email_value":
        kwargs["assignee_field_key"] = "approver_email"

    valid = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(form_a, **kwargs),
        tenant=tenant_a,
    )
    assert valid.is_valid(), valid.errors


def test_electronic_forms_workflow_step_form_jump_and_return_targets(tenant_a, admin_user):
    form_a = _electronic_forms_make_form(tenant_a, owner=admin_user, slug="step-targets")

    missing_approve = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(form_a, on_approve_action="jump_to_step"),
        tenant=tenant_a,
    )
    assert not missing_approve.is_valid()
    assert "on_approve_target_step" in missing_approve.errors

    zero_approve = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(
            form_a, on_approve_action="jump_to_step", on_approve_target_step=0
        ),
        tenant=tenant_a,
    )
    assert not zero_approve.is_valid()
    assert "on_approve_target_step" in zero_approve.errors

    missing_reject = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(form_a, on_reject_action="return_to_step"),
        tenant=tenant_a,
    )
    assert not missing_reject.is_valid()
    assert "on_reject_target_step" in missing_reject.errors

    zero_reject = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(
            form_a, on_reject_action="return_to_step", on_reject_target_step=0
        ),
        tenant=tenant_a,
    )
    assert not zero_reject.is_valid()
    assert "on_reject_target_step" in zero_reject.errors

    valid = FormWorkflowStepForm(
        data=_electronic_forms_valid_workflow_step_data(
            form_a,
            on_approve_action="jump_to_step",
            on_approve_target_step=30,
            on_reject_action="return_to_step",
            on_reject_target_step=10,
        ),
        tenant=tenant_a,
    )
    assert valid.is_valid(), valid.errors


def test_electronic_forms_workflow_step_form_fk_querysets_and_foreign_rejection(
    tenant_a, tenant_b, admin_user, admin_b
):
    bundle_a = _electronic_forms_make_step_fk_bundle(tenant_a, admin_user, "SA2")
    bundle_b = _electronic_forms_make_step_fk_bundle(tenant_b, admin_b, "SB2")

    unbound = FormWorkflowStepForm(tenant=tenant_a)
    for fname in FormWorkflowStepForm.FK_FIELDS:
        qs = unbound.fields[fname].queryset
        assert bundle_a[fname] in qs
        assert bundle_b[fname] not in qs

    for fname in FormWorkflowStepForm.FK_FIELDS:
        data = _electronic_forms_valid_workflow_step_data(bundle_a["form"], **{fname: bundle_b[fname].pk})
        posted = FormWorkflowStepForm(data=data, tenant=tenant_a)
        assert not posted.is_valid(), fname
        assert fname in posted.errors

        injected = FormWorkflowStepForm(tenant=tenant_a)
        injected._errors = {}
        injected.cleaned_data = {fname: bundle_b[fname]}
        reject_foreign(injected, injected.cleaned_data, FormWorkflowStepForm.FK_FIELDS)
        assert fname in injected.errors
        assert "That record belongs to another workspace." in injected.errors[fname]


# ---------------------------------------------------------------------------
# 7. NotificationRule select_related("channel") N+1 Invariance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("form_cls", [ElectronicFormForm, FormWorkflowStepForm])
def test_electronic_forms_notification_rule_queryset_no_n_plus_one(
    tenant_a, django_assert_num_queries, form_cls
):
    for idx in range(4):
        _electronic_forms_make_notification_rule(
            tenant_a,
            name=f"EF Rule {idx}",
            event=f"documents.form_event_{idx}",
            channel_kind="in_app" if idx % 2 == 0 else "email",
        )
    form = form_cls(tenant=tenant_a)
    with django_assert_num_queries(1):
        labels = [str(rule) for rule in form.fields["notification_rule"].queryset]
    assert len(labels) == 4
    assert all(" -> " in label for label in labels)
