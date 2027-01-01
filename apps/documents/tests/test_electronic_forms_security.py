"""Security & authorization tests for Sub-module 13.15 Electronic Forms & Data Capture."""

import csv
import io
import json
import re
from datetime import timedelta

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.crud import _SENSITIVE_AUDIT_FIELDS, _changed
from apps.core.models.AuditLog import AuditLog
from apps.core.models.Consent import ConsentPurpose
from apps.core.models.Notification import (
    NotificationChannel,
    NotificationRule,
    NotificationTemplate,
)
from apps.core.models.OrgUnit import OrgUnit
from apps.core.models.Party import Party
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import (
    DocumentWebhookTrigger,
)
from apps.documents.services.electronic_forms import (
    _is_safe_regex_pattern,
    _sanitize_html_fragment,
    assemble_document_content,
    run_document_rule,
    safe_eval_arithmetic,
    validate_redirect_url,
)
from apps.documents.tests.conftest import (
    ELECTRONIC_FORMS_PASSCODE,
    ELECTRONIC_FORMS_URL_NAMES,
    _electronic_forms_build_submission,
)

pytestmark = pytest.mark.django_db
User = get_user_model()

_ELECTRONIC_FORMS_TOKEN_ROUTE_NAMES = frozenset(
    {
        "electronic_form_public_intake",
        "electronic_form_kiosk_intake",
        "electronic_form_submission_resume",
    }
)

_ELECTRONIC_FORMS_ADMIN_ONLY_GET_ROUTES = (
    "electronic_form_edit",
    "electronic_form_builder",
    "form_workflow_step_create",
    "form_workflow_step_edit",
    "form_document_rule_create",
    "form_document_rule_edit",
    "electronic_form_submission_export",
)

_ELECTRONIC_FORMS_ADMIN_ONLY_POST_ROUTES = (
    "electronic_form_edit",
    "electronic_form_delete",
    "electronic_form_builder_save",
    "electronic_form_publish",
    "electronic_form_pause",
    "electronic_form_archive",
    "electronic_form_set_passcode",
    "electronic_form_rotate_token",
    "form_workflow_step_create",
    "form_workflow_step_edit",
    "form_workflow_step_delete",
    "form_workflow_step_reorder",
    "form_document_rule_create",
    "form_document_rule_edit",
    "form_document_rule_delete",
    "electronic_form_submission_delete",
    "electronic_form_submission_generate_doc",
)

_ELECTRONIC_FORMS_REQUIRE_POST_ROUTES = (
    "electronic_form_delete",
    "electronic_form_builder_save",
    "electronic_form_publish",
    "electronic_form_pause",
    "electronic_form_archive",
    "electronic_form_set_passcode",
    "electronic_form_rotate_token",
    "form_workflow_step_delete",
    "form_workflow_step_reorder",
    "form_document_rule_delete",
    "form_document_rule_test_merge",
    "electronic_form_submission_delete",
    "electronic_form_submission_step_action",
    "electronic_form_submission_generate_doc",
)


# ---------------------------------------------------------------------------
# Module-level helpers (all prefixed _electronic_forms_*)
# ---------------------------------------------------------------------------

def _electronic_forms_sec_client(user=None):
    client = Client()
    if user is not None:
        client.force_login(user)
    return client


def _electronic_forms_sec_make_member(tenant, suffix="member", *, role=None):
    return User.objects.create_user(
        username=f"ef_sec_{suffix}",
        email=f"ef_sec_{suffix}@example.test",
        password="TestPassword123!",
        tenant=tenant,
        is_tenant_admin=False,
        is_staff=False,
        is_superuser=False,
        role=role,
        first_name="Sec",
        last_name=suffix.replace("_", " ").title(),
    )


def _electronic_forms_sec_make_superuser(tenant, suffix="su"):
    return User.objects.create_superuser(
        username=f"ef_sec_{suffix}",
        email=f"ef_sec_{suffix}@example.test",
        password="TestPassword123!",
        tenant=tenant,
    )


