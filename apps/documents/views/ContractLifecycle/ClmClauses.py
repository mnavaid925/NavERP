import json

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.urls import reverse

from apps.documents.forms.ContractLifecycle.ClmClauses import ClmClauseForm
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.ContractLifecycle.ClmNegotiationRounds import ClmNegotiationRound
from apps.documents.services.audit import log_document_event
from apps.documents.services.contract_lifecycle import (
    ALLOWED_CLAUSE_TRANSITIONS,
    evaluate_deviation_triggers,
)
from apps.documents.views._common import (
    documents_object,
    login_required,
    messages,
    paginate_queryset,
    redirect,
    render,
    require_POST,
    tenant_admin_required,
    timezone,
    write_audit_log,
)


def _is_clm_admin(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_superuser or getattr(user, "is_tenant_admin", False)))


@login_required
def clm_clause_list(request):
    tenant = request.tenant
    base_qs = ClmClause.objects.filter(tenant=tenant)

    q = (request.GET.get("q") or "").strip()
    category = (request.GET.get("category") or "").strip()
    status = (request.GET.get("status") or "").strip()
    risk_level = (request.GET.get("risk_level") or "").strip()
    jurisdiction = (request.GET.get("jurisdiction") or "").strip()
    is_pre_approved = (request.GET.get("is_pre_approved") or "").strip()
    is_mandatory = (request.GET.get("is_mandatory") or "").strip()

    valid_categories = {val for val, _ in ClmClause.CATEGORY_CHOICES}
    valid_statuses = {val for val, _ in ClmClause.STATUS_CHOICES}
    valid_risks = {val for val, _ in ClmClause.RISK_LEVEL_CHOICES}

    qs = base_qs.defer(
        "preferred_text",
        "fallback_tier_1_text",
        "fallback_tier_2_text",
        "walk_away_position",
        "guidance_notes",
        "deviation_triggers",
    )

    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(code__icontains=q)
            | Q(number__icontains=q)
            | Q(jurisdiction__icontains=q)
        )
    if category in valid_categories:
        qs = qs.filter(category=category)
    else:
        category = ""
    if status in valid_statuses:
        qs = qs.filter(status=status)
    else:
        status = ""
    if risk_level in valid_risks:
        qs = qs.filter(risk_level=risk_level)
    else:
        risk_level = ""
    if jurisdiction:
        qs = qs.filter(jurisdiction__iexact=jurisdiction)
    if is_pre_approved == "true":
        qs = qs.filter(is_pre_approved=True)
    elif is_pre_approved == "false":
        qs = qs.filter(is_pre_approved=False)
    else:
        is_pre_approved = ""
    if is_mandatory == "true":
        qs = qs.filter(is_mandatory=True)
    elif is_mandatory == "false":
        qs = qs.filter(is_mandatory=False)
    else:
        is_mandatory = ""

    stats = base_qs.aggregate(
        total=Count("id"),
        approved=Count("id", filter=Q(status="approved")),
        with_fallbacks=Count(
            "id",
            filter=(~Q(fallback_tier_1_text="") | ~Q(fallback_tier_2_text="")),
        ),
        mandatory=Count("id", filter=Q(is_mandatory=True)),
        locked=Count("id", filter=Q(is_locked=True)),
    )

    jurisdictions = sorted(
        {
            j.strip()
            for j in base_qs.exclude(jurisdiction="").values_list("jurisdiction", flat=True).distinct()
            if j and j.strip()
        }
    )

    has_filters = any((q, category, status, risk_level, jurisdiction, is_pre_approved, is_mandatory))
    total_count = qs.count() if has_filters else stats["total"]
    page_obj = paginate_queryset(qs, request, per_page=15, total_count=total_count)

    return render(
        request,
        "documents/contract_lifecycle/clm_clause/list.html",
        {
            "clauses": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "category_choices": ClmClause.CATEGORY_CHOICES,
            "status_choices": ClmClause.STATUS_CHOICES,
            "risk_level_choices": ClmClause.RISK_LEVEL_CHOICES,
            "jurisdictions": jurisdictions,
            "stats": stats,
            "q": q,
            "category": category,
            "status": status,
            "risk_level": risk_level,
            "jurisdiction": jurisdiction,
            "is_pre_approved": is_pre_approved,
            "is_mandatory": is_mandatory,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_clause_create(request):
    if request.tenant is None:
        return HttpResponseForbidden("Select a tenant workspace before creating clauses.")
    if request.method == "POST":
        form = ClmClauseForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            try:
                with transaction.atomic():
                    obj = form.save(commit=False)
                    obj.tenant = request.tenant
                    obj.owner = request.user
                    obj.save()
                    write_audit_log(
                        request.user,
                        obj,
                        "create",
                        changes={"number": obj.number, "code": obj.code},
                        tenant=request.tenant,
                    )
                    log_document_event(
                        request.tenant,
                        "contract_created",
                        actor=request.user,
                        request=request,
                        details={"clause_number": obj.number, "clause_code": obj.code},
                    )
                messages.success(request, f"Clause {obj.number} created.")
                return redirect("documents:clm_clause_detail", pk=obj.pk)
            except IntegrityError:
                code_val = (form.cleaned_data.get("code") or "").strip().upper()
                if ClmClause.objects.filter(tenant=request.tenant, code=code_val).exists():
                    form.add_error("code", "A clause with this code already exists in this workspace.")
                else:
                    raise
    else:
        form = ClmClauseForm(tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_clause/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New CLM Clause",
            "cancel_url": reverse("documents:clm_clause_list"),
        },
    )


@login_required
def clm_clause_detail(request, pk):
    obj = documents_object(
        request,
        ClmClause,
        pk,
        select_related=("parent_clause", "template_section", "owner", "approved_by", "escalation_role"),
    )
    child_variants = (
        ClmClause.objects.filter(tenant=request.tenant, parent_clause=obj)
        .select_related("owner")
        .order_by("jurisdiction", "code")[:25]
    )
    recent_rounds = (
        ClmNegotiationRound.objects.filter(tenant=request.tenant, clause=obj)
        .select_related("contract")
        .order_by("-opened_at", "-id")[:10]
    )
    deviation_preview = evaluate_deviation_triggers(
        obj,
        obj.preferred_text,
        {"jurisdiction": obj.jurisdiction},
    )
    deviation_triggers_pretty = (
        json.dumps(obj.deviation_triggers, indent=2, sort_keys=True)
        if obj.deviation_triggers
        else ""
    )
    has_numeric_thresholds = bool(
        isinstance(obj.deviation_triggers, dict) and obj.deviation_triggers.get("numeric_thresholds")
    )
    is_admin = _is_clm_admin(request.user)
    return render(
        request,
        "documents/contract_lifecycle/clm_clause/detail.html",
        {
            "obj": obj,
            "child_variants": child_variants,
            "recent_rounds": recent_rounds,
            "deviation_preview": deviation_preview,
            "deviation_triggers_pretty": deviation_triggers_pretty,
            "has_numeric_thresholds": has_numeric_thresholds,
            "allowed_transitions": ALLOWED_CLAUSE_TRANSITIONS.get(obj.status, ()),
            "can_edit": not obj.is_locked and obj.status != "approved",
            "can_delete": is_admin and not obj.is_locked,
            "is_clm_admin": is_admin,
        },
    )


@login_required
def clm_clause_edit(request, pk):
    obj = documents_object(request, ClmClause, pk)
    if obj.is_locked:
        messages.error(request, f"Clause {obj.number} is locked and cannot be edited until unlocked by an admin.")
        return redirect("documents:clm_clause_detail", pk=obj.pk)
    if obj.status == "approved":
        messages.error(request, f"Clause {obj.number} is approved. Reopen clause as draft before editing.")
        return redirect("documents:clm_clause_detail", pk=obj.pk)

    if request.method == "POST":
        form = ClmClauseForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            try:
                with transaction.atomic():
                    locked_obj = (
                        ClmClause.objects.select_for_update()
                        .filter(tenant=request.tenant, pk=obj.pk)
                        .first()
                    )
                    if locked_obj is None:
                        messages.error(request, "Clause not found.")
                        return redirect("documents:clm_clause_list")
                    if locked_obj.is_locked:
                        messages.error(request, f"Clause {locked_obj.number} is locked and cannot be edited.")
                        return redirect("documents:clm_clause_detail", pk=locked_obj.pk)
                    if locked_obj.status == "approved":
                        messages.error(
                            request,
                            f"Clause {locked_obj.number} is approved. Reopen clause as draft before editing.",
                        )
                        return redirect("documents:clm_clause_detail", pk=locked_obj.pk)
                    allowed_fields = list(form.Meta.fields)
                    changed_fields = []
                    for field_name in allowed_fields:
                        new_val = form.cleaned_data[field_name]
                        if getattr(locked_obj, field_name) != new_val:
                            changed_fields.append(field_name)
                        setattr(locked_obj, field_name, new_val)
                    locked_obj.save(update_fields=[*allowed_fields, "updated_at"])
                    write_audit_log(
                        request.user,
                        locked_obj,
                        "update",
                        changes={"changed_fields": changed_fields},
                        tenant=request.tenant,
                    )
                messages.success(request, f"Clause {locked_obj.number} updated.")
                return redirect("documents:clm_clause_detail", pk=locked_obj.pk)
            except IntegrityError:
                code_val = (form.cleaned_data.get("code") or "").strip().upper()
                if (
                    ClmClause.objects.filter(tenant=request.tenant, code=code_val)
                    .exclude(pk=obj.pk)
                    .exists()
                ):
                    form.add_error("code", "A clause with this code already exists in this workspace.")
                else:
                    raise
    else:
        form = ClmClauseForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_clause/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:clm_clause_detail", kwargs={"pk": obj.pk}),
        },
    )


