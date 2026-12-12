from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.MobileDocumentAccess.MobileApprovalActions import MobileApprovalActionForm
from apps.documents.models.MobileDocumentAccess.MobileApprovalActions import MobileApprovalAction
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset


@login_required
def mobile_approval_action_list(request):
    qs = documents_scope(
        MobileApprovalAction.objects.select_related(
            "approval_request", "device", "acted_by"
        ),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(approval_request__number__icontains=q)
            | Q(decision_note__icontains=q)
            | Q(acted_by__username__icontains=q)
        )

    action = request.GET.get("action", "").strip()
    if action:
        qs = qs.filter(action=action)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        completed_count=Count("id", filter=Q(status="completed")),
        biometric_count=Count("id", filter=Q(biometric_verified=True)),
        pending_count=Count("id", filter=Q(status="pending")),
    )
    page_obj = paginate_queryset(qs, request)

    context = {
        "actions": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "completed_count": stats["completed_count"] or 0,
        "biometric_count": stats["biometric_count"] or 0,
        "pending_count": stats["pending_count"] or 0,
        "action_choices": MobileApprovalAction.ACTION_CHOICES,
        "status_choices": MobileApprovalAction.STATUS_CHOICES,
        "q": q,
        "action": action,
        "status": status,
    }
    return render(
        request,
        "documents/mobile_document_access/mobile_approval_action/list.html",
        context,
    )


@tenant_admin_required
def mobile_approval_action_create(request):
    if request.method == "POST":
        form = MobileApprovalActionForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            action = form.save(commit=False)
            action.tenant = request.tenant
            action.acted_by = request.user
            action.save()
            write_audit_log(
                request.user,
                action,
                "create",
                {"detail": f"Recorded mobile approval action {action.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Approval action {action.number} recorded.")
            return redirect("documents:mobile_approval_action_detail", pk=action.pk)
    else:
        form = MobileApprovalActionForm(tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_approval_action/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def mobile_approval_action_detail(request, pk):
    action = documents_object(
        request,
        MobileApprovalAction,
        pk,
        select_related=("approval_request", "device", "acted_by"),
    )
    return render(
        request,
        "documents/mobile_document_access/mobile_approval_action/detail.html",
        {"action": action},
    )


@tenant_admin_required
def mobile_approval_action_edit(request, pk):
    action = documents_object(request, MobileApprovalAction, pk)
    if request.method == "POST":
        form = MobileApprovalActionForm(request.POST, instance=action, tenant=request.tenant)
        if form.is_valid():
            action = form.save()
            write_audit_log(
                request.user,
                action,
                "update",
                {"detail": f"Updated mobile approval action {action.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Approval action {action.number} updated.")
            return redirect("documents:mobile_approval_action_detail", pk=action.pk)
    else:
        form = MobileApprovalActionForm(instance=action, tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_approval_action/form.html",
        {"form": form, "action": action, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def mobile_approval_action_delete(request, pk):
    action = documents_object(request, MobileApprovalAction, pk)
    label = f"{action.number} — {action.get_action_display()}"
    write_audit_log(
        request.user,
        action,
        "delete",
        {"detail": f"Deleted mobile approval action {label}"},
        tenant=request.tenant,
    )
    action.delete()
    messages.success(request, f"Approval action {label} deleted.")
    return redirect("documents:mobile_approval_action_list")
