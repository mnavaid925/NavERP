import hashlib
import hmac
import json
from datetime import timedelta, timezone as dt_timezone

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.models.OrgUnit import OrgUnit
from apps.core.utils import write_audit_log
from apps.documents.forms._common import validate_safe_doc_upload
from apps.documents.forms.ElectronicForms.ElectronicForms import (
    ElectronicFormForm,
    ElectronicFormPasscodeForm,
)
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep
from apps.documents.models.WorkflowAutomation.DocumentRoutingRules import DocumentRoutingRule
from apps.documents.services.electronic_forms import (
    LAYOUT_MODE_CHOICES,
    SUPPORTED_FIELD_TYPES,
    canonical_submission_hash,
    extract_fields_list,
    run_matching_document_rules,
    validate_logic_rules_json,
    validate_redirect_url,
    validate_schema_json,
    validate_submission_payload,
)
from apps.documents.services._ef_audit import record_form_audit
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)

_TOKEN_REVEAL_KEY = "_ef_token_reveal"
_RESUME_REVEAL_KEY = "_ef_resume_reveal"
_STARTED_AT_SALT = "ef-started-at"
_PASSCODE_MAX_FAILURES = 5
_PASSCODE_LOCKOUT_SECONDS = 900


def _is_form_admin(user):
    return bool(user and user.is_authenticated and (user.is_superuser or getattr(user, "is_tenant_admin", False)))


def _passcode_fingerprint(obj):
    if not obj.passcode_hash:
        return ""
    return hashlib.sha256(obj.passcode_hash.encode("utf-8")).hexdigest()


def _passcode_lockout_key(form_pk, ip_addr):
    return f"ef_passcode_fail:{form_pk}:{ip_addr or 'unknown'}"


def _apply_intake_security_headers(response):
    """Apply no-store/no-referrer/noindex headers to anonymous intake & resume responses (I13)."""
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _extract_response_from_post(request, fields):
    """Extract typed response values from an HTML form POST based on schema fields."""
    data = {}
    for f in fields:
        key = f.get("key")
        ftype = f.get("type", "short_text")
        if not key or ftype in ("heading", "calculated"):
            continue
        post_key = f"f_{key}"
        if ftype == "multi_select":
            data[key] = request.POST.getlist(post_key)
        elif ftype in ("checkbox", "consent_check"):
            data[key] = request.POST.get(post_key) in ("on", "true", "1", "yes")
        elif ftype == "repeating_group":
            raw = request.POST.get(post_key, "").strip()
            if raw:
                try:
                    parsed = json.loads(raw)
                    data[key] = parsed if isinstance(parsed, list) else []
                except ValueError:
                    data[key] = []
            else:
                data[key] = []
        elif ftype == "file_upload":
            uploaded = request.FILES.get(post_key)
            if uploaded is not None:
                data[key] = uploaded.name
            elif request.POST.get(post_key):
                data[key] = request.POST.get(post_key)
        else:
            val = request.POST.get(post_key, "")
            data[key] = val.strip() if isinstance(val, str) else val
    return data


def _attach_field_values(fields, values):
    """Return copies of schema field dicts enriched with `value`, `values_list`, and `checked` for safe template rendering."""
    val_map = values if isinstance(values, dict) else {}
    enriched = []
    for f in fields:
        item = dict(f)
        key = item.get("key")
        raw = val_map.get(key, "") if key else ""
        if item.get("type") == "multi_select":
            item["values_list"] = [str(v) for v in raw] if isinstance(raw, (list, tuple)) else ([str(raw)] if raw else [])
            item["value"] = ""
            item["checked"] = False
        elif item.get("type") in ("checkbox", "consent_check"):
            item["checked"] = raw in (True, "true", "on", "1", "yes")
            item["value"] = "1" if item["checked"] else ""
            item["values_list"] = []
        elif item.get("type") == "repeating_group":
            item["value"] = json.dumps(raw) if isinstance(raw, list) else (str(raw) if raw else "")
            item["checked"] = False
            item["values_list"] = []
        else:
            item["value"] = "" if raw is None else str(raw)
            item["checked"] = False
            item["values_list"] = []
        enriched.append(item)
    return enriched


