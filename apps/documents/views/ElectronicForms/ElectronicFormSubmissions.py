import csv
import hmac
import json
from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.models.Consent import ConsentRecord
from apps.core.utils import write_audit_log
from apps.documents.forms._common import validate_safe_doc_upload
from apps.documents.forms.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmissionForm,
)
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep
from apps.documents.services._ef_audit import record_form_audit
from apps.documents.services.electronic_forms import (
    compute_form_analytics,
    evaluate_conditions,
    extract_fields_list,
    is_submission_step_overdue,
    preload_template_sections,
    run_document_rule,
    run_matching_document_rules,
    validate_submission_payload,
)
from apps.documents.views._common import (
    _csv_safe,
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
    safe_parse_date,
)
from apps.documents.views.ElectronicForms.ElectronicForms import (
    _PASSCODE_LOCKOUT_SECONDS,
    _PASSCODE_MAX_FAILURES,
    _RESUME_REVEAL_KEY,
    _apply_intake_security_headers,
    _attach_field_values,
    _extract_response_from_post,
    _find_uploaded_file,
    _is_form_admin,
    _passcode_fingerprint,
    _passcode_lockout_key,
)

_RESUME_TTL_DAYS = 30
_EDITABLE_SUBMISSION_STATUSES = ("draft", "changes_requested")
_DOC_GEN_INELIGIBLE_STATUSES = ("draft", "rejected", "spam", "withdrawn")
_ALLOWED_STEP_SOURCE_STATUSES = {
    "approve": ("submitted", "pending_approval", "changes_requested"),
    "reject": ("submitted", "pending_approval", "changes_requested"),
    "request_changes": ("submitted", "pending_approval"),
    "complete": ("submitted", "pending_approval", "approved"),
    "withdraw": ("draft", "changes_requested"),
}


def _can_edit_submission(user, sub):
    if sub.status not in _EDITABLE_SUBMISSION_STATUSES or sub.record_declaration_id:
        return False
    return _is_form_admin(user) or (sub.submitter_user_id is not None and sub.submitter_user_id == user.pk)


def _user_can_act_on_step(user, step, sub, *, action=None):
    """Authorize workflow actions against admin override, submitter withdraw, or step assignee."""
    if not user or not user.is_authenticated:
        return False
    if action == "withdraw" and sub.submitter_user_id and sub.submitter_user_id == user.pk:
        return True
    if _is_form_admin(user):
        return True
    if step is None:
        return False
    if step.assignee_user_id and step.assignee_user_id == user.pk:
        return True
    user_role_id = getattr(user, "role_id", None)
    if user_role_id and step.assignee_role_id and step.assignee_role_id == user_role_id:
        return True
    user_org_id = getattr(user, "org_unit_id", None)
    if user_org_id and step.assignee_org_unit_id and step.assignee_org_unit_id == user_org_id:
        return True
    if step.escalation_user_id and step.escalation_user_id == user.pk:
        return True
    if user_role_id and step.escalation_role_id and step.escalation_role_id == user_role_id:
        return True
    return False


def _filter_submission_queryset(request, qs):
    """Shared filter helper for submission list & export using sargable aware datetime bounds."""
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(submitter_name__icontains=q)
            | Q(submitter_email__icontains=q)
            | Q(form__title__icontains=q)
            | Q(form__number__icontains=q)
        )

    form_param, form_id = parse_int_param(request.GET.get("form"))
    if form_id is not None:
        qs = qs.filter(form_id=form_id)

    channel = request.GET.get("submission_channel", "").strip()
    if channel in dict(ElectronicFormSubmission.CHANNEL_CHOICES):
        qs = qs.filter(submission_channel=channel)

    status = request.GET.get("status", "").strip()
    if status in dict(ElectronicFormSubmission.STATUS_CHOICES):
        qs = qs.filter(status=status)

    val_status = request.GET.get("validation_status", "").strip()
    if val_status in dict(ElectronicFormSubmission.VALIDATION_STATUS_CHOICES):
        qs = qs.filter(validation_status=val_status)

    tz = timezone.get_current_timezone()
    date_from_str = request.GET.get("date_from", "").strip()
    date_from = safe_parse_date(date_from_str)
    if date_from:
        qs = qs.filter(created_at__gte=timezone.make_aware(datetime.combine(date_from, time.min), tz))

    date_to_str = request.GET.get("date_to", "").strip()
    date_to = safe_parse_date(date_to_str)
    if date_to:
        qs = qs.filter(created_at__lt=timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz))

    return qs, {
        "q": q,
        "form_param": form_param,
        "form_id": form_id,
        "submission_channel": channel,
        "status": status,
        "validation_status": val_status,
        "date_from": date_from_str,
        "date_to": date_to_str,
    }


def _create_consent_record_if_applicable(sub, actor):
    """Create a core.ConsentRecord ONLY when consent_captured, form.consent_purpose, AND submitter_party exist."""
    if not sub.consent_captured or not sub.form.consent_purpose_id or not sub.submitter_party_id:
        return None
    if sub.consent_record_id:
        return sub.consent_record
    if sub.form.consent_purpose.tenant_id != sub.tenant_id or sub.submitter_party.tenant_id != sub.tenant_id:
        return None
    rec = ConsentRecord.objects.create(
        tenant=sub.tenant,
        party=sub.submitter_party,
        purpose=sub.form.consent_purpose,
        action="granted",
        source="web_form",
        evidence=f"{sub.form.number}/{sub.number}",
        recorded_by=actor if actor and getattr(actor, "is_authenticated", False) else None,
        occurred_at=sub.consent_timestamp or timezone.now(),
    )
    sub.consent_record = rec
    sub.save(update_fields=["consent_record", "updated_at"])
    return rec


