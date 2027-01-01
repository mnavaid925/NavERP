from decimal import Decimal

from django.db import transaction
from django.db.models import Avg, Count, Max, Q
from django.http import HttpResponseForbidden
from django.urls import reverse

from apps.documents.forms.ContractLifecycle.ClmNegotiationRounds import (
    ClmNegotiationDecisionForm,
    ClmNegotiationRoundForm,
)
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.ContractLifecycle.ClmNegotiationRounds import ClmNegotiationRound
from apps.documents.services.audit import log_document_event
from apps.documents.services.contract_lifecycle import (
    ALLOWED_ROUND_TRANSITIONS,
    IMMUTABLE_CONTRACT_STAGES,
    contract_deletion_block_reason,
    evaluate_deviation_triggers,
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
def clm_negotiation_round_list(request):
    tenant = request.tenant
    base_qs = ClmNegotiationRound.objects.filter(tenant=tenant)

    q = (request.GET.get("q") or "").strip()
    contract_param, contract_id = parse_int_param(request.GET.get("contract"))
    party_turn = (request.GET.get("party_turn") or "").strip()
    playbook_position_used = (request.GET.get("playbook_position_used") or "").strip()
    deviation_risk = (request.GET.get("deviation_risk") or "").strip()
    status = (request.GET.get("status") or "").strip()

    valid_turns = {val for val, _ in ClmNegotiationRound.PARTY_TURN_CHOICES}
    valid_positions = {val for val, _ in ClmNegotiationRound.PLAYBOOK_POSITION_CHOICES}
    valid_risks = {val for val, _ in ClmNegotiationRound.RISK_LEVEL_CHOICES}
    valid_statuses = {val for val, _ in ClmNegotiationRound.STATUS_CHOICES}

    qs = base_qs.select_related(
        "contract",
        "clause",
    ).defer(
        "baseline_text",
        "proposed_text",
        "diff_summary",
        "change_rationale",
        "decision_notes",
    )

    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(contract__number__icontains=q)
            | Q(contract__title__icontains=q)
            | Q(counterparty_contact_name__icontains=q)
            | Q(counterparty_contact_email__icontains=q)
        )
    if contract_id is not None:
        qs = qs.filter(contract_id=contract_id)
    if party_turn in valid_turns:
        qs = qs.filter(party_turn=party_turn)
    else:
        party_turn = ""
    if playbook_position_used in valid_positions:
        qs = qs.filter(playbook_position_used=playbook_position_used)
    else:
        playbook_position_used = ""
    if deviation_risk in valid_risks:
        qs = qs.filter(deviation_risk=deviation_risk)
    else:
        deviation_risk = ""
    if status in valid_statuses:
        qs = qs.filter(status=status)
    else:
        status = ""

    raw_stats = base_qs.aggregate(
        total=Count("id"),
        open=Count("id", filter=Q(status__in=("open", "internal_review"))),
        waiting_counterparty=Count("id", filter=Q(status="sent_to_counterparty")),
        high_deviation=Count("id", filter=Q(deviation_risk__in=("high", "critical"))),
        avg_turnaround_hours=Avg("turnaround_hours"),
    )
    avg_th = raw_stats["avg_turnaround_hours"]
    stats = {
        "total": raw_stats["total"],
        "open": raw_stats["open"],
        "waiting_counterparty": raw_stats["waiting_counterparty"],
        "high_deviation": raw_stats["high_deviation"],
        "avg_turnaround_hours": Decimal(str(avg_th)).quantize(Decimal("0.01")) if avg_th is not None else None,
    }

    contracts_qs = ClmContract.objects.filter(tenant=tenant).only("id", "number", "title").order_by("number")
    has_filters = any((q, contract_id is not None, party_turn, playbook_position_used, deviation_risk, status))
    total_count = qs.count() if has_filters else stats["total"]
    page_obj = paginate_queryset(qs, request, per_page=15, total_count=total_count)

    return render(
        request,
        "documents/contract_lifecycle/clm_negotiation_round/list.html",
        {
            "rounds": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "contracts_qs": contracts_qs,
            "party_turn_choices": ClmNegotiationRound.PARTY_TURN_CHOICES,
            "playbook_position_choices": ClmNegotiationRound.PLAYBOOK_POSITION_CHOICES,
            "risk_level_choices": ClmNegotiationRound.RISK_LEVEL_CHOICES,
            "status_choices": ClmNegotiationRound.STATUS_CHOICES,
            "stats": stats,
            "q": q,
            "contract_param": contract_param,
            "party_turn": party_turn,
            "playbook_position_used": playbook_position_used,
            "deviation_risk": deviation_risk,
            "status": status,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_negotiation_round_create(request):
    if request.tenant is None:
        return HttpResponseForbidden("Select a tenant workspace before logging negotiation rounds.")
    _, prefill_contract_id = parse_int_param(request.GET.get("contract"))
    initial = {}
    if prefill_contract_id is not None:
        if ClmContract.objects.filter(tenant=request.tenant, pk=prefill_contract_id).exists():
            initial["contract"] = prefill_contract_id

    if request.method == "POST":
        form = ClmNegotiationRoundForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                contract = ClmContract.objects.select_for_update().get(
                    pk=form.cleaned_data["contract"].pk, tenant=request.tenant
                )
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.submitted_by = request.user
                max_round = (
                    ClmNegotiationRound.objects.filter(tenant=request.tenant, contract=contract).aggregate(
                        m=Max("round_number")
                    )["m"]
                    or 0
                )
                obj.round_number = max_round + 1
                obj.save()

                dev_info = None
                if obj.clause_id:
                    baseline_src, proposed_src = obj._effective_texts()
                    dev_info = evaluate_deviation_triggers(
                        obj.clause,
                        proposed_src or baseline_src,
                        {"jurisdiction": contract.jurisdiction},
                    )

                recompute_contract_risk(contract, save=True)
                write_audit_log(
                    request.user,
                    obj,
                    "redline",
                    changes={
                        "contract": contract.number,
                        "round_number": obj.round_number,
                        "position": obj.playbook_position_used,
                    },
                    tenant=request.tenant,
                )
                log_document_event(
                    request.tenant,
                    "contract_redline_added",
                    document=contract.document,
                    version=obj.revised_version or contract.active_version,
                    actor=request.user,
                    request=request,
                    details={
                        "contract_number": contract.number,
                        "round_number": obj.round_number,
                        "deviation_triggered": bool(dev_info and dev_info["triggered"]),
                    },
                )
            messages.success(request, f"Negotiation round {obj.number} (#{obj.round_number}) logged.")
            return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)
    else:
        form = ClmNegotiationRoundForm(initial=initial, tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_negotiation_round/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New Negotiation Round",
            "cancel_url": reverse("documents:clm_negotiation_round_list"),
        },
    )


