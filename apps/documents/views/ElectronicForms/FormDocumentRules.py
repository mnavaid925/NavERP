from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.ElectronicForms.FormDocumentRules import FormDocumentRuleForm
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.services.electronic_forms import (
    SAFE_TRANSFORMS,
    assemble_document_content,
)
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)


@login_required
def form_document_rule_list(request):
    qs = documents_scope(
        FormDocumentRule.objects.select_related(
            "form",
            "template",
        ).defer(
            "condition_json",
            "field_mapping_json",
            "conditional_sections_json",
            "metadata_mapping_json",
            "notes",
            "template__content",
        ),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(number__icontains=q)
            | Q(form__title__icontains=q)
            | Q(title_pattern__icontains=q)
        )

    form_param, form_id = parse_int_param(request.GET.get("form"))
    if form_id is not None:
        qs = qs.filter(form_id=form_id)

    trigger_event = request.GET.get("trigger_event", "").strip()
    if trigger_event in dict(FormDocumentRule.TRIGGER_EVENT_CHOICES):
        qs = qs.filter(trigger_event=trigger_event)

    output_mode = request.GET.get("output_mode", "").strip()
    if output_mode in dict(FormDocumentRule.OUTPUT_MODE_CHOICES):
        qs = qs.filter(output_mode=output_mode)

    output_format = request.GET.get("output_format", "").strip()
    if output_format in dict(FormDocumentRule.OUTPUT_FORMAT_CHOICES):
        qs = qs.filter(output_format=output_format)

    is_active = request.GET.get("is_active", "").strip()
    if is_active == "active":
        qs = qs.filter(is_active=True)
    elif is_active == "inactive":
        qs = qs.filter(is_active=False)

    stats = qs.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(is_active=True)),
        auto_record=Count("id", filter=Q(auto_declare_record=True)),
        auto_process=Count("id", filter=Q(auto_start_process=True)),
    )
    page_obj = paginate_queryset(qs.order_by("priority", "id"), request, total_count=stats["total"] or 0)
    forms_qs = ElectronicForm.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("title")

    return render(
        request,
        "documents/electronic_forms/form_document_rule/list.html",
        {
            "rules": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total"] or 0,
            "forms_qs": forms_qs,
            "trigger_choices": FormDocumentRule.TRIGGER_EVENT_CHOICES,
            "output_mode_choices": FormDocumentRule.OUTPUT_MODE_CHOICES,
            "output_format_choices": FormDocumentRule.OUTPUT_FORMAT_CHOICES,
            "stats": stats,
            "q": q,
            "form_param": form_param,
            "trigger_event": trigger_event,
            "output_mode": output_mode,
            "output_format": output_format,
            "is_active": is_active,
        },
    )


@tenant_admin_required
def form_document_rule_create(request):
    if request.method == "POST":
        form = FormDocumentRuleForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.save()
                write_audit_log(
                    request.user,
                    obj,
                    "create",
                    {"detail": f"Created document rule {obj.number} for {obj.form.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Document rule {obj.number} created.")
            return redirect("documents:form_document_rule_detail", pk=obj.pk)
    else:
        initial = {}
        _, init_form_id = parse_int_param(request.GET.get("form"))
        if init_form_id is not None:
            initial["form"] = init_form_id
        form = FormDocumentRuleForm(initial=initial, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/form_document_rule/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New Document Rule",
            "cancel_url": reverse("documents:form_document_rule_list"),
        },
    )


@login_required
def form_document_rule_detail(request, pk):
    obj = documents_object(
        request,
        FormDocumentRule,
        pk,
        select_related=(
            "form",
            "template",
            "target_folder",
            "target_document",
            "metadata_schema",
            "retention_schedule",
            "process_definition",
            "webhook_trigger",
        ),
    )
    sample_submissions = list(
        ElectronicFormSubmission.objects.filter(tenant=request.tenant, form=obj.form)
        .select_related("submitter_user")
        .only("id", "number", "submitter_name", "submitter_email", "submitter_user__username", "submitter_user__first_name", "submitter_user__last_name", "created_at")
        .order_by("-created_at", "-id")[:10]
    )
    return render(
        request,
        "documents/electronic_forms/form_document_rule/detail.html",
        {
            "obj": obj,
            "sample_submissions": sample_submissions,
            "merge_preview": None,
            "safe_transforms": SAFE_TRANSFORMS,
        },
    )


@tenant_admin_required
def form_document_rule_edit(request, pk):
    obj = documents_object(request, FormDocumentRule, pk)
    if request.method == "POST":
        form = FormDocumentRuleForm(request.POST, instance=obj, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save()
                write_audit_log(
                    request.user,
                    obj,
                    "update",
                    {"detail": f"Updated document rule {obj.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Document rule {obj.number} updated.")
            return redirect("documents:form_document_rule_detail", pk=obj.pk)
    else:
        form = FormDocumentRuleForm(instance=obj, tenant=request.tenant)

    return render(
        request,
        "documents/electronic_forms/form_document_rule/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:form_document_rule_detail", args=[obj.pk]),
        },
    )


@tenant_admin_required
@require_POST
def form_document_rule_delete(request, pk):
    obj = documents_object(request, FormDocumentRule, pk)
    number = obj.number
    with transaction.atomic():
        write_audit_log(
            request.user,
            obj,
            "delete",
            {"detail": f"Deleted document rule {number}"},
            tenant=request.tenant,
        )
        obj.delete()
    messages.success(request, f"Document rule {number} deleted.")
    return redirect("documents:form_document_rule_list")


@login_required
@require_POST
def form_document_rule_test_merge(request, pk):
    """Dry-run safe token merge preview against a chosen tenant submission (NO SSTI, NO DB writes)."""
    obj = documents_object(
        request,
        FormDocumentRule,
        pk,
        select_related=(
            "form",
            "template",
            "target_folder",
            "target_document",
            "metadata_schema",
            "retention_schedule",
            "process_definition",
            "webhook_trigger",
        ),
    )
    _, sub_id = parse_int_param(request.POST.get("submission_id"))
    if sub_id is None:
        messages.error(request, "Select a submission to preview.")
        return redirect("documents:form_document_rule_detail", pk=obj.pk)
    submission = get_object_or_404(
        ElectronicFormSubmission.objects.select_related("form"),
        pk=sub_id,
        tenant=request.tenant,
        form=obj.form,
    )
    merge_preview = assemble_document_content(obj, submission)
    sample_submissions = list(
        ElectronicFormSubmission.objects.filter(tenant=request.tenant, form=obj.form)
        .select_related("submitter_user")
        .only("id", "number", "submitter_name", "submitter_email", "submitter_user__username", "submitter_user__first_name", "submitter_user__last_name", "created_at")
        .order_by("-created_at", "-id")[:10]
    )
    return render(
        request,
        "documents/electronic_forms/form_document_rule/detail.html",
        {
            "obj": obj,
            "sample_submissions": sample_submissions,
            "merge_preview": merge_preview,
            "safe_transforms": SAFE_TRANSFORMS,
        },
    )