def _electronic_forms_sec_make_form(tenant, owner, slug, *, status="published", schema=None, **extra):
    defaults = dict(
        tenant=tenant,
        title=f"Form {slug}",
        slug=slug,
        description=f"Security test form {slug}",
        category="intake",
        status=status,
        version_number=1,
        published_at=timezone.now() if status == "published" else None,
        schema_json=schema
        if schema is not None
        else [
            {"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10, "required": True},
        ],
        allow_web_intake=True,
        allow_mobile_intake=True,
        allow_kiosk_mode=False,
        allow_anonymous_public=True,
        allow_save_and_resume=True,
        owner=owner,
    )
    defaults.update(extra)
    obj = ElectronicForm(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _electronic_forms_sec_make_step(tenant, form_obj, *, order=10, name="Approval Step", **extra):
    defaults = dict(
        tenant=tenant,
        form=form_obj,
        step_order=order,
        name=name,
        step_type="approval",
        assignment_mode="form_submitter_manager",
        on_approve_action="complete",
        on_reject_action="reject_final",
        sla_hours=24,
        is_required=True,
        is_active=True,
    )
    defaults.update(extra)
    step = FormWorkflowStep(**defaults)
    step.full_clean()
    step.save()
    return step


def _electronic_forms_sec_make_rule(tenant, form_obj, *, name="Sec Doc Rule", **extra):
    defaults = dict(
        tenant=tenant,
        form=form_obj,
        name=name,
        is_active=True,
        priority=100,
        trigger_event="manual",
        output_mode="create_draft",
        output_format="html",
        title_pattern="Summary - {{vendor_name}} ({{submission_number}})",
    )
    defaults.update(extra)
    rule = FormDocumentRule(**defaults)
    rule.full_clean()
    rule.save()
    return rule


def _electronic_forms_sec_assert_privacy_headers(response):
    cache_ctrl = response.headers.get("Cache-Control", "")
    assert "no-store" in cache_ctrl, f"Expected no-store in Cache-Control, got {cache_ctrl!r}"
    assert response.headers.get("Pragma") == "no-cache"
    assert response.headers.get("Referrer-Policy") == "no-referrer"
    assert response.headers.get("X-Robots-Tag") == "noindex, nofollow"


def _electronic_forms_sec_reverse(url_name, *, form_pk=1, step_pk=1, rule_pk=1, sub_pk=1, token="tok-invalid"):
    if url_name in _ELECTRONIC_FORMS_TOKEN_ROUTE_NAMES:
        return reverse(f"documents:{url_name}", args=[token])
    if url_name.startswith("form_workflow_step_"):
        if url_name in ("form_workflow_step_list", "form_workflow_step_create", "form_workflow_step_reorder"):
            return reverse(f"documents:{url_name}")
        return reverse(f"documents:{url_name}", args=[step_pk])
    if url_name.startswith("form_document_rule_"):
        if url_name in ("form_document_rule_list", "form_document_rule_create"):
            return reverse(f"documents:{url_name}")
        return reverse(f"documents:{url_name}", args=[rule_pk])
    if url_name.startswith("electronic_form_submission_"):
        if url_name in ("electronic_form_submission_list", "electronic_form_submission_create", "electronic_form_submission_export"):
            return reverse(f"documents:{url_name}")
        return reverse(f"documents:{url_name}", args=[sub_pk])
    if url_name in ("electronic_form_list", "electronic_form_create", "form_approval_inbox", "electronic_form_analytics"):
        return reverse(f"documents:{url_name}")
    return reverse(f"documents:{url_name}", args=[form_pk])


def _electronic_forms_sec_form_post_payload(**overrides):
    data = {
        "title": "Injected Form",
        "slug": "injected-form-slug",
        "description": "FK injection test.",
        "category": "intake",
        "schema_json": json.dumps(
            [{"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10, "required": True}]
        ),
        "logic_rules_json": "[]",
        "theme_config_json": json.dumps({"layout_mode": "single_page"}),
        "accent_color": "#2563EB",
        "allow_web_intake": "on",
        "allow_mobile_intake": "on",
        "kiosk_auto_reset_seconds": "15",
        "kiosk_idle_timeout_seconds": "120",
        "rate_limit_per_hour": "30",
        "default_document_type": "general",
        "default_classification": "internal",
    }
    data.update(overrides)
    return data


def _electronic_forms_sec_build_tenant_b_fks(tenant_b, admin_b):
    channel, _ = NotificationChannel.objects.get_or_create(
        tenant=tenant_b,
        kind="in_app",
        defaults={"is_enabled": True},
    )
    return {
        "default_folder": DocumentFolder.objects.create(tenant=tenant_b, name="Globex Folder", owner=admin_b),
        "metadata_schema": MetadataSchema.objects.create(
            tenant=tenant_b,
            name="Globex Meta",
            code="GLX-META-SEC",
            target_type="all",
            fields_definition_json=[],
            created_by=admin_b,
        ),
        "retention_schedule": RetentionSchedule.objects.create(
            tenant=tenant_b, name="Globex Ret", code="GLX-RET-SEC", retention_period_years=7, compliance_framework="iso_15489"
        ),
        "process_definition": DocumentProcessDefinition.objects.create(
            tenant=tenant_b,
            name="Globex Proc",
            code="GLX-PROC-SEC",
            process_category="intake_triage",
            trigger_event="document_created",
            owner=admin_b,
        ),
        "default_kiosk_device": MobileDevice.objects.create(
            tenant=tenant_b,
            device_name="Globex Kiosk",
            platform="android",
            app_version="1.0.0",
            managed_mode="shared",
            owner=admin_b,
        ),
        "consent_purpose": ConsentPurpose.objects.create(
            tenant=tenant_b, name="Globex Consent", code="GLX-CON-SEC", lawful_basis="consent"
        ),
        "notification_rule": NotificationRule.objects.create(
            tenant=tenant_b, name="Globex Notify", event="documents.form_submitted", channel=channel, audience_kind="user"
        ),
        "department": OrgUnit.objects.create(tenant=tenant_b, kind="department", name="Globex Dept"),
        "party": Party.objects.create(tenant=tenant_b, kind="organization", name="Globex Party"),
        "template": DocumentTemplate.objects.create(
            tenant=tenant_b, name="Globex Template", template_type="contract", category="vendor", content="<p>Secret</p>", owner=admin_b
        ),
        "document": Document.objects.create(
            tenant=tenant_b, title="Globex Secret Doc", document_type="general", classification="internal", status="draft", owner=admin_b
        ),
        "webhook_trigger": DocumentWebhookTrigger.objects.create(
            tenant=tenant_b,
            name="Globex Webhook",
            direction="outbound_webhook",
            trigger_event="document.uploaded",
            http_method="post",
            payload_format="json",
            owner=admin_b,
        ),
        "role": Role.objects.create(tenant=tenant_b, name="Globex Role", is_system=False),
        "notification_template": NotificationTemplate.objects.create(
            tenant=tenant_b, code="GLX-NTPL-SEC", name="Globex NTpl", channel_kind="email", body="Secret."
        ),
    }


# ---------------------------------------------------------------------------
# 1. Unauthenticated access (all 35 staff routes redirect to login)
# ---------------------------------------------------------------------------

def test_electronic_forms_security_unauthenticated_all_35_staff_routes_redirect():
    staff_routes = [name for name in ELECTRONIC_FORMS_URL_NAMES if name not in _ELECTRONIC_FORMS_TOKEN_ROUTE_NAMES]
    assert len(staff_routes) == 35

    anon = _electronic_forms_sec_client()
    for name in staff_routes:
        url = _electronic_forms_sec_reverse(name)
        resp_get = anon.get(url)
        assert resp_get.status_code == 302, f"GET {name} ({url}) returned {resp_get.status_code} for anonymous"
        assert "login" in resp_get.headers.get("Location", "").lower(), (
            f"GET {name} redirected to {resp_get.headers.get('Location')!r}"
        )

        if name in _ELECTRONIC_FORMS_REQUIRE_POST_ROUTES:
            resp_post = anon.post(url, {})
            assert resp_post.status_code == 302, f"POST {name} ({url}) returned {resp_post.status_code} for anonymous"
            assert "login" in resp_post.headers.get("Location", "").lower(), (
                f"POST {name} redirected to {resp_post.headers.get('Location')!r}"
            )


# ---------------------------------------------------------------------------
# 2. Cross-tenant IDOR & FK injection
# ---------------------------------------------------------------------------

def test_electronic_forms_security_cross_tenant_idor_all_routes(
    tenant_a,
    tenant_b,
    admin_user,
    admin_b,
    electronic_forms_vendor_form,
    electronic_forms_other_tenant_form,
    electronic_forms_other_tenant_submission,
):
    other_form = electronic_forms_other_tenant_form
    other_sub = electronic_forms_other_tenant_submission
    other_step = _electronic_forms_sec_make_step(
        tenant_b,
        other_form,
        order=10,
        name="Globex Step",
        assignment_mode="specific_user",
        assignee_user=admin_b,
    )
    other_rule = _electronic_forms_sec_make_rule(tenant_b, other_form, name="Globex Rule")
    orig_token = other_form.public_token
    orig_status = other_form.status
    orig_title = other_form.title
    orig_sub_status = other_sub.status
    orig_step_order = other_step.step_order
    orig_rule_name = other_rule.name

    client_a = _electronic_forms_sec_client(admin_user)

    # ElectronicForm read & mutating routes -> 404
    for name in ("electronic_form_detail", "electronic_form_edit", "electronic_form_builder", "electronic_form_preview"):
        resp = client_a.get(reverse(f"documents:{name}", args=[other_form.pk]))
        assert resp.status_code == 404, f"GET {name} leaked cross-tenant form: {resp.status_code}"

    for name, payload in (
        ("electronic_form_edit", _electronic_forms_sec_form_post_payload(title="Pwned")),
        ("electronic_form_delete", {}),
        ("electronic_form_builder_save", {"schema_json": "[]", "logic_rules_json": "[]", "theme_config_json": "{}"}),
        ("electronic_form_preview", {"f_vendor_name": "Probe"}),
        ("electronic_form_publish", {}),
        ("electronic_form_pause", {}),
        ("electronic_form_archive", {}),
        ("electronic_form_set_passcode", {"passcode": "NewPass2027!", "confirm_passcode": "NewPass2027!"}),
        ("electronic_form_rotate_token", {}),
    ):
        resp = client_a.post(reverse(f"documents:{name}", args=[other_form.pk]), payload)
        assert resp.status_code == 404, f"POST {name} allowed cross-tenant mutation: {resp.status_code}"

    # ElectronicFormSubmission read & mutating routes -> 404
    for name in ("electronic_form_submission_detail", "electronic_form_submission_edit"):
        resp = client_a.get(reverse(f"documents:{name}", args=[other_sub.pk]))
        assert resp.status_code == 404, f"GET {name} leaked cross-tenant submission: {resp.status_code}"

    for name, payload in (
        ("electronic_form_submission_edit", {"response_data_json": "{}", "submission_channel": "web"}),
        ("electronic_form_submission_delete", {}),
        ("electronic_form_submission_step_action", {"decision": "approve"}),
        ("electronic_form_submission_generate_doc", {}),
    ):
        resp = client_a.post(reverse(f"documents:{name}", args=[other_sub.pk]), payload)
        assert resp.status_code == 404, f"POST {name} allowed cross-tenant submission mutation: {resp.status_code}"

    # tenant_a submission generate_doc referencing tenant_b rule_id -> 404
    sub_a = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "Acme", "contact_email": "a@acme.test", "tax_exempt": False},
    )
    resp_cross_rule = client_a.post(
        reverse("documents:electronic_form_submission_generate_doc", args=[sub_a.pk]),
        {"rule_id": other_rule.pk},
    )
    assert resp_cross_rule.status_code == 404

    # FormDocumentRule read & mutating routes -> 404
    for name in ("form_document_rule_detail", "form_document_rule_edit"):
        resp = client_a.get(reverse(f"documents:{name}", args=[other_rule.pk]))
        assert resp.status_code == 404, f"GET {name} leaked cross-tenant rule: {resp.status_code}"

    for name, payload in (
        ("form_document_rule_edit", {"form": other_form.pk, "name": "Pwned Rule"}),
        ("form_document_rule_delete", {}),
        ("form_document_rule_test_merge", {"submission_id": other_sub.pk}),
    ):
        resp = client_a.post(reverse(f"documents:{name}", args=[other_rule.pk]), payload)
        assert resp.status_code == 404, f"POST {name} allowed cross-tenant rule action: {resp.status_code}"

    # tenant_a rule test_merge referencing tenant_b submission_id -> 404
    rule_a = _electronic_forms_sec_make_rule(tenant_a, electronic_forms_vendor_form, name="Acme Rule")
    resp_cross_sub = client_a.post(
        reverse("documents:form_document_rule_test_merge", args=[rule_a.pk]),
        {"submission_id": other_sub.pk},
    )
    assert resp_cross_sub.status_code == 404

    # FormWorkflowStep read & mutating routes -> 404
    for name in ("form_workflow_step_detail", "form_workflow_step_edit"):
        resp = client_a.get(reverse(f"documents:{name}", args=[other_step.pk]))
        assert resp.status_code == 404, f"GET {name} leaked cross-tenant step: {resp.status_code}"

    for name, payload in (
        ("form_workflow_step_edit", {"form": other_form.pk, "step_order": 99, "name": "Pwned"}),
        ("form_workflow_step_delete", {}),
    ):
        resp = client_a.post(reverse(f"documents:{name}", args=[other_step.pk]), payload)
        assert resp.status_code == 404, f"POST {name} allowed cross-tenant step action: {resp.status_code}"

    resp_reorder = client_a.post(
        reverse("documents:form_workflow_step_reorder"),
        {"step_id": other_step.pk, "direction": "up"},
    )
    assert resp_reorder.status_code == 404

    # Verify DB untouched for tenant_b objects
    other_form.refresh_from_db()
    other_sub.refresh_from_db()
    other_step.refresh_from_db()
    other_rule.refresh_from_db()
    assert other_form.public_token == orig_token
    assert other_form.status == orig_status
    assert other_form.title == orig_title
    assert other_sub.status == orig_sub_status
    assert other_step.step_order == orig_step_order
    assert other_rule.name == orig_rule_name

    # List, inbox, analytics, and export endpoints never leak tenant_b rows
    other_sub_detail_url = reverse("documents:electronic_form_submission_detail", args=[other_sub.pk])
    for list_url in (
        reverse("documents:electronic_form_list"),
        reverse("documents:electronic_form_submission_list"),
        reverse("documents:electronic_form_submission_list") + f"?form={other_form.pk}",
        reverse("documents:form_document_rule_list"),
        reverse("documents:form_workflow_step_list"),
        reverse("documents:form_approval_inbox"),
        reverse("documents:electronic_form_analytics") + f"?form={other_form.pk}",
        reverse("documents:electronic_form_submission_export") + f"?format=csv&form={other_form.pk}",
        reverse("documents:electronic_form_submission_export") + f"?format=json&form={other_form.pk}",
    ):
        body = client_a.get(list_url).content.decode("utf-8")
        assert other_form.title not in body, f"{list_url} leaked tenant_b form title"
        assert other_sub_detail_url not in body, f"{list_url} leaked tenant_b submission detail link"
        assert "Globex Secret Vendor" not in body, f"{list_url} leaked tenant_b submission payload"
        assert "Globex Admin" not in body, f"{list_url} leaked tenant_b submitter name"
        assert other_rule.name not in body, f"{list_url} leaked tenant_b rule name"
        assert other_step.name not in body, f"{list_url} leaked tenant_b step name"
        if f"form={other_form.pk}" in list_url:
            assert other_sub.number not in body, f"{list_url} leaked tenant_b submission number"


def test_electronic_forms_security_cross_tenant_fk_injection_rejected(
    tenant_a,
    tenant_b,
    admin_user,
    admin_b,
    electronic_forms_vendor_form,
    electronic_forms_other_tenant_form,
):
    b = _electronic_forms_sec_build_tenant_b_fks(tenant_b, admin_b)
    client_a = _electronic_forms_sec_client(admin_user)

    # 1. ElectronicForm create rejects every tenant_b FK
    form_count_before = ElectronicForm.objects.filter(tenant=tenant_a).count()
    for fk_field in (
        "default_folder",
        "metadata_schema",
        "retention_schedule",
        "process_definition",
        "default_kiosk_device",
        "consent_purpose",
        "notification_rule",
        "department",
    ):
        payload = _electronic_forms_sec_form_post_payload(slug=f"inj-{fk_field}", **{fk_field: b[fk_field].pk})
        resp = client_a.post(reverse("documents:electronic_form_create"), payload)
        assert resp.status_code == 200, f"Expected validation re-render for foreign {fk_field}"
        assert fk_field in resp.context["form"].errors
    assert ElectronicForm.objects.filter(tenant=tenant_a).count() == form_count_before

    # 2. ElectronicFormSubmission create rejects tenant_b form, submitter_party, kiosk_device
    sub_count_before = ElectronicFormSubmission.objects.filter(tenant=tenant_a).count()
    for fk_field, target_pk in (
        ("form", electronic_forms_other_tenant_form.pk),
        ("submitter_party", b["party"].pk),
        ("kiosk_device", b["default_kiosk_device"].pk),
    ):
        payload = {
            "form": electronic_forms_vendor_form.pk,
            "submission_channel": "internal_staff",
            "response_data_json": json.dumps({"vendor_name": "Test", "contact_email": "a@b.test"}),
        }
        payload[fk_field] = target_pk
        resp = client_a.post(reverse("documents:electronic_form_submission_create"), payload)
        assert resp.status_code == 200, f"Expected validation re-render for foreign submission {fk_field}"
        assert fk_field in resp.context["form"].errors
    assert ElectronicFormSubmission.objects.filter(tenant=tenant_a).count() == sub_count_before

    # 3. FormDocumentRule create rejects tenant_b FKs
    rule_count_before = FormDocumentRule.objects.filter(tenant=tenant_a).count()
    for fk_field, target_pk in (
        ("form", electronic_forms_other_tenant_form.pk),
        ("template", b["template"].pk),
        ("target_folder", b["default_folder"].pk),
        ("target_document", b["document"].pk),
        ("metadata_schema", b["metadata_schema"].pk),
        ("retention_schedule", b["retention_schedule"].pk),
        ("process_definition", b["process_definition"].pk),
        ("webhook_trigger", b["webhook_trigger"].pk),
    ):
        payload = {
            "form": electronic_forms_vendor_form.pk,
            "name": f"Inj Rule {fk_field}",
            "is_active": "on",
            "priority": "100",
            "trigger_event": "manual",
            "output_mode": "create_draft",
            "output_format": "html",
            "title_pattern": "{{submission_number}}",
            "condition_json": "{}",
            "field_mapping_json": "{}",
            "conditional_sections_json": "[]",
            "metadata_mapping_json": "{}",
            "target_document_type": "general",
            "target_classification": "internal",
        }
        payload[fk_field] = target_pk
        resp = client_a.post(reverse("documents:form_document_rule_create"), payload)
        assert resp.status_code == 200, f"Expected validation re-render for foreign rule {fk_field}"
        assert fk_field in resp.context["form"].errors
    assert FormDocumentRule.objects.filter(tenant=tenant_a).count() == rule_count_before

    # 4. FormWorkflowStep create rejects tenant_b FKs
    step_count_before = FormWorkflowStep.objects.filter(tenant=tenant_a).count()
    for fk_field, target_pk in (
        ("form", electronic_forms_other_tenant_form.pk),
        ("assignee_user", admin_b.pk),
        ("assignee_role", b["role"].pk),
        ("assignee_org_unit", b["department"].pk),
        ("escalation_user", admin_b.pk),
        ("escalation_role", b["role"].pk),
        ("notification_template", b["notification_template"].pk),
        ("notification_rule", b["notification_rule"].pk),
    ):
        payload = {
            "form": electronic_forms_vendor_form.pk,
            "step_order": "50",
            "name": f"Inj Step {fk_field}",
            "step_type": "approval",
            "assignment_mode": "form_submitter_manager",
            "condition_json": "{}",
            "on_approve_action": "complete",
            "on_reject_action": "reject_final",
            "is_required": "on",
            "is_active": "on",
        }
        payload[fk_field] = target_pk
        resp = client_a.post(reverse("documents:form_workflow_step_create"), payload)
        assert resp.status_code == 200, f"Expected validation re-render for foreign step {fk_field}"
        assert fk_field in resp.context["form"].errors
    assert FormWorkflowStep.objects.filter(tenant=tenant_a).count() == step_count_before


# ---------------------------------------------------------------------------
# 3. Non-admin RBAC (member_client -> 403 and secrets/actions hidden)
# ---------------------------------------------------------------------------

def test_electronic_forms_security_member_rbac_403_and_ui_hiding(
    tenant_a,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_doc_rule,
    electronic_forms_submission,
):
    member = _electronic_forms_sec_make_member(tenant_a, "rbac_member")
    member_client = _electronic_forms_sec_client(member)

    form_obj = electronic_forms_vendor_form
    step_obj = electronic_forms_workflow_step
    rule_obj = electronic_forms_doc_rule
    sub_obj = electronic_forms_submission
    orig_token = form_obj.public_token
    orig_status = form_obj.status

    for name in _ELECTRONIC_FORMS_ADMIN_ONLY_GET_ROUTES:
        url = _electronic_forms_sec_reverse(
            name, form_pk=form_obj.pk, step_pk=step_obj.pk, rule_pk=rule_obj.pk, sub_pk=sub_obj.pk
        )
        resp = member_client.get(url)
        assert resp.status_code == 403, f"Member GET {name} returned {resp.status_code}, expected 403"

    # Also JSON export variant
    assert member_client.get(reverse("documents:electronic_form_submission_export") + "?format=json").status_code == 403

    for name in _ELECTRONIC_FORMS_ADMIN_ONLY_POST_ROUTES:
        url = _electronic_forms_sec_reverse(
            name, form_pk=form_obj.pk, step_pk=step_obj.pk, rule_pk=rule_obj.pk, sub_pk=sub_obj.pk
        )
        payload = {"step_id": step_obj.pk, "direction": "up"} if name == "form_workflow_step_reorder" else {}
        resp = member_client.post(url, payload)
        assert resp.status_code == 403, f"Member POST {name} returned {resp.status_code}, expected 403"

    form_obj.refresh_from_db()
    assert form_obj.public_token == orig_token
    assert form_obj.status == orig_status
    assert ElectronicFormSubmission.objects.filter(pk=sub_obj.pk).exists()
    assert FormWorkflowStep.objects.filter(pk=step_obj.pk).exists()
    assert FormDocumentRule.objects.filter(pk=rule_obj.pk).exists()

    # electronic_form_detail hides raw public_token URLs, Edit Settings, and Open Designer from member
    detail_resp = member_client.get(reverse("documents:electronic_form_detail", args=[form_obj.pk]))
    assert detail_resp.status_code == 200
    detail_html = detail_resp.content.decode("utf-8")
    assert form_obj.public_token not in detail_html
    assert reverse("documents:electronic_form_edit", args=[form_obj.pk]) not in detail_html
    assert reverse("documents:electronic_form_builder", args=[form_obj.pk]) not in detail_html
    assert reverse("documents:electronic_form_rotate_token", args=[form_obj.pk]) not in detail_html
    assert reverse("documents:electronic_form_set_passcode", args=[form_obj.pk]) not in detail_html
    assert detail_resp.context["public_intake_url"] == ""
    assert detail_resp.context["kiosk_intake_url"] == ""
    assert detail_resp.context["is_form_admin"] is False

    # submission list and analytics hide export links from member
    export_url = reverse("documents:electronic_form_submission_export")
    sub_list_html = member_client.get(reverse("documents:electronic_form_submission_list")).content.decode("utf-8")
    assert export_url not in sub_list_html
    analytics_html = member_client.get(reverse("documents:electronic_form_analytics")).content.decode("utf-8")
    assert export_url not in analytics_html

    # submission detail hides Generate Document and Delete Submission from member
    sub_detail_resp = member_client.get(reverse("documents:electronic_form_submission_detail", args=[sub_obj.pk]))
    assert sub_detail_resp.status_code == 200
    sub_detail_html = sub_detail_resp.content.decode("utf-8")
    assert reverse("documents:electronic_form_submission_generate_doc", args=[sub_obj.pk]) not in sub_detail_html
    assert "Generate Document" not in sub_detail_html
    assert reverse("documents:electronic_form_submission_delete", args=[sub_obj.pk]) not in sub_detail_html
    assert sub_detail_resp.context["can_generate_doc"] is False


# ---------------------------------------------------------------------------
# 4. Self-approval & step assignee authorization (C3)
# ---------------------------------------------------------------------------

def test_electronic_forms_security_self_approval_blocked_even_for_admin(tenant_a, admin_user):
    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, "self-approve-form")
    step = _electronic_forms_sec_make_step(
        tenant_a, form_obj, order=10, name="Self Gate", assignment_mode="specific_user", assignee_user=admin_user
    )
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=form_obj,
        status="pending_approval",
        response_data={"vendor_name": "Self Co"},
        submitter_user=admin_user,
    )
    sub.current_step_order = step.step_order
    sub.save(update_fields=["current_step_order", "updated_at"])

    client = _electronic_forms_sec_client(admin_user)

    # Detail hides approve and complete buttons for self-submitter
    detail = client.get(reverse("documents:electronic_form_submission_detail", args=[sub.pk]))
    assert detail.status_code == 200
    offered_actions = [a[0] for a in detail.context["step_actions"]]
    assert "approve" not in offered_actions
    assert "complete" not in offered_actions

    for forbidden_decision in ("approve", "complete"):
        resp = client.post(
            reverse("documents:electronic_form_submission_step_action", args=[sub.pk]),
            {"decision": forbidden_decision, "comment": "rubber stamp"},
            follow=True,
        )
        assert resp.status_code == 200
        msgs = " ".join(str(m) for m in resp.context["messages"])
        assert "cannot approve or complete your own submission" in msgs.lower()
        sub.refresh_from_db()
        assert sub.status == "pending_approval"


