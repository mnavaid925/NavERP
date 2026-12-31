import csv
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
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
from apps.documents.services.electronic_forms import (
    compute_form_analytics,
    evaluate_conditions,
    extract_fields_list,
    is_submission_step_overdue,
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
from apps.documents.views.ElectronicForms._audit import record_form_audit
from apps.documents.views.ElectronicForms.ElectronicForms import (
    _RESUME_REVEAL_KEY,
    _attach_field_values,
    _extract_response_from_post,
    _find_uploaded_file,
)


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
        ),
        request,
    )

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

    date_from_str = request.GET.get("date_from", "").strip()
    date_from = safe_parse_date(date_from_str)
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)

    date_to_str = request.GET.get("date_to", "").strip()
    date_to = safe_parse_date(date_to_str)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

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
            "q": q,
            "form_param": form_param,
            "submission_channel": channel,
            "status": status,
            "validation_status": val_status,
            "date_from": date_from_str,
            "date_to": date_to_str,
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
                ElectronicForm.objects.filter(pk=sub.form_id).update(submission_count=F("submission_count") + 1)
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
                run_matching_document_rules(sub, "on_submit", actor=request.user, request=request)
                if sub.validation_status == "valid":
                    run_matching_document_rules(sub, "on_validation_pass", actor=request.user, request=request)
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
            .select_related("assignee_user", "assignee_role", "assignee_org_unit")
            .first()
        )
    overdue = is_submission_step_overdue(obj, active_step)

    doc_rules = list(
        FormDocumentRule.objects.filter(tenant=request.tenant, form=obj.form, is_active=True)
        .select_related("template")
        .order_by("priority", "id")
    )
    matching_rules = [r for r in doc_rules if not r.condition_json or evaluate_conditions(r.condition_json, resp_data)]

    step_actions = []
    if obj.status in ("submitted", "pending_approval", "changes_requested"):
        step_actions = [
            ("approve", "Approve / Advance", "btn-primary"),
            ("request_changes", "Request Changes", "btn-outline"),
            ("reject", "Reject", "btn-danger"),
            ("complete", "Mark Completed", "btn-outline"),
        ]
    elif obj.status == "draft":
        step_actions = [("withdraw", "Withdraw Draft", "btn-outline")]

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
        },
    )