@login_required
def electronic_form_submission_list(request):
    qs = documents_scope(
        ElectronicFormSubmission.objects.select_related(
            "form",
            "submitter_user",
            "generated_document",
            "generated_draft",
        ).defer(
            "schema_snapshot_json",
            "response_data_json",
            "computed_values_json",
            "validation_errors_json",
            "step_history_json",
            "notes",
            "resume_token_hash",
            "generated_draft__content",
        ),
        request,
    )
    qs, filters = _filter_submission_queryset(request, qs)

    stats = qs.aggregate(
        total=Count("id"),
        submitted=Count("id", filter=Q(status="submitted")),
        pending_approval=Count("id", filter=Q(status__in=["pending_approval", "changes_requested"])),
        approved=Count("id", filter=Q(status="approved")),
        rejected=Count("id", filter=Q(status="rejected")),
        completed=Count("id", filter=Q(status="completed")),
        invalid=Count("id", filter=Q(validation_status="invalid")),
    )
    page_obj = paginate_queryset(qs.order_by("-created_at", "-id"), request, total_count=stats["total"] or 0)
    forms_qs = ElectronicForm.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("title")

    return render(
        request,
        "documents/electronic_forms/electronic_form_submission/list.html",
        {
            "submissions": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total"] or 0,
            "forms_qs": forms_qs,
            "status_choices": ElectronicFormSubmission.STATUS_CHOICES,
            "channel_choices": ElectronicFormSubmission.CHANNEL_CHOICES,
            "validation_status_choices": ElectronicFormSubmission.VALIDATION_STATUS_CHOICES,
            "stats": stats,
            "is_form_admin": _is_form_admin(request.user),
            "q": filters["q"],
            "form_param": filters["form_param"],
            "submission_channel": filters["submission_channel"],
            "status": filters["status"],
            "validation_status": filters["validation_status"],
            "date_from": filters["date_from"],
            "date_to": filters["date_to"],
        },
    )


@login_required
def electronic_form_submission_create(request):
    if request.method == "POST":
        form = ElectronicFormSubmissionForm(request.POST, request.FILES, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                sub = form.save(commit=False)
                sub.tenant = request.tenant
                sub.submitter_user = request.user
                sub.form_version_snapshot = sub.form.version_number
                sub.schema_snapshot_json = sub.form.field_list
                now = timezone.now()
                sub.submitted_at = now
                if sub.consent_captured:
                    sub.consent_timestamp = now
                sub.ip_address = request.META.get("REMOTE_ADDR") or None
                sub.user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:255]

                val_result = validate_submission_payload(
                    sub.form.field_list,
                    sub.form.logic_rules_json or [],
                    sub.response_data_json,
                    uploaded_file=sub.uploaded_attachment or None,
                )
                computed_payload = dict(val_result["computed_values"])
                if val_result["skipped_fields"]:
                    computed_payload["skipped_fields"] = val_result["skipped_fields"]
                sub.computed_values_json = computed_payload
                sub.validation_status = val_result["validation_status"]
                sub.validation_errors_json = val_result["errors"]
                sub.total_visible_fields = val_result["total_visible_fields"]
                sub.answered_fields_count = val_result["answered_fields_count"]
                sub.field_completion_pct = val_result["field_completion_pct"]
                sub.completion_seconds = None
                sub.submission_hash = sub.compute_submission_hash()

                first_step = (
                    FormWorkflowStep.objects.filter(tenant=request.tenant, form=sub.form, is_active=True)
                    .order_by("step_order", "id")
                    .first()
                )
                if first_step:
                    sub.status = "pending_approval"
                    sub.current_step_order = first_step.step_order
                    sub.step_history_json = [
                        {
                            "step_order": first_step.step_order,
                            "step_name": first_step.name,
                            "action": "entered",
                            "actor": request.user.username,
                            "entered_at": now.isoformat(),
                        }
                    ]
                else:
                    sub.status = "submitted"
                sub.save()
                _create_consent_record_if_applicable(sub, request.user)
                ElectronicForm.objects.filter(tenant=request.tenant, pk=sub.form_id).update(
                    start_count=F("start_count") + 1,
                    submission_count=F("submission_count") + 1,
                )
                write_audit_log(
                    request.user,
                    sub,
                    "submit",
                    {"detail": f"Created submission {sub.number} for {sub.form.number}"},
                    tenant=request.tenant,
                )
                record_form_audit(
                    request,
                    tenant=request.tenant,
                    action_type="form_submitted",
                    details={"form_number": sub.form.number, "submission_number": sub.number, "channel": sub.submission_channel},
                )
                triggers = ("on_submit", "on_validation_pass") if sub.validation_status == "valid" else ("on_submit",)
                run_matching_document_rules(sub, "on_submit", trigger_events=triggers, actor=request.user, request=request)
            if sub.validation_status == "invalid":
                messages.warning(
                    request,
                    f"Submission {sub.number} recorded with {len(sub.validation_errors_json or [])} validation error(s).",
                )
            else:
                messages.success(request, f"Submission {sub.number} recorded.")
            return redirect("documents:electronic_form_submission_detail", pk=sub.pk)
    else:
        initial = {}
        _, init_form_id = parse_int_param(request.GET.get("form"))
        if init_form_id is not None:
            initial["form"] = init_form_id
        initial["submission_channel"] = "internal_staff"
        form = ElectronicFormSubmissionForm(initial=initial, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/electronic_form_submission/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New Form Submission",
            "cancel_url": reverse("documents:electronic_form_submission_list"),
        },
    )