def test_electronic_forms_security_step_assignee_matrix(tenant_a, admin_user):
    role_pool = Role.objects.create(tenant=tenant_a, name="Sec Pool Role", is_system=False)
    org_unit = OrgUnit.objects.create(tenant=tenant_a, kind="department", name="Sec Review Dept")

    submitter = _electronic_forms_sec_make_member(tenant_a, "submitter")
    unassigned = _electronic_forms_sec_make_member(tenant_a, "unassigned")
    assignee = _electronic_forms_sec_make_member(tenant_a, "assignee")
    role_user = _electronic_forms_sec_make_member(tenant_a, "role_user", role=role_pool)
    org_user = _electronic_forms_sec_make_member(tenant_a, "org_user")
    esc_user = _electronic_forms_sec_make_member(tenant_a, "esc_user")

    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, "assignee-matrix-form")
    step_specific = _electronic_forms_sec_make_step(
        tenant_a,
        form_obj,
        order=10,
        name="Specific Gate",
        assignment_mode="specific_user",
        assignee_user=assignee,
        escalation_user=esc_user,
    )
    step_role = _electronic_forms_sec_make_step(
        tenant_a, form_obj, order=20, name="Role Gate", assignment_mode="role_pool", assignee_role=role_pool
    )
    step_org = _electronic_forms_sec_make_step(
        tenant_a, form_obj, order=30, name="Org Gate", assignment_mode="org_unit", assignee_org_unit=org_unit
    )

    def _make_pending_at(step_order):
        s = _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=form_obj,
            status="pending_approval",
            response_data={"vendor_name": f"Co-{step_order}"},
            submitter_user=submitter,
        )
        s.current_step_order = step_order
        s.save(update_fields=["current_step_order", "updated_at"])
        return s

    # Unassigned non-admin blocked on specific_user step
    s1 = _make_pending_at(step_specific.step_order)
    unassigned_client = _electronic_forms_sec_client(unassigned)
    detail_un = unassigned_client.get(reverse("documents:electronic_form_submission_detail", args=[s1.pk]))
    assert detail_un.context["step_actions"] == []
    for decision in ("approve", "reject", "request_changes", "complete"):
        resp = unassigned_client.post(
            reverse("documents:electronic_form_submission_step_action", args=[s1.pk]),
            {"decision": decision},
            follow=True,
        )
        msgs = " ".join(str(m) for m in resp.context["messages"])
        assert "not authorized" in msgs.lower()
        s1.refresh_from_db()
        assert s1.status == "pending_approval"

    # Unassigned cannot withdraw submitter's draft
    draft_s = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=form_obj,
        status="draft",
        response_data={"vendor_name": "Draft Co"},
        submitter_user=submitter,
    )
    resp_wd = unassigned_client.post(
        reverse("documents:electronic_form_submission_step_action", args=[draft_s.pk]),
        {"decision": "withdraw"},
        follow=True,
    )
    assert "not authorized" in " ".join(str(m) for m in resp_wd.context["messages"]).lower()
    draft_s.refresh_from_db()
    assert draft_s.status == "draft"

    # Authorized actors CAN approve
    for actor, step_order in (
        (assignee, step_specific.step_order),
        (esc_user, step_specific.step_order),
        (admin_user, step_specific.step_order),
        (role_user, step_role.step_order),
        (admin_user, step_org.step_order),
    ):
        sub = _make_pending_at(step_order)
        c = _electronic_forms_sec_client(actor)
        resp = c.post(
            reverse("documents:electronic_form_submission_step_action", args=[sub.pk]),
            {"decision": "approve"},
        )
        assert resp.status_code == 302
        sub.refresh_from_db()
        assert sub.status == "approved", f"Expected {actor.username} to approve step order {step_order}"

    # accounts.User has no org_unit_id field, so org_unit step fails closed for non-admin member
    assert not hasattr(org_user, "org_unit_id")
    s_org = _make_pending_at(step_org.step_order)
    resp_org_denied = _electronic_forms_sec_client(org_user).post(
        reverse("documents:electronic_form_submission_step_action", args=[s_org.pk]),
        {"decision": "approve"},
        follow=True,
    )
    assert "not authorized" in " ".join(str(m) for m in resp_org_denied.context["messages"]).lower()
    s_org.refresh_from_db()
    assert s_org.status == "pending_approval"