def _find_uploaded_file(request, fields):
    for f in fields:
        if f.get("type") == "file_upload":
            uploaded = request.FILES.get(f"f_{f.get('key')}")
            if uploaded is not None:
                return uploaded
    return request.FILES.get("uploaded_attachment")


@login_required
def electronic_form_list(request):
    qs = documents_scope(
        ElectronicForm.objects.select_related("department").defer(
            "description",
            "schema_json",
            "logic_rules_json",
            "theme_config_json",
            "passcode_hash",
            "public_token",
        ),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(slug__icontains=q)
            | Q(description__icontains=q)
        )

    status = request.GET.get("status", "").strip()
    if status in dict(ElectronicForm.STATUS_CHOICES):
        qs = qs.filter(status=status)

    category = request.GET.get("category", "").strip()
    if category in dict(ElectronicForm.CATEGORY_CHOICES):
        qs = qs.filter(category=category)

    department, dept_id = parse_int_param(request.GET.get("department"))
    if dept_id is not None:
        qs = qs.filter(department_id=dept_id)

    stats = qs.aggregate(
        total=Count("id"),
        published=Count("id", filter=Q(status="published")),
        draft=Count("id", filter=Q(status="draft")),
        kiosk_enabled=Count("id", filter=Q(allow_kiosk_mode=True)),
        total_submissions=Sum("submission_count"),
    )
    stats["total_submissions"] = stats["total_submissions"] or 0

    page_obj = paginate_queryset(qs.order_by("-updated_at", "-id"), request, total_count=stats["total"] or 0)
    departments = OrgUnit.objects.filter(tenant=request.tenant).only("id", "name").order_by("name")

    return render(
        request,
        "documents/electronic_forms/electronic_form/list.html",
        {
            "forms_list": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total"] or 0,
            "status_choices": ElectronicForm.STATUS_CHOICES,
            "category_choices": ElectronicForm.CATEGORY_CHOICES,
            "departments": departments,
            "stats": stats,
            "q": q,
            "status": status,
            "category": category,
            "department": department,
        },
    )