@login_required
def electronic_form_submission_detail(request, pk):
    obj = documents_object(
        request,
        ElectronicFormSubmission,
        pk,
        select_related=(
            "form",
            "submitter_user",
            "submitter_party",
            "consent_record",
            "kiosk_device",
            "generated_draft",
            "generated_document",
            "generated_version",
            "approval_workflow",
            "process_instance",
            "record_declaration",
        ),
    )

    reveal = request.session.pop(_RESUME_REVEAL_KEY, None)
    resume_token_once = None
    if isinstance(reveal, dict) and reveal.get("pk") == obj.pk:
        resume_token_once = reveal.get("token")

    schema_fields = extract_fields_list(obj.schema_snapshot_json) or obj.form.field_list
    skipped_set = set()
    if isinstance(obj.computed_values_json, dict) and isinstance(obj.computed_values_json.get("skipped_fields"), list):
        skipped_set = set(obj.computed_values_json["skipped_fields"])
    resp_data = obj.response_data_json if isinstance(obj.response_data_json, dict) else {}

    seen_keys = set()
    response_items = []
    for f in schema_fields:
        key = f.get("key")
        if not key or f.get("type") == "heading":
            continue
        seen_keys.add(key)
        response_items.append(
            {
                "key": key,
                "label": f.get("label", key),
                "value": resp_data.get(key, ""),
                "skipped": key in skipped_set,
            }
        )
    for k, v in resp_data.items():
        if k not in seen_keys:
            response_items.append({"key": k, "label": k, "value": v, "skipped": False})

    computed_items = [
        {"key": k, "value": v}
        for k, v in (obj.computed_values_json or {}).items()
        if k != "skipped_fields"
    ]

    active_step = None
    if obj.current_step_order:
        active_step = (
            FormWorkflowStep.objects.filter(
                tenant=request.tenant,
                form=obj.form,
                step_order=obj.current_step_order,
                is_active=True,
            )
            .select_related("assignee_user", "assignee_role", "assignee_org_unit", "escalation_user", "escalation_role")
            .first()
        )
    overdue = is_submission_step_overdue(obj, active_step)

    doc_rules = list(
        FormDocumentRule.objects.filter(tenant=request.tenant, form=obj.form, is_active=True)
        .defer("field_mapping_json", "conditional_sections_json", "metadata_mapping_json", "notes")
        .order_by("priority", "id")
    )
    matching_rules = [r for r in doc_rules if not r.condition_json or evaluate_conditions(r.condition_json, resp_data)]

    is_self_submitter = bool(obj.submitter_user_id and obj.submitter_user_id == request.user.pk)
    candidate_actions = [
        ("approve", "Approve / Advance", "btn-primary"),
        ("request_changes", "Request Changes", "btn-outline"),
        ("reject", "Reject", "btn-danger"),
        ("complete", "Mark Completed", "btn-outline"),
        ("withdraw", "Withdraw Draft", "btn-outline"),
    ]
    step_actions = []
    for action_val, action_label, btn_cls in candidate_actions:
        if obj.status not in _ALLOWED_STEP_SOURCE_STATUSES[action_val]:
            continue
        if action_val in ("approve", "complete") and is_self_submitter:
            continue
        if not _user_can_act_on_step(request.user, active_step, obj, action=action_val):
            continue
        step_actions.append((action_val, action_label, btn_cls))

    return render(
        request,
        "documents/electronic_forms/electronic_form_submission/detail.html",
        {
            "obj": obj,
            "schema_fields": schema_fields,
            "response_items": response_items,
            "computed_items": computed_items,
            "validation_errors": obj.validation_errors_json or [],
            "step_history": obj.step_history_json or [],
            "active_step": active_step,
            "is_step_overdue": overdue,
            "integrity_valid": obj.verify_integrity(),
            "resume_token_once": resume_token_once,
            "matching_rules": matching_rules,
            "doc_rules": doc_rules,
            "step_actions": step_actions,
            "can_edit_submission": _can_edit_submission(request.user, obj),
            "can_generate_doc": _is_form_admin(request.user) and obj.status not in _DOC_GEN_INELIGIBLE_STATUSES,
            "is_form_admin": _is_form_admin(request.user),
        },
    )


@login_required
def electronic_form_submission_edit(request, pk):
    obj = documents_object(request, ElectronicFormSubmission, pk, select_related=("form",))
    if not _can_edit_submission(request.user, obj):
        messages.error(
            request,
            "Only draft or changes-requested submissions without a record declaration can be edited by the submitter or a tenant admin.",
        )
        return redirect("documents:electronic_form_submission_detail", pk=obj.pk)
    if request.method == "POST":
        form = ElectronicFormSubmissionForm(request.POST, request.FILES, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                sub = form.save(commit=False)
                if sub.consent_captured and not sub.consent_timestamp:
                    sub.consent_timestamp = timezone.now()
                val_result = validate_submission_payload(
                    sub.schema_snapshot_json or sub.form.field_list,
                    sub.form.logic_rules_json or [],
                    sub.response_data_json,
                    uploaded_file=sub.uploaded_attachment or None,
                )
                computed_payload = dict(val_result["computed_values"])
                if val_result["skipped_fields"]:
                    computed_payload["skipped_fields"] = val_result["skipped_fields"]
                sub.computed_values_json = computed_payload
                sub.validation_status = val_result["validation_status"]
                sub.validation_errors_json = val_result["errors"]
                sub.total_visible_fields = val_result["total_visible_fields"]
                sub.answered_fields_count = val_result["answered_fields_count"]
                sub.field_completion_pct = val_result["field_completion_pct"]
                if sub.status != "draft":
                    sub.submission_hash = sub.compute_submission_hash()
                sub.save()
                _create_consent_record_if_applicable(sub, request.user)
                write_audit_log(
                    request.user,
                    sub,
                    "update",
                    {"detail": f"Updated submission {sub.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Submission {sub.number} updated.")
            return redirect("documents:electronic_form_submission_detail", pk=sub.pk)
    else:
        form = ElectronicFormSubmissionForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/electronic_form_submission/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:electronic_form_submission_detail", args=[obj.pk]),
        },
    )