# ---------------------------------------------------------------------------
# 5. Submission edit locking & tamper resistance (C4)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("locked_status", ("submitted", "approved", "completed", "rejected"))
def test_electronic_forms_security_cannot_edit_locked_submission_statuses(
    tenant_a, admin_user, electronic_forms_vendor_form, locked_status
):
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status=locked_status,
        response_data={"vendor_name": "Locked Corp", "contact_email": "l@corp.test", "tax_exempt": False},
        submitter_user=admin_user,
    )
    orig_hash = sub.submission_hash
    assert orig_hash

    client = _electronic_forms_sec_client(admin_user)
    edit_url = reverse("documents:electronic_form_submission_edit", args=[sub.pk])

    resp_get = client.get(edit_url, follow=True)
    assert "only draft or changes-requested" in " ".join(str(m) for m in resp_get.context["messages"]).lower()

    resp_post = client.post(
        edit_url,
        {
            "form": electronic_forms_vendor_form.pk,
            "submission_channel": "web",
            "response_data_json": json.dumps({"vendor_name": "TAMPERED"}),
        },
        follow=True,
    )
    assert "only draft or changes-requested" in " ".join(str(m) for m in resp_post.context["messages"]).lower()

    sub.refresh_from_db()
    assert sub.response_data_json["vendor_name"] == "Locked Corp"
    assert sub.submission_hash == orig_hash
    assert sub.verify_integrity() is True