@login_required
def electronic_form_create(request):
    if request.method == "POST":
        form = ElectronicFormForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.owner = request.user
                obj.save()
                write_audit_log(
                    request.user,
                    obj,
                    "create",
                    {"detail": f"Created electronic form {obj.number} ({obj.slug})"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Electronic form {obj.number} created.")
            return redirect("documents:electronic_form_detail", pk=obj.pk)
    else:
        form = ElectronicFormForm(tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/electronic_form/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New Electronic Form",
            "cancel_url": reverse("documents:electronic_form_list"),
        },
    )


def _build_electronic_form_detail_context(request, obj, passcode_form=None):
    reveal = request.session.pop(_TOKEN_REVEAL_KEY, None)
    token_once = None
    if isinstance(reveal, dict) and reveal.get("pk") == obj.pk:
        token_once = reveal.get("token")

    doc_rules = list(
        FormDocumentRule.objects.filter(tenant=request.tenant, form=obj)
        .defer(
            "condition_json",
            "field_mapping_json",
            "conditional_sections_json",
            "metadata_mapping_json",
            "notes",
        )
        .order_by("priority", "id")
    )
    workflow_steps = list(
        FormWorkflowStep.objects.filter(tenant=request.tenant, form=obj)
        .defer("description", "condition_json")
        .order_by("step_order", "id")
    )
    recent_submissions = list(
        ElectronicFormSubmission.objects.filter(tenant=request.tenant, form=obj)
        .select_related("submitter_user")
        .defer(
            "schema_snapshot_json",
            "response_data_json",
            "computed_values_json",
            "validation_errors_json",
            "step_history_json",
            "notes",
            "resume_token_hash",
        )
        .order_by("-created_at", "-id")[:10]
    )
    submission_stats = ElectronicFormSubmission.objects.filter(
        tenant=request.tenant, form=obj
    ).aggregate(
        total=Count("id"),
        submitted=Count("id", filter=Q(status="submitted")),
        pending_approval=Count("id", filter=Q(status__in=["pending_approval", "changes_requested"])),
        completed=Count("id", filter=Q(status__in=["approved", "completed"])),
    )

    is_admin = _is_form_admin(request.user)
    public_intake_url = (
        request.build_absolute_uri(reverse("documents:electronic_form_public_intake", args=[obj.public_token]))
        if (is_admin and obj.public_token)
        else ""
    )
    kiosk_intake_url = (
        request.build_absolute_uri(reverse("documents:electronic_form_kiosk_intake", args=[obj.public_token]))
        if (is_admin and obj.public_token)
        else ""
    )
    token_prefix = f"{obj.public_token[:8]}…" if obj.public_token else ""

    return {
        "obj": obj,
        "token_once": token_once,
        "passcode_form": passcode_form if passcode_form is not None else ElectronicFormPasscodeForm(),
        "doc_rules": doc_rules,
        "workflow_steps": workflow_steps,
        "recent_submissions": recent_submissions,
        "field_count": len(obj.field_list),
        "rule_count": len(doc_rules),
        "step_count": len(workflow_steps),
        "submission_stats": submission_stats,
        "public_intake_url": public_intake_url,
        "kiosk_intake_url": kiosk_intake_url,
        "public_token_prefix": token_prefix,
        "is_form_admin": is_admin,
    }


@login_required
def electronic_form_detail(request, pk):
    obj = documents_object(
        request,
        ElectronicForm,
        pk,
        select_related=(
            "department",
            "owner",
            "default_folder",
            "retention_schedule",
            "process_definition",
        ),
    )
    return render(
        request,
        "documents/electronic_forms/electronic_form/detail.html",
        _build_electronic_form_detail_context(request, obj),
    )


@tenant_admin_required
def electronic_form_edit(request, pk):
    obj = documents_object(request, ElectronicForm, pk)
    if request.method == "POST":
        form = ElectronicFormForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save()
                write_audit_log(
                    request.user,
                    obj,
                    "update",
                    {"detail": f"Updated electronic form {obj.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Electronic form {obj.number} updated.")
            return redirect("documents:electronic_form_detail", pk=obj.pk)
    else:
        form = ElectronicFormForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/electronic_form/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:electronic_form_detail", args=[obj.pk]),
        },
    )


@tenant_admin_required
@require_POST
def electronic_form_delete(request, pk):
    obj = documents_object(request, ElectronicForm, pk)
    if ElectronicFormSubmission.objects.filter(
        tenant=request.tenant,
        form=obj,
        record_declaration__isnull=False,
    ).exists():
        messages.error(
            request,
            f"Cannot delete {obj.number} because it has submissions declared as retained records.",
        )
        return redirect("documents:electronic_form_detail", pk=obj.pk)
    number = obj.number
    with transaction.atomic():
        write_audit_log(
            request.user,
            obj,
            "delete",
            {"detail": f"Deleted electronic form {number}"},
            tenant=request.tenant,
        )
        obj.delete()
    messages.success(request, f"Electronic form {number} deleted.")
    return redirect("documents:electronic_form_list")


@tenant_admin_required
def electronic_form_builder(request, pk):
    obj = documents_object(request, ElectronicForm, pk)
    return render(
        request,
        "documents/electronic_forms/electronic_form/builder.html",
        {
            "obj": obj,
            "schema_json_str": json.dumps(obj.schema_json if isinstance(obj.schema_json, dict) else obj.field_list, indent=2),
            "logic_rules_json_str": json.dumps(obj.logic_rules_json or [], indent=2),
            "theme_config_json_str": json.dumps(obj.theme_config_json or {}, indent=2),
            "field_types": SUPPORTED_FIELD_TYPES,
            "supported_operators": DocumentRoutingRule.SUPPORTED_OPERATORS,
            "layout_modes": LAYOUT_MODE_CHOICES,
        },
    )