@tenant_admin_required
@require_POST
def electronic_form_submission_delete(request, pk):
    obj = documents_object(request, ElectronicFormSubmission, pk)
    number = obj.number
    form_id = obj.form_id
    was_counted = obj.status != "draft"
    with transaction.atomic():
        write_audit_log(
            request.user,
            obj,
            "delete",
            {"detail": f"Deleted submission {number}"},
            tenant=request.tenant,
        )
        obj.delete()
        if was_counted:
            ElectronicForm.objects.filter(tenant=request.tenant, pk=form_id).update(
                submission_count=Case(
                    When(submission_count__gt=0, then=F("submission_count") - 1),
                    default=Value(0),
                    output_field=IntegerField(),
                )
            )
    messages.success(request, f"Submission {number} deleted.")
    return redirect("documents:electronic_form_submission_list")


@login_required
@require_POST
def electronic_form_submission_step_action(request, pk):
    action = (request.POST.get("decision") or "").strip()
    comment = (request.POST.get("comment") or "").strip()[:500]
    if action not in _ALLOWED_STEP_SOURCE_STATUSES:
        messages.error(request, "Invalid workflow decision.")
        return redirect("documents:electronic_form_submission_detail", pk=pk)

    with transaction.atomic():
        obj = get_object_or_404(
            ElectronicFormSubmission.objects.select_for_update().select_related("form"),
            pk=pk,
            tenant=request.tenant,
        )
        if obj.status not in _ALLOWED_STEP_SOURCE_STATUSES[action]:
            messages.error(request, f"Action '{action}' is not allowed when status is {obj.get_status_display()}.")
            return redirect("documents:electronic_form_submission_detail", pk=pk)

        if action in ("approve", "complete") and obj.submitter_user_id and obj.submitter_user_id == request.user.pk:
            messages.error(request, "You cannot approve or complete your own submission.")
            return redirect("documents:electronic_form_submission_detail", pk=pk)

        now = timezone.now()
        history = list(obj.step_history_json or [])
        current_step = (
            FormWorkflowStep.objects.filter(
                tenant=request.tenant,
                form=obj.form,
                step_order=obj.current_step_order,
                is_active=True,
            ).first()
            if obj.current_step_order
            else None
        )
        if not _user_can_act_on_step(request.user, current_step, obj, action=action):
            messages.error(request, "You are not authorized to perform this workflow action.")
            return redirect("documents:electronic_form_submission_detail", pk=pk)

        entry = {
            "step_order": obj.current_step_order,
            "step_name": current_step.name if current_step else "Submission",
            "action": action,
            "actor": request.user.username,
            "comment": comment,
            "at": now.isoformat(),
        }

        if action == "approve":
            next_step = None
            if current_step and current_step.on_approve_action == "jump_to_step" and current_step.on_approve_target_step:
                next_step = FormWorkflowStep.objects.filter(
                    tenant=request.tenant, form=obj.form, step_order=current_step.on_approve_target_step, is_active=True
                ).first()
            elif current_step and current_step.on_approve_action in ("complete", "generate_document", "launch_process"):
                next_step = None
            else:
                next_step = (
                    FormWorkflowStep.objects.filter(
                        tenant=request.tenant, form=obj.form, is_active=True, step_order__gt=obj.current_step_order
                    )
                    .order_by("step_order", "id")
                    .first()
                )
            history.append(entry)
            if next_step:
                obj.status = "pending_approval"
                obj.current_step_order = next_step.step_order
                history.append(
                    {"step_order": next_step.step_order, "step_name": next_step.name, "action": "entered", "entered_at": now.isoformat()}
                )
            else:
                obj.status = "approved"
                obj.completed_at = now
                obj.current_step_order = 0
            obj.step_history_json = history
            obj.save(update_fields=["status", "current_step_order", "step_history_json", "completed_at", "updated_at"])

            triggers = ("on_step_approved", "on_approval_complete") if obj.status == "approved" else ("on_step_approved",)
            run_matching_document_rules(obj, "on_step_approved", trigger_events=triggers, actor=request.user, request=request)
            write_audit_log(request.user, obj, "approve", {"detail": f"Approved {obj.number}", "comment": comment}, tenant=request.tenant)
            record_form_audit(request, tenant=request.tenant, action_type="form_step_approved", details={"submission_number": obj.number, "comment": comment})
            messages.success(request, f"Submission {obj.number} approved/advanced.")

        elif action == "reject":
            history.append(entry)
            target_step = None
            if current_step and current_step.on_reject_action == "return_to_step" and current_step.on_reject_target_step:
                target_step = FormWorkflowStep.objects.filter(
                    tenant=request.tenant,
                    form=obj.form,
                    step_order=current_step.on_reject_target_step,
                    is_active=True,
                ).first()
            if target_step is not None:
                obj.status = "pending_approval"
                obj.current_step_order = target_step.step_order
                history.append({"step_order": target_step.step_order, "step_name": target_step.name, "action": "returned", "entered_at": now.isoformat()})
            elif current_step and current_step.on_reject_action in ("return_to_submitter", "return_to_step"):
                obj.status = "changes_requested"
            else:
                obj.status = "rejected"
                obj.completed_at = now
            obj.step_history_json = history
            obj.save(update_fields=["status", "current_step_order", "step_history_json", "completed_at", "updated_at"])
            write_audit_log(request.user, obj, "reject", {"detail": f"Rejected {obj.number}", "comment": comment}, tenant=request.tenant)
            record_form_audit(request, tenant=request.tenant, action_type="form_step_rejected", details={"submission_number": obj.number, "comment": comment})
            messages.warning(request, f"Submission {obj.number} updated ({obj.get_status_display()}).")

        elif action == "request_changes":
            obj.status = "changes_requested"
            history.append(entry)
            obj.step_history_json = history
            obj.save(update_fields=["status", "step_history_json", "updated_at"])
            write_audit_log(request.user, obj, "update", {"detail": f"Requested changes on {obj.number}", "comment": comment}, tenant=request.tenant)
            messages.info(request, f"Changes requested on {obj.number}.")

        elif action == "complete":
            obj.status = "completed"
            obj.completed_at = now
            obj.current_step_order = 0
            history.append(entry)
            obj.step_history_json = history
            obj.save(update_fields=["status", "current_step_order", "step_history_json", "completed_at", "updated_at"])
            write_audit_log(request.user, obj, "update", {"detail": f"Completed {obj.number}"}, tenant=request.tenant)
            messages.success(request, f"Submission {obj.number} marked completed.")

        elif action == "withdraw":
            obj.status = "withdrawn"
            obj.completed_at = now
            history.append(entry)
            obj.step_history_json = history
            obj.save(update_fields=["status", "step_history_json", "completed_at", "updated_at"])
            write_audit_log(request.user, obj, "update", {"detail": f"Withdrew {obj.number}"}, tenant=request.tenant)
            messages.info(request, f"Submission {obj.number} withdrawn.")

    return redirect("documents:electronic_form_submission_detail", pk=pk)