def test_electronic_forms_security_edit_lock_record_declaration_owner_and_form_swap(
    tenant_a, admin_user, electronic_forms_vendor_form
):
    other_form = _electronic_forms_sec_make_form(tenant_a, admin_user, "swap-target-form")
    submitter = _electronic_forms_sec_make_member(tenant_a, "edit_owner")
    bystander = _electronic_forms_sec_make_member(tenant_a, "edit_bystander")

    # Record-declared changes_requested submission is locked even for admin
    doc = Document.objects.create(
        tenant=tenant_a, title="Declared Record Doc", document_type="general", classification="internal", status="draft", owner=admin_user
    )
    ver = DocumentVersion.objects.create(
        tenant=tenant_a,
        document=doc,
        version_label="1.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        file_name="rec.txt",
        file_size=4,
        mime_type="text/plain",
        author=admin_user,
    )
    sched = RetentionSchedule.objects.create(tenant=tenant_a, name="Sec 7Y", code="EF-SEC-7Y")
    decl = RecordDeclaration.objects.create(
        tenant=tenant_a, document=doc, version=ver, retention_schedule=sched, declared_by=admin_user, declaration_mode="manual"
    )
    rec_sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="changes_requested",
        response_data={"vendor_name": "Declared Co", "contact_email": "d@co.test", "tax_exempt": False},
        submitter_user=submitter,
    )
    rec_sub.record_declaration = decl
    rec_sub.save(update_fields=["record_declaration", "updated_at"])
    rec_hash = rec_sub.submission_hash

    admin_client = _electronic_forms_sec_client(admin_user)
    resp_rec = admin_client.post(
        reverse("documents:electronic_form_submission_edit", args=[rec_sub.pk]),
        {"submission_channel": "web", "response_data_json": json.dumps({"vendor_name": "Hacked"})},
        follow=True,
    )
    assert "without a record declaration" in " ".join(str(m) for m in resp_rec.context["messages"]).lower()
    rec_sub.refresh_from_db()
    assert rec_sub.response_data_json["vendor_name"] == "Declared Co"
    assert rec_sub.submission_hash == rec_hash

    # Bystander non-admin cannot edit another user's draft
    draft_sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="draft",
        response_data={"vendor_name": "Original Co"},
        submitter_user=submitter,
    )
    bystander_client = _electronic_forms_sec_client(bystander)
    resp_by = bystander_client.post(
        reverse("documents:electronic_form_submission_edit", args=[draft_sub.pk]),
        {"submission_channel": "web", "response_data_json": json.dumps({"vendor_name": "Stolen"})},
        follow=True,
    )
    assert "submitter or a tenant admin" in " ".join(str(m) for m in resp_by.context["messages"]).lower()
    draft_sub.refresh_from_db()
    assert draft_sub.response_data_json["vendor_name"] == "Original Co"

    # Authorized owner cannot swap `form` FK via POST during edit (field is disabled)
    owner_client = _electronic_forms_sec_client(submitter)
    resp_swap = owner_client.post(
        reverse("documents:electronic_form_submission_edit", args=[draft_sub.pk]),
        {
            "form": other_form.pk,
            "submission_channel": "web",
            "response_data_json": json.dumps({"vendor_name": "Updated Co"}),
        },
    )
    assert resp_swap.status_code == 302
    draft_sub.refresh_from_db()
    assert draft_sub.form_id == electronic_forms_vendor_form.pk
    assert draft_sub.response_data_json["vendor_name"] == "Updated Co"

    # Raw payload tampering breaks verify_integrity()
    ElectronicFormSubmission.objects.filter(pk=rec_sub.pk).update(response_data_json={"vendor_name": "Tampered Direct"})
    rec_sub.refresh_from_db()
    assert rec_sub.verify_integrity() is False


# ---------------------------------------------------------------------------
# 6. Public/kiosk/resume isolation, headers, rate/cap guards & collision hiding
# ---------------------------------------------------------------------------

def test_electronic_forms_security_public_and_kiosk_isolation_and_privacy_headers(
    tenant_a, tenant_b, admin_user, admin_b, electronic_forms_kiosk_form
):
    anon = _electronic_forms_sec_client()
    client_a = _electronic_forms_sec_client(admin_user)
    client_b = _electronic_forms_sec_client(admin_b)

    # Public intake 404 matrix
    blocked_forms = [
        _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-draft", status="draft"),
        _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-paused", status="paused"),
        _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-archived", status="archived"),
        _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-no-anon", allow_anonymous_public=False),
        _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-no-web", allow_web_intake=False),
    ]
    for f in blocked_forms:
        assert anon.get(reverse("documents:electronic_form_public_intake", args=[f.public_token])).status_code == 404
    assert anon.get(reverse("documents:electronic_form_public_intake", args=["totally-wrong-token"])).status_code == 404

    # Public intake valid GET carries privacy headers
    open_pub = _electronic_forms_sec_make_form(tenant_a, admin_user, "pub-open", allow_kiosk_mode=True)
    pub_resp = anon.get(reverse("documents:electronic_form_public_intake", args=[open_pub.public_token]))
    assert pub_resp.status_code == 200
    _electronic_forms_sec_assert_privacy_headers(pub_resp)

    # Kiosk intake on non-kiosk form -> 404
    no_kiosk = _electronic_forms_sec_make_form(tenant_a, admin_user, "no-kiosk", allow_kiosk_mode=False)
    assert client_a.get(reverse("documents:electronic_form_kiosk_intake", args=[no_kiosk.public_token])).status_code == 404

    # Kiosk intake (allow_anonymous_public=False): anon -> 404, tenant_b -> 404, tenant_a -> 200 + headers
    kiosk_url = reverse("documents:electronic_form_kiosk_intake", args=[electronic_forms_kiosk_form.public_token])
    assert anon.get(kiosk_url).status_code == 404
    assert client_b.get(kiosk_url).status_code == 404
    kiosk_ok = client_a.get(kiosk_url)
    assert kiosk_ok.status_code == 200
    _electronic_forms_sec_assert_privacy_headers(kiosk_ok)

    # Anonymous kiosk allowed when allow_anonymous_public=True
    anon_kiosk = anon.get(reverse("documents:electronic_form_kiosk_intake", args=[open_pub.public_token]))
    assert anon_kiosk.status_code == 200
    _electronic_forms_sec_assert_privacy_headers(anon_kiosk)