@login_required
def clm_negotiation_round_detail(request, pk):
    obj = documents_object(
        request,
        ClmNegotiationRound,
        pk,
        select_related=(
            "contract",
            "clause",
            "counterparty_party",
            "submitted_by",
            "decided_by",
            "base_version",
            "revised_version",
            "share",
            "approval_workflow",
            "review_comment",
        ),
    )
    diff_text = obj.diff_summary or ""
    added_lines = 0
    removed_lines = 0
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            added_lines += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed_lines += 1
    diff_meta = {
        "diff_text": diff_text,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "similarity_pct": None,
        "truncated": False,
    }
    deviation_check = None
    if obj.clause_id:
        baseline_src, proposed_src = obj._effective_texts()
        deviation_check = evaluate_deviation_triggers(
            obj.clause,
            proposed_src or baseline_src,
            {"jurisdiction": obj.contract.jurisdiction},
        )
    is_admin = _is_clm_admin(request.user)
    return render(
        request,
        "documents/contract_lifecycle/clm_negotiation_round/detail.html",
        {
            "obj": obj,
            "diff_meta": diff_meta,
            "deviation_check": deviation_check,
            "decision_form": ClmNegotiationDecisionForm(),
            "allowed_statuses": ALLOWED_ROUND_TRANSITIONS.get(obj.status, ()),
            "status_choices": ClmNegotiationRound.STATUS_CHOICES,
            "can_edit": not obj.is_closed,
            "can_delete": is_admin and obj.contract.lifecycle_stage not in IMMUTABLE_CONTRACT_STAGES,
            "is_clm_admin": is_admin,
        },
    )