@tenant_admin_required
@require_POST
def electronic_form_submission_generate_doc(request, pk):
    obj = documents_object(request, ElectronicFormSubmission, pk, select_related=("form",))
    if obj.status in _DOC_GEN_INELIGIBLE_STATUSES:
        messages.error(request, f"Cannot generate documents for submissions in status '{obj.get_status_display()}'.")
        return redirect("documents:electronic_form_submission_detail", pk=obj.pk)

    _, rule_id = parse_int_param(request.POST.get("rule_id"))
    if rule_id is not None:
        rule = get_object_or_404(
            FormDocumentRule.objects.select_related(
                "template",
                "target_folder",
                "target_document",
                "metadata_schema",
                "retention_schedule",
                "process_definition",
            ),
            pk=rule_id,
            tenant=request.tenant,
            form=obj.form,
        )
        rules = [rule]
    else:
        rules = list(
            FormDocumentRule.objects.filter(tenant=request.tenant, form=obj.form, is_active=True)
            .select_related("template", "target_folder", "target_document", "metadata_schema", "retention_schedule", "process_definition")
            .order_by("priority", "id")
        )

    sections_by_tpl = preload_template_sections(obj.tenant, rules)
    results = []
    for r in rules:
        if r.output_mode == "create_draft" and obj.generated_draft_id:
            results.append({"ok": True, "skipped": True, "reason": "Draft already generated for this submission."})
            continue
        if r.output_mode == "create_document" and obj.generated_document_id:
            results.append({"ok": True, "skipped": True, "reason": "Repository document already generated for this submission."})
            continue
        if r.auto_declare_record and obj.record_declaration_id and r.output_mode == "populate_metadata_only":
            results.append({"ok": True, "skipped": True, "reason": "Record already declared for this submission."})
            continue
        results.append(run_document_rule(r, obj, actor=request.user, request=request, preloaded_sections=sections_by_tpl))

    created_count = sum(1 for r in results if r.get("ok") and not r.get("skipped"))
    if created_count:
        write_audit_log(
            request.user,
            obj,
            "generate",
            {"detail": f"Ran {len(results)} document rule(s) on {obj.number}; {created_count} generated"},
            tenant=request.tenant,
        )
        messages.success(request, f"Executed {created_count} document generation rule(s).")
    else:
        reason = results[0].get("reason") if results else "No active document generation rules configured."
        messages.info(request, f"No documents generated: {reason}")
    return redirect("documents:electronic_form_submission_detail", pk=obj.pk)