def test_electronic_forms_security_resume_guards_c5_and_privacy_headers(
    tenant_a, admin_user, admin_b, electronic_forms_vendor_form, electronic_forms_draft_submission
):
    anon = _electronic_forms_sec_client()
    client_b = _electronic_forms_sec_client(admin_b)

    draft_sub, raw_token = electronic_forms_draft_submission
    resume_url = reverse("documents:electronic_form_submission_resume", args=[raw_token])

    # Valid draft GET carries privacy headers
    ok_resp = anon.get(resume_url)
    assert ok_resp.status_code == 200
    _electronic_forms_sec_assert_privacy_headers(ok_resp)

    # Invalid token -> 404
    assert anon.get(reverse("documents:electronic_form_submission_resume", args=["invalid-resume-token"])).status_code == 404

    # Expired (> 30 days) -> 404
    expired_sub, expired_token = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="draft",
        response_data={"vendor_name": "Old Draft"},
        issue_resume=True,
    )
    ElectronicFormSubmission.objects.filter(pk=expired_sub.pk).update(created_at=timezone.now() - timedelta(days=31))
    assert anon.get(reverse("documents:electronic_form_submission_resume", args=[expired_token])).status_code == 404

    # Non-anonymous form: wrong-tenant user & anonymous -> 404; same-tenant -> 200
    priv_form = _electronic_forms_sec_make_form(tenant_a, admin_user, "priv-resume", allow_anonymous_public=False)
    priv_sub, priv_token = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=priv_form,
        status="draft",
        response_data={"vendor_name": "Priv Co"},
        issue_resume=True,
    )
    priv_url = reverse("documents:electronic_form_submission_resume", args=[priv_token])
    assert anon.get(priv_url).status_code == 404
    assert client_b.get(priv_url).status_code == 404
    assert _electronic_forms_sec_client(admin_user).get(priv_url).status_code == 200

    # Finalized submission -> 404
    final_sub, final_token = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "Done Co", "contact_email": "d@co.test", "tax_exempt": False},
        issue_resume=True,
    )
    assert anon.get(reverse("documents:electronic_form_submission_resume", args=[final_token])).status_code == 404

    # C5: enforce window_closed, max_submissions, rate_limit_per_hour, require_passcode, consent_required on final submit
    guarded_form = _electronic_forms_sec_make_form(
        tenant_a,
        admin_user,
        "c5-guarded",
        consent_required=True,
        max_submissions=1,
        rate_limit_per_hour=5,
    )
    guarded_form.set_passcode(ELECTRONIC_FORMS_PASSCODE)
    guarded_form.save(update_fields=["passcode_hash", "require_passcode", "updated_at"])
    g_sub, g_tok = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=guarded_form,
        status="draft",
        response_data={"vendor_name": "Guarded Co"},
        issue_resume=True,
    )
    g_url = reverse("documents:electronic_form_submission_resume", args=[g_tok])
    fresh = _electronic_forms_sec_client()

    # Passcode required gate before resume submit
    r_gate = fresh.get(g_url)
    assert r_gate.status_code == 200
    assert r_gate.context["passcode_required"] is True
    _electronic_forms_sec_assert_privacy_headers(r_gate)
    fresh.post(g_url, {"_gate": "passcode", "passcode": ELECTRONIC_FORMS_PASSCODE})

    # Consent required enforced
    r_no_consent = fresh.post(g_url, {"f_vendor_name": "Guarded Co", "save_action": "submit"})
    assert r_no_consent.context["submitted_ok"] is False
    assert any(e["code"] == "consent" for e in r_no_consent.context["validation_errors"])
    g_sub.refresh_from_db()
    assert g_sub.status == "draft"

    # Closed window blocks final submit
    guarded_form.closes_at = timezone.now() - timedelta(hours=1)
    guarded_form.save(update_fields=["closes_at", "updated_at"])
    r_closed = fresh.post(g_url, {"f_vendor_name": "Guarded Co", "consent_captured": "on", "save_action": "submit"})
    assert r_closed.context["window_closed"] is True
    assert r_closed.context["submitted_ok"] is False
    g_sub.refresh_from_db()
    assert g_sub.status == "draft"
    guarded_form.closes_at = None
    guarded_form.save(update_fields=["closes_at", "updated_at"])

    # max_submissions blocks final submit
    _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=guarded_form,
        status="submitted",
        response_data={"vendor_name": "Already Counted"},
    )
    r_cap = fresh.post(g_url, {"f_vendor_name": "Guarded Co", "consent_captured": "on", "save_action": "submit"})
    assert r_cap.context["cap_reached"] is True
    assert r_cap.context["submitted_ok"] is False
    g_sub.refresh_from_db()
    assert g_sub.status == "draft"

    # rate_limit_per_hour blocks final submit
    guarded_form.max_submissions = 10
    guarded_form.rate_limit_per_hour = 1
    guarded_form.save(update_fields=["max_submissions", "rate_limit_per_hour", "updated_at"])
    r_rate = fresh.post(
        g_url,
        {"f_vendor_name": "Guarded Co", "consent_captured": "on", "save_action": "submit"},
        REMOTE_ADDR="",
    )
    assert r_rate.context["rate_limited"] is True
    assert r_rate.context["submitted_ok"] is False
    g_sub.refresh_from_db()
    assert g_sub.status == "draft"

    # Successful final submit clears token; reuse returns 404
    guarded_form.rate_limit_per_hour = 50
    guarded_form.save(update_fields=["rate_limit_per_hour", "updated_at"])
    r_done = fresh.post(g_url, {"f_vendor_name": "Guarded Co", "consent_captured": "on", "save_action": "submit"})
    assert r_done.context["submitted_ok"] is True
    g_sub.refresh_from_db()
    assert g_sub.status == "submitted"
    assert g_sub.resume_token_hash is None
    assert fresh.get(g_url).status_code == 404


def test_electronic_forms_security_rate_limit_shared_null_ip_cap_and_collision_hiding(
    tenant_a, admin_user
):
    form_obj = _electronic_forms_sec_make_form(
        tenant_a, admin_user, "rate-cap-collision", max_submissions=2, rate_limit_per_hour=2
    )
    url = reverse("documents:electronic_form_public_intake", args=[form_obj.public_token])
    anon = _electronic_forms_sec_client()

    # Create two submissions with REMOTE_ADDR="" (stored as ip_address=None shared bucket — C2)
    r1 = anon.post(url, {"f_vendor_name": "First", "offline_client_id": "offline-secret-1"}, REMOTE_ADDR="")
    assert r1.context["submitted_ok"] is True
    first_sub = ElectronicFormSubmission.objects.get(tenant=tenant_a, form=form_obj, offline_client_id="offline-secret-1")
    assert first_sub.ip_address is None

    # I4: Anonymous offline_client_id collision must NOT disclose existing DFSB- number
    r_coll = anon.post(url, {"f_vendor_name": "Replay", "offline_client_id": "offline-secret-1"}, REMOTE_ADDR="")
    assert r_coll.context["submitted_ok"] is True
    assert r_coll.context["collision_generic"] is True
    assert r_coll.context["submission_ref"] == ""
    assert first_sub.number not in r_coll.content.decode("utf-8")

    # Same-tenant authenticated collision MAY confirm reference
    admin_client = _electronic_forms_sec_client(admin_user)
    r_coll_auth = admin_client.post(url, {"f_vendor_name": "Replay", "offline_client_id": "offline-secret-1"}, REMOTE_ADDR="")
    assert r_coll_auth.context["collision_generic"] is False
    assert r_coll_auth.context["submission_ref"] == first_sub.number

    # Second distinct submission hits cap=2 & rate_limit=2 under NULL IP bucket
    r2 = anon.post(url, {"f_vendor_name": "Second"}, REMOTE_ADDR="")
    assert r2.context["submitted_ok"] is True

    # Third POST with REMOTE_ADDR="" is blocked by cap and/or rate_limit shared NULL bucket
    r3 = anon.post(url, {"f_vendor_name": "Third"}, REMOTE_ADDR="")
    assert r3.context["submitted_ok"] is False
    assert r3.context["cap_reached"] is True

    # Raise max_submissions only; verify rate_limit_per_hour still blocks shared NULL IP bucket
    form_obj.max_submissions = 10
    form_obj.save(update_fields=["max_submissions", "updated_at"])
    r4 = anon.post(url, {"f_vendor_name": "Fourth"}, REMOTE_ADDR="")
    assert r4.context["submitted_ok"] is False
    assert r4.context["rate_limited"] is True
    assert ElectronicFormSubmission.objects.filter(tenant=tenant_a, form=form_obj).count() == 2