@login_required
def electronic_form_submission_edit(request, pk):
    obj = documents_object(request, ElectronicFormSubmission, pk, select_related=("form",))
    if request.method == "POST":
        form = ElectronicFormSubmissionForm(request.POST, request.FILES, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                sub = form.save(commit=False)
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
    with transaction.atomic():
        write_audit_log(
            request.user,
            obj,
            "delete",
            {"detail": f"Deleted submission {number}"},
            tenant=request.tenant,
        )
        obj.delete()
    messages.success(request, f"Submission {number} deleted.")
    return redirect("documents:electronic_form_submission_list")


@login_required
@require_POST
def electronic_form_submission_step_action(request, pk):
    action = (request.POST.get("decision") or "").strip()
    comment = (request.POST.get("comment") or "").strip()[:500]
    if action not in ("approve", "reject", "request_changes", "complete", "withdraw"):
        messages.error(request, "Invalid workflow decision.")
        return redirect("documents:electronic_form_submission_detail", pk=pk)

    with transaction.atomic():
        obj = get_object_or_404(
            ElectronicFormSubmission.objects.select_for_update().select_related("form"),
            pk=pk,
            tenant=request.tenant,
        )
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

            run_matching_document_rules(obj, "on_step_approved", actor=request.user, request=request)
            if obj.status == "approved":
                run_matching_document_rules(obj, "on_approval_complete", actor=request.user, request=request)
            write_audit_log(request.user, obj, "approve", {"detail": f"Approved {obj.number}", "comment": comment}, tenant=request.tenant)
            record_form_audit(request, tenant=request.tenant, action_type="form_step_approved", details={"submission_number": obj.number, "comment": comment})
            messages.success(request, f"Submission {obj.number} approved/advanced.")

        elif action == "reject":
            history.append(entry)
            if current_step and current_step.on_reject_action == "return_to_step" and current_step.on_reject_target_step:
                obj.status = "pending_approval"
                obj.current_step_order = current_step.on_reject_target_step
                history.append({"step_order": current_step.on_reject_target_step, "action": "returned", "entered_at": now.isoformat()})
            elif current_step and current_step.on_reject_action == "return_to_submitter":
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


@login_required
@require_POST
def electronic_form_submission_generate_doc(request, pk):
    obj = documents_object(request, ElectronicFormSubmission, pk, select_related=("form",))
    _, rule_id = parse_int_param(request.POST.get("rule_id"))
    if rule_id is not None:
        rule = get_object_or_404(
            FormDocumentRule,
            pk=rule_id,
            tenant=request.tenant,
            form=obj.form,
        )
        results = [run_document_rule(rule, obj, actor=request.user, request=request)]
    else:
        rules = list(
            FormDocumentRule.objects.filter(tenant=request.tenant, form=obj.form, is_active=True)
            .select_related("template", "target_folder", "target_document", "metadata_schema", "retention_schedule", "process_definition")
            .order_by("priority", "id")
        )
        results = [run_document_rule(r, obj, actor=request.user, request=request) for r in rules]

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


def electronic_form_submission_resume(request, token):
    """Token-gated save-and-resume draft flow using SHA-256 hashed resume_token_hash."""
    digest = ElectronicFormSubmission.hash_resume_token(token)
    obj = (
        ElectronicFormSubmission.objects.select_related("tenant", "form")
        .filter(resume_token_hash=digest, status="draft", form__allow_save_and_resume=True, form__status="published")
        .first()
    )
    if obj is None:
        raise Http404("Draft resume link not found or expired.")
    if not obj.form.allow_anonymous_public:
        if not request.user.is_authenticated or getattr(request.user, "tenant_id", None) != obj.tenant_id:
            raise Http404("Draft resume link not found or expired.")

    form_obj = obj.form
    fields = extract_fields_list(obj.schema_snapshot_json) or form_obj.field_list
    logic_rules = form_obj.logic_rules_json or []
    theme_config = form_obj.theme_config_json or {}
    validation_errors = []
    submitted_values = dict(obj.response_data_json or {})
    resumed_ok = False
    submitted_ok = False
    submission_ref = obj.number

    if request.method == "POST":
        submitted_values = _extract_response_from_post(request, fields)
        uploaded_file = _find_uploaded_file(request, fields)
        save_action = request.POST.get("save_action", "submit")
        if uploaded_file is not None:
            try:
                validate_safe_doc_upload(uploaded_file)
            except ValidationError as exc:
                validation_errors.append({"field": "uploaded_attachment", "code": "upload", "message": " ".join(exc.messages)})

        is_draft = save_action == "save_draft"
        val_result = validate_submission_payload(fields, logic_rules, submitted_values, uploaded_file=uploaded_file)
        if not is_draft:
            validation_errors.extend(val_result["errors"])

        if not validation_errors:
            now = timezone.now()
            with transaction.atomic():
                sub = ElectronicFormSubmission.objects.select_for_update().get(pk=obj.pk, tenant=obj.tenant)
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
                if uploaded_file is not None:
                    sub.uploaded_attachment = uploaded_file
                if is_draft:
                    sub.save()
                    resumed_ok = True
                else:
                    first_step = (
                        FormWorkflowStep.objects.filter(tenant=sub.tenant, form=form_obj, is_active=True)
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
                    ElectronicForm.objects.filter(pk=form_obj.pk).update(submission_count=F("submission_count") + 1)
                    actor = request.user if request.user.is_authenticated and getattr(request.user, "tenant_id", None) == sub.tenant_id else None
                    record_form_audit(
                        request,
                        tenant=sub.tenant,
                        action_type="form_submitted",
                        actor_override=actor,
                        fallback_email=sub.submitter_email,
                        details={"form_number": form_obj.number, "submission_number": sub.number, "resumed": True},
                    )
                    run_matching_document_rules(sub, "on_submit", actor=actor, request=request)
                    if sub.validation_status == "valid":
                        run_matching_document_rules(sub, "on_validation_pass", actor=actor, request=request)
                    submitted_ok = True

    return render(
        request,
        "documents/electronic_forms/electronic_form_submission/resume.html",
        {
            "obj": obj,
            "form_obj": form_obj,
            "fields": _attach_field_values(fields, submitted_values),
            "logic_rules": logic_rules,
            "theme_config": theme_config,
            "submitted_values": submitted_values,
            "validation_errors": validation_errors,
            "resumed_ok": resumed_ok,
            "submitted_ok": submitted_ok,
            "submission_ref": submission_ref,
        },
    )


@login_required
def form_approval_inbox(request):
    qs = documents_scope(
        ElectronicFormSubmission.objects.filter(status__in=["pending_approval", "changes_requested"])
        .select_related("form", "submitter_user"),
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
        for st in FormWorkflowStep.objects.filter(tenant=request.tenant, form_id__in=form_ids, is_active=True):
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
        selected_form = ElectronicForm.objects.filter(tenant=request.tenant, pk=form_id).first()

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
        },
    )


@login_required
def electronic_form_submission_export(request):
    fmt = (request.GET.get("format") or "csv").strip().lower()
    qs = documents_scope(
        ElectronicFormSubmission.objects.select_related("form").order_by("-created_at", "-id"),
        request,
    )
    _, form_id = parse_int_param(request.GET.get("form"))
    if form_id is not None:
        qs = qs.filter(form_id=form_id)
    status = request.GET.get("status", "").strip()
    if status in dict(ElectronicFormSubmission.STATUS_CHOICES):
        qs = qs.filter(status=status)

    rows = list(qs[:2000])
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
            for s in rows
        ]
        response = HttpResponse(json.dumps(payload, indent=2, default=str), content_type="application/json")
        response["Content-Disposition"] = 'attachment; filename="form_submissions.json"'
        return response

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="form_submissions.csv"'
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
    for s in rows:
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