@never_cache
def electronic_form_submission_resume(request, token):
    """Token-gated save-and-resume draft flow using SHA-256 hashed resume_token_hash."""
    digest = ElectronicFormSubmission.hash_resume_token(token)
    obj = (
        ElectronicFormSubmission.objects.select_related("tenant", "form", "form__consent_purpose", "form__owner", "submitter_party")
        .filter(
            resume_token_hash=digest,
            status="draft",
            form__allow_save_and_resume=True,
            form__allow_web_intake=True,
            form__status="published",
        )
        .first()
    )
    if obj is None:
        raise Http404("Draft resume link not found or expired.")
    now = timezone.now()
    if obj.created_at and now > obj.created_at + timedelta(days=_RESUME_TTL_DAYS):
        raise Http404("Draft resume link has expired.")
    if not obj.form.allow_anonymous_public:
        if not request.user.is_authenticated or getattr(request.user, "tenant_id", None) != obj.tenant_id:
            raise Http404("Draft resume link not found or expired.")

    form_obj = obj.form
    fields = extract_fields_list(obj.schema_snapshot_json) or form_obj.field_list
    logic_rules = form_obj.logic_rules_json or []
    theme_config = form_obj.theme_config_json or {}
    window_closed = not form_obj.is_within_window(now=now)
    ip_addr = request.META.get("REMOTE_ADDR") or None

    unlock_key = f"_ef_unlock_{form_obj.pk}"
    current_fp = _passcode_fingerprint(form_obj)
    stored_fp = request.session.get(unlock_key)
    is_unlocked = bool(
        isinstance(stored_fp, str) and current_fp and hmac.compare_digest(stored_fp, current_fp)
    )
    passcode_required = bool(form_obj.require_passcode and form_obj.has_passcode and not is_unlocked)
    passcode_error = ""
    http_status = 200

    if request.method == "POST" and passcode_required and request.POST.get("_gate") == "passcode":
        lock_key = _passcode_lockout_key(form_obj.pk, ip_addr)
        fail_count = cache.get(lock_key, 0) or 0
        if fail_count >= _PASSCODE_MAX_FAILURES:
            passcode_error = "Too many failed passcode attempts. Try again in 15 minutes."
            http_status = 429
            record_form_audit(
                request,
                tenant=obj.tenant,
                action_type="form_submitted",
                is_success=False,
                failure_reason="passcode_lockout",
                actor_override=None,
                details={"event": "passcode_lockout", "form_number": form_obj.number, "resume": True},
            )
        else:
            raw_code = request.POST.get("passcode", "")
            if form_obj.check_passcode(raw_code):
                cache.delete(lock_key)
                request.session[unlock_key] = current_fp
                passcode_required = False
            else:
                new_count = fail_count + 1
                cache.set(lock_key, new_count, timeout=_PASSCODE_LOCKOUT_SECONDS)
                if new_count >= _PASSCODE_MAX_FAILURES:
                    passcode_error = "Too many failed passcode attempts. Try again in 15 minutes."
                    http_status = 429
                    reason = "passcode_lockout"
                else:
                    passcode_error = "Invalid passcode."
                    reason = "passcode_invalid"
                record_form_audit(
                    request,
                    tenant=obj.tenant,
                    action_type="form_submitted",
                    is_success=False,
                    failure_reason=reason,
                    actor_override=None,
                    details={"event": reason, "form_number": form_obj.number, "resume": True, "attempts": new_count},
                )

    cap_reached = False
    rate_limited = False
    validation_errors = []
    submitted_values = dict(obj.response_data_json or {})
    consent_checked = bool(obj.consent_captured)
    resumed_ok = False
    submitted_ok = False
    submission_ref = obj.number

    if (
        request.method == "POST"
        and not passcode_required
        and request.POST.get("_gate") != "passcode"
        and not window_closed
    ):
        submitted_values = _extract_response_from_post(request, fields)
        uploaded_file = _find_uploaded_file(request, fields)
        save_action = request.POST.get("save_action", "submit")
        last_field = (request.POST.get("last_field_interacted") or "")[:80]
        consent_checked = request.POST.get("consent_captured") in ("on", "true", "1", "yes") or bool(obj.consent_captured)
        if uploaded_file is not None:
            try:
                validate_safe_doc_upload(uploaded_file)
            except ValidationError as exc:
                validation_errors.append({"field": "uploaded_attachment", "code": "upload", "message": " ".join(exc.messages)})

        is_draft = save_action == "save_draft"
        val_result = validate_submission_payload(fields, logic_rules, submitted_values, uploaded_file=uploaded_file)
        if not is_draft:
            if form_obj.consent_required and not consent_checked:
                validation_errors.append({"field": "consent_captured", "code": "consent", "message": "Consent is required to submit this form."})
            validation_errors.extend(val_result["errors"])

        if not validation_errors:
            with transaction.atomic():
                locked_form = ElectronicForm.objects.select_for_update().get(pk=form_obj.pk, tenant=obj.tenant)
                sub = ElectronicFormSubmission.objects.select_for_update().get(pk=obj.pk, tenant=obj.tenant)
                if sub.status != "draft":
                    raise Http404("Draft resume link not found or expired.")

                if not is_draft:
                    if locked_form.max_submissions is not None:
                        locked_count = ElectronicFormSubmission.objects.filter(
                            tenant=locked_form.tenant,
                            form=locked_form,
                        ).exclude(status__in=["draft", "spam", "withdrawn"]).count()
                        if locked_count >= locked_form.max_submissions:
                            cap_reached = True
                    if not cap_reached:
                        one_hour_ago = now - timedelta(hours=1)
                        locked_rate_qs = ElectronicFormSubmission.objects.filter(
                            tenant=locked_form.tenant,
                            form=locked_form,
                            created_at__gte=one_hour_ago,
                        ).exclude(pk=sub.pk)
                        locked_rate_qs = (
                            locked_rate_qs.filter(ip_address=ip_addr)
                            if ip_addr
                            else locked_rate_qs.filter(ip_address__isnull=True)
                        )
                        if locked_rate_qs.count() >= locked_form.rate_limit_per_hour:
                            rate_limited = True

                if not cap_reached and not rate_limited:
                    sub.response_data_json = submitted_values
                    computed_payload = dict(val_result["computed_values"])
                    if val_result["skipped_fields"]:
                        computed_payload["skipped_fields"] = val_result["skipped_fields"]
                    sub.computed_values_json = computed_payload
                    sub.validation_status = val_result["validation_status"]
                    sub.validation_errors_json = val_result["errors"]
                    sub.total_visible_fields = val_result["total_visible_fields"]
                    sub.answered_fields_count = val_result["answered_fields_count"]
                    sub.field_completion_pct = val_result["field_completion_pct"]
                    if last_field:
                        sub.last_field_interacted = last_field
                    if consent_checked and not sub.consent_captured:
                        sub.consent_captured = True
                        sub.consent_timestamp = now
                    if uploaded_file is not None:
                        sub.uploaded_attachment = uploaded_file

                    actor = (
                        request.user
                        if request.user.is_authenticated and getattr(request.user, "tenant_id", None) == sub.tenant_id
                        else None
                    )
                    if is_draft:
                        sub.save()
                        record_form_audit(
                            request,
                            tenant=sub.tenant,
                            action_type="edited",
                            actor_override=actor,
                            fallback_email=sub.submitter_email,
                            details={"event": "draft_resumed", "form_number": locked_form.number, "submission_number": sub.number},
                        )
                        resumed_ok = True
                    else:
                        first_step = (
                            FormWorkflowStep.objects.filter(tenant=sub.tenant, form=locked_form, is_active=True)
                            .order_by("step_order", "id")
                            .first()
                        )
                        sub.status = "pending_approval" if first_step else "submitted"
                        sub.submitted_at = now
                        sub.completion_seconds = sub.compute_completion_seconds()
                        sub.submission_hash = sub.compute_submission_hash()
                        sub.clear_resume_token()
                        if first_step:
                            sub.current_step_order = first_step.step_order
                            sub.step_history_json = [
                                {"step_order": first_step.step_order, "step_name": first_step.name, "action": "entered", "entered_at": now.isoformat()}
                            ]
                        sub.save()
                        _create_consent_record_if_applicable(sub, actor)
                        ElectronicForm.objects.filter(tenant=locked_form.tenant, pk=locked_form.pk).update(
                            submission_count=F("submission_count") + 1
                        )
                        record_form_audit(
                            request,
                            tenant=sub.tenant,
                            action_type="form_submitted",
                            actor_override=actor,
                            fallback_email=sub.submitter_email,
                            details={"form_number": locked_form.number, "submission_number": sub.number, "resumed": True},
                        )
                        triggers = ("on_submit", "on_validation_pass") if sub.validation_status == "valid" else ("on_submit",)
                        run_matching_document_rules(sub, "on_submit", trigger_events=triggers, actor=actor, request=request)
                        submitted_ok = True
                    obj = sub

    response = render(
        request,
        "documents/electronic_forms/electronic_form_submission/resume.html",
        {
            "obj": obj,
            "form_obj": form_obj,
            "fields": _attach_field_values(fields, submitted_values),
            "logic_rules": logic_rules,
            "theme_config": theme_config,
            "submitted_values": submitted_values,
            "consent_captured": consent_checked,
            "validation_errors": validation_errors,
            "passcode_required": passcode_required,
            "passcode_error": passcode_error,
            "window_closed": window_closed,
            "cap_reached": cap_reached,
            "rate_limited": rate_limited,
            "resumed_ok": resumed_ok,
            "submitted_ok": submitted_ok,
            "submission_ref": submission_ref,
        },
        status=http_status,
    )
    return _apply_intake_security_headers(response)


