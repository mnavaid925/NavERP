from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.ElectronicForms.FormWorkflowSteps import FormWorkflowStepForm
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)


@login_required
def form_workflow_step_list(request):
    qs = documents_scope(
        FormWorkflowStep.objects.select_related(
            "form",
            "assignee_user",
            "assignee_role",
            "assignee_org_unit",
        ).defer("description", "condition_json"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(number__icontains=q)
            | Q(form__title__icontains=q)
            | Q(description__icontains=q)
        )

    form_param, form_id = parse_int_param(request.GET.get("form"))
    if form_id is not None:
        qs = qs.filter(form_id=form_id)

    step_type = request.GET.get("step_type", "").strip()
    if step_type in dict(FormWorkflowStep.STEP_TYPE_CHOICES):
        qs = qs.filter(step_type=step_type)

    assignment_mode = request.GET.get("assignment_mode", "").strip()
    if assignment_mode in dict(FormWorkflowStep.ASSIGNMENT_MODE_CHOICES):
        qs = qs.filter(assignment_mode=assignment_mode)

    is_active = request.GET.get("is_active", "").strip()
    if is_active == "active":
        qs = qs.filter(is_active=True)
    elif is_active == "inactive":
        qs = qs.filter(is_active=False)

    stats = qs.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(is_active=True)),
        required=Count("id", filter=Q(is_required=True)),
        with_sla=Count("id", filter=Q(sla_hours__isnull=False)),
    )
    page_obj = paginate_queryset(qs.order_by("form__title", "step_order", "id"), request, total_count=stats["total"] or 0)
    forms_qs = ElectronicForm.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("title")

    return render(
        request,
        "documents/electronic_forms/form_workflow_step/list.html",
        {
            "steps": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total"] or 0,
            "forms_qs": forms_qs,
            "step_type_choices": FormWorkflowStep.STEP_TYPE_CHOICES,
            "assignment_mode_choices": FormWorkflowStep.ASSIGNMENT_MODE_CHOICES,
            "stats": stats,
            "q": q,
            "form_param": form_param,
            "step_type": step_type,
            "assignment_mode": assignment_mode,
            "is_active": is_active,
        },
    )


@tenant_admin_required
def form_workflow_step_create(request):
    if request.method == "POST":
        form = FormWorkflowStepForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.save()
                write_audit_log(
                    request.user,
                    obj,
                    "create",
                    {"detail": f"Created workflow step {obj.number} (#{obj.step_order}) for {obj.form.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Workflow step {obj.number} created.")
            return redirect("documents:form_workflow_step_detail", pk=obj.pk)
    else:
        initial = {}
        _, init_form_id = parse_int_param(request.GET.get("form"))
        if init_form_id is not None:
            initial["form"] = init_form_id
        form = FormWorkflowStepForm(initial=initial, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/form_workflow_step/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New Workflow Step",
            "cancel_url": reverse("documents:form_workflow_step_list"),
        },
    )


@login_required
def form_workflow_step_detail(request, pk):
    obj = documents_object(
        request,
        FormWorkflowStep,
        pk,
        select_related=(
            "form",
            "assignee_user",
            "assignee_role",
            "assignee_org_unit",
            "escalation_user",
            "escalation_role",
            "notification_template",
            "notification_rule",
        ),
    )
    sibling_steps = list(
        FormWorkflowStep.objects.filter(tenant=request.tenant, form=obj.form)
        .select_related("assignee_user", "assignee_role", "assignee_org_unit")
        .defer("description", "condition_json")
        .order_by("step_order", "id")
    )
    return render(
        request,
        "documents/electronic_forms/form_workflow_step/detail.html",
        {
            "obj": obj,
            "sibling_steps": sibling_steps,
        },
    )


@tenant_admin_required
def form_workflow_step_edit(request, pk):
    obj = documents_object(request, FormWorkflowStep, pk)
    if request.method == "POST":
        form = FormWorkflowStepForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save()
                write_audit_log(
                    request.user,
                    obj,
                    "update",
                    {"detail": f"Updated workflow step {obj.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Workflow step {obj.number} updated.")
            return redirect("documents:form_workflow_step_detail", pk=obj.pk)
    else:
        form = FormWorkflowStepForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/form_workflow_step/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:form_workflow_step_detail", args=[obj.pk]),
        },
    )


@tenant_admin_required
@require_POST
def form_workflow_step_delete(request, pk):
    obj = documents_object(request, FormWorkflowStep, pk)
    number = obj.number
    with transaction.atomic():
        write_audit_log(
            request.user,
            obj,
            "delete",
            {"detail": f"Deleted workflow step {number}"},
            tenant=request.tenant,
        )
        obj.delete()
    messages.success(request, f"Workflow step {number} deleted.")
    return redirect("documents:form_workflow_step_list")


@tenant_admin_required
@require_POST
def form_workflow_step_reorder(request):
    """Swap step_order of two workflow steps belonging to the same tenant and form."""
    _, step_id = parse_int_param(request.POST.get("step_id"))
    direction = (request.POST.get("direction") or "").strip().lower()
    if step_id is None or direction not in ("up", "down"):
        messages.error(request, "Invalid reorder request.")
        return redirect("documents:form_workflow_step_list")

    with transaction.atomic():
        step = get_object_or_404(
            FormWorkflowStep.objects.select_for_update(),
            pk=step_id,
            tenant=request.tenant,
        )
        siblings = list(
            FormWorkflowStep.objects.select_for_update()
            .filter(tenant=request.tenant, form_id=step.form_id)
            .order_by("step_order", "id")
        )
        idx = next((i for i, s in enumerate(siblings) if s.pk == step.pk), None)
        if idx is None:
            return redirect("documents:form_workflow_step_list")
        target_idx = idx - 1 if direction == "up" else idx + 1
        if 0 <= target_idx < len(siblings):
            other = siblings[target_idx]
            if step.step_order == other.step_order:
                # Re-number cleanly by multiples of 10 before swapping
                for pos, sib in enumerate(siblings, start=1):
                    sib.step_order = pos * 10
                siblings[idx], siblings[target_idx] = siblings[target_idx], siblings[idx]
                for pos, sib in enumerate(siblings, start=1):
                    sib.step_order = pos * 10
                    sib.save(update_fields=["step_order", "updated_at"])
            else:
                step.step_order, other.step_order = other.step_order, step.step_order
                step.save(update_fields=["step_order", "updated_at"])
                other.save(update_fields=["step_order", "updated_at"])
            write_audit_log(
                request.user,
                step,
                "reorder",
                {"detail": f"Reordered {step.number} {direction} within form {step.form_id}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Moved step {step.number} {direction}.")

    next_url = request.POST.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("documents:form_workflow_step_detail", pk=step_id)