@login_required
def clm_negotiation_round_edit(request, pk):
    obj = documents_object(request, ClmNegotiationRound, pk, select_related=("contract",))
    if obj.is_closed:
        messages.error(
            request,
            f"Negotiation round {obj.number} is closed ({obj.get_status_display()}) and cannot be edited.",
        )
        return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)
    old_contract_id = obj.contract_id
    if request.method == "POST":
        form = ClmNegotiationRoundForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            new_contract_id = form.cleaned_data["contract"].pk
            with transaction.atomic():
                lock_ids = sorted({old_contract_id, new_contract_id})
                locked_contracts = {
                    c.pk: c
                    for c in ClmContract.objects.select_for_update()
                    .filter(tenant=request.tenant, pk__in=lock_ids)
                    .order_by("pk")
                }
                if old_contract_id not in locked_contracts or new_contract_id not in locked_contracts:
                    messages.error(request, "Linked contract is no longer available.")
                    return redirect("documents:clm_negotiation_round_list")
                locked_obj = documents_object(
                    request,
                    ClmNegotiationRound,
                    pk,
                    queryset=ClmNegotiationRound.objects.select_for_update().filter(contract_id=old_contract_id),
                )
                if locked_obj.is_closed:
                    messages.error(
                        request,
                        f"Negotiation round {locked_obj.number} is closed ({locked_obj.get_status_display()}) and cannot be edited.",
                    )
                    return redirect("documents:clm_negotiation_round_detail", pk=locked_obj.pk)
                allowed_fields = list(form.fields.keys())
                for field_name in allowed_fields:
                    setattr(locked_obj, field_name, form.cleaned_data[field_name])
                update_fields = [*allowed_fields, "diff_summary", "turnaround_hours", "updated_at"]
                if old_contract_id != new_contract_id:
                    max_round = (
                        ClmNegotiationRound.objects.filter(
                            tenant=request.tenant, contract_id=new_contract_id
                        ).aggregate(m=Max("round_number"))["m"]
                        or 0
                    )
                    locked_obj.round_number = max_round + 1
                    update_fields.append("round_number")
                locked_obj.save(update_fields=update_fields)
                recompute_contract_risk(locked_contracts[new_contract_id], save=True)
                if old_contract_id != new_contract_id:
                    recompute_contract_risk(locked_contracts[old_contract_id], save=True)
                write_audit_log(
                    request.user,
                    locked_obj,
                    "update",
                    changes={"position": locked_obj.playbook_position_used, "risk": locked_obj.deviation_risk},
                    tenant=request.tenant,
                )
            messages.success(request, f"Negotiation round {locked_obj.number} updated.")
            return redirect("documents:clm_negotiation_round_detail", pk=locked_obj.pk)
    else:
        form = ClmNegotiationRoundForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_negotiation_round/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:clm_negotiation_round_detail", kwargs={"pk": obj.pk}),
        },
    )