@login_required
def form_approval_inbox(request):
    qs = documents_scope(
        ElectronicFormSubmission.objects.filter(status__in=["pending_approval", "changes_requested"])
        .select_related("form", "submitter_user")
        .defer(
            "schema_snapshot_json",
            "response_data_json",
            "computed_values_json",
            "validation_errors_json",
            "notes",
            "resume_token_hash",
        ),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(form__title__icontains=q)
            | Q(submitter_name__icontains=q)
            | Q(submitter_email__icontains=q)
        )

    form_param, form_id = parse_int_param(request.GET.get("form"))
    if form_id is not None:
        qs = qs.filter(form_id=form_id)

    status = request.GET.get("status", "").strip()
    if status in ("pending_approval", "changes_requested"):
        qs = qs.filter(status=status)

    counts = qs.aggregate(
        total=Count("id"),
        pending_count=Count("id", filter=Q(status="pending_approval")),
        changes_requested_count=Count("id", filter=Q(status="changes_requested")),
    )
    page_obj = paginate_queryset(qs.order_by("submitted_at", "id"), request, total_count=counts["total"] or 0)

    # Batch-load active steps for the displayed page (zero N+1)
    page_rows = list(page_obj.object_list)
    form_ids = {s.form_id for s in page_rows}
    step_map = {}
    if form_ids:
        for st in (
            FormWorkflowStep.objects.filter(tenant=request.tenant, form_id__in=form_ids, is_active=True)
            .only("id", "form_id", "step_order", "name", "sla_hours", "step_type", "assignment_mode")
        ):
            step_map[(st.form_id, st.step_order)] = st

    now = timezone.now()
    queue = []
    overdue_count = 0
    for s in page_rows:
        step = step_map.get((s.form_id, s.current_step_order))
        overdue = is_submission_step_overdue(s, step, now=now)
        if overdue:
            overdue_count += 1
        queue.append({"submission": s, "step": step, "is_overdue": overdue})

    forms_qs = ElectronicForm.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("title")
    inbox_status_choices = (
        ("pending_approval", "Pending Approval"),
        ("changes_requested", "Changes Requested"),
    )

    return render(
        request,
        "documents/electronic_forms/approval_inbox/list.html",
        {
            "queue": queue,
            "page_obj": page_obj,
            "total_count": counts["total"] or 0,
            "forms_qs": forms_qs,
            "status_choices": inbox_status_choices,
            "overdue_count": overdue_count,
            "pending_count": counts["pending_count"] or 0,
            "changes_requested_count": counts["changes_requested_count"] or 0,
            "q": q,
            "form_param": form_param,
            "status": status,
        },
    )


