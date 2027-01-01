from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse

from apps.documents.forms.ContractLifecycle.ClmObligations import (
    ClmObligationForm,
    ClmObligationTransitionForm,
)
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.ContractLifecycle.ClmObligations import ClmObligation
from apps.documents.services.audit import log_document_event
from apps.documents.services.contract_lifecycle import (
    ALLOWED_OBLIGATION_TRANSITIONS,
    recompute_contract_risk,
)
from apps.documents.views._common import (
    documents_object,
    login_required,
    messages,
    paginate_queryset,
    parse_int_param,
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
def clm_obligation_list(request):
    tenant = request.tenant
    base_qs = ClmObligation.objects.filter(tenant=tenant)
    today = timezone.localdate()

    q = (request.GET.get("q") or "").strip()
    contract_param, contract_id = parse_int_param(request.GET.get("contract"))
    obligation_type = (request.GET.get("obligation_type") or "").strip()
    responsible_party = (request.GET.get("responsible_party") or "").strip()
    frequency = (request.GET.get("frequency") or "").strip()
    risk_level = (request.GET.get("risk_level") or "").strip()
    status = (request.GET.get("status") or "").strip()
    due_window = (request.GET.get("due_window") or "").strip()

    valid_types = {val for val, _ in ClmObligation.OBLIGATION_TYPE_CHOICES}
    valid_parties = {val for val, _ in ClmObligation.RESPONSIBLE_PARTY_CHOICES}
    valid_freqs = {val for val, _ in ClmObligation.FREQUENCY_CHOICES}
    valid_risks = {val for val, _ in ClmObligation.RISK_LEVEL_CHOICES}
    valid_statuses = {val for val, _ in ClmObligation.STATUS_CHOICES}

    qs = base_qs.select_related(
        "contract",
        "clause",
        "owner",
        "owner_role",
        "org_unit",
        "currency",
    ).defer("description", "evidence_notes", "notes")

    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(contract__number__icontains=q)
            | Q(contract__title__icontains=q)
            | Q(sla_metric_target__icontains=q)
        )
    if contract_id is not None:
        qs = qs.filter(contract_id=contract_id)
    if obligation_type in valid_types:
        qs = qs.filter(obligation_type=obligation_type)
    else:
        obligation_type = ""
    if responsible_party in valid_parties:
        qs = qs.filter(responsible_party=responsible_party)
    else:
        responsible_party = ""
    if frequency in valid_freqs:
        qs = qs.filter(frequency=frequency)
    else:
        frequency = ""
    if risk_level in valid_risks:
        qs = qs.filter(risk_level=risk_level)
    else:
        risk_level = ""
    if status in valid_statuses:
        qs = qs.filter(status=status)
    else:
        status = ""

    if due_window == "overdue":
        qs = qs.filter(status__in=ClmObligation.OPEN_STATUSES, due_date__lt=today)
    elif due_window == "due_soon":
        qs = qs.filter(
            status__in=ClmObligation.OPEN_STATUSES,
            due_date__gte=today,
            due_date__lte=today + timedelta(days=30),
        )
    elif due_window == "alert_window":
        qs = qs.filter(
            status__in=ClmObligation.OPEN_STATUSES,
            alert_trigger_date__isnull=False,
            alert_trigger_date__lte=today,
            due_date__gte=today,
        )
    else:
        due_window = ""

    stats = base_qs.aggregate(
        total=Count("id"),
        overdue=Count("id", filter=Q(status__in=ClmObligation.OPEN_STATUSES, due_date__lt=today)),
        due_soon=Count(
            "id",
            filter=Q(
                status__in=ClmObligation.OPEN_STATUSES,
                due_date__gte=today,
                due_date__lte=today + timedelta(days=30),
            ),
        ),
        at_risk=Count("id", filter=Q(status="at_risk")),
        breached=Count("id", filter=Q(status="breached")),
        completed=Count("id", filter=Q(status="completed")),
    )

    contracts_qs = ClmContract.objects.filter(tenant=tenant).only("id", "number", "title").order_by("number")
    total_count = qs.count()
    page_obj = paginate_queryset(qs, request, per_page=15, total_count=total_count)

    return render(
        request,
        "documents/contract_lifecycle/clm_obligation/list.html",
        {
            "obligations": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "contracts_qs": contracts_qs,
            "obligation_type_choices": ClmObligation.OBLIGATION_TYPE_CHOICES,
            "responsible_party_choices": ClmObligation.RESPONSIBLE_PARTY_CHOICES,
            "frequency_choices": ClmObligation.FREQUENCY_CHOICES,
            "risk_level_choices": ClmObligation.RISK_LEVEL_CHOICES,
            "status_choices": ClmObligation.STATUS_CHOICES,
            "stats": stats,
            "q": q,
            "contract_param": contract_param,
            "obligation_type": obligation_type,
            "responsible_party": responsible_party,
            "frequency": frequency,
            "risk_level": risk_level,
            "status": status,
            "due_window": due_window,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_obligation_create(request):
    _, prefill_contract_id = parse_int_param(request.GET.get("contract"))
    initial = {}
    if prefill_contract_id is not None:
        if ClmContract.objects.filter(tenant=request.tenant, pk=prefill_contract_id).exists():
            initial["contract"] = prefill_contract_id

    if request.method == "POST":
        form = ClmObligationForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.save()
                recompute_contract_risk(obj.contract, save=True)
                write_audit_log(
                    request.user,
                    obj,
                    "create",
                    changes={"contract": obj.contract.number, "obligation_type": obj.obligation_type},
                    tenant=request.tenant,
                )
            messages.success(request, f"Obligation {obj.number} created.")
            return redirect("documents:clm_obligation_detail", pk=obj.pk)
    else:
        form = ClmObligationForm(initial=initial, tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_obligation/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New CLM Obligation",
            "cancel_url": reverse("documents:clm_obligation_list"),
        },
    )


@login_required
def clm_obligation_detail(request, pk):
    obj = documents_object(
        request,
        ClmObligation,
        pk,
        select_related=(
            "contract",
            "clause",
            "owner",
            "owner_role",
            "org_unit",
            "currency",
            "completed_by",
            "evidence_document",
            "task",
        ),
    )
    return render(
        request,
        "documents/contract_lifecycle/clm_obligation/detail.html",
        {
            "obj": obj,
            "transition_form": ClmObligationTransitionForm(),
            "allowed_statuses": ALLOWED_OBLIGATION_TRANSITIONS.get(obj.status, ()),
            "status_choices": ClmObligation.STATUS_CHOICES,
            "can_delete": _is_clm_admin(request.user),
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_obligation_edit(request, pk):
    obj = documents_object(request, ClmObligation, pk, select_related=("contract",))
    old_contract_id = obj.contract_id
    if request.method == "POST":
        form = ClmObligationForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                updated = form.save()
                recompute_contract_risk(updated.contract, save=True)
                if old_contract_id and old_contract_id != updated.contract_id:
                    old_c = ClmContract.objects.filter(tenant=request.tenant, pk=old_contract_id).first()
                    if old_c:
                        recompute_contract_risk(old_c, save=True)
                write_audit_log(
                    request.user,
                    updated,
                    "update",
                    changes={"risk_level": updated.risk_level, "obligation_type": updated.obligation_type},
                    tenant=request.tenant,
                )
            messages.success(request, f"Obligation {updated.number} updated.")
            return redirect("documents:clm_obligation_detail", pk=updated.pk)
    else:
        form = ClmObligationForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_obligation/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:clm_obligation_detail", kwargs={"pk": obj.pk}),
        },
    )


@tenant_admin_required
@require_POST
def clm_obligation_delete(request, pk):
    with transaction.atomic():
        obj = documents_object(
            request,
            ClmObligation,
            pk,
            queryset=ClmObligation.objects.select_for_update().select_related("contract"),
        )
        contract = obj.contract
        number = obj.number
        write_audit_log(request.user, obj, "delete", changes={"number": number}, tenant=request.tenant)
        obj.delete()
        recompute_contract_risk(contract, save=True)
    messages.success(request, f"Obligation {number} deleted.")
    return redirect("documents:clm_obligation_list")


@login_required
@require_POST
def clm_obligation_transition(request, pk):
    form = ClmObligationTransitionForm(request.POST)

    verb_map = {
        "in_progress": "start",
        "at_risk": "at_risk",
        "completed": "complete",
        "breached": "breach",
        "waived": "waive",
    }

    with transaction.atomic():
        obj = documents_object(
            request,
            ClmObligation,
            pk,
            queryset=ClmObligation.objects.select_for_update().select_related("contract"),
        )
        if not form.is_valid():
            messages.error(request, "Invalid obligation transition request.")
            return redirect("documents:clm_obligation_detail", pk=obj.pk)

        target_status = form.cleaned_data["target_status"]
        evidence_notes = (form.cleaned_data.get("evidence_notes") or "").strip()
        allowed = ALLOWED_OBLIGATION_TRANSITIONS.get(obj.status, ())
        if target_status not in allowed:
            messages.error(request, f"Cannot move obligation from {obj.get_status_display()} to {target_status}.")
            return redirect("documents:clm_obligation_detail", pk=obj.pk)

        old_status = obj.status
        obj.status = target_status
        if target_status == "completed":
            obj.completed_at = timezone.now()
            obj.completed_by = request.user
        if evidence_notes:
            obj.evidence_notes = f"{obj.evidence_notes}\n{evidence_notes}".strip() if obj.evidence_notes else evidence_notes
        obj.save()

        recompute_contract_risk(obj.contract, save=True)
        audit_verb = verb_map.get(target_status, "transition")
        write_audit_log(
            request.user,
            obj,
            audit_verb,
            changes={"from_status": old_status, "to_status": target_status},
            tenant=request.tenant,
        )
        if target_status == "completed":
            doc_event = "contract_obligation_done"
        elif target_status == "breached":
            doc_event = "contract_obligation_breach"
        else:
            doc_event = "contract_stage_changed"
        log_document_event(
            request.tenant,
            doc_event,
            document=obj.contract.document,
            version=obj.contract.active_version,
            actor=request.user,
            request=request,
            details={
                "contract_number": obj.contract.number,
                "obligation_number": obj.number,
                "from_status": old_status,
                "to_status": target_status,
            },
        )
    messages.success(request, f"Obligation {obj.number} moved to {obj.get_status_display()}.")
    return redirect("documents:clm_obligation_detail", pk=obj.pk)