def test_electronic_forms_security_export_headers_and_audit_logs(
    tenant_a, admin_user, electronic_forms_vendor_form, electronic_forms_submission
):
    client = _electronic_forms_sec_client(admin_user)

    for fmt, ctype in (("csv", "text/csv"), ("json", "application/json")):
        url = reverse("documents:electronic_form_submission_export") + f"?format={fmt}&form={electronic_forms_vendor_form.pk}"
        resp = client.get(url)
        assert resp.status_code == 200
        assert ctype in resp.headers.get("Content-Type", "")
        assert resp.headers.get("Cache-Control") == "no-store, private"
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"

    # Unfiltered export also audits against tenant
    resp_unfiltered = client.get(reverse("documents:electronic_form_submission_export") + "?format=csv")
    assert resp_unfiltered.status_code == 200

    assert AuditLog.objects.filter(tenant=tenant_a, action="export").count() >= 3
    assert DocumentAuditTrail.objects.filter(tenant=tenant_a, action_type="downloaded", is_success=True).count() >= 3


# ---------------------------------------------------------------------------
# 7. Passcode brute-force lockout & rotation invalidation (C10)
# ---------------------------------------------------------------------------

def test_electronic_forms_security_passcode_lockout_and_rotation_invalidation(
    tenant_a, admin_user, electronic_forms_protected_form
):
    form_obj = electronic_forms_protected_form
    pub_url = reverse("documents:electronic_form_public_intake", args=[form_obj.public_token])
    anon = _electronic_forms_sec_client()

    cache.clear()
    try:
        # First 4 wrong attempts return 200 with error; 5th triggers 429 lockout
        for attempt in range(1, 5):
            r = anon.post(pub_url, {"_gate": "passcode", "passcode": f"wrong-{attempt}"}, REMOTE_ADDR="203.0.113.42")
            assert r.status_code == 200
            assert r.context["passcode_required"] is True
            _electronic_forms_sec_assert_privacy_headers(r)

        r5 = anon.post(pub_url, {"_gate": "passcode", "passcode": "wrong-5"}, REMOTE_ADDR="203.0.113.42")
        assert r5.status_code == 429
        _electronic_forms_sec_assert_privacy_headers(r5)
        assert DocumentAuditTrail.objects.filter(
            tenant=tenant_a,
            action_type="form_submitted",
            is_success=False,
            failure_reason="passcode_lockout",
        ).exists()

        # 6th attempt stays locked out (429) even with the valid passcode
        r6 = anon.post(pub_url, {"_gate": "passcode", "passcode": ELECTRONIC_FORMS_PASSCODE}, REMOTE_ADDR="203.0.113.42")
        assert r6.status_code == 429

        # Same lockout applies on resume endpoint
        form_obj.allow_save_and_resume = True
        form_obj.save(update_fields=["allow_save_and_resume", "updated_at"])
        draft_sub, resume_tok = _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=form_obj,
            status="draft",
            response_data={"full_name": "Test"},
            issue_resume=True,
        )
        r_res_locked = anon.post(
            reverse("documents:electronic_form_submission_resume", args=[resume_tok]),
            {"_gate": "passcode", "passcode": ELECTRONIC_FORMS_PASSCODE},
            REMOTE_ADDR="203.0.113.42",
        )
        assert r_res_locked.status_code == 429
        _electronic_forms_sec_assert_privacy_headers(r_res_locked)
    finally:
        cache.clear()

    # Valid unlock followed by passcode rotation invalidates existing session fingerprint
    session_client = _electronic_forms_sec_client()
    r_unlock = session_client.post(
        pub_url, {"_gate": "passcode", "passcode": ELECTRONIC_FORMS_PASSCODE}, REMOTE_ADDR="203.0.113.43"
    )
    assert r_unlock.status_code == 200
    assert r_unlock.context["passcode_required"] is False

    admin_client = _electronic_forms_sec_client(admin_user)
    admin_client.post(
        reverse("documents:electronic_form_set_passcode", args=[form_obj.pk]),
        {"passcode": "RotatedPass2028!", "confirm_passcode": "RotatedPass2028!"},
    )

    r_after = session_client.get(pub_url)
    assert r_after.status_code == 200
    assert r_after.context["passcode_required"] is True


# ---------------------------------------------------------------------------
# 8. Injection, SSTI, ReDoS, open redirect, CSV, signed started_at, secrets, 405
# ---------------------------------------------------------------------------

def test_electronic_forms_security_ssti_xss_and_html_sanitizer(tenant_a, admin_user):
    payload_text = "{{ 7*7 }} <script>alert(1)</script>"
    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, "ssti-xss-form")

    # Preview never evaluates {{ 7*7 }} or emits raw <script>
    admin_client = _electronic_forms_sec_client(admin_user)
    prev_resp = admin_client.post(
        reverse("documents:electronic_form_preview", args=[form_obj.pk]),
        {"f_vendor_name": payload_text},
    )
    assert prev_resp.status_code == 200
    prev_html = prev_resp.content.decode("utf-8")
    assert "<script>alert(1)</script>" not in prev_html
    assert "{{ 7*7 }}" in prev_html

    # Public intake echoes safely (no raw <script>)
    anon = _electronic_forms_sec_client()
    pub_resp = anon.post(
        reverse("documents:electronic_form_public_intake", args=[form_obj.public_token]),
        {"f_vendor_name": payload_text},
    )
    assert pub_resp.status_code == 200
    assert "<script>alert(1)</script>" not in pub_resp.content.decode("utf-8")

    # test_merge with malicious template + response payload
    tpl = DocumentTemplate.objects.create(
        tenant=tenant_a,
        name="Malicious Merge Template",
        content=(
            '<p>{{vendor_name}} {{ 7*7 }}</p>'
            '<script>evil()</script>'
            '<img src="x" onerror="alert(2)">'
            '<a href="javascript:alert(3)">click</a>'
        ),
        owner=admin_user,
    )
    rule = _electronic_forms_sec_make_rule(tenant_a, form_obj, name="XSS Rule", template=tpl, output_format="html")
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=form_obj,
        status="submitted",
        response_data={"vendor_name": payload_text},
    )
    merge_out = assemble_document_content(rule, sub)
    assert "<script>" not in merge_out["content"].lower()
    assert "onerror=" not in merge_out["content"].lower()
    assert "javascript:" not in merge_out["content"].lower()
    assert "{{ 7*7 }}" in merge_out["content"]
    assert "49" not in merge_out["content"]

    merge_resp = admin_client.post(
        reverse("documents:form_document_rule_test_merge", args=[rule.pk]),
        {"submission_id": sub.pk},
    )
    assert merge_resp.status_code == 200
    merge_html = merge_resp.content.decode("utf-8")
    assert "<script>alert(1)</script>" not in merge_html
    assert "<script>evil()</script>" not in merge_html

    # Direct sanitizer checks
    cleaned = _sanitize_html_fragment(
        '<script>alert(1)</script><iframe src="https://evil.test"></iframe>'
        '<div onclick="x()" onerror=\'y()\'>ok</div><a href="javascript:void(0)">a</a>'
        '<img src="data:text/html,boom">'
    )
    assert "<script" not in cleaned.lower()
    assert "<iframe" not in cleaned.lower()
    assert "onclick=" not in cleaned.lower()
    assert "onerror=" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()
    assert "data:" not in cleaned.lower()


@pytest.mark.parametrize(
    "expr",
    (
        "__import__('os').system('id')",
        "10**999999",
        "a.b",
        "a[0]",
        "open('/etc/passwd')",
        "round(1.23, ndigits=1)",
        "len('abc')",
    ),
)
def test_electronic_forms_security_safe_eval_blocks_dangerous_expressions(expr):
    assert safe_eval_arithmetic(expr, {"a": 1}) is None


@pytest.mark.parametrize(
    "bad_pattern",
    (
        "(a+)+$",
        "([a-z]+)*",
        "a{1,100}",
        "(a)\\1",
        "(?=a)a",
        "(?:foo)",
        "(a|b)+",
        "a" * 201,
    ),
)
def test_electronic_forms_security_redos_patterns_rejected(bad_pattern):
    assert _is_safe_regex_pattern(bad_pattern) is False


def test_electronic_forms_security_redos_allows_simple_safe_pattern():
    assert _is_safe_regex_pattern(r"^[A-Z0-9_-]+$") is True