@login_required
def electronic_form_analytics(request):
    forms_qs = ElectronicForm.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("title")
    form_param, form_id = parse_int_param(request.GET.get("form"))
    selected_form = None
    if form_id is not None:
        selected_form = (
            ElectronicForm.objects.filter(tenant=request.tenant, pk=form_id)
            .only("id", "number", "title", "view_count", "start_count", "submission_count")
            .first()
        )

    date_from_str = request.GET.get("date_from", "").strip()
    date_to_str = request.GET.get("date_to", "").strip()
    date_from = safe_parse_date(date_from_str)
    date_to = safe_parse_date(date_to_str)

    analytics = compute_form_analytics(
        request.tenant,
        form=selected_form,
        date_from=date_from,
        date_to=date_to,
    )
    return render(
        request,
        "documents/electronic_forms/analytics/index.html",
        {
            "analytics": analytics,
            "forms_qs": forms_qs,
            "selected_form": selected_form,
            "date_from": date_from_str,
            "date_to": date_to_str,
            "channel_rows": analytics["channel_rows"],
            "status_rows": analytics["status_rows"],
            "field_completion_rows": analytics["field_completion_rows"],
            "dropoff_rows": analytics["dropoff_rows"],
            "trend_rows": analytics["trend_rows"],
            "form_param": form_param,
            "is_form_admin": _is_form_admin(request.user),
        },
    )


@tenant_admin_required
def electronic_form_submission_export(request):
    fmt = (request.GET.get("format") or "csv").strip().lower()
    qs = documents_scope(
        ElectronicFormSubmission.objects.select_related("form")
        .defer(
            "schema_snapshot_json",
            "computed_values_json",
            "validation_errors_json",
            "step_history_json",
            "notes",
            "resume_token_hash",
        )
        .order_by("-created_at", "-id"),
        request,
    )
    qs, filters = _filter_submission_queryset(request, qs)
    qs = qs[:2000]

    audit_target = None
    if filters["form_id"] is not None:
        audit_target = ElectronicForm.objects.filter(tenant=request.tenant, pk=filters["form_id"]).first()
    if audit_target is not None:
        write_audit_log(
            request.user,
            audit_target,
            "export",
            {"detail": f"Exported submissions ({fmt}) for {audit_target.number}", "filters": {k: v for k, v in filters.items() if v}},
            tenant=request.tenant,
        )
    elif request.tenant is not None:
        write_audit_log(
            request.user,
            request.tenant,
            "export",
            {"detail": f"Exported form submissions ({fmt})", "filters": {k: v for k, v in filters.items() if v}},
            tenant=request.tenant,
        )
    record_form_audit(
        request,
        tenant=request.tenant,
        action_type="downloaded",
        details={"event": "export", "format": fmt, "filters": {k: v for k, v in filters.items() if v}},
    )

    if fmt == "json":
        payload = [
            {
                "number": s.number,
                "form_number": s.form.number,
                "form_title": s.form.title,
                "channel": s.submission_channel,
                "status": s.status,
                "validation_status": s.validation_status,
                "submitter_name": s.submitter_name,
                "submitter_email": s.submitter_email,
                "completion_seconds": s.completion_seconds,
                "field_completion_pct": str(s.field_completion_pct) if s.field_completion_pct is not None else None,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
                "response_data": s.response_data_json,
            }
            for s in qs.iterator(chunk_size=200)
        ]
        response = HttpResponse(json.dumps(payload, indent=2, default=str), content_type="application/json")
        response["Content-Disposition"] = 'attachment; filename="form_submissions.json"'
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="form_submissions.csv"'
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    writer = csv.writer(response)
    writer.writerow(
        [
            "Number",
            "Form Number",
            "Form Title",
            "Channel",
            "Status",
            "Validation",
            "Submitter Name",
            "Submitter Email",
            "Completion Seconds",
            "Field Completion %",
            "Submitted At",
            "Response JSON",
        ]
    )
    for s in qs.iterator(chunk_size=200):
        writer.writerow(
            [
                _csv_safe(s.number),
                _csv_safe(s.form.number),
                _csv_safe(s.form.title),
                _csv_safe(s.submission_channel),
                _csv_safe(s.status),
                _csv_safe(s.validation_status),
                _csv_safe(s.submitter_name),
                _csv_safe(s.submitter_email),
                _csv_safe(s.completion_seconds),
                _csv_safe(s.field_completion_pct),
                _csv_safe(s.submitted_at.isoformat() if s.submitted_at else ""),
                _csv_safe(json.dumps(s.response_data_json, sort_keys=True, default=str)),
            ]
        )
    return response