@tenant_admin_required
@require_POST
def clm_clause_delete(request, pk):
    with transaction.atomic():
        obj = documents_object(
            request,
            ClmClause,
            pk,
            queryset=ClmClause.objects.select_for_update(),
        )
        if obj.is_locked:
            messages.error(request, f"Clause {obj.number} is locked. Unlock it before deleting.")
            return redirect("documents:clm_clause_detail", pk=obj.pk)
        number = obj.number
        write_audit_log(request.user, obj, "delete", changes={"number": number}, tenant=request.tenant)
        obj.delete()
    messages.success(request, f"Clause {number} deleted.")
    return redirect("documents:clm_clause_list")


@tenant_admin_required
@require_POST
def clm_clause_transition(request, pk):
    action = (request.POST.get("action") or "").strip().lower()
    valid_actions = ("submit", "approve", "deprecate", "reopen", "lock", "unlock")

    with transaction.atomic():
        obj = documents_object(
            request,
            ClmClause,
            pk,
            queryset=ClmClause.objects.select_for_update(),
        )
        if action not in valid_actions:
            messages.error(request, "Invalid clause action.")
            return redirect("documents:clm_clause_detail", pk=obj.pk)
        if obj.is_locked and action != "unlock":
            messages.error(request, f"Clause {obj.number} is locked. Unlock it before changing status.")
            return redirect("documents:clm_clause_detail", pk=obj.pk)
        old_status = obj.status
        if action in ("lock", "unlock"):
            new_locked = action == "lock"
            if obj.is_locked == new_locked:
                messages.info(request, f"Clause {obj.number} is already {'locked' if new_locked else 'unlocked'}.")
                return redirect("documents:clm_clause_detail", pk=obj.pk)
            obj.is_locked = new_locked
            obj.save(update_fields=["is_locked", "updated_at"])
            write_audit_log(
                request.user,
                obj,
                action,
                changes={"is_locked": new_locked},
                tenant=request.tenant,
            )
            log_document_event(
                request.tenant,
                "contract_stage_changed",
                actor=request.user,
                request=request,
                details={"clause_number": obj.number, "action": action, "is_locked": new_locked},
            )
            messages.success(request, f"Clause {obj.number} {'locked' if new_locked else 'unlocked'}.")
            return redirect("documents:clm_clause_detail", pk=obj.pk)

        target_map = {
            "submit": ("pending_approval", "submit"),
            "approve": ("approved", "approve"),
            "deprecate": ("deprecated", "deprecate"),
            "reopen": ("draft", "update"),
        }
        target_status, audit_verb = target_map[action]
        allowed = ALLOWED_CLAUSE_TRANSITIONS.get(obj.status, ())
        if target_status not in allowed:
            messages.error(request, f"Cannot move clause from {obj.get_status_display()} to {target_status}.")
            return redirect("documents:clm_clause_detail", pk=obj.pk)

        obj.status = target_status
        update_fields = ["status", "updated_at"]
        if target_status == "approved":
            obj.approved_by = request.user
            update_fields.append("approved_by")
        elif target_status == "deprecated":
            obj.superseded_at = timezone.now()
            update_fields.append("superseded_at")
        obj.save(update_fields=update_fields)

        write_audit_log(
            request.user,
            obj,
            audit_verb,
            changes={"from_status": old_status, "to_status": target_status},
            tenant=request.tenant,
        )
        log_document_event(
            request.tenant,
            "contract_stage_changed",
            actor=request.user,
            request=request,
            details={"clause_number": obj.number, "from_status": old_status, "to_status": target_status},
        )
    messages.success(request, f"Clause {obj.number} moved to {obj.get_status_display()}.")
    return redirect("documents:clm_clause_detail", pk=obj.pk)