@tenant_admin_required
@require_POST
def electronic_form_builder_save(request, pk):
    obj = documents_object(request, ElectronicForm, pk)
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.content_type and "json" in request.content_type else None
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "errors": ["Malformed JSON payload."]}, status=400)

    if payload is None:
        raw_schema = request.POST.get("schema_json", "[]")
        raw_logic = request.POST.get("logic_rules_json", "[]")
        raw_theme = request.POST.get("theme_config_json", "{}")
        try:
            schema_data = json.loads(raw_schema) if raw_schema else []
            logic_data = json.loads(raw_logic) if raw_logic else []
            theme_data = json.loads(raw_theme) if raw_theme else {}
        except ValueError as exc:
            return JsonResponse({"ok": False, "errors": [f"Invalid JSON: {exc}"]}, status=400)
    else:
        schema_data = payload.get("schema_json", [])
        logic_data = payload.get("logic_rules_json", [])
        theme_data = payload.get("theme_config_json", {})

    ok_schema, schema_errors, norm_fields = validate_schema_json(schema_data)
    if not ok_schema:
        return JsonResponse({"ok": False, "errors": schema_errors}, status=400)
    field_keys = {f["key"] for f in norm_fields}

    ok_logic, logic_errors = validate_logic_rules_json(logic_data, field_keys=field_keys or None)
    if not ok_logic:
        return JsonResponse({"ok": False, "errors": logic_errors}, status=400)

    if not isinstance(theme_data, dict):
        return JsonResponse({"ok": False, "errors": ["theme_config_json must be a JSON object."]}, status=400)
    mode = theme_data.get("layout_mode")
    if mode and mode not in dict(LAYOUT_MODE_CHOICES):
        return JsonResponse({"ok": False, "errors": [f"Unsupported layout_mode '{mode}'."]}, status=400)
    if not validate_redirect_url(theme_data.get("redirect_url", "")):
        return JsonResponse({"ok": False, "errors": ["Unsafe redirect_url."]}, status=400)

    if isinstance(schema_data, dict):
        saved_schema = dict(schema_data)
        saved_schema["fields"] = norm_fields
    else:
        saved_schema = norm_fields

    with transaction.atomic():
        obj = ElectronicForm.objects.select_for_update().get(pk=obj.pk, tenant=request.tenant)
        obj.schema_json = saved_schema
        obj.logic_rules_json = logic_data
        obj.theme_config_json = theme_data
        obj.save(update_fields=["schema_json", "logic_rules_json", "theme_config_json", "updated_at"])
        write_audit_log(
            request.user,
            obj,
            "update",
            {"detail": f"Saved builder schema ({len(norm_fields)} fields, {len(logic_data)} rules) for {obj.number}"},
            tenant=request.tenant,
        )

    return JsonResponse({"ok": True, "field_count": len(norm_fields), "rule_count": len(logic_data)})


@login_required
def electronic_form_preview(request, pk):
    obj = documents_object(request, ElectronicForm, pk)
    fields = obj.field_list
    logic_rules = obj.logic_rules_json or []
    theme_config = obj.theme_config_json or {}
    preview_result = None
    submitted_values = {}

    if request.method == "POST":
        submitted_values = _extract_response_from_post(request, fields)
        uploaded = _find_uploaded_file(request, fields)
        preview_result = validate_submission_payload(fields, logic_rules, submitted_values, uploaded_file=uploaded)

    return render(
        request,
        "documents/electronic_forms/electronic_form/preview.html",
        {
            "obj": obj,
            "fields": _attach_field_values(fields, submitted_values),
            "logic_rules": logic_rules,
            "theme_config": theme_config,
            "preview_result": preview_result,
            "submitted_values": submitted_values,
        },
    )