@tenant_admin_required
@require_POST
def clm_negotiation_round_delete(request, pk):
    initial_row = (
        ClmNegotiationRound.objects.filter(tenant=request.tenant, pk=pk)
        .values_list("contract_id", flat=True)
        .first()
    )
    if initial_row is None:
        documents_object(request, ClmNegotiationRound, pk)  # raises 404 cleanly
    with transaction.atomic():
        contract = (
            ClmContract.objects.select_for_update()
            .filter(tenant=request.tenant, pk=initial_row)
            .first()
        )
        if contract is None:
            documents_object(request, ClmNegotiationRound, pk)
        obj = documents_object(
            request,
            ClmNegotiationRound,
            pk,
            queryset=ClmNegotiationRound.objects.select_for_update().filter(contract_id=contract.pk),
        )
        block_reason = contract_deletion_block_reason(request.tenant, contract)
        if block_reason:
            messages.error(request, block_reason)
            return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)
        number = obj.number
        write_audit_log(request.user, obj, "delete", changes={"number": number}, tenant=request.tenant)
        obj.delete()
        recompute_contract_risk(contract, save=True)
    messages.success(request, f"Negotiation round {number} deleted.")
    return redirect("documents:clm_negotiation_round_list")


@login_required
@require_POST
def clm_negotiation_round_decision(request, pk):
    form = ClmNegotiationDecisionForm(request.POST)
    initial_contract_id = (
        ClmNegotiationRound.objects.filter(tenant=request.tenant, pk=pk)
        .values_list("contract_id", flat=True)
        .first()
    )
    if initial_contract_id is None:
        documents_object(request, ClmNegotiationRound, pk)  # raises 404 cleanly

    with transaction.atomic():
        contract = (
            ClmContract.objects.select_for_update()
            .filter(tenant=request.tenant, pk=initial_contract_id)
            .first()
        )
        if contract is None:
            documents_object(request, ClmNegotiationRound, pk)
        obj = documents_object(
            request,
            ClmNegotiationRound,
            pk,
            queryset=ClmNegotiationRound.objects.select_for_update().filter(contract_id=contract.pk),
        )
        if not form.is_valid():
            messages.error(request, "Invalid decision request.")
            return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)

        target_status = form.cleaned_data["target_status"]
        decision_notes = (form.cleaned_data.get("decision_notes") or "").strip()
        allowed = ALLOWED_ROUND_TRANSITIONS.get(obj.status, ())
        if target_status not in allowed:
            messages.error(request, f"Cannot move round from {obj.get_status_display()} to {target_status}.")
            return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)

        old_status = obj.status
        obj.status = target_status
        update_fields = ["status", "updated_at"]
        if target_status in ("counterparty_response", "accepted", "rejected") and obj.responded_at is None:
            obj.responded_at = timezone.now()
            update_fields.append("responded_at")
            update_fields.append("turnaround_hours")
        if target_status in ClmNegotiationRound.CLOSED_STATUSES:
            obj.decided_by = request.user
            update_fields.append("decided_by")
        if target_status == "sent_to_counterparty":
            obj.party_turn = "counterparty"
            update_fields.append("party_turn")
        elif target_status in ("counterparty_response", "internal_review"):
            obj.party_turn = "internal"
            update_fields.append("party_turn")
        if decision_notes:
            obj.decision_notes = decision_notes
            update_fields.append("decision_notes")
        obj.save(update_fields=update_fields)

        recompute_contract_risk(contract, save=True)
        write_audit_log(
            request.user,
            obj,
            "decide",
            changes={"from_status": old_status, "to_status": target_status},
            tenant=request.tenant,
        )
        log_document_event(
            request.tenant,
            "contract_stage_changed",
            document=contract.document,
            version=obj.revised_version or contract.active_version,
            actor=request.user,
            request=request,
            details={
                "contract_number": contract.number,
                "round_number": obj.round_number,
                "from_status": old_status,
                "to_status": target_status,
            },
        )
    messages.success(request, f"Round {obj.number} moved to {obj.get_status_display()}.")
    return redirect("documents:clm_negotiation_round_detail", pk=obj.pk)
