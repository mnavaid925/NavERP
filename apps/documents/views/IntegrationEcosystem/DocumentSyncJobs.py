from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.IntegrationEcosystem.DocumentSyncJobs import (
    DocumentSyncJobForm,
)
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)


@login_required
def document_sync_job_list(request):
    qs = documents_scope(
        DocumentSyncJob.objects.select_related(
            "connector", "core_schedule", "target_folder", "triggered_by"
        ).defer("summary_json"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(connector__name__icontains=q)
            | Q(cursor_after__icontains=q)
        )

    connector_str, connector_id = parse_int_param(request.GET.get("connector"))
    if connector_id is not None:
        qs = qs.filter(connector_id=connector_id)

    job_type = request.GET.get("job_type", "").strip()
    if job_type:
        qs = qs.filter(job_type=job_type)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        completed_count=Count("id", filter=Q(status="completed")),
        conflict_total=Sum("conflicts_detected"),
        items_total=Sum("items_scanned"),
    )

    page_obj = paginate_queryset(qs, request, per_page=15)
    connectors = DocumentExternalConnector.objects.filter(
        tenant=request.tenant
    ).only("id", "number", "name").order_by("name")

    context = {
        "jobs": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "completed_count": stats["completed_count"] or 0,
        "conflict_total": stats["conflict_total"] or 0,
        "items_total": stats["items_total"] or 0,
        "connectors": connectors,
        "job_type_choices": DocumentSyncJob.JOB_TYPE_CHOICES,
        "status_choices": DocumentSyncJob.STATUS_CHOICES,
        "q": q,
        "connector_id": connector_str,
        "job_type": job_type,
        "status": status,
    }
    return render(
        request,
        "documents/integration_ecosystem/document_sync_job/list.html",
        context,
    )


@tenant_admin_required
def document_sync_job_create(request):
    if request.method == "POST":
        form = DocumentSyncJobForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            job = form.save(commit=False)
            job.tenant = request.tenant
            job.triggered_by = request.user
            job.save()
            write_audit_log(
                request.user,
                job,
                "create",
                {"detail": f"Created sync job {job.number} for {job.connector.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Sync job {job.number} queued.")
            return redirect("documents:document_sync_job_detail", pk=job.pk)
    else:
        form = DocumentSyncJobForm(tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/document_sync_job/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def document_sync_job_detail(request, pk):
    job = documents_object(
        request,
        DocumentSyncJob,
        pk,
        select_related=("connector", "core_schedule", "target_folder", "triggered_by"),
    )
    return render(
        request,
        "documents/integration_ecosystem/document_sync_job/detail.html",
        {"job": job},
    )


@tenant_admin_required
def document_sync_job_edit(request, pk):
    job = documents_object(request, DocumentSyncJob, pk)
    if job.status in ("running", "completed"):
        messages.error(
            request,
            f"Sync job {job.number} cannot be edited in status {job.get_status_display()}.",
        )
        return redirect("documents:document_sync_job_detail", pk=job.pk)
    if request.method == "POST":
        form = DocumentSyncJobForm(request.POST, instance=job, tenant=request.tenant)
        if form.is_valid():
            job = form.save()
            write_audit_log(
                request.user,
                job,
                "update",
                {"detail": f"Updated sync job {job.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Sync job {job.number} updated.")
            return redirect("documents:document_sync_job_detail", pk=job.pk)
    else:
        form = DocumentSyncJobForm(instance=job, tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/document_sync_job/form.html",
        {"form": form, "job": job, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def document_sync_job_delete(request, pk):
    job = documents_object(request, DocumentSyncJob, pk)
    if job.status in ("running", "completed"):
        messages.error(
            request,
            f"Sync job {job.number} cannot be deleted in status {job.get_status_display()}.",
        )
        return redirect("documents:document_sync_job_detail", pk=job.pk)
    label = job.number
    write_audit_log(
        request.user,
        job,
        "delete",
        {"detail": f"Deleted sync job {label}"},
        tenant=request.tenant,
    )
    job.delete()
    messages.success(request, f"Sync job {label} deleted.")
    return redirect("documents:document_sync_job_list")


@tenant_admin_required
@require_POST
def document_sync_job_run(request, pk):
    job = documents_object(
        request,
        DocumentSyncJob,
        pk,
        select_related=("connector",),
    )
    if job.status not in ("queued", "failed", "partial_success"):
        messages.error(
            request,
            f"Sync job {job.number} cannot be run in status {job.get_status_display()}.",
        )
        return redirect("documents:document_sync_job_detail", pk=job.pk)
    job.execute_simulated_run()
    write_audit_log(
        request.user,
        job,
        "update",
        {"detail": f"Executed sync job {job.number} ({job.status})"},
        tenant=request.tenant,
    )
    messages.success(
        request,
        f"Sync job {job.number} finished with status {job.get_status_display()}.",
    )
    return redirect("documents:document_sync_job_detail", pk=job.pk)