@tenant_admin_required
@require_POST
def electronic_form_publish(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(ElectronicForm.objects.select_for_update(), pk=pk, tenant=request.tenant)
        if obj.status == "published":
            obj.version_number += 1
        obj.status = "published"
        obj.published_at = timezone.now()
        obj.save(update_fields=["status", "version_number", "published_at", "updated_at"])
        write_audit_log(
            request.user,
            obj,
            "publish",
            {"detail": f"Published {obj.number} v{obj.version_number}"},
            tenant=request.tenant,
        )
        record_form_audit(
            request,
            tenant=request.tenant,
            action_type="form_published",
            details={"form_number": obj.number, "version_number": obj.version_number},
        )
    messages.success(request, f"Electronic form {obj.number} published (v{obj.version_number}).")
    return redirect("documents:electronic_form_detail", pk=obj.pk)


@tenant_admin_required
@require_POST
def electronic_form_pause(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(ElectronicForm.objects.select_for_update(), pk=pk, tenant=request.tenant)
        obj.status = "paused"
        obj.save(update_fields=["status", "updated_at"])
        write_audit_log(
            request.user,
            obj,
            "pause",
            {"detail": f"Paused {obj.number}"},
            tenant=request.tenant,
        )
    messages.info(request, f"Electronic form {obj.number} paused.")
    return redirect("documents:electronic_form_detail", pk=obj.pk)


@tenant_admin_required
@require_POST
def electronic_form_archive(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(ElectronicForm.objects.select_for_update(), pk=pk, tenant=request.tenant)
        obj.status = "archived"
        obj.save(update_fields=["status", "updated_at"])
        write_audit_log(
            request.user,
            obj,
            "archive",
            {"detail": f"Archived {obj.number}"},
            tenant=request.tenant,
        )
    messages.info(request, f"Electronic form {obj.number} archived.")
    return redirect("documents:electronic_form_detail", pk=obj.pk)


@tenant_admin_required
@require_POST
def electronic_form_set_passcode(request, pk):
    obj = documents_object(
        request,
        ElectronicForm,
        pk,
        select_related=(
            "department",
            "owner",
            "default_folder",
            "retention_schedule",
            "process_definition",
        ),
    )
    pform = ElectronicFormPasscodeForm(request.POST)
    if not pform.is_valid():
        return render(
            request,
            "documents/electronic_forms/electronic_form/detail.html",
            _build_electronic_form_detail_context(request, obj, passcode_form=pform),
        )

    with transaction.atomic():
        obj = get_object_or_404(ElectronicForm.objects.select_for_update(), pk=pk, tenant=request.tenant)
        if pform.cleaned_data.get("clear_passcode"):
            obj.clear_passcode()
            detail = f"Cleared passcode gate for {obj.number}"
            feedback = f"Passcode gate disabled for {obj.number}."
        else:
            obj.set_passcode(pform.cleaned_data["passcode"])
            detail = f"Set/rotated passcode gate for {obj.number}"
            feedback = f"Passcode gate updated for {obj.number}."
        obj.save(update_fields=["passcode_hash", "require_passcode", "updated_at"])
        write_audit_log(request.user, obj, "passcode", {"detail": detail}, tenant=request.tenant)
    messages.success(request, feedback)
    return redirect("documents:electronic_form_detail", pk=obj.pk)


@tenant_admin_required
@require_POST
def electronic_form_rotate_token(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(ElectronicForm.objects.select_for_update(), pk=pk, tenant=request.tenant)
        new_token = obj.rotate_public_token(save=True)
        write_audit_log(
            request.user,
            obj,
            "rotate",
            {"detail": f"Rotated public intake token for {obj.number}"},
            tenant=request.tenant,
        )
    # Reveal once via pop-once session key (L25 — never via messages framework).
    request.session[_TOKEN_REVEAL_KEY] = {"pk": obj.pk, "token": new_token}
    messages.success(request, "Public intake token rotated. Previous links are now invalid.")
    return redirect("documents:electronic_form_detail", pk=obj.pk)


def _handle_intake(request, obj, *, is_kiosk=False):
    fields = obj.field_list
    logic_rules = obj.logic_rules_json or []
    theme_config = obj.theme_config_json or {}
    now = timezone.now()

    window_closed = not obj.is_within_window(now=now)
    cap_reached = False
    if obj.max_submissions is not None:
        current_count = ElectronicFormSubmission.objects.filter(
            tenant=obj.tenant,
            form=obj,
        ).exclude(status__in=["draft", "spam", "withdrawn"]).count()
        cap_reached = current_count >= obj.max_submissions

    ip_addr = request.META.get("REMOTE_ADDR") or None
    rate_limited = False
    if request.method == "POST":
        one_hour_ago = now - timedelta(hours=1)
        rate_qs = ElectronicFormSubmission.objects.filter(
            tenant=obj.tenant,
            form=obj,
            created_at__gte=one_hour_ago,
        )
        rate_qs = rate_qs.filter(ip_address=ip_addr) if ip_addr else rate_qs.filter(ip_address__isnull=True)
        if rate_qs.count() >= obj.rate_limit_per_hour:
            rate_limited = True

    unlock_key = f"_ef_unlock_{obj.pk}"
    current_fp = _passcode_fingerprint(obj)
    stored_fp = request.session.get(unlock_key)
    is_unlocked = bool(
        isinstance(stored_fp, str) and current_fp and hmac.compare_digest(stored_fp, current_fp)
    )
    passcode_required = bool(obj.require_passcode and obj.has_passcode and not is_unlocked)
    passcode_error = ""
    http_status = 200

    if request.method == "POST" and passcode_required and request.POST.get("_gate") == "passcode":
        lock_key = _passcode_lockout_key(obj.pk, ip_addr)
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
                details={"event": "passcode_lockout", "form_number": obj.number},
            )
        else:
            raw_code = request.POST.get("passcode", "")
            if obj.check_passcode(raw_code):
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
                    details={"event": reason, "form_number": obj.number, "attempts": new_count},
                )

    submitted_ok = False
    submission_ref = ""
    resume_token_once = None
    validation_errors = []
    submitted_values = {}
    submitter_name = ""
    submitter_email = ""
    consent_checked = False
    collision_generic = False

    if request.method == "GET" and not passcode_required and not window_closed:
        ElectronicForm.objects.filter(tenant=obj.tenant, pk=obj.pk).update(view_count=F("view_count") + 1)

    if (
        request.method == "POST"
        and not passcode_required
        and request.POST.get("_gate") != "passcode"
        and not window_closed
        and not cap_reached
        and not rate_limited
    ):
        submitted_values = _extract_response_from_post(request, fields)
        uploaded_file = _find_uploaded_file(request, fields)
        save_action = request.POST.get("save_action", "submit")
        last_field = (request.POST.get("last_field_interacted") or "")[:80]
        offline_client_id = (request.POST.get("offline_client_id") or "").strip()[:64]
        submitter_name = (request.POST.get("submitter_name") or "").strip()[:150]
        submitter_email = (request.POST.get("submitter_email") or "").strip()[:254]
        signature_ref = (request.POST.get("signature_data_ref") or "").strip()[:128]
        consent_checked = request.POST.get("consent_captured") in ("on", "true", "1", "yes")
        started_raw = (request.POST.get("started_at") or "").strip()
        started_at = None
        if started_raw:
            try:
                unsigned = signing.loads(started_raw, salt=_STARTED_AT_SALT, max_age=86400)
                started_at = parse_datetime(str(unsigned))
            except signing.BadSignature:
                started_at = None
        if started_at is not None and timezone.is_naive(started_at):
            started_at = timezone.make_aware(started_at, dt_timezone.utc)
        if started_at is not None and started_at > now:
            started_at = None

        if uploaded_file is not None:
            try:
                validate_safe_doc_upload(uploaded_file)
            except ValidationError as exc:
                validation_errors.append({"field": "uploaded_attachment", "code": "upload", "message": " ".join(exc.messages)})

        is_draft = (not is_kiosk) and save_action == "save_draft" and obj.allow_save_and_resume
        val_result = validate_submission_payload(fields, logic_rules, submitted_values, uploaded_file=uploaded_file)

        if not is_draft:
            if obj.consent_required and not consent_checked:
                validation_errors.append({"field": "consent_captured", "code": "consent", "message": "Consent is required to submit this form."})
            validation_errors.extend(val_result["errors"])

        if not validation_errors:
            with transaction.atomic():
                locked_form = ElectronicForm.objects.select_for_update().get(pk=obj.pk, tenant=obj.tenant)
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
                    )
                    locked_rate_qs = (
                        locked_rate_qs.filter(ip_address=ip_addr)
                        if ip_addr
                        else locked_rate_qs.filter(ip_address__isnull=True)
                    )
                    if locked_rate_qs.count() >= locked_form.rate_limit_per_hour:
                        rate_limited = True

                existing = None
                if not cap_reached and not rate_limited and offline_client_id:
                    existing = (
                        ElectronicFormSubmission.objects.filter(
                            tenant=locked_form.tenant,
                            form=locked_form,
                            offline_client_id=offline_client_id,
                        )
                        .order_by("pk")
                        .first()
                    )

                if cap_reached or rate_limited:
                    pass
                elif existing is not None:
                    submitted_ok = True
                    user_matches_tenant = (
                        request.user.is_authenticated
                        and getattr(request.user, "tenant_id", None) == locked_form.tenant_id
                    )
                    submission_ref = existing.number if user_matches_tenant else ""
                    collision_generic = not user_matches_tenant
                else:
                    channel = "kiosk" if is_kiosk else ("offline_synced" if offline_client_id else "web")
                    first_step = None
                    if not is_draft:
                        first_step = (
                            FormWorkflowStep.objects.filter(
                                tenant=locked_form.tenant, form=locked_form, is_active=True
                            )
                            .order_by("step_order", "id")
                            .first()
                        )
                    computed_payload = dict(val_result["computed_values"])
                    if val_result["skipped_fields"]:
                        computed_payload["skipped_fields"] = val_result["skipped_fields"]

                    sub_status = "draft" if is_draft else ("pending_approval" if first_step else "submitted")
                    user_obj = request.user if request.user.is_authenticated and getattr(request.user, "tenant_id", None) == locked_form.tenant_id else None
                    sub = ElectronicFormSubmission(
                        tenant=locked_form.tenant,
                        form=locked_form,
                        submission_channel=channel,
                        form_version_snapshot=locked_form.version_number,
                        schema_snapshot_json=fields,
                        status=sub_status,
                        response_data_json=submitted_values,
                        computed_values_json=computed_payload,
                        validation_status=val_result["validation_status"],
                        validation_errors_json=val_result["errors"],
                        current_step_order=first_step.step_order if first_step else 0,
                        step_history_json=(
                            [{"step_order": first_step.step_order, "step_name": first_step.name, "action": "entered", "entered_at": now.isoformat()}]
                            if first_step
                            else []
                        ),
                        started_at=started_at,
                        submitted_at=None if is_draft else now,
                        total_visible_fields=val_result["total_visible_fields"],
                        answered_fields_count=val_result["answered_fields_count"],
                        field_completion_pct=val_result["field_completion_pct"],
                        last_field_interacted=last_field,
                        offline_client_id=offline_client_id,
                        submitter_user=user_obj,
                        submitter_name=submitter_name,
                        submitter_email=submitter_email,
                        ip_address=ip_addr,
                        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:255],
                        consent_captured=consent_checked,
                        consent_timestamp=now if consent_checked else None,
                        signature_data_ref=signature_ref,
                        uploaded_attachment=uploaded_file,
                        kiosk_device=locked_form.default_kiosk_device if is_kiosk else None,
                    )
                    if not is_draft:
                        sub.completion_seconds = sub.compute_completion_seconds()
                        sub.submission_hash = sub.compute_submission_hash()
                    if is_draft:
                        raw_resume = sub.issue_resume_token()
                        resume_token_once = raw_resume
                    sub.save()

                    if is_draft:
                        ElectronicForm.objects.filter(tenant=locked_form.tenant, pk=locked_form.pk).update(
                            start_count=F("start_count") + 1
                        )
                    else:
                        ElectronicForm.objects.filter(tenant=locked_form.tenant, pk=locked_form.pk).update(
                            start_count=F("start_count") + 1,
                            submission_count=F("submission_count") + 1,
                        )
                        record_form_audit(
                            request,
                            tenant=locked_form.tenant,
                            action_type="form_submitted",
                            actor_override=user_obj,
                            fallback_email=submitter_email,
                            details={
                                "form_number": locked_form.number,
                                "submission_number": sub.number,
                                "channel": channel,
                            },
                        )
                        triggers = ("on_submit", "on_validation_pass") if sub.validation_status == "valid" else ("on_submit",)
                        run_matching_document_rules(sub, "on_submit", trigger_events=triggers, actor=user_obj, request=request)

                    submitted_ok = True
                    submission_ref = sub.number

    template_name = (
        "documents/electronic_forms/electronic_form/kiosk_intake.html"
        if is_kiosk
        else "documents/electronic_forms/electronic_form/public_intake.html"
    )
    context = {
        "obj": obj,
        "fields": _attach_field_values(fields, submitted_values),
        "logic_rules": logic_rules,
        "theme_config": theme_config,
        "passcode_required": passcode_required,
        "passcode_error": passcode_error,
        "window_closed": window_closed,
        "cap_reached": cap_reached,
        "rate_limited": rate_limited,
        "submitted_ok": submitted_ok,
        "submission_ref": submission_ref,
        "collision_generic": collision_generic,
        "resume_token_once": resume_token_once,
        "validation_errors": validation_errors,
        "submitted_values": submitted_values,
        "submitter_name": submitter_name,
        "submitter_email": submitter_email,
        "consent_captured": consent_checked,
        "is_kiosk": is_kiosk,
        "started_at_iso": signing.dumps(timezone.now().isoformat(), salt=_STARTED_AT_SALT),
    }
    if is_kiosk:
        context.update(
            {
                "auto_reset_seconds": obj.kiosk_auto_reset_seconds,
                "idle_timeout_seconds": obj.kiosk_idle_timeout_seconds,
                "kiosk_device_name": obj.default_kiosk_device.device_name if obj.default_kiosk_device_id else "",
            }
        )
    response = render(request, template_name, context, status=http_status)
    return _apply_intake_security_headers(response)


@never_cache
def electronic_form_public_intake(request, token):
    """Token-gated anonymous public intake (strictly 404 unless published AND allow_anonymous_public=True)."""
    obj = (
        ElectronicForm.objects.select_related("tenant", "default_kiosk_device", "consent_purpose", "department", "owner")
        .filter(public_token=token, status="published", allow_anonymous_public=True, allow_web_intake=True)
        .first()
    )
    if obj is None:
        raise Http404("Form not found.")
    return _handle_intake(request, obj, is_kiosk=False)


@never_cache
def electronic_form_kiosk_intake(request, token):
    """Chrome-free kiosk intake (requires allow_kiosk_mode; anonymous gated by allow_anonymous_public)."""
    obj = (
        ElectronicForm.objects.select_related("tenant", "default_kiosk_device", "consent_purpose", "department", "owner")
        .filter(public_token=token, status="published", allow_kiosk_mode=True)
        .first()
    )
    if obj is None:
        raise Http404("Kiosk form not found.")
    if not obj.allow_anonymous_public:
        if not request.user.is_authenticated or getattr(request.user, "tenant_id", None) != obj.tenant_id:
            raise Http404("Kiosk form not found.")
    return _handle_intake(request, obj, is_kiosk=True)