@pytest.mark.parametrize("bad_next", ("//evil.com", "/\\evil.com", "https://evil.com", "javascript:alert(1)"))
def test_electronic_forms_security_reorder_blocks_open_redirects(tenant_a, admin_user, bad_next):
    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, f"redir-form-{abs(hash(bad_next)) % 99999}")
    s1 = _electronic_forms_sec_make_step(
        tenant_a, form_obj, order=10, name="Step 1", assignment_mode="specific_user", assignee_user=admin_user
    )
    _electronic_forms_sec_make_step(
        tenant_a, form_obj, order=20, name="Step 2", assignment_mode="specific_user", assignee_user=admin_user
    )

    client = _electronic_forms_sec_client(admin_user)
    resp = client.post(
        reverse("documents:form_workflow_step_reorder"),
        {"step_id": s1.pk, "direction": "down", "next": bad_next},
    )
    assert resp.status_code == 302
    assert resp.headers["Location"] == reverse("documents:form_workflow_step_detail", args=[s1.pk])
    # validate_redirect_url (for theme_config.redirect_url) intentionally permits http(s) URLs
    # while rejecting scheme-relative, backslash, script/data URIs, and control chars.
    if not bad_next.startswith("https://"):
        assert validate_redirect_url(bad_next) is False
    assert validate_redirect_url("data:text/html,hi") is False
    assert validate_redirect_url("/ok\r\nSet-Cookie: a=1") is False


def test_electronic_forms_security_csv_formula_injection_neutralized(tenant_a, admin_user):
    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, "csv-inj-form")
    for idx, payload in enumerate(("=CMD|' /C calc'!A0", "+1+1", "-1+1", "@SUM(A1:A2)", "\t=1+1")):
        _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=form_obj,
            status="submitted",
            response_data={"vendor_name": f"V{idx}"},
            submitter_name=payload,
        )

    client = _electronic_forms_sec_client(admin_user)
    resp = client.get(reverse("documents:electronic_form_submission_export") + f"?format=csv&form={form_obj.pk}")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8"))))
    name_col = rows[0].index("Submitter Name")
    submitter_names = [row[name_col] for row in rows[1:]]
    for payload in ("=CMD|' /C calc'!A0", "+1+1", "-1+1", "@SUM(A1:A2)", "\t=1+1"):
        assert f"'{payload}" in submitter_names


def test_electronic_forms_security_tampered_started_at_cannot_skew_completion_seconds(tenant_a, admin_user):
    form_obj = _electronic_forms_sec_make_form(tenant_a, admin_user, "started-at-tamper")
    url = reverse("documents:electronic_form_public_intake", args=[form_obj.public_token])
    anon = _electronic_forms_sec_client()

    future_signed = signing.dumps((timezone.now() + timedelta(hours=2)).isoformat(), salt="ef-started-at")
    for idx, bad_started in enumerate(
        (
            "2020-01-01T00:00:00+00:00",
            "forged.signature.value",
            future_signed,
        ),
        start=1,
    ):
        resp = anon.post(url, {"f_vendor_name": f"Tamper {idx}", "started_at": bad_started})
        assert resp.context["submitted_ok"] is True

    subs = list(ElectronicFormSubmission.objects.filter(tenant=tenant_a, form=form_obj).order_by("id"))
    assert len(subs) == 3
    assert all(s.completion_seconds is None for s in subs)


def test_electronic_forms_security_sensitive_audit_fields_and_redaction():
    expected_secrets = {"public_token", "passcode_hash", "passcode", "resume_token_hash", "resume_token"}
    assert expected_secrets.issubset(_SENSITIVE_AUDIT_FIELDS)

    class _FakeForm:
        changed_data = sorted(expected_secrets) + ["title"]
        cleaned_data = {k: f"secret-{k}" for k in expected_secrets} | {"title": "Public Title"}

    diff = _changed(_FakeForm())
    for secret_key in expected_secrets:
        assert diff[secret_key] == "***redacted***"
    assert diff["title"] == "Public Title"


def test_electronic_forms_security_tokens_never_in_messages_or_admin(
    tenant_a, admin_user, electronic_forms_protected_form, electronic_forms_draft_submission
):
    form_obj = electronic_forms_protected_form
    admin_client = _electronic_forms_sec_client(admin_user)

    # rotate_token: new token shown in pop-once banner, never in messages, cleared on refresh
    resp_rot = admin_client.post(reverse("documents:electronic_form_rotate_token", args=[form_obj.pk]), follow=True)
    form_obj.refresh_from_db()
    new_tok = form_obj.public_token
    msgs = " ".join(str(m) for m in resp_rot.context["messages"])
    assert new_tok not in msgs
    assert resp_rot.context["token_once"] == new_tok

    resp_refresh = admin_client.get(reverse("documents:electronic_form_detail", args=[form_obj.pk]))
    assert resp_refresh.context["token_once"] is None

    # draft save on public_intake: resume_token_once never appears in messages
    pub_form = _electronic_forms_sec_make_form(tenant_a, admin_user, "draft-msg-check", allow_save_and_resume=True)
    anon = _electronic_forms_sec_client()
    r_draft = anon.post(
        reverse("documents:electronic_form_public_intake", args=[pub_form.public_token]),
        {"f_vendor_name": "Draft Msg", "save_action": "save_draft"},
    )
    resume_tok = r_draft.context["resume_token_once"]
    assert resume_tok
    draft_msgs = " ".join(str(m) for m in r_draft.context["messages"]) if r_draft.context.get("messages") else ""
    assert resume_tok not in draft_msgs

    # Django Admin excludes raw secrets from forms & changelists
    ef_admin = admin.site._registry[ElectronicForm]
    sub_admin = admin.site._registry[ElectronicFormSubmission]
    assert "passcode_hash" in ef_admin.exclude
    assert "public_token" in ef_admin.exclude
    assert "passcode_hash" not in ef_admin.list_display
    assert "public_token" not in ef_admin.list_display
    assert "resume_token_hash" in sub_admin.exclude
    assert "resume_token_hash" not in sub_admin.list_display

    draft_sub, _ = electronic_forms_draft_submission
    su = _electronic_forms_sec_make_superuser(tenant_a, "admin_audit")
    su_client = _electronic_forms_sec_client(su)
    cl_form = su_client.get(reverse("admin:documents_electronicform_changelist")).content.decode("utf-8")
    assert form_obj.public_token not in cl_form
    assert form_obj.passcode_hash not in cl_form

    cl_sub = su_client.get(reverse("admin:documents_electronicformsubmission_changelist")).content.decode("utf-8")
    assert draft_sub.resume_token_hash not in cl_sub


def test_electronic_forms_security_generated_version_file_has_uuid_prefix(
    tenant_a, admin_user, electronic_forms_vendor_form, settings, tmp_path
):
    settings.MEDIA_ROOT = str(tmp_path)
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "UUID Co", "contact_email": "u@co.test", "tax_exempt": False},
    )
    rule_doc = _electronic_forms_sec_make_rule(
        tenant_a, electronic_forms_vendor_form, name="Doc UUID Rule", output_mode="create_document", output_format="html"
    )
    res1 = run_document_rule(rule_doc, sub, actor=admin_user)
    assert res1["ok"] is True
    ver1 = res1["version"]
    assert re.search(rf"[0-9a-f]{{32}}-{re.escape(sub.number)}\.html$", ver1.file.name), ver1.file.name

    rule_ver = _electronic_forms_sec_make_rule(
        tenant_a, electronic_forms_vendor_form, name="Ver UUID Rule", output_mode="create_version", output_format="html"
    )
    res2 = run_document_rule(rule_ver, sub, actor=admin_user)
    assert res2["ok"] is True
    ver2 = res2["version"]
    assert re.search(rf"[0-9a-f]{{32}}-{re.escape(sub.number)}-v1\.1\.html$", ver2.file.name), ver2.file.name


def test_electronic_forms_security_get_on_require_post_routes_returns_405(
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_doc_rule,
    electronic_forms_submission,
):
    client = _electronic_forms_sec_client(admin_user)
    for name in _ELECTRONIC_FORMS_REQUIRE_POST_ROUTES:
        url = _electronic_forms_sec_reverse(
            name,
            form_pk=electronic_forms_vendor_form.pk,
            step_pk=electronic_forms_workflow_step.pk,
            rule_pk=electronic_forms_doc_rule.pk,
            sub_pk=electronic_forms_submission.pk,
        )
        resp = client.get(url)
        assert resp.status_code == 405, f"GET {name} ({url}) returned {resp.status_code}, expected 405"
